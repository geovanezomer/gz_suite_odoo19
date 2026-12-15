# -*- coding: utf-8 -*-
"""FR14 (26/10/2026): as telas de **Exclusão ou cancelamento** (`models/saida.py`), na cadeia LINEAR
dos controladores (herda a FR13).

Toda rota passa pela MESMA porta (`porta`; a varredura `test_r1_porta` reprova rota sem ela). A
busca pelo CPF é POST (o CPF não vai para o endereço nem para o registro) e conta no teto das
buscas. O termo é lido pela unidade da sessão e pela marca `gz_rc_saida` (`_gz_termo`): qualquer
outro número dá o 404 neutro. Funciona sem JavaScript.
"""
from odoo import http
from odoo.http import content_disposition, request

from ..models.saida import DEPENDENTES_MAX, TIPOS_SAIDA
from .acoes import ARQUIVO_MAXIMO
from .area import AREA, CAMPO_CPF_INTEIRO, _numero, porta
from .contrato import _texto
from .fr13 import GzRecepcaoFR13Ctl

SAIDA = AREA + "/saida"
#: OP (25/11): a porta "Alterar dependentes ou editar contrato" (controllers/contratos_v.py)
ALTERAR = AREA + "/alterar"
ERRO_ARQUIVO_GRANDE = ("O arquivo é grande demais. Tire a foto de novo, mais de perto, ou envie um "
                       "PDF menor.")


class GzRecepcaoSaidaCtl(GzRecepcaoFR13Ctl):

    def _gz_saida_env(self, ator):
        return self._gz_ambiente(ator)["gz.recepcao.saida"]

    def _gz_saida_pagina(self, ator, erro="", v=None, achado=None, dependente=None, previa=None):
        """`dependente`: a busca achou o CPF de um dependente (O9/Q49) — {"familia_url",
        "sair_url"}; a tela oferece a ficha da família e, adulto, a saída assinada por ele.
        `previa` (REAUD-1, C3): o "o que vai acontecer" do "Tirar dependente", pelo motor."""
        Saida = self._gz_saida_env(ator)
        v = dict({"tipo": "", "cpf": "", "motivo": "", "nome": "", "uc": "", "convenio": "",
                  "adesao": "", "pessoas": [], "dep": [], "desmarcar": []}, **(v or {}))
        tipo = v.get("tipo") or ""
        return request.render("gz_portal_recepcao.saida", self._gz_valores(
            ator, erro=erro, v=v, achado=achado, tipos=TIPOS_SAIDA, dependente=dependente or {},
            previa=previa,
            tipo_texto=dict(TIPOS_SAIDA).get(tipo, ""),
            motivos=Saida._gz_motivos(tipo), eletronica=Saida._gz_eletronica(),
            listas=Saida._gz_listas(ator.unidade), hoje=ator.unidade._gz_hoje().isoformat(),
            dependentes_max=DEPENDENTES_MAX,
            titulo="Tirar dependente ou cancelar · Gestão de Contratos"))

    @staticmethod
    def _gz_saida_form():
        formulario = request.httprequest.form
        v = {campo: _texto(formulario.get(campo)) for campo in
             ("tipo", "cpf", "motivo", "nome", "uc", "convenio", "adesao")}
        v["pessoas"] = [p for p in (_texto(x, 120) for x in formulario.getlist("pessoa")
                                    [:DEPENDENTES_MAX]) if p]
        v["dep"] = [n for n in (_numero(x) for x in formulario.getlist("dep")[:30]) if n]
        # D3 (O2A): as consultas marcadas que a família pediu para desmarcar (o padrão é manter
        # como particular); o modelo aceita só as que a busca mostrou
        v["desmarcar"] = [n for n in (_numero(x) for x in formulario.getlist("desmarcar")[:40])
                          if n]
        # REAUD-1 (C3): a versão da prévia do motor que a tela mostrou e, do gestor (Q-C), o
        # motivo da isenção da multa (o da prévia mostrada; o campo novo pede a prévia de novo)
        v["versao"] = _texto(formulario.get("versao"), 64)
        v["isentar"] = _texto(formulario.get("isentar"), 300)
        v["isentar_novo"] = _texto(formulario.get("isentar_novo"), 300)
        return v

    @http.route(SAIDA, type="http", auth="user", website=False, sitemap=False,
                methods=["GET", "POST"])
    @porta()
    def gz_rc_saida(self, ator, etapa=None, ato=None, **kw):
        if request.httprequest.method == "GET":
            # OP (dono, 25/11): a busca própria da saída deixou de ser porta de entrada — sem pessoa,
            # o "Alterar dependentes ou editar contrato" (a MESMA busca do topo; as listas dos termos
            # da unidade foram junto). Os cartões "Tirar dependente" e "Cancelar o contrato" da ficha
            # chegam por POST, já com a pessoa. Só o cartão do cadastro antigo sem CPF válido chega
            # por GET com o `tipo` (o CPF é digitado aqui, como sempre).
            tipo = request.httprequest.args.get("tipo")
            if tipo in dict(TIPOS_SAIDA):
                return self._gz_saida_pagina(ator, v={"tipo": tipo})
            aviso = request.httprequest.args.get("aviso")
            return self._gz_ir(ALTERAR, aviso if isinstance(aviso, str) and len(aviso) <= 40
                               else None)
        v = self._gz_saida_form()
        Saida = self._gz_saida_env(ator)
        if etapa == "salvar":
            antigo = {"nome": v["nome"], "uc": v["uc"], "adesao": v["adesao"],
                      "convenio_id": _numero(v["convenio"]), "pessoas": v["pessoas"]}
            resultado = Saida._gz_salvar(
                ator, v["tipo"], v["cpf"], v["motivo"], v["dep"], antigo,
                request.httprequest.form.get("modo") == "eletronica", ato,
                desmarcar=v["desmarcar"], versao=v["versao"] or None, isentar=v["isentar"])
            if resultado["ok"]:
                if resultado["repetido"]:
                    return self._gz_ir(SAIDA, "repetido")
                termo = resultado["termo"]
                eletronica = termo.sudo().estado == "em_assinatura"
                return self._gz_ir("%s/%d" % (SAIDA, termo.id),
                                   "saida_enviado" if eletronica else "saida_salvo",
                                   **({} if eletronica else {"imprimir": "1"}))
            erro = resultado["erro"]
        elif etapa == "voltar":
            return self._gz_saida_pagina(ator, v={"tipo": v["tipo"], "cpf": v["cpf"]})
        else:
            erro = ""
        excesso = self._gz_teto(ator, "buscou")
        if excesso:
            return excesso
        self._gz_log()._gz_registrar("buscou", empresa=ator.unidade)
        achado = Saida._gz_buscar(ator.unidade, v["tipo"], v["cpf"])
        if achado["erro"]:
            # O9/Q49 (obra 0512): o CPF de um dependente → a ficha da família e, adulto, "Sair do
            # convênio (assinado por ele)" (não vai mais ao gestor como separação)
            return self._gz_saida_pagina(
                ator, erro=achado["erro"], v=v,
                dependente=achado if achado.get("chave") == "dependente" else None)
        previa = None
        if etapa == "previa" and achado.get("modo") == "titular" and v["tipo"] == "exclusao":
            # REAUD-1 (C3): "Ver o que vai acontecer" — a prévia do motor para quem foi marcado
            v["isentar"] = v["isentar_novo"]
            previa = Saida._gz_previa_exclusao(ator, achado, v["dep"], v["isentar"])
            if previa["erro"]:
                erro, previa = previa["erro"], None
        return self._gz_saida_pagina(ator, erro=erro, v=v, achado=achado, previa=previa)

    # ── o termo ────────────────────────────────────────────────────────
    def _gz_saida_termo(self, ator, ref):
        return self._gz_saida_env(ator)._gz_termo(ator.unidade, _numero(ref))

    @http.route(SAIDA + "/<string:ref>", type="http", auth="user", website=False, sitemap=False,
                methods=["GET"])
    @porta()
    def gz_rc_saida_termo(self, ator, ref, **kw):
        termo = self._gz_saida_termo(ator, ref)
        if not termo:
            return self._gz_neutro()
        # a página mostra o CPF inteiro: o mesmo teto e o mesmo registro da ficha do pedido (FR6)
        excesso = self._gz_teto(ator, "abriu_pedido")
        if excesso:
            return excesso
        self._gz_log()._gz_registrar("abriu_pedido", empresa=ator.unidade,
                                     campo="%s · %s" % (termo.sudo().name or "", CAMPO_CPF_INTEIRO))
        Saida = self._gz_saida_env(ator)
        ficha = Saida._gz_ficha(ator.unidade, termo)
        return request.render("gz_portal_recepcao.saida_termo", self._gz_valores(
            ator, t=ficha, erro=kw.get("erro") == "grande" and ERRO_ARQUIVO_GRANDE or "",
            imprimir=kw.get("imprimir") == "1" and ficha["papel"],
            titulo="%s · Gestão de Contratos" % ficha["numero"]))

    @http.route(SAIDA + "/<string:ref>/pdf", type="http", auth="user", website=False,
                sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_saida_pdf(self, ator, ref, **kw):
        termo = self._gz_saida_termo(ator, ref)
        if not termo or termo.estado not in ("rascunho", "gerado"):
            return self._gz_neutro()
        excesso = self._gz_teto(ator, "saida_imprimiu")
        if excesso:
            return excesso
        conteudo, nome = self._gz_saida_env(ator)._gz_pdf(ator, termo)
        if not conteudo:
            return self._gz_neutro()
        resposta = request.make_response(conteudo, headers=[
            ("Content-Type", "application/pdf"), ("Content-Length", str(len(conteudo))),
            ("Content-Disposition", content_disposition(nome, "inline"))])
        resposta = self._gz_privado(resposta, csp="default-src 'none'; frame-ancestors 'none'")
        # a porta repõe a CSP da página na volta; a marca faz ela manter a do arquivo
        resposta.headers["X-Gz-Politica"] = "1"
        return resposta

    @http.route(SAIDA + "/<string:ref>/anexar", type="http", auth="user", website=False,
                sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_saida_anexar(self, ator, ref, ato=None, **kw):
        termo = self._gz_saida_termo(ator, ref)
        if not termo:
            return self._gz_neutro()
        destino = "%s/%d" % (SAIDA, termo.id)
        arquivo = request.httprequest.files.get("arquivo")
        bruto, nome = b"", ""
        if arquivo and arquivo.filename:
            bruto = arquivo.read(ARQUIVO_MAXIMO + 1)
            nome = arquivo.filename
        # SEG-2 (dono, 24/11 15:34): o print opcional da mensagem do pedido (WhatsApp, data a
        # confirmar pelo gestor)
        imagem = request.httprequest.files.get("print_whatsapp")
        print_bruto, print_nome = b"", ""
        if imagem and imagem.filename:
            print_bruto = imagem.read(ARQUIVO_MAXIMO + 1)
            print_nome = imagem.filename
        if len(bruto) > ARQUIVO_MAXIMO or len(print_bruto) > ARQUIVO_MAXIMO:
            return self._gz_ir(destino, erro="grande")
        resultado = self._gz_saida_env(ator)._gz_anexar(ator, termo, bruto, nome, ato,
                                                        print_bruto=print_bruto,
                                                        print_nome=print_nome)
        if resultado["ok"]:
            return self._gz_depois(resultado, destino, "saida_concluida")
        return self._gz_mensagem(ator, resultado["erro"], destino)

    @http.route(SAIDA + "/<string:ref>/cooperativa", type="http", auth="user", website=False,
                sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_saida_cooperativa(self, ator, ref, ato=None, volta=None, **kw):
        termo = self._gz_saida_termo(ator, ref)
        if not termo:
            return self._gz_neutro()
        destino = AREA if volta == "lista" else "%s/%d" % (SAIDA, termo.id)
        resultado = self._gz_saida_env(ator)._gz_avisei(ator, termo, ato)
        if resultado["ok"]:
            return self._gz_depois(resultado, destino, "saida_cooperativa")
        return self._gz_mensagem(ator, resultado["erro"], destino)

    @http.route(SAIDA + "/<string:ref>/descartar", type="http", auth="user", website=False,
                sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_saida_descartar(self, ator, ref, ato=None, **kw):
        termo = self._gz_saida_termo(ator, ref)
        if not termo:
            return self._gz_neutro()
        resultado = self._gz_saida_env(ator)._gz_descartar(ator, termo, ato)
        if resultado["ok"]:
            return self._gz_depois(resultado, SAIDA, "saida_descartado")
        return self._gz_mensagem(ator, resultado["erro"], "%s/%d" % (SAIDA, termo.id))

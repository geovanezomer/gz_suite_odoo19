# -*- coding: utf-8 -*-
"""Onda 4 · O4B (25/11/2026): as rotas das duas portas a partir da PESSOA e o código da folha.

* `GET /recepcao/contratos/familia/<titular>/cancelar` — "Cancelar o contrato" da ficha: a tela da
  saída já no cancelamento deste titular, com "O que vai acontecer" (`gz.recepcao.saida.
  _gz_o4b_cancelar`). O resto é o fluxo da FR14.
* `GET|POST /recepcao/contratos/familia/<titular>/voltar` — "Voltar a ser associado" do titular
  encerrado: o formulário pré-preenchido (GET) e o envio (POST), pelo "Contrato novo" de sempre.
* `GET|POST /recepcao/contratos/voltar` — a mesma porta pela busca do CPF (POST: o CPF nunca vai
  para o endereço nem para o registro).
* `POST …/saida/<termo>/anexar` e `POST …/contrato/<pedido>/anexar-papel` — o papel assinado com o
  CÓDIGO da folha (C6, `o4b_papel.py`).

Toda rota passa pela MESMA porta (`porta`) e lê a família pelo domínio da unidade
(`gz.recepcao.porta._gz_familia`): id forjado, de outra unidade ou de ninguém dá o 404 neutro.
Funciona sem JavaScript.
"""
from odoo import http
from odoo.http import request

from .acoes import ARQUIVO_MAXIMO, politica_camera
from .area import AREA, CAMPO_CPF_INTEIRO, _numero, porta
from .contrato import CAMPOS_DEPENDENTE, FOTOS, _texto
from .familia import FAMILIA, GzRecepcaoFamiliaCtl
from .saida import SAIDA

VOLTAR = AREA + "/voltar"
CAMPOS_DO_ANTIGO = ("nascimento", "cpf", "parentesco", "nome_mae", "nome_pai")


class GzRecepcaoO4bCtl(GzRecepcaoFamiliaCtl):

    # ── Cancelar o contrato, a partir da pessoa ────────────────────────
    @http.route(FAMILIA + "/<string:ref>/cancelar", type="http", auth="user", website=False,
                sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_o4b_cancelar(self, ator, ref, **kw):
        titular = self._gz_fam(ator, ref)
        if not titular or not titular.ativo:
            return self._gz_neutro()
        # a tela mostra o CPF inteiro do titular: o mesmo teto e o mesmo registro da ficha (FR6)
        excesso = self._gz_teto(ator, "abriu_pedido")
        if excesso:
            return excesso
        self._gz_log()._gz_registrar("abriu_pedido", empresa=ator.unidade, campo=CAMPO_CPF_INTEIRO)
        v, achado, o4b = self._gz_saida_env(ator)._gz_o4b_cancelar(ator.unidade, titular)
        resposta = self._gz_saida_pagina(ator, v=v, achado=achado)
        resposta.qcontext["o4b"] = o4b
        return resposta

    # ── Voltar a ser associado ─────────────────────────────────────────
    def _gz_voltar_env(self, ator):
        return self._gz_ambiente(ator)["gz.recepcao.voltar"]

    def _gz_voltar_pagina(self, ator, titular=None, erro="", v=None, cpf=""):
        Voltar = self._gz_voltar_env(ator)
        formulario = Voltar._gz_form(ator.unidade, titular) if titular else None
        if formulario and v:
            # a volta de um erro: o que a recepcionista digitou (a identidade continua do cadastro)
            formulario["dados"] = dict(formulario["dados"], **{
                k: x for k, x in v.get("dados", {}).items() if k in formulario["dados"]
                and k not in ("nome", "cpf")})
            marcados = set(v.get("escolhidos") or [])
            for item in formulario["dependentes"]:
                item["marcado"] = item["pode"] and item["id"] in marcados
        unidade = ator.unidade
        return politica_camera(request.render("gz_portal_recepcao.o4b_voltar", self._gz_valores(
            ator, t=formulario, erro=erro, cpf=cpf,
            convenios=[{"id": c.id, "nome": c._gz_adesao_nome_publico() or c.name}
                       for c in Voltar._gz_convenios(unidade)],
            tipos_documento=self._gz_tipos_documento(), parentescos=self._gz_parentescos(),
            novos=(v or {}).get("novos") or [], hoje=unidade._gz_hoje().isoformat(),
            filiacao=bool(unidade.sudo().gz_filiacao_obrigatoria), rascunho_novo=False,
            titulo="Voltar a ser associado · Gestão de Contratos")))

    @staticmethod
    def _gz_tipos_documento():
        from ..models.contrato_dependentes import TIPOS_DOCUMENTO
        return TIPOS_DOCUMENTO

    @staticmethod
    def _gz_parentescos():
        from odoo.addons.gz_clinica_adesao.models.adesao import PARENTESCO
        return PARENTESCO

    @http.route(VOLTAR, type="http", auth="user", website=False, sitemap=False,
                methods=["GET", "POST"])
    @porta()
    def gz_rc_o4b_voltar_cpf(self, ator, **kw):
        if request.httprequest.method == "GET":
            return self._gz_voltar_pagina(ator)
        cpf = _texto(request.httprequest.form.get("cpf"), 20)
        excesso = self._gz_teto(ator, "buscou")
        if excesso:
            return excesso
        self._gz_log()._gz_registrar("buscou", empresa=ator.unidade)
        self._gz_log()._gz_registrar("voltar_buscou", empresa=ator.unidade)
        achado = self._gz_voltar_env(ator)._gz_achar(ator.unidade, cpf)
        if achado["erro"]:
            return self._gz_voltar_pagina(ator, erro=achado["erro"], cpf=cpf)
        return self._gz_voltar_pagina(ator, titular=achado["titular"])

    @http.route(FAMILIA + "/<string:ref>/voltar", type="http", auth="user", website=False,
                sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_o4b_voltar(self, ator, ref, ato=None, **kw):
        titular = self._gz_fam(ator, ref)
        if not titular or titular.ativo:
            return self._gz_neutro()
        Voltar = self._gz_voltar_env(ator)
        impedimento = Voltar._gz_impedimento(ator.unidade, titular)
        if impedimento:
            return self._gz_voltar_pagina(ator, erro=impedimento)
        if request.httprequest.method == "GET":
            excesso = self._gz_teto(ator, "abriu_pedido")
            if excesso:
                return excesso
            self._gz_log()._gz_registrar("abriu_pedido", empresa=ator.unidade,
                                         campo=CAMPO_CPF_INTEIRO)
            return self._gz_voltar_pagina(ator, titular=titular)
        formulario = request.httprequest.form
        escolhidos = [n for n in (_numero(x) for x in formulario.getlist("volta")[:20]) if n]
        por_dependente = {}
        for vinculo_id in escolhidos:
            por_dependente[vinculo_id] = {
                campo: _texto(formulario.get("dv_%d_%s" % (vinculo_id, campo)), 120)
                for campo in CAMPOS_DO_ANTIGO}
        novos = self._gz_novos_do_form(formulario)
        fotos = {}
        for campo in FOTOS:
            bruto = self._gz_foto_do_form(campo)
            if bruto:
                fotos[campo] = bruto
        papel = formulario.get("modo") == "papel"
        offline = formulario.get("offline") == "1"
        v = {"dados": {k: _texto(formulario.get(k)) for k in (
            "sexo", "email", "tipo_documento", "convenio", "cep", "endereco", "numero",
            "complemento", "bairro", "cidade", "uf", "uc", "celular", "nascimento")},
            "escolhidos": escolhidos, "novos": novos}
        if papel and not offline:
            erro = ("Para imprimir o termo e assinar em papel, marque \"A pessoa não tem celular e "
                    "e-mail disponível no momento\".")
        elif not papel and formulario.get("revisado") != "1":
            erro = "Revise os dados com a pessoa antes de enviar (marque \"Revisei os dados com a pessoa\")."
        else:
            resultado = Voltar._gz_enviar(ator, titular, formulario, escolhidos, por_dependente,
                                          novos, fotos, ato, papel=papel)
            if resultado.get("ok") and resultado.get("pedido"):
                extra = {"imprimir": "1"} if papel and not resultado.get("repetido") else {}
                return self._gz_ir(AREA + "/contrato/%d" % resultado["pedido"].id,
                                   "repetido" if resultado.get("repetido") else None, **extra)
            erro = resultado.get("erro") or "Não deu para salvar. Recarregue a página e tente de novo."
        return self._gz_voltar_pagina(ator, titular=titular, erro=erro, v=v)

    @staticmethod
    def _gz_novos_do_form(formulario):
        """Os dependentes NOVOS (que não estavam no contrato anterior): os blocos de sempre do
        Contrato novo (`dep_*`)."""
        listas = {campo: formulario.getlist("dep_%s" % campo) for campo in CAMPOS_DEPENDENTE}
        quantos = max([len(valores) for valores in listas.values()] + [0])
        novos = []
        for posicao in range(min(quantos, 10)):
            dependente = {campo: _texto(listas[campo][posicao] if posicao < len(listas[campo])
                                        else "") for campo in CAMPOS_DEPENDENTE}
            if any(valor for campo, valor in dependente.items() if campo != "parentesco"):
                dependente["parentesco"] = dependente["parentesco"] or "outro"
                novos.append(dependente)
        return novos

    # ── C6: o papel assinado com o código da folha ─────────────────────
    @http.route()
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
        imagem = request.httprequest.files.get("print_whatsapp")
        print_bruto, print_nome = b"", ""
        if imagem and imagem.filename:
            print_bruto = imagem.read(ARQUIVO_MAXIMO + 1)
            print_nome = imagem.filename
        if len(bruto) > ARQUIVO_MAXIMO or len(print_bruto) > ARQUIVO_MAXIMO:
            return self._gz_ir(destino, erro="grande")
        resultado = self._gz_saida_env(ator)._gz_anexar(
            ator, termo, bruto, nome, ato, print_bruto=print_bruto, print_nome=print_nome,
            codigo_folha=_texto(request.httprequest.form.get("codigo_folha"), 20))
        if resultado["ok"]:
            return self._gz_depois(resultado, destino, "saida_concluida")
        return self._gz_mensagem(ator, resultado["erro"], destino)

    @http.route()
    @porta()
    def gz_rc_contrato_anexar_papel(self, ator, ref, ato=None, **kw):
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_saiu(ator, ref)
        arquivo = request.httprequest.files.get("arquivo")
        bruto, nome = b"", ""
        if arquivo and arquivo.filename:
            bruto = arquivo.read(ARQUIVO_MAXIMO + 1)
            nome = arquivo.filename
        if len(bruto) > ARQUIVO_MAXIMO:
            return self._gz_ir(AREA + "/contrato/%d" % pedido.id, erro_papel="grande")
        resultado = self._gz_ambiente(ator)["gz.recepcao.contrato"]._gz_anexar_papel(
            ator, pedido, bruto, nome, ato,
            codigo_folha=_texto(request.httprequest.form.get("codigo_folha"), 20))
        if resultado["ok"]:
            return self._gz_depois(resultado, AREA + "/contrato/%d" % pedido.id, "papel_anexado")
        return request.render("gz_portal_recepcao.mensagem", self._gz_valores(
            ator, texto=resultado["erro"], voltar=AREA + "/contrato/%d" % pedido.id))

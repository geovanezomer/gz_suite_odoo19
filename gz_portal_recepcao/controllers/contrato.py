# -*- coding: utf-8 -*-
"""O "Contrato novo" na Gestão de Contratos (F14/F15; obra 0811: o nome do menu — D-V1 — e os 3
passos Titular · Dependentes · Assinatura — D-V9): o formulário, a revisão, "Enviar pelo WhatsApp e
e-mail" e a tela de acompanhamento até a assinatura ("Não chegou? Reenviar" e depois "Conferir e
aprovar agora").

A tela NUNCA mostra o código nem guarda a sessão de assinatura: a pessoa abre o link no celular
dela, recebe o código, revisa e assina (`gz.recepcao.contrato`). Os 3 passos são um formulário só
(sem JS, aparecem um embaixo do outro). Obra 0811, item 4: a busca do CEP vai pelo SERVIDOR (`POST
/recepcao/contratos/cep`) — a página do contrato volta à CSP de toda a área (sem o ViaCEP).
"""
import base64
import binascii
import re

from odoo import http
from odoo.http import content_disposition, request

from ..models.contrato_dependentes import TIPOS_DOCUMENTO
from odoo.addons.gz_clinica_adesao.models.adesao import PARENTESCO

from .acoes import ARQUIVO_MAXIMO, GzRecepcaoAcoes, politica_camera
from .area import AREA, porta

CAMPOS_TITULAR = ("nome", "nascimento", "sexo", "email", "cep", "endereco", "numero",
                  "complemento", "bairro", "cidade", "uf", "uc", "tipo_documento")
CAMPOS_DEPENDENTE = ("nome", "data_nascimento", "parentesco", "cpf", "nome_mae", "nome_pai")
FOTOS = ("foto_conta", "foto_documento", "foto_documento_verso")
_DATA_URL = re.compile(r"^data:[a-z/+.-]+;base64,")
#: FR9: o erro do "Anexar" que volta pela tela (o arquivo nem chegou ao servidor)
ERRO_PAPEL = {"grande": "O arquivo é grande demais. Tire a foto de novo, mais de perto, ou envie "
                        "um PDF menor."}


def _texto(valor, limite=200):
    return valor.strip()[:limite] if isinstance(valor, str) else ""


class GzRecepcaoContratoCtl(GzRecepcaoAcoes):

    def _gz_form_valores(self, ator, dados=None, dependentes=None, fotos=None, erro=""):
        env = self._gz_ambiente(ator)
        Contrato = env["gz.recepcao.contrato"]
        unidade = ator.unidade
        partes = unidade._gz_rc_dica_partes("contrato")
        return self._gz_valores(
            ator, convenios=[{"id": c.id, "nome": c._gz_adesao_nome_publico()}
                             for c in Contrato._gz_convenios(unidade)],
            dados=dados or {}, dependentes=dependentes or [], fotos=fotos or {}, erro=erro,
            parentescos=PARENTESCO, tipos_documento=TIPOS_DOCUMENTO,
            hoje=unidade._gz_hoje().isoformat(), filiacao=bool(unidade.sudo().gz_filiacao_obrigatoria),
            dica=partes[0], dica_negrito=partes[1], dica_depois=partes[2],
            titulo="Contrato novo · Gestão de Contratos")

    @http.route(AREA + "/contrato/novo", type="http", auth="user", website=False, sitemap=False,
                methods=["GET", "POST"])
    @porta()
    def gz_rc_contrato_novo(self, ator, ato=None, **kw):
        if request.httprequest.method == "GET":
            return politica_camera(request.render("gz_portal_recepcao.contrato_form",
                                                  self._gz_form_valores(ator)))
        formulario = request.httprequest.form
        dados = {campo: _texto(formulario.get(campo)) for campo in CAMPOS_TITULAR}
        dados.update(cpf=_texto(formulario.get("cpf"), 20), celular=_texto(formulario.get("celular"), 30),
                     convenio=_texto(formulario.get("convenio"), 12),
                     sem_email=formulario.get("sem_email") == "1",
                     motivo_email=_texto(formulario.get("motivo_email")),
                     # FR9: "A pessoa não tem celular e e-mail disponível no momento"
                     offline=formulario.get("offline") == "1")
        papel = formulario.get("modo") == "papel"
        listas = {campo: formulario.getlist("dep_%s" % campo) for campo in CAMPOS_DEPENDENTE}
        quantos = max([len(valores) for valores in listas.values()] + [0])
        dependentes = []
        for posicao in range(min(quantos, 20)):
            dependente = {campo: _texto(listas[campo][posicao] if posicao < len(listas[campo])
                                        else "") for campo in CAMPOS_DEPENDENTE}
            # obra 0811 (dono, 12:53): o parentesco NÃO é obrigatório — vem "Outro vínculo" e a
            # recepção troca se houver; vazio ou ausente = "outro" (fora da seleção: a validação
            # de sempre recusa). O bloco vazio continua vazio (o parentesco sozinho não conta).
            if any(valor for campo, valor in dependente.items() if campo != "parentesco"):
                dependente["parentesco"] = dependente["parentesco"] or "outro"
                dependentes.append(dependente)
        fotos, fotos_b64 = {}, {}
        for campo in FOTOS:
            bruto = self._gz_foto_do_form(campo)
            if bruto:
                fotos[campo] = bruto
                fotos_b64[campo] = base64.b64encode(bruto).decode()
        erro = ""
        if papel and not dados["offline"]:
            erro = ("Para imprimir o termo e assinar em papel, marque \"A pessoa não tem celular e "
                    "e-mail disponível no momento\".")
        elif not papel and formulario.get("revisado") != "1":
            erro = "Revise os dados com a pessoa antes de enviar (marque \"Revisei os dados com a pessoa\")."
        else:
            titular = {chave: dados[chave] for chave in CAMPOS_TITULAR}
            if dados["sem_email"]:
                titular["email"] = ""
            for campo in FOTOS:
                titular.pop(campo, None)
            try:
                convenio_id = int(dados["convenio"]) if dados["convenio"].isdigit() else 0
            except ValueError:
                convenio_id = 0
            resultado = self._gz_ambiente(ator)["gz.recepcao.contrato"]._gz_criar(
                ator, convenio_id, dados["cpf"], dados["celular"], titular,
                dados["motivo_email"] if dados["sem_email"] else None, dependentes, fotos, ato,
                papel=papel)
            if resultado["ok"] and resultado.get("pedido"):
                extra = {"imprimir": "1"} if papel and not resultado["repetido"] else {}
                return self._gz_ir(AREA + "/contrato/%d" % resultado["pedido"].id,
                                   "repetido" if resultado["repetido"] else None, **extra)
            erro = resultado["erro"] or "Não deu para salvar. Recarregue a página e tente de novo."
        return politica_camera(request.render(
            "gz_portal_recepcao.contrato_form",
            self._gz_form_valores(ator, dados, dependentes, fotos_b64, erro)))

    def _gz_foto_do_form(self, campo):
        """A foto: o arquivo (câmera ou galeria) ou a que voltou na página (base64)."""
        arquivo = request.httprequest.files.get(campo)
        if arquivo and arquivo.filename:
            bruto = arquivo.read(ARQUIVO_MAXIMO + 1)
            return bruto if 0 < len(bruto) <= ARQUIVO_MAXIMO else b""
        texto = request.httprequest.form.get("%s_b64" % campo) or ""
        texto = _DATA_URL.sub("", texto.strip())
        if not texto or len(texto) > ARQUIVO_MAXIMO * 4 // 3 + 4:
            return b""
        try:
            return base64.b64decode(texto, validate=True)
        except (binascii.Error, ValueError):
            return b""

    # ── o acompanhamento ───────────────────────────────────────────────
    @http.route(AREA + "/contrato/<string:ref>", type="http", auth="user", website=False,
                sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_contrato_acompanhar(self, ator, ref, **kw):
        pedido = self._gz_ped(ator, ref, historico=True)
        if not pedido:
            return self._gz_neutro()
        env = self._gz_ambiente(ator)
        situacao = env["gz.recepcao.contrato"]._gz_situacao(pedido)
        # Q3 (obra 0811): os avisos da conferência (o servidor calcula — ex.: o celular que outro
        # cadastro também usa) aparecem já no acompanhamento, enquanto não assinou
        avisos = [] if situacao.get("assinou") else env["gz.recepcao.consulta"]._gz_alertas(
            pedido, sem_fotos=True)
        return politica_camera(request.render("gz_portal_recepcao.contrato_acompanhar",
                                              self._gz_valores(
            ator, situacao=situacao, pedido_id=pedido.id, numero=pedido.name, avisos=avisos,
            imprimir=kw.get("imprimir") == "1" and situacao.get("papel"),
            erro=kw.get("erro_papel") and ERRO_PAPEL.get(kw["erro_papel"], "") or "",
            titulo="%s · Gestão de Contratos" % pedido.name)))

    # ── FR9: a assinatura em papel (offline) ───────────────────────────
    @http.route(AREA + "/contrato/<string:ref>/termo-papel", type="http", auth="user",
                website=False, sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_contrato_termo_papel(self, ator, ref, **kw):
        """O PDF do termo para imprimir (com a folha de assinatura à mão)."""
        pedido = self._gz_ped(ator, ref, historico=True)
        if not pedido or not pedido._gz_rc_pode_papel():
            return self._gz_neutro()
        excesso = self._gz_teto(ator, "imprimiu_termo_papel")
        if excesso:
            return excesso
        conteudo, nome = self._gz_ambiente(ator)["gz.recepcao.contrato"]._gz_termo_papel_pdf(
            ator, pedido)
        if not conteudo:
            return self._gz_neutro()
        resposta = request.make_response(conteudo, headers=[
            ("Content-Type", "application/pdf"), ("Content-Length", str(len(conteudo))),
            ("Content-Disposition", content_disposition(nome, "inline"))])
        return self._gz_privado(resposta, csp="default-src 'none'; frame-ancestors 'none'")

    @http.route(AREA + "/contrato/<string:ref>/anexar-papel", type="http", auth="user",
                website=False, sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_contrato_anexar_papel(self, ator, ref, ato=None, **kw):
        """"Anexar termo assinado (foto ou PDF)": o termo assinado em papel → "Para conferir"."""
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
            ator, pedido, bruto, nome, ato)
        if resultado["ok"]:
            return self._gz_depois(resultado, AREA + "/contrato/%d" % pedido.id, "papel_anexado")
        return request.render("gz_portal_recepcao.mensagem", self._gz_valores(
            ator, texto=resultado["erro"], voltar=AREA + "/contrato/%d" % pedido.id))

    @http.route(AREA + "/contrato/<string:ref>/situacao", type="http", auth="user",
                website=False, sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_contrato_situacao(self, ator, ref, **kw):
        pedido = self._gz_ped(ator, ref, historico=True)
        if not pedido:
            return self._gz_neutro()
        situacao = self._gz_ambiente(ator)["gz.recepcao.contrato"]._gz_situacao(pedido)
        return request.make_json_response({"assinou": situacao["assinou"],
                                           "conferir": situacao["conferir"],
                                           "codigo": situacao["codigo"]})

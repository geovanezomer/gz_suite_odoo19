# -*- coding: utf-8 -*-
"""Obra 2011, onda 4 (O4A): as rotas da PORTA ÚNICA na ficha da família (`models/porta_unica.py`).

* o "Editar contrato" recortado pela intenção (`?intencao=dados|incluir|trocar|conta_luz`): a mesma
  rota e o mesmo formulário de sempre; o servidor diz o que fica aberto (`_gz_recorte`) e a
  intenção volta num campo oculto entre a revisão e a confirmação;
* `GET|POST /familia/<titular>/virar_titular/<dependente>` — "Virar titular" (O2C, D4);
* `GET|POST /familia/<titular>/sair_proprio/<dependente>` — "Sair do convênio (assinado por ele)"
  (Q49, obra 0512): a prévia e o termo de exclusão que o PRÓPRIO dependente adulto assina;
* `GET|POST /familia/<titular>/mudar_titular/<dependente>` — "Mudar de titular" (O2C, S8; Q44 da
  obra 0512: volta para a RECEPÇÃO, desfazendo a F3.4 da obra 2811): o CPF do novo titular vai por
  POST, nunca na URL; a prévia do núcleo e, confirmado, `gz_mudar_titular`;
* `GET /familia/<titular>/cooperativa` — "Trocar de cooperativa" vira registro "a conferir" do
  gestor (O5B: só o gestor troca, no Odoo);
* `GET /contrato/novo?livre=<vínculo>` — o Contrato novo já preenchido para quem está "sem
  titular" e vai virar titular (O2A).

Tudo pela MESMA porta (`porta`; a varredura `test_r1_porta`): família pelo vínculo do titular da
unidade, a pessoa conferida como desta família; o resto, o 404 neutro. Folha nova da cadeia (o Odoo
19 junta as folhas da mesma raiz: `odoo/http.py`, `_generate_routing_rules`)."""
from odoo import http
from odoo.http import request

from .area import AREA, _numero, porta
from .contrato import _texto
from .familia import ERRO_ARQUIVO, FAMILIA, FEITOS, GzRecepcaoFamiliaCtl

FEITOS.update({
    "mudou_titular": "Pronto: a pessoa passou para esta família (sem gastar troca da família de "
                     "antes). Confira a mensalidade com o titular.",
    # Q44 (obra 0512): o termo de inclusão da família nova nasceu e vai para o NOVO titular assinar
    "mudou_titular_termo": "Pronto: a pessoa passou para esta família (sem gastar troca da "
                           "família de antes). O termo de inclusão vai para este "
                           "titular assinar (\"Contratos desta família\"). Confira a mensalidade "
                           "com ele.",
})


class GzRecepcaoPortaUnicaCtl(GzRecepcaoFamiliaCtl):

    # ── o "Editar contrato" recortado pela intenção ────────────────────
    @staticmethod
    def _gz_intencao():
        if request.httprequest.method == "POST":
            valor = request.httprequest.form.get("intencao")
        else:
            valor = request.httprequest.args.get("intencao")
        return valor if isinstance(valor, str) and len(valor) <= 20 else ""

    def _gz_editar_valores(self, ator, vinculo, dados=None, existentes=None, novos=None, erro="",
                           versao=None, foto=b"", conta_no_nome=False):
        intencao = self._gz_intencao()
        if intencao == "incluir" and not novos and request.httprequest.method == "GET":
            # "Incluir dependente": o primeiro bloco já aberto (um toque a menos; vazio, não conta)
            novos = [{}]
        valores = super()._gz_editar_valores(
            ator, vinculo, dados=dados, existentes=existentes, novos=novos, erro=erro,
            versao=versao, foto=foto, conta_no_nome=conta_no_nome)
        Editar = self._gz_ambiente(ator)["gz.recepcao.editar"]
        recorte = Editar._gz_recorte(vinculo, intencao, valores.get("form"), erro=erro,
                                     novos=novos, existentes=existentes)
        valores["recorte"] = recorte
        if recorte:
            valores["titulo"] = "%s · Gestão de Contratos" % recorte["titulo"]
        return valores

    @http.route()
    @porta()
    def gz_rc_editar(self, ator, ref, etapa=None, ato=None, versao=None, **kw):
        """A revisão diz o limite do plano (glossário): "trocas: restam N" depois desta mudança. A prévia do núcleo não muda (a fotografia da
        onda 3 continua igual): a frase é acrescentada só na página."""
        resposta = super().gz_rc_editar(ref=ref, etapa=etapa, ato=ato, versao=versao, **kw)
        if getattr(resposta, "is_qweb", False) \
                and resposta.template == "gz_portal_recepcao.editar_confirmar":
            previa = resposta.qcontext.get("previa")
            vinculo = self._gz_ambiente(ator)["gz.recepcao.editar"]._gz_vinculo(
                ator, _numero(ref))
            if isinstance(previa, dict) and vinculo:
                resposta.qcontext["previa"] = dict(previa, vagas=self._gz_fam_env(
                    ator)._gz_vagas_substituicao(vinculo, gastas=previa.get("trocas") or 0))
        return resposta

    # ── Virar titular (O2C, D4) ────────────────────────────────────────
    @http.route(FAMILIA + "/<string:ref>/virar_titular/<string:pessoa>", type="http",
                auth="user", website=False, sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_familia_virar_titular(self, ator, ref, pessoa, ato=None, conferiu=None, cpf=None,
                                    versao=None, **kw):
        titular = self._gz_fam(ator, ref)
        Familia = self._gz_fam_env(ator)
        vinculo = Familia._gz_pessoa(titular, _numero(pessoa)) if titular else titular
        if not vinculo or not titular.ativo or vinculo == titular or not vinculo.ativo \
                or vinculo.tipo_titularidade != "dependente":
            return self._gz_neutro()
        erro = ""
        if request.httprequest.method == "POST":
            resultado = self._gz_saida_do_proprio(
                Familia._gz_virar_titular, ator, titular, vinculo, conferiu, cpf, ato, versao)
            if resultado["ok"]:
                if resultado["repetido"]:
                    return self._gz_ir("%s/%d" % (FAMILIA, titular.id), "repetido")
                return self._gz_ir("%s/saida/%d" % (AREA, resultado["termo"].id), "saida_salvo",
                                   imprimir="1")
            erro = resultado["erro"]
        return request.render("gz_portal_recepcao.familia_virar_titular", self._gz_valores(
            ator, j=Familia._gz_janela_virar_titular(ator.unidade, titular, vinculo), erro=erro,
            cpf=(cpf or "")[:14] if isinstance(cpf, str) else "",
            acao="%s/%d/virar_titular/%d" % (FAMILIA, titular.id, vinculo.id),
            voltar="%s/%d?pessoa=%d" % (FAMILIA, titular.id, vinculo.id),
            titulo="Virar titular · Gestão de Contratos"))

    # ── Sair do convênio (assinado por ele) (Q49, obra 0512) ───────────
    @http.route(FAMILIA + "/<string:ref>/sair_proprio/<string:pessoa>", type="http",
                auth="user", website=False, sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_familia_sair_proprio(self, ator, ref, pessoa, ato=None, conferiu=None, cpf=None,
                                   versao=None, **kw):
        titular = self._gz_fam(ator, ref)
        Familia = self._gz_fam_env(ator)
        vinculo = Familia._gz_pessoa(titular, _numero(pessoa)) if titular else titular
        if not vinculo or not titular.ativo or vinculo == titular or not vinculo.ativo \
                or vinculo.tipo_titularidade != "dependente":
            return self._gz_neutro()
        erro = ""
        if request.httprequest.method == "POST":
            resultado = self._gz_saida_do_proprio(
                Familia._gz_sair_proprio, ator, titular, vinculo, conferiu, cpf, ato, versao)
            if resultado["ok"]:
                if resultado["repetido"]:
                    return self._gz_ir("%s/%d" % (FAMILIA, titular.id), "repetido")
                return self._gz_ir("%s/saida/%d" % (AREA, resultado["termo"].id), "saida_salvo",
                                   imprimir="1")
            erro = resultado["erro"]
        return request.render("gz_portal_recepcao.familia_sair_proprio", self._gz_valores(
            ator, j=Familia._gz_janela_sair_proprio(ator.unidade, titular, vinculo), erro=erro,
            cpf=(cpf or "")[:14] if isinstance(cpf, str) else "",
            acao="%s/%d/sair_proprio/%d" % (FAMILIA, titular.id, vinculo.id),
            voltar="%s/%d?pessoa=%d" % (FAMILIA, titular.id, vinculo.id),
            titulo="Sair do convênio · Gestão de Contratos"))

    def _gz_saida_do_proprio(self, metodo, ator, titular, vinculo, conferiu, cpf, ato, versao):
        """O POST do "Virar titular" e do "Sair do convênio (assinado por ele)": o "conferi" e,
        quando a janela pede (Q65), o CPF e a foto do documento (multipart). `versao`: a da prévia
        do motor que a tela mostrou (sem ela, o motor pede para abrir de novo)."""
        foto, grande = self._gz_arquivo("foto")
        if grande:
            return {"ok": False, "repetido": False, "erro": ERRO_ARQUIVO}
        return metodo(ator, titular, vinculo, conferiu if isinstance(conferiu, str) else "", ato,
                      cpf=cpf if isinstance(cpf, str) else "", foto=foto,
                      versao=versao if isinstance(versao, str) else "")

    # ── Mudar de titular (O2C, S8; Q44 da obra 0512: com a recepção) ───
    @http.route(FAMILIA + "/<string:ref>/mudar_titular/<string:pessoa>", type="http",
                auth="user", website=False, sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_familia_mudar_titular(self, ator, ref, pessoa, ato=None, etapa=None, cpf=None,
                                    presente=None, versao=None, **kw):
        titular = self._gz_fam(ator, ref)
        Familia = self._gz_fam_env(ator)
        vinculo = Familia._gz_pessoa(titular, _numero(pessoa)) if titular else titular
        if not vinculo or not titular.ativo or vinculo == titular or not vinculo.ativo \
                or vinculo.tipo_titularidade != "dependente":
            return self._gz_neutro()
        cpf = _texto(cpf, 20) if request.httprequest.method == "POST" else ""
        erro = ""
        if request.httprequest.method == "POST" and etapa == "confirmar":
            resultado = Familia._gz_mudar_titular(
                ator, titular, vinculo, cpf, presente if isinstance(presente, str) else "", ato,
                versao=versao if isinstance(versao, str) else "")
            if resultado["ok"]:
                if resultado["repetido"]:
                    return self._gz_ir("%s/%d" % (FAMILIA, titular.id), "repetido")
                entra = resultado["vinculo"]
                destino = Familia._gz_url(entra) or "%s/%d" % (FAMILIA, titular.id)
                destino, _sep, consulta = destino.partition("?")
                extra = {"pessoa": entra.id} if consulta else {}
                feito = "mudou_titular_termo" if resultado.get("termo") else "mudou_titular"
                return self._gz_ir(destino, feito=feito, **extra)
            erro = resultado["erro"]
        if request.httprequest.method == "POST":
            excesso = self._gz_teto(ator, "buscou")
            if excesso:
                return excesso
            self._gz_log()._gz_registrar("buscou", empresa=ator.unidade)
        janela = Familia._gz_janela_mudar_titular(ator.unidade, titular, vinculo, cpf=cpf)
        return request.render("gz_portal_recepcao.familia_mudar_titular", self._gz_valores(
            ator, j=janela, erro=erro or janela["recusa"], cpf=cpf,
            acao="%s/%d/mudar_titular/%d" % (FAMILIA, titular.id, vinculo.id),
            voltar="%s/%d?pessoa=%d" % (FAMILIA, titular.id, vinculo.id),
            titulo="Mudar de titular · Gestão de Contratos"))

    # ── Trocar de cooperativa: registro "a conferir" do gestor (O5B) ───
    @http.route(FAMILIA + "/<string:ref>/cooperativa", type="http", auth="user", website=False,
                sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_familia_cooperativa(self, ator, ref, **kw):
        titular = self._gz_fam(ator, ref)
        if not titular or not titular.ativo:
            return self._gz_neutro()
        from ..models.porta_unica import FRASE_COOPERATIVA
        return self._gz_gestor_pagina(ator, titular=titular, v={
            "motivo": "outro", "frase": FRASE_COOPERATIVA,
            "pessoa": titular.paciente_id.id})

    # ── o Contrato novo de quem está livre (Virar titular, O2A) ────────
    @http.route()
    @porta()
    def gz_rc_contrato_novo(self, ator, ato=None, **kw):
        resposta = super().gz_rc_contrato_novo(ato=ato, **kw)
        livre = _numero(kw.get("livre"))
        if request.httprequest.method != "GET" or livre is None or not resposta.is_qweb:
            return resposta
        dados = self._gz_fam_env(ator)._gz_contrato_novo_livre(ator.unidade, livre)
        if dados:
            resposta.qcontext["dados"] = dict(resposta.qcontext.get("dados") or {}, **dados)
            resposta.qcontext["rascunho_novo"] = False
        return resposta

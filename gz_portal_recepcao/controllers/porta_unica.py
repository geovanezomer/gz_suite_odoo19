# -*- coding: utf-8 -*-
"""Obra 2011, onda 4 (O4A): as rotas da PORTA ÚNICA na ficha da família (`models/porta_unica.py`).

* o "Editar contrato" recortado pela intenção (`?intencao=dados|incluir|trocar|conta_luz`): a mesma
  rota e o mesmo formulário de sempre; o servidor diz o que fica aberto (`_gz_recorte`) e a
  intenção volta num campo oculto entre a revisão e a confirmação;
* `GET|POST /familia/<titular>/virar_titular/<dependente>` — "Virar titular" (O2C, D4);
* `GET /familia/<titular>/mudar_titular[?pessoa=<dependente>]` — "Mudar de titular" vira registro
  do gestor (obra 2811, F3.4: saiu da linha do dependente; o gestor conclui no Odoo pelo assistente
  do núcleo). A tela antiga `/familia/<titular>/mudar_titular/<dependente>` (O2C, S8) redireciona
  para ela, com a pessoa já escolhida;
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
from .familia import FAMILIA, FEITOS, GzRecepcaoFamiliaCtl

FEITOS.update({
    "mudou_titular": "Pronto: a pessoa passou para esta família (sem gastar vaga de substituição "
                     "da família de antes). Confira a mensalidade com o titular.",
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
        """A revisão diz o limite do plano em palavras do associado: "vagas de substituição:
        restam N" depois desta mudança (glossário). A prévia do núcleo não muda (a fotografia da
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
    def gz_rc_familia_virar_titular(self, ator, ref, pessoa, ato=None, conferiu=None, **kw):
        titular = self._gz_fam(ator, ref)
        Familia = self._gz_fam_env(ator)
        vinculo = Familia._gz_pessoa(titular, _numero(pessoa)) if titular else titular
        if not vinculo or not titular.ativo or vinculo == titular or not vinculo.ativo \
                or vinculo.tipo_titularidade != "dependente":
            return self._gz_neutro()
        erro = ""
        if request.httprequest.method == "POST":
            resultado = Familia._gz_virar_titular(
                ator, titular, vinculo, conferiu if isinstance(conferiu, str) else "", ato)
            if resultado["ok"]:
                if resultado["repetido"]:
                    return self._gz_ir("%s/%d" % (FAMILIA, titular.id), "repetido")
                return self._gz_ir("%s/saida/%d" % (AREA, resultado["termo"].id), "saida_salvo",
                                   imprimir="1")
            erro = resultado["erro"]
        return request.render("gz_portal_recepcao.familia_virar_titular", self._gz_valores(
            ator, j=Familia._gz_janela_virar_titular(ator.unidade, titular, vinculo), erro=erro,
            acao="%s/%d/virar_titular/%d" % (FAMILIA, titular.id, vinculo.id),
            voltar="%s/%d?pessoa=%d" % (FAMILIA, titular.id, vinculo.id),
            titulo="Virar titular · Gestão de Contratos"))

    # ── Mudar de titular: registro do gestor (obra 2811, F3.4; antes O2C, S8) ───
    @http.route(FAMILIA + "/<string:ref>/mudar_titular", type="http", auth="user",
                website=False, sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_familia_mudar_titular_gestor(self, ator, ref, pessoa=None, **kw):
        """O "Registrar para o gestor" com o motivo "outro" e a frase pronta (como a troca de
        cooperativa); `pessoa` (o vínculo do dependente, desta família) já vem escolhida."""
        titular = self._gz_fam(ator, ref)
        if not titular or not titular.ativo:
            return self._gz_neutro()
        from ..models.porta_unica import FRASE_MUDAR_TITULAR
        vinculo = self._gz_fam_env(ator)._gz_pessoa(titular, _numero(pessoa)) \
            if pessoa else titular.browse()
        return self._gz_gestor_pagina(ator, titular=titular, v={
            "motivo": "outro", "frase": FRASE_MUDAR_TITULAR,
            "pessoa": vinculo.paciente_id.id if vinculo else None})

    @http.route(FAMILIA + "/<string:ref>/mudar_titular/<string:pessoa>", type="http",
                auth="user", website=False, sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_familia_mudar_titular(self, ator, ref, pessoa, **kw):
        """A tela antiga (O2C, S8) congelada: vai ao registro do gestor com a pessoa escolhida (a
        regra do núcleo, `gz_mudar_titular`, fica para o gestor no Odoo). Nada se grava aqui."""
        titular = self._gz_fam(ator, ref)
        vinculo = self._gz_fam_env(ator)._gz_pessoa(titular, _numero(pessoa)) \
            if titular else titular
        if not vinculo or not titular.ativo:
            return self._gz_neutro()
        return self._gz_ir("%s/%d/mudar_titular" % (FAMILIA, titular.id), pessoa=vinculo.id)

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

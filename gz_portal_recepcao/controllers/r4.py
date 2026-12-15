# -*- coding: utf-8 -*-
"""As telas do R4 da Gestão de Contratos: **Registrar o pedido de desistência ou cancelamento** (A3;
F6: a área NÃO cancela nada — registra a data, a hora, o canal, quem atendeu e os 7 dias, e avisa o
gestor).

Toda rota passa pela MESMA porta (`porta`, de `area.py`; a varredura `test_r1_porta` reprova rota
sem ela). Duas etapas no servidor (funcionam sem JavaScript): "Revisar" (acha o contrato ou o pedido
DA UNIDADE pelo CPF e conta os 7 dias, sem gravar) e "Registrar" (o ato, com o código de ato). A
busca pelo CPF conta no teto das buscas (o mesmo da BUSCAR): o CPF não vai para o endereço nem para
o registro.
"""
from odoo import http
from odoo.http import request

from ..models.desistencia import CANAIS, TEXTO_CONCLUSAO
from .area import AREA, _numero, porta
from .contrato import _texto
from .correcao import GzRecepcaoCorrecaoCtl


class GzRecepcaoR4Ctl(GzRecepcaoCorrecaoCtl):

    def _gz_cancelamento_pagina(self, ator, erro="", valores=None):
        valores = dict({"cpf": "", "data": "", "hora": "", "canal": "",
                        "atendeu": ator.usuario.sudo().name or ""}, **(valores or {}))
        return request.render("gz_portal_recepcao.cancelamento_form", self._gz_valores(
            ator, erro=erro, v=valores, canais=CANAIS, conclusao=TEXTO_CONCLUSAO,
            hoje=ator.unidade._gz_hoje().isoformat(),
            titulo="Pedido de cancelamento · Gestão de Contratos"))

    @http.route(AREA + "/cancelamento", type="http", auth="user", website=False, sitemap=False,
                methods=["GET", "POST"])
    @porta()
    def gz_rc_cancelamento(self, ator, etapa=None, ato=None, **kw):
        if request.httprequest.method == "GET":
            return self._gz_cancelamento_pagina(ator)
        formulario = request.httprequest.form
        valores = {campo: _texto(formulario.get(campo)) for campo in
                   ("cpf", "data", "hora", "canal", "atendeu")}
        Desistencia = self._gz_ambiente(ator)["gz.recepcao.desistencia"]
        if etapa == "registrar":
            resultado = Desistencia._gz_registrar(ator, valores["cpf"], valores["data"],
                                                  valores["hora"], valores["canal"],
                                                  valores["atendeu"], ato)
            if resultado["ok"]:
                if resultado["repetido"]:
                    return self._gz_ir(AREA, "repetido")
                registro = resultado["registro"]
                return request.render("gz_portal_recepcao.cancelamento_registrado",
                                      self._gz_valores(
                                          ator, numero=registro.name,
                                          dentro=registro.dentro_7_dias,
                                          quando=registro._gz_quando_local(),
                                          conclusao=TEXTO_CONCLUSAO,
                                          titulo="Pedido registrado · Gestão de Contratos"))
            return self._gz_cancelamento_pagina(ator, erro=resultado["erro"], valores=valores)
        if etapa == "editar":
            return self._gz_cancelamento_pagina(ator, valores=valores)
        excesso = self._gz_teto(ator, "buscou")
        if excesso:
            return excesso
        self._gz_log()._gz_registrar("buscou", empresa=ator.unidade)
        previa = Desistencia._gz_previa(ator.unidade, valores["cpf"], valores["data"],
                                        valores["hora"], valores["canal"], valores["atendeu"])
        if previa["erro"]:
            return self._gz_cancelamento_pagina(ator, erro=previa["erro"], valores=valores)
        return request.render("gz_portal_recepcao.cancelamento_confirmar", self._gz_valores(
            ator, p=previa, v=valores, conclusao=TEXTO_CONCLUSAO,
            titulo="Pedido de cancelamento · Gestão de Contratos"))

    # ── Correção 1 da obra 0512 (REV-1): "Marcar resolvida" da divergência da remessa ────
    @http.route(AREA + "/remessa/<string:ref>/resolvida", type="http", auth="user",
                website=False, sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_divergencia_resolvida(self, ator, ref, ato=None, **kw):
        env = self._gz_ambiente(ator)
        linha = env["gz.recepcao.consulta"]._gz_divergencia_da_unidade(ator.unidade, _numero(ref))
        if not linha:
            return self._gz_neutro()
        resultado = env["gz.recepcao.saida"]._gz_resolver_divergencia(ator, linha, ato)
        if resultado["ok"]:
            return self._gz_depois(resultado, AREA, "divergencia_resolvida")
        return self._gz_mensagem(ator, resultado["erro"], AREA)

    # ── R4c: o "Sim" ao "Já enviou?" do lembrete manual de avisar a cooperativa ────
    @http.route(AREA + "/pedido/<string:ref>/cooperativa_avisada", type="http", auth="user",
                website=False, sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_cooperativa_avisada(self, ator, ref, ato=None, **kw):
        env = self._gz_ambiente(ator)
        pedido = env["gz.recepcao.consulta"]._gz_pedido_lembrete(ator.unidade, _numero(ref))
        if not pedido:
            return self._gz_neutro()
        resultado = env["gz.recepcao.acao"]._gz_avisei_cooperativa(ator, pedido, ato)
        if resultado["ok"]:
            return self._gz_depois(resultado, AREA, "cooperativa")
        return self._gz_mensagem(ator, resultado["erro"], AREA)

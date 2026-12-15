# -*- coding: utf-8 -*-
"""D5 (onda 2 do ciclo do contrato, O2D): a multa "A conferir pelo gestor" do termo de
cancelamento do balcão (V4, `saida.py`) também é multa EM ABERTO para a readesão.

O `gz_clinica` só enxerga a multa que virou evento (com a fatura). A do balcão espera a conferência
do gestor ANTES de ser faturada: sem isto, cancelar no balcão e readerir no dia seguinte esquecia a
multa ainda não conferida. Não bloqueia (dono, 24/11 19:09): a readesão conclui e a multa vai à
fila "a conferir" do gestor. Contribui no ponto `_gz_multas_a_conferir` do núcleo
(`gz_clinica/models/vinculo_multa_aberta.py`); o registro do gestor ("Multa de contrato anterior",
evento `multa_resolvida` depois do cancelamento) a cobre."""
from odoo import _, api, models

from .saida import _moeda


class GzRecepcaoVinculoMultaAberta(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    @api.model
    def _gz_multas_a_conferir(self, vinculos):
        pendencias = super()._gz_multas_a_conferir(vinculos)
        if not vinculos:
            return pendencias
        termos = self.env["gz.contrato"].sudo().search([
            ("vinculo_id", "in", vinculos.ids), ("gz_rc_saida", "=", "cancelamento"),
            ("gz_rc_saida_multa_estado", "=", "a_conferir")])
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        for termo in termos:
            # o registro do gestor que cobre esta multa é o feito DEPOIS do cancelamento
            cancelamento = Evento.search([("vinculo_id", "=", termo.vinculo_id.id),
                                          ("tipo", "=", "cancelamento")],
                                         order="id desc", limit=1)
            pendencias.append({
                "vinculo": termo.vinculo_id, "valor": termo.gz_rc_saida_multa or 0.0,
                "fatura": False, "depois_de": cancelamento.id or 0,
                "texto": _("multa de R$ %(v)s do termo de cancelamento %(t)s, a conferir pelo "
                           "gestor") % {"v": _moeda(termo.gz_rc_saida_multa), "t": termo.name}})
        return pendencias

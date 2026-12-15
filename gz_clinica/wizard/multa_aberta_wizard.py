# -*- coding: utf-8 -*-
""""Multa de contrato anterior" (onda 2, O2D; decisão D5 do dono): o gestor registra como a multa
em aberto de um contrato encerrado foi resolvida — quitada, parcelada ou perdoada, com motivo —
(a readesão já concluiu; dono, 24/11 19:09). A regra mora no modelo (`models/vinculo_multa_aberta.py`); o
assistente mostra o que está em aberto e pede a escolha e o motivo."""
from odoo import _, api, fields, models

from ..models.vinculo_multa_aberta import MULTA_RESOLUCOES


class GzClinicaMultaAbertaWizard(models.TransientModel):
    _name = "gz.clinica.multa.aberta.wizard"
    _description = "Multa de contrato anterior (readesão)"

    paciente_id = fields.Many2one("res.partner", "Pessoa", required=True, readonly=True,
                                  ondelete="cascade")
    convenio_id = fields.Many2one("res.partner", "Convênio", required=True, readonly=True,
                                  ondelete="cascade")
    em_aberto = fields.Text("Em aberto", compute="_compute_em_aberto",
                            help="A multa de contrato anterior que ainda não tem baixa nem "
                                 "registro do gestor.")
    resolucao = fields.Selection(MULTA_RESOLUCOES, "Situação", required=True,
                                 help="Quitada: foi paga (também fora do Odoo). Parcelada: há "
                                      "acordo de pagamento. Perdoada: a clínica não vai cobrar.")
    motivo = fields.Text("Motivo", required=True,
                         help="Fica no histórico do contrato encerrado e na ficha da pessoa.")

    @api.depends("paciente_id", "convenio_id")
    def _compute_em_aberto(self):
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        for assistente in self:
            pendencias = Vinculo.gz_multas_em_aberto(assistente.paciente_id,
                                                     assistente.convenio_id)
            assistente.em_aberto = "\n".join(p["texto"] for p in pendencias) or _(
                "Nada em aberto.")

    def action_confirmar(self):
        self.ensure_one()
        self.env["gz.clinica.paciente.convenio"].gz_resolver_multa_em_aberto(
            self.paciente_id, self.convenio_id, self.resolucao, self.motivo)
        return {"type": "ir.actions.act_window_close"}

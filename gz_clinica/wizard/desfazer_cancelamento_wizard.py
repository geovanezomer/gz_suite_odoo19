# -*- coding: utf-8 -*-
"""A janela "Desfazer cancelamento" (O5A, onda 5 — D6/C15): só o administrador do sistema.

Assistente fino: "o que vai acontecer" vem do servidor (`gz_previa_desfazer_cancelamento`, em
`models/vinculo_desfazer_cancelamento.py`), o motivo é obrigatório e "Sim, prosseguir" chama
`gz_desfazer_cancelamento`, que confere tudo de novo (quem, prazo, UC, família). "Não" fecha sem
gravar."""
from odoo import api, fields, models


class GzClinicaVinculoDesfazerCancelamentoWizard(models.TransientModel):
    _name = "gz.clinica.vinculo.desfazer.cancelamento.wizard"
    _description = "Desfazer cancelamento (engano): o que vai acontecer"

    vinculo_id = fields.Many2one("gz.clinica.paciente.convenio", "Contrato", required=True,
                                 readonly=True, ondelete="cascade")
    paciente_id = fields.Many2one(related="vinculo_id.paciente_id", string="Titular")
    texto = fields.Text("O que vai acontecer", compute="_compute_texto")
    erro = fields.Text("Não é possível", compute="_compute_texto")
    motivo = fields.Text("Motivo", help="Obrigatório. Fica no histórico do contrato (o evento "
                                        "\"cancelamento desfeito\") e na ficha do titular.")

    @api.depends("vinculo_id")
    def _compute_texto(self):
        for wiz in self:
            wiz.texto = wiz.erro = False
            if not wiz.vinculo_id:
                continue
            previa = wiz.vinculo_id.gz_previa_desfazer_cancelamento()
            wiz.texto = "\n".join("• %s" % linha for linha in previa["linhas"]) or False
            wiz.erro = previa["erro"] or False

    def action_sim(self):
        """"Sim, prosseguir": a regra do modelo (o administrador e o resto conferidos lá)."""
        self.ensure_one()
        self.vinculo_id.gz_desfazer_cancelamento(self.motivo)
        return {"type": "ir.actions.act_window_close"}

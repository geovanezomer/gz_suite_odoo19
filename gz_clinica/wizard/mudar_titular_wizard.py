# -*- coding: utf-8 -*-
"""S8 / P2 (O2C, onda 2 do ciclo do contrato): "Mudar de titular" pede confirmação.

A janela mostra "o que vai acontecer", calculado pelo SERVIDOR (`gz_mudar_titular_previa`, a mesma
que o balcão vai chamar): quem sai de qual família (sem gastar substituição), em qual entra, a
taxa de inclusão do plano de lá e quem assina o termo. "Sim, prosseguir" executa o ato do modelo
(`gz_mudar_titular`: papel, regra e trava lá); "Não" fecha sem gravar."""
from odoo import api, fields, models


class GzVinculoMudarTitularWizard(models.TransientModel):
    _name = "gz.clinica.vinculo.mudar.titular.wizard"
    _description = "Mudar o dependente de titular: o que vai acontecer"

    vinculo_id = fields.Many2one(
        "gz.clinica.paciente.convenio", required=True, readonly=True, ondelete="cascade",
        help="O vínculo do dependente que muda de titular.")
    pessoa_id = fields.Many2one(related="vinculo_id.paciente_id", string="Dependente",
                                help="Quem muda de família.")
    titular_atual_id = fields.Many2one(related="vinculo_id.titular_id", string="Titular atual",
                                       help="De quem a pessoa deixa de ser dependente.")
    novo_id = fields.Many2one(
        "gz.clinica.paciente.convenio", string="Novo titular",
        domain="[('tipo_titularidade', '=', 'titular'), ('ativo', '=', True), "
               "('paciente_id', '!=', pessoa_id), ('paciente_id', '!=', titular_atual_id)]",
        help="O contrato ativo do titular que passa a responder pela pessoa.")
    motivo = fields.Char(help="Fica no histórico dos dois lados (opcional).")
    previa_texto = fields.Text("O que vai acontecer", compute="_compute_previa")
    previa_erro = fields.Text("Não é possível", compute="_compute_previa")

    @api.depends("vinculo_id", "novo_id")
    def _compute_previa(self):
        for rec in self:
            rec.previa_texto = rec.previa_erro = False
            if not (rec.vinculo_id and rec.novo_id):
                continue
            rec.vinculo_id.check_access("read")
            previa = rec.vinculo_id.gz_mudar_titular_previa(rec.novo_id)
            rec.previa_texto = previa["texto"] or False
            rec.previa_erro = previa["erro"] or False

    def action_sim(self):
        """"Sim, prosseguir": o ato do modelo (papel conferido lá, antes do `sudo`)."""
        self.ensure_one()
        self.vinculo_id.gz_mudar_titular(self.novo_id, self.motivo)
        return {"type": "ir.actions.act_window_close"}

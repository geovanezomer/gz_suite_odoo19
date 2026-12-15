# -*- coding: utf-8 -*-
"""O5B (onda 5; D1, cenário 6b): "Trocar de cooperativa ou convênio" — a janela do gestor.

A regra mora no vínculo (`gz_trocar_convenio`, `vinculo_troca_convenio.py`); aqui só a janela: o
gestor escolhe o convênio novo e a UC, anexa o termo de adesão assinado pelo titular, lê "o que vai
acontecer" (calculado pelo SERVIDOR, `gz_troca_convenio_previa`) e responde "Sim, prosseguir" ou
"Não" (fecha sem gravar). A recepção não conclui: o preparo "a conferir" pelo balcão é a onda 4."""
from odoo import api, fields, models


class GzTrocaConvenioWizard(models.TransientModel):
    _name = "gz.clinica.troca.convenio.wizard"
    _description = "Trocar de cooperativa ou convênio: o que vai acontecer"

    vinculo_id = fields.Many2one(
        "gz.clinica.paciente.convenio", required=True, readonly=True, ondelete="cascade",
        help="O vínculo do titular — o contrato da família inteira.")
    titular_id = fields.Many2one(related="vinculo_id.paciente_id", string="Titular")
    convenio_atual_id = fields.Many2one(related="vinculo_id.convenio_id",
                                        string="Cooperativa atual")
    convenio_novo_id = fields.Many2one(
        "res.partner", string="Nova cooperativa ou convênio", required=True,
        domain="[('is_convenio', '=', True), ('is_company', '=', True), "
               "('id', '!=', convenio_atual_id)]",
        help="Para onde a família vai. Na MESMA cooperativa, a troca da conta de luz é o aditivo "
             "(\"Editar contrato\").")
    convenio_novo_cooperativa = fields.Boolean(related="convenio_novo_id.is_cooperativa")
    uc_id = fields.Many2one(
        "gz.clinica.uc", string="UC na nova cooperativa",
        domain="[('cooperativa_id', '=', convenio_novo_id)]",
        help="A conta de luz da família na nova cooperativa, da lista importada.")
    numero = fields.Char(
        "Número (UC ou carteirinha)",
        help="Se a UC não está na lista importada, digite o número; noutro convênio, a "
             "carteirinha.")
    termo = fields.Binary(
        string="Termo de adesão assinado",
        help="O titular assina ANTES o termo de adesão da nova cooperativa (a autorização de "
             "débito na UC nova): impresso, assinado e digitalizado. Vira o aceite do contrato.")
    termo_nome = fields.Char()
    motivo = fields.Char(help="Fica no histórico (opcional).")
    previa_texto = fields.Text("O que vai acontecer", compute="_compute_previa")
    previa_erro = fields.Text("Não é possível", compute="_compute_previa")
    gz_pode_trocar = fields.Boolean(compute="_compute_gz_pode_trocar")

    @api.depends_context("uid")
    def _compute_gz_pode_trocar(self):
        pode = self.env["gz.clinica.paciente.convenio"]._gz_pode_trocar_convenio()
        for wiz in self:
            wiz.gz_pode_trocar = pode

    @api.depends("vinculo_id", "convenio_novo_id", "uc_id", "numero")
    def _compute_previa(self):
        for wiz in self:
            wiz.previa_texto = wiz.previa_erro = False
            if not (wiz.vinculo_id and wiz.convenio_novo_id):
                continue
            wiz.vinculo_id.check_access("read")
            previa = wiz.vinculo_id.gz_troca_convenio_previa(wiz.convenio_novo_id,
                                                             wiz._gz_uc_escolhida())
            wiz.previa_texto = previa["texto"] or False
            wiz.previa_erro = previa["erro"] or False

    def _gz_uc_escolhida(self):
        self.ensure_one()
        return self.uc_id if self.uc_id else (self.numero or "")

    def action_sim(self):
        """"Sim, prosseguir": o ato do modelo (papel e acesso conferidos lá, antes do `sudo`)."""
        self.ensure_one()
        self.vinculo_id.gz_trocar_convenio(
            self.convenio_novo_id, self._gz_uc_escolhida(), termo=self.termo,
            termo_nome=self.termo_nome, motivo=self.motivo)
        return {"type": "ir.actions.act_window_close"}

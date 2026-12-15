# -*- coding: utf-8 -*-
"""As janelas "O que vai acontecer" das ações sensíveis do convênio (S1, S4, D9) e do falecimento
(S9) — onda 2 do ciclo do contrato, tarefa O2F (24/11/2026).

Assistentes finos: o texto vem do servidor (`gz_previa_confirmacao`, `gz_previa_falecimento`, em
`models/vinculo_confirmacao.py`) e "Sim, prosseguir" chama o caminho de sempre do modelo, que
confere tudo de novo. "Não" (special="cancel") fecha sem gravar."""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class GzClinicaVinculoConfirmarWizard(models.TransientModel):
    _name = "gz.clinica.vinculo.confirmar.wizard"
    _description = "Convênio: o que vai acontecer (confirmar)"

    vinculo_id = fields.Many2one("gz.clinica.paciente.convenio", "Vínculo", required=True,
                                 readonly=True, ondelete="cascade")
    acao = fields.Selection([("saida", "Tirar do contrato"), ("volta", "Incluir de novo"),
                             ("obito", "Cancelar por falecimento")],
                            required=True, readonly=True)
    texto = fields.Text("O que vai acontecer", compute="_compute_texto")
    erro = fields.Text("Não é possível", compute="_compute_texto")
    motivo = fields.Char(
        "Motivo", help="Fica no histórico do vínculo (o evento de saída ou de cancelamento).")

    @api.depends("vinculo_id", "acao")
    def _compute_texto(self):
        for wiz in self:
            wiz.texto = wiz.erro = False
            if not wiz.vinculo_id or not wiz.acao:
                continue
            previa = wiz.vinculo_id.gz_previa_confirmacao(wiz.acao)
            wiz.texto = "\n".join("• %s" % linha for linha in previa["linhas"]) or False
            wiz.erro = previa["erro"] or False

    def action_sim(self):
        """"Sim, prosseguir": o caminho de sempre do modelo (papel e regras conferidos lá)."""
        self.ensure_one()
        vinculo = self.vinculo_id
        if self.acao == "saida":
            # Q57: abre o termo de exclusão gerado (imprimir / enviar ao titular)
            termo = vinculo.gz_tirar_dependente(self.motivo)
            if termo:
                return {"type": "ir.actions.act_window", "res_model": termo._name,
                        "res_id": termo.id, "view_mode": "form", "target": "current"}
        elif self.acao == "volta":
            vinculo.gz_incluir_de_novo()
        elif self.acao == "obito":
            vinculo.gz_cancelar_por_obito(self.motivo)
        else:
            raise UserError(_("Ação desconhecida."))
        return {"type": "ir.actions.act_window_close"}


class GzClinicaFalecimentoConfirmarWizard(models.TransientModel):
    _name = "gz.clinica.falecimento.confirmar.wizard"
    _description = "Confirmar falecimento: o que vai acontecer"

    partner_id = fields.Many2one("res.partner", "Pessoa", required=True, readonly=True,
                                 ondelete="cascade")
    texto = fields.Text("O que vai acontecer", compute="_compute_texto")

    @api.depends("partner_id")
    def _compute_texto(self):
        for wiz in self:
            wiz.texto = "\n".join(
                "• %s" % linha for linha in wiz.partner_id.gz_previa_falecimento()) \
                if wiz.partner_id else False

    def action_sim(self):
        """"Sim, prosseguir": o "Confirmar falecimento" de sempre (o papel conferido lá)."""
        self.ensure_one()
        self.partner_id.action_gz_confirmar_falecimento()
        return {"type": "ir.actions.act_window_close"}


class GzClinicaFalecimentoWizardPrevia(models.TransientModel):
    """S9 também no "Registrar falecimento" do gestor (registra E confirma): a mesma janela."""
    _inherit = "gz.clinica.falecimento.wizard"

    texto = fields.Text("O que vai acontecer", compute="_compute_texto")

    @api.depends("partner_id")
    def _compute_texto(self):
        for wiz in self:
            wiz.texto = "\n".join(
                "• %s" % linha for linha in wiz.partner_id.gz_previa_falecimento()) \
                if wiz.partner_id else False

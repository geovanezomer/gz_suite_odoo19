# -*- coding: utf-8 -*-
"""As exceções no vínculo do dependente desligado (pedido do dono, 09/11/2026): "Desfazer a saída"
(engano — gestor ou administrador) e "Reincluir sem quarentena" (só o administrador; conselho V3,
OPS-3). A regra mora no modelo (`models/vinculo_excecoes.py`); o assistente só mostra a saída e pede
o motivo.

Obra 2811 (F3.2, ENG-6/ODO-4/PRD-3, dono 28/11/2026): "Reincluir sem quarentena" só aparece
quando o plano da família tem quarentena (`tem_quarentena`). Com a quarentena zero (os 6 planos
desde o 0811z7) ela não dispensava nada: cobrava a taxa de inclusão, recomeçava o prazo e contava
uma troca de quem saiu por engano (PRD-B1). O assistente fica só com "Desfazer a saída", sem taxa;
o servidor recusa reincluir sem quarentena (`gz_reincluir_sem_quarentena`). Volta sozinha se um
plano ganhar quarentena."""
from odoo import api, fields, models


class GzClinicaVinculoExcecaoWizard(models.TransientModel):
    _name = "gz.clinica.vinculo.excecao.wizard"
    _description = "Exceções no contrato (saída por engano)"

    vinculo_id = fields.Many2one("gz.clinica.paciente.convenio", "Vínculo", required=True,
                                 readonly=True, ondelete="cascade")
    paciente_id = fields.Many2one(related="vinculo_id.paciente_id", string="Pessoa")
    titular_id = fields.Many2one(related="vinculo_id.titular_id", string="Titular")
    data_saida = fields.Datetime("Saiu em", readonly=True)
    motivo_saida = fields.Char("Motivo da saída", readonly=True)
    acao = fields.Selection([
        ("desfazer", "Desfazer a saída (foi engano: volta como se não tivesse saído)"),
        ("reincluir", "Reincluir sem quarentena (entra de novo; a quarentena é dispensada)"),
    ], "O que fazer", required=True, default="desfazer",
        help="Desfazer: mesma data de adesão, sem taxa e sem contar troca; a saída deixa de contar "
             "na quarentena e nas trocas. Reincluir: a reinclusão de sempre (o prazo de uso "
             "recomeça, conta como troca e cobra a taxa, se o plano manda), só que sem a "
             "quarentena.")
    motivo = fields.Text("Motivo", required=True,
                         help="Fica no histórico do contrato e na ficha da pessoa.")
    e_admin = fields.Boolean(compute="_compute_e_admin",
                             help="Reincluir sem quarentena é só do administrador.")
    tem_quarentena = fields.Boolean(
        compute="_compute_tem_quarentena",
        help="O plano da família tem quarentena de reinclusão (mais de 0 dias). Sem ela, a única "
             "exceção é desfazer a saída.")

    @api.depends("vinculo_id")
    def _compute_tem_quarentena(self):
        for assistente in self:
            assistente.tem_quarentena = bool(assistente.vinculo_id) \
                and assistente.vinculo_id._gz_tem_quarentena()

    def _compute_e_admin(self):
        e_admin = self.env.user.has_group("base.group_system")
        for assistente in self:
            assistente.e_admin = e_admin

    @api.model_create_multi
    def create(self, vals_list):
        """A saída que o assistente mostra: a última exclusão (não anulada) do vínculo."""
        assistentes = super().create(vals_list)
        exclusoes = self.env["gz.clinica.vinculo.evento"].sudo().search(
            [("vinculo_id", "in", assistentes.vinculo_id.ids), ("tipo", "=", "exclusao"),
             ("anulacao_ids", "=", False)], order="data desc, id desc")
        saidas = {}
        for saida in exclusoes:
            saidas.setdefault(saida.vinculo_id.id, saida)
        for assistente in assistentes:
            saida = saidas.get(assistente.vinculo_id.id)
            if saida:
                assistente.write({"data_saida": saida.data, "motivo_saida": saida.motivo or False})
        return assistentes

    def action_confirmar(self):
        self.ensure_one()
        if self.acao == "desfazer":
            self.vinculo_id.gz_desfazer_saida(self.motivo)
        else:
            self.vinculo_id.gz_reincluir_sem_quarentena(self.motivo)
        return {"type": "ir.actions.act_window_close"}

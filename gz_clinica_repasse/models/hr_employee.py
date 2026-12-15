# -*- coding: utf-8 -*-
"""Repasse na ficha do profissional (tarefa T9 do upgrade clínico).

Aba "Repasse": o momento (padrão da empresa, executado ou recebido — D10),
as regras do profissional e o aviso de que, sem regra, o repasse é zero.
O momento é parte do combinado, como as regras: só quem edita as regras
(a Configuração da Clínica, concedida à mão) o muda — a trava é do modelo.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError

MOMENTOS_PROFISSIONAL = [("empresa", "Padrão da empresa"),
                         ("executado", "Executado"),
                         ("recebido", "Recebido")]


class HrEmployeeRepasse(models.Model):
    _inherit = "hr.employee"

    gz_repasse_momento = fields.Selection(
        MOMENTOS_PROFISSIONAL, string="Momento do repasse", default="empresa",
        help="Quando o repasse deste profissional é liberado: no padrão da "
             "empresa, na execução do procedimento ou no recebimento da "
             "fatura. Só a Configuração da Clínica muda.")
    gz_repasse_regra_ids = fields.One2many(
        "gz.clinica.repasse.regra", "profissional_id",
        string="Regras de repasse",
        help="Quanto o profissional recebe por procedimento. Sem regra, o "
             "repasse é R$ 0,00.")

    # ------------------------------------------------------------------
    def _gz_repasse_momento_efetivo(self, company=None):
        """`executado` ou `recebido`: o do profissional, ou o da empresa."""
        self.ensure_one()
        if self.gz_repasse_momento in ("executado", "recebido"):
            return self.gz_repasse_momento
        empresa = company or self.company_id
        return empresa.gz_repasse_momento or "executado"

    def _gz_repasse_conferir_momento(self, vals):
        """Recusa mudar o momento sem poder editar as regras de repasse."""
        if "gz_repasse_momento" not in vals or self.env.su:
            return
        if not self.env["gz.clinica.repasse.regra"].has_access("write"):
            raise UserError(self.env._(
                "Só quem edita as regras de repasse (Configuração da "
                "Clínica) muda o momento do repasse do profissional: ele "
                "decide quando o valor fica disponível para pagamento."))

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("gz_repasse_momento", "empresa") != "empresa":
                self._gz_repasse_conferir_momento(vals)
        return super().create(vals_list)

    def write(self, vals):
        self._gz_repasse_conferir_momento(vals)
        return super().write(vals)

    def action_gz_repasse_copiar_regras(self):
        """Abre o assistente para trazer as regras de outro profissional."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Copiar regras de repasse"),
            "res_model": "gz.clinica.repasse.copiar.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_destino_id": self.id},
        }


class HrEmployeePublicRepasse(models.Model):
    """Espelho na ficha pública: quem não é do RH lê o profissional por ela,
    e a leitura é recusada se um campo pré-carregável do `hr.employee` não
    existir aqui."""
    _inherit = "hr.employee.public"

    gz_repasse_momento = fields.Selection(
        related="employee_id.gz_repasse_momento", readonly=True)

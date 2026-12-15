# -*- coding: utf-8 -*-
"""A especialidade nos valores por unidade do RH (04/12/2026).

O `gz_rh_clts_pjs` guarda o valor combinado com o PJ por unidade e função
(`gz.pj.valor`), mas a especialidade é do `gz_clinica`, de que o RH não
depende. Esta ponte — que já liga o repasse da clínica ao do RH — põe a
especialidade do cadastro da clínica na linha "Atendimento da especialidade",
e passa a exigi-la ali: sem a ponte, a linha se identifica pela descrição.
"""
from odoo import api, fields, models


class GzPjValor(models.Model):
    _inherit = "gz.pj.valor"

    especialidade_id = fields.Many2one(
        "gz.clinica.especialidade", string="Especialidade", index=True,
        compute="_compute_especialidade_id", store=True, readonly=False,
        help="A especialidade do atendimento. Vem do cadastro do "
             "profissional na clínica e pode ser trocada aqui — quem atende "
             "em mais de uma especialidade tem uma linha para cada forma.")

    @api.depends("employee_id", "tipo")
    def _compute_especialidade_id(self):
        """Sugere a especialidade do cadastro; nunca troca a escolhida."""
        for rec in self:
            if rec.tipo != "especialidade":
                rec.especialidade_id = False
            elif not rec.especialidade_id:
                rec.especialidade_id = rec.employee_id.especialidade_id

    def _gz_funcao_informada(self):
        self.ensure_one()
        return bool(self.especialidade_id)

    def _gz_rotulo_funcao(self):
        self.ensure_one()
        if self.tipo == "especialidade" and self.especialidade_id:
            return self.especialidade_id.name
        return super()._gz_rotulo_funcao()

    @api.constrains("especialidade_id")
    def _check_gz_especialidade(self):
        """Apagar só a especialidade também tem de ser recusado."""
        self._check_gz_valor()

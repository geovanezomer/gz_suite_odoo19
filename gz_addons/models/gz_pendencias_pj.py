# -*- coding: utf-8 -*-
"""O que falta configurar: profissional PJ sem a empresa (PJ) do prestador (B2 0811r).

Os campos (`gz_vinculo`, `gz_pj_partner_id`) são deste módulo; a verificação, que morava no
gz_mcp (ferramenta `configuracao_pendente`), também. Mesmo texto, gravidade e ordem de antes.
"""
from odoo import models


class ResCompanyPendenciasPj(models.Model):
    _inherit = "res.company"

    def _gz_pendencias(self):
        return self._gz_pendencias_somar(
            super()._gz_pendencias(), self._gz_pendencias_pj,
            "verificação de profissional PJ (gz_addons)")

    def _gz_pendencias_pj(self):
        self.ensure_one()
        # Sem filtro de empresa, como antes: a pergunta é "há PJ sem a empresa?" na base.
        pj_sem_empresa = self.env["hr.employee"].sudo().search_count([
            ("gz_vinculo", "=", "pj"), ("gz_pj_partner_id", "=", False)])
        if not pj_sem_empresa:
            return []
        return [self._gz_pendencia(
            "profissionais.pj_sem_empresa", "Profissionais",
            "%s profissional(is) PJ sem empresa — a comissão "
            "apura mas não há para quem pagar" % pj_sem_empresa,
            "Funcionários → aba Trabalho", acao="hr.open_view_employee_list_my", sequencia=75)]

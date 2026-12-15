# -*- coding: utf-8 -*-
from odoo import models

from ._redirecionar import acao_conciliar


class GzConciliarWizard(models.TransientModel):
    """The old one-line wizard's "Transfer" button leads to the workspace's Transfer tab.

    ``gz.transferencia`` itself is not touched (T15 fixes it in
    gz_financeiro_br); only the entry from a statement line is redirected.
    """
    _inherit = 'gz.conciliar.wizard'

    def action_transferir(self):
        self.ensure_one()
        return acao_conciliar(self.env, linha=self.line_id, aba='transferir')

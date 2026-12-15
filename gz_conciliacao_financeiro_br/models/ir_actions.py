# -*- coding: utf-8 -*-
from odoo import models

from ._redirecionar import REDIRECIONAR


class IrActionsActWindow(models.Model):
    """Old reconciliation window actions open the new workspace instead.

    ``/web/action/load`` and ``_for_xml_id`` both go through
    ``_get_action_dict`` for window actions, so a menu, a button, the
    dashboard (``doAction('gz_financeiro_br.action_gz_extratos')``) or a
    bookmark all land on the new screen. The old records are untouched.
    """
    _inherit = 'ir.actions.act_window'

    def _gzcfb_destino(self):
        if len(self) != 1:
            return None
        IMD = self.env['ir.model.data']
        for origem, destino in REDIRECIONAR.items():
            if IMD._xmlid_to_res_id(origem, raise_if_not_found=False) == self.id:
                return self.env.ref(destino, raise_if_not_found=False)
        return None

    def _get_action_dict(self):
        destino = self._gzcfb_destino()
        if destino:
            return destino.sudo()._get_action_dict()
        return super()._get_action_dict()

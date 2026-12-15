# -*- coding: utf-8 -*-
"""Remove a view e a action antigas de res.config.settings.

O menu do ponto passou a usar um wizard próprio (gz.rh.ponto.config).
A view herdada de res.config.settings e a action saíram do manifesto;
sem limpar aqui, ficam órfãs no banco e a action antiga continua
clicável, levando à tela global de configurações — o defeito relatado.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    for xmlid in ("view_gz_rh_config_settings",
                  "action_gz_rh_config_settings"):
        cr.execute("""
            DELETE FROM ir_ui_view WHERE id IN (
                SELECT res_id FROM ir_model_data
                 WHERE module = 'gz_rh_clts_pjs' AND name = %s
                   AND model = 'ir.ui.view')
        """, (xmlid,))
        cr.execute("""
            DELETE FROM ir_act_window WHERE id IN (
                SELECT res_id FROM ir_model_data
                 WHERE module = 'gz_rh_clts_pjs' AND name = %s
                   AND model = 'ir.actions.act_window')
        """, (xmlid,))
        cr.execute("""
            DELETE FROM ir_model_data
             WHERE module = 'gz_rh_clts_pjs' AND name = %s
        """, (xmlid,))
    _logger.info("GZ ponto: view/action antigas de config removidas.")

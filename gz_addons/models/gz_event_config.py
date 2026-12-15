# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import api, models


class GzEventConfig(models.AbstractModel):
    """Helper central para checar se uma personalização de eventos (GZ) está ativa.

    Todas as personalizações da página de eventos (sidebar, botão de
    inscrição, botão de WhatsApp, etc.) são controladas por parâmetros de
    sistema (ir.config_parameter), editáveis em Configurações > Geral,
    sem precisar mexer em código nem fazer upgrade do módulo.

    Uso típico, dentro de um template QWeb ou controller:
        request.env['gz.event.config'].sudo().is_enabled('event_sidebar_no_sticky')
    """

    _name = 'gz.event.config'
    _description = 'GZ - Configuração de Personalizações de Eventos'

    PARAM_PREFIX = 'gz_addons.'
    MASTER_KEY = 'event_customizations_enabled'

    @api.model
    def is_enabled(self, key):
        """Retorna True se a personalização identificada por `key` estiver ativa.

        A chave mestre (MASTER_KEY) é sempre verificada primeiro: se estiver
        desligada, todas as personalizações são tratadas como desativadas,
        independentemente do valor individual de cada uma.
        """
        icp = self.env['ir.config_parameter'].sudo()
        if icp.get_param(self.PARAM_PREFIX + self.MASTER_KEY, 'True') != 'True':
            return False
        return icp.get_param(self.PARAM_PREFIX + key, 'True') == 'True'

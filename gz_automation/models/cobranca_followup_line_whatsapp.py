# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
#
# Canal WhatsApp. Era um módulo-ponte separado com auto_install=True;
# virou arquivo deste módulo na consolidação para gz_automation.
#
# Continua em arquivo próprio de propósito: a fusão é de MÓDULO, não de
# arquivo. Separar o motor da automação do canal de entrega é a divisão
# que faz sentido ler — e é a mesma que permitiria, um dia, acrescentar
# um canal novo sem tocar no motor.
#
# O whatsapp_mkt agora é dependência declarada do módulo, então os
# imports são diretos. Não há try/except de import aqui, e não deve
# haver: sem o módulo, este arquivo não carregaria.
from odoo import models


class FollowupLine(models.Model):
    _inherit = "followup.line"

    def _gz_whatsapp_ponte_instalada(self):
        return True

# -*- coding: utf-8 -*-
"""Campos de canal no nível da régua.

Ficam neste módulo, e não no ``gz_cobranca_whatsapp``, por um motivo
prático: o operador configura a régua uma vez, e a tela deve mostrar
todas as opções de canal de uma vez, mesmo que uma delas dependa de outro
módulo. A ponte implementa o envio; a declaração de intenção vive aqui.

É o mesmo arranjo do ``gz_crm_automation``, onde ``send_whatsapp`` é campo
do módulo base e o envio vive na ponte.
"""
from odoo import fields, models


class FollowupLine(models.Model):
    _inherit = "followup.line"

    gz_send_whatsapp = fields.Boolean(
        string="Enviar WhatsApp",
        help="Requer o módulo-ponte GZ Cobrança WhatsApp, que se instala "
             "junto com o Whats MKT. Sem ele, este nível envia apenas "
             "e-mail e o WhatsApp é registrado como não enviado.",
    )
    gz_whatsapp_template = fields.Text(
        string="Mensagem de WhatsApp",
        help="Marcadores: {nome}, {empresa}, {valor_total}, {qtd_faturas}, "
             "{dias_atraso}, {vencimento_mais_antigo}.\n\n"
             "Em branco, usa a mensagem padrão do nível.",
    )
    gz_whatsapp_disponivel = fields.Boolean(
        compute="_compute_gz_whatsapp_disponivel",
        string="WhatsApp disponível?",
    )

    def _compute_gz_whatsapp_disponivel(self):
        disponivel = self._gz_whatsapp_ponte_instalada()
        for rec in self:
            rec.gz_whatsapp_disponivel = disponivel

    def _gz_whatsapp_ponte_instalada(self):
        """Sobrescrito para True pelo módulo-ponte."""
        return False

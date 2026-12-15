# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Integração com o CRM: vínculo bidirecional com wl.lead, histórico de
# campanhas/mensagens recebidas visível direto na oportunidade, e botão
# de envio de WhatsApp unitário sem sair da tela do CRM.

from odoo import _, api, fields, models


class CrmLead(models.Model):
    _inherit = "crm.lead"

    wl_lead_ids = fields.One2many(
        "wl.lead", "crm_lead_id", string="Registros de WhatsApp",
    )
    wl_lead_count = fields.Integer(
        string="Qtd. registros WhatsApp", compute="_compute_wl_counts",
    )
    wl_campaign_recipient_count = fields.Integer(
        string="Qtd. mensagens WhatsApp recebidas", compute="_compute_wl_counts",
    )

    @api.depends("wl_lead_ids", "phone")
    def _compute_wl_counts(self):
        Recipient = self.env["wl.campaign.recipient"]
        Lead = self.env["wl.lead"]

        # UMA agregação para o conjunto, e distribuição em memória.
        #
        # Antes era um `search_count` POR LEAD. Compute roda a cada
        # leitura: a lista de oportunidades do CRM com oitenta linhas
        # fazia oitenta consultas a cada paginação, e o custo é
        # invisível na tela — só aparece como "o CRM está lento".
        #
        # O telefone normalizado é a chave, e vários leads podem
        # compartilhá-la (mesma pessoa, duas oportunidades) — por isso o
        # dicionário é montado da agregação, não do laço.
        por_telefone = {}
        normalizados = {
            rec.id: (Lead.normalize_phone(rec.phone) if rec.phone else False)
            for rec in self
        }
        telefones = [t for t in normalizados.values() if t]
        if telefones:
            grupos = Recipient._read_group(
                [("phone", "in", telefones)], ["phone"], ["__count"])
            for chave, contagem in grupos:
                # `_read_group` devolve o valor do campo agrupado; para
                # Char é a própria string.
                por_telefone[chave] = contagem

        for rec in self:
            rec.wl_lead_count = len(rec.wl_lead_ids)
            telefone = normalizados.get(rec.id)
            rec.wl_campaign_recipient_count = (
                por_telefone.get(telefone, 0) if telefone else 0
            )

    def action_view_whatsapp_history(self):
        """Mostra todas as mensagens de campanha já enviadas para o
        telefone desta oportunidade — histórico de contato via WhatsApp,
        direto sem sair do CRM."""
        self.ensure_one()
        normalized = self.env["wl.lead"].normalize_phone(self.phone) if self.phone else False
        return {
            "type": "ir.actions.act_window",
            "name": _("Mensagens WhatsApp — %s") % self.name,
            "res_model": "wl.campaign.recipient",
            "view_mode": "list,form",
            "domain": [("phone", "=", normalized)] if normalized else [("id", "=", 0)],
        }

    def action_send_whatsapp(self):
        """Abre o wizard de envio unitário de WhatsApp, com o telefone
        desta oportunidade já preenchido."""
        self.ensure_one()
        if not self.phone:
            from odoo.exceptions import UserError
            raise UserError(_("Esta oportunidade não tem telefone cadastrado."))

        return {
            "type": "ir.actions.act_window",
            "name": _("Enviar WhatsApp"),
            "res_model": "wl.crm.send.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {
                "default_crm_lead_id": self.id,
                "default_phone": self.phone,
            },
        }

# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Painel de observabilidade — não guarda nada no banco, só calcula os
# números na hora que a tela abre. Existe pra responder rápido "está
# tudo funcionando?" sem precisar caçar informação espalhada em várias
# telas (Campanhas, Configurações, Grupos).

from datetime import timedelta

from odoo import _, api, fields, models


class WlDashboard(models.TransientModel):
    _name = "wl.dashboard"
    _description = "Painel — Whats MKT"
    _rec_name = "name"

    name = fields.Char(default="Painel — Whats MKT", readonly=True)

    # ── Envio ──────────────────────────────────────────────────────
    sent_today = fields.Integer(string="Enviadas hoje", readonly=True)
    sent_this_hour = fields.Integer(string="Enviadas na última hora", readonly=True)
    failed_today = fields.Integer(string="Falharam hoje", readonly=True)
    pending_count = fields.Integer(string="Na fila agora", readonly=True)

    hourly_limit = fields.Integer(string="Limite por hora", readonly=True)
    hourly_used_pct = fields.Float(string="% do limite usado (última hora)", readonly=True)

    # ── Campanhas ──────────────────────────────────────────────────
    campaigns_sending = fields.Integer(string="Campanhas enviando agora", readonly=True)
    campaigns_scheduled = fields.Integer(string="Campanhas agendadas", readonly=True)

    # ── Provedor ───────────────────────────────────────────────────
    provider_type = fields.Char(string="Provedor ativo", readonly=True)
    provider_connected = fields.Boolean(string="Conectado", readonly=True)
    provider_status_message = fields.Char(string="Status", readonly=True)

    # ── Consentimento ──────────────────────────────────────────────
    consent_opted_in = fields.Integer(string="Opt-in registrados", readonly=True)
    other_sources_24h = fields.Text(
        string="Envios por origem (24h)", readonly=True)
    consent_opted_out = fields.Integer(string="Opt-out registrados", readonly=True)

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)

        Recipient = self.env["wl.campaign.recipient"]
        now = fields.Datetime.now()
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        sent_states = ("sent", "delivered", "read")

        vals["sent_today"] = Recipient.search_count([
            ("sent_date", ">=", today_start), ("state", "in", sent_states),
        ])
        # sent_this_hour agora inclui envios de módulos-cliente (via
        # wl.rate.limiter). Antes contava só campanhas — o operador via
        # 50/200 no dashboard enquanto o número tinha mandado 150 na
        # verdade, porque os lembretes clínicos não apareciam aqui.
        vals["sent_this_hour"] = self.env["wl.rate.limiter"].sent_last_hour()
        vals["failed_today"] = Recipient.search_count([
            ("write_date", ">=", today_start), ("state", "=", "failed"),
        ])
        vals["pending_count"] = Recipient.search_count([("state", "=", "pending")])

        ICP = self.env["ir.config_parameter"].sudo()
        hourly_limit = int(ICP.get_param("wl.max_per_hour", 200))
        vals["hourly_limit"] = hourly_limit
        vals["hourly_used_pct"] = (
            round(100.0 * vals["sent_this_hour"] / hourly_limit, 1)
            if hourly_limit else 0.0
        )

        Campaign = self.env["wl.campaign"]
        vals["campaigns_sending"] = Campaign.search_count([("state", "=", "sending")])
        vals["campaigns_scheduled"] = Campaign.search_count([("state", "=", "scheduled")])

        provider_type = ICP.get_param("wl.provider_type", "evolution")
        vals["provider_type"] = (
            "Evolution API" if provider_type == "evolution" else "Meta Cloud API"
        )
        try:
            from .wl_provider import get_provider
            provider = get_provider(self.env)
            connected, message = provider.check_connection()
        except Exception as exc:  # noqa: BLE001 — painel nunca deve quebrar
            connected, message = False, str(exc)
        vals["provider_connected"] = connected
        vals["provider_status_message"] = message

        Consent = self.env["wl.consent"]
        vals["consent_opted_in"] = Consent.search_count([("state", "=", "opted_in")])
        vals["consent_opted_out"] = Consent.search_count([("state", "=", "opted_out")])

        # Envios avulsos por origem (send_text_safe) — 24h. Responde
        # "quem mais consumiu o teto além das campanhas": cobrança de
        # nota do RH, lembretes, etc. Devoluções (count<0) abatem.
        desde = fields.Datetime.now() - timedelta(hours=24)
        grupos = self.env["wl.send.log"].sudo()._read_group(
            [("sent_at", ">=", desde), ("source", "!=", False)],
            groupby=["source"], aggregates=["count:sum"])
        linhas = ["%s: %s" % (src, int(total))
                  for src, total in grupos if total]
        vals["other_sources_24h"] = "\n".join(sorted(linhas)) or _(
            "Nenhum envio avulso nas últimas 24h.")

        return vals

    def action_refresh(self):
        """Recarrega o painel com números atualizados."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": "Painel — Whats MKT",
            "res_model": "wl.dashboard",
            "view_mode": "form",
            "target": "current",
        }

# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Lista de destinatários reutilizável entre campanhas — equivalente às
# "Audiences"/"Listas de Contatos" de plataformas como Mailchimp/Brevo.
# Suporta 4 formas de importação: colar números, upload de TXT, a partir
# de um grupo de WhatsApp já cadastrado, ou a partir dos inscritos de um
# Evento do Odoo (útil para quem, como você, roda webinars pagos).

import base64
import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)


class WlRecipientList(models.Model):
    _name = "wl.recipient.list"
    _description = "Lista de Destinatários WhatsApp"
    _order = "name"

    name = fields.Char(string="Nome da lista", required=True)
    active = fields.Boolean(string="Ativa", default=True)
    line_ids = fields.One2many("wl.recipient.list.line", "list_id", string="Contatos")
    line_count = fields.Integer(string="Qtd. números", compute="_compute_line_count")

    import_source = fields.Selection(
        selection=[
            ("paste", "Colar números"),
            ("txt", "Upload de TXT"),
            ("whatsapp_group", "Grupo de WhatsApp"),
            ("event_import", "Inscritos de um Evento"),
        ],
        string="Fonte dos contatos", default="paste", required=True,
    )
    bulk_numbers_text = fields.Text(
        string="Números (um por linha, vírgula, espaço ou ponto e vírgula)",
        help="Cole vários números de uma vez. O nome será preenchido com "
             "o próprio número — edite depois se quiser.",
    )
    bulk_numbers_file = fields.Binary(string="Arquivo TXT")
    bulk_numbers_filename = fields.Char(string="Nome do arquivo")
    import_group_id = fields.Many2one("wl.group", string="Grupo de WhatsApp")
    import_event_id = fields.Many2one("event.event", string="Evento")

    @api.depends("line_ids")
    def _compute_line_count(self):
        for rec in self:
            rec.line_count = len(rec.line_ids)

    def action_open_group_fetch_wizard(self):
        """Abre o wizard de busca de grupos ao vivo do WhatsApp
        conectado, já vinculado a esta lista de destinatários."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Buscar Grupos do WhatsApp"),
            "res_model": "wl.group.fetch.wizard",
            "view_mode": "form",
            "target": "new",
            "context": {"default_recipient_list_id": self.id},
        }

    def action_open_import_lines(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Contatos — %s") % self.name,
            "res_model": "wl.recipient.list.line",
            "view_mode": "list,form",
            "domain": [("list_id", "=", self.id)],
            "context": {"default_list_id": self.id},
        }

    # ── Extração por fonte ───────────────────────────────────────────
    def _extract_bulk_numbers(self):
        self.ensure_one()
        return self._extract_numbers_from_text(self.bulk_numbers_text or "")

    def _extract_numbers_from_txt_file(self):
        self.ensure_one()
        if not self.bulk_numbers_file:
            raise ValidationError(_("Anexe um arquivo TXT para importar os contatos."))
        try:
            decoded = base64.b64decode(self.bulk_numbers_file).decode(
                "utf-8", errors="ignore"
            )
        except Exception as exc:
            raise ValidationError(
                _("Não foi possível ler o arquivo TXT informado.")
            ) from exc
        return self._extract_numbers_from_text(decoded)

    def _extract_numbers_from_text(self, text):
        tokens = re.split(r"[\s,;]+", text or "")
        numbers, seen = [], set()
        Lead = self.env["wl.lead"]
        for token in tokens:
            normalized = Lead.normalize_phone(token)
            if not normalized or not Lead.is_probable_whatsapp_phone(normalized):
                continue
            if normalized in seen:
                continue
            seen.add(normalized)
            numbers.append(normalized)
        return numbers

    def _extract_numbers_from_group(self):
        self.ensure_one()
        if not self.import_group_id:
            raise ValidationError(_("Selecione um grupo de WhatsApp para importar."))

        Lead = self.env["wl.lead"]
        numbers, seen = [], set()

        # Busca ao vivo primeiro — o grupo pode ter sido descoberto via
        # "Buscar Grupos do WhatsApp" (só sincroniza nome/ID, não os
        # membros) e ainda não ter nenhum wl.lead associado no Odoo.
        # Sem isso, a importação fica sempre vazia pra grupo recém-
        # descoberto, mesmo com centenas de participantes reais.
        source_phones = []
        if self.import_group_id.whatsapp_group_id:
            try:
                from .wl_provider import get_provider
                provider = get_provider(self.env)
                source_phones = provider.fetch_group_participants(
                    self.import_group_id.whatsapp_group_id
                )
            except Exception as exc:  # noqa: BLE001 — cai pro fallback abaixo
                _logger.warning(
                    "Whats MKT: falha ao buscar participantes ao vivo do "
                    "grupo '%s', usando leads já sincronizados: %s",
                    self.import_group_id.name, str(exc),
                )

        if not source_phones:
            source_phones = [
                lead.phone for lead in
                self.import_group_id.lead_ids.filtered(lambda l: l.phone)
            ]

        for phone in source_phones:
            normalized = Lead.normalize_phone(phone)
            if not normalized or not Lead.is_probable_whatsapp_phone(normalized):
                continue
            if normalized in seen:
                continue
            seen.add(normalized)
            numbers.append(normalized)
        return numbers

    def _extract_numbers_from_event(self):
        self.ensure_one()
        if not self.import_event_id:
            raise ValidationError(_("Selecione um evento para importar os contatos."))

        Lead = self.env["wl.lead"]
        regs = self.env["event.registration"].search(
            [("event_id", "=", self.import_event_id.id)]
        )
        contacts, seen = [], set()
        for reg in regs:
            phone = reg.phone or reg.partner_id.phone
            normalized = Lead.normalize_phone(phone)
            if not normalized or not Lead.is_probable_whatsapp_phone(normalized):
                continue
            if normalized in seen:
                continue
            seen.add(normalized)
            contacts.append({
                "phone": normalized,
                "name": reg.name or reg.partner_id.name or normalized,
            })
        return contacts

    def action_add_bulk_numbers(self):
        self.ensure_one()
        if self.import_source == "paste":
            contacts = [{"phone": n, "name": n} for n in self._extract_bulk_numbers()]
        elif self.import_source == "txt":
            contacts = [{"phone": n, "name": n} for n in self._extract_numbers_from_txt_file()]
        elif self.import_source == "whatsapp_group":
            contacts = [{"phone": n, "name": n} for n in self._extract_numbers_from_group()]
        else:
            contacts = self._extract_numbers_from_event()

        if not contacts:
            raise ValidationError(_("Nenhum número válido foi encontrado para importar."))

        created, skipped = 0, 0
        for contact in contacts:
            phone = contact["phone"]
            exists = self.env["wl.recipient.list.line"].search([
                ("list_id", "=", self.id), ("phone", "=", phone),
            ], limit=1)
            if exists:
                skipped += 1
                continue
            self.env["wl.recipient.list.line"].create({
                "list_id": self.id,
                "name": contact.get("name") or phone,
                "phone": phone,
            })
            created += 1

        self.write({
            "bulk_numbers_text": False,
            "bulk_numbers_file": False,
            "bulk_numbers_filename": False,
        })
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Contatos adicionados"),
                "message": _("%(created)s número(s) adicionados, %(skipped)s ignorado(s) "
                              "(já existentes na lista).") % {
                    "created": created, "skipped": skipped,
                },
                "type": "success",
            },
        }


class WlRecipientListLine(models.Model):
    _name = "wl.recipient.list.line"
    _description = "Número da Lista de Destinatários"
    _order = "id"

    list_id = fields.Many2one(
        "wl.recipient.list", string="Lista", required=True,
        ondelete="cascade", index=True,
    )
    name = fields.Char(string="Nome")
    phone = fields.Char(string="Telefone", required=True, index=True)

    _phone_unique = models.Constraint(
        "unique(list_id, phone)",
        "Este número já existe nesta lista.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        normalized_vals = []
        for vals in vals_list:
            vals = dict(vals)
            vals["phone"] = self._normalize_and_validate_phone(vals.get("phone"))
            if not vals.get("name"):
                vals["name"] = vals["phone"]
            normalized_vals.append(vals)
        return super().create(normalized_vals)

    def write(self, vals):
        vals = dict(vals)
        if "phone" in vals:
            vals["phone"] = self._normalize_and_validate_phone(vals.get("phone"))
        if "name" in vals and not vals.get("name") and vals.get("phone"):
            vals["name"] = vals["phone"]
        return super().write(vals)

    def _normalize_and_validate_phone(self, phone):
        normalized = self.env["wl.lead"].normalize_phone(phone)
        if not normalized:
            raise ValidationError(_("Telefone inválido."))
        if not self.env["wl.lead"].is_probable_whatsapp_phone(normalized):
            raise ValidationError(_("Telefone fora do padrão esperado para WhatsApp."))
        return normalized

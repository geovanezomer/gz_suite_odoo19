# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Busca os grupos de WhatsApp do número atualmente conectado (via
# Evolution API) e apresenta pra o usuário escolher qual grupo importar
# — em vez de precisar digitar o ID do grupo manualmente.

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..models.wl_provider import WlProviderError, get_provider


class WlGroupFetchWizard(models.TransientModel):
    _name = "wl.group.fetch.wizard"
    _description = "Buscar Grupos do WhatsApp Conectado"

    line_ids = fields.One2many(
        "wl.group.fetch.wizard.line", "wizard_id", string="Grupos encontrados"
    )
    recipient_list_id = fields.Many2one(
        "wl.recipient.list", string="Lista de destinatários de destino",
        help="Se aberto a partir de uma lista de destinatários, o grupo "
             "escolhido é vinculado automaticamente a ela.",
    )

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        try:
            groups = self.env["wl.group"].action_fetch_and_sync_groups()
        except WlProviderError as exc:
            raise UserError(str(exc)) from exc

        if not groups:
            raise UserError(
                _("Nenhum grupo foi encontrado para o número conectado. "
                  "Confirme que o WhatsApp está conectado em "
                  "Configurações ▸ Testar Conexão.")
            )

        wl_groups = self.env["wl.group"].search([
            ("whatsapp_group_id", "in", [g["id"] for g in groups]),
        ])
        by_wa_id = {g.whatsapp_group_id: g for g in wl_groups}

        line_vals = []
        for g in groups:
            wl_group = by_wa_id.get(g["id"])
            line_vals.append((0, 0, {
                "group_id": wl_group.id if wl_group else False,
                "name": g["name"],
                "participant_count": g["participant_count"],
            }))
        vals["line_ids"] = line_vals
        return vals

    def action_import_selected(self):
        self.ensure_one()
        selected = self.line_ids.filtered("selected")
        if not selected:
            raise UserError(_("Selecione ao menos um grupo para importar."))

        if self.recipient_list_id and len(selected) == 1:
            self.recipient_list_id.write({
                "import_source": "whatsapp_group",
                "import_group_id": selected.group_id.id,
            })
            self.recipient_list_id.action_add_bulk_numbers()
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "title": _("Grupo importado"),
                    "message": _("Contatos do grupo '%s' importados com sucesso.")
                        % selected.name,
                    "type": "success",
                },
            }

        # Sem lista associada (ou múltiplos grupos): só confirma a
        # sincronização dos registros wl.group, sem importar contatos.
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Grupos sincronizados"),
                "message": _("%s grupo(s) disponível(is) para seleção.") % len(selected),
                "type": "success",
            },
        }


class WlGroupFetchWizardLine(models.TransientModel):
    _name = "wl.group.fetch.wizard.line"
    _description = "Grupo Encontrado no WhatsApp"

    wizard_id = fields.Many2one(
        "wl.group.fetch.wizard", string="Wizard", ondelete="cascade"
    )
    group_id = fields.Many2one("wl.group", string="Grupo (Odoo)")
    name = fields.Char(string="Nome do Grupo")
    participant_count = fields.Integer(string="Participantes")
    selected = fields.Boolean(string="Selecionar")

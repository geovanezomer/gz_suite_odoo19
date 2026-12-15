# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
#
# Log de execução: cada tentativa de disparo de uma regra gera um
# registro aqui — inclusive as que não dispararam. Isso é o que
# permite auditar "por que este lead não recebeu o WhatsApp?" sem
# depender de logs do servidor.

from odoo import api, fields, models


class GzCrmAutomationLog(models.Model):
    _name = "gz.crm.automation.log"
    _description = "Log de Execução — Automação CRM"
    _order = "create_date desc"
    _rec_name = "display_name"

    automation_id = fields.Many2one(
        "gz.crm.automation",
        string="Regra",
        required=True,
        ondelete="cascade",
        index=True,
    )
    lead_id = fields.Many2one(
        "crm.lead",
        string="Lead",
        ondelete="set null",
        index=True,
    )
    company_id = fields.Many2one(
        "res.company",
        string="Empresa",
        index=True,
        readonly=True,
        help=(
            "Empresa do lead no momento do disparo.\n\n"
            "Campo próprio e não related: ``lead_id`` é ondelete='set null', "
            "e um related armazenado recomputaria para vazio quando o lead "
            "fosse apagado — o log perderia a empresa justamente quando ela "
            "só existe aqui. Mesmo motivo dos demais snapshots deste "
            "modelo."
        ),
    )
    display_name = fields.Char(
        compute="_compute_display_name",
        store=False,
    )

    state = fields.Selection(
        [
            ("success", "Sucesso"),
            ("partial", "Parcial"),
            ("skipped", "Ignorada"),
            ("error", "Erro"),
        ],
        string="Estado",
        required=True,
        default="skipped",
    )

    email_status = fields.Selection(
        [
            ("sent", "Enviado"),
            ("skipped", "Não configurado"),
            ("no_recipient", "Sem destinatário"),
            ("error", "Erro"),
        ],
        string="Status e-mail",
        default="skipped",
    )
    whatsapp_status = fields.Selection(
        [
            ("sent", "Enviado"),
            ("skipped", "Não configurado"),
            ("no_recipient", "Sem telefone"),
            ("no_module", "Módulo Whats MKT não instalado"),
            ("opt_out", "Bloqueado por opt-out"),
            ("hourly_limit", "Adiado pelo teto por hora"),
            # FW1: o WhatsApp estava em modo restrito — não enviado e não retentado depois
            ("restrito", "Não enviado (WhatsApp restrito)"),
            ("retrying", "Tentando novamente"),
            ("error", "Erro"),
        ],
        string="Status WhatsApp",
        default="skipped",
    )
    note = fields.Text(
        string="Detalhes",
        help="Mensagem de erro ou motivo da não-execução.",
    )

    # Snapshot dos dados do lead no momento do disparo — permite
    # rastrear execuções mesmo se o lead for excluído depois.
    lead_name_snapshot = fields.Char(string="Assunto do lead")
    lead_email_snapshot = fields.Char(string="E-mail do lead")
    lead_phone_snapshot = fields.Char(string="Telefone do lead")

    @staticmethod
    def _snapshot_lead(lead):
        return {
            "lead_name_snapshot": lead.name or "",
            "lead_email_snapshot": lead.email_from or "",
            "lead_phone_snapshot": lead.phone or "",
            "company_id": lead.company_id.id or False,
        }

    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "%s → %s" % (
                rec.automation_id.name or "?",
                rec.lead_name_snapshot or (rec.lead_id.name if rec.lead_id else "?"),
            )

    # @api.model_create_multi é obrigatório no Odoo 17+: sem ele o ORM
    # entrega um dict único, não a lista. O `isinstance` abaixo mascarava
    # a ausência — funcionava, mas por acidente, e o método ficava fora
    # do protocolo de criação em lote (o super() em lote nunca era
    # exercitado). Com o decorador, o ORM sempre entrega lista.
    @api.model_create_multi
    def create(self, vals_list):
        if not isinstance(vals_list, list):
            vals_list = [vals_list]
        # Enriquecemos cada registro com snapshot do lead — no momento
        # do log, sem depender do lead continuar existindo.
        for vals in vals_list:
            lead_id = vals.get("lead_id")
            if lead_id and not (vals.get("lead_name_snapshot")
                                and vals.get("company_id")):
                lead = self.env["crm.lead"].browse(lead_id).exists()
                if lead:
                    # setdefault: não sobrescreve o que o chamador informou
                    # explicitamente.
                    for chave, valor in self._snapshot_lead(lead).items():
                        vals.setdefault(chave, valor)
        return super().create(vals_list)

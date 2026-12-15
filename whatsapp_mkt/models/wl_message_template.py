# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)

from odoo import fields, models


class WlMessageTemplate(models.Model):
    """Template de mensagem reutilizável — evita redigitar o mesmo texto
    em toda campanha nova. Selecionável direto no formulário da campanha."""

    _name = "wl.message.template"
    _description = "Template de Mensagem WhatsApp"
    _order = "name"

    name = fields.Char(string="Nome", required=True)
    active = fields.Boolean(string="Ativo", default=True)
    category = fields.Char(string="Categoria")
    body = fields.Text(string="Mensagem", required=True)
    notes = fields.Text(string="Observações")

    # ── Meta Cloud API — templates pré-aprovados ────────────────────
    # A API oficial da Meta só permite texto livre dentro de 24h após a
    # última mensagem do CLIENTE. Fora dessa janela, é obrigatório usar
    # um template com esse status aprovado pela própria Meta (cadastrado
    # no WhatsApp Manager, não pelo Odoo). Esses campos só documentam
    # esse status — a aprovação em si acontece no painel da Meta.
    is_meta_approved = fields.Boolean(
        string="Aprovado pela Meta",
        help="Marque somente depois que este template for de fato "
             "aprovado no WhatsApp Manager da Meta. Só assim ele pode "
             "ser usado fora da janela de 24h.",
    )
    meta_template_name = fields.Char(
        string="Nome do template na Meta",
        help="Precisa ser IDÊNTICO ao nome cadastrado no WhatsApp Manager "
             "(minúsculo, sem espaço — ex: 'lembrete_evento_24h').",
    )
    meta_template_category = fields.Selection(
        selection=[
            ("marketing", "Marketing"),
            ("utility", "Utilidade"),
            ("authentication", "Autenticação"),
        ],
        string="Categoria na Meta",
    )
    meta_template_language = fields.Char(
        string="Idioma do template na Meta", default="pt_BR",
    )

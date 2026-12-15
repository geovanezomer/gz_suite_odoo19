# -*- coding: utf-8 -*-
"""Todo e-mail do Odoo no visual Convsul (03/10/2026) — camada 1.

O Odoo 19 escolhe o layout num ponto só para cada caminho:
* notificações (histórico, seguidores): mail.thread._notify_by_email_render_layout;
* e-mails por template: mail.render.mixin._render_encapsulate.
Quando o layout pedido é um dos NATIVOS, ele é trocado pelo da Convsul. Os
nativos não são alterados (quem os herda continua funcionando), e um layout
próprio de outro módulo não é tocado.

Interruptor de emergência: ir.config_parameter gz_email.layout_convsul = 0
devolve o visual nativo, sem instalação."""
from odoo import models

LAYOUTS_NATIVOS = frozenset({
    "mail.mail_notification_layout",
    "mail.mail_notification_light",
    "mail.mail_notification_layout_with_responsible_signature",
})
LAYOUT_NOTIFICACAO = "gz_addons.layout_notificacao_convsul"
LAYOUT_TEMPLATE = "gz_base.layout_email_associado"


def _layout_convsul_ligado(env):
    valor = env["ir.config_parameter"].sudo().get_param("gz_email.layout_convsul", "1")
    return str(valor).strip().lower() not in ("0", "false", "no", "")


class MailThreadLayoutConvsul(models.AbstractModel):
    _inherit = "mail.thread"

    def _notify_by_email_render_layout(self, message, recipients_group, msg_vals=False,
                                       render_values=None):
        msg_vals = msg_vals or {}
        pedido = (msg_vals["email_layout_xmlid"] if "email_layout_xmlid" in msg_vals
                  else message.email_layout_xmlid)
        if (not pedido or pedido in LAYOUTS_NATIVOS) and _layout_convsul_ligado(self.env):
            msg_vals = dict(msg_vals, email_layout_xmlid=LAYOUT_NOTIFICACAO)
        return super()._notify_by_email_render_layout(
            message, recipients_group, msg_vals=msg_vals, render_values=render_values)


class MailRenderMixinLayoutConvsul(models.AbstractModel):
    _inherit = "mail.render.mixin"

    def _render_encapsulate(self, layout_xmlid, html, add_context=None, context_record=None):
        if layout_xmlid in LAYOUTS_NATIVOS and _layout_convsul_ligado(self.env):
            layout_xmlid = LAYOUT_TEMPLATE
        return super()._render_encapsulate(layout_xmlid, html, add_context=add_context,
                                           context_record=context_record)

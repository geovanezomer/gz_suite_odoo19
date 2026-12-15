# -*- coding: utf-8 -*-
"""Camada 1 (03/10/2026): todo e-mail do Odoo no visual Convsul.

Pelo caminho REAL: uma mensagem postada no histórico gera o mail.mail, e o
corpo dele mostra qual moldura foi aplicada — a do associado para contatos,
a interna para usuários internos. O layout nativo do Odoo não é alterado."""
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "gz_layout_email")
class TestLayoutConvsul(TransactionCase):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_email.layout_convsul", "1")
        self.documento = self.env["res.partner"].create({"name": "Documento de teste"})
        self.cliente = self.env["res.partner"].create({"name": "Associado Teste",
                                                       "email": "associado.teste@example.com"})
        self.usuario = new_test_user(self.env, login="interno_layout", groups="base.group_user",
                                     email="interno.layout@example.com")
        self.usuario.notification_type = "email"

    def _corpo_para(self, parceiro):
        self.documento.with_context(mail_notify_force_send=False).message_post(
            body="Olá, mensagem de teste.", partner_ids=parceiro.ids,
            message_type="comment", subtype_xmlid="mail.mt_comment")
        mail = self.env["mail.mail"].sudo().search(
            [("recipient_ids", "in", parceiro.ids)], order="id desc", limit=1)
        self.assertTrue(mail, "a notificação gerou o e-mail")
        return str(mail.body_html)

    def test_contato_recebe_a_moldura_do_associado_com_rodape(self):
        corpo = self._corpo_para(self.cliente)
        self.assertIn("CENTRO MÉDICO", corpo)
        self.assertIn("Não é plano de saúde", corpo, "o rodapé sai SEMPRE, mesmo com autor externo")
        self.assertIn("mensagem de teste", corpo)
        self.assertNotIn("aviso interno", corpo)

    def test_usuario_interno_recebe_o_aviso_interno(self):
        corpo = self._corpo_para(self.usuario.partner_id)
        self.assertIn("aviso interno", corpo)
        self.assertNotIn("Não é plano de saúde", corpo)

    def test_interruptor_devolve_o_visual_nativo(self):
        self.env["ir.config_parameter"].sudo().set_param("gz_email.layout_convsul", "0")
        corpo = self._corpo_para(self.cliente)
        self.assertNotIn("CENTRO MÉDICO", corpo)
        self.assertIn("mensagem de teste", corpo)

    def test_template_com_layout_nativo_vira_o_do_associado(self):
        template = self.env["mail.template"].create({
            "name": "Teste de layout", "model_id": self.env["ir.model"]._get_id("res.partner"),
            "subject": "Teste", "email_to": "associado.teste@example.com",
            "body_html": "<p>Corpo do template de teste.</p>",
            "email_layout_xmlid": "mail.mail_notification_light"})
        mail_id = template.send_mail(self.cliente.id, force_send=False)
        corpo = str(self.env["mail.mail"].sudo().browse(mail_id).body_html)
        self.assertIn("CENTRO MÉDICO", corpo)
        self.assertIn("Corpo do template de teste", corpo)

    def test_layout_proprio_de_outro_modulo_nao_e_tocado(self):
        template = self.env["mail.template"].create({
            "name": "Teste layout interno", "model_id": self.env["ir.model"]._get_id("res.partner"),
            "subject": "Teste", "email_to": "x@example.com", "body_html": "<p>Interno.</p>",
            "email_layout_xmlid": "gz_base.layout_email_interno"})
        corpo = str(self.env["mail.mail"].sudo().browse(
            template.send_mail(self.cliente.id, force_send=False)).body_html)
        self.assertIn("aviso interno", corpo, "o layout escolhido pelo template é respeitado")

    def test_layout_nao_usa_env(self):
        """A regra da casa: template de e-mail não usa `env` no QWeb."""
        arch = self.env.ref("gz_addons.layout_notificacao_convsul").arch
        self.assertNotIn("env[", arch)

# -*- coding: utf-8 -*-
"""Debranding de e-mail sem depender de env no template.

O defeito que originou estes testes apareceu longe da causa: **falha ao
alterar a senha de um usuário**, com ``KeyError: 'env'`` vindo de dentro
do QWeb. O e-mail de redefinição usa o layout
``mail.mail_notification_light``, que o Odoo renderiza num contexto
reduzido — sem ``env``. Os templates de debranding liam a configuração
por ``env['ir.config_parameter']``, e quebravam ali.

Quem visse o erro no wizard de senha não associaria a uma
personalização de rodapé de e-mail. É o tipo de acoplamento que só
aparece quando alguém executa o caminho inteiro.

O teste renderiza os DOIS layouts. O padrão sempre funcionou; o `light`
era o que quebrava — e testar só um deixaria o defeito passar de novo.
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_debranding")
class TestDebrandingEmail(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.param = cls.env["ir.config_parameter"].sudo()
        cls.param.set_param("gz_addons.footer_custom_text", "CONVSUL")
        cls.param.set_param("gz_addons.footer_custom_link",
                            "https://gzx.com.br")
        cls.param.set_param("gz_addons.hide_powered_by", "True")

    # ── A ponte de configuração ───────────────────────────────────────

    def test_company_espelha_os_parametros(self):
        """company é o único objeto disponível nos dois layouts."""
        company = self.env.company
        company.invalidate_recordset()
        self.assertEqual(company.gz_footer_texto, "CONVSUL")
        self.assertEqual(company.gz_footer_link, "https://gzx.com.br")
        self.assertTrue(company.gz_ocultar_powered_by)

    def test_campos_nao_sao_armazenados(self):
        """A fonte da verdade continua sendo o ir.config_parameter.

        Armazenados, mudar a configuração deixaria as empresas
        desatualizadas até alguém recomputar.
        """
        for campo in ("gz_footer_texto", "gz_footer_link",
                      "gz_ocultar_powered_by"):
            self.assertFalse(
                self.env["res.company"]._fields[campo].store,
                "%s não deveria ser armazenado" % campo)

    def test_reflete_mudanca_de_parametro(self):
        self.param.set_param("gz_addons.footer_custom_text", "OUTRO")
        self.env.company.invalidate_recordset()
        self.assertEqual(self.env.company.gz_footer_texto, "OUTRO")

    # ── Os templates renderizam ───────────────────────────────────────

    def _renderiza(self, xmlid):
        """Renderiza o layout com o contexto que ele de fato exige.

        O rodapé vive dentro de <div t-if="show_footer">, e show_footer
        NÃO é uma variável de entrada — o template a calcula::

            t-set="show_footer" t-value="email_notification_force_footer
                or (email_notification_allow_footer and show_header
                    and author_user and author_user._is_internal())"

        Passar show_footer=True no contexto não adianta: o t-set
        sobrescreve com o resultado do cálculo, que dá falso sem as
        outras variáveis. Foi o que fez este teste acusar o produto duas
        vezes por um defeito dele mesmo.

        email_notification_force_footer=True é o atalho previsto pelo
        próprio Odoo — é a primeira condição do 'or', e existe
        justamente para forçar o rodapé sem montar o resto.
        """
        return self.env["ir.qweb"]._render(xmlid, {
            "company": self.env.company,
            "email_notification_force_footer": True,
            "email_notification_force_header": True,
            "message": self.env["mail.message"],
            "record_name": "Teste",
            "model_description": "",
            "subtitles": [],
            "is_discussion": False,
            "show_unfollow": False,
            "signature": "",
            "website_url": "",
            "lang": "pt_BR",
        })


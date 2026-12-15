# -*- coding: utf-8 -*-
"""FW1 (22/10/2026): a assinatura no modo restrito do WhatsApp.

O código de confirmação sai (é o que o dono manteve); o link mandado por rotina ou por código não
sai pelo WhatsApp (o e-mail segue); o "Enviar"/"Reenviar" da tela — que leva a marca de envio
manual no contexto do botão — sai. Contra o código anterior, o código não levava a marca de código
e a camada de envio não distinguia nada.
"""
from unittest.mock import MagicMock, patch

from odoo.tests import TransactionCase, tagged

from .test_configuracoes import REQ, _param, _pedido

PROVEDOR = "odoo.addons.whatsapp_mkt.models.wl_provider.get_provider"


@tagged("post_install", "-at_install", "gz_up_fw1")
class TestFw1Assinatura(TransactionCase):

    def setUp(self):
        super().setUp()
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param("gz_whatsapp.modo_envio", "restrito")
        ICP.set_param("wl.test_mode", "False")
        ICP.set_param("wl.max_per_hour", "0")
        _param(self.env, "link_email", "True")
        _param(self.env, "link_whatsapp", "True")
        _param(self.env, "codigo_whatsapp", "True")
        _param(self.env, "codigo_exigir", False)
        self.provedor = MagicMock()
        for trava in (patch(REQ + "._gz_whatsapp_configurado", return_value=True),
                      patch(PROVEDOR, return_value=self.provedor)):
            trava.start()
            self.addCleanup(trava.stop)

    def _novo(self):
        return _pedido(self.env, [{"nome": "Ana", "email": "ana@example.com",
                                   "telefone": "48999990077"}])

    def test_link_por_rotina_nao_sai_pelo_whatsapp(self):
        pedido = self._novo()
        pedido.action_enviar()                       # chamado por código (sem a marca do botão)
        self.provedor.send_text.assert_not_called()
        self.assertTrue(pedido.log_ids.filtered(
            lambda l: "WhatsApp NÃO enviado" in (l.notas or "")
            and "modo restrito" in (l.notas or "")))

    def test_botao_enviar_e_manual(self):
        pedido = self._novo()
        pedido.with_context(gz_wa_manual=True).action_enviar()
        self.provedor.send_text.assert_called_once()

    def test_codigo_sai_no_restrito(self):
        pedido = self._novo()
        pedido.action_enviar()
        self.provedor.send_text.reset_mock()
        enviado, _msg = pedido.signatario_ids.gz_enviar_codigo()
        self.assertTrue(enviado)
        self.provedor.send_text.assert_called_once()

    def test_botoes_da_tela_levam_a_marca(self):
        arquitetura = self.env.ref("gz_sign.view_gz_sign_request_form").arch
        for botao in ("action_enviar", "action_reenviar"):
            trecho = arquitetura.split('name="%s"' % botao, 1)[1].split("/>", 1)[0]
            self.assertIn("gz_wa_manual", trecho, botao)

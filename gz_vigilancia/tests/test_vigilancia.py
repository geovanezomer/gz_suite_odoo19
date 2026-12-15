# -*- coding: utf-8 -*-
"""Vigilância das integrações: as integrações são SEMPRE simuladas."""
from unittest.mock import MagicMock, patch

from odoo.tests import TransactionCase, tagged

PROVEDOR = "odoo.addons.whatsapp_mkt.models.wl_provider.get_provider"


@tagged("post_install", "-at_install")
class TestVigilancia(TransactionCase):

    def setUp(self):
        super().setUp()
        self.Alerta = self.env["gz.alerta"]
        self.principal = self.env.ref("base.main_company")

    def _codigos(self, itens):
        return {i["codigo"] for i in itens}

    def test_whatsapp_desconectado_so_na_empresa_principal(self):
        if "wl.campaign.recipient" not in self.env:
            self.skipTest("Whats MKT não instalado")
        falso = MagicMock()
        falso.check_connection.return_value = (False, "Instância desconectada.")
        with patch(PROVEDOR, return_value=falso):
            itens = self.Alerta._gz_vig_whatsapp(self.principal)
            outra = self.env["res.company"].create({"name": "Outra Vigilância"})
            outros = self.Alerta._gz_vig_whatsapp(outra)
        self.assertIn("whatsapp_desconectado", self._codigos(itens))
        self.assertFalse(outros, "o sistema inteiro é conferido uma vez só")

    def test_whatsapp_conectado_nao_avisa(self):
        if "wl.campaign.recipient" not in self.env:
            self.skipTest("Whats MKT não instalado")
        falso = MagicMock()
        falso.check_connection.return_value = (True, "ok")
        with patch(PROVEDOR, return_value=falso):
            itens = self.Alerta._gz_vig_whatsapp(self.principal)
        self.assertNotIn("whatsapp_desconectado", self._codigos(itens))

    def test_conferencia_que_quebra_nao_derruba_as_outras(self):
        with patch.object(type(self.Alerta), "_gz_vig_whatsapp", side_effect=RuntimeError("x")):
            self.Alerta._gz_fontes(self.principal)   # não levanta

    def test_asaas_sem_conexao(self):
        Provedor = self.env["payment.provider"].sudo()
        if "asaas_api_key" not in Provedor._fields:
            self.skipTest("Asaas não instalado")
        provedor = Provedor.search([("code", "=", "asaas")], limit=1)
        if not provedor:
            self.skipTest("sem provedor Asaas nesta base")
        provedor.write({"state": "test", "company_id": self.principal.id})
        cliente = MagicMock()
        cliente.get_balance.side_effect = ConnectionError("chave inválida")
        with patch.object(type(provedor), "_get_asaas_client", return_value=cliente):
            itens = self.Alerta._gz_vig_asaas(self.principal)
        self.assertIn("asaas_sem_conexao", self._codigos(itens))

    def test_nota_com_erro(self):
        Fatura = self.env["account.move"].sudo()
        if "l10n_br_fiscal_state" not in Fatura._fields:
            self.skipTest("emissão de notas não instalada")
        nota = Fatura.search([("company_id", "=", self.principal.id),
                              ("move_type", "=", "out_invoice")], limit=1)
        if not nota:
            self.skipTest("sem fatura de cliente nesta base")
        self.env.cr.execute("UPDATE account_move SET l10n_br_fiscal_state = 'error' WHERE id = %s",
                            (nota.id,))
        Fatura.invalidate_model()
        itens = self.Alerta._gz_vig_notas(self.principal)
        self.assertIn("nfse_erro", self._codigos(itens))

    def test_eventos_cadastrados(self):
        Evento = self.env["gz.alerta.evento"].sudo()
        for codigo in ("whatsapp_desconectado", "whatsapp_falhas", "nfse_erro",
                       "nfse_travada", "asaas_sem_conexao"):
            self.assertTrue(Evento.search([("codigo", "=", codigo)]), codigo)

    def test_alerta_chega_no_sino(self):
        usuario = self.env.ref("base.user_admin")
        self.env["gz.alerta.destinatario"].sudo().create({
            "name": "Teste Sino", "company_id": self.principal.id, "user_id": usuario.id,
            "severidade_minima": "informativo"})
        alerta = self.Alerta.gz_emitir(
            "asaas_sem_conexao", "Teste do sino", "Linha 1\nLinha <2>",
            assinatura="teste-sino-unico", company=self.principal)
        self.assertTrue(alerta)
        # Uma mensagem POR DESTINATÁRIO: na cópia da produção o usuário já é
        # destinatário da empresa principal, então pode haver mais de uma.
        mensagens = alerta.message_ids.filtered(lambda m: m.subject == "Teste do sino")
        self.assertTrue(mensagens)
        self.assertIn(usuario.partner_id, mensagens.partner_ids)
        for mensagem in mensagens:
            self.assertEqual(mensagem.author_id, self.env.ref("base.partner_root"))
            self.assertIn("&lt;2&gt;", mensagem.body, "o texto é escapado")

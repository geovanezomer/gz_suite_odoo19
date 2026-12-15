# -*- coding: utf-8 -*-
"""Envio e cancelamento amigáveis (02/10/2026).

O webhook da Focus confirmava o mesmo fato na mesma fatura, ao mesmo tempo
que a tela: as gravações colidiam, o Odoo repetia a ação da tela e a
repetição dava ERRO sobre algo que tinha dado certo. E o cancelamento,
assíncrono na Focus, tratava "em processamento" como resposta inesperada.
A Focus é SEMPRE simulada."""
from unittest.mock import MagicMock, patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

WIZARD = "odoo.addons.gz_emissao_notas_focus.wizard.fiscal_cancel_wizard"


@tagged("post_install", "-at_install", "gz_nfse_amigavel")
class TestEnvioCancelamentoAmigaveis(TransactionCase):

    def setUp(self):
        super().setUp()
        cliente = self.env["res.partner"].create({"name": "Tomador Amigável"})
        self.fatura = self.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": cliente.id,
            "invoice_line_ids": [(0, 0, {"name": "Serviço", "quantity": 1, "price_unit": 10.0})]})
        self.fatura.sudo().write({"l10n_br_fiscal_state": "authorized",
                                  "l10n_br_fiscal_number": "39",
                                  "l10n_br_fiscal_ref": "NFS000104-000002"})

    def _wizard(self):
        modelo = self.env.registry.models.get("l10n_br.fiscal.cancel.wizard")
        if modelo is None:
            self.skipTest("assistente de cancelamento com outro nome nesta versão")
        return self.env["l10n_br.fiscal.cancel.wizard"].create({
            "move_id": self.fatura.id, "justificativa": "Nota emitida com perfil incorreto"})

    def _cliente(self, cancelar, consultas=()):
        cliente = MagicMock()
        cliente.cancel_nfse.return_value = cancelar
        cliente.consult_nfse.side_effect = list(consultas) or [cancelar]
        return cliente

    def test_cancelamento_repetido_de_nota_ja_cancelada_e_sucesso(self):
        self.fatura.sudo().l10n_br_fiscal_state = "cancelled"
        wizard = self._wizard()
        cliente = self._cliente({"status": "cancelado"})
        with patch.object(type(self.fatura.company_id), "_get_fiscal_api_client", return_value=cliente), \
                patch.object(type(wizard), "_gz_encaminhar_fatura", return_value={}):
            wizard.action_confirm_cancel()
        cliente.cancel_nfse.assert_not_called()

    def test_cancelamento_assincrono_termina_cancelado(self):
        wizard = self._wizard()
        cliente = self._cliente({"status": "processando_cancelamento"},
                                [{"status": "autorizado"}, {"status": "cancelado"}])
        with patch.object(type(self.fatura.company_id), "_get_fiscal_api_client", return_value=cliente), \
                patch.object(type(wizard), "_gz_encaminhar_fatura", return_value={}), \
                patch(WIZARD + ".time.sleep"):
            wizard.action_confirm_cancel()
        self.assertEqual(self.fatura.l10n_br_fiscal_state, "cancelled")

    def test_recusa_da_prefeitura_diz_que_a_nota_continua(self):
        wizard = self._wizard()
        cliente = self._cliente({"status": "erro_cancelamento",
                                 "erros": [{"mensagem": "Prazo de cancelamento expirado"}]})
        with patch.object(type(self.fatura.company_id), "_get_fiscal_api_client", return_value=cliente), \
                patch(WIZARD + ".time.sleep"):
            with self.assertRaisesRegex(UserError, "CONTINUA"):
                wizard.action_confirm_cancel()
        self.assertEqual(self.fatura.l10n_br_fiscal_state, "authorized")

    def test_envio_repetido_de_nota_autorizada_nao_e_erro(self):
        dados = {self.fatura: {"extra_edis": {"br_nfse": True}}}
        with patch.object(type(self.fatura), "gz_emitir_nota") as emitir:
            self.env["account.move.send"]._call_web_service_before_invoice_pdf_render(dados)
        emitir.assert_not_called()
        self.assertFalse(dados[self.fatura].get("error"), "sem erro na tela")

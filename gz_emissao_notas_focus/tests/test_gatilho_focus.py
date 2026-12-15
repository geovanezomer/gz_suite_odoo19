# -*- coding: utf-8 -*-
"""Registro do aviso (gatilho) da Focus — 26/09/2026.

O módulo tinha o recebedor e um gerador de token, mas não cadastrava o
endereço na Focus; o cadastro não existe no painel, só na API (/v2/hooks).
Estes testes usam um DUBLÊ do cliente: nenhuma chamada sai para a Focus.
"""
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from odoo.addons.gz_emissao_notas_focus.models.focus_nfe_client import (
    FocusNFeClient,
)

CNPJ = "29979661000192"


class _FocusFalsa:
    """Guarda os gatilhos e a ORDEM das operações.

    Os métodos entram na classe do cliente JÁ vinculados a este objeto:
    por isso não recebem o cliente como argumento."""

    def __init__(self, existentes=None):
        self.gatilhos = list(existentes or [])
        self.operacoes = []
        self._proximo = 900

    def listar(self):
        return [dict(g) for g in self.gatilhos]

    def criar(self, cnpj, evento, url):
        self._proximo += 1
        g = {"id": str(self._proximo), "cnpj": cnpj, "event": evento, "url": url}
        self.gatilhos.append(g)
        self.operacoes.append(("criar", g["id"]))
        return dict(g)

    def excluir(self, gatilho_id):
        self.gatilhos = [g for g in self.gatilhos if g["id"] != gatilho_id]
        self.operacoes.append(("excluir", gatilho_id))
        return {}


@tagged("post_install", "-at_install", "gz_gatilho_focus")
class TestGatilhoFocus(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.with_context(no_vat_validation=True).write({
            "vat": CNPJ, "l10n_br_fiscal_api_token": "token-de-teste"})
        cls.env["ir.config_parameter"].sudo().set_param(
            "web.base.url", "https://odoo.exemplo.com.br")

    def _rodar(self, focus):
        with patch.object(FocusNFeClient, "listar_gatilhos", focus.listar), \
                patch.object(FocusNFeClient, "criar_gatilho", focus.criar), \
                patch.object(FocusNFeClient, "excluir_gatilho", focus.excluir):
            return self.empresa.action_gz_registrar_gatilho_focus()

    def _url(self):
        return "https://odoo.exemplo.com.br/gz/focus/webhook/%s" % (
            self.empresa.sudo().l10n_br_focus_webhook_token)

    def test_registra_quando_nao_ha_aviso(self):
        focus = _FocusFalsa()
        self._rodar(focus)
        self.assertEqual(len(focus.gatilhos), 1)
        g = focus.gatilhos[0]
        self.assertEqual((g["cnpj"], g["event"], g["url"]),
                         (CNPJ, "nfsen", self._url()))
        self.assertEqual(self.empresa.sudo().l10n_br_focus_gatilho_id, g["id"])

    def test_nao_duplica_o_mesmo_endereco(self):
        focus = _FocusFalsa()
        self._rodar(focus)
        self._rodar(focus)
        self.assertEqual(len(focus.gatilhos), 1)
        self.assertEqual([op for op, _id in focus.operacoes], ["criar"])

    def test_substitui_o_nosso_antigo_sem_tocar_nos_outros(self):
        """O novo nasce ANTES de o antigo sair: nunca fica sem aviso."""
        focus = _FocusFalsa([
            {"id": "1", "cnpj": CNPJ, "event": "nfsen",
             "url": "https://odoo.exemplo.com.br/gz/focus/webhook/velho"},
            {"id": "2", "cnpj": CNPJ, "event": "nfsen",
             "url": "https://outro-sistema.com.br/avisos"},
        ])
        self._rodar(focus)
        ids = {g["id"] for g in focus.gatilhos}
        self.assertNotIn("1", ids)
        self.assertIn("2", ids, "Aviso de outro sistema não pode ser tocado.")
        self.assertEqual([op for op, _id in focus.operacoes],
                         ["criar", "excluir"])

    def test_endereco_sem_https_e_recusado(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "web.base.url", "http://localhost:8069")
        with self.assertRaises(UserError):
            self._rodar(_FocusFalsa())

    def test_trocar_o_token_invalida_o_aviso(self):
        focus = _FocusFalsa()
        self._rodar(focus)
        self.empresa.action_gz_gerar_token_webhook()
        self.assertFalse(self.empresa.sudo().l10n_br_focus_gatilho_id)

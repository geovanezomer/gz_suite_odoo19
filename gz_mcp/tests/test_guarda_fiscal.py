# -*- coding: utf-8 -*-
"""Guarda fiscal do MCP — 22/09/2026. Falha contra o código anterior.

`_gz_nota_autorizada` consultava três campos que NENHUM módulo desta
base declara. Devolvia None sempre: o plano aprovava e só o
`button_draft` da Focus recusava, depois da aprovação do operador.
"""
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

# O MÓDULO, não a classe: classe TestCase importada é coletada de novo
# pelo carregador e a suíte vizinha rodaria duas vezes.
from . import test_ferramentas_novas as _vizinha


@tagged("post_install", "-at_install", "gz_guarda_fiscal")
class TestGuardaFiscal(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # `_gz_env` confere a allow-list do gateway antes do ACL.
        cls.env["ai.tool.access"].sudo().search([
            ("model_name", "in", ["account.move", "account.move.line"]),
        ]).write({"allow_read": True, "allow_update": True})
        cls.cliente = cls.env["res.partner"].create(
            {"name": "Cliente Guarda Fiscal", "vat": "11444777000161"})
        cls.hoje = date.today()
        cls.company = cls.env.company
        cls.Tool = cls.env["ai.tool"]

    # O mesmo construtor e o mesmo acerto de número latam da suíte
    # vizinha — reusados, não reescritos.
    _gz_numero_latam = _vizinha.TestFerramentasNovas._gz_numero_latam
    _fatura = _vizinha.TestFerramentasNovas._fatura

    def setUp(self):
        super().setUp()
        if "l10n_br_fiscal_state" not in self.env["account.move"]._fields:
            self.skipTest("gz_emissao_notas_focus não instalado.")

    def test_autorizada_e_detectada(self):
        move = self._fatura()
        move.l10n_br_fiscal_state = "authorized"
        self.assertEqual(self.Tool._gz_nota_autorizada(move),
                         ("l10n_br_fiscal_state", "authorized"))

    def test_em_emissao_tambem_trava(self):
        """A Focus trava `pending` no button_draft; o plano tem de travar
        o mesmo, ou aprova o que a aplicação vai recusar."""
        move = self._fatura()
        move.l10n_br_fiscal_state = "pending"
        self.assertTrue(self.Tool._gz_nota_autorizada(move))

    def test_nao_enviada_nao_trava(self):
        """Falso positivo treina o operador a ignorar a guarda."""
        move = self._fatura()
        move.l10n_br_fiscal_state = "not_sent"
        self.assertIsNone(self.Tool._gz_nota_autorizada(move))

    def test_reclassificar_recusa_no_plano(self):
        move = self._fatura()
        move.l10n_br_fiscal_state = "authorized"
        linha = move.invoice_line_ids[:1]
        with self.assertRaisesRegex(UserError, "Nada foi planejado"):
            self.Tool._gz_reclass_plano({
                "company_id": move.company_id.id, "move_ids": [move.id],
                "motivo": "teste", "mudancas": [
                    {"line_id": linha.id, "name": "outra descrição"}]})

    def test_reclassificar_revalida_na_aplicacao(self):
        """Nota autorizada ENTRE o plano e o token."""
        move = self._fatura()
        linha = move.invoice_line_ids[:1]
        plano = self.Tool._gz_reclass_plano({
            "company_id": move.company_id.id, "move_ids": [move.id],
            "motivo": "teste", "mudancas": [
                {"line_id": linha.id, "name": "outra descrição"}]})
        move.l10n_br_fiscal_state = "authorized"
        with self.assertRaisesRegex(UserError, "depois do plano"):
            self.Tool._gz_fatura_reclassificar({"token": plano["token"]})
        self.assertEqual(move.state, "posted")

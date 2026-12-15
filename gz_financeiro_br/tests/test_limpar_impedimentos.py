# -*- coding: utf-8 -*-
"""Impedimentos da limpeza de lançamento.

**Um defeito que sobreviveu porque ninguém testou.**

A proteção contra apagar lançamento com nota fiscal autorizada lia:

```python
situacao = getattr(move, "l10n_br_fiscal_doc_status", False)
if situacao in ("autorizado", "authorized"):
```

Dois erros no mesmo trecho:

* o campo se chama **`l10n_br_fiscal_state`**, não
  `l10n_br_fiscal_doc_status`;
* os valores são **`authorized`/`cancelled`**, não `autorizado`.

O `getattr` devolvia `False` para sempre, a comparação nunca batia, e
**nota autorizada passava pela limpeza sem impedimento nenhum** — sem
erro, sem aviso, deixando o documento órfão na prefeitura enquanto o
lançamento sumia da contabilidade.

O verificador de `getattr` encontrou. Estes testes são a rede para não
voltar.
"""
from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_limpar")
class TestImpedimentosLimpeza(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Move = cls.env["account.move"]
        cls.parceiro = cls.env["res.partner"].create({"name": "Tomador"})
        cls.produto = cls.env["product.product"].create({
            "name": "Serviço", "type": "service", "list_price": 100.0})

    def _fatura(self, estado_fiscal=None):
        move = self.Move.create({
            "move_type": "out_invoice",
            "partner_id": self.parceiro.id,
            "invoice_date": fields.Date.context_today(self.Move),
            "invoice_line_ids": [(0, 0, {
                "product_id": self.produto.id,
                "quantity": 1, "price_unit": 100.0})],
        })
        if estado_fiscal and "l10n_br_fiscal_state" in move._fields:
            move.sudo().l10n_br_fiscal_state = estado_fiscal
        return move

    def _exige_campo_fiscal(self):
        if "l10n_br_fiscal_state" not in self.Move._fields:
            self.skipTest("Base sem gz_emissao_notas_focus instalado.")

    # ── A proteção que não funcionava ─────────────────────────────────

    def test_nota_autorizada_impede_a_limpeza(self):
        """O defeito original: passava direto.

        Documento autorizado existe na prefeitura, e o lançamento é o
        espelho dele. Apagar aqui deixa a nota órfã.
        """
        self._exige_campo_fiscal()
        fatura = self._fatura("authorized")
        impedimentos = fatura._gz_verificar_impedimentos()
        self.assertTrue(
            impedimentos,
            "Nota autorizada tem que impedir — era exatamente isto que "
            "o nome de campo errado deixava passar.")

    def test_nota_cancelada_tambem_impede(self):
        """Cancelada ainda existe como documento — o cancelamento é um
        evento sobre ela, não o desaparecimento dela."""
        self._exige_campo_fiscal()
        impedimentos = self._fatura("cancelled")._gz_verificar_impedimentos()
        self.assertTrue(impedimentos)

    def test_a_mensagem_diz_o_status(self):
        """Impedir sem dizer por quê obriga a investigar."""
        self._exige_campo_fiscal()
        impedimentos = self._fatura("authorized")._gz_verificar_impedimentos()
        texto = " ".join(str(i) for i in impedimentos)
        self.assertIn("authorized", texto)
        self.assertIn("prefeitura", texto)

    # ── E o que deve continuar passando ───────────────────────────────

    def test_nota_com_erro_nao_impede(self):
        """Recusada não gerou documento — não há o que ficar órfão."""
        self._exige_campo_fiscal()
        impedimentos = self._fatura("error")._gz_verificar_impedimentos()
        texto = " ".join(str(i) for i in impedimentos)
        self.assertNotIn("prefeitura", texto)

    def test_nunca_enviada_nao_impede(self):
        self._exige_campo_fiscal()
        impedimentos = self._fatura("not_sent")._gz_verificar_impedimentos()
        texto = " ".join(str(i) for i in impedimentos)
        self.assertNotIn("prefeitura", texto)

    def test_sem_o_modulo_fiscal_nao_quebra(self):
        """A verificação usa `in move._fields`, não `getattr` — numa base
        sem o módulo fiscal, não há campo e não há impedimento fiscal."""
        impedimentos = self._fatura()._gz_verificar_impedimentos()
        self.assertIsInstance(impedimentos, list)

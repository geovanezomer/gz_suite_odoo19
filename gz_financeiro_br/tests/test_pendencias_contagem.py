# -*- coding: utf-8 -*-
"""Contagem de duplicatas e a conta que ninguém concilia.

**F4 — o número dobrado.** A consulta faz auto-join com `m2.id <> m1.id`,
que é SIMÉTRICO: o par (A,B) volta duas vezes — como `m1=A` e como
`m1=B`. A `quantidade` exibida era 2 para uma única duplicata, e o
operador procurava um segundo par que não existia.

**F5 — o pior caso escapando.** A varredura pulava o diário sem nenhum
extrato, com a justificativa de que podia ser recém-criado. A
justificativa vale enquanto ele não movimenta — mas um diário que JÁ TEM
lançamento e nunca teve extrato é o caso mais grave da lista, e era o
único que não aparecia nela. A distinção certa é entre "conta nova" e
"conta que ninguém concilia", e quem responde é a existência de
movimento.

O teste `test_contas_sem_extrato_ignora_diario_novo` em
`test_pagamento_bloco.py` continua valendo, e de propósito: a correção
não pode passar a acusar diário recém-criado.
"""
from datetime import date, timedelta

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_pendencias_contagem")
class TestPendenciasContagem(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Pendencias = cls.env["gz.pendencias.financeiro"]
        cls.empresa = cls.env.company
        cls.fornecedor = cls.env["res.partner"].create({
            "name": "Fornecedor Duplicata (teste)",
        })

    def _fatura_compra(self, valor, dia):
        fatura = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.fornecedor.id,
            "invoice_date": dia,
            "company_id": self.empresa.id,
            "invoice_line_ids": [(0, 0, {
                "name": "Material",
                "quantity": 1,
                "price_unit": valor,
            })],
        })
        # Fatura de COMPRA precisa de número de documento quando o
        # l10n_latam está instalado — sem ele o `action_post` recusa, e o
        # teste falharia por um motivo que não é o dele.
        if "l10n_latam_document_number" in fatura._fields:
            fatura.l10n_latam_document_number = "%09d" % fatura.id
        fatura.action_post()
        return fatura

    # ══════════════════════════════════════════════════════════════════
    def test_um_par_duplicado_conta_uma_vez(self):
        """A regressão exata: duas faturas iguais são UMA pendência."""
        hoje = date.today()
        self._fatura_compra(1234.56, hoje - timedelta(days=5))
        self._fatura_compra(1234.56, hoje - timedelta(days=3))

        resultado = self.Pendencias._gz_possiveis_duplicatas(
            [self.empresa.id], hoje)
        self.assertTrue(resultado, "O par deveria ter sido encontrado.")
        self.assertEqual(
            resultado["quantidade"], 1,
            "O auto-join é simétrico e devolvia o par duas vezes — uma "
            "duplicata aparecia como duas, e o operador procurava um "
            "segundo par inexistente.")

    def test_duas_duplicatas_distintas_contam_duas(self):
        """O contraponto: a correção não pode passar a esconder par real."""
        hoje = date.today()
        self._fatura_compra(1111.11, hoje - timedelta(days=6))
        self._fatura_compra(1111.11, hoje - timedelta(days=4))
        self._fatura_compra(2222.22, hoje - timedelta(days=6))
        self._fatura_compra(2222.22, hoje - timedelta(days=4))

        resultado = self.Pendencias._gz_possiveis_duplicatas(
            [self.empresa.id], hoje)
        self.assertEqual(resultado["quantidade"], 2)

    def test_valores_diferentes_nao_sao_duplicata(self):
        hoje = date.today()
        self._fatura_compra(300.0, hoje - timedelta(days=5))
        self._fatura_compra(301.0, hoje - timedelta(days=4))

        resultado = self.Pendencias._gz_possiveis_duplicatas(
            [self.empresa.id], hoje)
        self.assertTrue(
            resultado is None or resultado["quantidade"] == 0,
            "Valores diferentes não formam par.")

    def test_janela_de_trinta_dias_e_respeitada(self):
        """Cobrança mensal do mesmo valor não pode virar falso positivo.

        É a razão declarada da janela — assinatura, aluguel, mensalidade.
        """
        hoje = date.today()
        self._fatura_compra(777.0, hoje - timedelta(days=80))
        self._fatura_compra(777.0, hoje - timedelta(days=5))

        resultado = self.Pendencias._gz_possiveis_duplicatas(
            [self.empresa.id], hoje)
        self.assertTrue(
            resultado is None or resultado["quantidade"] == 0,
            "75 dias de distância está fora da janela de 30.")

    # ══════════════════════════════════════════════════════════════════
    def test_diario_com_movimento_e_sem_extrato_e_apontado(self):
        """F5 — o pior caso, que era o único a escapar."""
        diario = self.env["account.journal"].create({
            "name": "Banco Nunca Conciliado (teste)",
            "type": "bank",
            "code": "BNCT",
            "company_id": self.empresa.id,
        })
        # Um lançamento qualquer NO diário: é o que separa "conta nova"
        # de "conta que ninguém concilia".
        self.env["account.move"].create({
            "journal_id": diario.id,
            "date": date.today() - timedelta(days=20),
            "line_ids": [
                (0, 0, {"account_id": diario.default_account_id.id,
                        "debit": 100.0, "credit": 0.0, "name": "Entrada"}),
                (0, 0, {"account_id": diario.default_account_id.id,
                        "debit": 0.0, "credit": 100.0, "name": "Saída"}),
            ],
        }).action_post()

        resultado = self.Pendencias._gz_contas_sem_extrato(
            [self.empresa.id], date.today())
        self.assertTrue(resultado, "O diário deveria aparecer na lista.")
        nomes = [i["titulo"] for i in resultado["itens"]]
        self.assertIn(
            "Banco Nunca Conciliado (teste)", nomes,
            "Conta usada e nunca conciliada é o pior caso, e era o único "
            "que a varredura pulava.")

    def test_diario_nunca_conciliado_tem_detalhe_proprio(self):
        """Data vazia sem explicação confunde mais que ausência de linha."""
        diario = self.env["account.journal"].create({
            "name": "Banco Sem Extrato Detalhe (teste)",
            "type": "bank",
            "code": "BSED",
            "company_id": self.empresa.id,
        })
        self.env["account.move"].create({
            "journal_id": diario.id,
            "date": date.today() - timedelta(days=10),
            "line_ids": [
                (0, 0, {"account_id": diario.default_account_id.id,
                        "debit": 50.0, "credit": 0.0, "name": "E"}),
                (0, 0, {"account_id": diario.default_account_id.id,
                        "debit": 0.0, "credit": 50.0, "name": "S"}),
            ],
        }).action_post()

        resultado = self.Pendencias._gz_contas_sem_extrato(
            [self.empresa.id], date.today())
        item = next(i for i in resultado["itens"]
                    if i["titulo"] == "Banco Sem Extrato Detalhe (teste)")
        self.assertEqual(item["data"], "")
        self.assertIn("Nunca", item["detalhe"])
        self.assertEqual(item["gravidade"], "critico")

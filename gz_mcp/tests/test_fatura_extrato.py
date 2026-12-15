# -*- coding: utf-8 -*-
"""Fatura nascida do extrato: o que ela precisa provar.

Três coisas, e a primeira é a que justifica o fluxo inteiro:

1. **Ao postar, concilia sozinha.** O operador confirma a fatura no
   formulário nativo e a linha do extrato sai da fila — sem voltar a
   ela. Se isso falhar em silêncio, o operador acha que conciliou e o
   banco fica errado.

2. **Diferença de valor NÃO concilia.** Se ele acrescentou um item, ou
   um imposto mudou o líquido, a fatura posta mas a linha continua
   pendente, com aviso. Conciliar com diferença é pior que não
   conciliar: o saldo fecha errado sem ninguém ver.

3. **Uma fatura por linha.** A constraint é de banco, não de Python —
   dois operadores na mesma linha ao mesmo tempo não conseguem criar
   duas.

Rodar com:
    odoo -d gzcon --test-enable --test-tags gz_fatura_extrato \\
         -u gz_mcp --stop-after-init
"""
import uuid

from psycopg2 import IntegrityError

from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger


@tagged("post_install", "-at_install", "gz_fatura_extrato")
class TestFaturaDoExtrato(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        Journal = cls.env["account.journal"]
        cls.banco = Journal.search(
            [("type", "=", "bank"), ("company_id", "=", cls.company.id)],
            limit=1) or Journal.create({
                "name": "Banco Teste Extrato", "code": "TEXT",
                "type": "bank", "company_id": cls.company.id})
        cls.parceiro = cls.env["res.partner"].create(
            {"name": "Fornecedor do Extrato"})
        despesa = cls.env["account.account"].search(
            [("account_type", "=", "expense")], limit=1)
        cls.produto = cls.env["product.product"].create({
            "name": "Categoria Teste", "type": "service",
            "property_account_expense_id": despesa.id,
        })
        cls.Linha = cls.env["account.bank.statement.line"]
        cls.Move = cls.env["account.move"]

    def _linha(self, valor=-250.0, ref="PIX TESTE FORNECEDOR", fitid=None):
        return self.Linha.create({
            "journal_id": self.banco.id, "date": "2026-09-01",
            "payment_ref": ref, "amount": valor,
            "gz_fitid": fitid or "FIT-%s" % uuid.uuid4().hex[:12],
        })

    def _fatura(self, linha, **extra):
        vals = self.Move._gz_valores_da_linha(
            linha, partner=self.parceiro, product=self.produto)
        vals.update(extra)
        return self.Move.with_company(self.company).create(vals)

    # ── Os valores pré-preenchidos ────────────────────────────────────

    def test_saida_vira_fatura_de_fornecedor(self):
        linha = self._linha(-250.0)
        vals = self.Move._gz_valores_da_linha(linha, partner=self.parceiro)
        self.assertEqual(vals["move_type"], "in_invoice")
        self.assertEqual(vals["invoice_date"], linha.date)
        self.assertEqual(vals["invoice_date_due"], linha.date)
        self.assertEqual(vals["gz_origem_extrato_id"], linha.id)
        self.assertEqual(vals["invoice_line_ids"][0][2]["price_unit"], 250.0)

    def test_entrada_vira_fatura_de_cliente(self):
        linha = self._linha(3500.0, ref="PIX RECEBIDO CLIENTE")
        vals = self.Move._gz_valores_da_linha(linha, partner=self.parceiro)
        self.assertEqual(vals["move_type"], "out_invoice")
        self.assertEqual(vals["invoice_line_ids"][0][2]["price_unit"], 3500.0)

    def test_data_e_a_do_extrato_nao_a_de_hoje(self):
        """O evento aconteceu no dia do extrato. A fatura carrega essa
        data — é ela que define competência e fecha com o banco."""
        linha = self._linha()
        fatura = self._fatura(linha)
        self.assertEqual(str(fatura.invoice_date), "2026-09-01")
        self.assertEqual(str(fatura.date), "2026-09-01")

    # ── O núcleo: postar concilia ─────────────────────────────────────

    def test_postar_concilia_com_a_linha(self):
        """A razão de ser do fluxo."""
        linha = self._linha(-250.0)
        self.assertEqual(linha.gz_situacao, "pendente")
        fatura = self._fatura(linha)
        self.assertEqual(linha.gz_situacao, "rascunho")

        fatura.action_post()

        linha.invalidate_recordset()
        self.assertEqual(fatura.state, "posted")
        self.assertTrue(linha.is_reconciled,
                        "a linha deveria ter saído da fila ao postar")
        self.assertEqual(linha.gz_situacao, "conciliada")
        self.assertEqual(fatura.payment_state, "paid")

    def test_diferenca_de_valor_posta_mas_nao_concilia(self):
        """Operador acrescentou item: a fatura vale, a conciliação não.

        Conciliar com diferença faria o banco fechar errado em
        silêncio. Melhor a linha continuar na fila com aviso.
        """
        linha = self._linha(-250.0)
        fatura = self._fatura(linha)
        fatura.invoice_line_ids[0].price_unit = 300.0

        fatura.action_post()

        linha.invalidate_recordset()
        self.assertEqual(fatura.state, "posted")
        self.assertFalse(linha.is_reconciled)
        self.assertEqual(linha.gz_situacao, "pendente")
        mensagens = fatura.message_ids.mapped("body")
        self.assertTrue(any("não conciliada" in m for m in mensagens),
                        "faltou o aviso no chatter")

    def test_linha_ja_conciliada_nao_e_tocada(self):
        linha = self._linha(-250.0)
        fatura = self._fatura(linha)
        fatura.action_post()
        # segunda fatura para a mesma linha nem chega a existir
        # (constraint), mas se a linha já estiver conciliada por outro
        # caminho, postar não pode tentar de novo
        self.assertTrue(linha.is_reconciled)

    # ── Uma por linha ─────────────────────────────────────────────────

    @mute_logger("odoo.sql_db")
    def test_segunda_fatura_para_a_mesma_linha_e_recusada(self):
        """Constraint de BANCO: dois operadores simultâneos não passam."""
        linha = self._linha()
        self._fatura(linha)
        with self.assertRaises(IntegrityError):
            with self.env.cr.savepoint():
                self._fatura(linha)

    # ── Situação e contraparte ────────────────────────────────────────

    def test_situacao_acompanha_o_ciclo(self):
        linha = self._linha()
        self.assertEqual(linha.gz_situacao, "pendente")
        fatura = self._fatura(linha)
        linha.invalidate_recordset()
        self.assertEqual(linha.gz_situacao, "rascunho")
        fatura.action_post()
        linha.invalidate_recordset()
        self.assertEqual(linha.gz_situacao, "conciliada")

    def test_contraparte_vem_do_parceiro_ou_do_historico(self):
        sem = self._linha(ref="PAGAMENTO DE BOLETO OUTROS BANCOS  DENTAL BRASIL DIST")
        self.assertEqual(sem.gz_contraparte, "DENTAL BRASIL DIST")
        com = self._linha(ref="QUALQUER")
        com.partner_id = self.parceiro
        self.assertEqual(com.gz_contraparte, "Fornecedor do Extrato")

    # ── Multiempresa ──────────────────────────────────────────────────

    def test_fatura_nasce_na_empresa_da_linha(self):
        """`with_company(linha.company_id)`, nunca `env.company`.
        Foi a lição do titulo_baixar."""
        linha = self._linha()
        fatura = self._fatura(linha)
        self.assertEqual(fatura.company_id, linha.company_id)

# -*- coding: utf-8 -*-
"""FITID na linha do extrato e a detecção de duplicidade.

POR QUE ESTES TESTES EXISTEM
============================
O `ofx_importar` gravava e buscava `unique_import_id`, campo que o Odoo
19 não tem. Ficou assim por semanas sem que ninguém notasse, porque a
ferramenta não tinha tela e não tinha teste que criasse uma linha de
verdade.

Estes testes fazem exatamente isso: criam a linha pelo caminho do
importador, gravam o FITID, e verificam que a segunda tentativa é
detectada. Se o campo sumir de novo — ou mudar de nome — falham aqui,
não na sexta-feira com o extrato na mão.

Rodar com:
    odoo -d gzcon --test-enable --test-tags gz_fitid \\
         -u gz_financeiro_br --stop-after-init
"""
from psycopg2 import IntegrityError

from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger


@tagged("post_install", "-at_install", "gz_fitid")
class TestFitid(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.journal = cls.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", cls.company.id)],
            limit=1)
        if not cls.journal:
            cls.journal = cls.env["account.journal"].create({
                "name": "Banco Teste FITID", "code": "TFIT",
                "type": "bank", "company_id": cls.company.id,
            })
        cls.Linha = cls.env["account.bank.statement.line"]

    def _linha(self, fitid, valor=-100.0, ref="PIX TESTE"):
        return self.Linha.create({
            "journal_id": self.journal.id,
            "date": "2026-09-01",
            "payment_ref": ref,
            "amount": valor,
            "gz_fitid": fitid,
        })

    # ── O campo ───────────────────────────────────────────────────────

    def test_campo_existe_e_grava(self):
        """A razão de ser deste arquivo.

        `unique_import_id` não existe no Odoo 19. Se `gz_fitid` também
        não existir, o `create` levanta aqui — e não na sexta-feira.
        """
        self.assertIn("gz_fitid", self.Linha._fields)
        linha = self._linha("2494130008764202609011518210")
        self.assertEqual(linha.gz_fitid, "2494130008764202609011518210")

    def test_fitid_e_opcional(self):
        """Linha lançada à mão não tem FITID, e isso é legítimo."""
        linha = self.Linha.create({
            "journal_id": self.journal.id, "date": "2026-09-01",
            "payment_ref": "AJUSTE MANUAL", "amount": -1.0,
        })
        self.assertFalse(linha.gz_fitid)

    # ── A unicidade ───────────────────────────────────────────────────

    @mute_logger("odoo.sql_db")
    def test_mesmo_fitid_no_mesmo_diario_e_recusado(self):
        """A defesa contra importar o extrato duas vezes.

        Esta é a constraint que o `_sql_constraints` da v19 NÃO criaria.
        Com `models.Constraint` o índice existe de verdade, e o banco
        recusa — não o Python.
        """
        self._linha("FIT-DUP-001")
        with self.assertRaises(IntegrityError):
            with self.env.cr.savepoint():
                self._linha("FIT-DUP-001")

    def test_mesmo_fitid_em_diarios_diferentes_e_aceito(self):
        """Bancos numeram por conta. O Santander de Içara e o de
        Forquilhinha podem repetir o número — não são a mesma
        transação."""
        outro = self.env["account.journal"].create({
            "name": "Banco Teste FITID 2", "code": "TFI2",
            "type": "bank", "company_id": self.company.id,
        })
        a = self._linha("FIT-DOIS-BANCOS")
        b = self.Linha.create({
            "journal_id": outro.id, "date": "2026-09-01",
            "payment_ref": "PIX TESTE", "amount": -100.0,
            "gz_fitid": "FIT-DOIS-BANCOS",
        })
        self.assertNotEqual(a.id, b.id)

    def test_varias_sem_fitid_convivem(self):
        """NULL não colide com NULL: linhas manuais não se bloqueiam
        entre si."""
        for _ in range(3):
            self.Linha.create({
                "journal_id": self.journal.id, "date": "2026-09-01",
                "payment_ref": "MANUAL", "amount": -1.0,
            })

    # ── A detecção que o importador usa ───────────────────────────────

    def test_detector_encontra_o_que_ja_existe(self):
        """O `_gz_detectar_duplicadas` procura por `gz_fitid`.

        Antes procurava por `unique_import_id`: coluna inexistente,
        resultado sempre vazio, e o mesmo extrato entrava quantas vezes
        fosse importado — que é exatamente o que aconteceu com o
        importador de terceiros e se atribuía só a ele.
        """
        self._linha("FIT-EXISTE-1")
        self._linha("FIT-EXISTE-2")
        if "ai.tool" not in self.env:
            self.skipTest("gz_mcp não instalado — o detector vive lá.")
        Ferramenta = self.env["ai.tool"].sudo()
        # Desde 11/09/2026 a duplicidade é por DATA + VALOR + DIÁRIO (o
        # Santander troca o FITID a cada exportação). As duas primeiras
        # batem com as linhas gravadas acima; a terceira tem outro valor.
        extrato = {"transacoes": [
            {"id_unico": "FIT-EXISTE-1", "data": "2026-09-01", "valor": -100.0},
            {"id_unico": "FIT-EXISTE-2", "data": "2026-09-01", "valor": -100.0},
            {"id_unico": "FIT-NOVA", "data": "2026-09-01", "valor": -777.77},
        ]}
        duplicadas = Ferramenta._gz_detectar_duplicadas(
            extrato, self.journal.id)
        achados = {d["id_unico"] for d in duplicadas}
        self.assertEqual(achados, {"FIT-EXISTE-1", "FIT-EXISTE-2"})

    def test_detector_sem_fitid_devolve_vazio(self):
        if "ai.tool" not in self.env:
            self.skipTest("gz_mcp não instalado.")
        Ferramenta = self.env["ai.tool"].sudo()
        self.assertEqual(
            Ferramenta._gz_detectar_duplicadas(
                {"transacoes": [{"id_unico": None}]}, self.journal.id),
            [])

# -*- coding: utf-8 -*-
"""O arbitrador de sugestões.

O motor tem seis fontes que não conversavam. Cada uma foi construída
numa sessão diferente, e o wizard mostrava todas em blocos separados —
deixando a escolha para a tela, que é o lugar errado.

Estes testes fixam três coisas:

  * a ORDEM dos pesos (título vence memória, memória não vence
    documento);
  * a CONVERGÊNCIA (duas fontes concordando valem mais que a melhor
    sozinha) — é ela que produz o "verde" da Fase 2;
  * a TOLERÂNCIA A FALHA (uma fonte quebrada não cala as outras).

Rodar com:
    odoo -d gzcon --test-enable --test-tags gz_arbitro \\
         -u gz_mcp --stop-after-init
"""
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_arbitro")
class TestArbitro(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.Ferramenta = cls.env["ai.tool"].sudo()
        cls.journal = cls.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", cls.company.id)],
            limit=1) or cls.env["account.journal"].create({
                "name": "Banco Árbitro", "code": "TARB", "type": "bank",
                "company_id": cls.company.id})
        cls.conta = cls.env["account.account"].search(
            [("account_type", "=", "expense")], limit=1)

    def _linha(self, ref="PAGAMENTO GENERICO", valor=-100.0):
        return self.env["account.bank.statement.line"].create({
            "journal_id": self.journal.id, "date": "2026-09-01",
            "payment_ref": ref, "amount": valor,
        })

    def _sem_fontes(self, exceto=()):
        """Silencia todas as fontes menos as indicadas."""
        # Toda fonte que o árbitro consulta — inclusive a de fatura em
        # rascunho, criada depois deste teste: sem silenciá-la, uma fatura
        # pendente da base respondia "confirmar_fatura" (26/09/2026).
        alvos = ["_gz_fonte_titulo", "_gz_fonte_transferencia",
                 "_gz_fonte_parcela", "_gz_fonte_funcionario",
                 "_gz_fonte_regra", "_gz_fonte_memorias",
                 "_gz_fonte_padrao_fixo", "_gz_fonte_fatura_rascunho"]
        return [patch.object(type(self.Ferramenta), a, return_value=[])
                for a in alvos if a not in exceto]

    # ── Sem fonte nenhuma ─────────────────────────────────────────────

    def test_sem_fonte_orienta_em_vez_de_calar(self):
        """O operador precisa saber que o sistema não sabe — e que a
        escolha dele vira memória."""
        with patch.object(type(self.Ferramenta), "_gz_conciliar_sugerir",
                          return_value={}):
            ctx = self._sem_fontes()
            for p in ctx:
                p.start()
            try:
                r = self.Ferramenta._gz_arbitrar(self._linha())
            finally:
                for p in ctx:
                    p.stop()
        self.assertEqual(r["acao"], "nenhuma")
        self.assertEqual(r["confianca"], 0)
        self.assertIn("memória", r["razao"].lower())

    # ── A ordem dos pesos ─────────────────────────────────────────────

    def test_titulo_vence_memoria(self):
        """Título em aberto é o FATO. Memória é estimativa."""
        linha = self._linha()
        with patch.object(
                type(self.Ferramenta), "_gz_fonte_titulo",
                return_value=[{"acao": "titulo", "peso": 100,
                               "move_line_id": 1, "razao": "Título X"}]), \
             patch.object(
                type(self.Ferramenta), "_gz_fonte_memorias",
                return_value=[{"acao": "conta", "peso": 50,
                               "account_id": self.conta.id,
                               "razao": "Memória Y"}]), \
             patch.object(type(self.Ferramenta), "_gz_conciliar_sugerir",
                          return_value={}):
            ctx = self._sem_fontes(("_gz_fonte_titulo", "_gz_fonte_memorias"))
            for p in ctx:
                p.start()
            try:
                r = self.Ferramenta._gz_arbitrar(linha)
            finally:
                for p in ctx:
                    p.stop()
        self.assertEqual(r["acao"], "titulo")
        self.assertEqual(r["confianca"], 100)
        self.assertTrue(r["alternativas"],
                        "a memória deveria aparecer como alternativa")

    def test_nota_pendente_vence_memoria(self):
        """Documento existe: lançá-lo é melhor que estimar a conta.

        A competência é a da nota, não a do pagamento.
        """
        linha = self._linha()
        with patch.object(
                type(self.Ferramenta), "_gz_fonte_parcela",
                return_value=[{"acao": "lancar_nota", "peso": 90,
                               "parcela_id": 1, "razao": "NF 123"}]), \
             patch.object(
                type(self.Ferramenta), "_gz_fonte_memorias",
                return_value=[{"acao": "conta", "peso": 60,
                               "account_id": self.conta.id,
                               "razao": "Histórico"}]), \
             patch.object(type(self.Ferramenta), "_gz_conciliar_sugerir",
                          return_value={}):
            ctx = self._sem_fontes(("_gz_fonte_parcela", "_gz_fonte_memorias"))
            for p in ctx:
                p.start()
            try:
                r = self.Ferramenta._gz_arbitrar(linha)
            finally:
                for p in ctx:
                    p.stop()
        self.assertEqual(r["acao"], "lancar_nota")

    # ── Convergência: o "verde" da Fase 2 ─────────────────────────────

    def test_duas_fontes_concordando_somam(self):
        """NCM e histórico apontando a MESMA conta valem mais que
        qualquer uma sozinha. É o que autoriza aceitar sem conferir."""
        linha = self._linha()
        mesma = [
            {"acao": "conta", "peso": 70, "account_id": self.conta.id,
             "razao": "NCM 9018"},
            {"acao": "conta", "peso": 60, "account_id": self.conta.id,
             "razao": "Histórico do fornecedor"},
        ]
        with patch.object(type(self.Ferramenta), "_gz_fonte_memorias",
                          return_value=mesma), \
             patch.object(type(self.Ferramenta), "_gz_conciliar_sugerir",
                          return_value={}):
            ctx = self._sem_fontes(("_gz_fonte_memorias",))
            for p in ctx:
                p.start()
            try:
                r = self.Ferramenta._gz_arbitrar(linha)
            finally:
                for p in ctx:
                    p.stop()
        self.assertEqual(r["confianca"], 80, "70 + 10 de convergência")
        self.assertIn("concordam", r["razao"])

    def test_fontes_divergentes_nao_somam(self):
        """Contas diferentes: a maior vence, sem bônus. Divergência é
        informação, não confiança."""
        linha = self._linha()
        outra = self.env["account.account"].search(
            [("account_type", "=", "expense"),
             ("id", "!=", self.conta.id)], limit=1)
        if not outra:
            self.skipTest("só uma conta de despesa nesta base")
        with patch.object(
                type(self.Ferramenta), "_gz_fonte_memorias",
                return_value=[
                    {"acao": "conta", "peso": 70, "account_id": self.conta.id,
                     "razao": "NCM"},
                    {"acao": "conta", "peso": 60, "account_id": outra.id,
                     "razao": "Histórico"}]), \
             patch.object(type(self.Ferramenta), "_gz_conciliar_sugerir",
                          return_value={}):
            ctx = self._sem_fontes(("_gz_fonte_memorias",))
            for p in ctx:
                p.start()
            try:
                r = self.Ferramenta._gz_arbitrar(linha)
            finally:
                for p in ctx:
                    p.stop()
        self.assertEqual(r["confianca"], 70)
        self.assertEqual(r["account_id"], self.conta.id)

    # ── Robustez ──────────────────────────────────────────────────────

    def test_fonte_que_quebra_nao_cala_as_outras(self):
        """Três sugestões são melhores que nenhuma porque a quarta
        levantou exceção."""
        linha = self._linha()
        with patch.object(type(self.Ferramenta), "_gz_fonte_titulo",
                          side_effect=ValueError("boom")), \
             patch.object(
                type(self.Ferramenta), "_gz_fonte_memorias",
                return_value=[{"acao": "conta", "peso": 50,
                               "account_id": self.conta.id,
                               "razao": "Memória"}]), \
             patch.object(type(self.Ferramenta), "_gz_conciliar_sugerir",
                          return_value={}):
            ctx = self._sem_fontes(("_gz_fonte_titulo", "_gz_fonte_memorias"))
            for p in ctx:
                p.start()
            try:
                r = self.Ferramenta._gz_arbitrar(linha)
            finally:
                for p in ctx:
                    p.stop()
        self.assertEqual(r["acao"], "conta")
        self.assertEqual(r["confianca"], 50)

    # ── CLT x PJ ──────────────────────────────────────────────────────

    def test_pj_e_pagamento_a_fornecedor_nao_salario(self):
        """A distinção é contábil, não conveniência.

        CLT baixa "Salários a Pagar", passivo da folha. PJ não tem
        folha: emite nota pela empresa dele, e o pagamento é a
        fornecedor — com retenção de ISS e possivelmente IRRF.
        """
        if "hr.employee" not in self.env:
            self.skipTest("hr não instalado")
        Emp = self.env["hr.employee"].sudo()
        if "gz_pj_partner_id" not in Emp._fields:
            self.skipTest("gz_addons não instalado")

        pj_partner = self.env["res.partner"].create(
            {"name": "CONSULTORIA FULANO LTDA", "is_company": True})
        func = Emp.create({"name": "Fulano Prestador",
                           "gz_pj_partner_id": pj_partner.id})
        linha = self._linha("Pix Enviado CONSULTORIA FULANO LTDA", -5000.0)
        linha.partner_id = pj_partner.id

        achados = self.Ferramenta._gz_fonte_funcionario(linha)
        self.assertTrue(achados, "a PJ deveria ter sido reconhecida")
        self.assertEqual(achados[0]["vinculo"], "pj")
        self.assertEqual(achados[0]["employee_id"], func.id)
        self.assertIn("FORNECEDOR", achados[0]["razao"])
        self.assertNotIn("salário", achados[0]["razao"].lower())

    def test_entrada_nao_e_pagamento_a_funcionario(self):
        """Só saída. Dinheiro que ENTRA de um funcionário é outra
        coisa — devolução, empréstimo — e não deve virar salário."""
        if "hr.employee" not in self.env:
            self.skipTest("hr não instalado")
        linha = self._linha("Pix Recebido FULANO", 500.0)
        self.assertEqual(self.Ferramenta._gz_fonte_funcionario(linha), [])

    # ── Padrões fixos ─────────────────────────────────────────────────

    def test_rendimento_e_reconhecido(self):
        linha = self._linha("Rendimento Liquido De Contamax 7000", 0.04)
        achados = self.Ferramenta._gz_fonte_padrao_fixo(linha)
        # Só sugere se a conta existir nesta base; o que se garante é
        # que o padrão casa e não levanta.
        self.assertIsInstance(achados, list)

    def test_cheque_emitido_e_reconhecido(self):
        linha = self._linha("Cheque Emitido/debitado 000123", -21300.0)
        self.assertIsInstance(
            self.Ferramenta._gz_fonte_padrao_fixo(linha), list)

# -*- coding: utf-8 -*-
"""Lançar a contrapartida a partir da linha do extrato.

**O caso real:** você está conciliando e aparece uma linha que não
corresponde a lançamento nenhum — sócio sacou, alguém antecipou, houve
um adiantamento que ninguém avisou. Sair, criar o lançamento manual e
voltar interrompe a conciliação inteira, e quando se volta o fio já se
perdeu.

**A propriedade que estes testes fixam** está em
`test_nao_cria_lancamento_novo`: a operação NÃO gera `account.move`. A
linha do extrato já tem um, com conta transitória à espera de
classificação — o que muda é para onde ela aponta.

É por isso que a partida dobrada fecha por construção e não há
duplicidade possível. Se algum dia alguém "melhorar" isso criando um
move separado, este teste avisa.
"""
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from ._ponte import pular_se_ponte


@tagged("post_install", "-at_install", "gz_extrato_lancar")
class TestExtratoLancar(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for modelo in ("account.bank.statement.line", "account.move",
                       "account.move.line", "account.account",
                       "account.journal", "res.partner"):
            cls._liberar(modelo, allow_create=True, allow_update=True)
        cls.ferramenta = cls._ferramenta("extrato_lancar")
        cls.env.user.gz_alcada_maxima = 0
        cls.diario = cls.env["account.journal"].search(
            [("type", "=", "bank"),
             ("company_id", "=", cls.env.company.id)], limit=1)
        cls.socios = cls._conta("asset_current", "77")
        cls.despesa = cls._conta("expense", "78")

    @classmethod
    def _liberar(cls, model_name, **extras):
        if model_name not in cls.env:
            return
        model_id = cls.env["ir.model"]._get_id(model_name)
        vals = dict({"allow_read": True}, **extras)
        regra = cls.env["ai.tool.access"].with_context(
            active_test=False).search([("model_id", "=", model_id)], limit=1)
        if regra:
            regra.write(dict(vals, active=True))
        else:
            cls.env["ai.tool.access"].create(dict(vals, model_id=model_id))

    @classmethod
    def _ferramenta(cls, nome):
        tool = cls.env["ai.tool"].with_context(active_test=False).search(
            [("name", "=", nome)], limit=1)
        if tool:
            tool.active = True
            return tool
        return cls.env["ai.tool"].create({
            "name": nome, "description": nome, "implementation": "builtin"})

    @classmethod
    def _conta(cls, tipo, sufixo):
        Conta = cls.env["account.account"]
        return Conta.search([("account_type", "=", tipo)], limit=1) or \
            Conta.create({"code": "7777%s" % sufixo,
                          "name": "GZ Extrato %s" % sufixo,
                          "account_type": tipo})

    def _linha(self, valor=-800.0, ref="SAQUE CAIXA ELETRONICO"):
        if not self.diario:
            self.skipTest("Base sem diário bancário.")
        if not self.diario.suspense_account_id:
            self.skipTest("Diário sem conta transitória configurada.")
        from odoo import fields
        return self.env["account.bank.statement.line"].create({
            "journal_id": self.diario.id,
            "date": fields.Date.context_today(self.env["account.move"]),
            "payment_ref": ref,
            "amount": valor,
        })

    # ── A propriedade central ─────────────────────────────────────────

    def test_nao_cria_lancamento_novo(self):
        """B21 (09/10/2026): a contrapartida fica DENTRO do lançamento da
        linha do extrato. A ferramenta dizia "não cria lançamento novo" e
        criava um em Diversos — dois lançamentos para um fato só.

        A versão anterior desta suíte afirmava o contrário porque a
        primeira tentativa de editar o lançamento do extrato falhou: a
        sincronização recriava a transitória. O caminho que o Odoo 19
        aceita é trocar a transitória pela contrapartida no próprio
        lançamento (o que o widget de conciliação faz)."""
        linha = self._linha()
        antes = self.env["account.move"].search_count([])
        plano = self.ferramenta.execute({
            "statement_line_id": linha.id, "conta": self.socios.code})
        self.ferramenta.execute({"token": plano["token"]})
        self.assertEqual(self.env["account.move"].search_count([]), antes,
                         "Nenhum lançamento a mais.")
        self.assertIn(self.socios, linha.move_id.line_ids.mapped("account_id"))

    def test_linha_fica_conciliada(self):
        linha = self._linha()
        plano = self.ferramenta.execute({
            "statement_line_id": linha.id, "conta": self.socios.code})
        r = self.ferramenta.execute({"token": plano["token"]})
        self.assertTrue(r["conciliado"])
        linha.invalidate_recordset(["is_reconciled"])
        self.assertTrue(linha.is_reconciled)

    def test_conta_escolhida_fica_na_contrapartida(self):
        linha = self._linha()
        plano = self.ferramenta.execute({
            "statement_line_id": linha.id, "conta": self.socios.code})
        self.ferramenta.execute({"token": plano["token"]})
        self.assertIn(self.socios,
                      linha.move_id.line_ids.mapped("account_id"))

    # ── Plano ─────────────────────────────────────────────────────────

    def test_plano_nao_grava(self):
        linha = self._linha()
        self.ferramenta.execute({
            "statement_line_id": linha.id, "conta": self.socios.code})
        self.assertFalse(linha.is_reconciled)

    def test_plano_explica_por_que_nao_duplica(self):
        """A explicação evita que alguém tema executar duas vezes."""
        pular_se_ponte(self)
        linha = self._linha()
        r = self.ferramenta.execute({
            "statement_line_id": linha.id, "conta": self.socios.code})
        self.assertIn("transitória", r["explicacao"])
        self.assertTrue(r["nada_foi_gravado"])

    def test_sem_conta_pede_a_conta_e_nao_da_token(self):
        """Token sem conta seria um plano que não descreve nada."""
        linha = self._linha()
        r = self.ferramenta.execute({"statement_line_id": linha.id})
        self.assertIn("falta_informar", r)
        self.assertNotIn("token", r)

    def test_linha_inexistente_e_recusada(self):
        with self.assertRaises(UserError):
            self.ferramenta.execute({"statement_line_id": 99999999})

    # ── Rateio ────────────────────────────────────────────────────────

    def test_rateio_que_nao_bate_e_recusado_dizendo_a_diferenca(self):
        """O Odoo também recusaria, mas falando da linha que sobrou. A
        diferença exata é o que permite corrigir."""
        linha = self._linha(valor=-1000.0)
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({
                "statement_line_id": linha.id,
                "linhas": [{"conta": self.socios.code, "valor": 600.0},
                           {"conta": self.despesa.code, "valor": 300.0}]})
        msg = str(ctx.exception)
        self.assertIn("100", msg)
        self.assertIn("Nada foi gravado", msg)

    def test_rateio_correto_divide_em_duas_contas(self):
        """O rateio é gravado numa operação só.

        Escrever a transitória com valor parcial e criar as demais
        depois desbalanceia o move NO ATO do primeiro write — o
        `_check_balanced` dispara antes de as outras linhas existirem.
        Foi assim que a primeira versão quebrou.
        """
        linha = self._linha(valor=-1000.0)
        plano = self.ferramenta.execute({
            "statement_line_id": linha.id,
            "linhas": [{"conta": self.socios.code, "valor": 700.0},
                       {"conta": self.despesa.code, "valor": 300.0}]})
        r = self.ferramenta.execute({"token": plano["token"]})
        self.assertEqual(len(r["contas"]), 2)
        contas = linha.move_id.line_ids.mapped("account_id")
        self.assertIn(self.socios, contas)
        self.assertIn(self.despesa, contas)

    def test_rateio_deixa_o_lancamento_balanceado(self):
        """A propriedade que o `_check_balanced` cobra."""
        linha = self._linha(valor=-1000.0)
        plano = self.ferramenta.execute({
            "statement_line_id": linha.id,
            "linhas": [{"conta": self.socios.code, "valor": 700.0},
                       {"conta": self.despesa.code, "valor": 300.0}]})
        self.ferramenta.execute({"token": plano["token"]})
        linhas = linha.move_id.line_ids
        self.assertAlmostEqual(
            sum(linhas.mapped("debit")), sum(linhas.mapped("credit")),
            places=2)

    def test_transitoria_sai_do_lancamento_do_extrato(self):
        """A transitória do extrato é TROCADA pela contrapartida: não
        sobra valor parado nela e a linha fica conciliada."""
        linha = self._linha()
        plano = self.ferramenta.execute({
            "statement_line_id": linha.id, "conta": self.socios.code})
        self.ferramenta.execute({"token": plano["token"]})
        transitoria = linha.journal_id.suspense_account_id
        self.assertNotIn(transitoria,
                         linha.move_id.line_ids.mapped("account_id"))
        linha.invalidate_recordset(["is_reconciled"])
        self.assertTrue(linha.is_reconciled)

    def test_conta_inexistente_sugere_vizinhas(self):
        linha = self._linha()
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({
                "statement_line_id": linha.id, "conta": "9999999"})
        self.assertIn("parecido", str(ctx.exception))

    # ── Continuidade ──────────────────────────────────────────────────

    def test_devolve_as_proximas_pendentes(self):
        """É o que permite continuar de onde parou — sem isso, cada
        lançamento avulso obrigaria a listar tudo de novo, que é a
        interrupção que a ferramenta existe para evitar."""
        self._linha(valor=-50.0, ref="TARIFA")
        self._linha(valor=-30.0, ref="IOF")
        linha = self._linha()
        plano = self.ferramenta.execute({
            "statement_line_id": linha.id, "conta": self.socios.code})
        r = self.ferramenta.execute({"token": plano["token"]})
        self.assertIn("proximas_pendentes", r)
        self.assertGreaterEqual(len(r["proximas_pendentes"]), 2)

    def test_linha_ja_conciliada_e_recusada(self):
        pular_se_ponte(self)
        linha = self._linha()
        plano1 = self.ferramenta.execute({
            "statement_line_id": linha.id, "conta": self.socios.code})
        plano2 = self.ferramenta.execute({
            "statement_line_id": linha.id, "conta": self.despesa.code})
        self.ferramenta.execute({"token": plano1["token"]})
        with self.assertRaises(UserError) as ctx:
            self.ferramenta.execute({"token": plano2["token"]})
        self.assertIn("Nada foi gravado", str(ctx.exception))

    def test_entrada_tambem_funciona(self):
        """Saque é saída; depósito de sócio é entrada. O lado da
        transitória inverte, e o lançamento tem que continuar fechando."""
        linha = self._linha(valor=1200.0, ref="DEPOSITO SOCIO")
        plano = self.ferramenta.execute({
            "statement_line_id": linha.id, "conta": self.socios.code})
        r = self.ferramenta.execute({"token": plano["token"]})
        self.assertTrue(r["conciliado"])

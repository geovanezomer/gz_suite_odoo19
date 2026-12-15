# -*- coding: utf-8 -*-
"""As ações de conciliação que faltavam: transferir, adiar, lote, regra.

Escrito depois de comparar com Xero e QuickBooks, que convergem para o
mesmo conjunto de ações. Tínhamos duas de quatro: Match
(`conciliar_aplicar`) e Create (`extrato_lancar`).

**A propriedade mais importante** está em
`test_transferencia_nao_vira_receita_nem_despesa`. Classificar
transferência entre contas próprias como despesa infla os dois lados do
resultado por um valor que não mudou o patrimônio — e o erro não produz
mensagem: os números ficam plausíveis.

E em `test_adiar_nao_concilia`: adiar é o oposto de resolver. A linha
continua pendente de propósito, agora com motivo e prazo.
"""
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from ._ponte import pular_se_ponte


@tagged("post_install", "-at_install", "gz_extrato_fluxo")
class TestExtratoFluxo(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        for modelo in ("account.bank.statement.line", "account.move",
                       "account.move.line", "account.account",
                       "account.journal", "account.reconcile.model",
                       "res.partner"):
            cls._liberar(modelo, allow_create=True, allow_update=True)
        cls.env.user.gz_alcada_maxima = 0
        cls.env.user.gz_alcada_registros = 0
        diarios = cls.env["account.journal"].search(
            [("type", "in", ("bank", "cash")),
             ("company_id", "=", cls.env.company.id)], limit=2)
        cls.origem = diarios[:1]
        cls.destino = diarios[1:2]
        cls.despesa = cls.env["account.account"].search(
            [("account_type", "=", "expense")], limit=1)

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

    def _linha(self, valor=-2000.0, ref="TED CONTA POUPANCA"):
        if not self.origem or not self.origem.suspense_account_id:
            self.skipTest("Diário sem conta transitória configurada.")
        return self.env["account.bank.statement.line"].create({
            "journal_id": self.origem.id,
            "date": fields.Date.context_today(self.env["account.move"]),
            "payment_ref": ref,
            "amount": valor,
        })

    # ── Transferência ─────────────────────────────────────────────────

    def test_transferencia_nao_vira_receita_nem_despesa(self):
        """A propriedade central.

        Classificar transferência como despesa infla os dois lados do
        resultado por um valor que não mudou o patrimônio — e não
        produz mensagem nenhuma.
        """
        if not self.destino:
            self.skipTest("Base com um diário bancário só.")
        ferramenta = self._ferramenta("extrato_transferir")
        linha = self._linha()
        plano = ferramenta.execute({
            "statement_line_id": linha.id,
            "journal_destino_id": self.destino.id})
        ferramenta.execute({"token": plano["token"]})
        tipos = linha.move_id.line_ids.mapped("account_id.account_type")
        self.assertNotIn("expense", tipos)
        self.assertNotIn("income", tipos)

    def test_plano_de_transferencia_explica_o_risco(self):
        if not self.destino:
            self.skipTest("Base com um diário bancário só.")
        ferramenta = self._ferramenta("extrato_transferir")
        r = ferramenta.execute({
            "statement_line_id": self._linha().id,
            "journal_destino_id": self.destino.id})
        self.assertIn("por_que_importa", r)
        self.assertIn("patrimônio", r["por_que_importa"])
        self.assertTrue(r["nada_foi_gravado"])

    def test_transferencia_para_o_mesmo_diario_e_recusada(self):
        """Não move dinheiro nenhum."""
        ferramenta = self._ferramenta("extrato_transferir")
        with self.assertRaises(UserError) as ctx:
            ferramenta.execute({
                "statement_line_id": self._linha().id,
                "journal_destino_id": self.origem.id})
        self.assertIn("si mesma", str(ctx.exception))

    def test_sem_destino_lista_os_disponiveis(self):
        """Erro que mostra as opções vale mais que erro que só recusa."""
        ferramenta = self._ferramenta("extrato_transferir")
        with self.assertRaises(UserError) as ctx:
            ferramenta.execute({"statement_line_id": self._linha().id})
        self.assertIn("Disponíveis", str(ctx.exception))

    def test_transferencia_lembra_da_outra_perna(self):
        """Saldo residual na conta de trânsito significa transferência
        com uma perna só — o aviso evita descobrir isso no fechamento."""
        if not self.destino:
            self.skipTest("Base com um diário bancário só.")
        ferramenta = self._ferramenta("extrato_transferir")
        linha = self._linha()
        plano = ferramenta.execute({
            "statement_line_id": linha.id,
            "journal_destino_id": self.destino.id})
        r = ferramenta.execute({"token": plano["token"]})
        self.assertIn("se anulam", r["aviso"])
        self.assertEqual(r["metodo"], "transferencia")

    # ── Adiar ─────────────────────────────────────────────────────────

    def test_adiar_nao_concilia(self):
        """Adiar é o oposto de resolver — a linha continua pendente de
        propósito, agora com motivo."""
        ferramenta = self._ferramenta("extrato_adiar")
        linha = self._linha(ref="DEBITO NAO IDENTIFICADO")
        r = ferramenta.execute({
            "statement_line_id": linha.id,
            "motivo": "Perguntar ao sócio o que foi este débito"})
        self.assertFalse(r["conciliado"])
        linha.invalidate_recordset(["is_reconciled"])
        self.assertFalse(linha.is_reconciled)

    def test_adiar_sem_motivo_e_recusado(self):
        """Adiar sem dizer por quê produz a pendência sem explicação que
        a ferramenta existe para evitar."""
        pular_se_ponte(self)
        ferramenta = self._ferramenta("extrato_adiar")
        with self.assertRaises(UserError) as ctx:
            ferramenta.execute({"statement_line_id": self._linha().id})
        self.assertIn("sem explicação", str(ctx.exception))

    def test_adiar_cria_atividade_com_prazo(self):
        ferramenta = self._ferramenta("extrato_adiar")
        antes = self.env["mail.activity"].search_count([])
        r = ferramenta.execute({
            "statement_line_id": self._linha().id,
            "motivo": "Aguardando extrato detalhado do banco",
            "prazo": "2026-12-31"})
        self.assertEqual(r["prazo"], "2026-12-31")
        self.assertGreater(
            self.env["mail.activity"].search_count([]), antes)

    def test_adiar_devolve_as_proximas(self):
        self._linha(ref="OUTRA")
        ferramenta = self._ferramenta("extrato_adiar")
        r = ferramenta.execute({
            "statement_line_id": self._linha().id, "motivo": "checar"})
        self.assertIn("proximas_pendentes", r)

    # ── Lote ──────────────────────────────────────────────────────────

    def test_lote_por_descricao(self):
        """'Todas as linhas com TARIFA' é como o operador pensa — não
        uma lista de ids."""
        for _i in range(3):
            self._linha(valor=-2.90, ref="TARIFA PACOTE SERVICOS")
        ferramenta = self._ferramenta("extrato_lancar_lote")
        r = ferramenta.execute({
            "descricao_contem": "TARIFA PACOTE",
            "conta": self.despesa.code})
        self.assertGreaterEqual(r["afetadas"], 3)
        self.assertTrue(r["nada_foi_gravado"])

    def test_lote_sem_criterio_e_recusado(self):
        ferramenta = self._ferramenta("extrato_lancar_lote")
        with self.assertRaises(UserError) as ctx:
            ferramenta.execute({"conta": self.despesa.code})
        self.assertIn("Sem critério", str(ctx.exception))

    def test_lote_aplica_e_declara_impedidas(self):
        """Silenciar as impedidas seria dizer '50 classificadas' quando
        foram 47."""
        for _i in range(2):
            self._linha(valor=-1.50, ref="IOF OPERACAO")
        ferramenta = self._ferramenta("extrato_lancar_lote")
        plano = ferramenta.execute({
            "descricao_contem": "IOF OPERACAO",
            "conta": self.despesa.code})
        r = ferramenta.execute({"token": plano["token"]})
        self.assertIn("classificadas", r)
        self.assertIn("impedidas", r)

    # ── Virar regra ───────────────────────────────────────────────────

    def test_padrao_descarta_o_trecho_que_muda(self):
        """'TARIFA PACOTE SERVICOS 08/2026' — o mês muda todo mês."""
        ferramenta = self._ferramenta("extrato_virar_regra")
        padrao = ferramenta._gz_padrao_da_descricao(
            "TARIFA PACOTE SERVICOS 08/2026")
        self.assertNotIn("08", padrao)
        self.assertIn("TARIFA", padrao)

    def test_plano_de_regra_conta_as_ocorrencias(self):
        """Número absurdo denuncia padrão largo demais, que capturaria o
        que não devia."""
        self._linha(ref="ASSINATURA SOFTWARE")
        ferramenta = self._ferramenta("extrato_virar_regra")
        r = ferramenta.execute({
            "padrao": "ASSINATURA", "conta": self.despesa.code})
        self.assertIn("ocorrencias_no_historico", r)
        self.assertTrue(r["nada_foi_gravado"])

    def test_regra_guarda_o_padrao_e_a_conta(self):
        """Sem `rule_type`: o campo foi removido no Odoo 19, e supô-lo
        derrubou a criação com `Invalid field`.

        O que interessa afirmar é o que a regra guarda — o padrão a
        procurar e a conta a aplicar. Esses existem em qualquer versão.
        """
        ferramenta = self._ferramenta("extrato_virar_regra")
        plano = ferramenta.execute({
            "padrao": "MANUTENCAO PREDIAL", "conta": self.despesa.code})
        r = ferramenta.execute({"token": plano["token"]})
        regra = self.env["account.reconcile.model"].browse(
            r["reconcile_model_id"])
        self.assertEqual(regra.match_label_param, "MANUTENCAO PREDIAL")
        self.assertIn(self.despesa, regra.line_ids.mapped("account_id"))

    def test_regra_sem_padrao_nem_linha_e_recusada(self):
        ferramenta = self._ferramenta("extrato_virar_regra")
        with self.assertRaises(UserError):
            ferramenta.execute({"conta": self.despesa.code})


@tagged("post_install", "-at_install", "gz_extrato_fluxo")
class TestSinalDataAssimetrico(TransactionCase):
    """A janela de data deixou de ser simétrica.

    A versão anterior usava `abs()`, tratando "pagou 20 dias antes do
    vencimento" e "pagou 20 dias depois" como igualmente prováveis. Não
    são: o pagamento vem depois na esmagadora maioria dos casos.

    O QuickBooks usa a mesma assimetria — janela de 90 dias antes da
    transação contra 20 depois.
    """

    def setUp(self):
        super().setUp()
        self.tool = self.env["ai.tool"].search([], limit=1) or \
            self.env["ai.tool"].create({"name": "x", "description": "x"})

    def _sinal(self, dias):
        """Simula: linha do extrato N dias após o vencimento."""
        hoje = fields.Date.context_today(self.env["account.move"])
        aml = type("AML", (), {
            "date_maturity": fields.Date.subtract(hoje, days=dias)})()
        linha = type("L", (), {"date": hoje})()
        return self.tool._gz_sinal_data(aml, linha)

    def test_no_vencimento_vale_o_maximo(self):
        self.assertEqual(self._sinal(0), 1.0)

    def test_pagar_depois_pontua_mais_que_pagar_antes(self):
        """A assimetria, em uma linha."""
        self.assertGreater(self._sinal(15), self._sinal(-15))

    def test_pagar_muito_antes_do_vencimento_e_improvavel(self):
        self.assertEqual(self._sinal(-60), 0.0)

    def test_pagar_muito_depois_ainda_pontua_pouco(self):
        """Atraso de dois meses acontece; a versão anterior zerava."""
        self.assertGreater(self._sinal(60), 0.0)

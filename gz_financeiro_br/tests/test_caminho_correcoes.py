# -*- coding: utf-8 -*-
"""Caminho do Dinheiro — correções do grupo A (09/10/2026).

Cenários de ponta a ponta com lançamentos reais (extrato, transitória,
conciliação), em 2030 e com contas próprias: rodam em qualquer base.
Cada teste falha contra o código anterior a esta entrega.

Rodar: --test-tags gz_caminho_correcoes
"""
from datetime import date

from odoo.tests import TransactionCase, tagged

INI, FIM = date(2030, 1, 1), date(2030, 1, 31)
DIA = date(2030, 1, 15)



class _CaminhoBase(TransactionCase):

    def setUp(self):
        super().setUp()
        self.Motor = self.env["gz.relatorio.gerencial"]
        self.emp = self.env.company
        self.banco = self.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", self.emp.id)], limit=1)
        self.diversos = self.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", self.emp.id)],
            limit=1)
        if not (self.banco and self.diversos and self.banco.suspense_account_id):
            self.skipTest("base sem diário de banco com transitória")
        self.transitoria = self.banco.suspense_account_id
        # Na produção a transitória (1.01.01.02.00) é conciliável — é por
        # ela que o extrato casa com o lançamento.
        self.transitoria.reconcile = True
        self.parceiro = self.env["res.partner"].create({"name": "Parceiro 2030"})

    # ── utilidades ──────────────────────────────────────────────────
    def _conta(self, codigo, tipo="asset_current", sigla=False, conciliavel=True):
        conta = self.env["account.account"].with_company(self.emp).search(
            [("code", "=", codigo)], limit=1)
        if not conta:
            conta = self.env["account.account"].with_company(self.emp).create({
                "code": codigo, "name": "Teste %s" % codigo,
                "account_type": tipo,
                "reconcile": conciliavel and tipo not in (
                    "income", "expense", "asset_cash")})
        if sigla:
            conta.gz_sigla_gerencial = sigla
        return conta

    def _extrato(self, valor, dia=DIA):
        """Linha do extrato: banco x transitória. Devolve a linha da
        transitória, a que a conciliação casa."""
        linha = self.env["account.bank.statement.line"].create({
            "journal_id": self.banco.id, "date": dia, "amount": valor,
            "payment_ref": "Teste 2030 %s" % valor})
        return linha.move_id.line_ids.filtered(
            lambda l: l.account_id == self.transitoria)

    def _lancar(self, linhas, dia=DIA, diario=None):
        """linhas: [(conta, valor_com_sinal, parceiro?)] — débito positivo."""
        mov = self.env["account.move"].create({
            "journal_id": (diario or self.diversos).id, "date": dia,
            "line_ids": [(0, 0, {
                "account_id": conta.id, "name": "teste 2030",
                "partner_id": (parceiro or self.env["res.partner"]).id,
                "debit": valor if valor > 0 else 0.0,
                "credit": -valor if valor < 0 else 0.0})
                for conta, valor, *resto in linhas
                for parceiro in [resto[0] if resto else None]]})
        mov.action_post()
        return mov

    def _linha_de(self, mov, conta):
        return mov.line_ids.filtered(lambda l: l.account_id == conta)

    def _casar(self, *linhas):
        conjunto = self.env["account.move.line"]
        for l in linhas:
            conjunto |= l
        conjunto.reconcile()

    def _caminho(self):
        rel = self.Motor.gz_caminho([self.emp.id], INI, FIM)
        self.assertTrue(rel["conferencias"]["fecha"],
                        "o saldo calculado tem de bater com o real")
        return rel

    @staticmethod
    def _v(rel, chave):
        return next((l["grupo"] for l in rel["linhas"]
                     if l["chave"] == chave), 0.0)


@tagged("post_install", "-at_install", "gz_caminho_correcoes")
class TestCaminhoCorrecoes(_CaminhoBase):
    """Grupo A, 1ª entrega."""

    # ── A1 / A12 ────────────────────────────────────────────────────
    def test_a1_pagamento_pendente_sem_conciliacao_vai_para_conc(self):
        """Banco → transitória → Diversos com 'pagamentos pendentes' ainda
        não casado com o pagamento registrado (o caso da MFU, -302,21).
        A conta pendente é a do MÉTODO DE PAGAMENTO, com código que
        nenhuma lista fixa conhece."""
        pendentes = self._conta("1.99.01.02.05")
        metodo = self.banco.outbound_payment_method_line_ids[:1]
        metodo.payment_account_id = pendentes
        transit = self._extrato(-302.21)
        mov = self._lancar([(pendentes, 302.21), (self.transitoria, -302.21)])
        self._casar(transit, self._linha_de(mov, self.transitoria))
        rel = self._caminho()
        self.assertAlmostEqual(self._v(rel, "CONC"), -302.21, 2)
        self.assertAlmostEqual(self._v(rel, "NC"), 0.0, 2)

    def test_a12_pagamento_registrado_sem_extrato_avisa(self):
        """Pagamento registrado na conta pendente e ainda não casado com
        o extrato: não mexe no banco, mas tem de ser avisado."""
        pendentes = self._conta("1.99.01.02.06")
        metodo = self.banco.outbound_payment_method_line_ids[:1]
        metodo.payment_account_id = pendentes
        pagamento = self.env["account.payment"].create({
            "payment_type": "outbound", "partner_type": "supplier",
            "partner_id": self.parceiro.id, "amount": 1165.50,
            "journal_id": self.banco.id, "date": DIA,
            "payment_method_line_id": metodo.id})
        pagamento.action_post()
        if not pagamento.move_id:
            self.skipTest("pagamento sem lançamento nesta base")
        rel = self._caminho()
        registrado = rel["registrado_sem_extrato"]
        self.assertIn(self.emp.display_name, registrado)
        self.assertAlmostEqual(abs(registrado[self.emp.display_name]["valor"]),
                               1165.50, 2)
        self.assertTrue(any("ainda não conciliado" in a for a in rel["avisos"]))

    def test_a12_contrapartida_sem_conciliar_e_par_nao_saldo(self):
        """O caso da produção em 30/09/2026: pagamento registrado E a
        contrapartida do extrato lançada, sem conciliar um com o outro. O
        saldo das pendentes é zero — não há dinheiro por sair —, e o aviso
        tem de dizer que falta só conciliar."""
        pendentes = self._conta("1.99.01.02.07")
        metodo = self.banco.outbound_payment_method_line_ids[:1]
        metodo.payment_account_id = pendentes
        pagamento = self.env["account.payment"].create({
            "payment_type": "outbound", "partner_type": "supplier",
            "partner_id": self.parceiro.id, "amount": 302.21,
            "journal_id": self.banco.id, "date": DIA,
            "payment_method_line_id": metodo.id})
        pagamento.action_post()
        if not pagamento.move_id:
            self.skipTest("pagamento sem lançamento nesta base")
        transit = self._extrato(-302.21)
        mov = self._lancar([(pendentes, 302.21), (self.transitoria, -302.21)])
        self._casar(transit, self._linha_de(mov, self.transitoria))
        rel = self._caminho()
        r = rel["registrado_sem_extrato"][self.emp.display_name]
        self.assertAlmostEqual(r["valor"], 0.0, 2)
        self.assertEqual(r["pares"], 1)
        self.assertFalse(any("registrados e ainda não" in a for a in rel["avisos"]))
        self.assertTrue(any("aguardando conciliação com o pagamento" in a
                            for a in rel["avisos"]))
        self.assertAlmostEqual(self._v(rel, "CONC"), -302.21, 2)

    # ── A2 ──────────────────────────────────────────────────────────
    def test_a2_mutuo_casado_com_o_extrato_nao_e_sem_efeito_em_caixa(self):
        mutuo = self._conta("2.99.01.17.03", "liability_current", "MUT")
        socio = self._conta("2.99.03.04.01", "liability_current", "SOC")
        transit = self._extrato(500.0)
        pix = self._lancar([(self.transitoria, 500.0), (mutuo, -500.0)])
        self._casar(transit, self._linha_de(pix, self.transitoria))
        # Este NÃO passou pelo banco: o sócio assumiu a dívida.
        sem_banco = self._lancar([(mutuo, 300.0), (socio, -300.0)])
        rel = self._caminho()
        docs = [x["documento"] for x in rel["sem_efeito_caixa"]]
        self.assertNotIn(pix.name, docs, "passou pelo banco: está na ponte")
        self.assertIn(sem_banco.name, docs)
        self.assertAlmostEqual(self._v(rel, "MUT"), 500.0, 2)

    # ── A3 ──────────────────────────────────────────────────────────
    def test_a3_abertura_casada_com_o_extrato_vai_para_impl(self):
        abertura = self._conta("999999", "equity")
        transit = self._extrato(281.73)
        mov = self._lancar([(self.transitoria, 281.73), (abertura, -281.73)])
        self._casar(transit, self._linha_de(mov, self.transitoria))
        rel = self._caminho()
        self.assertAlmostEqual(self._v(rel, "IMPL"), 281.73, 2)
        self.assertAlmostEqual(self._v(rel, "NC"), 0.0, 2)
        chaves = [l["chave"] for l in rel["linhas"]]
        self.assertEqual(chaves[:2], ["INI", "IMPL"],
                         "logo abaixo do saldo inicial")

    def test_a3_titulo_anterior_ao_corte_pago_no_periodo_vai_para_aberto(self):
        abertura = self._conta("999999", "equity")
        fornec = self._conta("2.99.01.03.01", "liability_payable")
        implantacao = self._lancar([(abertura, 500.0),
                                    (fornec, -500.0, self.parceiro)],
                                   dia=date(2029, 12, 31))
        transit = self._extrato(-500.0)
        pgto = self._lancar([(fornec, 500.0, self.parceiro),
                             (self.transitoria, -500.0)])
        self._casar(transit, self._linha_de(pgto, self.transitoria))
        self._casar(self._linha_de(pgto, fornec),
                    self._linha_de(implantacao, fornec))
        rel = self._caminho()
        self.assertAlmostEqual(self._v(rel, "ABERTO"), -500.0, 2)
        self.assertAlmostEqual(self._v(rel, "NC"), 0.0, 2)

    # ── A5 ──────────────────────────────────────────────────────────
    def test_a5_pagamento_estornado_vai_para_est_e_soma_zero(self):
        desp = self._conta("3.99.02.09", "expense", "ADM")
        original = self._lancar([(desp, 100.0),
                                 (self.banco.default_account_id, -100.0)])
        estorno = original._reverse_moves(
            default_values_list=[{"date": DIA}], cancel=True)
        self.assertEqual(estorno.state, "posted")
        rel = self._caminho()
        linha_est = next((l for l in rel["linhas"] if l["chave"] == "EST"),
                         None)
        self.assertTrue(linha_est, "o par tem degrau próprio")
        self.assertIn(original.line_ids.filtered(
            lambda l: l.account_id == self.banco.default_account_id).id,
            linha_est["ids"])
        self.assertAlmostEqual(self._v(rel, "EST"), 0.0, 2)
        self.assertAlmostEqual(self._v(rel, "SEM_EXTRATO"), 0.0, 2)
        self.assertAlmostEqual(self._v(rel, "NC"), 0.0, 2)

    # ── A6 ──────────────────────────────────────────────────────────
    def test_a6_recebido_a_maior_excedente_fica_em_aberto(self):
        receita = self._conta("3.99.01.09", "income", "REC")
        cliente = self._conta("1.99.02.02.01", "asset_receivable")
        nota = self._lancar([(cliente, 800.0, self.parceiro),
                             (receita, -800.0)])
        transit = self._extrato(1000.0)
        receb = self._lancar([(self.transitoria, 1000.0),
                              (cliente, -1000.0, self.parceiro)])
        self._casar(transit, self._linha_de(receb, self.transitoria))
        self._casar(self._linha_de(receb, cliente),
                    self._linha_de(nota, cliente))
        rel = self._caminho()
        self.assertAlmostEqual(self._v(rel, "REC"), 800.0, 2,
                               msg="a receita é o valor da nota")
        self.assertAlmostEqual(self._v(rel, "ABERTO"), 200.0, 2,
                               msg="o excedente fica em aberto")


@tagged("post_install", "-at_install", "gz_caminho_correcoes")
class TestCaminhoCorrecoesSegunda(_CaminhoBase):
    """Grupo A, 2ª entrega (09/10/2026)."""

    def setUp(self):
        super().setUp()
        self.transito = self.emp.transfer_account_id
        if not self.transito:
            self.skipTest("empresa sem conta de transferência entre bancos")
        self.transito.reconcile = True

    def _irma(self):
        """Empresa com a MESMA raiz de CNPJ (FOR, MFU e IMB na produção)."""
        sem_validar = {"no_vat_validation": True}
        self.emp.partner_id.with_context(**sem_validar).vat = "29.979.661/0001-92"
        irma = self.env["res.company"].with_context(**sem_validar).create({
            "name": "Filial 2030", "vat": "29.979.661/0002-73",
            "currency_id": self.emp.currency_id.id})
        self._compartilhar(self.transito, irma)
        irma.transfer_account_id = self.transito
        diario = self.env["account.journal"].create({
            "name": "Diversos irmã", "code": "DIV9", "type": "general",
            "company_id": irma.id})
        return irma, diario

    @staticmethod
    def _compartilhar(conta, irma, codigo=None):
        """Conta do plano compartilhado: o código é por empresa."""
        conta.with_company(irma).write({
            "code": codigo or conta.code,
            "company_ids": [(4, irma.id)]})

    # ── A4 ──────────────────────────────────────────────────────────
    def test_a4_entre_contas_proprias_vai_para_propria(self):
        banco2 = self.env["account.journal"].create({
            "name": "Banco 2030", "code": "BK30", "type": "bank",
            "company_id": self.emp.id})
        banco2.suspense_account_id.reconcile = True
        saida = self._extrato(-1000.0)
        ida = self._lancar([(self.transito, 1000.0),
                            (self.transitoria, -1000.0)])
        self._casar(saida, self._linha_de(ida, self.transitoria))
        entrada_ext = self.env["account.bank.statement.line"].create({
            "journal_id": banco2.id, "date": DIA, "amount": 1000.0,
            "payment_ref": "Teste 2030 entrada"})
        susp2 = banco2.suspense_account_id
        volta = self._lancar([(susp2, 1000.0), (self.transito, -1000.0)])
        self._casar(entrada_ext.move_id.line_ids.filtered(
            lambda l: l.account_id == susp2), self._linha_de(volta, susp2))
        self._casar(self._linha_de(ida, self.transito),
                    self._linha_de(volta, self.transito))
        rel = self._caminho()
        propria = next((l for l in rel["linhas"] if l["chave"] == "PROPRIA"),
                       None)
        self.assertTrue(propria, "as duas pernas são da mesma empresa")
        self.assertAlmostEqual(propria["grupo"], 0.0, 2)
        self.assertEqual(len(propria["ids"]), 2)
        self.assertAlmostEqual(self._v(rel, "TRF"), 0.0, 2)
        self.assertAlmostEqual(self._v(rel, "NC"), 0.0, 2)

    def test_a4_perna_na_empresa_irma_vai_para_trf_com_o_par(self):
        irma, diario = self._irma()
        saida = self._extrato(-500.0)
        ida = self._lancar([(self.transito, 500.0),
                            (self.transitoria, -500.0)])
        self._casar(saida, self._linha_de(ida, self.transitoria))
        outra_conta = self._conta("1.99.09.09.09")
        self._compartilhar(outra_conta, irma)
        par = self.env["account.move"].with_company(irma).create({
            "journal_id": diario.id, "date": date(2030, 1, 17),
            "company_id": irma.id, "line_ids": [
                (0, 0, {"account_id": outra_conta.id, "debit": 500.0}),
                (0, 0, {"account_id": self.transito.id, "credit": 500.0})]})
        par.action_post()
        rel = self._caminho()
        trf = next(l for l in rel["linhas"] if l["chave"] == "TRF")
        self.assertAlmostEqual(trf["grupo"], -500.0, 2)
        self.assertTrue(any("par em Filial 2030" in d["rotulo"]
                            for d in trf["detalhe"]))
        self.assertAlmostEqual(self._v(rel, "NC"), 0.0, 2)

    # ── A7 ──────────────────────────────────────────────────────────
    def test_a7_rotulo_da_conta_pelo_codigo_da_empresa_do_lancamento(self):
        irma, _diario = self._irma()
        solta = self._conta("3.99.77.01", "expense")
        self._compartilhar(solta, irma, "3.99.77.99")
        ponte = self._conta("1.99.99.77")
        self._lancar([(solta, 77.0), (ponte, -77.0)])
        d = self.Motor.with_company(irma).gz_dre([self.emp.id], INI, FIM)
        nc = next(l for l in d["linhas"] if l["chave"] == "NC")
        rotulos = [x["rotulo"] for x in nc.get("detalhe", [])]
        self.assertTrue(any(r.startswith("3.99.77.01") for r in rotulos),
                        rotulos)
        self.assertFalse(any("3.99.77.99" in r for r in rotulos))

    # ── A10 ─────────────────────────────────────────────────────────
    def test_a10_usuario_nao_le_empresa_que_nao_e_dele(self):
        from odoo.exceptions import AccessError
        irma, _diario = self._irma()
        usuario = self.env["res.users"].create({
            "name": "Só a matriz", "login": "so_matriz_2030",
            "company_id": self.emp.id, "company_ids": [(6, 0, [self.emp.id])],
            "group_ids": [(6, 0, [self.env.ref("base.group_user").id])]})
        Motor = self.Motor.with_user(usuario)
        with self.assertRaises(AccessError):
            Motor.gz_dre([irma.id], INI, FIM)
        with self.assertRaises(AccessError):
            Motor.gz_caminho([irma.id], INI, FIM)
        Motor.gz_dre([self.emp.id], INI, FIM)      # a própria, sim

    # ── A13 ─────────────────────────────────────────────────────────
    def test_a13_conta_de_resultado_fora_do_prefixo_entra_pelo_tipo(self):
        fora = self._conta("9.99.01.13", "expense", "OCUP")
        ponte = self._conta("1.99.99.13")
        self._lancar([(fora, 130.0), (ponte, -130.0)])
        d = self.Motor.gz_dre([self.emp.id], INI, FIM)
        ocup = next(l for l in d["linhas"] if l["chave"] == "OCUP")
        self.assertAlmostEqual(ocup["grupo"], -130.0, 2)
        self.assertTrue(any("fora do grupo" in a and "9.99.01.13" in a
                            for a in d["avisos"]))

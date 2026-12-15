# -*- coding: utf-8 -*-
"""Caminho do Dinheiro v2 (10/10/2026): do saldo inicial ao final, para
quem não é contador.

Cenários com lançamentos reais em 2030 e contas próprias: rodam em
qualquer base. Cada teste falha contra o código anterior a esta entrega.

Rodar: --test-tags gz_caminho_v2
"""
from odoo.tests import tagged

from .test_caminho_correcoes import DIA, FIM, INI, _CaminhoBase


class _CaminhoV2Base(_CaminhoBase):

    def setUp(self):
        super().setUp()
        self._categorias = {}

    def _produto(self, sigla, nome):
        """Produto do catálogo gerencial: categoria "[SIGLA] ..." e nome
        "[SIGLA] nome" — como na produção."""
        # Receita: o produto diz com ou sem nota ([RECN]/[RECR]); a
        # categoria é [REC], como no catálogo da produção.
        sigla_categ = "REC" if sigla in ("RECN", "RECR") else sigla
        categ = self._categorias.get(sigla_categ)
        if not categ:
            categ = self.env["product.category"].create(
                {"name": "[%s] Categoria teste 2030" % sigla_categ})
            self._categorias[sigla_categ] = categ
        return self.env["product.product"].create({
            "name": "[%s] %s" % (sigla, nome), "categ_id": categ.id,
            "type": "service"})

    def _lancar_p(self, linhas, dia=DIA, ref=False):
        """linhas: [(conta, valor, produto?, parceiro?)]."""
        mov = self.env["account.move"].create({
            "journal_id": self.diversos.id, "date": dia, "ref": ref,
            "line_ids": [(0, 0, {
                "account_id": conta.id, "name": "teste 2030",
                "product_id": produto.id if produto else False,
                "partner_id": parceiro.id if parceiro else False,
                "debit": valor if valor > 0 else 0.0,
                "credit": -valor if valor < 0 else 0.0})
                for conta, valor, produto, parceiro in (
                    tuple(l) + (None,) * (4 - len(l)) for l in linhas)]})
        mov.action_post()
        return mov

    def _pago_pelo_extrato(self, mov, valor):
        """O extrato (banco x transitória) casado com a transitória do
        lançamento."""
        transit = self._extrato(valor)
        self._casar(transit, self._linha_de(mov, self.transitoria))


@tagged("post_install", "-at_install", "gz_caminho_v2")
class TestRateioPorNatureza(_CaminhoV2Base):
    """Item 3.2: um pagamento com mais de uma natureza é rateado pelas
    linhas do documento, e não jogado inteiro numa categoria só."""

    def test_das_com_multa_vai_metade_para_tributo_e_multa_a_parte(self):
        """DIVER/2026/09/0098 da FOR: DAS 08/2026 R$ 18.308,74 na conta a
        recolher + R$ 543,77 de multa, pagos num PIX de R$ 18.852,51. Ia
        inteiro para "Contingências e penalidades"."""
        das = self._conta("2.99.01.09.28", "liability_current")
        multas = self._conta("3.99.01.07.01.22", "expense")
        mov = self._lancar_p([
            (das, 18308.74, self._produto("TRIB", "DAS — Simples Nacional")),
            (multas, 543.77, self._produto("CONT", "Multa e Juros de Tributo em Atraso")),
            (self.transitoria, -18852.51)])
        self._pago_pelo_extrato(mov, -18852.51)
        rel = self._caminho()
        self.assertAlmostEqual(self._v(rel, "CONT"), -543.77, 2)
        self.assertAlmostEqual(self._v(rel, "TRIB"), -18308.74, 2)

    def test_pagamento_de_nota_com_juros_segue_ate_a_nota(self):
        """PBNK1/2026/00001 da IMB: Dental Brasil NF-e 62025, R$ 1.643,10
        de material + R$ 32,97 de juros, pagos juntos. Ia inteiro para
        "Financeiro"."""
        fornecedor = self.env["res.partner"].create({"name": "Dental 2030"})
        mat = self._produto("MAT", "Material Odontológico")
        conta_mat = self._conta("3.99.01.03.01", "expense")
        nota = self.env["account.move"].create({
            "move_type": "in_invoice", "partner_id": fornecedor.id,
            "invoice_date": DIA, "date": DIA,
            "invoice_line_ids": [(0, 0, {
                "product_id": mat.id, "name": "material", "quantity": 1,
                "price_unit": 1643.10, "account_id": conta_mat.id,
                "tax_ids": [(6, 0, [])]})]})
        nota.action_post()
        a_pagar = nota.line_ids.filtered(lambda l: l.display_type == "payment_term")
        juros = self._conta("3.99.01.09.01.08", "expense")
        mov = self._lancar_p([
            (a_pagar.account_id, 1643.10, None, fornecedor),
            (juros, 32.97, self._produto("FIN", "Juros e Despesas Financeiras")),
            (self.transitoria, -1676.07)])
        self._casar(a_pagar, self._linha_de(mov, a_pagar.account_id))
        self._pago_pelo_extrato(mov, -1676.07)
        rel = self._caminho()
        self.assertAlmostEqual(self._v(rel, "MAT"), -1643.10, 2)
        self.assertAlmostEqual(self._v(rel, "FIN"), -32.97, 2)

    def test_retencao_paga_com_um_centavo_de_juros_e_tributo(self):
        """DIVER/2026/09/0054 da ICA: retenções de R$ 636,23 e R$ 0,01 de
        juros. Ia inteiro para "Financeiro"."""
        retencao = self._conta("2.99.01.09.01", "liability_current")
        juros = self._conta("3.99.01.09.01.09", "expense")
        mov = self._lancar_p([
            (retencao, 636.23, self._produto("TRIB", "Retenções de Prestadores")),
            (juros, 0.01, self._produto("FIN", "Juros")),
            (self.transitoria, -636.24)])
        self._pago_pelo_extrato(mov, -636.24)
        rel = self._caminho()
        self.assertAlmostEqual(self._v(rel, "TRIB"), -636.23, 2)
        self.assertAlmostEqual(self._v(rel, "FIN"), -0.01, 2)

    def test_retencao_do_mesmo_lado_nao_recebe_caixa(self):
        """Folha: despesa 1.000, INSS retido 80, líquido 920 pago depois.
        Os 920 que saíram são pessoal; o INSS só sai quando a guia é
        paga — não pode aparecer como entrada de tributo. (Guarda de
        regressão: o rateio novo usa todas as linhas, e esta regra impede
        que a retenção receba caixa.)"""
        despesa = self._conta("3.99.01.04.01", "expense")
        inss = self._conta("2.99.01.01.02", "liability_current")
        salarios = self._conta("2.99.01.01.01", "liability_payable")
        folha = self._lancar_p([
            (despesa, 1000.0, self._produto("CLT", "Salários e Proventos")),
            (inss, -80.0), (salarios, -920.0)])
        pago = self._lancar_p([(salarios, 920.0), (self.transitoria, -920.0)])
        self._casar(self._linha_de(folha, salarios), self._linha_de(pago, salarios))
        self._pago_pelo_extrato(pago, -920.0)
        rel = self._caminho()
        self.assertAlmostEqual(self._v(rel, "CLT"), -920.0, 2)
        self.assertAlmostEqual(self._v(rel, "TRIB"), 0.0, 2)


class _VisaoBase(_CaminhoV2Base):

    def setUp(self):
        super().setUp()
        self.transito = self.emp.transfer_account_id
        if not self.transito:
            self.skipTest("empresa sem conta de transferência entre bancos")
        self.transito.reconcile = True

    def _visao(self, empresas=None, ini=INI, fim=FIM, comparar=False):
        rel = self.Motor.gz_caminho(empresas or [self.emp.id], ini, fim,
                                    visao=True, comparar=comparar)
        self.assertTrue(rel["conferencias"]["fecha"])
        return rel

    @staticmethod
    def _linha_visao(bloco, lado, chave):
        return next((l for l in bloco[lado] if l["chave"] == chave), None)

    def _extrato_parceiro(self, valor, parceiro, dia=DIA, diario=None):
        linha = self.env["account.bank.statement.line"].create({
            "journal_id": (diario or self.banco).id, "date": dia, "amount": valor,
            "partner_id": parceiro.id, "payment_ref": "Teste 2030 %s" % valor})
        conta = (diario or self.banco).suspense_account_id
        return linha.move_id.line_ids.filtered(lambda l: l.account_id == conta)

    def _irma_com_banco(self):
        """Empresa irmã (mesma raiz de CNPJ) com diário de banco — o plano
        de contas é compartilhado, como na produção."""
        sem_validar = {"no_vat_validation": True}
        self.emp.partner_id.with_context(**sem_validar).vat = "29.979.661/0001-92"
        irma = self.env["res.company"].with_context(**sem_validar).create({
            "name": "Filial 2030", "vat": "29.979.661/0002-73",
            "currency_id": self.emp.currency_id.id})
        for conta in (self.transito, self.transitoria):
            conta.with_company(irma).write({"code": conta.code,
                                            "company_ids": [(4, irma.id)]})
        irma.transfer_account_id = self.transito
        diversos = self.env["account.journal"].create({
            "name": "Diversos irmã", "code": "DIV9", "type": "general",
            "company_id": irma.id})
        banco = self.env["account.journal"].create({
            "name": "Banco irmã", "code": "BKI9", "type": "bank",
            "company_id": irma.id, "suspense_account_id": self.transitoria.id})
        return irma, diversos, banco

    def _lancar_em(self, empresa, diario, linhas, dia=DIA, ref=False):
        mov = self.env["account.move"].with_company(empresa).create({
            "journal_id": diario.id, "date": dia, "company_id": empresa.id, "ref": ref,
            "line_ids": [(0, 0, {
                "account_id": conta.id, "name": "teste 2030",
                "product_id": produto.id if produto else False,
                "partner_id": parceiro.id if parceiro else False,
                "debit": valor if valor > 0 else 0.0,
                "credit": -valor if valor < 0 else 0.0})
                for conta, valor, produto, parceiro in (
                    tuple(l) + (None,) * (4 - len(l)) for l in linhas)]})
        mov.action_post()
        return mov

    def _compartilhar_com(self, conta, irma):
        conta.with_company(irma).write({"code": conta.code, "company_ids": [(4, irma.id)]})
        return conta


@tagged("post_install", "-at_install", "gz_caminho_v2")
class TestVisaoParaLeigo(_VisaoBase):
    """Blocos 1 a 4 e os upgrades da seção 5."""

    def _cenario_mes(self):
        """Receita da cooperativa, DAS com multa e uma retirada do sócio."""
        coop = self.env["res.partner"].create({"name": "COOPERA 2030"})
        receita = self._conta("3.99.01.01.01", "income")
        a_receber = self._conta("1.99.02.01.01", "asset_receivable")
        fatura = self._lancar_p([
            (a_receber, 10000.0, None, coop),
            (receita, -10000.0, self._produto("RECN", "Serviços Clínicos"), coop)])
        recebido = self._lancar_p([(self.transitoria, 10000.0), (a_receber, -10000.0, None, coop)])
        self._casar(self._linha_de(fatura, a_receber), self._linha_de(recebido, a_receber))
        self._pago_pelo_extrato(recebido, 10000.0)
        das = self._conta("2.99.01.09.28", "liability_current")
        multas = self._conta("3.99.01.07.01.22", "expense")
        guia = self._lancar_p([
            (das, 1800.0, self._produto("TRIB", "DAS — Simples Nacional")),
            (multas, 54.0, self._produto("CONT", "Multa e Juros de Tributo em Atraso")),
            (self.transitoria, -1854.0)])
        self._pago_pelo_extrato(guia, -1854.0)
        socio = self.env["res.partner"].create({"name": "Cleberson 2030"})
        sef = self.env["res.partner"].create({"name": "SEF/SC 2030"})
        retirada = self._conta("2.99.03.04.01.02", "equity", sigla="SOC")
        mov = self._lancar_p([(retirada, 700.0, None, socio), (self.transitoria, -700.0)])
        transit = self._extrato_parceiro(-700.0, sef)
        self._casar(transit, self._linha_de(mov, self.transitoria))
        return coop, socio, sef

    def test_quatro_numeros_e_a_frase_fecham_ao_centavo(self):
        self._cenario_mes()
        bloco = self._visao()["visao"]["empresas"][self.emp.id]
        self.assertAlmostEqual(bloco["entrou"], 10000.0, 2)
        self.assertAlmostEqual(bloco["saiu"], -2554.0, 2)
        self.assertTrue(bloco["fecha"])
        self.assertAlmostEqual(bloco["inicial"] + bloco["entrou"] + bloco["saiu"],
                               bloco["final"], 2)
        self.assertIn("recebeu R$ 10.000,00", bloco["frase"])
        self.assertIn("pagou R$ 2.554,00", bloco["frase"])
        self.assertTrue(bloco["frase"].startswith("Em janeiro de 2030"))

    def test_de_onde_veio_por_cooperativa_com_selo_da_nota(self):
        self._cenario_mes()
        bloco = self._visao()["visao"]["empresas"][self.emp.id]
        rec = self._linha_visao(bloco, "entradas", "REC")
        self.assertEqual(rec["detalhe"][0]["rotulo"], "COOPERA 2030 · com nota")
        self.assertEqual(rec["rotulo"], "Receita das cooperativas")

    def test_impostos_e_multas_separados_e_multa_igual_a_dre(self):
        """Aceitação 1 e 2: multa em linha própria (= DRE "Contingências"),
        o principal em "Impostos", no grupo dos atrasados."""
        self._cenario_mes()
        bloco = self._visao()["visao"]["empresas"][self.emp.id]
        multas = self._linha_visao(bloco, "saidas", "MULTAS")
        impostos = self._linha_visao(bloco, "saidas", "IMPOSTOS")
        self.assertAlmostEqual(multas["valor"], -54.0, 2)
        self.assertAlmostEqual(impostos["valor"], -1800.0, 2)
        self.assertEqual(impostos["detalhe"][0]["rotulo"], "atrasados (com multa ou juros)")
        dre = self.Motor.gz_dre([self.emp.id], INI, FIM)
        cont = next(l["grupo"] for l in dre["linhas"] if l["chave"] == "CONT")
        self.assertAlmostEqual(multas["valor"], cont, 2)

    def test_retirada_do_socio_com_o_socio_e_quem_recebeu(self):
        """Aceitação 6."""
        self._cenario_mes()
        bloco = self._visao()["visao"]["empresas"][self.emp.id]
        socio = self._linha_visao(bloco, "saidas", "SOCIO")
        self.assertAlmostEqual(socio["valor"], -700.0, 2)
        self.assertEqual(socio["destinatarios"][0]["nome"], "Cleberson 2030")
        self.assertEqual(socio["detalhe"][0]["rotulo"], "pago a SEF/SC 2030")

    def test_retirada_do_socio_aparece_mesmo_zerada(self):
        coop = self.env["res.partner"].create({"name": "Coop B 2030"})
        receita = self._conta("3.99.01.01.02", "income")
        mov = self._lancar_p([(self.transitoria, 50.0),
                              (receita, -50.0, self._produto("RECR", "Serviço"), coop)])
        self._pago_pelo_extrato(mov, 50.0)
        bloco = self._visao()["visao"]["empresas"][self.emp.id]
        socio = self._linha_visao(bloco, "saidas", "SOCIO")
        self.assertIsNotNone(socio)
        self.assertEqual(socio["valor"], 0.0)

    def test_maiores_destinatarios_e_alertas(self):
        self._cenario_mes()
        inv = self._conta("1.99.03.01.01", "asset_non_current")
        mov = self._lancar_p([(inv, 320.0, self._produto("INV", "Equipamento Clínico")),
                              (self.transitoria, -320.0)])
        self._pago_pelo_extrato(mov, -320.0)
        visao = self._visao()["visao"]
        nomes = [d["nome"] for d in visao["destinatarios"]]
        self.assertIn("Cleberson 2030", nomes)
        textos = " | ".join(a["texto"] for a in visao["alertas"])
        self.assertIn("R$ 54,00 pagos em multas e juros", textos)
        self.assertIn("R$ 320,00 saíram para obras e equipamentos sem nota fiscal", textos)

    def test_linha_do_tempo_marca_saldo_negativo(self):
        conta = self._conta("3.99.01.09.03.01", "expense")
        mov = self._lancar_p([(conta, 90.0, self._produto("FIN", "Tarifas")),
                              (self.transitoria, -90.0)])
        self._pago_pelo_extrato(mov, -90.0)
        antes = self.Motor.gz_caminho([self.emp.id], INI, FIM)["linhas"][0]["grupo"]
        visao = self._visao()["visao"]
        tempo = visao["linha_do_tempo"][self.emp.id]
        self.assertEqual(len(tempo["pontos"]), 31)
        if antes - 90.0 < 0:
            self.assertTrue(tempo["negativos"])
            self.assertTrue(any("saldo negativo" in a["texto"] for a in visao["alertas"]))

    def test_corte_e_comparacao_com_o_periodo_anterior(self):
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("gz_fin.data_corte", "2030-01-10")
        visao = self._visao(comparar=True)["visao"]
        self.assertIn("999999", visao["corte"])
        self.assertFalse(visao["comparacao"]["disponivel"])
        icp.set_param("gz_fin.data_corte", "2029-01-01")
        visao = self._visao(comparar=True)["visao"]
        self.assertFalse(visao["corte"])
        self.assertTrue(visao["comparacao"]["disponivel"])
        self.assertEqual(visao["comparacao"]["inicio"], "2029-12-01")

    def test_contador_recolhido_com_explicacao(self):
        self._cenario_mes()
        rel = self._visao()
        self.assertTrue(all("explicacao" in x for x in rel["do_resultado_ao_caixa"]))
        self.assertTrue(rel["do_resultado_ao_caixa"][0]["explicacao"])


@tagged("post_install", "-at_install", "gz_caminho_v2")
class TestIntragrupo(_VisaoBase):
    """Item 3.4 e aceitações 3 e 4."""

    def test_transferencia_entre_empresas_circula_e_anula_no_grupo(self):
        irma, div_irma, banco_irma = self._irma_com_banco()
        saida = self._extrato(-1000.0)
        ida = self._lancar_p([(self.transito, 1000.0), (self.transitoria, -1000.0)])
        self._casar(saida, self._linha_de(ida, self.transitoria))
        entrada = self.env["account.bank.statement.line"].with_company(irma).create({
            "journal_id": banco_irma.id, "date": DIA, "amount": 1000.0,
            "payment_ref": "Teste 2030 recebido da matriz"})
        volta = self._lancar_em(irma, div_irma, [(self.transitoria, 1000.0),
                                                 (self.transito, -1000.0)])
        self._casar(entrada.move_id.line_ids.filtered(
            lambda l: l.account_id == self.transitoria), self._linha_de(volta, self.transitoria))
        visao = self._visao([self.emp.id, irma.id])["visao"]
        grupo = visao["grupo"]
        self.assertAlmostEqual(grupo["circulou"], 0.0, 2)
        self.assertFalse(self._linha_visao(grupo, "saidas", "GRUPO"))
        self.assertEqual(len(grupo["pares"]), 1)
        self.assertAlmostEqual(grupo["pares"][0]["enviado"], 1000.0, 2)
        self.assertAlmostEqual(grupo["pares"][0]["recebido"], 1000.0, 2)
        self.assertTrue(grupo["fecha"])
        minha = visao["empresas"][self.emp.id]
        enviado = self._linha_visao(minha, "saidas", "GRUPO")
        self.assertAlmostEqual(enviado["valor"], -1000.0, 2)
        self.assertEqual(enviado["detalhe"][0]["rotulo"], "Enviado para Filial 2030")

    def test_receita_da_filial_recebida_na_matriz_e_receita(self):
        """O repasse da cooperativa: o dinheiro entra na conta da matriz e a
        filial só baixa o título. Para o grupo, é receita — não dinheiro
        que circulou."""
        irma, div_irma, _banco = self._irma_com_banco()
        coop = self.env["res.partner"].create({"name": "CERPALO 2030"})
        a_receber = self._compartilhar_com(self._conta("1.99.02.01.09", "asset_receivable"), irma)
        receita = self._compartilhar_com(self._conta("3.99.01.01.09", "income"), irma)
        fatura = self._lancar_em(irma, div_irma, [
            (a_receber, 500.0, None, coop),
            (receita, -500.0, self._produto("RECN", "Serviços"), coop)])
        baixa = self._lancar_em(irma, div_irma, [
            (self.transito, 500.0), (a_receber, -500.0, None, coop)], ref="repasse")
        self._casar(self._linha_de(fatura, a_receber), self._linha_de(baixa, a_receber))
        mov = self._lancar_p([(self.transitoria, 500.0), (self.transito, -500.0)])
        self._pago_pelo_extrato(mov, 500.0)
        rel = self._visao([self.emp.id, irma.id])
        self.assertAlmostEqual(self._v(rel, "REC"), 500.0, 2)
        self.assertAlmostEqual(self._v(rel, "TRF"), 0.0, 2)
        grupo = rel["visao"]["grupo"]
        self.assertAlmostEqual(grupo["circulou"], 0.0, 2)
        rec = self._linha_visao(grupo, "entradas", "REC")
        self.assertIn("recebido em nome da Filial 2030", rec["detalhe"][0]["rotulo"])

    def test_compensacao_de_mutuo_sai_como_uma_operacao(self):
        """O par do lote em Içara: as duas pontas lado a lado, com tipo,
        parceiro e lupa."""
        irma, div_irma, _banco = self._irma_com_banco()
        fornecedor = self.env["res.partner"].create({"name": "Valdir 2030"})
        concedido = self._conta("1.99.02.03.92", "asset_current", sigla="MUT")
        a_pagar = self._conta("2.99.01.03.01", "liability_payable")
        recebido = self._compartilhar_com(
            self._conta("2.99.01.17.03", "liability_current", sigla="MUT"), irma)
        obra = self._compartilhar_com(
            self._conta("1.99.03.02.01", "asset_non_current", sigla="INV"), irma)
        self._lancar_p([(concedido, 300.0, None, irma.partner_id),
                        (a_pagar, -300.0, None, fornecedor)], ref="lote em Içara pago pela matriz")
        self._lancar_em(irma, div_irma, [(obra, 300.0),
                                         (recebido, -300.0, None, self.emp.partner_id)],
                        ref="lote em Içara pago pela matriz")
        rel = self._visao([self.emp.id, irma.id])
        ops = rel["operacoes_entre_empresas"]
        self.assertEqual(len(ops), 1, rel["sem_efeito_caixa"])
        self.assertTrue(ops[0]["texto"].startswith("%s → Filial 2030" % self.Motor._gz_nome_curto(self.emp)))
        itens = rel["sem_efeito_caixa"]
        self.assertTrue(all(x.get("tipo") and x.get("ids") for x in itens))
        self.assertTrue(any("mútuo" in x["tipo"] for x in itens))


@tagged("post_install", "-at_install", "gz_caminho_v2")
class TestTelaCaminho(_VisaoBase):
    """A tela desenha a visão com lupa em cada valor, o bloco do contador
    recolhido e o PDF de uma página; a porta MCP devolve JSON."""

    def _gerar(self):
        das = self._conta("2.99.01.09.28", "liability_current")
        multas = self._conta("3.99.01.07.01.22", "expense")
        mov = self._lancar_p([
            (das, 1800.0, self._produto("TRIB", "DAS — Simples Nacional")),
            (multas, 54.0, self._produto("CONT", "Multa e Juros de Tributo em Atraso")),
            (self.transitoria, -1854.0)])
        self._pago_pelo_extrato(mov, -1854.0)
        assistente = self.env["gz.relatorio.gerencial.wizard"].create({
            "tipo": "caminho", "data_inicio": INI, "data_fim": FIM,
            "empresa_ids": [(6, 0, [self.emp.id])]})
        assistente.action_gerar()
        return assistente

    def test_tela_tem_blocos_lupas_e_contador_recolhido(self):
        assistente = self._gerar()
        html = str(assistente.resultado)
        for trecho in ("Resumo", "Para onde foi o dinheiro", "Multas e juros por atraso",
                       "Saldo dia a dia", "Para conferir",
                       "<details class='mt-4'><summary class='fs-5'>Para o contador"):
            self.assertIn(trecho, html)
        self.assertNotIn("@@LUPA", html)
        self.assertIn("/odoo/gz.relatorio.gerencial.linha/", html)
        lupa = assistente.linha_ids.filtered(lambda l: "Multas" in (l.rotulo or ""))[:1]
        self.assertTrue(lupa.aml_ids, "a lupa abre os lançamentos")
        self.assertAlmostEqual(sum(lupa.aml_ids.mapped("balance")), 54.0, 2)

    def test_pdf_de_uma_pagina_so_com_os_blocos_1_a_3(self):
        assistente = self._gerar()
        resumo = str(assistente.resumo_pdf)
        self.assertIn("Para onde foi o dinheiro", resumo)
        self.assertNotIn("Para o contador", resumo)
        self.assertNotIn("/odoo/gz.relatorio.gerencial.linha/", resumo)
        html, _tipo = self.env["ir.actions.report"]._render_qweb_html(
            "gz_financeiro_br.action_report_caminho_resumo", assistente.ids)
        self.assertIn(b"Caminho do Dinheiro", html)

    def test_visao_pela_porta_mcp_e_json(self):
        import json
        self._gerar()
        rel = self.Motor.gz_caminho([self.emp.id], INI, FIM, visao=True)
        json.dumps(rel)            # nada de registro do Odoo no resultado
        self.assertIn("visao", rel)
        self.assertNotIn("visao", self.Motor.gz_caminho([self.emp.id], INI, FIM))


@tagged("post_install", "-at_install", "gz_caminho_v2")
class TestAjustesSetembroReal(_VisaoBase):
    """Achados da conferência em setembro/2026 real, depois da instalação."""

    def test_retencao_do_cliente_como_linha_de_produto_nao_recebe_caixa(self):
        """GPR, FAT/2026/00001: IRRF, CSLL, PIS e COFINS retidos pelo cliente
        lançados como linhas de produto da fatura. O caixa entrou pelo
        líquido e é receita; as retenções não podem virar "não classificado"."""
        cliente = self.env["res.partner"].create({"name": "Cliente 2030"})
        receita = self._conta("3.99.01.01.07", "income")
        retencao = self._conta("1.99.02.03.94", "asset_current")
        fatura = self.env["account.move"].create({
            "move_type": "out_invoice", "partner_id": cliente.id,
            "invoice_date": DIA, "date": DIA, "invoice_line_ids": [
                (0, 0, {"product_id": self._produto("RECN", "Serviços").id, "name": "serviço",
                        "quantity": 1, "price_unit": 1000.0, "account_id": receita.id,
                        "tax_ids": [(6, 0, [])]}),
                (0, 0, {"name": "IRRF retido pelo cliente", "quantity": 1, "price_unit": -46.5,
                        "account_id": retencao.id, "tax_ids": [(6, 0, [])]})]})
        fatura.action_post()
        a_receber = fatura.line_ids.filtered(lambda l: l.display_type == "payment_term")
        recebido = self._lancar_p([(self.transitoria, 953.5),
                                   (a_receber.account_id, -953.5, None, cliente)])
        self._casar(a_receber, self._linha_de(recebido, a_receber.account_id))
        self._pago_pelo_extrato(recebido, 953.5)
        rel = self._caminho()
        self.assertAlmostEqual(self._v(rel, "REC"), 953.5, 2)
        self.assertAlmostEqual(self._v(rel, "NC"), 0.0, 2)

    def test_pago_a_terceiro_por_conta_da_filial_nao_circula(self):
        """O lote em Içara: a matriz pagou o vendedor (contraparte do extrato)
        por conta da filial. Não é dinheiro que circulou entre as empresas:
        saiu do grupo, e o destinatário é quem recebeu o PIX."""
        irma, _div, _banco = self._irma_com_banco()
        vendedor = self.env["res.partner"].create({"name": "Valdir 2030"})
        concedido = self._conta("1.99.02.03.92", "asset_current", sigla="MUT")
        mov = self._lancar_p([(concedido, 900.0, None, irma.partner_id),
                              (self.transitoria, -900.0)])
        transit = self._extrato_parceiro(-900.0, vendedor)
        self._casar(transit, self._linha_de(mov, self.transitoria))
        visao = self._visao([self.emp.id, irma.id])["visao"]
        grupo = visao["grupo"]
        self.assertAlmostEqual(grupo["circulou"], 0.0, 2)
        linha = self._linha_visao(grupo, "saidas", "POR_CONTA")
        self.assertAlmostEqual(linha["valor"], -900.0, 2)
        self.assertEqual(linha["detalhe"][0]["rotulo"], "pago a Valdir 2030, por conta da Filial 2030")
        self.assertIn("Valdir 2030", [d["nome"] for d in visao["destinatarios"]])

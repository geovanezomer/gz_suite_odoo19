# -*- coding: utf-8 -*-
"""RT27 E10 — CBS/IBS embutidos no valor do contrato (T55–T64).

Valores esperados da nota técnica aprovada (GPR, 17/12/2026, centavo a centavo) e da tabela do
§4.5 (ICA clínica e odonto). A empresa de teste está em `round_globally`, como as cinco da
produção (ODO-3): o centavo que o motor erra é acertado pelo `_gz_rt_preparar_fatura`.
"""
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import freeze_time, tagged

from .rt27_comum import Rt27Botao


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e10")
class TestRt27Embutido(Rt27Botao):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa.tax_calculation_rounding_method = "round_globally"
        cls.perfil.description_template = "Administração de convênio {competencia} — {valor}"
        cls._ligar()
        # Fase 1 (contas do padrão l10n_br): IBS UF na .19, IBS Mun na .20.
        cls.conta_ibs_uf = cls.empresa.gz_rt_conta_ibs_uf_id
        cls.conta_ibs_mun = cls.empresa.gz_rt_conta_ibs_mun_id
        cls.conta_iss2 = cls.env["account.account"].create({
            "name": "ISS 2% a recolher (RT27)", "code": "201010996",
            "account_type": "liability_current"})
        cls.iss2 = cls._imposto("ISS 2% (RT27)", 2.0, "iss", incluido=True,
                                pernas=((100, cls.conta_iss2), (-100, cls.conta_deducao)))
        # O ISS precisa vir ANTES das retenções na ordem dos impostos (sequência, depois id):
        # criado depois delas com a mesma sequência, o motor o trata como "incluído no preço" sem
        # a perna negativa e a receita sai líquida do ISS (achado do grupo B; ver o relatório e a
        # recusa "receita bruta" do `_gz_rt_preparar_fatura`).
        cls.iss2.sequence = 0

    def _gpr(self, total=29494.19, impostos=None, **extra):
        return self._fatura(valor=total, data=date(2027, 1, 5), impostos=impostos,
                            gz_rt_total_contratado=total, **extra)

    def _por_tributo(self, fatura):
        valores = {}
        for linha in fatura.line_ids.filtered("tax_line_id"):
            if (linha.tax_repartition_line_id.factor_percent or 0) <= 0:
                continue
            chave = linha.tax_line_id.gz_nfse_tributo
            valores[chave] = round(valores.get(chave, 0.0) + abs(linha.balance), 2)
        return valores

    # ── T55: o lançamento da nota técnica ─────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t55_lancamento_gpr_centavo_a_centavo(self):
        fatura = self._gpr()
        fatura.action_post()
        linhas = fatura.line_ids
        produto = linhas.filtered(lambda l: l.display_type == "product")
        cliente = linhas.filtered(lambda l: l.display_type == "payment_term")
        self.assertEqual(produto.price_unit, 28339.63)
        self.assertEqual(round(sum(cliente.mapped("debit")), 2), 28785.70, "Clientes D")
        self.assertEqual(round(produto.credit, 2), 28339.63, "Receita C (bruta)")

        def tributo(t, sinal=None):
            sel = linhas.filtered(lambda l: l.tax_line_id.gz_nfse_tributo == t)
            if sinal:
                sel = sel.filtered(lambda l: (l.tax_repartition_line_id.factor_percent > 0)
                                   == (sinal > 0))
            return sel

        self.assertEqual(round(tributo("csll_ret").debit, 2), 283.40, "CSLL D")
        self.assertEqual(round(tributo("irrf_ret").debit, 2), 425.09, "IRRF D")
        self.assertFalse(tributo("pis_ret") | tributo("cofins_ret"), "PIS/COFINS extintos")
        self.assertEqual(round(tributo("cbs").credit, 2), 1143.56)
        self.assertEqual(tributo("cbs").account_id, self.conta_17)
        self.assertEqual(round(tributo("ibs_uf").credit, 2), 5.50)
        self.assertEqual(tributo("ibs_uf").account_id, self.conta_ibs_uf)
        self.assertEqual(self.conta_ibs_uf.code, "2.01.01.09.19")
        self.assertEqual(round(tributo("ibs_mun").credit, 2), 5.50)
        self.assertEqual(tributo("ibs_mun").account_id, self.conta_ibs_mun)
        self.assertEqual(self.conta_ibs_mun.code, "2.01.01.09.20")
        self.assertEqual(round(tributo("iss", -1).debit, 2), 850.19, "(−) ISS D")
        self.assertEqual(tributo("iss", -1).account_id, self.conta_deducao)
        self.assertEqual(round(tributo("iss", 1).credit, 2), 850.19, "ISS C")
        self.assertEqual(tributo("iss", 1).account_id, self.conta_iss)
        self.assertEqual(round(abs(tributo("cbs").tax_base_amount), 2), 27489.44)
        self.assertEqual(round(sum(linhas.mapped("debit")), 2), 30344.38)
        self.assertEqual(round(sum(linhas.mapped("credit")), 2), 30344.38)
        self.assertEqual(fatura.amount_total, 28785.70)
        v = fatura._gz_valores_fiscais()
        self.assertEqual(v["total_nf"], 28785.70)
        self.assertEqual(v["base_ibs_cbs"], 27489.44)
        self.assertIn("29.494,19", fatura._gz_descricao_servico(), "{valor} = total do contrato")
        self.assertIn("28.339,63", fatura.gz_rt_composicao.replace("\xa0", " "))
        # O payload sai (T16 com a nota técnica): só CSLL retida, sem valores de IBS/CBS.
        payload = fatura._prepare_nfse_payload()
        self.assertEqual(payload["valor_servico"], 28339.63)
        self.assertEqual(payload["tipo_retencao_pis_cofins"], "8")
        self.assertNotIn("cbs_valor", payload)

    # ── T56: ICA clínica e odonto (tabela do §4.5) ────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t56_ica_clinica_e_odonto(self):
        casos = (
            (87033.21, {"vserv": 83592.55, "iss": 1671.85, "base": 81920.70, "cbs": 3407.90,
                        "ibs_uf": 16.38, "ibs_mun": 16.38, "csll_ret": 835.93,
                        "irrf_ret": 1253.89, "liquido": 84943.39}),
            (4536.00, {"vserv": 4356.69, "iss": 87.13, "base": 4269.56, "cbs": 177.61,
                       "ibs_uf": 0.85, "ibs_mun": 0.85, "csll_ret": 43.57, "irrf_ret": 65.35,
                       "liquido": 4427.08}),
        )
        for total, esperado in casos:
            fatura = self._gpr(total, impostos=self.iss2 | self.csll_ret | self.irrf_ret)
            fatura.action_post()
            v = fatura._gz_valores_fiscais()
            obtido = dict(self._por_tributo(fatura), vserv=v["valor_servico"],
                          base=v["base_ibs_cbs"], liquido=fatura.amount_total)
            for chave, valor in esperado.items():
                self.assertEqual(obtido[chave], valor, "%s %s" % (total, chave))

    # ── T57: o centavo do round_globally ──────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t57_centavo_do_round_globally_sobrevive(self):
        self.cliente.with_company(self.empresa).gz_rt_cbs_por_fora = True
        fatura = self._fatura(valor=38739.22, data=date(2027, 1, 5),
                              impostos=self.iss | self.csll_ret | self.irrf_ret
                              | self._rt_impostos())
        self.assertEqual(self._por_tributo(fatura).get("cbs"), 1563.21,
                         "o motor em round_globally erra o centavo (ODO-3)")
        fatura.action_post()
        self.assertEqual(self._por_tributo(fatura)["cbs"], 1563.20, "a função pura / a Sefin")
        self.assertEqual(fatura.invoice_line_ids.price_unit, 38739.22, "por fora: preço = vServ")
        fatura.button_draft()
        fatura.action_post()
        self.assertEqual(self._por_tributo(fatura)["cbs"], 1563.20, "draft + post: mantido")
        # Idempotente: preparar de novo não muda nada.
        fatura.button_draft()
        fatura._gz_rt_preparar_fatura()
        fatura._gz_rt_preparar_fatura()
        self.assertEqual(self._por_tributo(fatura)["cbs"], 1563.20)

    # ── T58: mudanças depois do cálculo ───────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t58_reacerto_no_post(self):
        fatura = self._gpr(30000.00)
        fatura.action_post()
        fatura.button_draft()
        fatura.write({"gz_rt_total_contratado": 29494.19})        # como o update_record do MCP
        fatura.invoice_line_ids.tax_ids = [(4, self.pis_ret.id)]   # mexer em tax_ids
        fatura.action_post()
        self.assertEqual(fatura.invoice_line_ids.price_unit, 28339.63)
        self.assertEqual(self._por_tributo(fatura)["cbs"], 1143.56)
        self.assertNotIn("pis_ret", self._por_tributo(fatura))
        self.assertEqual(fatura.amount_total, 28785.70)

    # ── T59: total sem solução exata (Q3) ─────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t59_nota_um_centavo_abaixo(self):
        fatura = self._gpr(29400.16)
        fatura.action_post()
        v = fatura._gz_valores_fiscais()
        self.assertEqual(v["valor_servico"], 28249.28)
        soma = round(v["valor_servico"] + v["cbs_ibs"], 2)
        self.assertEqual(soma, 29400.15, "0,01 abaixo, nunca acima")
        self.assertIn("abaixo do contrato", " ".join(fatura.message_ids.mapped("body")))

    # ── T60: bloqueios do embutido ────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t60_bloqueios(self):
        casos = {
            "rt.total": self._fatura(valor=29494.19, data=date(2027, 1, 5)),
            "rt.linhas": self._gpr(linhas=[
                (0, 0, {"product_id": self.produto.id, "quantity": 1, "price_unit": 100.0}),
                (0, 0, {"product_id": self.produto.id, "quantity": 1, "price_unit": 200.0})]),
            "rt.quantidade": self._gpr(linhas=[
                (0, 0, {"product_id": self.produto.id, "quantity": 2, "price_unit": 100.0})]),
        }
        casos["desconto"] = self._gpr(linhas=[
            (0, 0, {"product_id": self.produto.id, "quantity": 1, "price_unit": 100.0,
                    "discount": 10.0})])
        for codigo, fatura in casos.items():
            esperado = "rt.quantidade" if codigo == "desconto" else codigo
            self.assertIn(esperado, {c for c, _m in fatura._gz_pendencias_emissao()}, codigo)
            with self.assertRaises(UserError, msg=codigo):
                fatura.action_post()

    # ── T61: linha zero, seção e nota ─────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t61_linha_zero_sai(self):
        taxa = self.env["product.product"].create({"name": "Taxa", "type": "service"})
        fatura = self._gpr(linhas=[
            (0, 0, {"display_type": "line_section", "name": "Contrato"}),
            (0, 0, {"product_id": self.produto.id, "quantity": 1, "price_unit": 29494.19,
                    "tax_ids": [(6, 0, (self.iss | self.csll_ret | self.irrf_ret).ids)]}),
            (0, 0, {"product_id": taxa.id, "quantity": 1, "price_unit": 0.0,
                    "tax_ids": [(6, 0, [])]}),
            (0, 0, {"display_type": "line_note", "name": "Observação"})])
        fatura.action_post()
        produtos = fatura.invoice_line_ids.filtered(lambda l: l.display_type == "product")
        self.assertEqual(produtos.product_id, self.produto, "a linha zero saiu da fatura")
        self.assertEqual(produtos.price_unit, 28339.63)
        self.assertNotIn("Taxa", fatura._prepare_nfse_payload()["descricao_servico"]
                         if "descricao_servico" in fatura._prepare_nfse_payload() else "")
        self.assertIn("valor zero retiradas", " ".join(fatura.message_ids.mapped("body")))

    # ── T62: estorno espelha a origem ─────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t62_estorno_gpr_2027(self):
        fatura = self._gpr()
        fatura.action_post()
        nc = fatura._gz_estornar_via_wizard("teste", lancar=True)
        self.assertEqual(nc.state, "posted")
        valores = self._por_tributo(nc)
        self.assertEqual(valores["cbs"], 1143.56)
        self.assertEqual(valores["ibs_uf"], 5.50)
        self.assertEqual(valores["ibs_mun"], 5.50)
        self.assertEqual(nc.amount_total, 28785.70)
        self.assertEqual(fatura.amount_residual, 0.0, "o estorno zera o cliente")

    @freeze_time("2027-01-05 13:00:00")
    def test_t62_estorno_espelha_o_centavo(self):
        self.cliente.with_company(self.empresa).gz_rt_cbs_por_fora = True
        fatura = self._fatura(valor=38739.22, data=date(2027, 1, 5),
                              impostos=self.iss | self.csll_ret | self.irrf_ret)
        fatura.action_post()
        nc = fatura._gz_estornar_via_wizard("teste", lancar=True)
        self.assertEqual(self._por_tributo(nc)["cbs"], 1563.20, "não 1.563,21")
        self.assertEqual(nc.amount_total, fatura.amount_total)
        self.assertEqual(fatura.amount_residual, 0.0)

    @freeze_time("2027-02-10 13:00:00")
    def test_data_do_estorno_2027(self):
        """§13: competência da origem com a apuração aberta (até o último dia útil do mês
        seguinte, 26/02/2027); depois, hoje da unidade."""
        with freeze_time("2027-01-05 13:00:00"):
            fatura = self._gpr()
            fatura.action_post()
        self.assertEqual(fatura._gz_rt_data_estorno(), date(2027, 1, 31))
        with freeze_time("2027-03-01 13:00:00"):
            self.assertEqual(fatura._gz_rt_data_estorno(), date(2027, 3, 1))

    # ── T63: ISS mal configurado ──────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t63_iss_fora_do_preco_recusa(self):
        self.iss.write({"price_include_override": "tax_excluded", "include_base_amount": False})
        fatura = self._gpr()
        with self.assertRaises(UserError) as erro:
            fatura.action_post()
        self.assertIn("Configuração dos impostos", str(erro.exception))

    # ── T64: Simples com o botão ligado ───────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t64_simples_sem_cbs(self):
        self.empresa.l10n_br_tax_regime = "simples"
        fatura = self._fatura(valor=4536.00, data=date(2027, 1, 5), impostos=self.iss2)
        fatura.action_post()
        self.assertEqual(fatura.gz_rt_regime_aplicado, "2027")
        self.assertFalse(set(self._por_tributo(fatura)) & {"cbs", "ibs_uf", "ibs_mun"})
        self.assertEqual(fatura.invoice_line_ids.price_unit, 4536.00, "vServ = valor")
        self.assertIn("Simples", fatura.gz_rt_faixa)
        payload = fatura._prepare_nfse_payload()
        self.assertEqual(payload["ibs_cbs_classificacao_tributaria"], "200029")
        self.assertEqual(payload["ibs_cbs_situacao_tributaria"], "200")
        self.assertNotIn("valor_csll", payload)

    @freeze_time("2027-01-05 13:00:00")
    def test_iss_depois_das_retencoes_recusa(self):
        """O achado do grupo B: ISS na ordem depois das retenções = receita líquida do ISS. O
        `_post` recusa em vez de lançar o título errado."""
        self.iss2.sequence = 5
        fatura = self._gpr(87033.21, impostos=self.iss2 | self.csll_ret | self.irrf_ret)
        with self.assertRaises(UserError) as erro:
            fatura.action_post()
        self.assertIn("receita", str(erro.exception))

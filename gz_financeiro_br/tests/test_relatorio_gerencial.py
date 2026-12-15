# -*- coding: utf-8 -*-
"""DRE gerencial e Caminho do Dinheiro (21/09/2026).

Dois grupos: SINTÉTICOS, que criam os próprios dados e rodam em
qualquer base; e ACEITAÇÃO, com os números reais da GPR até 21/09/2026
— pulados quando a base não os tem (base de teste limpa).
"""
from datetime import date

from odoo.tests import TransactionCase, tagged

GPR = 9


def _so_se_pedido(self):
    """Aceitação é uma FOTO da GPR em 21/09/2026 (26/09/2026).

    A base de produção continua andando (reclassificações, categorização
    de linhas), e os números congelados deixam de valer sem nenhum defeito.
    Rodam só quando pedidos: gz_testes.aceitacao_gpr = 1, ao validar uma
    migração contra aquela foto."""
    if self.env["ir.config_parameter"].sudo().get_param(
            "gz_testes.aceitacao_gpr") != "1":
        self.skipTest("aceitação da GPR (foto de 21/09/2026) não pedida")


@tagged("post_install", "-at_install", "gz_financeiro_br")
class TestRelatorioGerencial(TransactionCase):
    _so_se_pedido = _so_se_pedido


    def setUp(self):
        super().setUp()
        self.Motor = self.env["gz.relatorio.gerencial"]
        self.emp = self.env.company
        self.diario = self.env["account.journal"].search(
            [("type", "=", "general"), ("company_id", "=", self.emp.id)],
            limit=1)

    def _conta(self, codigo, tipo="expense", sigla=False):
        c = self.env["account.account"].with_company(self.emp).create({
            "code": codigo, "name": "Teste %s" % codigo,
            "account_type": tipo})
        if sigla:
            c.gz_sigla_gerencial = sigla
        return c

    def _lancar(self, debito, credito, valor, dia=date(2030, 1, 15)):
        m = self.env["account.move"].create({
            "journal_id": self.diario.id, "date": dia,
            "line_ids": [(0, 0, {"account_id": debito.id, "debit": valor}),
                         (0, 0, {"account_id": credito.id, "credit": valor})]})
        m.action_post()
        return m

    def _dre(self):
        return self.Motor.gz_dre([self.emp.id], date(2030, 1, 1),
                                 date(2030, 1, 31))

    def _linha(self, d, chave):
        return next(l for l in d["linhas"] if l["chave"] == chave)

    # ── sintéticos ──────────────────────────────────────────────────
    def test_sinal_receita_positiva_despesa_negativa(self):
        """O defeito que originou esta entrega: sinal embaralhado."""
        rec = self._conta("3.99.01.01", "income", "REC")
        desp = self._conta("3.99.02.01", "expense", "OCUP")
        ponte = self._conta("1.99.99.01", "asset_current")
        self._lancar(ponte, rec, 1000.0)
        self._lancar(desp, ponte, 300.0)
        d = self._dre()
        self.assertEqual(self._linha(d, "REC")["grupo"], 1000.0)
        self.assertEqual(self._linha(d, "OCUP")["grupo"], -300.0)
        self.assertEqual(self._linha(d, "=RP")["grupo"], 700.0)

    def test_nunca_descartar(self):
        """Sem produto e sem conta mapeada → 'Não classificado'."""
        solta = self._conta("3.99.03.01", "expense")
        ponte = self._conta("1.99.99.02", "asset_current")
        self._lancar(solta, ponte, 123.45)
        d = self._dre()
        self.assertEqual(self._linha(d, "NC")["grupo"], -123.45)
        self.assertEqual(self._linha(d, "=RP")["grupo"], -123.45,
                         "Não classificado pesa no resultado")
        self.assertTrue(any("não classificada" in a for a in d["avisos"]))

    def test_ircs_zerado_aparece_com_aviso(self):
        d = self._dre()
        ircs = self._linha(d, "IRCS")
        self.assertEqual(ircs["grupo"], 0.0, "Zerada, não omitida")
        self.assertIn("aviso", ircs)

    def test_grupo_e_a_soma_das_empresas(self):
        d = self._dre()
        for l in d["linhas"]:
            self.assertAlmostEqual(
                l["grupo"], round(sum(l["por_empresa"].values()), 2), 2)

    def test_mcp_e_tela_devolvem_o_mesmo(self):
        """Uma lógica só: a porta MCP chama o motor da tela."""
        tool = self.env["ai.tool"] if "ai.tool" in self.env else None
        if tool is None or not hasattr(tool, "_gz_relatorio_gerencial"):
            self.skipTest("gz_mcp não instalado")
        via_mcp = tool._gz_relatorio_gerencial({
            "tipo": "dre", "data_inicio": "2030-01-01",
            "data_fim": "2030-01-31", "company_id": self.emp.id})
        self.assertEqual(via_mcp["linhas"], self._dre()["linhas"])

    # ── aceitação — GPR real ────────────────────────────────────────
    def _gpr_ou_pular(self):
        gpr = self.env["res.company"].browse(GPR).exists()
        ajuste = self.env["account.move"].search(
            [("name", "=", "DIVER/2026/09/0023")], limit=1)
        if not gpr or not ajuste:
            self.skipTest("base sem os dados da GPR de setembro/2026")
        self._so_se_pedido()

    def test_aceitacao_dre_gpr(self):
        self._gpr_ou_pular()
        d = self.Motor.gz_dre([GPR], date(2026, 8, 30), date(2026, 9, 21))
        esperado = {"REC": 39314.19, "DED": -884.83, "=RL": 38429.36,
                    "REDE": -7217.54, "=MC": 31211.82, "OCUP": -1820.77,
                    "TERC": -1146.26, "=RO": 28244.79, "FIN": -237.89,
                    "=RP": 28006.90}
        for chave, valor in esperado.items():
            self.assertAlmostEqual(self._linha(d, chave)["grupo"], valor, 2,
                                   msg=chave)
        rec = {x["rotulo"]: x["grupo"] for x in self._linha(d, "REC")["detalhe"]}
        self.assertAlmostEqual(sum(v for k, v in rec.items() if "RECN" in k),
                               29494.19, 2)
        self.assertAlmostEqual(sum(v for k, v in rec.items() if "RECR" in k),
                               9820.00, 2)
        rede = {x["rotulo"]: x["grupo"] for x in self._linha(d, "REDE")["detalhe"]}
        self.assertAlmostEqual(rede["Medicina"], -5477.35, 2)
        self.assertAlmostEqual(rede["Fisioterapia"], -1740.19, 2)

    def test_aceitacao_caminho_gpr(self):
        self._gpr_ou_pular()
        c = self.Motor.gz_caminho([GPR], date(2026, 9, 3), date(2026, 9, 21))
        v = {l["chave"]: l["grupo"] for l in c["linhas"]}
        esperado = {"INI": 281.73, "REC": 37500.30, "REDE": -6880.68,
                    "OCUP": -1820.77, "TERC": -1135.19, "FIN": -238.92,
                    "=OP": 27424.74, "SOC": -5968.75, "MUT": -14000.00,
                    "SEM_EXTRATO": 1.03, "FIM": 2709.75}
        for chave, valor in esperado.items():
            self.assertAlmostEqual(v.get(chave, 0.0), valor, 2, msg=chave)
        trib = {x["rotulo"]: x["grupo"] for x in
                next(l for l in c["linhas"] if l["chave"] == "TRIB")["detalhe"]}
        self.assertAlmostEqual(trib["pagos"], -3100.61, 2)
        self.assertAlmostEqual(trib["pago a maior"], -1928.39, 2)
        self.assertTrue(c["conferencias"]["fecha"],
                        "saldo calculado tem de bater com o real")
        self.assertIn("DIVER/2026/09/0023",
                      [x["documento"] for x in c["sem_extrato"]],
                      "o R$ 1,03 tem de aparecer como degrau próprio")
        self.assertIn("DIVER/2026/09/0025",
                      [x["documento"] for x in c["sem_efeito_caixa"]],
                      "ISS pago pelo sócio: sem efeito em caixa")


@tagged("post_install", "-at_install", "gz_financeiro_br")
class TestIndicadores(TransactionCase):
    _so_se_pedido = _so_se_pedido

    """Indicadores de Resultado e de Caixa (21/09/2026)."""

    def setUp(self):
        super().setUp()
        self.Motor = self.env["gz.relatorio.gerencial"]

    def _ind(self, dados, chave):
        return next(i for i in dados["indicadores"] if i["chave"] == chave)

    def test_semaforo_respeita_o_sentido(self):
        self.assertEqual(self.Motor._semaforo("autonomia_caixa", 45), "verde")
        self.assertEqual(self.Motor._semaforo("autonomia_caixa", 4.7),
                         "vermelho")
        self.assertEqual(self.Motor._semaforo("receita_sem_nota", 0.25),
                         "vermelho", "Menor é melhor")

    def test_semaforo_configuravel(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_fin.semaforo", '{"autonomia_caixa": [3, 1, "maior"]}')
        self.assertEqual(self.Motor._semaforo("autonomia_caixa", 4.7), "verde")

    def _gpr_ou_pular(self):
        if not self.env["account.move"].search(
                [("name", "=", "DIVER/2026/09/0023")], limit=1):
            self.skipTest("base sem os dados da GPR de setembro/2026")
        self._so_se_pedido()

    def test_aceitacao_resultado_gpr(self):
        self._gpr_ou_pular()
        d = self.Motor.gz_indicadores_resultado(
            [GPR], date(2026, 8, 30), date(2026, 9, 21))
        for chave, valor in {"margem_contribuicao": 0.812,
                             "margem_operacional": 0.735,
                             "margem_liquida": 0.729, "peso_rede": 0.184,
                             "estrutura_fixa": 0.075,
                             "receita_sem_nota": 0.250}.items():
            self.assertAlmostEqual(self._ind(d, chave)["grupo"], valor, 3,
                                   msg=chave)
        self.assertAlmostEqual(self._ind(d, "ponto_equilibrio")["grupo"],
                               3653.14, 1)
        tipos = {a["tipo"] for a in d["alertas"]}
        self.assertIn("socio", tipos, "Retirada sem pró-labore")
        self.assertIn("qualidade", tipos, "Lucro Real sem IRPJ/CSLL")

    def test_aceitacao_caixa_gpr(self):
        self._gpr_ou_pular()
        d = self.Motor.gz_indicadores_caixa(
            [GPR], date(2026, 8, 30), date(2026, 9, 21))
        self.assertAlmostEqual(self._ind(d, "conversao_caixa")["grupo"],
                               0.979, 3)
        self.assertAlmostEqual(self._ind(d, "caixa_preso")["grupo"],
                               3742.28, 2)
        self.assertAlmostEqual(self._ind(d, "exposicao_grupo")["grupo"],
                               14000.00, 2)
        cascata = {x["chave"]: x["grupo"] for x in d["cascata"]}
        self.assertAlmostEqual(cascata["=op"], 27424.74, 2)
        self.assertAlmostEqual(cascata["=soc"], 16426.99, 2)
        self.assertAlmostEqual(cascata["=livre"], 2426.99, 2)
        self.assertAlmostEqual(cascata["demais"], 1.03, 2,
                               msg="o R$ 1,03 sem extrato não pode sumir")
        self.assertAlmostEqual(cascata["=var"], 2428.02, 2)
        self.assertIn("grupo", {a["tipo"] for a in d["alertas"]},
                      "Unidade isolada com mútuo avisa do consolidado")


@tagged("post_install", "-at_install", "gz_financeiro_br")
class TestMatrizSinistralidade(TransactionCase):
    """Matriz Intragrupo, Sinistralidade e o catálogo no fluxo (21/09/2026)."""

    def setUp(self):
        super().setUp()
        self.Motor = self.env["gz.relatorio.gerencial"]

    def _pular_sem_dados(self):
        if not self.env["account.move"].search(
                [("name", "=", "DIVER/2026/09/0023")], limit=1):
            self.skipTest("base sem os dados de setembro/2026")

    def test_matriz_gpr_icara_fecha_dos_dois_lados(self):
        self._pular_sem_dados()
        d = self.Motor.gz_matriz_intragrupo([9, 3], date(2026, 9, 1),
                                            date(2026, 9, 21))
        par = [p for p in d["pares"]
               if "(GPR)" in p["credor"] and "(ICA)" in p["devedor"]]
        self.assertTrue(par, "GPR emprestou à Içara")
        self.assertAlmostEqual(par[0]["visao_credor"], 21000.0, 2)

    def test_matriz_avisa_mutuo_sem_parceiro(self):
        """Cria o PRÓPRIO mútuo sem parceiro (01/10/2026): o teste dependia
        de um que existia na base — corrigido depois, o teste quebrou
        porque os dados melhoraram."""
        from odoo.exceptions import UserError, ValidationError
        Conta = self.env["account.account"].sudo().with_company(3)
        mutuo = Conta.search([("gz_sigla_gerencial", "=", "MUT"),
                              ("company_ids", "in", 3)], limit=1)
        outra = Conta.search([("company_ids", "in", 3), ("id", "!=", mutuo.id),
                              ("account_type", "=", "asset_current")], limit=1)
        diario = self.env["account.journal"].sudo().search(
            [("type", "=", "general"), ("company_id", "=", 3)], limit=1)
        if not (mutuo and outra and diario):
            self.skipTest("sem conta de mútuo ou diário na ICARÁ")
        lanc = self.env["account.move"].sudo().with_company(3).create({
            "move_type": "entry", "journal_id": diario.id, "company_id": 3,
            "date": date(2026, 9, 21), "line_ids": [
                (0, 0, {"account_id": mutuo.id, "debit": 123.45, "name": "teste"}),
                (0, 0, {"account_id": outra.id, "credit": 123.45, "name": "teste"})]})
        try:
            lanc.action_post()
        except (UserError, ValidationError) as erro:
            self.skipTest("setembro travado nesta base: %s" % erro)
        d = self.Motor.gz_matriz_intragrupo([3], date(2026, 9, 1),
                                            date(2026, 9, 21))
        self.assertTrue(any("sem parceiro" in a for a in d["alertas"]))

    def test_sinistralidade_gpr(self):
        self._pular_sem_dados()
        d = self.Motor.gz_sinistralidade([9], date(2026, 8, 30),
                                          date(2026, 9, 21))
        self.assertAlmostEqual(d["linhas"][0]["indice"], 7217.54 / 39314.19, 4)

    def test_sigla_para_linha_da_dfc(self):
        Fluxo = self.env["gz.fluxo.direto.report"]
        self.assertEqual(Fluxo._linha_da_sigla("REDE", -100), "cpv")
        self.assertEqual(Fluxo._linha_da_sigla("MUT", -100), "mutuo_concedido")
        self.assertEqual(Fluxo._linha_da_sigla("MUT", 100), "mutuo_recebido")
        self.assertEqual(Fluxo._linha_da_sigla("SOC", -100), "dividendos")
        self.assertFalse(Fluxo._linha_da_sigla(False, -100))

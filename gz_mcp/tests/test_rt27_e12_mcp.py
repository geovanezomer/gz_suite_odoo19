# -*- coding: utf-8 -*-
"""RT27 E12 — os adaptadores MCP da reforma (T73–T76, T45 pelo MCP, gravar_lote).

Os adaptadores só repassam: regra, competência, previsão × XML e a classificação suspeita são do
`gz_emissao_notas_focus`. O que se testa aqui é o contrato e as guardas: filtro de empresa
(SEG-9), campos protegidos (SEG-8), `configuracao_definir` só para empresa do usuário e o
`fatura_criar` que só grava.
"""
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import freeze_time, tagged

from odoo.addons.gz_emissao_notas_focus.tests.rt27_comum import Rt27Botao
from odoo.addons.gz_emissao_notas_focus.tests.test_nota_autorizada import ClienteFalso
from odoo.addons.gz_emissao_notas_focus.tests.test_rt27_e11_conferencia import xml_gpr


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e12")
class TestRt27Mcp(Rt27Botao):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ai.tool.access"].sudo().search([
            ("model_name", "in", ["account.move", "res.company", "res.partner"])]).write({
                "allow_read": True, "allow_create": True, "allow_update": True})
        cls.perfil.description_template = "Serviços {competencia}"

    def _tool(self, nome):
        tool = self.env["ai.tool"].search([("name", "=", nome)], limit=1)
        self.assertTrue(tool, nome)
        return tool

    def _outra_empresa(self):
        outra = self.env["res.company"].create({
            "name": "ICA RT27 (MCP)", "country_id": self.env.ref("base.br").id,
            "l10n_br_tax_regime": "real", "currency_id": self.empresa.currency_id.id})
        self.env.user.company_ids |= outra
        return outra

    # ── T73 ───────────────────────────────────────────────────────────
    def test_t73_id_de_outra_empresa_filtrado(self):
        fatura = self._fatura(data=date(2026, 11, 4))
        fatura.action_post()
        outra = self._outra_empresa()
        tool = self._tool("nota_conferir_tributos").with_company(outra).with_context(
            allowed_company_ids=[outra.id])
        r = tool._gz_nota_conferir_tributos({"move_id": fatura.id})
        self.assertEqual(r["total"], 0, "a fatura da outra empresa não é lida")
        r = self._tool("nota_conferir_tributos")._gz_nota_conferir_tributos(
            {"move_id": fatura.id})
        self.assertEqual(r["notas"][0]["regra"], "2026")

    def test_classificacao_suspeita_vem_do_focus(self):
        fatura = self._fatura(data=date(2026, 11, 4))
        fatura.gz_classificacao_tributaria_id = self.env["gz.classificacao.tributaria"].search(
            [("codigo", "=", "000001")], limit=1)
        fatura.action_post()
        r = self._tool("nota_conferir_tributos")._gz_nota_conferir_tributos(
            {"move_id": fatura.id})
        self.assertEqual(r["classificacao_suspeita"][0]["alerta"],
                         fatura._gz_alerta_classificacao())

    # ── T74 ───────────────────────────────────────────────────────────
    def test_t74_update_record_no_botao_recusado(self):
        tool = self._tool("update_record")
        with self.assertRaises(UserError) as erro:
            tool._builtin_update_record(self.env["res.company"], {
                "res_id": self.empresa.id, "values": {"gz_rt_ativo": True}})
        self.assertIn("configuracao_definir", str(erro.exception))
        self.assertFalse(self.empresa.gz_rt_ativo)
        with self.assertRaises(UserError):
            self._tool("gravar_lote")._gz_gravar_lote({
                "model": "res.company", "ids": [self.empresa.id],
                "values": {"gz_rt_data_inicio": "2027-02-01"}})
        # Campo comum continua gravável.
        tool._builtin_update_record(self.env["res.company"], {
            "res_id": self.empresa.id, "values": {"l10n_br_inscricao_municipal": "999"}})
        self.assertEqual(self.empresa.l10n_br_inscricao_municipal, "999")

    def test_t74_resultado_da_conferencia_nao_se_edita(self):
        fatura = self._fatura(data=date(2026, 11, 4))
        with self.assertRaises(UserError):
            self._tool("update_record")._builtin_update_record(self.env["account.move"], {
                "res_id": fatura.id, "values": {"gz_rt_divergencia_xml": False}})

    # ── T45 pelo MCP ──────────────────────────────────────────────────
    def test_t45_configuracao_definir_liga_a_empresa_certa(self):
        """Fase 1 (rt27d): duas fases. A primeira devolve a prévia do dono e um token, sem
        gravar; a segunda, com o token, liga pelo `_gz_rt_ligar`."""
        outra = self._outra_empresa()
        tool = self._tool("configuracao_definir")
        n_contas = self.env["account.account"].with_context(active_test=False).search_count([])
        r = tool.gz_configuracao_definir({
            "company_id": self.empresa.id, "valores": {"gz_rt_ativo": True}})
        self.assertTrue(r["plano"])
        self.assertTrue(r["nada_foi_gravado"])
        self.assertTrue(any("2.01.01.09.19" in t for t in r["previa"]), r["previa"])
        self.assertFalse(self.empresa.gz_rt_ativo, "a prévia não liga")
        self.assertFalse(self.empresa.gz_rt_tax_cbs_id)
        self.assertEqual(n_contas, self.env["account.account"].with_context(
            active_test=False).search_count([]), "a prévia não cria conta")
        r2 = tool.gz_configuracao_definir({
            "company_id": self.empresa.id, "valores": {"gz_rt_ativo": True},
            "token": r["token"]})
        self.assertTrue(r2["aplicado"])
        self.assertTrue(self.empresa.gz_rt_ativo)
        self.assertTrue(self.empresa.gz_rt_tax_cbs_id, "passou pelo _gz_rt_ligar")
        self.assertFalse(outra.gz_rt_ativo)
        with self.assertRaises(UserError):     # o token vale uma vez
            tool.gz_configuracao_definir({
                "company_id": self.empresa.id, "valores": {"gz_rt_ativo": True},
                "token": r["token"]})

    def test_configuracao_definir_token_de_outra_empresa_ou_situacao_mudada(self):
        outra = self._outra_empresa()
        tool = self._tool("configuracao_definir")
        r = tool.gz_configuracao_definir({
            "company_id": self.empresa.id, "valores": {"gz_rt_ativo": True}})
        with self.assertRaises(UserError):
            tool.gz_configuracao_definir({
                "company_id": outra.id, "valores": {"gz_rt_ativo": True}, "token": r["token"]})
        # A situação mudou entre a prévia e o "sim": recusa e nada grava.
        r = tool.gz_configuracao_definir({
            "company_id": self.empresa.id, "valores": {"gz_rt_ativo": True}})
        self._conta_padrao("2.01.01.09.19", "IBS UF Payable – Current",
                           "IBS UF a pagar – corrente", "liability_current")
        with self.assertRaises(UserError) as erro:
            tool.gz_configuracao_definir({
                "company_id": self.empresa.id, "valores": {"gz_rt_ativo": True},
                "token": r["token"]})
        self.assertIn("prévia", str(erro.exception))
        self.assertFalse(self.empresa.gz_rt_ativo)

    def test_configuracao_definir_reforma_vai_sozinha_e_desliga_em_duas_fases(self):
        tool = self._tool("configuracao_definir")
        with self.assertRaises(UserError):
            tool.gz_configuracao_definir({"company_id": self.empresa.id, "valores": {
                "gz_rt_ativo": True, "gz_rt_data_inicio": "2027-02-01"}})
        self._ligar()
        r = tool.gz_configuracao_definir({
            "company_id": self.empresa.id, "valores": {"gz_rt_ativo": False}})
        self.assertTrue(r["nada_foi_gravado"])
        self.assertTrue(self.empresa.gz_rt_ativo)
        tool.gz_configuracao_definir({"company_id": self.empresa.id,
                                      "valores": {"gz_rt_ativo": False}, "token": r["token"]})
        self.assertFalse(self.empresa.gz_rt_ativo)
        self.assertTrue(self.empresa.gz_rt_tax_cbs_id.active, "desligar não arquiva")

    def test_configuracao_definir_recusa_empresa_alheia(self):
        alheia = self.env["res.company"].create({"name": "Alheia RT27"})
        self.env.user.company_ids -= alheia
        with self.assertRaises(UserError):
            self._tool("configuracao_definir").gz_configuracao_definir({
                "company_id": alheia.id, "valores": {"gz_rt_ativo": True}})

    # ── T75 ───────────────────────────────────────────────────────────
    def test_t75_fatura_criar_so_grava(self):
        self.env.user.gz_alcada_maxima = 100000.0   # dentro da alçada: o teste é do contrato
        r = self._tool("fatura_criar")._gz_fatura_criar({
            "partner_id": self.cliente.id, "descricao": "Administração de convênio",
            "valor": 29494.19, "data": "2027-01-05", "competencia": "2027-01-10",
            "total_contratado": 29494.19})
        fatura = self.env["account.move"].browse(r["move_id"])
        self.assertEqual(fatura.taxable_supply_date, date(2027, 1, 31), "normalizada pelo focus")
        self.assertEqual(fatura.gz_rt_total_contratado, 29494.19)
        self.assertEqual(fatura.invoice_line_ids.price_unit, 29494.19, "nenhuma divisão no MCP")
        self.assertEqual(r["competencia"], "2027-01-31")

    # ── T76 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t76_emissao_diagnostico(self):
        self._ligar()
        fatura = self._fatura(data=date(2027, 1, 5), gz_rt_total_contratado=29494.19)
        fatura.action_post()
        fatura.write({"l10n_br_fiscal_state": "pending", "l10n_br_fiscal_ref": "ref-mcp"})
        fatura._process_fiscal_authorized(ClienteFalso(xml=xml_gpr(cbs="1143.58")), {
            "numero": "7", "caminho_xml_nota_fiscal": "/xml/7.xml"})
        r = self._tool("emissao_diagnostico")._gz_emissao_diagnostico({"move_id": fatura.id})
        nota = r["notas"][0]
        self.assertEqual(nota["regra"], "2027")
        self.assertEqual(nota["regra_aplicada"], "2027")
        self.assertEqual(nota["competencia"], "2027-01-31")
        self.assertEqual(nota["dcompet"], "2027-01-05")
        self.assertEqual(nota["valor_servico"], 28339.63)
        self.assertEqual(nota["previsto"]["cbs"], 1143.56)
        self.assertEqual(nota["xml"]["cbs"], 1143.58)
        self.assertTrue(nota["pis_cofins_retidos_retirados"])
        self.assertIn("Complemento", nota["conferencia"])
        self.assertNotIn("payload", str(r).lower())

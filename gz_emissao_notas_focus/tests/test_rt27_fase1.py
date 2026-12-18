# -*- coding: utf-8 -*-
"""RT27 fase 1 (rt27d) — as melhorias do PLANO v2, itens 1 a 6.

* contas alinhadas ao padrão ``l10n_br`` 19.0 (num plano ``l10n_br`` de verdade, carregado aqui);
* prévia sem efeito colateral, confirmação amarrada à prévia (assinatura), desligar;
* vigência 2027 até 31/12/2027 e 2028 separada e desativada (a migração e o dado de instalação
  chamam o mesmo dono); nota de competência 2028 bloqueada;
* retenção de PIS/COFINS pela data em que a nota é EMITIDA (30/12/2026 emitida em 02/01/2027);
* faixa de divergência no topo e selo "CBS/IBS conferidos".

Vermelhos contra 647acb4 (o que estes testes pegam no código antigo): a .18 era renomeada e o IBS
UF caía nela; o IBS Mun na .19; a CBS a recuperar na .09; não havia prévia (marcar a caixa já
criava); a 2027 ia até 2028-12-31; a fatura de 30/12 emitida em 02/01 saía com PIS/COFINS
retidos (nem a pendência nem a reconfirmação os tiravam: a regra lia só a `invoice_date`).
"""
import importlib.util
from datetime import date, datetime
from pathlib import Path

from odoo.exceptions import UserError
from odoo.tests import freeze_time, tagged

from .rt27_comum import Rt27Botao, Rt27Comum

MODULO = Path(__file__).resolve().parent.parent


def _contagens(env):
    sem_filtro = {"active_test": False}
    return (env["account.account"].with_context(**sem_filtro).search_count([]),
            env["account.tax"].with_context(**sem_filtro).search_count([]),
            env["account.tax.group"].with_context(**sem_filtro).search_count([]))


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_fase1")
class TestRt27Fase1Botao(Rt27Botao):

    # ── Prévia (item 2) ───────────────────────────────────────────────
    def test_previa_sem_efeito_colateral(self):
        antes = _contagens(self.env)
        mensagens = len(self.empresa.message_ids)
        previa = self.empresa._gz_rt_previa()
        wizard = self.env["gz.rt.ligar.wizard"].with_context(
            default_company_id=self.empresa.id).create({})
        self.env.flush_all()
        self.assertEqual(antes, _contagens(self.env), "nada criado antes de confirmar")
        self.assertFalse(self.empresa.gz_rt_ativo)
        self.assertFalse(self.empresa.gz_rt_conta_cbs_id)
        self.assertEqual(self._pt(self.conta_09), "CBS a Recuperar", "rótulo só ao confirmar")
        self.assertEqual(mensagens, len(self.empresa.message_ids))
        self.assertFalse(previa["bloqueios"])
        acoes = {(i["tipo"], i["chave"]): i["acao"] for i in previa["itens"]}
        self.assertEqual(acoes[("conta", "gz_rt_conta_cbs_id")], "reaproveitar")
        self.assertEqual(acoes[("conta", "gz_rt_conta_ibs_uf_id")], "criar")
        self.assertEqual(acoes[("conta", "gz_rt_conta_ibs_mun_id")], "criar")
        self.assertEqual(acoes[("conta", "gz_rt_conta_cbs_recuperar_id")], "reaproveitar")
        self.assertEqual(acoes[("conta", "gz_rt_conta_ibs_recuperar_id")], "criar")
        if self.env["res.lang"]._get_code("pt_BR"):
            self.assertEqual(acoes[("rotulo", "1.01.02.03.09")], "renomear")
            self.assertEqual(acoes[("rotulo", "1.01.02.03.10")], "renomear")
        self.assertEqual({k for k, a in acoes.items() if k[0] == "imposto"},
                         {("imposto", "cbs"), ("imposto", "ibs_uf"), ("imposto", "ibs_mun")})
        self.assertNotIn("2.01.01.09.18", " ".join(i["texto"] for i in previa["itens"]),
                         "a .18 não entra")
        # A janela mostra o mesmo plano; a confirmação liga e registra o que foi feito.
        self.assertIn("2.01.01.09.20", wizard.previa)
        self.assertIn("4.16", wizard.previa, "alíquota da vigência (10,40 × 40%)")
        self.assertEqual(wizard.assinatura, previa["assinatura"])
        wizard.action_confirmar()
        self.assertTrue(self.empresa.gz_rt_ativo)
        self.assertEqual(self.empresa.gz_rt_conta_ibs_mun_id.code, "2.01.01.09.20")
        self.assertIn("2.01.01.09.20", " ".join(self.empresa.message_ids.mapped("body")))
        # Idempotente: de novo, só "reaproveitar"/"manter" e a mesma contagem.
        depois = _contagens(self.env)
        segunda = self.empresa._gz_rt_previa()
        self.assertFalse([i for i in segunda["itens"] if i["acao"] in ("criar", "renomear")])
        self.empresa._gz_rt_ligar(assinatura=segunda["assinatura"])
        self.assertEqual(depois, _contagens(self.env))

    def test_confirmar_depois_de_mudanca_recusa(self):
        wizard = self.env["gz.rt.ligar.wizard"].with_context(
            default_company_id=self.empresa.id).create({})
        self._conta_padrao("1.01.02.03.11", "IBS to Recover - Credit", "IBS a Recuperar",
                           "asset_current")
        with self.assertRaises(UserError) as erro:
            wizard.action_confirmar()
        self.assertIn("prévia", str(erro.exception))
        self.assertFalse(self.empresa.gz_rt_ativo)

    def test_previa_com_bloqueio_nao_tem_confirmar(self):
        self.vigencia_2027.active = False
        wizard = self.env["gz.rt.ligar.wizard"].with_context(
            default_company_id=self.empresa.id).create({})
        self.assertTrue(wizard.tem_bloqueio)
        self.assertIn("vigência", wizard.previa)
        with self.assertRaises(Exception):
            wizard.action_confirmar()
        self.env.invalidate_all()
        self.assertFalse(self.empresa.gz_rt_ativo)

    def test_desligar_pela_tela(self):
        self._ligar()
        config = self.env["res.config.settings"].with_company(self.empresa).create({})
        config.action_gz_rt_desligar()
        self.assertFalse(self.empresa.gz_rt_ativo)
        self.assertTrue(self.empresa.gz_rt_tax_cbs_id.active, "desligar não arquiva")
        self.assertIn("desligada", " ".join(self.empresa.message_ids.mapped("body")))

    def test_caixa_somente_leitura_na_tela(self):
        campo = self.env["res.config.settings"]._fields["gz_rt_ativo"]
        self.assertTrue(campo.readonly)
        arco = self.env["res.config.settings"].get_view(view_type="form")["arch"]
        self.assertIn("action_gz_rt_ligar_previa", arco)
        self.assertIn("action_gz_rt_desligar", arco)

    def test_conta_escolhida_a_mao_nao_e_sobrescrita_nem_renomeada(self):
        manual = self._conta_padrao("2.01.01.09.88", "Manual", "IBS UF manual",
                                    "liability_current")
        self.empresa.gz_rt_conta_ibs_uf_id = manual
        self._ligar()
        self.assertEqual(self.empresa.gz_rt_conta_ibs_uf_id, manual)
        self.assertEqual(self._pt(manual), "IBS UF manual")
        self.assertFalse(self.env["account.account"].search(
            [("code", "=", "2.01.01.09.19")]), "não criou a .19 que não seria usada")

    def test_rotulo_editado_a_mao_vence(self):
        self.conta_09.with_context(lang=self.env["res.lang"]._get_code("pt_BR")
                                   or "en_US").name = "IS a recuperar (meu)"
        self._ligar()
        self.assertEqual(self._pt(self.conta_09), "IS a recuperar (meu)")

    # ── Vigência (item 3) ─────────────────────────────────────────────
    def test_nota_de_competencia_2028_bloqueada(self):
        self._ligar()
        fatura = self._fatura(data=date(2028, 1, 10), taxable_supply_date=date(2028, 1, 31))
        self.assertEqual(fatura._gz_rt_regime_da_nota(), "2027")
        codigos = [c for c, _m in fatura._gz_pendencias_emissao()]
        self.assertIn("rt.vigencia", codigos, "2028 sem vigência ativa: não sai com a de 2027")
        dezembro = self._fatura(data=date(2027, 12, 10), taxable_supply_date=date(2027, 12, 31))
        self.assertNotIn("rt.vigencia", [c for c, _m in dezembro._gz_pendencias_emissao()])


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_fase1")
class TestRt27Fase1Vigencia(Rt27Comum):

    def _migrar(self):
        caminho = MODULO / "migrations" / "19.0.18.25.0" / "post-migrate.py"
        spec = importlib.util.spec_from_file_location("gz_rt27_migracao_fase1", caminho)
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        modulo.migrate(self.env.cr, "19.0.18.24.0")
        self.env.invalidate_all()

    def _como_na_producao(self):
        """O estado da produção em 17/12: a 2027 vai até 2028-12-31 e não há 2028."""
        Vig = self.env["gz.aliquota.ibscbs"].with_context(active_test=False)
        Vig.search([("data_inicio", ">=", date(2028, 1, 1))]).unlink()
        v2027 = self.env.ref("gz_emissao_notas_focus.aliquota_ibscbs_2027")
        v2027.write({"data_fim": date(2028, 12, 31), "nome": "2027-2028 — CBS a definir"})
        return v2027

    def test_instalacao_ja_separa(self):
        v2027 = self.env.ref("gz_emissao_notas_focus.aliquota_ibscbs_2027")
        v2028 = self.env.ref("gz_emissao_notas_focus.aliquota_ibscbs_2028")
        self.assertEqual(v2027.data_fim, date(2027, 12, 31))
        self.assertFalse(v2028.active)
        self.assertEqual((v2028.data_inicio, v2028.data_fim), (date(2028, 1, 1),
                                                               date(2028, 12, 31)))

    def test_migracao_separa_e_e_idempotente(self):
        v2027 = self._como_na_producao()
        v2027.cbs = 8.8
        self._migrar()
        self.assertEqual(v2027.data_fim, date(2027, 12, 31))
        self.assertEqual(v2027.nome, "2027 — CBS a definir")
        Vig = self.env["gz.aliquota.ibscbs"].with_context(active_test=False)
        v2028 = Vig.search([("data_inicio", "=", date(2028, 1, 1))])
        self.assertEqual(len(v2028), 1)
        self.assertFalse(v2028.active, "2028 nasce desativada (CBS a confirmar)")
        self.assertEqual((v2028.ibs_uf, v2028.ibs_mun, v2028.cbs), (0.05, 0.05, 8.8),
                         "mesmas alíquotas de referência")
        self.assertEqual(self.env.ref("gz_emissao_notas_focus.aliquota_ibscbs_2028"), v2028)
        self._migrar()
        self.assertEqual(len(Vig.search([("data_inicio", "=", date(2028, 1, 1))])), 1)
        self.assertFalse(self.env["gz.aliquota.ibscbs"].gz_vigente(date(2028, 3, 1), self.empresa))

    def test_migracao_respeita_edicao_manual(self):
        v2027 = self._como_na_producao()
        v2027.data_fim = date(2027, 6, 30)            # o contador já mexeu: vence
        manual = self.env["gz.aliquota.ibscbs"].create({
            "nome": "2028 do contador", "data_inicio": date(2028, 1, 1), "cbs": 9.0,
            "ibs_uf": 0.05, "ibs_mun": 0.05})
        self._migrar()
        self.assertEqual(v2027.data_fim, date(2027, 6, 30))
        Vig = self.env["gz.aliquota.ibscbs"].with_context(active_test=False)
        self.assertEqual(Vig.search([("data_inicio", "=", date(2028, 1, 1))]), manual)

    # ── Retenção pela data de emissão (item 4) ───────────────────────
    def _tributos(self, fatura):
        return set(fatura.invoice_line_ids.tax_ids.mapped("gz_nfse_tributo"))

    def test_fatura_de_30_12_emitida_em_02_01(self):
        with freeze_time("2026-12-30 13:00:00"):
            fatura = self._fatura(data=date(2026, 12, 30))
            fatura.action_post()
            self.assertIn("pis_ret", self._tributos(fatura), "lançada em 2026: retém")
            self.assertNotIn("retencao.extinta",
                             [c for c, _m in fatura._gz_pendencias_emissao()])
        with freeze_time("2027-01-02 13:00:00"):
            pendencias = dict(fatura._gz_pendencias_emissao())
            self.assertIn("retencao.extinta", pendencias)
            self.assertEqual(pendencias["retencao.extinta"], (
                "Esta nota é emitida em 2027: PIS/COFINS não são mais retidos. Volte a fatura "
                "para rascunho e confirme de novo para retirá-los."))
            with self.assertRaises(UserError):
                fatura._prepare_nfse_payload()
            fatura.button_draft()
            fatura.action_post()
            self.assertEqual(fatura.invoice_date, date(2026, 12, 30), "a data fica")
            self.assertEqual(self._tributos(fatura), {"iss", "csll_ret", "irrf_ret"},
                             "reconfirmada em 2027: sem PIS/COFINS")
            self.assertNotIn("retencao.extinta",
                             [c for c, _m in fatura._gz_pendencias_emissao()])
            payload = fatura._prepare_nfse_payload()
            self.assertEqual(payload["tipo_retencao_pis_cofins"], "8")

    def test_nota_enviada_em_2026_fica_como_foi(self):
        """Depois de enviada, a data de emissão é a do envio: o diagnóstico de uma nota de 2026
        lido em 2027 não diz que os retidos foram retirados."""
        with freeze_time("2026-12-30 13:00:00"):
            fatura = self._fatura(data=date(2026, 12, 30))
            fatura.action_post()
        fatura.write({"l10n_br_fiscal_sent_at": datetime(2026, 12, 30, 14, 0),
                      "l10n_br_fiscal_state": "authorized"})
        with freeze_time("2027-01-02 13:00:00"):
            self.assertFalse(fatura._gz_sem_retencao_pis_cofins())


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_fase1")
class TestRt27Fase1Tela(Rt27Comum):

    def test_faixa_de_divergencia_no_topo_e_selo(self):
        arco = self.env["account.move"].get_view(view_type="form")["arch"]
        divergencia = arco.index("Divergência de CBS/IBS com o XML autorizado")
        selo = arco.index("CBS/IBS conferidos com o XML autorizado")
        self.assertLess(divergencia, arco.index('name="invoice_line_ids"'), "no topo")
        self.assertLess(selo, arco.index('name="invoice_line_ids"'))
        self.assertIn('invisible="not gz_rt_xml_hash or gz_rt_divergencia_xml"', arco)
        self.assertEqual(arco.count("Divergência de CBS/IBS com o XML autorizado"), 1,
                         "uma faixa só (saiu do rodapé)")


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_fase1")
class TestRt27Fase1PlanoL10nBr(Rt27Comum):
    """Num plano ``l10n_br`` 19.0 de verdade: as cinco contas já existem e são reaproveitadas
    (nada de conta criada); os impostos caem em .17/.19/.20; os rótulos pt de .09/.10 são
    corrigidos."""

    def test_contas_do_padrao(self):
        if not self.env["ir.module.module"].search(
                [("name", "=", "l10n_br"), ("state", "=", "installed")]):
            self.skipTest("l10n_br não instalado nesta base (instalar módulo em teste é proibido)")
        brasil = self.env.ref("base.br")
        empresa = self.env["res.company"].create({
            "name": "Empresa l10n_br RT27", "country_id": brasil.id,
            "l10n_br_tax_regime": "real", "currency_id": self.empresa.currency_id.id})
        self.env.user.company_ids |= empresa
        self.env["account.chart.template"].try_loading("br", empresa, install_demo=False)
        empresa.gz_classificacao_tributaria_id = self.env.ref(
            "gz_emissao_notas_focus.class_trib_200029")
        self.env.ref("gz_emissao_notas_focus.aliquota_ibscbs_2027").write(
            {"cbs": 10.40, "active": True})
        conta_iss = self.env["account.account"].with_company(empresa).search(
            [("account_type", "=", "liability_current"),
             *self.env["account.account"]._check_company_domain(empresa)], limit=1)
        self.env["account.tax"].create({
            "name": "ISS 2% l10n_br", "amount": 2.0, "type_tax_use": "sale",
            "company_id": empresa.id, "gz_nfse_tributo": "iss",
            "price_include_override": "tax_included", "include_base_amount": True,
            "invoice_repartition_line_ids": [
                (5, 0, 0), (0, 0, {"repartition_type": "base"}),
                (0, 0, {"repartition_type": "tax", "account_id": conta_iss.id})],
            "refund_repartition_line_ids": [
                (5, 0, 0), (0, 0, {"repartition_type": "base"}),
                (0, 0, {"repartition_type": "tax", "account_id": conta_iss.id})]})
        Conta = self.env["account.account"].with_context(active_test=False)

        def conta(codigo):
            return Conta.with_company(empresa).search(
                [*Conta._check_company_domain(empresa), ("code", "=", codigo)])

        padrao = {c: conta(c) for c in ("2.01.01.09.17", "2.01.01.09.18", "2.01.01.09.19",
                                        "2.01.01.09.20", "1.01.02.03.09", "1.01.02.03.10",
                                        "1.01.02.03.11")}
        self.assertTrue(all(padrao.values()), "o plano l10n_br 19.0 traz as sete contas")
        previa = empresa._gz_rt_previa()
        self.assertFalse(previa["bloqueios"], previa["bloqueios"])
        contas_previa = {i["chave"]: i["acao"] for i in previa["itens"] if i["tipo"] == "conta"}
        self.assertEqual(set(contas_previa.values()), {"reaproveitar"}, contas_previa)
        antes = Conta.search_count([])
        empresa._gz_rt_ligar(assinatura=previa["assinatura"])
        self.assertEqual(antes, Conta.search_count([]), "nenhuma conta criada")
        self.assertEqual(empresa.gz_rt_conta_cbs_id, padrao["2.01.01.09.17"])
        self.assertEqual(empresa.gz_rt_conta_ibs_uf_id, padrao["2.01.01.09.19"])
        self.assertEqual(empresa.gz_rt_conta_ibs_mun_id, padrao["2.01.01.09.20"])
        self.assertEqual(empresa.gz_rt_conta_cbs_recuperar_id, padrao["1.01.02.03.10"])
        self.assertEqual(empresa.gz_rt_conta_ibs_recuperar_id, padrao["1.01.02.03.11"])
        for tributo, codigo in (("cbs", "2.01.01.09.17"), ("ibs_uf", "2.01.01.09.19"),
                                ("ibs_mun", "2.01.01.09.20")):
            imposto = empresa["gz_rt_tax_%s_id" % tributo]
            perna = imposto.invoice_repartition_line_ids.filtered(
                lambda p: p.repartition_type == "tax")
            self.assertEqual(perna.account_id, padrao[codigo], tributo)
        lang = self.env["res.lang"]._get_code("pt_BR")
        if lang:
            self.assertEqual(padrao["1.01.02.03.09"].with_context(lang=lang).name,
                             "IS Específico a Recuperar")
            self.assertEqual(padrao["1.01.02.03.10"].with_context(lang=lang).name,
                             "CBS a Recuperar")
            self.assertEqual(padrao["2.01.01.09.18"].with_context(lang=lang).name,
                             "IBS a pagar – corrente", ".18 intocada")

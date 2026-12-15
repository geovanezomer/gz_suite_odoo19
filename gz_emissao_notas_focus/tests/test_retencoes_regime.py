# -*- coding: utf-8 -*-
"""Regime da DPS, retenções federais e IBS/CBS (02/10/2026).

Casos de aceitação com os números da FAT/2026/00003 da GPR: produto RT,
R$ 29.494,19, ISS 3% incluído no preço, PIS/COFINS/CSLL/IRRF retidos.
Rodam na cópia da produção, com os impostos REAIS da GPR — achados pelo
campo técnico que a migração 19.0.18.6.0 preenche."""
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_nfse_retencoes")
class TestRetencoesRegime(TransactionCase):

    def _imposto(self, empresa, tributo, **extra):
        dominio = [("company_id", "=", empresa), ("type_tax_use", "=", "sale"),
                   ("gz_nfse_tributo", "=", tributo)]
        dominio += [(k, "=", v) for k, v in extra.items()]
        return self.env["account.tax"].sudo().search(dominio, limit=1)

    def _fatura(self, empresa, valor, impostos):
        diario = self.env["account.journal"].sudo().search(
            [("type", "=", "sale"), ("company_id", "=", empresa)], limit=1)
        cliente = self.env["res.partner"].create({
            "name": "Cooperativa Teste", "is_company": True, "vat": "11.222.333/0001-81"})
        return self.env["account.move"].sudo().with_company(empresa).create({
            "move_type": "out_invoice", "partner_id": cliente.id, "journal_id": diario.id,
            "invoice_date": date(2026, 10, 2), "company_id": empresa,
            "invoice_line_ids": [(0, 0, {"name": "Administração de convênio", "quantity": 1,
                                         "price_unit": valor, "tax_ids": [(6, 0, impostos.ids)]})]})

    def _impostos_rt(self, empresa, retencoes=True):
        """O ISS da empresa e, no produto RT, as quatro retenções — como
        estão configurados na produção (o ISS em duas pernas desde
        02/10/2026: +100% a recolher, −100% dedução da receita)."""
        partes = [self._imposto(empresa, "iss")]
        if retencoes:
            partes += [self._imposto(empresa, t) for t in ("pis_ret", "cofins_ret", "csll_ret", "irrf_ret")]
        if not all(partes):
            self.skipTest("impostos da empresa %s não mapeados nesta base" % empresa)
        impostos = self.env["account.tax"]
        for p in partes:
            impostos |= p
        return impostos

    def _conferir(self, fatura, servico, iss, csll_soma, irrf, liquido):
        v = fatura._gz_valores_fiscais()
        self.assertEqual(v["valor_servico"], servico, "o serviço é o preço da linha")
        self.assertEqual(v["soma"]["iss"], iss, "o ISS uma vez só (só a perna positiva)")
        self.assertEqual(round(v["soma"]["pis_ret"] + v["soma"]["cofins_ret"] + v["soma"]["csll_ret"], 2),
                         csll_soma)
        self.assertEqual(v["soma"]["irrf_ret"], irrf)
        self.assertEqual(v["liquido"], liquido)
        self.assertAlmostEqual(v["liquido"], fatura.amount_total, places=2,
                               msg="o líquido da NFS-e é o total da fatura")
        fatura._gz_bloco_pis_cofins_retencoes()        # a trava não dispara
        return v

    def test_gpr_fat_00003(self):
        fatura = self._fatura(9, 29494.19, self._impostos_rt(9))
        v = self._conferir(fatura, 29494.19, 884.83, 1371.48, 442.41, 27680.30)
        self.assertEqual(v["base_ibs_cbs"], round(29494.19 - 884.83, 2), "base do IBS/CBS sem o ISS")
        bloco = fatura._gz_bloco_pis_cofins_retencoes()
        self.assertEqual(bloco["tipo_retencao_pis_cofins"], "3", "PIS, COFINS e CSLL retidos")
        self.assertEqual(bloco["valor_csll"], "1371.48", "vRetCSLL = PIS + COFINS + CSLL")
        self.assertEqual(bloco["valor_irrf"], "442.41")
        self.assertEqual(bloco["situacao_tributaria_pis_cofins"], "01")
        regime = fatura._gz_payload_regime()
        self.assertEqual(regime["codigo_opcao_simples_nacional"], "1", "não optante")
        self.assertEqual(regime["regime_especial_tributacao"], "0", "regEspTrib sempre presente")
        self.assertNotIn("regime_tributario_simples_nacional", regime)

    def test_icara_nfse_37(self):
        fatura = self._fatura(3, 73418.49, self._impostos_rt(3))
        self._conferir(fatura, 73418.49, 2202.55, 3413.95, 1101.28, 68903.26)

    def test_o_caso_do_erro_4536(self):
        """FAT/2026/00004: "serviço 4808.16 − retenções 278.96 = 4529.20, mas a
        fatura soma 4257.04" — o ISS entrava duas vezes no serviço."""
        fatura = self._fatura(3, 4536.00, self._impostos_rt(3))
        v = self._conferir(fatura, 4536.00, 136.08, 210.92, 68.04, 4257.04)
        self.assertEqual(v["retencoes_federais"], 278.96)

    def test_icara_nr_sem_retencao(self):
        fatura = self._fatura(3, 4536.00, self._impostos_rt(3, retencoes=False))
        v = self._conferir(fatura, 4536.00, 136.08, 0.0, 0.0, 4536.00)
        self.assertEqual(fatura._gz_bloco_pis_cofins_retencoes()["tipo_retencao_pis_cofins"], "0")
        self.assertEqual(v["retencoes_federais"], 0.0)

    def test_regressao_imposto_incluido_no_preco(self):
        """Com um imposto INCLUÍDO no preço, o serviço continua sendo o bruto
        digitado — e o imposto aparece uma vez."""
        incluido = self.env["account.tax"].sudo().create({
            "name": "ISS teste incluído 3%", "amount": 3.0, "amount_type": "percent",
            "type_tax_use": "sale", "company_id": 9, "price_include_override": "tax_included",
            "gz_nfse_tributo": "iss"})
        fatura = self._fatura(9, 103.00, incluido)
        v = fatura._gz_valores_fiscais()
        self.assertEqual(v["valor_servico"], 103.00, "o bruto, com o imposto incluído")
        self.assertEqual(v["soma"]["iss"], 3.00)

    def test_gpr_ibs_cbs_obrigatorio_aponta_o_que_falta(self):
        fatura = self._fatura(9, 1000.0, self._impostos_rt(9))
        self.assertTrue(fatura._gz_ibs_cbs_obrigatorio(), "regime normal desde 01/10/2026")
        perfil = fatura.l10n_br_fiscal_profile_id
        if not perfil.gz_classificacao_tributaria_id:
            texto = " ".join(fatura._gz_pendencias_ibs_cbs())
            self.assertIn("cClassTrib", texto)
            with self.assertRaisesRegex(UserError, "precisa de IBS/CBS"):
                raise UserError(fatura._gz_mensagem_ibs_cbs(fatura._gz_pendencias_ibs_cbs()))

    def test_retencao_sem_campo_tecnico_trava_a_emissao(self):
        impostos = self._impostos_rt(9)
        irrf = impostos.filtered(lambda t: t.gz_nfse_tributo == "irrf_ret")
        fatura = self._fatura(9, 29494.19, impostos)
        irrf.gz_nfse_tributo = False
        with self.assertRaisesRegex(UserError, "não fecha com a fatura"):
            fatura._gz_bloco_pis_cofins_retencoes()

    def test_for_simples_sem_retencao(self):
        fatura = self._fatura(1, 1000.0, self.env["account.tax"])
        self.assertEqual(fatura._gz_valores_fiscais()["valor_servico"], 1000.0)
        regime = fatura._gz_payload_regime()
        self.assertEqual(regime["codigo_opcao_simples_nacional"], "3")
        self.assertIn("regime_tributario_simples_nacional", regime)
        self.assertEqual(regime["regime_especial_tributacao"], "0")
        bloco = fatura._gz_bloco_pis_cofins_retencoes()
        self.assertEqual(bloco["tipo_retencao_pis_cofins"], "0")
        self.assertNotIn("valor_csll", bloco)
        self.assertNotIn("valor_irrf", bloco)
        self.assertFalse(fatura._gz_ibs_cbs_obrigatorio(), "Simples: só a partir de 2027")

    def test_regime_especial_nacional_e_migracao(self):
        campo = self.env["res.company"]._fields["l10n_br_regime_especial"]
        codigos = dict(campo._description_selection(self.env))
        self.assertEqual(codigos["0"], "Nenhum")
        self.assertIn("Notário", codigos["4"], "códigos do padrão NACIONAL")
        for empresa in self.env["res.company"].sudo().browse([3, 9]).exists():
            self.assertFalse(empresa.l10n_br_regime_apuracao_sn, "limpo fora do Simples")
            self.assertEqual(empresa.l10n_br_regime_especial, "0")

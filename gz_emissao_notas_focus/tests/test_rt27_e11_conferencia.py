# -*- coding: utf-8 -*-
"""RT27 E11 — conferência da fatura com o XML autorizado (T65–T72).

O XML é SINTÉTICO (a estrutura da NFS-e 14 com os valores de 2027 da nota técnica da GPR); a
autorização passa pelo caminho real (`_process_fiscal_authorized`) com o dublê do cliente Focus.
"""
from datetime import date
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import freeze_time, new_test_user, tagged

from .rt27_comum import Rt27Botao
from .test_nota_autorizada import ClienteFalso

XML = """<?xml version="1.0" encoding="utf-8"?>
<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse" versao="1.01">
  <infNFSe Id="NFS000">
    <nNFSe>101</nNFSe>
    <valores><vBC>28339.63</vBC><pAliqAplic>{paliq}</pAliqAplic><vISSQN>{iss}</vISSQN>
      <vLiq>27631.14</vLiq></valores>
    <IBSCBS>
      <valores><vBC>{vbc}</vBC></valores>
      <totCIBS>
        <vTotNF>{vtot}</vTotNF>
        <gIBS><vIBSTot>11.00</vIBSTot><gIBSUFTot><vIBSUF>{uf}</vIBSUF></gIBSUFTot>
          <gIBSMunTot><vIBSMun>{mun}</vIBSMun></gIBSMunTot></gIBS>
        <gCBS><vCBS>{cbs}</vCBS></gCBS>
      </totCIBS>
    </IBSCBS>
  </infNFSe>
</NFSe>"""


def xml_gpr(cbs="1143.56", uf="5.50", mun="5.50", iss="850.19", paliq="3.00", vbc="27489.44",
            vtot="28785.70"):
    return XML.format(cbs=cbs, uf=uf, mun=mun, iss=iss, paliq=paliq, vbc=vbc,
                      vtot=vtot).encode()


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e11")
class TestRt27Conferencia(Rt27Botao):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.perfil.description_template = "Serviços {competencia}"
        cls._ligar()

    def _autorizada(self, xml, data=date(2027, 1, 5), **extra):
        vals = {"gz_rt_total_contratado": 29494.19}
        vals.update(extra)
        fatura = self._fatura(valor=29494.19, data=data, **vals)
        fatura.action_post()
        fatura.write({"l10n_br_fiscal_state": "pending", "l10n_br_fiscal_ref": "ref-rt27"})
        fatura._process_fiscal_authorized(ClienteFalso(xml=xml), {
            "numero": "101", "codigo_verificacao": "X", "url": "https://x/1",
            "url_danfse": "https://x/1.pdf", "caminho_xml_nota_fiscal": "/xml/101.xml"})
        return fatura

    def _complementos(self, fatura):
        return self.env["account.move"].search([("ref", "ilike", fatura.name),
                                                ("move_type", "=", "entry")])

    @freeze_time("2027-01-05 13:00:00")
    def test_igual_ao_xml(self):
        fatura = self._autorizada(xml_gpr())
        self.assertEqual(fatura.l10n_br_fiscal_state, "authorized")
        self.assertIn("igual ao XML", fatura.gz_rt_conferencia)
        self.assertFalse(fatura.gz_rt_divergencia_xml)
        self.assertFalse(fatura.gz_rt_ajuste_move_id)
        self.assertTrue(fatura.gz_rt_xml_hash)

    # ── T65 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t65_complemento_no_diario_geral(self):
        fatura = self._autorizada(xml_gpr(cbs="1143.58"))
        ajuste = fatura.gz_rt_ajuste_move_id
        self.assertTrue(ajuste)
        self.assertEqual(ajuste.state, "posted")
        self.assertEqual(ajuste.journal_id.type, "general", "nunca o diário da fatura")
        self.assertFalse(ajuste.reversed_entry_id)
        cbs = ajuste.line_ids.filtered(lambda l: l.account_id == self.conta_17)
        self.assertEqual(round(cbs.credit, 2), 0.02, "mais CBS a recolher")
        receita = fatura.invoice_line_ids.account_id
        self.assertEqual(round(ajuste.line_ids.filtered(
            lambda l: l.account_id == receita).debit, 2), 0.02)
        self.assertEqual(ajuste.date, fatura.date)
        self.assertEqual(fatura.amount_residual, 28785.70, "o título fica intacto")
        seguinte = self._fatura(valor=29494.19, data=date(2027, 1, 5),
                                gz_rt_total_contratado=29494.19)
        seguinte.action_post()
        self.assertEqual(seguinte.sequence_number, fatura.sequence_number + 1,
                         "a FAT seguinte sem buraco")

    # ── T66 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t66_tres_conferencias_um_complemento(self):
        xml = xml_gpr(cbs="1143.58")
        fatura = self._autorizada(xml)
        fatura._process_fiscal_authorized(ClienteFalso(xml=xml), {
            "numero": "101", "caminho_xml_nota_fiscal": "/xml/101.xml"})   # consulta manual
        fatura._gz_rt_conferir_xml(xml)                                     # reprocesso
        fatura.action_gz_rt_reconferir_xml()                                # botão
        self.assertEqual(len(self._complementos(fatura)), 1)

    # ── T67 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t67_acima_do_teto_ou_iss_diferente(self):
        for xml in (xml_gpr(cbs="1143.66"), xml_gpr(iss="850.20"), xml_gpr(paliq="2.00")):
            fatura = self._autorizada(xml)
            self.assertTrue(fatura.gz_rt_divergencia_xml)
            self.assertIn("DIVERGÊNCIA", fatura.gz_rt_conferencia)
            self.assertFalse(fatura.gz_rt_ajuste_move_id, "nada lançado")
            self.assertTrue(fatura.activity_ids.filtered(
                lambda a: a.summary.startswith("Conferir CBS/IBS")))
            self.assertEqual(fatura.l10n_br_fiscal_state, "authorized")

    # ── T68 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t68_excecao_no_gancho_nao_derruba(self):
        with patch.object(type(self.env["account.move"]), "_gz_rt_conferir_xml",
                          side_effect=RuntimeError("boom")), self.assertLogs(
                "odoo.addons.gz_emissao_notas_focus.models.account_move_conferencia", "ERROR"):
            fatura = self._autorizada(xml_gpr(cbs="1143.58"))
        self.assertEqual(fatura.l10n_br_fiscal_state, "authorized")
        self.assertEqual(fatura.l10n_br_fiscal_number, "101")
        self.assertTrue(fatura.gz_rt_divergencia_xml)
        self.assertIn("falhou", fatura.gz_rt_conferencia)

    @freeze_time("2027-02-10 13:00:00")
    def test_t68_periodo_bloqueado(self):
        with freeze_time("2027-01-05 13:00:00"):
            fatura = self._fatura(valor=29494.19, data=date(2027, 1, 5),
                                  gz_rt_total_contratado=29494.19)
            fatura.action_post()
        self.empresa.sale_lock_date = date(2027, 1, 31)
        fatura.write({"l10n_br_fiscal_state": "pending", "l10n_br_fiscal_ref": "ref-rt27"})
        fatura._process_fiscal_authorized(ClienteFalso(xml=xml_gpr(cbs="1143.58")), {
            "numero": "101", "caminho_xml_nota_fiscal": "/xml/101.xml"})
        self.assertEqual(fatura.l10n_br_fiscal_state, "authorized")
        self.assertTrue(fatura.gz_rt_divergencia_xml)
        self.assertIn("bloqueado", fatura.gz_rt_conferencia)
        self.assertFalse(fatura.gz_rt_ajuste_move_id)

    # ── T69 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t69_regra_2026_e_simples_nada(self):
        dezembro = self._autorizada(xml_gpr(cbs="102.99"), taxable_supply_date=date(2026, 12, 31),
                                    gz_rt_total_contratado=0.0)
        self.assertEqual(dezembro.gz_rt_regime_aplicado, "2026")
        self.assertFalse(dezembro.gz_rt_conferencia)
        self.assertFalse(dezembro.gz_rt_divergencia_xml)
        self.empresa.l10n_br_tax_regime = "simples"
        simples = self._autorizada(xml_gpr(cbs="50.00"))
        self.assertFalse(simples.gz_rt_conferencia)
        self.assertFalse(simples.gz_rt_ajuste_move_id)

    # ── T70 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t70_cancelada_estorna_o_complemento(self):
        fatura = self._autorizada(xml_gpr(cbs="1143.58"))
        ajuste = fatura.gz_rt_ajuste_move_id
        fatura.write({"l10n_br_fiscal_state": "cancelled"})
        self.assertTrue(ajuste.reversal_move_ids, "complemento estornado")
        self.assertEqual(ajuste.reversal_move_ids.state, "posted")

    # ── T71 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t71_xml_alterado_ou_sem_grupo(self):
        fatura = self._autorizada(xml_gpr())
        fatura.l10n_br_fiscal_xml_id.raw = xml_gpr(cbs="1100.00")
        with self.assertRaises(UserError) as erro:
            fatura.action_gz_rt_reconferir_xml()
        self.assertIn("mudou", str(erro.exception))
        faturista = new_test_user(self.env, "faturista_rt27",
                                  groups="account.group_account_invoice,base.group_user",
                                  company_id=self.empresa.id)
        with self.assertRaises(UserError):
            fatura.with_user(faturista).action_gz_rt_reconferir_xml()

    # ── T72 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t72_tributo_a_tributo(self):
        fatura = self._autorizada(xml_gpr(cbs="1143.59", uf="5.47"))
        self.assertTrue(fatura.gz_rt_divergencia_xml, "+0,03 e −0,03 não se compensam")
        self.assertFalse(fatura.gz_rt_ajuste_move_id)

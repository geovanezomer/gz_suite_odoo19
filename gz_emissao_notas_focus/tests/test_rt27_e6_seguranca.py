# -*- coding: utf-8 -*-
"""RT27 E6 — segurança de base: leitor do XML autorizado e trava com nota enviada.

Vermelho contra 19.0.18.12.0: T32 (a competência e o preço mudavam com a nota em emissão ou
autorizada). T29–T31 testam o leitor novo (`nfse_xml`). O T28 (`_download`) está em
`test_rt27_e6_download.py`, no commit próprio do SEG-6.

O XML dos testes é SINTÉTICO: a estrutura e os valores da NFS-e 14 da GPR (04/11/2026), sem
assinatura, certificado nem dado pessoal.
"""
from decimal import Decimal

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from .rt27_comum import Rt27Comum

XML_NFSE14 = """<?xml version="1.0" encoding="utf-8"?>
<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse" versao="1.01">
  <infNFSe Id="NFS000">
    <nNFSe>14</nNFSe>
    <cStat>100</cStat>
    <valores>
      <vBC>29494.19</vBC>
      <pAliqAplic>3.00</pAliqAplic>
      <vISSQN>884.83</vISSQN>
      <vTotalRet>1813.89</vTotalRet>
      <vLiq>27680.30</vLiq>
    </valores>
    {ibscbs}
    <DPS versao="1.01">
      <infDPS Id="DPS000">
        <dCompet>2026-11-04</dCompet>
        <valores><vServPrest><vServ>29494.19</vServ></vServPrest></valores>
        <IBSCBS>
          <finNFSe>0</finNFSe><indFinal>0</indFinal><cIndOp>030101</cIndOp><indDest>0</indDest>
          <valores><trib><gIBSCBS><CST>200</CST><cClassTrib>200029</cClassTrib></gIBSCBS></trib></valores>
        </IBSCBS>
      </infDPS>
    </DPS>
  </infNFSe>
</NFSe>"""

IBSCBS = """<IBSCBS>
      <cLocalidadeIncid>4206108</cLocalidadeIncid>
      <valores>
        <vBC>28609.36</vBC>
        <uf><pIBSUF>0.10</pIBSUF><pRedAliqUF>60.00</pRedAliqUF><pAliqEfetUF>0.04</pAliqEfetUF></uf>
        <fed><pCBS>0.90</pCBS><pRedAliqCBS>60.00</pRedAliqCBS><pAliqEfetCBS>0.36</pAliqEfetCBS></fed>
      </valores>
      <totCIBS>
        <vTotNF>27680.30</vTotNF>
        <gIBS><vIBSTot>11.44</vIBSTot><gIBSUFTot><vIBSUF>11.44</vIBSUF></gIBSUFTot>
          <gIBSMunTot><vIBSMun>0.00</vIBSMun></gIBSMunTot></gIBS>
        <gCBS><vCBS>102.99</vCBS></gCBS>
      </totCIBS>
    </IBSCBS>"""


def _xml(ibscbs=IBSCBS):
    return XML_NFSE14.replace("{ibscbs}", ibscbs).encode("utf-8")


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e6")
class TestRt27LeitorXml(TransactionCase):
    """T29–T31 — `nfse_xml.ler_ibs_cbs`."""

    def _ler(self, conteudo):
        from odoo.addons.gz_emissao_notas_focus.models.nfse_xml import ler_ibs_cbs
        return ler_ibs_cbs(conteudo)

    def test_t29_nfse14_sintetica(self):
        self.assertEqual(self._ler(_xml()), {
            "vBC": Decimal("28609.36"), "vCBS": Decimal("102.99"),
            "vIBSUF": Decimal("11.44"), "vIBSMun": Decimal("0.00"),
            "vTotNF": Decimal("27680.30"), "vISSQN": Decimal("884.83"),
            "pAliqAplic": Decimal("3.00")})
        self.assertEqual(self._ler(_xml().decode())["vBC"], Decimal("28609.36"),
                         "a base do IBS/CBS, nunca a do ISS (29.494,19)")

    def test_t30_xml_hostil(self):
        xxe = (b'<?xml version="1.0"?><!DOCTYPE NFSe [<!ENTITY x SYSTEM "file:///etc/passwd">]>'
               + _xml().split(b"?>", 1)[1].replace(b"<nNFSe>14", b"<nNFSe>&x;"))
        risos = (b'<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaaaaaaaa">'
                 b'<!ENTITY b "&a;&a;&a;&a;&a;&a;&a;&a;&a;&a;"><!ENTITY c "&b;&b;&b;&b;&b;&b;">]>'
                 b'<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse">&c;</NFSe>')
        grande = _xml().replace(b"<nNFSe>14</nNFSe>",
                                b"<nNFSe>14</nNFSe><!--" + b"x" * (50 * 1024 * 1024) + b"-->")
        dois = _xml(IBSCBS + IBSCBS)
        malformado = _xml()[:-20]
        texto_ruim = _xml(IBSCBS.replace("102.99", "1e3"))
        for nome, conteudo in (("xxe", xxe), ("billion laughs", risos), ("50 MB", grande),
                               ("dois IBSCBS", dois), ("malformado", malformado),
                               ("número fora do leiaute", texto_ruim), ("vazio", b""),
                               ("None", None), ("outra raiz", b"<html><body/></html>")):
            with self.subTest(caso=nome):
                self.assertIsNone(self._ler(conteudo))

    def test_t31_sem_grupo_ibscbs(self):
        """Simples Nacional (ou nota sem a reforma): sem o grupo, nada a conferir."""
        self.assertIsNone(self._ler(_xml("")))


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e6")
class TestRt27TravaComNotaEnviada(Rt27Comum):
    """T32 — com a nota em emissão ou autorizada, a competência e o preço não mudam (SEG-7)."""

    def test_t32_competencia_e_preco_travados(self):
        fatura = self._fatura()
        fatura.action_post()
        for estado in ("pending", "authorized"):
            with self.subTest(estado=estado):
                fatura.sudo().l10n_br_fiscal_state = estado
                with self.assertRaisesRegex(UserError, "NFS-e"):
                    fatura.write({"taxable_supply_date": "2026-11-30"})
                linha = fatura.invoice_line_ids[:1]
                with self.assertRaisesRegex(UserError, "NFS-e"):
                    linha.with_context(check_move_validity=False).write({"price_unit": 1.0})
        self.assertEqual(fatura.taxable_supply_date.isoformat(), "2026-12-31")

    def test_t32_rascunho_e_nao_enviada_continuam_livres(self):
        fatura = self._fatura()
        fatura.write({"taxable_supply_date": "2026-11-15"})
        self.assertEqual(fatura.taxable_supply_date.isoformat(), "2026-11-30")
        fatura.invoice_line_ids[:1].write({"price_unit": 100.0})

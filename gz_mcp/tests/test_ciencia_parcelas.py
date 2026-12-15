# -*- coding: utf-8 -*-
"""A ciência é o que destrava as parcelas da nota.

**O que aconteceu.** Uma NF-e com quatro duplicatas — 4.105,58 +
4.104,00 × 3 — chegou ao wizard sem parcela nenhuma. O parser estava
certo: testado com o XML real, lê as quatro. O problema é que o XML
COMPLETO não existia.

A Receita libera só o RESUMO enquanto não há manifestação. O resumo
traz chave, emitente e valor; não traz o bloco <cobr>.

E a mensagem do wizard dizia "a nota não traz duplicatas" — descrevendo
o conteúdo do arquivo, não a realidade da nota. Quem lesse concluiria
que era à vista.
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_ciencia_parcelas")
class TestCienciaParcelas(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Nota = cls.env["gz.nfe.recebida"]
        cls.Tool = cls.env["ai.tool"]

    def _nota(self, manifestacao="pendente"):
        return self.Nota.create({
            "chave": "4226" + "3" * 40,
            "company_id": self.env.company.id,
            "emitente_cnpj": "15354701000368",
            "emitente_nome": "Casa do Encanador",
            "valor_total": 16417.58,
            "tipo_documento": "nfe",
            "manifestacao": manifestacao,
        })

    # ── Triagem ──────────────────────────────────────────────────────

    def test_sem_ciencia_a_triagem_manda_dar_ciencia(self):
        """**O passo que destrava tudo, dito primeiro.**

        Vem antes do cadastro do parceiro porque dar ciência é um clique
        em lote e cadastrar fornecedor é trabalho.
        """
        nota = self._nota(manifestacao="pendente")
        razoes, impeditivos = self.Tool._gz_avaliar_nota(nota, 5000.0)
        self.assertTrue(impeditivos)
        self.assertIn("ciência", impeditivos[0].lower())
        self.assertIn("parcelas", impeditivos[0].lower())

    def test_com_ciencia_a_triagem_segue_avaliando(self):
        """Depois da ciência, os outros critérios voltam a valer."""
        nota = self._nota(manifestacao="ciencia")
        razoes, impeditivos = self.Tool._gz_avaliar_nota(nota, 5000.0)
        if impeditivos:
            self.assertNotIn("Sem ciência", impeditivos[0])

    def test_nota_cancelada_vence_a_ciencia(self):
        """Nota cancelada não deve ser lançada, com ou sem ciência.

        A ordem importa: mandar dar ciência numa nota cancelada seria
        pedir uma ação inútil.
        """
        nota = self._nota(manifestacao="pendente")
        nota.aproveitavel = False
        razoes, impeditivos = self.Tool._gz_avaliar_nota(nota, 5000.0)
        self.assertIn("Receita Federal", impeditivos[0])

    # ── Parser (o que já funcionava) ─────────────────────────────────

    def test_parser_le_as_duplicatas(self):
        """Prova que o parser NÃO era o problema.

        Se este teste falhar um dia, aí sim é o parser — e a mensagem
        de ciência estaria escondendo o defeito real.
        """
        from odoo.addons.gz_mcp.models.nfe_parser import parse_nfe
        xml = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe">'
            '<NFe><infNFe Id="NFe4226082751639700012550030002135271849029">'
            '<ide><nNF>22892</nNF><serie>3</serie>'
            '<dhEmi>2026-08-28T10:51:29-03:00</dhEmi></ide>'
            '<emit><CNPJ>15354701000368</CNPJ><xNome>Casa</xNome></emit>'
            '<dest><CNPJ>29979661000192</CNPJ><xNome>Convsul</xNome></dest>'
            '<total><ICMSTot><vNF>16417.58</vNF></ICMSTot></total>'
            '<cobr>'
            '<dup><nDup>001</nDup><dVenc>2026-09-11</dVenc>'
            '<vDup>4105.58</vDup></dup>'
            '<dup><nDup>002</nDup><dVenc>2026-09-25</dVenc>'
            '<vDup>4104.00</vDup></dup>'
            '<dup><nDup>003</nDup><dVenc>2026-10-09</dVenc>'
            '<vDup>4104.00</vDup></dup>'
            '<dup><nDup>004</nDup><dVenc>2026-10-19</dVenc>'
            '<vDup>4104.00</vDup></dup>'
            '</cobr></infNFe></NFe></nfeProc>')
        resultado = parse_nfe(xml)
        duplicatas = resultado.get("duplicatas") or []
        self.assertEqual(len(duplicatas), 4)
        self.assertEqual(duplicatas[0]["vencimento"], "2026-09-11")
        self.assertEqual(duplicatas[0]["valor"], 4105.58)

    def test_duplicatas_vem_ordenadas_por_vencimento(self):
        """O cronograma precisa fazer sentido cronológico."""
        from odoo.addons.gz_mcp.models.nfe_parser import parse_nfe
        xml = (
            '<nfeProc xmlns="http://www.portalfiscal.inf.br/nfe">'
            '<NFe><infNFe Id="NFe1"><ide><nNF>1</nNF></ide>'
            '<emit><CNPJ>1</CNPJ></emit><dest><CNPJ>2</CNPJ></dest>'
            '<cobr>'
            '<dup><nDup>002</nDup><dVenc>2026-12-01</dVenc>'
            '<vDup>10</vDup></dup>'
            '<dup><nDup>001</nDup><dVenc>2026-01-01</dVenc>'
            '<vDup>10</vDup></dup>'
            '</cobr></infNFe></NFe></nfeProc>')
        duplicatas = parse_nfe(xml).get("duplicatas") or []
        self.assertEqual(duplicatas[0]["vencimento"], "2026-01-01")

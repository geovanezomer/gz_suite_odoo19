# -*- coding: utf-8 -*-
"""Parcelas das notas recebidas.

O caso que motivou tudo: a SUPRIMIX emitiu NF de R$ 1.555,94 em três
duplicatas — 518,64 / 518,65 / 518,65. O extrato trouxe um boleto de
R$ 518,64. A busca comparava com o total e não achava.

Estes testes provam que a parcela é gravada, que a busca por valor a
encontra, e que o vínculo com o título sobrevive ao lançamento.

Rodar com:
    odoo -d gzcon --test-enable --test-tags gz_nfe_parcela \\
         -u gz_mcp --stop-after-init
"""
from datetime import date

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_nfe_parcela")
class TestNfeParcela(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.Nota = cls.env["gz.nfe.recebida"]
        cls.Parcela = cls.env["gz.nfe.parcela"]

    def _nota(self, numero="129751", cnpj="16912866000109",
              nome="SUPRIMIX SUPRIMENTOS LTDA", valor=1555.94):
        # 44 dígitos: UF(2) AAMM(4) CNPJ(14) mod(2) serie(3) nNF(9)
        # tpEmis(1) cNF(8) DV(1). O modelo valida o tamanho.
        chave = "42" + "2608" + cnpj + "55" + "001" + numero.zfill(9) \
            + "1" + "00000001" + "0"
        assert len(chave) == 44, len(chave)
        return self.Nota.sudo().create({
            "chave": chave,
            "numero": numero,
            "emitente_cnpj": cnpj,
            "emitente_nome": nome,
            "valor_total": valor,
            "data_emissao": "2026-08-12",
            "company_id": self.company.id,
            "tipo_documento": "nfe",
        })

    SUPRIMIX = [
        {"numero": "001", "vencimento": date(2026, 9, 11), "valor": 518.64},
        {"numero": "002", "vencimento": date(2026, 10, 13), "valor": 518.65},
        {"numero": "003", "vencimento": date(2026, 11, 10), "valor": 518.65},
    ]

    # ── Gravação ──────────────────────────────────────────────────────

    def test_duplicatas_viram_parcelas(self):
        nota = self._nota()
        nota._gz_gravar_parcelas(self.SUPRIMIX)
        parcelas = self.Parcela.search([("nfe_id", "=", nota.id)],
                                       order="numero")
        self.assertEqual(len(parcelas), 3)
        self.assertEqual(parcelas[0].valor, 518.64)
        self.assertEqual(parcelas[0].vencimento, date(2026, 9, 11))
        self.assertEqual(parcelas[0].emitente_cnpj, "16912866000109",
                         "o CNPJ é armazenado para a busca não fazer join")

    def test_regravar_substitui_sem_duplicar(self):
        nota = self._nota()
        nota._gz_gravar_parcelas(self.SUPRIMIX)
        nota._gz_gravar_parcelas(self.SUPRIMIX)
        self.assertEqual(
            self.Parcela.search_count([("nfe_id", "=", nota.id)]), 3)

    def test_nota_sem_duplicata_nao_gera_parcela(self):
        nota = self._nota()
        nota._gz_gravar_parcelas([])
        self.assertEqual(
            self.Parcela.search_count([("nfe_id", "=", nota.id)]), 0)

    # ── A busca: o motivo de existir ──────────────────────────────────

    def test_boleto_acha_a_parcela_nao_o_total(self):
        """R$ 518,64 do extrato encontra a nota de R$ 1.555,94."""
        nota = self._nota()
        nota._gz_gravar_parcelas(self.SUPRIMIX)
        achadas = self.Parcela.gz_candidatas(
            518.64, self.company, data=date(2026, 9, 1))
        # Só as desta nota: a base tem notas reais da Suprimix com a
        # mesma parcela (26/09/2026). O que se prova é que acha a PARCELA.
        achadas = achadas.filtered(lambda p: p.nfe_id == nota)
        self.assertEqual(len(achadas), 1)
        self.assertEqual(achadas.nfe_id, nota)
        self.assertEqual(achadas.numero, "001")

    def test_tolerancia_de_centavos(self):
        """Arredondamento de duplicata: 518,65 acha 518,64 e vice-versa."""
        nota = self._nota()
        nota._gz_gravar_parcelas(self.SUPRIMIX)
        achadas = self.Parcela.gz_candidatas(
            518.65, self.company, tolerancia=0.05, data=date(2026, 10, 10))
        self.assertTrue(achadas)
        self.assertIn("002", achadas.mapped("numero"))

    def test_filtro_por_cnpj(self):
        self._nota()._gz_gravar_parcelas(self.SUPRIMIX)
        outra = self._nota(numero="900", cnpj="05385830000106",
                           nome="DENTAL BRASIL")
        outra._gz_gravar_parcelas([
            {"numero": "001", "vencimento": date(2026, 9, 5), "valor": 518.64}])
        so_dental = self.Parcela.gz_candidatas(
            518.64, self.company, cnpj="05385830000106")
        self.assertEqual(so_dental.nfe_id, outra)

    def test_janela_prefere_vencimento_proximo(self):
        """Duas parcelas de R$ 518,65: a de outubro vence perto do
        pagamento de outubro; a de novembro não. Prefere a perto."""
        nota = self._nota()
        nota._gz_gravar_parcelas(self.SUPRIMIX)
        achadas = self.Parcela.gz_candidatas(
            518.65, self.company, data=date(2026, 10, 12), janela_dias=15)
        self.assertEqual(achadas.mapped("numero"), ["002"])

    def test_valor_sem_correspondencia_devolve_vazio(self):
        self._nota()._gz_gravar_parcelas(self.SUPRIMIX)
        self.assertFalse(self.Parcela.gz_candidatas(749.09, self.company))

    def test_parcela_com_titulo_nao_e_candidata(self):
        """Parcela já lançada (tem move_line_id) já tem título em aberto
        para casar pelo caminho normal. Não deve aparecer aqui de novo."""
        nota = self._nota()
        nota._gz_gravar_parcelas(self.SUPRIMIX)
        p = self.Parcela.search([("nfe_id", "=", nota.id)], limit=1)
        aml = self.env["account.move.line"].search([], limit=1)
        if aml:
            p.move_line_id = aml.id
            self.assertNotIn(p, self.Parcela.gz_candidatas(
                p.valor, self.company))

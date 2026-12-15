# -*- coding: utf-8 -*-
"""Conferência da NF do PJ com a produção da clínica (integrador da onda 2).

Pedido da B1: a conferência da nota do prestador (`gz_rh_clts_pjs`,
`_compute_gz_nota_status` e `_gz_auto_conferir_se_exato`) comparava a NF
só com `valor_total` — o bruto do RH. Com a ponte, a produção da clínica
entra como acréscimo "Produção da clínica" e faz parte do que a nota cobra:
quem recebe pela produção tinha toda nota CERTA marcada como divergente e
nunca era conferido sozinho. As duas passam a comparar com
`_gz_total_apuravel()` (o mesmo número que o "Apurar" exige), e os
acréscimos entram no `depends` do status.

Rodar: --test-tags gz_up_int2
"""
from datetime import date

from odoo.tests import TransactionCase, tagged

COMP = date(2026, 9, 1)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_int2")
class TestNotaDoPjComProducao(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = "America/Sao_Paulo"
        # A nota casa com o parceiro pelo CNPJ do emitente
        # (`gz.nfe.recebida._compute_partner_id`).
        cls.pj = cls.env["res.partner"].create({
            "name": "Clínica Médica PJ (INT2)", "is_company": True,
            "vat": "11.222.333/0001-81"})
        cls.prof = cls.env["hr.employee"].create({
            "name": "Dra. Produção PJ (INT2)",
            "company_id": cls.empresa.id,
            "is_profissional_saude": True,
            "gz_modelo_repasse": "fixo",
            "gz_origem_quantidade": "clinica",
            "gz_pj_partner_id": cls.pj.id,
        })

    def _linha_liberada(self, valor):
        return self.env["gz.clinica.repasse.linha"].sudo().create({
            "company_id": self.empresa.id,
            "profissional_id": self.prof.id,
            "competencia": COMP,
            "data_execucao": COMP,
            "quantidade": 1.0,
            "valor_repasse": valor,
            "estado": "liberado",
            "currency_id": self.empresa.currency_id.id,
        })

    def _nota(self, valor):
        return self.env["gz.nfe.recebida"].sudo().create({
            "chave": "INT2PJPRODUCAO".ljust(44, "0"),
            "company_id": self.empresa.id,
            "partner_id": self.pj.id,
            "emitente_cnpj": "11222333000181",
            "tipo_documento": "nfse",
            "situacao": "autorizada",
            "data_emissao": date(2026, 9, 10),
            "valor_total": valor,
        })

    def test_nota_igual_a_producao_converge_e_confere_sozinha(self):
        if "gz.nfe.recebida" not in self.env:
            self.skipTest("gz_mcp ausente (sem notas recebidas)")
        self._linha_liberada(45.0)
        self._nota(45.0)
        repasse = self.env["gz.repasse"].create({
            "employee_id": self.prof.id, "competencia": COMP,
            "company_id": self.empresa.id})
        self.assertEqual(repasse.partner_id, self.pj)
        self.assertEqual(repasse.gz_nota_status, "recebida")
        self.assertEqual(repasse.gz_valor_status, "divergente",
                         "Sem a produção, a nota de R$ 45 cobra a mais")

        repasse.action_gz_trazer_producao()
        # O acréscimo da produção está no `depends`: o status refaz sozinho.
        repasse.invalidate_recordset()
        self.assertEqual(repasse.valor_total, 0.0)
        self.assertEqual(repasse.gz_nfe_diferenca, 0.0)
        self.assertEqual(repasse.gz_valor_status, "convergente")

        repasse.action_apurar()
        self.assertEqual(repasse.state, "conferido",
                         "Bateu ao centavo com o apurado (produção): "
                         "conferido sozinho")

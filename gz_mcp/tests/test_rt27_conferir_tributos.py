# -*- coding: utf-8 -*-
"""RT27 E3 (F2, T14) — `nota_conferir_tributos` usa a base do dono.

Vermelho contra a1636226: a ferramenta recalculava com o `price_subtotal` (o serviço BRUTO com o
ISS em duas pernas: 29.494,19 na FAT/00005 da GPR) e não devolvia a base por nota. Agora chama
`account.move._gz_valores_fiscais()` (28.609,36 = serviço − ISS) e `_gz_ibs_cbs_previsto()`.
"""
from datetime import date

from odoo.tests import tagged

from odoo.addons.gz_emissao_notas_focus.tests.rt27_comum import Rt27Comum


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e3")
class TestRt27ConferirTributos(Rt27Comum):

    def test_t14_base_da_fat_00005(self):
        fatura = self._fatura(data=date(2026, 11, 4))
        fatura.action_post()
        tool = self.env["ai.tool"].search([("name", "=", "nota_conferir_tributos")], limit=1)
        r = tool._gz_nota_conferir_tributos({"move_id": fatura.id})
        self.assertTrue(r["sucesso"])
        nota = r["notas"][0]
        self.assertEqual(nota["base_ibs_cbs"], 28609.36, "serviço − ISS, nunca o bruto")
        self.assertEqual(nota["competencia"], "2026-11-30")
        self.assertEqual(nota["cbs_previsto"], 102.99, "o vCBS da NFS-e 14")
        self.assertEqual(nota["ibs_previsto"], 11.44, "o vIBSUF da NFS-e 14")

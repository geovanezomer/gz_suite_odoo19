# -*- coding: utf-8 -*-
"""Integração da onda 5 (O5B × relatório de inclusão): a família que mudou de cooperativa vai à
cooperativa NOVA no relatório de inclusão. Falhava antes: o relatório lia só adesão e inclusão, e a
troca não grava adesão (de propósito — não reabre prazos)."""
from odoo.tests import tagged

from odoo.addons.gz_clinica.tests.test_o5b_troca_convenio import _Troca


@tagged("post_install", "-at_install", "gz_o5_relatorio")
class TestRelatorioDeInclusaoComTroca(_Troca):

    def test_familia_que_chegou_por_troca_aparece_na_cooperativa_nova(self):
        titular, deps = self._familia(dependentes=1)
        self._trocar(titular)
        unidade = self.env.company
        hoje = unidade._gz_hoje()
        linhas = self.env["gz.recepcao.relatorio"]._gz_linhas(
            unidade, self.coop_b, hoje, hoje, tipo="inclusao", com_qr=False)
        nomes = [linha["titular"] for linha in linhas]
        self.assertTrue(linhas, "a cooperativa nova recebe a família")
        linha = linhas[-1]
        self.assertEqual(linha["tipo"], "Troca de cooperativa")
        self.assertNotEqual(linha["dependentes"], "—", "o dependente vai junto: %s" % nomes)

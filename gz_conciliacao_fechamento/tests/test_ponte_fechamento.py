# -*- coding: utf-8 -*-
"""CONC12: the Complete queue in the month-end checklist, blocking only with the policy on."""
from unittest.mock import patch

from odoo.tests import tagged

from odoo.addons.gz_conciliacao.services import versoes

from odoo.addons.gz_conciliacao.tests.test_conc12 import Conc12Common


@tagged('post_install', '-at_install')
class TestPonteFechamento(Conc12Common):

    def _item(self, competencia):
        competencia.invalidate_recordset()
        return next(v for v in competencia._gz_verificacoes()
                    if v['codigo'] == 'conciliacao_completar')

    def test_item_no_checklist_e_politica(self):
        A = self.empresas['A']
        linha = self.criar_linha(valor=-40.0, texto='DIVERSOS', data='2026-09-10')
        self.lancar(linha, self.conta_sem)
        competencia = self.env['gz.fechamento.mes'].create(
            {'company_id': A.id, 'ano': 2026, 'mes': '9'})
        item = self._item(competencia)
        self.assertEqual(item['quantidade'], 1)
        self.assertFalse(item['bloqueante'], "informative while the policy is off")
        A.sudo().gzc_completar_para_fechar = True
        item = self._item(competencia)
        self.assertTrue(item['bloqueante'])
        competencia._compute_resumo()
        self.assertGreaterEqual(competencia.pendencias_bloqueantes, 1)
        # Completing the line clears the item.
        self.api().completar_lote([linha.id], 'k-f1', product_id=False,
                                  partner_id=self.fornecedor.id)
        produto = self.env['product.product'].sudo().with_company(A).create(
            {'name': '[DIV] Misc', 'property_account_expense_id': self.conta_sem.id})
        self.api().completar_lote([linha.id], 'k-f2', product_id=produto.id)
        self.assertEqual(self._item(competencia)['quantidade'], 0)

    def test_falha_na_checagem_bloqueia_com_a_politica(self):
        """Owner's decision 15/12: FAIL-CLOSED — a failing check blocks when the policy is on."""
        A = self.empresas['A']
        competencia = self.env['gz.fechamento.mes'].create(
            {'company_id': A.id, 'ano': 2026, 'mes': '9'})
        with patch.object(versoes, 'verificacao_fechamento', side_effect=RuntimeError('x')):
            item = self._item(competencia)
            self.assertFalse(item['bloqueante'], "policy off: informative")
            A.sudo().gzc_completar_para_fechar = True
            item = self._item(competencia)
            self.assertTrue(item['bloqueante'])
            self.assertTrue(item['quantidade'])
            self.assertIn('could not be checked', item['detalhe'])
            competencia._compute_resumo()
            self.assertGreaterEqual(competencia.pendencias_bloqueantes, 1)

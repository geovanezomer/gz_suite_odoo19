# -*- coding: utf-8 -*-
"""B2 (0811r): o que falta para emitir nota mora aqui, no módulo da nota.

A verificação era do gz_mcp (gateway). Agora o gz_emissao_notas_focus contribui o seu pedaço no
ponto `res.company._gz_pendencias()` do gz_base, e a tela "O que falta configurar" e a ferramenta
MCP leem a mesma lista.
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_pendencias")
class TestPendenciasFiscais(TransactionCase):

    def _itens(self, empresa):
        return {i["chave"]: i for i in empresa._gz_pendencias_lista()}

    def test_sem_token_da_focus_impede_e_aponta_a_empresa(self):
        empresa = self.env.company
        empresa.sudo().l10n_br_fiscal_api_token = False
        item = self._itens(empresa).get("fiscal.focus_token")
        self.assertTrue(item, "a falta do token tem de aparecer")
        self.assertEqual(item["gravidade"], "impede")
        self.assertEqual(item["acao"], "base.action_res_company_form")

    def test_com_token_e_aviso_registrado_nada_da_focus(self):
        empresa = self.env.company
        empresa.sudo().write({"l10n_br_fiscal_api_token": "tk", "l10n_br_focus_gatilho_id": "1",
                              "l10n_br_inscricao_municipal": "123"})
        itens = self._itens(empresa)
        self.assertNotIn("fiscal.focus_token", itens)
        self.assertNotIn("fiscal.focus_aviso", itens)
        self.assertNotIn("fiscal.inscricao_municipal", itens)

    def test_empresa_sem_cnpj_impede(self):
        nova = self.env["res.company"].create({"name": "Sem CNPJ (B2)"})
        item = self._itens(nova).get("empresa.cnpj")
        self.assertTrue(item)
        self.assertEqual(item["gravidade"], "impede")

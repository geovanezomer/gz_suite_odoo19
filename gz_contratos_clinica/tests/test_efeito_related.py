# -*- coding: utf-8 -*-
"""Regressão (auditoria de 28/09/2026): todo contrato assinado com efeito
ficava "efeito falhou" — a seleção do campo related `efeito` é uma função
no Odoo 19, e a mensagem de sucesso a lia como lista."""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestEfeitoRelated(TransactionCase):

    def test_efeito_termina_executado_e_nao_falhou(self):
        contrato = self.env["gz.contrato"].sudo().search(
            [("estado", "=", "assinado"), ("efeito", "not in", (False, "nenhum"))], limit=1)
        if not contrato:
            self.skipTest("sem contrato assinado com efeito nesta base")
        contrato.with_context(gz_contrato_interno=True).write(
            {"efeito_estado": "pendente", "efeito_mensagem": False})
        contrato._gz_aplicar_efeito()
        self.assertEqual(contrato.efeito_estado, "executado", contrato.efeito_mensagem)

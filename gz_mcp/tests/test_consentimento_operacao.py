# -*- coding: utf-8 -*-
"""Consentimento por operação — 22/09/2026. Falha contra o desenho herdado.

Rodar: --test-tags gz_consentimento
"""
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_consentimento")
class TestConsentimentoOperacao(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consent = cls.env["ai.consent"]
        cls.Tool = cls.env["ai.tool"]
        cls.usuario = cls.env.user
        cls.duas_fases = cls.Tool.search([("name", "=", "move_rascunho")],
                                         limit=1)
        cls.uma_fase = cls.Tool.search([("name", "=", "move_lancar")],
                                       limit=1)

    def setUp(self):
        super().setUp()
        if not (self.duas_fases and self.uma_fase):
            self.skipTest("Ferramentas move_rascunho/move_lancar ausentes.")
        # Começa sem pedidos destas ferramentas (só nesta transação): a
        # base tem pedidos REAIS, e "o mais recente" não era o que o teste
        # acabou de criar (26/09/2026).
        self.Consent.sudo().search([
            ("tool_id", "in", (self.duas_fases | self.uma_fase).ids)]).unlink()

    def _exigir(self, tool, args):
        return self.Consent.gz_exigir(tool, self.usuario, args)

    def _recusado(self, tool, args):
        """Recusa SEM desfazer o pedido criado (26/09/2026).

        `assertRaises` do Odoo volta a um savepoint quando a exceção
        acontece, e isso apagava o pedido que `gz_exigir` acabou de criar
        — na produção o gateway captura a recusa e o pedido fica."""
        try:
            self._exigir(tool, args)
        except UserError:
            return True
        self.fail("deveria exigir aprovação")

    def _pedido(self, tool):
        # Só pedidos COM impressão (os do nosso mecanismo): a base mostrou
        # registros sem impressão, criados em outra camada (26/09/2026).
        return self.Consent.search([("tool_id", "=", tool.id),
                                    ("user_id", "=", self.usuario.id),
                                    ("fingerprint", "!=", False)],
                                   order="id desc", limit=1)

    def test_planejar_nao_pede_aprovacao(self):
        """Antes: o plano, que não grava, já exigia consentimento."""
        antes = self.Consent.search_count([])
        self._exigir(self.duas_fases, {"move_ids": [1], "motivo": "x" * 12})
        self.assertEqual(self.Consent.search_count([]), antes)

    def test_aplicar_uma_aprovacao_por_plano(self):
        self._recusado(self.duas_fases, {"token": "T1"})
        pedido = self._pedido(self.duas_fases)
        self.assertEqual(pedido.fingerprint, "plano:T1")
        pedido.state = "granted"
        self._exigir(self.duas_fases, {"token": "T1"})   # passa
        self.assertEqual(pedido.state, "used")
        self._recusado(self.duas_fases, {"token": "T2"})              # outro plano

    def test_aprovacao_nao_serve_para_outros_argumentos(self):
        """Antes: aprovar o lançamento A liberava executar o B."""
        a, b = {"move_id": 101}, {"move_id": 202}
        self._recusado(self.uma_fase, a)
        self._pedido(self.uma_fase).state = "granted"
        self._recusado(self.uma_fase, b)
        self._exigir(self.uma_fase, a)                  # o aprovado passa

    def test_negativa_nao_bloqueia_para_sempre(self):
        """Antes: um 'negado' bloqueava a ferramenta para o usuário."""
        with self.assertRaises(UserError):
            self._exigir(self.uma_fase, {"move_id": 303})
        self._pedido(self.uma_fase).state = "denied"
        antes = self.Consent.search_count([])
        with self.assertRaisesRegex(UserError, "aprovação"):
            self._exigir(self.uma_fase, {"move_id": 404})
        self.assertEqual(self.Consent.search_count([]), antes + 1)

    def test_mesma_chamada_em_outra_ordem_e_a_mesma_operacao(self):
        self._recusado(self.uma_fase, {"move_id": 5, "company_id": 3})
        self._pedido(self.uma_fase).state = "granted"
        self._exigir(self.uma_fase, {"company_id": 3, "move_id": 5})

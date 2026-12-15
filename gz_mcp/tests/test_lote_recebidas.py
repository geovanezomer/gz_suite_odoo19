# -*- coding: utf-8 -*-
"""Ações em lote e sincronização multiempresa.

Duas falhas que só aparecem em volume e com várias empresas — que é
exatamente o caso da Convsul: 177 notas na caixa de entrada e cinco
CNPJs.
"""
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_lote_recebidas")
class TestLoteRecebidas(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Nota = cls.env["gz.nfe.recebida"]

    def _nota(self, sufixo, company=None):
        return self.Nota.create({
            "chave": "35260000000000000000000000000000000000%02d" % sufixo,
            "company_id": (company or self.env.company).id,
            "emitente_cnpj": "80727977000144",
            "emitente_nome": "Fornecedor %s" % sufixo,
            "valor_total": 100.0 + sufixo,
            "tipo_documento": "nfse",
        })

    # ── Lote ─────────────────────────────────────────────────────────

    def test_uma_falha_nao_derruba_as_demais(self):
        """**Savepoint por nota.**

        Sem isolamento, a 50ª nota com problema desfaria as 49 já
        lançadas e o operador recomeçaria sem saber onde parou.
        """
        notas = self._nota(1) | self._nota(2) | self._nota(3)
        chamadas = []

        def falso_lancar(self):
            chamadas.append(self.id)
            if len(chamadas) == 2:
                raise UserError("erro simulado na segunda")
            return True

        with patch.object(type(notas), "action_lancar", falso_lancar):
            resultado = notas.action_lancar_selecionadas()

        self.assertEqual(len(chamadas), 3,
                         "as três precisam ser TENTADAS")
        msg = resultado["params"]["message"]
        self.assertIn("2", msg)  # 2 lançadas
        self.assertIn("erro simulado", msg)

    def test_lote_relata_o_motivo_de_cada_falha(self):
        """Relatório sem motivo obriga a repetir uma a uma."""
        nota = self._nota(4)
        with patch.object(type(nota), "action_lancar",
                          side_effect=UserError("fornecedor sem cadastro")):
            resultado = nota.action_lancar_selecionadas()
        self.assertIn("fornecedor sem cadastro",
                      resultado["params"]["message"])
        self.assertTrue(resultado["params"]["sticky"],
                        "erro precisa ficar na tela até alguém ler")

    def test_lote_pula_o_que_ja_esta_lancado(self):
        """Reclicar não deve tentar de novo o que já entrou."""
        nota = self._nota(5)
        fatura = self.env["account.move"].create({
            "move_type": "in_invoice",
            "partner_id": self.env["res.partner"].create(
                {"name": "Forn Teste"}).id,
        })
        nota.move_id = fatura.id
        chamadas = []
        with patch.object(type(nota), "action_lancar",
                          lambda s: chamadas.append(s.id)):
            nota.action_lancar_selecionadas()
        self.assertEqual(chamadas, [], "não deveria tentar de novo")

    # ── Sincronização multiempresa ───────────────────────────────────

    def test_sincroniza_todas_as_empresas_do_seletor(self):
        """**O defeito:** `env.company` traz UMA, e não dizia qual."""
        empresas = self.env.companies
        vistas = []

        def falso_sync(self, company=None, paginas=5):
            vistas.append(company.id)
            return {"criadas": 1, "atualizadas": 0}

        with patch.object(type(self.Nota), "sincronizar", falso_sync):
            r = self.Nota.gz_sincronizar_empresas()

        self.assertEqual(sorted(vistas), sorted(empresas.ids))
        self.assertEqual(r["criadas"], len(empresas))

    def test_empresa_sem_token_nao_derruba_o_lote(self):
        """Na implantação é normal ter empresa ainda sem configurar."""
        def falso_sync(self, company=None, paginas=5):
            if company.id == self.env.companies[0].id:
                raise UserError("sem token")
            return {"criadas": 2, "atualizadas": 0}

        with patch.object(type(self.Nota), "sincronizar", falso_sync):
            r = self.Nota.gz_sincronizar_empresas()

        self.assertTrue(r["erros"], "a falha precisa ser RELATADA")
        if len(self.env.companies) > 1:
            self.assertTrue(r["sincronizadas"],
                            "as demais precisam ter rodado")

    def test_incompletas_sao_relatadas(self):
        """Parar no teto de páginas em silêncio deixa histórico faltando."""
        def falso_sync(self, company=None, paginas=5):
            return {"criadas": 100, "atualizadas": 0,
                    "parou_no_teto_de_paginas": True}

        with patch.object(type(self.Nota), "sincronizar", falso_sync):
            r = self.Nota.gz_sincronizar_empresas()
        self.assertTrue(r["incompletas"])

# -*- coding: utf-8 -*-
"""Quarentena zero (dono, 24/11/2026 19:09): "não podemos colocar ninguém em quarentena".

Falhava antes (main 64d70ca): o plano novo nascia com 180 dias e os planos de produção continuavam com 180.
"""
import importlib.util
import os

from odoo.tests import tagged

from .comum import GzClinicaTestCase

MIGRACAO = os.path.join(os.path.dirname(__file__), "..", "migrations", "19.0.85.7.0",
                        "post-quarentena_zero.py")


@tagged("post_install", "-at_install", "gz_o2_quarentena")
class TestQuarentenaZero(GzClinicaTestCase):

    def _plano(self, **vals):
        convenio = self.env["res.partner"].create({
            "name": "Cooperativa quarentena zero", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        return self.env["gz.clinica.plano.comercial"].create(dict({
            "name": "Plano quarentena zero", "convenio_id": convenio.id,
            "vigencia_inicio": "2020-01-01"}, **vals))

    def test_plano_novo_nasce_sem_quarentena(self):
        self.assertEqual(self._plano().quarentena_reinclusao_dias, 0)

    def test_migracao_zera_o_plano_que_tinha_180_dias(self):
        plano = self._plano(quarentena_reinclusao_dias=180)
        self.env.flush_all()
        spec = importlib.util.spec_from_file_location("post_quarentena_zero", MIGRACAO)
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        modulo.migrate(self.env.cr, "19.0.85.6.0")
        modulo.migrate(self.env.cr, "19.0.85.6.0")          # idempotente
        plano.invalidate_recordset()
        self.assertEqual(plano.quarentena_reinclusao_dias, 0)

    def test_quem_configurar_dias_continua_podendo(self):
        """O campo segue configurável: a escolha é do dono, por plano (Nova versão)."""
        self.assertEqual(self._plano(quarentena_reinclusao_dias=30).quarentena_reinclusao_dias, 30)


@tagged("post_install", "-at_install", "gz_o2_quarentena")
class TestCheckinD3NasCincoUnidades(GzClinicaTestCase):
    """D3: a migração liga a trava do check-in em todas as unidades. Falhava antes: não existia."""

    def test_migracao_liga_a_trava_em_todas_as_unidades(self):
        self.env["res.company"].search([]).write({"gz_checkin_bloqueia_sem_beneficio": False})
        self.env.flush_all()
        caminho = os.path.join(os.path.dirname(__file__), "..", "migrations", "19.0.85.7.0",
                               "post-checkin_d3.py")
        spec = importlib.util.spec_from_file_location("post_checkin_d3", caminho)
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        modulo.migrate(self.env.cr, "19.0.85.6.0")
        self.env["res.company"].invalidate_model(["gz_checkin_bloqueia_sem_beneficio"])
        self.assertTrue(all(self.env["res.company"].search([]).mapped(
            "gz_checkin_bloqueia_sem_beneficio")))

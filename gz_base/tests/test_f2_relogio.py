# -*- coding: utf-8 -*-
"""Obra ARQ, F2 (15/12/2026): o relógio ÚNICO dos testes (`gz_base/tests/relogio.py`).

* `relogio(dia, hora, env, empresa)` fixa o dia DA UNIDADE numa hora dada — o caso da borda das
  23h30 (D8 do desenho do motor), em que o dia UTC já é amanhã. Vermelho na 19.0.2.6.0: o módulo
  `gz_base.tests.relogio` não existia (cada teste montava o instante UTC à mão, com `freeze_time`,
  ou trocava `res.company._gz_hoje`, que não alcança quem chama `gz_base.hoje.hoje`).
* `inicio_do_relogio` (o relógio da classe, F5.1): o teste veio do `gz_clinica`
  (`test_s_e_base_testes.py`), com as mesmas asserções, junto com a regra.

Rodar: --test-tags gz_f2_relogio
"""
import time as time_mod
from datetime import date, time

from odoo import fields
from odoo.tests import TransactionCase, freeze_time, tagged

from odoo.addons.gz_base.hoje import agora as agora_da_unidade, hoje as hoje_da_unidade
from odoo.addons.gz_base.tests.relogio import RelogioDaUnidade, inicio_do_relogio, instante, relogio


@tagged("post_install", "-at_install", "gz_base", "gz_f2_relogio")
class TestRelogioUnico(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.brasilia = cls.env["res.company"].create({"name": "Unidade do relógio (F2)"})
        cls.brasilia.partner_id.tz = "America/Sao_Paulo"
        cls.manaus = cls.env["res.company"].create({"name": "Unidade de Manaus (F2)"})
        cls.manaus.partner_id.tz = "America/Manaus"

    def test_dia_da_unidade_as_23h30(self):
        """23h30 de 14/06 em Brasília: o dia UTC já é 15/06; o da unidade, 14/06."""
        with relogio(date(2026, 6, 14), time(23, 30), env=self.env, empresa=self.brasilia):
            self.assertEqual(hoje_da_unidade(self.env, self.brasilia), date(2026, 6, 14))
            self.assertEqual(agora_da_unidade(self.env, self.brasilia).time(), time(23, 30))
            self.assertEqual(fields.Date.today(), date(2026, 6, 15), "o dia UTC já é amanhã")
            # o caminho do gz_clinica (`res.company._gz_hoje`) também vê o dia fixado, se existir
            if hasattr(type(self.brasilia), "_gz_hoje"):
                self.assertEqual(self.brasilia._gz_hoje(), date(2026, 6, 14))

    def test_fuso_e_o_da_unidade(self):
        """O mesmo `relogio` respeita o fuso de cada unidade (Manaus é UTC-4)."""
        with relogio(date(2026, 6, 14), time(23, 30), env=self.env, empresa=self.manaus):
            self.assertEqual(fields.Datetime.now(), fields.Datetime.to_datetime(
                "2026-06-15 03:30:00"))
            self.assertEqual(hoje_da_unidade(self.env, self.manaus), date(2026, 6, 14))
            self.assertEqual(hoje_da_unidade(self.env, self.brasilia), date(2026, 6, 15))

    def test_sem_env_vale_o_fuso_padrao_e_serve_de_decorador(self):
        self.assertEqual(instante(date(2026, 6, 14), time(23, 30)),
                         fields.Datetime.to_datetime("2026-06-15 02:30:00"))

        @relogio(date(2026, 1, 7), time(9, 0))
        def dentro():
            return hoje_da_unidade(self.env, self.brasilia)
        self.assertEqual(dentro(), date(2026, 1, 7))

    def test_sem_dia_e_hoje_da_unidade_na_hora_pedida(self):
        dia = hoje_da_unidade(self.env, self.brasilia)
        with relogio(hora=time(23, 59), env=self.env, empresa=self.brasilia):
            self.assertEqual(hoje_da_unidade(self.env, self.brasilia), dia)
            self.assertEqual(agora_da_unidade(self.env, self.brasilia).hour, 23)

    def test_tick_anda(self):
        with relogio(date(2026, 6, 14), env=self.env, empresa=self.brasilia, tick=True):
            antes = fields.Datetime.now()       # (o `now` do Odoo corta os microssegundos)
            time_mod.sleep(1.1)
            self.assertGreater(fields.Datetime.now(), antes)

    # ── a regra do relógio da classe (veio do gz_clinica, `test_s_e_base_testes.py`) ──
    def test_inicio_do_relogio_a_qualquer_hora(self):
        """A regra, com a hora fixada (o caso das 23h30 de Brasília sem depender do relógio)."""
        casos = {
            # agora UTC              -> início UTC        (hora de Brasília)
            "2026-11-28 13:00:00": "2026-11-28 13:00:00",  # 10h: o próprio agora
            "2026-11-28 06:00:00": "2026-11-28 06:00:00",  # 3h da madrugada: o próprio agora
            "2026-11-28 23:20:00": "2026-11-28 23:20:00",  # 20h20: ainda o agora
            "2026-11-28 23:45:00": "2026-11-29 03:01:00",  # 20h45: pula para 00:01 de amanhã
            "2026-11-29 02:30:00": "2026-11-29 03:01:00",  # 23h30: pula para 00:01 de amanhã
            "2026-12-31 02:59:00": "2026-12-31 03:01:00",  # 23h59 de 30/12
        }
        for agora, esperado in casos.items():
            with self.subTest(agora=agora):
                inicio = inicio_do_relogio(fields.Datetime.to_datetime(agora))
                self.assertEqual(inicio, fields.Datetime.to_datetime(esperado))
                with freeze_time(inicio):
                    self.assertEqual(fields.Date.today(), hoje_da_unidade(self.env),
                                     "às %s UTC os dois dias diferem" % agora)
        # e o defeito que a regra corrige: às 23h30 de Brasília, sem ela, os dias diferem
        with freeze_time("2026-11-29 02:30:00"):
            self.assertNotEqual(fields.Date.today(), hoje_da_unidade(self.env))


@tagged("post_install", "-at_install", "gz_base", "gz_f2_relogio")
class TestRelogioDaClasse(RelogioDaUnidade, TransactionCase):
    """O mixin, agora no `gz_base`: o "hoje" UTC do teste é o da unidade a qualquer hora."""

    def test_hoje_do_teste_e_o_da_unidade(self):
        self.assertEqual(fields.Date.today(), hoje_da_unidade(self.env))
        self.assertTrue(getattr(type(self).freeze_time, "gz_da_base", False))

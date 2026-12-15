# -*- coding: utf-8 -*-
"""Obra 2811, frente E (F5.1 e F5.2): o que a base `GzClinicaTestCase` garante às subclasses.

* O relógio: o "hoje" do teste (`fields.Date.today()`) é o "hoje" do código (`gz_base.hoje`), a
  qualquer hora em que a suíte rode. Vermelho no código antigo rodando entre 21h e 24h de Brasília
  (`faketime`): o dia UTC já era amanhã.
* O modo do WhatsApp: "normal", sem depender do valor gravado no banco de teste. Vermelho no código
  antigo sobre o banco-modelo (cópia da produção, com "restrito").
* O profissional: criado pelo teste, nunca um funcionário que já estava no banco. Vermelho no código
  antigo, que devolvia o primeiro profissional do banco.

Rodar: --test-tags gz_s_e
"""
import time

from odoo import fields
from odoo.tests import freeze_time, tagged

from odoo.addons.gz_base.hoje import hoje as hoje_da_unidade

from .comum import GzClinicaTestCase

try:
    from .comum import HORA_DA_VIRADA, inicio_do_relogio
except ImportError:     # a base anterior à obra 2811 (só na prova do vermelho)
    HORA_DA_VIRADA = inicio_do_relogio = None


@tagged("post_install", "-at_install", "gz_s_e", "gz_clinica")
class TestSeBaseDosTestes(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # o profissional que "já estava no banco" (o antigo `search` o devolveria)
        cls.do_banco = cls.env["hr.employee"].create({
            "name": "Profissional que já estava no banco", "is_profissional_saude": True})

    def test_hoje_do_teste_e_o_hoje_da_unidade(self):
        self.assertEqual(fields.Date.today(), hoje_da_unidade(self.env),
                         "o dia UTC e o dia da unidade diferem: o relógio da base não valeu")
        self.assertEqual(fields.Date.context_today(self.env["res.partner"]),
                         hoje_da_unidade(self.env))
        self.assertEqual(self.env.company._gz_hoje(), fields.Date.today())
        # o relógio do teste fica fora da janela em que os dois dias diferem
        local = fields.Datetime.context_timestamp(
            self.env["res.partner"].with_context(tz="America/Sao_Paulo"), fields.Datetime.now())
        self.assertLess(local.time(), HORA_DA_VIRADA, local)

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

    def test_relogio_anda(self):
        """`tick=True`: o que mede intervalo (código que expira) continua valendo."""
        antes = fields.Datetime.now()
        time.sleep(1.1)
        self.assertGreater(fields.Datetime.now(), antes)

    def test_freeze_time_do_teste_manda(self):
        """O `freeze_time` próprio do teste empilha por cima do da base (o caso das 23h30)."""
        with freeze_time("2026-11-28 02:30:00"):     # 23h30 de 27/11 em Brasília
            self.assertEqual(fields.Date.today(), fields.Date.to_date("2026-11-28"))
            self.assertEqual(hoje_da_unidade(self.env), fields.Date.to_date("2026-11-27"))
        self.assertEqual(fields.Date.today(), hoje_da_unidade(self.env))

    def test_modo_envio_normal_sem_depender_do_banco(self):
        self.assertEqual(
            self.env["ir.config_parameter"].sudo().get_param("gz_whatsapp.modo_envio"), "normal")

    def test_profissional_criado_pelo_teste(self):
        prof = self._gz_profissional()
        self.assertNotEqual(prof, self.do_banco, "devolveu um profissional que já estava no banco")
        self.assertEqual(prof.name, "Profissional de Teste")
        self.assertTrue(prof.is_profissional_saude)
        self.assertEqual(self._gz_profissional(), prof, "um por classe")


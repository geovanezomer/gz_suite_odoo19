# -*- coding: utf-8 -*-
"""Pacote 0811p, grupo A2 — FIX-3 (segredo por RPC) e FIX-6 (feriado no fuso).

FIX-3: `gz.rh.config.gz_get` era público e lia QUALQUER `ir.config_parameter`
em `sudo` — `database.secret` (assina tokens e links) e a senha do Secullum
por RPC, para todo usuário interno.

FIX-6: o feriado (`resource.calendar.leaves`) é gravado em UTC; 07/09 em
Brasília = 07/09 03:00 → 08/09 02:59:59 UTC. O ponto comparava esse intervalo
com o dia "ingênuo" (00:00–23:59:59 sem fuso), e o dia 08/09 saía como
feriado: previsto zero e extra a 100%.

Rodar: --test-tags gz_rh_a2
"""
from datetime import date, datetime

from odoo.exceptions import AccessError
from odoo.service.model import get_public_method
from odoo.tests import tagged

from .test_rh import GzRhTestCase

FUSO = "America/Sao_Paulo"


@tagged("post_install", "-at_install", "gz_rh_a2")
class TestConfigRhPrivada(GzRhTestCase):

    def test_gz_get_e_gz_ligado_nao_sao_rpc(self):
        Cfg = self.env["gz.rh.config"]
        for metodo in ("gz_get", "gz_ligado"):
            with self.subTest(metodo=metodo), self.assertRaises(AccessError):
                get_public_method(Cfg, metodo)

    def test_gz_get_so_le_chave_do_rh(self):
        Param = self.env["ir.config_parameter"].sudo()
        Param.set_param("teste_a2.segredo", "nao-sai")
        Cfg = self.env["gz.rh.config"]
        self.assertIsNone(Cfg.gz_get("database.secret"))
        self.assertIsNone(Cfg.gz_get("teste_a2.segredo"))
        self.assertFalse(Cfg.gz_ligado("teste_a2.segredo"))
        # As chaves do RH continuam (padrão e valor configurado).
        Param.set_param("gz_rh.aso_validade_dias", "200")
        self.assertEqual(Cfg.gz_get("gz_rh.aso_validade_dias"), 200)
        Param.set_param("gz_rh.chave_nova_qualquer", "True")
        self.assertTrue(Cfg.gz_ligado("gz_rh.chave_nova_qualquer"))


@tagged("post_install", "-at_install", "gz_rh_a2")
class TestFeriadoNoFuso(GzRhTestCase):

    FERIADO = date(2026, 9, 7)      # segunda
    SEGUINTE = date(2026, 9, 8)     # terça
    COMUM = date(2026, 9, 15)       # terça sem feriado

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.func_clt.tz = FUSO
        # Como o Odoo grava "07/09 dia inteiro" digitado em Brasília.
        cls.env["resource.calendar.leaves"].create({
            "name": "Independência (teste A2)",
            "calendar_id": False,
            "resource_id": False,
            "company_id": cls.company.id,
            "date_from": datetime(2026, 9, 7, 3, 0, 0),
            "date_to": datetime(2026, 9, 8, 2, 59, 59),
        })

    def _dia(self, data, batidas=(8.0, 12.0, 13.0, 17.0)):
        d = self.env["gz.ponto.dia"].create({
            "employee_id": self.func_clt.id, "data": data})
        for h in batidas:
            self.env["gz.ponto.batida"].create({
                "employee_id": self.func_clt.id,
                "data": data, "hora": h, "dia_id": d.id})
        d.invalidate_recordset()
        return d

    def test_dia_seguinte_ao_feriado_tem_jornada_cheia(self):
        comum = self._dia(self.COMUM)
        if not comum.horas_previstas:
            self.skipTest("Calendário da base sem jornada na terça.")
        seguinte = self._dia(self.SEGUINTE)
        self.assertEqual(seguinte.horas_previstas, comum.horas_previstas)
        self.assertFalse(seguinte.is_folga_feriado,
                         "A terça depois do feriado não é extra a 100%.")
        self.assertEqual(seguinte.situacao, comum.situacao)

    def test_o_proprio_feriado_continua_feriado(self):
        feriado = self._dia(self.FERIADO)
        self.assertEqual(feriado.horas_previstas, 0.0)
        self.assertTrue(feriado.is_folga_feriado)
        self.assertEqual(feriado.situacao, "extra")

    def test_recalculo_so_das_apuracoes_abertas(self):
        """A correção de dado (migração) recalcula o dia aberto e não toca o
        de fechamento FECHADO — número que já foi para a folha não muda."""
        comum = self._dia(self.COMUM)
        if not comum.horas_previstas:
            self.skipTest("Calendário da base sem jornada na terça.")
        aberto = self._dia(self.SEGUINTE)
        outro = self.env["hr.employee"].create({
            "name": "CLT fechado (A2)", "company_id": self.company.id,
            "resource_calendar_id": self.calendario.id, "tz": FUSO})
        fechado_dia = self.env["gz.ponto.dia"].create(
            {"employee_id": outro.id, "data": self.SEGUINTE})
        fech = self._criar_fechamento(outro, date(2026, 9, 1))
        fechado_dia.fechamento_id = fech.id
        self.env.flush_all()
        # O valor errado que o código antigo gravou.
        self.env.cr.execute(
            "UPDATE gz_ponto_dia SET horas_previstas = 0, "
            "is_folga_feriado = TRUE WHERE id IN %s",
            (tuple((aberto | fechado_dia).ids),))
        self.env.cr.execute(
            "UPDATE gz_ponto_fechamento SET state = 'fechado' WHERE id = %s",
            (fech.id,))
        self.env.invalidate_all()

        self.env["gz.ponto.dia"]._gz_recalcular_feriados_abertos()
        self.env.invalidate_all()

        self.assertEqual(aberto.horas_previstas, comum.horas_previstas)
        self.assertFalse(aberto.is_folga_feriado)
        self.assertEqual(fechado_dia.horas_previstas, 0.0,
                         "Fechamento fechado não pode mudar.")
        self.assertTrue(fechado_dia.is_folga_feriado)

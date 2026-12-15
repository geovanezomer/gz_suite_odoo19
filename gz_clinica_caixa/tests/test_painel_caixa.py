# -*- coding: utf-8 -*-
"""Cartão "Caixa do dia" no painel da clínica (tarefa R1).

Vermelho 5 da tarefa (decisão §4.3): a recepção recebe o cartão do caixa
(na onda 1 o gancho do caixa estava vazio).

Rodar: --test-tags gz_up_r1
"""
from datetime import date

from freezegun import freeze_time

from odoo.fields import Command
from odoo.tests import TransactionCase, tagged

FUSO = "America/Sao_Paulo"
HOJE = date(2026, 10, 14)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_r1")
class TestPainelCaixa(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Ind = cls.env["gz.clinica.indicadores"]
        cls.Dia = cls.env["gz.caixa.dia"]
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = FUSO
        cls.recepcao = cls._usuario("r1_caixa_recepcao", "group_recepcao")
        cls.gestor = cls._usuario("r1_caixa_gestor", "group_gestor")

    @classmethod
    def _usuario(cls, login, grupo):
        return cls.env["res.users"].create({
            "name": "R1 %s" % login, "login": login, "tz": FUSO,
            "company_id": cls.empresa.id,
            "company_ids": [Command.set(cls.empresa.ids)],
            "group_ids": [Command.set([
                cls.env.ref("base.group_user").id,
                cls.env.ref("gz_clinica.%s" % grupo).id])],
        })

    def _cartao(self, usuario, perfil):
        resposta = self.Ind.with_user(usuario).with_context(
            allowed_company_ids=self.empresa.ids).gz_painel(perfil)
        return {c["codigo"]: c for c in resposta["cartoes"]}.get("caixa_hoje")

    def _dia(self, data, estado="aberto", **extra):
        return self.Dia.create(dict({
            "company_id": self.empresa.id, "data": data, "estado": estado,
        }, **extra))

    @freeze_time("2026-10-14 15:00:00")
    def test_recepcao_recebe_o_cartao_do_caixa(self):
        """Vermelho 5. Sem caixa aberto hoje: o cartão aparece, sem cor."""
        cartao = self._cartao(self.recepcao, "recepcao")
        self.assertTrue(cartao, "a recepção não recebeu o cartão do caixa")
        self.assertEqual(cartao["perfil"], "recepcao")
        self.assertTrue(cartao["formula"])
        self.assertIn("não aberto", cartao["valor_texto"])
        self.assertIsNone(cartao["semaforo"])
        self.assertEqual(cartao["acao"]["tag"], "gz_caixa_recepcao")

    @freeze_time("2026-10-14 15:00:00")
    def test_fechado_sem_diferenca_e_verde_com_diferenca_amarelo(self):
        dia = self._dia(HOJE, "fechado", fechamento_diferenca=0.0)
        cartao = self._cartao(self.recepcao, "recepcao")
        self.assertIn("1 fechado", cartao["valor_texto"])
        self.assertEqual(cartao["semaforo"], "verde")
        dia.write({"fechamento_diferenca": -12.5})
        cartao = self._cartao(self.recepcao, "recepcao")
        self.assertEqual(cartao["valor"], 12.5)
        self.assertIn("12,50", cartao["valor_texto"])
        self.assertEqual(cartao["semaforo"], "amarelo")

    @freeze_time("2026-10-14 15:00:00")
    def test_caixa_de_ontem_aberto_fica_vermelho(self):
        self._dia(date(2026, 10, 13), "aberto")
        cartao = self._cartao(self.recepcao, "recepcao")
        self.assertIn("1 aberto", cartao["valor_texto"])
        self.assertIn("dia anterior", cartao["valor_texto"])
        self.assertEqual(cartao["semaforo"], "vermelho")

    def test_caixa_so_na_aba_da_recepcao(self):
        self.assertIsNone(self._cartao(self.gestor, "gestao"))

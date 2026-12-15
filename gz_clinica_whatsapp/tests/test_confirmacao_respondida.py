# -*- coding: utf-8 -*-
"""A1 (levantamento de 11/11/2026): a fila não pergunta de novo a quem já respondeu.

Em produção a régua "Confirmação H-2 (botões)" está ATIVA e mandava "Confirma sua presença?" a
toda consulta agendada — também a quem já confirmou (pelo portal, pelo telefone, pela véspera) e
a quem avisou que não vem. E o "Lembrete D-1" ia a quem avisou que não vem.

* régua AGENDADA ao paciente + `desmarcou` → não sai ("Paciente avisou que não vem");
* régua com botões (pede confirmação) + `confirmada` → não sai ("Presença já confirmada");
* o lembrete SEM botões a quem confirmou continua saindo (lembrar não é perguntar);
* a régua do profissional não muda.

Vermelhos contra `0020f21`: a fila só olhava o estado da consulta (cancelada/falta).
"""
from datetime import datetime, timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged

from .test_regua_correcoes import PROVEDOR, _provedor_falso, _ReguaT6Comum


@tagged("post_install", "-at_install", "gz_clinica_whatsapp")
class TestConfirmacaoRespondida(_ReguaT6Comum, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._preparar_regua()
        cls.profissional.work_phone = "48933330000"

    def setUp(self):
        super().setUp()
        self.Msg.search([("state", "=", "queued")]).write({"state": "cancelled"})
        comum = {"company_id": self.empresa.id, "trigger_mode": "agendado",
                 "anchor_field": "data_hora", "offset_value": -2, "offset_unit": "hours",
                 "send_window_start": 0.0, "send_window_end": 24.0, "requires_opt_in": False,
                 "body": "Confirma sua presença?"}
        self.com_botoes = self.Rule.create(dict(comum, name="H-2 (A1)", use_buttons=True))
        self.lembrete = self.Rule.create(dict(comum, name="D-1 (A1)", body="Lembrete."))
        self.do_profissional = self.Rule.create(dict(
            comum, name="Profissional (A1)", recipient_type="profissional"))
        self.consulta = self._nova_consulta(data_hora=datetime(2030, 3, 15, 13, 0))
        self.Msg.search([("consulta_id", "=", self.consulta.id)]).unlink()

    def _fila(self, regra, telefone=None):
        return self.Msg.create({
            "rule_id": regra.id, "consulta_id": self.consulta.id,
            "partner_id": self.paciente.id, "phone": telefone or self.paciente.phone,
            "body": regra.body, "state": "queued",
            "scheduled_at": fields.Datetime.now() - timedelta(hours=1)})

    def _despachar(self):
        provedor = _provedor_falso()
        with patch(PROVEDOR, return_value=provedor):
            self.Msg._cron_dispatch()
        return provedor

    def test_quem_confirmou_nao_recebe_outra_pergunta(self):
        self.consulta.gz_marcar_confirmacao("confirmada", "portal")
        pergunta, lembrete = self._fila(self.com_botoes), self._fila(self.lembrete)
        self._despachar()
        self.assertEqual(pergunta.state, "skipped")
        self.assertEqual(pergunta.skip_reason, "Presença já confirmada")
        self.assertEqual(lembrete.state, "sent", "lembrar quem confirmou continua valendo")
        self.assertEqual(self.consulta.gz_confirmada, "confirmada")

    def test_quem_avisou_que_nao_vem_nao_recebe_lembrete_nem_pergunta(self):
        self.consulta.gz_marcar_confirmacao("desmarcou", "whatsapp")
        pergunta, lembrete = self._fila(self.com_botoes), self._fila(self.lembrete)
        ao_profissional = self._fila(self.do_profissional, telefone="5548933330000")
        self._despachar()
        for msg in (pergunta, lembrete):
            self.assertEqual(msg.state, "skipped")
            self.assertEqual(msg.skip_reason, "Paciente avisou que não vem")
        self.assertEqual(ao_profissional.state, "sent", "a régua do profissional não muda")

    def test_sem_resposta_a_pergunta_sai_e_fica_aguardando(self):
        pergunta = self._fila(self.com_botoes)
        self._despachar()
        self.assertEqual(pergunta.state, "sent")
        self.assertEqual(self.consulta.gz_confirmada, "aguardando")

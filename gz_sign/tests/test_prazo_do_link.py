# -*- coding: utf-8 -*-
"""Fuso horário no prazo do link de assinatura.

`to_datetime` de um `Date` dá meia-noite UTC. "Válido até 30/08"
virava 29/08 21:00 em Brasília: o signatário perdia o último dia inteiro,
que é justamente quando quem deixa para o fim tenta assinar.

O mesmo defeito de raiz aparece na chave do lock da agenda, e está
coberto em `gz_clinica/tests/test_fuso_e_auditoria.py`: data gravada em
UTC tratada como se fosse local.
"""
from datetime import date, datetime

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_fuso_horario")
class TestPrazoDoLink(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.env.user.tz = "America/Sao_Paulo"
        cls.pedido = cls.env["gz.sign.request"].create({
            "documento": b"JVBERi0xLjQK",
            "documento_nome": "termo.pdf",
            "validade": date(2026, 8, 30),
            "signatario_ids": [(0, 0, {"nome": "Maria",
                                       "email": "m@example.com"})],
        })

    def test_link_vale_o_dia_inteiro_da_validade(self):
        """A regressão exata: 30/08 às 20h ainda é dentro do prazo."""
        self.pedido.action_enviar()
        signatario = self.pedido.signatario_ids[0]

        # 30/08 20:00 em Brasília = 30/08 23:00 UTC. Com o defeito, o
        # `token_expira` era 30/08 00:00 UTC e isto já estava vencido.
        self.assertGreater(
            signatario.token_expira, datetime(2026, 8, 30, 23, 0),
            "O link expirava antes do fim do dia da validade — o "
            "signatário perdia o último dia por causa do fuso.")

    def test_link_expira_depois_do_dia_da_validade(self):
        """A guarda não pode virar validade eterna."""
        self.pedido.action_enviar()
        signatario = self.pedido.signatario_ids[0]
        self.assertLess(
            signatario.token_expira, datetime(2026, 8, 31, 12, 0),
            "Passado o dia seguinte, o link não vale mais.")

    def test_sem_validade_o_link_nao_expira(self):
        pedido = self.env["gz.sign.request"].create({
            "documento": b"JVBERi0xLjQK",
            "signatario_ids": [(0, 0, {"nome": "Sem prazo",
                                       "email": "s@example.com"})],
        })
        pedido.action_enviar()
        self.assertFalse(pedido.signatario_ids[0].token_expira)



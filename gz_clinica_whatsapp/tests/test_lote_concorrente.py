# -*- coding: utf-8 -*-
"""Lotes de WhatsApp não esperam um pelo outro (26/09/2026).

A trava do teto só é liberada no fim da transação, e o lote envia tudo
dentro dela. Esperando, o segundo lote (campanha x clínica) somava a
espera ao próprio envio, estourava o tempo da rotina, o Odoo desfazia a
transação e o próximo ciclo reenviava: mensagem DUPLICADA ao paciente.

A disputa entre processos não se reproduz na bateria (as conexões do
teste compartilham a sessão do banco); aqui fica o contrato."""
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_wa_lote")
class TestLoteConcorrente(TransactionCase):

    def test_trava_livre_lote_segue_e_e_reentrante(self):
        limitador = self.env["wl.rate.limiter"]
        self.assertFalse(limitador.lote_em_andamento(source="teste"))
        # Quem já tem a trava continua podendo reservar.
        self.assertIsNotNone(
            limitador.consume_budget(1, source="teste", esperar=False))

    def test_despacho_da_clinica_pula_o_ciclo_se_outro_lote_envia(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_clinica_wa.enabled", "True")
        Msg = self.env["gz.clinica.whatsapp.message"]
        with patch.object(type(self.env["wl.rate.limiter"]), "consume_budget",
                          return_value=None) as reserva:
            self.assertEqual(Msg.sudo()._cron_dispatch(), "ocupado")
            self.assertTrue(reserva.called)
            self.assertFalse(reserva.call_args.kwargs.get("esperar", True))

    def test_botao_rodar_agora_avisa_que_esta_ocupado(self):
        with patch.object(type(self.env["gz.clinica.whatsapp.message"]),
                          "_cron_dispatch", return_value="ocupado"):
            acao = self.env["res.config.settings"].create(
                {}).action_run_dispatch_now()
        self.assertEqual(acao["params"]["type"], "warning")

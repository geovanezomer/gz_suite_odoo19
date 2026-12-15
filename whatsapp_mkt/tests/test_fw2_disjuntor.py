# -*- coding: utf-8 -*-
"""FW2 (22/10/2026): o código de validação não trava quando a Evolution cai.

Decisão do dono: o WhatsApp do código com espera curta (≤ 5 s) e um DISJUNTOR — falha de conexão,
tempo esgotado ou instância desconectada → "WhatsApp indisponível" por N minutos (parâmetro,
padrão 5), sem novas tentativas nesse intervalo; nenhuma exceção da Evolution chega à pessoa. Contra
a base (entrega-2210a): o código esperava os 15 s de sempre, toda tentativa ia ao provedor e não
havia o status "indisponivel".
"""
import calendar
import types
from datetime import timedelta
from unittest.mock import MagicMock, patch

import requests

from odoo import fields
from odoo.tests import TransactionCase, tagged

# Só o que já existia antes da FW2 no import do arquivo (o vermelho roda contra a base).
from odoo.addons.whatsapp_mkt.models import wl_provider
from odoo.addons.whatsapp_mkt.models.wl_provider import send_text_safe

PROVEDOR = "odoo.addons.whatsapp_mkt.models.wl_provider.get_provider"
TEMPO_ESGOTADO = requests.exceptions.ReadTimeout(
    "HTTPConnectionPool(host='evolution', port=8080): Read timed out. (read timeout=3)")


class _Base(TransactionCase):

    def setUp(self):
        super().setUp()
        self.ICP = self.env["ir.config_parameter"].sudo()
        self.ICP.set_param("gz_whatsapp.modo_envio", "normal")
        self.ICP.set_param("wl.test_mode", "False")
        self.ICP.set_param("wl.max_per_hour", "0")
        self.ICP.set_param("wl.evolution_url", "http://evolution.invalid")
        self.ICP.set_param("wl.evolution_key", "chave")
        self.ICP.set_param("wl.evolution_instance", "convsul")
        self.provedor = MagicMock()
        self.provedor.send_text.return_value = {"provider_message_id": "x"}
        trava = patch(PROVEDOR, return_value=self.provedor)
        self.fabrica = trava.start()
        self.addCleanup(trava.stop)

    def _codigo(self, fone="48999990011"):
        return send_text_safe(self.env, fone, "*123456* é o seu código", source="teste_codigo",
                              finalidade="processo", codigo=True)


@tagged("post_install", "-at_install", "whatsapp_mkt", "gz_up_fw2")
class TestFw2Disjuntor(_Base):

    def test_codigo_espera_no_maximo_5_segundos(self):
        self._codigo()
        argumentos = self.fabrica.call_args.kwargs
        self.assertIn("timeout", argumentos, "o código passa a espera curta ao provedor")
        conectar, responder = argumentos["timeout"]
        self.assertLessEqual(conectar + responder, 5)
        # o provedor de verdade usa a espera que recebeu
        evolution = wl_provider.EvolutionProvider(self.env, timeout=(2, 3))
        with patch.object(wl_provider.requests, "post") as post:
            post.return_value = MagicMock(status_code=201, content=b"{}", json=lambda: {})
            evolution.send_text("5548999990011", "oi")
        self.assertEqual(post.call_args.kwargs["timeout"], (2, 3))

    def test_tempo_esgotado_abre_o_disjuntor_e_a_segunda_nao_tenta(self):
        self.provedor.send_text.side_effect = TEMPO_ESGOTADO
        primeira = self._codigo()
        self.assertEqual(primeira["status"], "failed")
        self.assertEqual(self.provedor.send_text.call_count, 1)
        Log = self.env["wl.send.log"].sudo()
        registros = Log.search_count([("source", "=", "teste_codigo")])
        segunda = self._codigo("48999990022")
        self.assertEqual((segunda["status"], segunda.get("indisponivel")), ("failed", True))
        self.assertEqual(self.provedor.send_text.call_count, 1, "sem nova tentativa no intervalo")
        # nada do teto foi gasto pela que nem tentou
        self.assertEqual(Log.search_count([("source", "=", "teste_codigo")]), registros)

    def test_passado_o_intervalo_tenta_de_novo_e_fecha(self):
        self.ICP.set_param("gz_whatsapp.disjuntor_minutos", "5")
        self.provedor.send_text.side_effect = TEMPO_ESGOTADO
        self._codigo()
        self.assertTrue(self._codigo().get("indisponivel"))
        agora = wl_provider.time.time()
        depois = types.SimpleNamespace(time=lambda: agora + 5 * 60 + 1)
        self.provedor.send_text.side_effect = None
        with patch.object(wl_provider, "time", depois):
            self.assertEqual(self._codigo()["status"], "sent")
            self.assertEqual(self._codigo()["status"], "sent")
        self.assertEqual(self.provedor.send_text.call_count, 3)

    def test_parametro_de_minutos(self):
        from odoo.addons.whatsapp_mkt.models.wl_provider import disjuntor_minutos
        self.assertEqual(disjuntor_minutos(self.env), 5)
        self.ICP.set_param("gz_whatsapp.disjuntor_minutos", "12")
        self.assertEqual(disjuntor_minutos(self.env), 12)
        self.ICP.set_param("gz_whatsapp.disjuntor_minutos", "abc")
        self.assertEqual(disjuntor_minutos(self.env), 5)
        self.ICP.set_param("gz_whatsapp.disjuntor_minutos", "0")
        self.assertEqual(disjuntor_minutos(self.env), 1)
        campo = self.env["res.config.settings"]._fields["gz_whatsapp_disjuntor_minutos"]
        self.assertEqual(campo.config_parameter, "gz_whatsapp.disjuntor_minutos")

    def test_instancia_desconectada_abre_uma_vez_e_depois_sonda(self):
        self.env["wl.conexao"]._wl_conexao_registrar(True, "ok", origem="webhook")
        self.env["wl.conexao"]._wl_conexao_registrar(False, "caiu", origem="webhook")
        self.assertTrue(self._codigo().get("indisponivel"))
        self.provedor.send_text.assert_not_called()
        agora = wl_provider.time.time()
        depois = types.SimpleNamespace(time=lambda: agora + 5 * 60 + 1)
        with patch.object(wl_provider, "time", depois):
            # o mesmo aviso não abre de novo: a tentativa sonda o provedor, e deu certo
            self.assertEqual(self._codigo()["status"], "sent")
            self.assertEqual(self._codigo()["status"], "sent")

    def test_aviso_antigo_de_desconexao_nao_bloqueia_depois_de_um_envio_bom(self):
        self.assertEqual(self._codigo()["status"], "sent")          # o processo viu o envio sair
        Conexao = self.env["wl.conexao"]
        Conexao._wl_conexao_registrar(False, "caiu", origem="webhook")
        ICP = self.ICP
        antigo = fields.Datetime.now() - timedelta(hours=2)
        ICP.set_param("wl.conexao_desde", fields.Datetime.to_string(antigo))
        self.assertLess(calendar.timegm(antigo.timetuple()), wl_provider.time.time())
        self.assertEqual(self._codigo()["status"], "sent")

    def test_falha_que_nao_e_de_conexao_nao_abre(self):
        self.provedor.send_text.side_effect = wl_provider.WlProviderError(
            'Evolution API recusou o envio (400): {"message": [{"jid": "x", "exists": false}]}')
        self.assertEqual(self._codigo()["status"], "failed")
        self.assertEqual(self._codigo()["status"], "failed")
        self.assertEqual(self.provedor.send_text.call_count, 2)

    def test_o_disjuntor_e_so_do_codigo(self):
        """Envio que não é código (campanha, aviso) não lê nem abre o disjuntor."""
        self.provedor.send_text.side_effect = TEMPO_ESGOTADO
        self.assertEqual(send_text_safe(self.env, "48999990033", "aviso", source="teste_aviso")
                         ["status"], "failed")
        self.provedor.send_text.side_effect = None
        self.assertEqual(self._codigo()["status"], "sent")
        self.assertIsNone(self.fabrica.call_args_list[0].kwargs.get("timeout"),
                          "o aviso usa a espera de sempre")

    def test_nenhuma_excecao_chega_a_quem_chama(self):
        self.provedor.send_text.side_effect = requests.exceptions.ConnectionError("Max retries "
                                                                                  "exceeded")
        resultado = self._codigo()
        self.assertEqual(resultado["status"], "failed")
        self.assertTrue(self._codigo().get("indisponivel"))

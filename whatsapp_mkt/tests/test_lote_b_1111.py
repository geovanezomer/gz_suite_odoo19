# -*- coding: utf-8 -*-
"""Pacote 0811n, grupo B (avaliação de 11/11/2026).

* **ENG-09** — o webhook da Meta aceitava qualquer POST sem App Secret configurado (a docstring
  dizia "mesma decisão do Evolution", e o Evolution já recusava): registrava opt-out de qualquer
  número. Agora recusa (403), como o Evolution.
* **BUG-04** — o envio avulso (`send_text_safe`: o código do termo, o "Enviar" da recepção)
  esperava SEM TETO a trava do teto por hora, presa pelo lote do WhatsApp da clínica ou de uma
  campanha (~1 min). Agora espera no máximo `ESPERA_TRAVA_AVULSO` segundos: o código sai como
  "indisponível" (o e-mail leva o mesmo código) e o resto como "tente depois".

Vermelhos contra `7bd4b8a`.
"""
import json
import time
from unittest.mock import MagicMock, patch

from odoo import sql_db
from odoo.tests import HttpCase, TransactionCase, tagged

from odoo.addons.whatsapp_mkt.models.wl_provider import send_text_safe
from odoo.addons.whatsapp_mkt.models.wl_rate_limiter import _LOCK_KEY

PROVEDOR = "odoo.addons.whatsapp_mkt.models.wl_provider.get_provider"


@tagged("post_install", "-at_install", "whatsapp_mkt", "wl_lote_b")
class TestMetaSemSegredo(HttpCase):

    def test_sem_app_secret_recusa(self):
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param("wl.meta_app_secret", "")
        corpo = {"entry": [{"changes": [{"value": {"messages": [{
            "from": "5548999990071", "type": "text", "text": {"body": "PARAR"}}]}}]}]}
        resposta = self.url_open("/wl/webhook/meta", data=json.dumps(corpo),
                                 headers={"Content-Type": "application/json"})
        self.assertEqual(resposta.status_code, 403)
        self.assertFalse(self.env["wl.consent"].is_blocked("5548999990071"),
                         "sem segredo, qualquer um registrava opt-out de qualquer número")


@tagged("post_install", "-at_install", "whatsapp_mkt", "wl_lote_b")
class TestAvulsoNaoEsperaOLote(TransactionCase):

    def setUp(self):
        super().setUp()
        ICP = self.env["ir.config_parameter"].sudo()
        ICP.set_param("gz_whatsapp.modo_envio", "normal")
        ICP.set_param("wl.test_mode", "False")
        ICP.set_param("wl.max_per_hour", "1000")       # com teto: o caminho da trava
        # Outra conexão de verdade (a do teste compartilha a sessão) segura a trava, como o lote.
        self.lote = sql_db.db_connect(self.env.cr.dbname).cursor()
        self.addCleanup(self.lote.close)
        self.addCleanup(self.lote.rollback)
        self.lote.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK_KEY,))
        # O código antigo esperava para sempre: aqui ele estoura em 8 s em vez de travar a bateria.
        self.env.cr.execute("SET LOCAL lock_timeout = '8s'")

    def _enviar(self, **kw):
        provedor = MagicMock()
        inicio = time.monotonic()
        with patch(PROVEDOR, return_value=provedor):
            resultado = send_text_safe(self.env, "5548999990072", "Seu código: 123456",
                                       source="lote_b", **kw)
        return resultado, time.monotonic() - inicio, provedor

    def test_codigo_nao_espera_o_lote(self):
        resultado, demorou, provedor = self._enviar(finalidade="processo", codigo=True)
        self.assertLess(demorou, 6)
        self.assertEqual(resultado["status"], "failed")
        self.assertTrue(resultado.get("indisponivel"), "o código vai ao e-mail")
        provedor.send_text.assert_not_called()

    def test_envio_da_recepcao_fica_para_depois(self):
        resultado, demorou, provedor = self._enviar(manual=True)
        self.assertLess(demorou, 6)
        self.assertEqual(resultado["status"], "rate_limited")
        self.assertTrue(resultado.get("ocupado"))
        provedor.send_text.assert_not_called()

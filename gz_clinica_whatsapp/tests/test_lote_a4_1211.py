# -*- coding: utf-8 -*-
"""Pacote 0811p, grupo A4 (12/11/2026): a fila da clínica e o remetente `@lid`.

* **WPP-3 = FIX-9** — a fila não reenvia sozinha o que PODE ter saído. Um tempo de leitura esgotado,
  uma conexão caída no meio ou um 5xx contavam como tentativa e a mensagem voltava à fila: o
  paciente recebia a D-1 ou o "Confirma?" em dobro. Agora vira "Falha" com o motivo "pode ter
  saído; confira no celular antes de reenviar". Na rotina, a mensagem fica "Enviando" (gravado)
  antes de chamar o provedor; a que ficou "Enviando" mais de 10 min (a rotina morreu no meio) vira
  "Falha" com o mesmo motivo, em vez de sair de novo. O que prova que nada saiu (conexão recusada,
  DNS, 4xx) continua tentando como antes.
* **WPP-1** — a resposta "1"/"Confirmo" de quem chega pelo LID da Evolution (`xxxx@lid` +
  `senderPn`) acha a consulta pelo celular.

Vermelhos contra `6baf1a3`.
"""
import json
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

import requests
from urllib3.exceptions import MaxRetryError, NewConnectionError

from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tests.common import freeze_time

from .test_lote_b_1111 import _LoteBComum
from .test_regua_correcoes import _ReguaT6Comum

POST = "odoo.addons.whatsapp_mkt.models.wl_provider.requests.post"
AGORA = "2030-03-15 14:00:00"


def _resposta(status, corpo=b""):
    resposta = MagicMock(status_code=status, content=corpo, text=corpo.decode())
    try:
        resposta.json.return_value = json.loads(corpo) if corpo else {}
    except ValueError as erro:      # corpo que não é JSON: como o `requests` de verdade
        resposta.json.side_effect = erro
    return resposta


@tagged("post_install", "-at_install", "gz_clinica_whatsapp", "gz_lote_a4")
class TestFilaNaoReenviaOIndefinido(_LoteBComum, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._preparar_lote_b()
        ICP = cls.env["ir.config_parameter"].sudo()
        for chave, valor in (("wl.provider_type", "evolution"),
                             ("wl.evolution_url", "https://evolution.invalido"),
                             ("wl.evolution_key", "chave"), ("wl.evolution_instance", "inst"),
                             ("wl.max_retries", "2")):
            ICP.set_param(chave, valor)

    def _na_fila(self, hora=13):
        with freeze_time("2030-03-10 12:00:00"):
            consulta = self._nova_consulta(data_hora=datetime(2030, 3, 16, hora, 0))
        return self._fila(self.d1, consulta, datetime(2030, 3, 15, 13, 0))

    def _despachar_real(self, efeito, contexto=None):
        """O provedor de verdade (Evolution), com o HTTP simulado."""
        with patch(POST, **efeito) as post, freeze_time(AGORA):
            self.Msg.with_context(**(contexto or {}))._cron_dispatch()
        self.env.invalidate_all()
        return post

    def test_tempo_esgotado_vira_falha_e_nao_sai_de_novo(self):
        msg = self._na_fila()
        post = self._despachar_real({"side_effect": requests.exceptions.ReadTimeout("Read timed out.")})
        self.assertEqual(msg.state, "failed",
                         "a mensagem que pode ter saído voltava à fila e saía de novo")
        self.assertIn("confira no celular", msg.error.lower())
        post2 = self._despachar_real({"side_effect": requests.exceptions.ReadTimeout("x")})
        self.assertEqual(post.call_count + post2.call_count, 1)

    def test_erro_do_servidor_vira_falha(self):
        msg = self._na_fila()
        self._despachar_real({"return_value": _resposta(502, b"Bad Gateway")})
        self.assertEqual(msg.state, "failed")
        self.assertIn("confira no celular", msg.error.lower())

    def test_conexao_recusada_continua_tentando(self):
        """Nada saiu: a fila tenta de novo, como sempre."""
        msg = self._na_fila()
        recusa = requests.exceptions.ConnectionError(MaxRetryError(
            None, "/message/sendText/inst", NewConnectionError(None, "[Errno 111] refused")))
        self._despachar_real({"side_effect": recusa})
        self.assertEqual(msg.state, "queued")
        self.assertEqual(msg.retry_count, 1)

    def test_erro_depois_de_o_provedor_aceitar_nao_reenvia(self):
        """O provedor aceitou (201) e a gravação do "Enviado" falhou: a mensagem saiu."""
        msg = self._na_fila()
        Consulta = type(self.env["gz.clinica.consulta"])
        with patch.object(Consulta, "message_post", side_effect=ValueError("falha ao gravar")):
            self._despachar_real({"return_value": _resposta(201, b'{"key": {"id": "a4"}}')})
        self.assertEqual(msg.state, "failed", "o que saiu voltava à fila e saía de novo")
        self.assertIn("confira no celular", msg.error.lower())

    def test_na_rotina_fica_enviando_antes_de_chamar_o_provedor(self):
        msg = self._na_fila()
        visto = []

        def provedor(*args, **kwargs):
            self.env.cr.execute("SELECT state FROM gz_clinica_whatsapp_message WHERE id = %s",
                                (msg.id,))
            visto.append(self.env.cr.fetchone()[0])
            return _resposta(201, b'{"key": {"id": "a4"}}')

        with patch.object(type(self.env["ir.cron"]), "_commit_progress", autospec=True,
                          return_value=999.0):
            self._despachar_real({"side_effect": provedor}, contexto={"cron_id": 1})
        self.assertEqual(visto, ["sending"],
                         "sem a marca gravada antes, a rotina interrompida reenvia o que saiu")
        self.assertEqual(msg.state, "sent")

    def test_enviando_esquecida_vira_falha_sem_sair_de_novo(self):
        presa = self._na_fila()
        recente = self._na_fila(hora=15)
        agora = datetime(2030, 3, 15, 14, 0)
        self.env.flush_all()        # nada pendente regravando o `write_date` depois do UPDATE
        for msg, quando in ((presa, agora - timedelta(hours=1)),
                            (recente, agora - timedelta(minutes=2))):
            self.env.cr.execute(
                "UPDATE gz_clinica_whatsapp_message SET state = 'sending', write_date = %s "
                "WHERE id = %s", (quando, msg.id))
        self.env.invalidate_all()
        post = self._despachar_real({"return_value": _resposta(201, b'{"key": {"id": "a4"}}')})
        self.assertEqual(presa.state, "failed",
                         "a mensagem da rotina interrompida ficava presa (ou saía de novo)")
        self.assertIn("confira no celular", presa.error.lower())
        self.assertEqual(recente.state, "sending", "a que está saindo agora não é tocada")
        post.assert_not_called()


@tagged("post_install", "-at_install", "gz_clinica_whatsapp", "gz_lote_a4")
class TestRespostaPeloLid(_ReguaT6Comum, HttpCase):
    """WPP-1: o "1" de quem chega pelo LID da Evolution confirma a consulta do celular."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._preparar_regua()
        cls.env["ir.config_parameter"].sudo().set_param("wl.webhook_secret", "segredo-a4")
        cls.associado = cls.env["res.partner"].create({
            "name": "Associada Lote A4", "is_paciente": True, "phone": "+55 48 99999-0063"})

    def _evolution(self, key, texto):
        corpo = {"event": "messages.upsert", "data": {
            "key": dict({"fromMe": False}, **key), "message": {"conversation": texto}}}
        resposta = self.url_open("/wl/webhook/evolution?token=segredo-a4", data=json.dumps(corpo),
                                 headers={"Content-Type": "application/json"})
        self.assertEqual(resposta.status_code, 200)
        self.env.invalidate_all()

    def test_confirmo_pelo_lid_com_sender_pn(self):
        consulta = self._nova_consulta(paciente=self.associado)
        consulta.write({"gz_confirmada": "aguardando", "gz_confirmada_canal": "whatsapp"})
        self._evolution({"remoteJid": "209876543210987@lid",
                         "senderPn": "5548999990063@s.whatsapp.net"}, "1")
        self.assertEqual(consulta.gz_confirmada, "confirmada",
                         "pelo LID a resposta não achava o paciente e a consulta ficava aguardando")

# -*- coding: utf-8 -*-
"""Onda c1 (FC3, 17/10/2026): aviso de conexão da Evolution para quem depende do WhatsApp.

Auditoria funcional da entrega 1710b, achado A3 (roteiro S13 de `aud_func/s12_13.py`, com o
`falso_evolution.py` em modo "fora do ar"): o celular do WhatsApp da clínica descarrega, a
Evolution manda `connection.update` com `state: "close"` e o webhook só escrevia no log
(`wl_webhook._handle_connection_update`). A fila do autoatendimento gastava as tentativas, dava as
mensagens por perdidas e ninguém sabia por quê. E o motivo de cada falha chegava como o JSON do
provedor, sem distinguir "o número não tem WhatsApp" (tentar de novo não adianta) de "o WhatsApp
da clínica não respondeu" (vale esperar).

Vermelhos (falham em `c1_base`, onde `wl.conexao` não existe):
test_webhook_avisa_o_gancho_so_na_troca, test_aviso_de_outra_instancia_e_ignorado,
test_erro_de_quem_escuta_nao_desfaz_o_estado, test_classificar_falha.
"""
import json
from unittest.mock import patch

from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tools import mute_logger

SEGREDO = "segredo-fc3"
INSTANCIA = "clinica-fc3"
LOG_CONEXAO = "odoo.addons.whatsapp_mkt.models.wl_conexao"

#: os textos de erro como o `send_text_safe` os devolve (`str(exc)[:120]`)
ERRO_FALSO_SEM_WHATSAPP = (
    'Evolution API recusou o envio (400): {"status": 400, "error": "Bad Request", "response": '
    '{"message": [{"exists": false, "jid": "554834345566@s.whatsapp.net", "number": '
    '"554834345566"}]}}')[:120]
#: o formato da Evolution v2 (`OnWhatsAppDto`: jid, exists, number), compacto — o "exists" fica
#: depois do corte de 120 caracteres
ERRO_REAL_SEM_WHATSAPP = (
    'Evolution API recusou o envio (400): {"status":400,"error":"Bad Request","response":'
    '{"message":[{"jid":"554834345566@s.whatsapp.net","exists":false,"number":"554834345566"}]}}'
)[:120]
ERRO_FORA_DO_AR = (
    'Evolution API recusou o envio (500): {"status": 500, "error": "Internal Server Error", '
    '"response": {"message": "Connection Closed"}}')[:120]


def _conexao_existe(env):
    return "wl.conexao" in env.registry


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fc3")
class TestConexaoWebhook(HttpCase):
    """O `connection.update` da Evolution chega ao `wl.conexao`, pelo webhook real."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.ICP = self.env["ir.config_parameter"].sudo()
        self.ICP.set_param("wl.webhook_secret", SEGREDO)
        self.ICP.set_param("wl.evolution_instance", INSTANCIA)
        self.ICP.search([("key", "like", "wl.conexao_%")]).unlink()

    def _evento(self, estado, instancia=INSTANCIA, **extra):
        dados = dict({"instance": instancia, "state": estado}, **extra)
        corpo = {"event": "connection.update", "instance": instancia, "data": dados}
        resposta = self.url_open("/wl/webhook/evolution?token=%s" % SEGREDO,
                                 data=json.dumps(corpo),
                                 headers={"Content-Type": "application/json"})
        self.assertEqual(resposta.status_code, 200)

    def test_webhook_avisa_o_gancho_so_na_troca(self):
        """S13: "close" → o gancho é chamado UMA vez com conectado=False (a repetição da Evolution
        e o "connecting" não chamam de novo); "open" → chamado com True."""
        self.assertTrue(_conexao_existe(self.env),
                        "não há `wl.conexao`: o aviso de conexão da Evolution só ia para o log")
        Conexao = type(self.env["wl.conexao"])
        with patch.object(Conexao, "_wl_conexao_mudou", autospec=True,
                          return_value=None) as gancho, mute_logger(LOG_CONEXAO):
            self._evento("close", statusReason=401)
            self.assertEqual(gancho.call_count, 1)
            _rec, conectado, desde, detalhe, origem = gancho.call_args.args
            self.assertIs(conectado, False)
            self.assertTrue(desde)
            self.assertIn("401", detalhe)
            self.assertIn("QR Code", detalhe, "o motivo em palavras diz o que fazer")
            self.assertEqual(origem, "webhook")
            self.assertTrue(self.env["wl.conexao"]._wl_desconectado())
            self._evento("close", statusReason=401)
            self._evento("connecting")
            self.assertEqual(gancho.call_count, 1, "uma vez por queda, não a cada repetição")
            self.assertTrue(self.env["wl.conexao"]._wl_desconectado(),
                            "'connecting' não é 'conectado'")
            self._evento("open", statusReason=200)
            self.assertEqual(gancho.call_count, 2)
            self.assertIs(gancho.call_args.args[1], True)
            self.assertFalse(self.env["wl.conexao"]._wl_desconectado())
            self._evento("open")
            self.assertEqual(gancho.call_count, 2)

    def test_aviso_de_outra_instancia_e_ignorado(self):
        """Outra instância da mesma Evolution (não a das Configurações) não pausa a clínica."""
        self.assertTrue(_conexao_existe(self.env), "não há `wl.conexao`")
        Conexao = type(self.env["wl.conexao"])
        with patch.object(Conexao, "_wl_conexao_mudou", autospec=True,
                          return_value=None) as gancho:
            self._evento("close", instancia="outra-instancia")
        gancho.assert_not_called()
        self.assertFalse(self.env["wl.conexao"]._wl_desconectado())

    def test_formato_antigo_do_motivo(self):
        """Guarda: o motivo no formato do Baileys (`lastDisconnect.error.output.statusCode`)
        continua aceito, e o evento sem `data` não derruba o webhook."""
        corpo = {"event": "CONNECTION_UPDATE", "data": "inesperado"}
        resposta = self.url_open("/wl/webhook/evolution?token=%s" % SEGREDO,
                                 data=json.dumps(corpo),
                                 headers={"Content-Type": "application/json"})
        self.assertEqual(resposta.status_code, 200)
        if not _conexao_existe(self.env):
            return
        with mute_logger(LOG_CONEXAO):
            self._evento("close", lastDisconnect={"error": {"output": {"statusCode": 428}}})
        self.assertIn("428", self.env["wl.conexao"]._wl_conexao_estado()["detalhe"])


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fc3")
class TestConexao(TransactionCase):
    """O estado, o gancho sob savepoint e o motivo das falhas."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.env["ir.config_parameter"].sudo().search([("key", "like", "wl.conexao_%")]).unlink()

    def test_erro_de_quem_escuta_nao_desfaz_o_estado(self):
        """O gancho que estoura fica no log: o estado vale e quem registrou não recebe o erro."""
        self.assertTrue(_conexao_existe(self.env), "não há `wl.conexao`")
        Conexao = self.env["wl.conexao"]
        with patch.object(type(Conexao), "_wl_conexao_mudou", autospec=True,
                          side_effect=RuntimeError("quem escuta quebrou")), \
                mute_logger(LOG_CONEXAO):
            self.assertTrue(Conexao._wl_conexao_registrar(False, "teste", origem="envio"))
        estado = Conexao._wl_conexao_estado()
        self.assertIs(estado["conectado"], False)
        self.assertEqual((estado["detalhe"], estado["origem"]), ("teste", "envio"))
        # Nunca avisado + "conectado" é o normal: grava sem gancho.
        self.env["ir.config_parameter"].sudo().search([("key", "like", "wl.conexao_%")]).unlink()
        with patch.object(type(Conexao), "_wl_conexao_mudou", autospec=True) as gancho:
            self.assertFalse(Conexao._wl_conexao_registrar(True, origem="envio"))
        gancho.assert_not_called()
        self.assertIs(Conexao._wl_conexao_estado()["conectado"], True)

    def test_classificar_falha(self):
        """Só "o número não tem WhatsApp" é do número; provedor fora, sessão fechada, rede e
        configuração são do WhatsApp da clínica; e a frase nunca leva o JSON do provedor."""
        self.assertTrue(_conexao_existe(self.env), "não há `wl.conexao`")
        from odoo.addons.whatsapp_mkt.models.wl_conexao import (
            FALHA_CONEXAO, FALHA_OUTRA, FALHA_SEM_WHATSAPP, classificar_falha,
            falha_em_palavras)
        casos = {
            ERRO_FALSO_SEM_WHATSAPP: FALHA_SEM_WHATSAPP,
            ERRO_REAL_SEM_WHATSAPP: FALHA_SEM_WHATSAPP,
            ERRO_FORA_DO_AR: FALHA_CONEXAO,
            'Evolution API recusou o envio (404): {"status":404,"error":"Not Found","response":'
            '{"message":["The \\"x\\" instance does not exist"]}}': FALHA_CONEXAO,
            "Evolution API recusou o envio (401): Unauthorized": FALHA_CONEXAO,
            "HTTPConnectionPool(host='127.0.0.1', port=8481): Max retries exceeded with url: "
            "/message/sendText/clinica (Caused by NewConnectionError(": FALHA_CONEXAO,
            "HTTPConnectionPool(host='evo', port=8080): Read timed out. (read timeout=15)":
                FALHA_CONEXAO,
            "Evolution API não configurada. Preencha URL, API Key e instância em Whats MKT ▸ "
            "Configurações.": FALHA_CONEXAO,
            "Meta Cloud API recusou o envio (503): Service Unavailable": FALHA_CONEXAO,
            'Evolution API recusou o envio (400): {"status":400,"error":"Bad Request","response":'
            '{"message":["text is required"]}}': FALHA_OUTRA,
            'Meta Cloud API recusou o envio (400): {"error": {"message": "(#100) Invalid"}}':
                FALHA_OUTRA,
            "provedor fora do ar": FALHA_OUTRA,
            "": FALHA_OUTRA,
            None: FALHA_OUTRA,
        }
        for erro, esperado in casos.items():
            with self.subTest(erro=erro):
                self.assertEqual(classificar_falha(erro), esperado)
                frase = falha_em_palavras(self.env, erro)
                self.assertNotIn("{", frase)
                self.assertNotIn("Evolution", frase)
        self.assertEqual(falha_em_palavras(self.env, ERRO_REAL_SEM_WHATSAPP),
                         "Este número não tem WhatsApp.")
        self.assertIn("erro 500", falha_em_palavras(self.env, ERRO_FORA_DO_AR))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_intc1")
class TestFonteUnicaDoNumero(TransactionCase):
    """Integração da onda c1 (INTC1, A.8): "número sem WhatsApp" e telefone fixo têm UMA regra, no
    Whats MKT (`wl_conexao.numero_sem_whatsapp` e `telefone_fixo`). Antes, cada tarefa tinha a sua:
    o código e o convite (FC1) davam QUALQUER 400 da Evolution por "sem WhatsApp", e a aba dos
    parados (FC4) só reconhecia o fixo já normalizado. Vermelho em `c1-tarefas`: as duas funções
    não existiam aqui."""

    def test_numero_sem_whatsapp_so_com_jid_ou_exists(self):
        from odoo.addons.whatsapp_mkt.models.wl_conexao import numero_sem_whatsapp
        casos = {
            ERRO_REAL_SEM_WHATSAPP: True,             # o "exists" ficou depois do corte: o jid basta
            ERRO_FALSO_SEM_WHATSAPP: True,
            '"exists": false': True,
            ERRO_FORA_DO_AR: False,
            # 400 sem jid nem exists: outro problema do pedido de envio — não é o número
            'Evolution API recusou o envio (400): {"status":400,"error":"Bad Request","response":'
            '{"message":["text is required"]}}': False,
            "Evolution API recusou o envio (400): Bad Request": False,
            "": False,
        }
        for erro, esperado in casos.items():
            with self.subTest(erro=erro):
                self.assertIs(numero_sem_whatsapp(
                    {"status": "failed", "error": erro}), esperado)
        self.assertFalse(numero_sem_whatsapp(
            {"status": "sent", "error": ERRO_REAL_SEM_WHATSAPP}), "só o que falhou")
        self.assertFalse(numero_sem_whatsapp(None))
        self.assertFalse(numero_sem_whatsapp({"status": "failed"}))

    def test_telefone_fixo_como_digitado_ou_normalizado(self):
        from odoo.addons.whatsapp_mkt.models.wl_conexao import telefone_fixo
        normalizar = self.env["wl.lead"].normalize_phone
        casos = {
            "(48) 3434-5566": True, "48 3434 5566": True, "+55 (48) 3434-5566": True,
            "554834345566": True, "0055 48 3434-5566": True,
            # DDD 55 (Santa Maria/RS): com e sem o 55 do país
            "(55) 3222-1234": True, "+55 55 3222-1234": True,
            "(48) 99988-7766": False, "+55 48 99988-7766": False,
            # celular gravado sem o nono dígito (8 dígitos começando por 6–9): o WhatsApp entrega
            "(48) 9988-7766": False, "48 8888-1212": False, "(48) 6123-4567": False,
            "3434-5566": False, "": False, False: False, None: False,
        }
        for numero, esperado in casos.items():
            with self.subTest(numero=numero):
                self.assertIs(telefone_fixo(numero), esperado)
                if numero:
                    self.assertIs(telefone_fixo(normalizar(numero) or ""), esperado,
                                  "a mesma resposta para o número normalizado")

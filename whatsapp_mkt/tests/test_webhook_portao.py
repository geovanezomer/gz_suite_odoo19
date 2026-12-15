# -*- coding: utf-8 -*-
"""O webhook da Evolution recusa por padrão, e não conta o que recebeu.

**A7 — fail-open.** A rota aceitava TUDO enquanto `wl.webhook_secret`
estivesse vazio, "para não travar quem está configurando pela primeira
vez". O efeito real era outro: base recém-instalada, ou base em que
alguém apagou o parâmetro, ficava com a rota aberta para a internet — e
esta rota registra opt-out, cria lead e altera estado de campanha a
partir do payload.

Comparação com `!=` também: vaza o número de caracteres corretos pelo
tempo de resposta.

**A7b — o log.** A linha marcada "DIAGNÓSTICO TEMPORÁRIO" despejava o
payload bruto de `messages.upsert` em nível INFO — o TEXTO da mensagem
do paciente e o número dele. Log de servidor é lido por quem opera a
máquina, vai para backup, e sai da base sem passar por nenhuma das
proteções que o resto do sistema aplica a dado pessoal.
"""
import json

from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install", "wl_webhook_portao")
class TestWebhookPortao(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.ICP = cls.env["ir.config_parameter"].sudo()
        cls.original = cls.ICP.get_param("wl.webhook_secret", "")

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.addCleanup(self._restaurar)

    def _restaurar(self):
        self.ICP.set_param("wl.webhook_secret", self.original)

    def _post(self, token=None, corpo=None):
        url = "/wl/webhook/evolution"
        if token is not None:
            url += "?token=%s" % token
        return self.url_open(
            url,
            data=json.dumps(corpo or {"event": "MESSAGES_UPSERT", "data": {}}),
            headers={"Content-Type": "application/json"},
        )

    # ══════════════════════════════════════════════════════════════════
    def test_sem_segredo_configurado_recusa_tudo(self):
        """A regressão exata. Falha contra o código antigo.

        Antes, parâmetro vazio significava "aceite qualquer um" — e essa
        é a configuração de toda base recém-instalada.
        """
        self.ICP.set_param("wl.webhook_secret", "")

        resposta = self._post()
        self.assertEqual(
            resposta.status_code, 403,
            "Sem segredo configurado, a rota aceitava tudo — e ela "
            "registra opt-out e cria lead a partir do payload.")

    def test_sem_token_na_url_recusa(self):
        self.ICP.set_param("wl.webhook_secret", "segredo-certo")
        self.assertEqual(self._post().status_code, 403)

    def test_token_errado_recusa(self):
        self.ICP.set_param("wl.webhook_secret", "segredo-certo")
        self.assertEqual(self._post(token="segredo-errado").status_code, 403)

    def test_token_certo_passa(self):
        """A outra metade: a correção não pode fechar o caminho legítimo."""
        self.ICP.set_param("wl.webhook_secret", "segredo-certo")
        self.assertEqual(self._post(token="segredo-certo").status_code, 200)

    def test_prefixo_do_token_nao_passa(self):
        """`compare_digest` compara tudo, sem sair no primeiro byte igual."""
        self.ICP.set_param("wl.webhook_secret", "segredo-certo")
        self.assertEqual(self._post(token="segredo").status_code, 403)

    # ══════════════════════════════════════════════════════════════════
    def test_conteudo_da_mensagem_nao_vai_para_o_log(self):
        """LGPD: o texto do paciente não pode acabar no log do servidor.

        Captura o logger e confere que uma mensagem com conteúdo
        identificável não aparece nos registros de nível INFO.
        """
        import logging as _logging

        self.ICP.set_param("wl.webhook_secret", "segredo-certo")

        segredo_do_paciente = "MinhaDorNoPeitoDesdeOntem"
        registros = []

        class Captura(_logging.Handler):
            def emit(self, record):
                registros.append(record.getMessage())

        logger = _logging.getLogger(
            "odoo.addons.whatsapp_mkt.controllers.wl_webhook")
        handler = Captura()
        handler.setLevel(_logging.INFO)
        logger.addHandler(handler)
        try:
            self._post(token="segredo-certo", corpo={
                "event": "messages.upsert",
                "data": {
                    "key": {"remoteJid": "5548999990000@s.whatsapp.net"},
                    "message": {"conversation": segredo_do_paciente},
                },
            })
        finally:
            logger.removeHandler(handler)

        for linha in registros:
            self.assertNotIn(
                segredo_do_paciente, linha,
                "O conteúdo da mensagem apareceu no log. Era a linha "
                "'DIAGNÓSTICO TEMPORÁRIO', que despejava o payload "
                "bruto em nível INFO.")

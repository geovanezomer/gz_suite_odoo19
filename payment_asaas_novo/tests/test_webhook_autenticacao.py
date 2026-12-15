# -*- coding: utf-8 -*-
"""O portão do webhook do Asaas.

**O defeito que isto fixa.** `headers.get("asaas-access-token")` devolve
`None` quando o cabeçalho está ausente, e o domínio
`("asaas_webhook_token", "=", None)` vira `IS NULL` no SQL — casando com
qualquer provider cujo token esteja vazio.

E é assim que o módulo NASCE: `data/payment_provider_data.xml` cria o
provider em `disabled`, e a constraint que exige o token só vale para
`enabled`/`test`. Na instalação padrão, portanto, um POST sem cabeçalho
nenhum passava pela autenticação e chegava a `_asaas_process_webhook` —
que marca transação como recebida e posta o `account.payment`.

Referência de transação é previsível (`S00042-1`), então não era preciso
adivinhar nada.
"""
import json

from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install", "gz_asaas_webhook")
class TestWebhookAutenticacao(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.provider = cls.env["payment.provider"].search(
            [("code", "=", "asaas_novo")], limit=1)
        if not cls.provider:
            cls.provider = False

    def setUp(self):
        super().setUp()
        if not self.provider:
            self.skipTest("Provider asaas_novo não instalado nesta base.")

    def _post(self, corpo, token=None):
        cabecalhos = {"Content-Type": "application/json"}
        if token is not None:
            cabecalhos["asaas-access-token"] = token
        return self.url_open(
            "/payment/asaas/webhook",
            data=json.dumps(corpo),
            headers=cabecalhos,
        )

    # ══════════════════════════════════════════════════════════════════
    def test_sem_cabecalho_e_recusado(self):
        """A regressão exata. Falha contra o código antigo.

        Com o provider `disabled` e sem token — que é o estado de uma
        instalação recém-feita —, o domínio IS NULL casava e a requisição
        seguia para o processamento.
        """
        self.provider.write({"state": "disabled",
                             "asaas_webhook_token": False})
        self.env.cr.commit()  # pylint: disable=invalid-commit
        self.addCleanup(self._restaurar)

        resposta = self._post({"id": "evt_sem_token", "event": "PAYMENT_RECEIVED"})
        self.assertEqual(
            resposta.status_code, 403,
            "Requisição sem cabeçalho de token precisa ser recusada — "
            "senão o domínio IS NULL casa com provider sem token.")

    def test_token_errado_e_recusado(self):
        self.provider.write({"state": "test",
                             "asaas_webhook_token": "token-correto"})
        self.env.cr.commit()  # pylint: disable=invalid-commit
        self.addCleanup(self._restaurar)

        resposta = self._post({"id": "evt_1", "event": "PAYMENT_RECEIVED"},
                              token="token-errado")
        self.assertEqual(resposta.status_code, 403)

    def test_provider_desabilitado_nao_aceita_gatilho(self):
        """Provider desligado foi desligado por alguma razão.

        Mesmo com o token certo, um provider `disabled` não deveria
        continuar movimentando transação — e antes ele continuava,
        porque o `state` não entrava no domínio.
        """
        self.provider.write({"state": "disabled",
                             "asaas_webhook_token": "token-correto"})
        self.env.cr.commit()  # pylint: disable=invalid-commit
        self.addCleanup(self._restaurar)

        resposta = self._post({"id": "evt_2", "event": "PAYMENT_RECEIVED"},
                              token="token-correto")
        self.assertEqual(resposta.status_code, 403)

    def test_token_correto_com_provider_ativo_passa(self):
        """A outra metade: a correção não pode fechar o caminho legítimo."""
        self.provider.write({"state": "test",
                             "asaas_webhook_token": "token-correto"})
        self.env.cr.commit()  # pylint: disable=invalid-commit
        self.addCleanup(self._restaurar)

        # Evento sem transação correspondente: o webhook aceita, registra
        # a idempotência e ignora — 200 é a resposta certa, porque
        # qualquer outra faria o Asaas reenviar para sempre.
        resposta = self._post(
            {"id": "evt_3", "event": "PAYMENT_RECEIVED",
             "payment": {"id": "pay_inexistente", "status": "RECEIVED"}},
            token="token-correto")
        self.assertEqual(resposta.status_code, 200)

    def test_evento_repetido_e_descartado(self):
        """A idempotência que a restrição única sustenta.

        Não é regressão — é a defesa cujo funcionamento a correção do
        rollback (M8) precisa preservar.
        """
        self.provider.write({"state": "test",
                             "asaas_webhook_token": "token-correto"})
        self.env.cr.commit()  # pylint: disable=invalid-commit
        self.addCleanup(self._restaurar)

        corpo = {"id": "evt_repetido", "event": "PAYMENT_RECEIVED",
                 "payment": {"id": "pay_x", "status": "RECEIVED"}}
        primeira = self._post(corpo, token="token-correto")
        segunda = self._post(corpo, token="token-correto")

        self.assertEqual(primeira.status_code, 200)
        self.assertEqual(segunda.status_code, 200)
        self.assertIn(
            "duplicate", segunda.text,
            "O segundo envio do mesmo evento precisa ser descartado.")

    # ------------------------------------------------------------------
    def _restaurar(self):
        self.provider.write({"state": "disabled",
                             "asaas_webhook_token": False})
        self.env["asaas.webhook.evento"].search([
            ("event_id", "like", "evt_")]).unlink()
        self.env.cr.commit()  # pylint: disable=invalid-commit

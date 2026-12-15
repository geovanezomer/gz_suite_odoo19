# -*- coding: utf-8 -*-
"""Idempotência do webhook: evento repetido não pode pagar duas vezes.

O Asaas reenvia eventos. A documentação dedica páginas a "penalização de
filas" e "fila pausada" porque o reprocessamento é comportamento normal,
não exceção.

Sem controle, um `PAYMENT_RECEIVED` repetido posta o `account.payment`
duas vezes: o título fica pago em dobro, a conciliação acusa sobra, e
reconstituir custa mais que o valor da maioria das cobranças.

**A restrição única é a defesa real**, não o `search` prévio — dois
workers podem consultar ao mesmo tempo, os dois não encontrarem nada, e
os dois processarem. O `create` serializa.
"""
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install", "asaas_idempotencia")
class TestIdempotencia(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Evento = cls.env["asaas.webhook.evento"]

    def _payload(self, event_id="evt_001", evento="PAYMENT_RECEIVED"):
        return {
            "id": event_id,
            "event": evento,
            "payment": {"id": "pay_abc", "value": 150.0},
        }

    def test_primeiro_evento_e_processado(self):
        self.assertTrue(self.Evento.gz_registrar(self._payload()))

    def test_evento_repetido_e_recusado(self):
        """A propriedade central."""
        self.assertTrue(self.Evento.gz_registrar(self._payload()))
        self.assertFalse(
            self.Evento.gz_registrar(self._payload()),
            "Evento repetido tem que ser barrado — senão o pagamento "
            "é registrado duas vezes.")

    def test_eventos_distintos_passam(self):
        self.assertTrue(self.Evento.gz_registrar(self._payload("evt_A")))
        self.assertTrue(self.Evento.gz_registrar(self._payload("evt_B")))

    def test_evento_sem_id_e_processado(self):
        """Preferir duplicar a descartar.

        Pagamento não registrado é pior que registrado duas vezes: o
        segundo aparece na conciliação, o primeiro não aparece em lugar
        nenhum.
        """
        self.assertTrue(self.Evento.gz_registrar({"event": "PAYMENT_RECEIVED"}))

    def test_recurso_e_guardado_para_rastreio(self):
        self.Evento.gz_registrar(self._payload("evt_C"))
        registro = self.Evento.search([("event_id", "=", "evt_C")], limit=1)
        self.assertEqual(registro.recurso_id, "pay_abc")
        self.assertEqual(registro.evento, "PAYMENT_RECEIVED")

    def test_duplicata_nao_aborta_o_cursor(self):
        """O savepoint existe para isto.

        Sem ele, a violação da restrição derrubaria a transação inteira
        do webhook — inclusive o `return 200` que impede o Asaas de
        reenviar de novo.
        """
        self.Evento.gz_registrar(self._payload("evt_D"))
        self.Evento.gz_registrar(self._payload("evt_D"))
        # O cursor continua utilizável:
        self.assertTrue(self.Evento.search_count([]) >= 1)

    def test_limpeza_remove_antigos(self):
        from datetime import timedelta
        from odoo import fields
        self.Evento.gz_registrar(self._payload("evt_velho"))
        registro = self.Evento.search([("event_id", "=", "evt_velho")])
        self.env.cr.execute(
            "UPDATE asaas_webhook_evento SET create_date = %s WHERE id = %s",
            (fields.Datetime.now() - timedelta(days=200), registro.id))
        registro.invalidate_recordset(["create_date"])
        self.assertEqual(self.Evento._gc_eventos(dias=90), 1)

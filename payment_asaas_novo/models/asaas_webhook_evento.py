# -*- coding: utf-8 -*-
"""Idempotência dos webhooks do Asaas.

**O problema.** O Asaas reenvia eventos. A documentação dedica páginas a
"penalização de filas" e "fila pausada" justamente porque a fila é
reprocessada quando o endpoint falha ou demora — e reenvio é
comportamento normal, não exceção.

Sem controle, evento repetido de `PAYMENT_RECEIVED` posta o
`account.payment` duas vezes. O título fica pago em dobro, a
conciliação acusa sobra, e reconstituir o que aconteceu custa mais que
o valor da maioria das cobranças.

**Por que uma tabela e não um cache em memória.** Pela mesma razão que o
limitador do WhatsApp precisou sair da memória: os workers do Odoo são
processos separados, cada um com seu espaço. Um dict de módulo não
protegeria nada com `--workers=4` — e reenvio costuma chegar em
paralelo, que é exatamente o caso que a memória não cobre.

**A restrição única é a defesa real**, não o `search` prévio. Dois
workers podem consultar ao mesmo tempo, os dois não encontrarem nada, e
os dois processarem. O `create` é que serializa: o segundo estoura na
constraint do banco e é descartado.
"""
import logging

from odoo import api, fields, models

_logger = logging.getLogger(__name__)


class AsaasWebhookEvento(models.Model):
    _name = "asaas.webhook.evento"
    _description = "Evento de webhook Asaas já processado"
    _order = "create_date desc"
    _rec_name = "event_id"

    event_id = fields.Char("ID do evento", required=True, index=True)
    evento = fields.Char("Tipo", index=True)
    recurso_id = fields.Char("Recurso", index=True,
                             help="ID da cobrança, split ou transferência.")
    processado_em = fields.Datetime(
        "Processado em", default=fields.Datetime.now, readonly=True)
    resultado = fields.Char("Resultado", readonly=True)

    # `models.Constraint`, não `_sql_constraints`: o segundo não é mais
    # suportado no Odoo 19 e o índice simplesmente NÃO É CRIADO.
    #
    # Aqui isso seria grave e silencioso: a restrição única É a defesa
    # da idempotência. Sem índice, dois workers registram o mesmo evento
    # sem conflito, e um `PAYMENT_RECEIVED` repetido posta o
    # `account.payment` duas vezes — exatamente o que este model existe
    # para impedir.
    _evento_unico = models.Constraint(
        "unique(event_id)", "Este evento do Asaas já foi processado.")

    @api.model
    def gz_registrar(self, payload):
        """Registra o evento e diz se ele é novo.

        Devolve ``True`` quando o evento deve ser processado, ``False``
        quando é repetição.

        O `create` roda em savepoint: a violação da restrição única
        aborta o cursor, e sem o savepoint isso derrubaria a transação
        inteira do webhook — inclusive o `return 200` que impede o Asaas
        de reenviar de novo.

        Evento sem `id` é processado. Preferir o risco de duplicar ao
        risco de descartar: pagamento não registrado é pior que
        pagamento registrado duas vezes, porque o segundo aparece na
        conciliação e o primeiro não aparece em lugar nenhum.
        """
        event_id = (payload or {}).get("id")
        if not event_id:
            _logger.info(
                "Asaas webhook sem id de evento (%s) — processado sem "
                "controle de idempotência.", (payload or {}).get("event"))
            return True

        try:
            with self.env.cr.savepoint():
                self.sudo().create({
                    "event_id": event_id,
                    "evento": payload.get("event"),
                    "recurso_id": self._gz_recurso(payload),
                })
            return True
        except Exception:  # noqa: BLE001
            # Restrição única violada: já processamos. É o caminho
            # ESPERADO num reenvio, por isso `info` e não `warning`.
            _logger.info(
                "Asaas webhook: evento %s (%s) já processado, ignorando.",
                event_id, payload.get("event"))
            return False

    @api.model
    def _gz_recurso(self, payload):
        """ID do recurso que o evento descreve, para rastreio."""
        for chave in ("payment", "transfer", "bill", "invoice"):
            recurso = payload.get(chave)
            if isinstance(recurso, dict) and recurso.get("id"):
                return recurso["id"]
        return payload.get("id")

    @api.model
    def _gc_eventos(self, dias=90):
        """Remove registros antigos.

        Noventa dias cobre com folga a janela de reenvio do Asaas, e o
        histórico serve para investigar "este evento chegou?" quando
        alguém questiona um recebimento.
        """
        from datetime import timedelta
        limite = fields.Datetime.now() - timedelta(days=dias)
        antigos = self.sudo().search([("create_date", "<", limite)])
        quantos = len(antigos)
        antigos.unlink()
        if quantos:
            _logger.info("Asaas: %s evento(s) antigo(s) removido(s).",
                         quantos)
        return quantos

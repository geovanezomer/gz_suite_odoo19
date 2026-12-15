# -*- coding: utf-8 -*-
"""19.0.5.12.0 — FD1 (entrega 1710d): o lead de cada pedido ABERTO no estágio que o pedido indica.

Caso da produção (17/10/2026): o pedido AUT/2026/00023 (ICA, "Termo recusado" na aba dos parados)
tinha o lead em "Em conferência" desde 17/10 12:30 UTC (09:30 em Brasília), depois de ~8,8 dias em
"Assinatura Contrato". Às 09:30 a produção ainda rodava a 1610a (os pacotes 1710a e 1710b saíram
às 10:57 e às 14:43, horário de Brasília), cuja regra punha TODO pedido "pendente" em "Em
conferência": a recusa do termo, que devolve o pedido à conferência, caiu na regra antiga. A regra
nova (FC3/M7, 1710b: termo recusado/vencido ou termo a assinar → "Assinatura") só valia dali em
diante, quando o pedido mudasse de novo — e a 1710b não pôs em dia os leads que já estavam abertos.
Junto, a FD1 fecha o gatilho que faltava: o alerta do termo e os termos do pedido também movem o
lead (`adesao._GZ_CAMPOS_CRM`, `termo_hooks.write`).

Aqui: os pedidos abertos (`identificada`, `aguardando_assinatura`, `pendente`) COM lead passam por
`_gz_crm_sincronizar` — o mesmo caminho do dia a dia. Sem mensagem a ninguém: sem o rastreio do
estágio (que avisaria quem segue o lead pelo subtipo "Estágio alterado") e, no lugar dele, uma nota
de sistema no lead (`_message_log`, que não notifica) com o estágio de antes e o de agora. Pedido
sem lead fica como está (criar o lead agora mandaria ao vendedor o aviso de "atribuído a você").
Idempotente: na segunda vez, nada muda e nenhuma nota nasce.

FD2 (D1-B2): mover o estágio zerava o "há N dias" da página (o `write` do estágio grava
`date_last_stage_update` = agora: o Eduardo esperava a assinatura havia ~9 dias e passava a "desde
hoje"). Depois de mover, a data volta a ser a do último rastreio do lead PARA o estágio de agora
(`mail.tracking.value` do `stage_id`); sem rastreio, a última movimentação do pedido.
"""
import logging

from markupsafe import Markup

from odoo import SUPERUSER_ID, api

from odoo.addons.gz_clinica_adesao.models.edicao import ESTADOS_ABERTOS

_logger = logging.getLogger("odoo.addons.gz_clinica_adesao.migracao")


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {"tracking_disable": True})
    pedidos = env["gz.clinica.adesao"].sudo().search(
        [("estado", "in", ("identificada",) + ESTADOS_ABERTOS), ("lead_id", "!=", False)],
        order="id")
    antes = {pedido.id: pedido.lead_id.stage_id for pedido in pedidos}
    pedidos._gz_crm_sincronizar()
    movidos = []
    Rastreio = env["mail.tracking.value"].sudo()
    for pedido in pedidos:
        lead = pedido.lead_id
        if lead.stage_id == antes[pedido.id]:
            continue
        rastreio = Rastreio.search([
            ("mail_message_id.model", "=", "crm.lead"), ("mail_message_id.res_id", "=", lead.id),
            ("field_id.name", "=", "stage_id"), ("new_value_integer", "=", lead.stage_id.id)],
            order="id desc", limit=1)
        desde = rastreio.mail_message_id.date or pedido._gz_parado_movimentacao()
        if desde:
            lead.write({"date_last_stage_update": desde})
        lead._message_log(body=Markup("<p>%s</p>") % (
            "Estágio posto em dia na atualização 19.0.5.12.0 do autoatendimento: %s → %s "
            "(pedido %s)." % (antes[pedido.id].name or "—", lead.stage_id.name or "—",
                              pedido.name)))
        movidos.append("%s (lead %s): %s → %s" % (pedido.name, lead.id,
                                                  antes[pedido.id].name or "—",
                                                  lead.stage_id.name or "—"))
    _logger.info("GZ Autoatendimento 19.0.5.12.0 (FD1): %s pedido(s) aberto(s) com lead; %s lead(s) "
                 "posto(s) em dia%s", len(pedidos), len(movidos),
                 (": " + "; ".join(movidos)) if movidos else ".")

# -*- coding: utf-8 -*-
"""19.0.5.13.0 — FE3c (entrega 1910a): as atividades do autoatendimento passam a ser do OdooBot.

Caso (auditor funcional, Ce3.5, 19/10/2026; já nas versões entregues): a atividade agendada dentro da
requisição do associado — "Conferir…", "… para aprovar", "Termo recusado/vencido", "Termo não
gerado", "Ligar: WhatsApp não entregue", "Pediu para sair do WhatsApp" e, no contato do
administrador, o aviso "WhatsApp da clínica desconectado" (webhook) — nascia com `create_uid` = o
usuário público. Ao abrir o pedido, o `/mail/data` lê o contato de quem criou a atividade sem `sudo`
(`mail/models/mail_activity.py:663`) e a regra de `res.users` recusa a secretária ("Access Error";
o chatter fica sem atividades). Daqui em diante elas nascem como o OdooBot
(`gz.clinica.adesao.activity_schedule`); aqui, as que já existem: `create_uid` de usuário que não é
interno (`share`: o público e o portal, com o mesmo efeito) → OdooBot (`base.user_root`), só nos
modelos do autoatendimento (o pedido e aquele aviso no contato). Idempotente; loga a contagem.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)
PREFIXO = "GZ autoatendimento 19.0.5.13.0"
#: o resumo do aviso de conexão (`models/mensagens.py`, `CONEXAO_AVISO_RESUMO`)
AVISO_CONEXAO = "WhatsApp da clínica desconectado"


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    raiz = env.ref("base.user_root")
    cr.execute("""
        UPDATE mail_activity a SET create_uid = %s
          FROM res_users u
         WHERE u.id = a.create_uid AND u.share
           AND (a.res_model = 'gz.clinica.adesao'
                OR (a.res_model = 'res.partner' AND a.summary = %s))
     RETURNING a.res_model
    """, (raiz.id, AVISO_CONEXAO))
    por_modelo = {}
    for (modelo,) in cr.fetchall():
        por_modelo[modelo] = por_modelo.get(modelo, 0) + 1
    _logger.warning("%s: atividades de usuário público/portal passadas ao OdooBot: %s.", PREFIXO,
                    ", ".join("%s %s" % (m, n) for m, n in sorted(por_modelo.items())) or "nenhuma")
    env.invalidate_all()

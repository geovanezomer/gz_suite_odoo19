# -*- coding: utf-8 -*-
"""FD2b (entrega 1710d, 17/10/2026): a assinatura da linha que o formulário das notas leva, calculada
pelo TESTE com a fórmula combinada (não pelo método do link) — o teste fixa o contrato: HMAC do
servidor (`odoo.tools.misc.hmac`, chave `database.secret`, escopo próprio) sobre (id do link,
impressão ATUAL do link, ref, carimbo), "<carimbo>.<hmac>", válida por 24 h.

Usado pelos auxiliares de POST das notas (aqui e no `gz_clinica_adesao`) e pelos testes da FD2b."""
import calendar

from odoo import fields
from odoo.tools.misc import hmac as hmac_do_servidor

ESCOPO_LINHA = "gz_contratos_clinica.termos.nota_linha"
VALIDADE_SEGUNDOS = 24 * 3600


def agora_epoch():
    return calendar.timegm(fields.Datetime.now().utctimetuple())


def assinar_linha(link, ref, carimbo=None, impressao=None):
    """A assinatura que o painel da linha `ref` deste link leva ("<carimbo>.<hmac>"); `impressao`
    forja a de outro endereço (o padrão é a de agora)."""
    link = link.sudo()
    carimbo = int(agora_epoch() if carimbo is None else carimbo)
    impressao = link.token_hash or "" if impressao is None else impressao
    return "%s.%s" % (carimbo, hmac_do_servidor(link.env, ESCOPO_LINHA,
                                                 (link.id, impressao, ref, carimbo)))

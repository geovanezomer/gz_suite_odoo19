# -*- coding: utf-8 -*-
"""O termo do pedido ASSINADO, como o `gz_sign` deixa — para os testes que levam um pedido à
aprovação sem passar pela assinatura de verdade.

Correção 1 da obra 0512 (Q59): o "Aprovar" exige o termo assinado em todo canal
(`gz.clinica.adesao._gz_exigir_termo_assinado`). Os testes que "simulavam o termo assinado (ou
dispensado)" tirando o termo do pedido (`contrato_id: False`) passam a pôr nele um termo assinado,
que cobre os dependentes do pedido.
"""
import base64
import hashlib
import secrets

from odoo import fields

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor


def termo_assinado(pedido):
    """Cria e devolve o termo assinado deste pedido (tipo adesão no cadastro, inclusão no resto),
    com o titular do pedido e os vínculos dos dependentes dele."""
    pedido = pedido.sudo()
    env = pedido.env(context=dict(pedido.env.context, gz_termos_desligados=marca_do_servidor(),
                                  tracking_disable=True))
    xmlid = "gz_contratos_clinica.tipo_termo_%s" % (
        "adesao" if pedido.tipo == "cadastro" else "inclusao")
    titular = pedido.titular_vinculo_id
    contrato = env["gz.contrato"].sudo().create({
        "tipo_id": env.ref(xmlid).id, "company_id": pedido.company_id.id,
        "vinculo_id": titular.id,
        "dependente_vinculo_ids": [(6, 0, (pedido.vinculo_ids - titular).ids)]})
    final = b"%PDF-1.4\n% termo assinado " + secrets.token_hex(16).encode() + b"\n%%EOF\n"
    pedido_sign = env["gz.sign.request"].sudo().create({
        "documento": base64.b64encode(b"%PDF-1.4\n% termo\n%%EOF\n"),
        "documento_nome": "termo.pdf", "company_id": pedido.company_id.id,
        "res_model": "gz.contrato", "res_id": contrato.id, "state": "assinado",
        "documento_assinado": base64.b64encode(final),
        "documento_assinado_nome": "assinado_%s.pdf" % contrato.id,
        "documento_assinado_hash": hashlib.sha256(final).hexdigest(),
        "codigo_verificacao": secrets.token_urlsafe(9)})
    contrato.with_context(gz_contrato_interno=True).write({
        "estado": "assinado", "request_id": pedido_sign.id,
        "data_assinatura": fields.Datetime.now()})
    return contrato


def simular_termo_assinado(pedido):
    """O pedido na conferência com o termo ASSINADO (o principal e a lista de termos)."""
    termo = termo_assinado(pedido)
    pedido.sudo().write({"estado": "pendente", "contrato_id": termo.id,
                         "termo_ids": [(6, 0, termo.ids)]})
    return termo

# -*- coding: utf-8 -*-
"""Download do termo pela equipe da unidade: /gz/adesao/<adesao_id>/termo/<contrato_id>.

A secretária (D1) não lê `gz.contrato` nem `gz.sign.request`: o termo do pedido chega a ela por
esta rota, que confere ANTES de qualquer `sudo` que ela pode ler o pedido (regra por empresa) e que
o termo é DESTE pedido. Assinado: os bytes exatos do PDF final (`documento_assinado`), como
download, registrado na trilha do documento. Sem assinatura ainda: o original, para ver na tela.
Pedido de outra unidade, termo de outro pedido ou id inexistente: o mesmo 404.

Fundação a0 (15/10/2026): controller sem rota. AD2G (onda a2) é a dona — decisao_admin §2.7.
"""
import base64

from odoo import http
from odoo.http import content_disposition, request

CABECALHOS_PRIVADOS = [
    ("Cache-Control", "no-store, max-age=0"),
    ("Pragma", "no-cache"),
    ("X-Content-Type-Options", "nosniff"),
    ("Referrer-Policy", "no-referrer"),
]


class GzAdesaoConferenciaController(http.Controller):

    @http.route("/gz/adesao/<int:adesao_id>/termo/<int:contrato_id>", type="http",
                auth="user", methods=["GET"], sitemap=False)
    def gz_adesao_termo(self, adesao_id, contrato_id, **_kw):
        pedido = request.env["gz.clinica.adesao"].browse(adesao_id).exists()
        # O acesso ao pedido, como quem pediu (sem sudo): a regra por empresa decide.
        if not pedido or not pedido.has_access("read"):
            raise request.not_found()
        termo = pedido._gz_termos_todos().filtered(lambda c: c.id == contrato_id)
        if not termo:
            raise request.not_found()
        assinatura = termo.request_id
        final = termo._gz_documento_final()
        if final.get("meio") == "papel":
            # FR9: o termo assinado em papel — o documento anexado (foto ou PDF), como veio.
            conteudo = base64.b64decode(final["conteudo"])
            termo.sudo().message_post(body=request.env._(
                "Termo em papel baixado na conferência do pedido %(p)s por %(u)s.",
                p=pedido.name, u=request.env.user.name), subtype_xmlid="mail.mt_note")
            return request.make_response(conteudo, headers=[
                ("Content-Type", final["mimetype"]),
                ("Content-Length", str(len(conteudo))),
                ("Content-Disposition", content_disposition(final["nome"], "attachment")),
            ] + CABECALHOS_PRIVADOS)
        if termo.estado == "assinado" and assinatura.documento_assinado:
            conteudo = base64.b64decode(assinatura.documento_assinado)
            nome = assinatura.documento_assinado_nome or "%s-assinado.pdf" % (termo.name or "termo")
            disposicao = "attachment"
            assinatura._gz_log("baixado", ip=request.httprequest.remote_addr or "", notas=request.env._(
                "Autoatendimento: pedido %(p)s, conferência por %(u)s",
                p=pedido.name, u=request.env.user.name))
        else:
            original = termo.pdf or assinatura.documento
            if not original:
                raise request.not_found()
            conteudo = base64.b64decode(original)
            nome = termo.pdf_nome or assinatura.documento_nome or "%s.pdf" % (termo.name or "termo")
            disposicao = "inline"
        nome = nome.replace("/", "-")
        return request.make_response(conteudo, headers=[
            ("Content-Type", "application/pdf"),
            ("Content-Length", str(len(conteudo))),
            ("Content-Disposition", content_disposition(nome, disposicao)),
        ] + CABECALHOS_PRIVADOS)

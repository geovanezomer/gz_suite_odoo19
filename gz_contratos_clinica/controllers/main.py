# -*- coding: utf-8 -*-
import base64

from odoo import http
from odoo.http import content_disposition, request


class GzTermos(http.Controller):

    @http.route("/gz/termo/<int:vinculo_id>/pdf", type="http", auth="user")
    def gz_termo_pdf(self, vinculo_id, **kw):
        """PDF do termo de um convênio que o usuário pode ver."""
        vinculo = request.env["gz.clinica.paciente.convenio"].browse(
            vinculo_id).exists()
        if not vinculo:
            return request.not_found()
        vinculo.check_access("read")
        contrato = vinculo.gz_termo_contrato_id.sudo()
        if not contrato:
            return request.not_found()
        # FR9: assinado em papel, o papel anexado (foto ou PDF); senão o PDF final ou o original.
        final = contrato._gz_documento_final()
        conteudo = final.get("conteudo") or contrato.pdf
        if not conteudo:
            return request.not_found()
        nome = final["nome"] if final.get("meio") == "papel" else \
            "%s.pdf" % contrato.name.replace("/", "-")
        return request.make_response(base64.b64decode(conteudo), headers=[
            ("Content-Type", final.get("mimetype") or "application/pdf"),
            ("Content-Disposition", content_disposition(nome, "inline"))])

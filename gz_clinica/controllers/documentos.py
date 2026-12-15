# -*- coding: utf-8 -*-
from odoo import http
from odoo.http import request


class GzDocumentosPublicos(http.Controller):
    """Versões anteriores dos Termos e da Política de Privacidade."""

    def _pagina(self, page_id):
        pagina = request.env["website.page"].sudo().browse(page_id).exists()
        return pagina if pagina and pagina.gz_documento_tipo() else None

    @http.route("/documentos/<int:page_id>/versoes", type="http",
                auth="public", website=True, sitemap=False)
    def gz_versoes(self, page_id, **kw):
        pagina = self._pagina(page_id)
        if not pagina:
            return request.not_found()
        return request.render("gz_clinica.documento_versoes", {
            "pagina": pagina, "revisoes": pagina.gz_revisao_ids})

    @http.route("/documentos/<int:page_id>/versao/<int:versao>", type="http",
                auth="public", website=True, sitemap=False)
    def gz_versao(self, page_id, versao, **kw):
        pagina = self._pagina(page_id)
        revisao = pagina and pagina.gz_revisao_ids.filtered(
            lambda r: r.versao == versao)[:1]
        if not revisao:
            return request.not_found()
        return request.render("gz_clinica.documento_versao", {
            "pagina": pagina, "revisao": revisao})

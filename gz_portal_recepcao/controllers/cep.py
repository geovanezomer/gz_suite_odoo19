# -*- coding: utf-8 -*-
"""Obra 0811 · REL, item 4: a rota do CEP no servidor (na ponta da cadeia LINEAR: herda a FR14).

`POST /recepcao/contratos/cep` com o token do Odoo (CSRF), pela porta única, com teto por hora e
registro ("buscou_cep", sem o CEP). Resposta sempre JSON curta: {ok, rua, bairro, cidade, uf, erro}.
Quem chama é o JS do Contrato de Dependentes e da Correção (L4)."""
from odoo import http
from odoo.http import request

from ..models.cep import ERRO_TETO, limpar_cep
from .area import AREA, porta
from .saida import GzRecepcaoSaidaCtl


class GzRecepcaoCepCtl(GzRecepcaoSaidaCtl):

    @http.route(AREA + "/cep", type="http", auth="user", website=False, sitemap=False,
                methods=["POST"])
    @porta()
    def gz_rc_cep(self, ator, cep=None, **kw):
        if not limpar_cep(cep):
            # o CEP que nem é CEP não sai da máquina nem conta no teto
            return request.make_json_response(
                self._gz_ambiente(ator)["gz.recepcao.cep"]._gz_buscar(""))
        excesso = self._gz_teto(ator, "buscou_cep", como_json=True, texto=ERRO_TETO)
        if excesso:
            return excesso
        self._gz_log()._gz_registrar("buscou_cep", empresa=ator.unidade)
        return request.make_json_response(
            self._gz_ambiente(ator)["gz.recepcao.cep"]._gz_buscar(cep))

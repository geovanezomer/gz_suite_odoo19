# -*- coding: utf-8 -*-
"""Obra 0811 (R-SEG parte 2) — as rotas do "Atualizar contato" e do "Desfazer" do número errado.

Toda rota passa pela MESMA porta (`porta`); o titular é o do "Editar contrato" (vínculo de titular
ativo, desta unidade, com contrato assinado — `gz.recepcao.contato._gz_vinculo`): de outra unidade,
de ninguém ou forjado, o MESMO 404 neutro. Funciona sem JavaScript: a gaveta é uma página; "Ver se
já confirmou" recarrega a situação.

* `GET  AREA/editar/<ref>/contato` — a gaveta (B1–B8): o contato de hoje, a recusa (B15) ou o
  formulário;
* `POST AREA/editar/<ref>/contato` — "Enviar o código" (o núcleo manda o código ao contato NOVO);
  vai para a situação da troca;
* `GET  AREA/editar/<ref>/contato/<troca>` — a situação (B9–B12) da troca que ESTA recepcionista
  começou;
* `POST …/<troca>/reenviar` e `…/<troca>/cancelar` ("Reenviar" e "Corrigir o número");
* `POST AREA/pedido/<ref>/numero_errado/desfazer` — o "Desfazer" do número errado (H1).

A área nunca recebe nem mostra o código: ele vai do núcleo ao aparelho da pessoa.
"""
from odoo import http
from odoo.http import request

from .area import AREA, _numero, porta
from .cep import GzRecepcaoCepCtl
from .contrato import _texto


class GzRecepcaoContatoCtl(GzRecepcaoCepCtl):

    def _gz_contato_modelo(self, ator):
        return self._gz_ambiente(ator)["gz.recepcao.contato"]

    def _gz_contato_abrir(self, ator):
        """Revisão p2 (I1, Minor 5): a gaveta e a situação mostram o contato COMPLETO do titular —
        teto por hora e uma linha no registro por abertura (como a ficha e o Editar). None ou a
        resposta 429."""
        excesso = self._gz_teto(ator, "abriu_contato")
        if excesso:
            return excesso
        self._gz_log()._gz_registrar("abriu_contato", empresa=ator.unidade,
                                     campo="celular e e-mail completos")
        return None

    def _gz_contato_pagina(self, ator, vinculo, erro="", celular="", email="", documento=False):
        excesso = self._gz_contato_abrir(ator)
        if excesso:
            return excesso
        Contato = self._gz_contato_modelo(ator)
        return request.render("gz_portal_recepcao.contato_form", self._gz_valores(
            ator, contato=Contato._gz_form(ator, vinculo), erro=erro, celular=celular,
            email=email, documento=documento,
            titulo="Atualizar contato · Gestão de Contratos"))

    @http.route(AREA + "/editar/<string:ref>/contato", type="http", auth="user", website=False,
                sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_contato(self, ator, ref, ato=None, **kw):
        Contato = self._gz_contato_modelo(ator)
        vinculo = Contato._gz_vinculo(ator, _numero(ref))
        if not vinculo:
            return self._gz_neutro()
        if request.httprequest.method == "GET":
            return self._gz_contato_pagina(ator, vinculo)
        # V4 (conselho V3, ENG-02; régua do dono: só a validade de 10 min e as 5 tentativas do
        # código): saiu o teto da área por hora no "Enviar o código" (envios + recusas)
        formulario = request.httprequest.form
        celular = _texto(formulario.get("celular"))
        email = _texto(formulario.get("email"))
        documento = formulario.get("documento") == "1"
        resultado = Contato._gz_iniciar(ator, vinculo, celular, email, documento, ato)
        if resultado["ok"]:
            return request.redirect(AREA + "/editar/%d/contato/%d" % (
                vinculo.id, resultado["troca"].id), code=303)
        return self._gz_contato_pagina(ator, vinculo, erro=resultado["erro"], celular=celular,
                                       email=email, documento=documento)

    @http.route(AREA + "/editar/<string:ref>/contato/<string:troca>", type="http", auth="user",
                website=False, sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_contato_situacao(self, ator, ref, troca, **kw):
        Contato = self._gz_contato_modelo(ator)
        vinculo = Contato._gz_vinculo(ator, _numero(ref))
        registro = Contato._gz_troca(ator, vinculo, _numero(troca))
        if not registro:
            return self._gz_neutro()
        excesso = self._gz_contato_abrir(ator)
        if excesso:
            return excesso
        Contato._gz_registrar_confirmada(ator, registro)
        return request.render("gz_portal_recepcao.contato_situacao", self._gz_valores(
            ator, contato=Contato._gz_form(ator, vinculo),
            situacao=Contato._gz_situacao(registro, vinculo), erro="",
            titulo="Atualizar contato · Gestão de Contratos"))

    @http.route(AREA + "/editar/<string:ref>/contato/<string:troca>/<string:acao>", type="http",
                auth="user", website=False, sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_contato_acao(self, ator, ref, troca, acao, ato=None, **kw):
        Contato = self._gz_contato_modelo(ator)
        vinculo = Contato._gz_vinculo(ator, _numero(ref))
        registro = Contato._gz_troca(ator, vinculo, _numero(troca))
        if not registro or acao not in ("reenviar", "cancelar"):
            return self._gz_neutro()
        if acao == "cancelar":
            Contato._gz_cancelar(ator, registro, ato)
            return request.redirect(AREA + "/editar/%d/contato" % vinculo.id, code=303)
        resultado = Contato._gz_reenviar(ator, registro, ato)
        if not resultado["ok"]:
            return self._gz_mensagem(ator, resultado["erro"], AREA + "/editar/%d/contato/%d" % (
                vinculo.id, registro.id))
        return request.redirect(AREA + "/editar/%d/contato/%d" % (vinculo.id, registro.id),
                                code=303)

    # ── o "Desfazer" do número errado (item 13, PRD H1) ─────────────────
    @http.route(AREA + "/pedido/<string:ref>/numero_errado/desfazer", type="http", auth="user",
                website=False, sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_numero_errado_desfazer(self, ator, ref, ato=None, **kw):
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_saiu(ator, ref)
        resultado = self._gz_acao(ator)._gz_desfazer_numero_errado(ator, pedido, ato)
        destino = AREA + "/pedido/%d" % pedido.id
        if resultado["ok"]:
            return self._gz_depois(resultado, destino, "numero_errado_desfeito")
        return self._gz_mensagem(ator, resultado["erro"], destino)

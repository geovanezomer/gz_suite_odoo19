# -*- coding: utf-8 -*-
"""Pedido em andamento: acompanhar e alterar pela página (rotas /adesao/api/pedido/*).

Fundação do upgrade do autoatendimento (onda a0, 15/10/2026): as rotas e o
`_pedido_da_sessao` vieram de `main.py` SEM mudança de comportamento (movimento puro), num
controller-filho de `GzAdesaoController` — o Odoo monta as rotas das duas classes juntas, e os
ajudantes (`_adesao_da_sessao`, `_erro`, `_suporte`) continuam herdados.

Tarefa AD2E (onda a2, decisao_admin §2.7): tudo o que manda mensagem ou mexe no termo exige o
código no celular confirmado OU o link pessoal (`/adesao/r/…`) — quem só sabe o CPF vê a
situação, sem dado pessoal, e nada mais (A11). Termo novo (recusado ou vencido) pela rota
`novo_termo`; o "salvar" devolve também a tela final (`tela`).
"""
import time

from odoo import _, http
from odoo.exceptions import UserError
from odoo.http import request

from ..models.edicao import ESTADOS_ABERTOS
from .main import SESSAO, GzAdesaoController, gravar_antes_da_sessao

#: "Assinar agora" vale 30 minutos, uma vez (main.py `/adesao/assinar`)
ASSINAR_SEGUNDOS = 1800


class GzAdesaoPedidoController(GzAdesaoController):

    def _pedido_da_sessao(self, exigir_codigo=False):
        """O pedido aberto da sessão. `exigir_codigo`: só com o código (ou
        acesso equivalente); senão basta o CPF digitado nesta sessão."""
        dados = request.session.get(SESSAO) or {}
        adesao = request.env["gz.clinica.adesao"].sudo().browse(int(dados.get("id") or 0)).exists()
        if not adesao or adesao.estado not in ESTADOS_ABERTOS:
            raise UserError(_("Este pedido já foi conferido ou encerrado. Dúvidas? Fale com a "
                              "recepção."))
        if exigir_codigo and not (adesao._gz_acesso_ok(dados.get("token"))
                                  or adesao._gz_acompanhar_ok(dados.get("ver"))):
            raise UserError(_("Confirme o código antes de continuar."))
        return adesao

    def _liberar_assinar(self, adesao):
        """O botão "Assinar agora" desta sessão (o token do gz_sign nasce no clique)."""
        if adesao._gz_termo_para_assinar():
            request.session["gz_adesao_assinar"] = {"id": adesao.id,
                                                   "ate": time.time() + ASSINAR_SEGUNDOS}
            return True
        return False

    @http.route("/adesao/api/pedido/codigo_enviar", type="jsonrpc", auth="public", website=True)
    def pedido_codigo_enviar(self, **_kw):
        try:
            adesao = self._pedido_da_sessao()
            final = adesao._gz_enviar_codigo_edicao(ip=self._ip())
        except UserError as erro:
            return self._erro(erro)
        return self._resposta_codigo(adesao, final)

    @http.route("/adesao/api/pedido/codigo", type="jsonrpc", auth="public", website=True)
    @gravar_antes_da_sessao
    def pedido_codigo(self, codigo=None, **_kw):
        try:
            adesao = self._pedido_da_sessao()
            token = adesao._gz_conferir_codigo_edicao(codigo)
        except UserError as erro:
            return self._erro(erro)
        request.session[SESSAO] = {"id": adesao.id, "token": token}
        # FM2 (2110a): o código digitado neste navegador vale para assinar por 30 minutos.
        self._autenticar_navegador(adesao)
        return dict(adesao._gz_info_edicao(), ok=True)

    @http.route("/adesao/api/pedido/reenviar_assinatura", type="jsonrpc", auth="public",
                website=True)
    @gravar_antes_da_sessao
    def pedido_reenviar_assinatura(self, **_kw):
        """A mensagem "assinar" de novo, pela fila, ao celular do pedido (termo recusado ou
        vencido: um termo novo). Exige o código ou o link pessoal (A11): só com o CPF, alguém
        dispararia mensagens ao celular de outra pessoa."""
        try:
            adesao = self._pedido_da_sessao(exigir_codigo=True)
            adesao._gz_reenviar_assinatura()
        except UserError as erro:
            return self._erro(erro)
        return {"ok": True, "assinar": self._liberar_assinar(adesao),
                "pedido": adesao._gz_situacao_publica(detalhe=True)}

    @http.route("/adesao/api/pedido/novo_termo", type="jsonrpc", auth="public", website=True)
    @gravar_antes_da_sessao
    def pedido_novo_termo(self, **_kw):
        """Termo recusado ou vencido: um termo NOVO (o recusado não se reabre), que a pessoa
        assina na hora ("Assinar agora") ou pelo link da mensagem "assinar". Exige o código ou o
        link pessoal."""
        try:
            adesao = self._pedido_da_sessao(exigir_codigo=True)
            adesao._gz_novo_termo()
        except UserError as erro:
            return self._erro(erro)
        return {"ok": True, "assinar": self._liberar_assinar(adesao),
                "pedido": adesao._gz_situacao_publica(detalhe=True)}

    @http.route("/adesao/api/pedido/assinar", type="jsonrpc", auth="public", website=True)
    @gravar_antes_da_sessao
    def pedido_assinar(self, **_kw):
        try:
            adesao = self._pedido_da_sessao(exigir_codigo=True)
            if not adesao._gz_termo_para_assinar():
                raise UserError(_("Não há termo esperando a sua assinatura."))
        except UserError as erro:
            return self._erro(erro)
        self._liberar_assinar(adesao)
        # FM2: a página abre a tela "Revise e assine" (`revisar`); o endereço do gz_sign continua
        # para quem preferir assinar por lá.
        return {"ok": True, "url": "/adesao/assinar", "revisar": self._revisar_info(adesao)}

    @http.route("/adesao/api/pedido/salvar", type="jsonrpc", auth="public", website=True)
    @gravar_antes_da_sessao
    def pedido_salvar(self, dependentes=None, titular=None, aceite=False, **_kw):
        try:
            adesao = self._adesao_da_sessao()
            if adesao.estado not in ESTADOS_ABERTOS:
                raise UserError(_("Este pedido já foi conferido e não pode mais ser alterado. "
                                  "Fale com a recepção."))
            resultado = adesao._gz_salvar_edicao(
                dependentes, titular=titular if isinstance(titular, dict) else None,
                aceite=bool(aceite))
        except UserError as erro:
            return self._erro(erro)
        revisar = None
        if resultado.get("assinar"):
            self._liberar_assinar(adesao)
            revisar = self._revisar_info(adesao)          # FM2: "Revise e assine"
        return dict(resultado, ok=True, tela=adesao._gz_tela_final(), revisar=revisar)

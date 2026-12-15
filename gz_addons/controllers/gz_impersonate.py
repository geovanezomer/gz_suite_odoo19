# -*- coding: utf-8 -*-
"""As rotas que trocam a sessão.

Trocar de usuário é operação de HTTP: o ORM mexe em registros, não em
cookies. Daí o controller.

**A troca em si são três linhas** — guardar o uid original, escrever o
novo, recalcular o token de sessão. O resto deste arquivo é o que
impede que essas três linhas virem um buraco.
"""
import logging

from odoo import _, fields, http
from odoo.exceptions import AccessError, UserError
from odoo.http import request
from odoo.service import security

from odoo.addons.web.controllers.home import Home

_logger = logging.getLogger(__name__)

#: Chaves guardadas na sessão durante a personificação.
#:
#: `gz_imp_uid` é o que permite voltar; `gz_imp_log` fecha a trilha na
#: saída. Sem o segundo, o log ficaria eternamente aberto e ninguém
#: saberia quanto tempo a personificação durou.
CHAVE_UID = "gz_imp_uid"
CHAVE_LOG = "gz_imp_log"


class GzImpersonate(Home):

    @http.route("/gz/impersonate/<int:uid>", type="http", auth="user",
                sitemap=False)
    def gz_personificar(self, uid, motivo=None, **kw):
        """Assume a sessão de outro usuário.

        **As guardas rodam no MODELO**, não aqui — `_gz_checar_
        personificacao` é chamado antes de qualquer coisa. Controller
        que valida sozinho deixa o modelo desprotegido para quem chamar
        pela API.
        """
        alvo = request.env["res.users"].browse(uid)
        if not alvo.exists():
            raise UserError(_("Usuário não encontrado."))

        try:
            alvo.sudo()._gz_checar_personificacao()
        except (AccessError, UserError) as erro:
            # Recusa explícita, não 500. O administrador precisa saber
            # POR QUE não pôde — e a mensagem do modelo já explica.
            _logger.warning(
                "GZ impersonate: %s tentou assumir %s e foi recusado: %s",
                request.env.user.login, alvo.login, erro)
            raise

        autor = request.env.user

        # **Trilha ANTES da troca.** Depois de trocar a sessão, o
        # `env.user` já é o alvo — e o log registraria o personificado
        # como autor de si mesmo.
        log = request.env["gz.impersonate.log"].sudo().create({
            "autor_id": autor.id,
            "alvo_id": alvo.id,
            "motivo": motivo or False,
            "ip": request.httprequest.remote_addr,
        })
        _logger.info(
            "GZ impersonate: %s (%s) assumiu a sessão de %s (%s).",
            autor.login, autor.id, alvo.login, alvo.id)

        request.session[CHAVE_UID] = request.session.uid
        request.session[CHAVE_LOG] = log.id
        request.session.uid = alvo.id
        request.env["res.users"]._invalidate_cache()
        request.session.session_token = security.compute_session_token(
            request.session, request.env)

        return request.redirect(self._login_redirect(alvo.id))

    @http.route("/gz/impersonate/sair", type="http", auth="user",
                sitemap=False)
    def gz_voltar(self, **kw):
        """Volta à própria sessão.

        Sem `_gz_checar_personificacao`: aqui não há privilégio a
        ganhar, só a devolver. Exigir permissão para SAIR prenderia
        quem perdeu o grupo no meio da sessão.
        """
        original = request.session.get(CHAVE_UID)
        if not original:
            return request.redirect("/odoo")

        self._gz_encerrar_trilha()
        _logger.info(
            "GZ impersonate: sessão de %s devolvida ao uid %s.",
            request.env.user.login, original)

        request.session.uid = original
        request.session.pop(CHAVE_UID, None)
        request.session.pop(CHAVE_LOG, None)
        request.env["res.users"]._invalidate_cache()
        request.session.session_token = security.compute_session_token(
            request.session, request.env)
        return request.redirect(self._login_redirect(original))

    @http.route()
    def logout(self, redirect="/web"):
        """Sair do sistema encerra a personificação primeiro.

        Sem isto, quem personifica e faz logout deixa a trilha aberta —
        e o registro fica sem fim, sugerindo que a sessão continua
        ativa.
        """
        if request.session.get(CHAVE_UID):
            self._gz_encerrar_trilha()
        return super().logout(redirect=redirect)

    # ------------------------------------------------------------------
    def _gz_encerrar_trilha(self):
        """Fecha o registro aberto, se houver.

        `sudo()` porque o usuário personificado não tem permissão de
        escrever na trilha — e não deveria ter.
        """
        log_id = request.session.get(CHAVE_LOG)
        if not log_id:
            return
        log = request.env["gz.impersonate.log"].sudo().browse(log_id)
        if log.exists() and not log.fim:
            log.write({"fim": fields.Datetime.now()})

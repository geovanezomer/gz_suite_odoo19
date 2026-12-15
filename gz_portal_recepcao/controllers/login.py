# -*- coding: utf-8 -*-
"""Login, `/my` e a conta da recepcionista (parecer 06 §5.6; A1; FR0 §6).

* **Depois do login, a área.** O `_login_redirect` (a cadeia web → portal → website, que manda o
  portal para `/my`) leva quem é da área para /recepcao/contratos — também na sessão parcial do 2FA:
  o endereço vai no `redirect` da tela do código (`/web/login/totp`), e o `_login_redirect` de
  depois do código passa por aqui de novo. O 2FA é o do usuário (A1): só senha, ou senha e código
  se ela ligou em /my/security. `redirect` de fora da área é ignorado (redirecionamento aberto).
* **`/my` não é a casa dela** (é o portal do paciente): `/my` e `/my/home` vão para a área.
* **`/my/account` fechado**: o portal troca o próprio nome e e-mail por ali (o bloqueio do Odoo só
  vale para interno), e o histórico mostra o nome ATUAL do contato. **`/my/deactivate_account`
  fechado**: a recepcionista não arquiva a si mesma (é autora da trilha). `/my/security` (senha,
  2FA, aparelhos) continua.
"""
from urllib.parse import urlsplit

from odoo import http
from odoo.http import request

from odoo.addons.portal.controllers.portal import CustomerPortal
from odoo.addons.web.controllers.home import Home

AREA = "/recepcao/contratos"


def caminho_da_area(destino):
    """`destino` é um caminho LOCAL da área (nada de outro site, `//host` ou esquema)."""
    if not isinstance(destino, str) or not destino.startswith("/") or destino.startswith("//") \
            or "\\" in destino:
        return False
    partes = urlsplit(destino)
    return not partes.scheme and not partes.netloc and (
        partes.path == AREA or partes.path.startswith(AREA + "/"))


def eh_da_area(uid):
    """O usuário `uid` é da Gestão de Contratos (ativo, portal, com o grupo; lido do banco)."""
    if not isinstance(uid, int):
        return False
    usuario = request.env["res.users"].sudo().browse(uid).exists()
    return bool(usuario) and usuario._gz_rc_eh_recepcao()


class GzRecepcaoHome(Home):

    def _login_redirect(self, uid, redirect=None):
        if eh_da_area(uid) and not caminho_da_area(redirect):
            redirect = AREA
        return super()._login_redirect(uid, redirect=redirect)


class GzRecepcaoPortal(CustomerPortal):

    @http.route()
    def home(self, **kw):
        if eh_da_area(request.session.uid):
            return request.redirect(AREA, code=303)
        return super().home(**kw)

    @http.route()
    def account(self, **kwargs):
        if eh_da_area(request.session.uid):
            return request.redirect(AREA, code=303)
        return super().account(**kwargs)

    @http.route()
    def deactivate_account(self, validation=None, password=None, **post):
        if eh_da_area(request.session.uid):
            return request.redirect(AREA, code=303)
        return super().deactivate_account(validation, password, **post)

# -*- coding: utf-8 -*-
"""Acesso e sessões na troca de contato (obra 0811, lote N1a — CD-3, SEG-2, Q10).

* **Sessões** — `res.users.gz_sessao_chave` entra no token de sessão do Odoo
  (`_get_session_token_fields`, o mesmo mecanismo do `totp_secret`/`oauth_access_token`): girada na
  troca, derruba todas as sessões abertas da pessoa (portal ou backend); vazia (antes da primeira
  troca), não muda o token de ninguém — instalar não desloga ninguém. Os aparelhos registrados
  (`res.device`) são revogados junto.
* **Quem é da equipe** — `_gz_contato_da_equipe`: o celular e o e-mail de quem é da equipe nunca viram
  o contato de um associado (SEG-3).
* **Espera de 7 dias** — o "Esqueci a senha" pedido de fora manda um link ao e-mail do cadastro: na
  espera depois de uma troca, não (A3/A4). A EQUIPE (o botão "Redefinir senha", o convite do
  portal) libera sempre: quem está no balcão é a pessoa (conselho V3, BUG-03 — a regra é "à
  distância").
* **A nota do acesso ao portal** — o Odoo anota no contato "Portal Access Granted (e-mail)"; depois
  de uma troca, o e-mail dela seria o contato anterior à vista de todo interno (CD-2): para o
  associado, a nota sai sem o e-mail.
* **O login que acompanha o e-mail** — na troca, sem o "Security Update: Login Changed" do Odoo: o
  aviso da troca (ao contato anterior) é o nosso.
"""
import secrets

from odoo import fields, models

from .contato_troca import MARCA_LOGIN_TROCA
from .gz_marcas import gz_marca


class ResUsersContato(models.Model):
    _inherit = "res.users"

    #: girada na troca de contato: as sessões abertas (portal ou backend) deixam de valer
    gz_sessao_chave = fields.Char(readonly=True, copy=False, prefetch=False,
                                  groups=fields.NO_ACCESS)

    def _get_session_token_fields(self):
        return super()._get_session_token_fields() | {"gz_sessao_chave"}

    def _gz_contato_da_equipe(self):
        """Este usuário é da equipe (o celular e o e-mail dele nunca viram o contato de um
        associado — SEG-3)? Base: interno, ou portal que não é paciente. A área estende com o
        grupo da Gestão de Contratos."""
        self.ensure_one()
        usuario = self.sudo()
        return not usuario.share or not usuario.partner_id.is_paciente

    def _gz_encerrar_sessoes(self):
        """Derruba as sessões abertas destes usuários (CD-3): gira a chave do token de sessão e
        revoga os aparelhos registrados. Devolve quantos aparelhos foram revogados."""
        usuarios = self.sudo()
        if not usuarios:
            return 0
        usuarios.write({"gz_sessao_chave": secrets.token_hex(16)})
        # o token de sessão é recalculado por SQL (`_session_token_get_values`): a chave nova tem
        # de estar no banco já, não só no cache do ORM
        usuarios.flush_recordset(["gz_sessao_chave"])
        dispositivos = self.env["res.device"].sudo().search(
            [("user_id", "in", usuarios.ids)]).filtered(lambda d: not d.is_current)
        if dispositivos:
            dispositivos._revoke()
        return len(dispositivos)

    def _action_reset_password(self, signup_type="reset"):
        """O "Esqueci a senha" pedido de FORA (a página pública, o portal — quem não é interno): na
        espera de 7 dias depois de uma troca de contato, não (o link iria ao contato recém-trocado
        — A3/A4), com o texto A7. A equipe que aperta o botão no backend libera (BUG-03)."""
        if not (self.env.context.get("install_mode") or self.env.context.get("import_file")) \
                and not self.env.user._is_internal():
            for usuario in self:
                usuario.partner_id.sudo()._gz_contato_conferir_carencia("acesso", publico=True)
        return super()._action_reset_password(signup_type=signup_type)

    def _get_portal_access_update_body(self, access_granted):
        """A nota que o `mail` deixa no contato ao dar ou tirar o acesso ao portal leva o e-mail
        do cadastro; para o associado, não: depois de uma troca, ele seria o contato ANTERIOR, lido
        por todo interno e para sempre (CD-2). O e-mail atual está na ficha."""
        if self.partner_id.sudo().is_paciente:
            return self.env._("Acesso ao portal concedido.") if access_granted \
                else self.env._("Acesso ao portal retirado.")
        return super()._get_portal_access_update_body(access_granted)

    def _notify_security_setting_update(self, subject, content, mail_values=None, **kwargs):
        """O e-mail padrão do Odoo a cada login trocado ("Security Update: Login Changed",
        `mail/models/res_users.py`) NÃO sai na troca de contato (a marca do servidor): fica fora do
        caderno de textos, não pergunta se a pessoa recebe mensagens, oferece o "Reset Password"
        que a espera de 7 dias recusa e, na aprovação, leva o IP e o navegador da equipe. O aviso da
        troca (ao contato anterior) já cobre. Só a gravação do login da troca leva a chave
        (`MARCA_LOGIN_TROCA`): os avisos de senha, e-mail, 2FA e aparelho seguem valendo."""
        if gz_marca(self.env, MARCA_LOGIN_TROCA):
            return self.env["mail.mail"]
        return super()._notify_security_setting_update(subject, content, mail_values=mail_values,
                                                        **kwargs)

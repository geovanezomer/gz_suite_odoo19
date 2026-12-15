# -*- coding: utf-8 -*-
"""Assistente "Dar acesso à Gestão de Contratos" (parecer 06 §3.3; só o administrador).

O Odoo 19 esconde os grupos de usuário PORTAL no formulário do usuário (só aparecem no modo
desenvolvedor, `res_users_views.xml`): o grupo da área é dado por aqui. O assistente:

* cria a recepcionista (usuário PORTAL nomeado, com login e e-mail próprios — o convite para criar
  a senha vai por e-mail) ou recebe um usuário portal que já existe;
* marca as unidades em que ela trabalha (`company_ids`; a empresa padrão é uma delas) e dá o grupo;
* "Tirar o acesso": tira o grupo (as unidades ficam, sem efeito) — a próxima requisição dela já não
  entra (a porta relê o grupo do banco a cada requisição);
* recusa usuário INTERNO (um usuário não pode ser os dois; o núcleo também recusa), o usuário
  modelo do portal e o responsável pelo autoatendimento de uma unidade;
* deixa no histórico do contato dela quem deu ou tirou o acesso, e quando.

`res.groups._allow_sudo_commands = False`: o grupo é gravado como o usuário de verdade (o
administrador) — sem `sudo` aqui. Nunca pelo MCP (regra do projeto).
"""
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import email_normalize

from ..models.res_users import GRUPO_RECEPCAO, _usuarios_modelo


class GzRecepcaoDarAcesso(models.TransientModel):
    _name = "gz.recepcao.dar.acesso"
    _description = "Dar acesso à Gestão de Contratos"

    modo = fields.Selection([("novo", "Criar a recepcionista (usuário novo)"),
                             ("existente", "Usuário portal que já existe")],
                            default="novo", required=True)
    usuario_id = fields.Many2one(
        "res.users", "Usuário", domain=[("share", "=", True)],
        help="Um usuário portal (sem acesso ao painel do Odoo). Usuário interno não serve: crie "
             "um usuário portal próprio para a recepcionista.")
    nome = fields.Char("Nome completo")
    email = fields.Char("E-mail (é o login)",
                        help="E-mail profissional DELA, que só ela lê: o convite para criar a "
                             "senha vai para ele, e é por ele que o gestor manda redefinir.")
    unidade_ids = fields.Many2many("res.company", string="Unidades em que trabalha",
                                   help="Ela vê e trabalha só nos pedidos da unidade escolhida na "
                                        "hora; com mais de uma, escolhe ao entrar.")
    acao = fields.Selection([("dar", "Dar o acesso"), ("tirar", "Tirar o acesso")],
                            default="dar", required=True)

    @api.onchange("usuario_id")
    def _onchange_usuario_id(self):
        if self.usuario_id:
            self.unidade_ids = self.usuario_id.company_ids

    def _gz_conferir_admin(self):
        if not self.env.user.has_group("base.group_system"):
            raise AccessError(self.env._("Só o administrador dá ou tira o acesso à Gestão de "
                                         "Contratos."))

    def action_aplicar(self):
        self.ensure_one()
        self._gz_conferir_admin()
        # FR2 (auditoria funcional do pr1, R-1): as unidades marcadas valem mesmo fora do seletor de
        # empresas do administrador (antes: "Access Error" genérico, em inglês, do multiempresa).
        # Só as empresas que o administrador TEM; a que ele não tem é dita em português.
        fora = self.unidade_ids - self.env.user.company_ids
        if fora:
            raise UserError(self.env._(
                "Você não tem acesso à unidade %s no Odoo. Peça para incluírem essa unidade no seu "
                "usuário (Configurações › Usuários) e tente de novo.",
                ", ".join(fora.mapped("name"))))
        empresas = (self.env.companies | self.unidade_ids
                    | self.usuario_id.sudo().company_ids & self.env.user.company_ids)
        return self.with_context(allowed_company_ids=empresas.ids)._gz_aplicar()

    def _gz_aplicar(self):
        grupo = self.env.ref(GRUPO_RECEPCAO)
        if self.acao == "tirar":
            usuario = self.usuario_id
            if not usuario:
                raise UserError(self.env._("Escolha o usuário."))
            usuario.write({"group_ids": [(3, grupo.id)]})
            self._gz_registrar(usuario, self.env._(
                "Acesso à Gestão de Contratos tirado por %s.", self.env.user.name))
            return {"type": "ir.actions.act_window_close"}
        if not self.unidade_ids:
            raise UserError(self.env._("Marque pelo menos uma unidade."))
        if self.modo == "existente":
            usuario = self.usuario_id
            if not usuario:
                raise UserError(self.env._("Escolha o usuário portal."))
            if usuario._is_internal():
                raise UserError(self.env._(
                    "%s é usuário interno (do painel do Odoo). A Gestão de Contratos é para "
                    "usuário PORTAL: crie um usuário novo para a recepcionista.", usuario.name))
            if usuario._is_public() or usuario in _usuarios_modelo(self.env):
                raise UserError(self.env._("Este usuário não pode receber o acesso."))
            empresa = usuario.company_id if usuario.company_id in self.unidade_ids \
                else self.unidade_ids[:1]
            usuario.write({"company_ids": [(6, 0, self.unidade_ids.ids)],
                           "company_id": empresa.id,
                           "group_ids": [(4, grupo.id)]})
        else:
            email = email_normalize(self.email or "")
            if not (self.nome or "").strip() or not email:
                raise UserError(self.env._("Informe o nome completo e um e-mail válido."))
            if self.env["res.users"].sudo().with_context(active_test=False).search_count(
                    [("login", "=", email)]):
                raise UserError(self.env._(
                    "Já existe um usuário com o login %s: escolha \"Usuário portal que já "
                    "existe\".", email))
            usuario = self.env["res.users"].create({
                "name": self.nome.strip(), "login": email, "email": email,
                "company_id": self.unidade_ids[:1].id,
                "company_ids": [(6, 0, self.unidade_ids.ids)],
                "group_ids": [(6, 0, [self.env.ref("base.group_portal").id, grupo.id])],
            })
        self._gz_registrar(usuario, self.env._(
            "Acesso à Gestão de Contratos dado por %(u)s. Unidades: %(e)s.",
            u=self.env.user.name, e=", ".join(self.unidade_ids.mapped("name"))))
        return {"type": "ir.actions.act_window_close"}

    def _gz_registrar(self, usuario, texto):
        usuario.partner_id.sudo().message_post(body=texto, message_type="comment",
                                               subtype_xmlid="mail.mt_note")

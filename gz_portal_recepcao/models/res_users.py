# -*- coding: utf-8 -*-
"""Quem é da Gestão de Contratos e as travas do grupo (parecer 06 §3.4).

* `_gz_rc_eh_recepcao`: usuário ATIVO, PORTAL (`share`) e com o grupo. Ser portal não prova nada
  (o cadastro livre b2c cria usuário portal para qualquer pessoa): conta o GRUPO.
* O grupo nunca no usuário modelo do portal (`base.template_portal_user_id`, o do parâmetro e o do
  xmlid): todo cadastro novo nasceria recepcionista. Travado pelos DOIS lados da relação (o usuário
  e o grupo — lição do achado 4 da auditoria de 16/10/2026: a restrição só em `res.users` não dispara
  quando se grava pelo grupo).
* A recepcionista da área não é responsável pelo autoatendimento de nenhuma unidade (o responsável
  recebe atividade e link do backend). A outra metade da trava fica em `res.company`.
* Interno com o grupo: recusado pelo próprio núcleo (`_check_disjoint_groups`), porque o grupo
  implica o portal — não há código aqui para isso.
"""
from odoo import api, models
from odoo.exceptions import AccessError, ValidationError

GRUPO_RECEPCAO = "gz_portal_recepcao.group_recepcao_contratos"
#: R1-B1 (segurança do pr1): o que muda a identidade EXIBIDA da recepcionista (o nome no topo, na
#: marca-d'água das fotos e como autora das notas; o e-mail/telefone do contato; a foto e a
#: assinatura). O Odoo deixa o usuário gravar esses campos do PRÓPRIO usuário por RPC
#: (`res.users.SELF_WRITEABLE_FIELDS`, `write` em `sudo`); para quem é da área, só o administrador
#: muda (o assistente / a ficha do usuário). `SELF_WRITEABLE_FIELDS` fica em cache para todos os
#: usuários (`_self_accessible_fields`, ormcache "stable"): a trava é no `write`.
IDENTIDADE = ("name", "email", "phone", "login", "image_1920", "signature", "partner_id",
              "livechat_username")


def _usuarios_modelo(env):
    """Os usuários modelo do portal: o do parâmetro `base.template_portal_user_id` (o que o cadastro
    livre copia) e o do xmlid."""
    Usuario = env["res.users"].sudo().with_context(active_test=False)
    modelos = Usuario.browse()
    valor = env["ir.config_parameter"].sudo().get_param("base.template_portal_user_id", "")
    if isinstance(valor, str) and valor.strip().isdigit() and valor.strip().isascii():
        modelos |= Usuario.browse(int(valor.strip())).exists()
    modelo = env.ref("base.template_portal_user_id", raise_if_not_found=False)
    if modelo:
        modelos |= modelo.sudo()
    return modelos


class ResUsersRecepcao(models.Model):
    _inherit = "res.users"

    def _gz_rc_eh_recepcao(self):
        """O usuário é da Gestão de Contratos: ativo, portal e com o grupo (lido agora, do banco)."""
        self.ensure_one()
        usuario = self.sudo()
        return bool(usuario.active and usuario.share and usuario.has_group(GRUPO_RECEPCAO))

    def _gz_rc_tem_grupo(self):
        """Portal com o grupo da Gestão de Contratos — ativo ou não (o arquivado volta com o mesmo
        contato): para as regras do CONTATO, que valem também para quem saiu da equipe."""
        self.ensure_one()
        usuario = self.sudo()
        return bool(usuario.share and usuario.has_group(GRUPO_RECEPCAO))

    def _gz_contato_da_equipe(self):
        """Obra 0811 (N1a, SEG-3): a recepcionista da área é da equipe — também quando é associada
        (portal E paciente): o celular e o e-mail dela nunca viram o contato de outro associado."""
        return super()._gz_contato_da_equipe() or self._gz_rc_tem_grupo()

    def write(self, vals):
        """R1-B1: a recepcionista da área não troca o próprio nome, e-mail, telefone, foto nem
        assinatura (o próprio registro, fora de `sudo`)."""
        if not self.env.su and self.env.user in self and set(IDENTIDADE) & set(vals) \
                and self.env.user._gz_rc_eh_recepcao():
            raise AccessError(self.env._(
                "Na Gestão de Contratos, o nome, o e-mail e o telefone da recepcionista são "
                "alterados só pelo administrador."))
        return super().write(vals)

    @api.constrains("group_ids")
    def _check_gz_rc_grupo(self):
        grupo = self.env.ref(GRUPO_RECEPCAO, raise_if_not_found=False)
        if not grupo:
            return
        com_grupo = self.sudo().filtered(lambda u: grupo in u.all_group_ids)
        if not com_grupo:
            return
        _gz_rc_conferir(self.env, com_grupo)


class ResGroupsRecepcao(models.Model):
    _inherit = "res.groups"

    @api.constrains("user_ids", "implied_ids")
    def _check_gz_rc_grupo(self):
        grupo = self.env.ref(GRUPO_RECEPCAO, raise_if_not_found=False)
        if not grupo:
            return
        if grupo in self.sudo() or grupo in self.sudo().all_implied_ids:
            _gz_rc_conferir(self.env, grupo.sudo().with_context(active_test=False).all_user_ids)


def _gz_rc_conferir(env, usuarios):
    """As travas para os usuários que têm (ou passam a ter) o grupo."""
    if usuarios & _usuarios_modelo(env):
        raise ValidationError(env._(
            "O grupo \"Gestão de Contratos (recepção)\" não pode estar no usuário modelo do portal: "
            "todo cadastro novo pelo site nasceria recepcionista."))
    responsaveis = env["res.company"].sudo().search(
        [("gz_adesao_responsavel_ids", "in", usuarios.ids)], limit=1)
    if responsaveis:
        raise ValidationError(env._(
            "Quem tem a Gestão de Contratos (usuário portal) não pode ser responsável "
            "pelos pedidos do site da unidade %s: o responsável recebe tarefas e links do Odoo.",
            responsaveis.name))

# -*- coding: utf-8 -*-
"""Assistente "Arquivar os usuários de Conferência da unidade" (parecer 07 §11.2, item 7; só o
administrador).

Depois que a recepção de uma unidade migrou para a Gestão de Contratos, os usuários INTERNOS da
secretária ("Conferência da unidade", `gz_clinica_adesao.group_conferencia`) saem: tira 214 modelos
legíveis do alcance de quem só conferia. **Só arquiva** (`active = False`): o usuário, os grupos, a
autoria no chatter e na trilha do `gz_sign` ficam — reverter é desarquivar (o mesmo assistente,
"Reativar", ou Configurações › Usuários › Arquivados). Nunca apaga.

Ficam de fora (não aparecem para arquivar): o administrador do sistema, quem está usando o
assistente e o responsável pelo autoatendimento de alguma unidade (recebe as tarefas: troque o
responsável antes). Quem tem a conferência em OUTRA unidade também aparece, com o aviso: arquivar
tira o acesso dele em todas.

R4e (BAIXO da auditoria funcional R4, decisão do conselho): quem tem QUALQUER outro grupo interno
além da Conferência (ex.: "Recepção (Clínica)": agenda, check-in) NÃO é arquivado — arquivar tira o
login inteiro e pararia a outra função. Fica à parte, no aviso: "não arquivado: usa também
<grupos>"; o administrador resolve à mão (tira a Conferência no usuário).

`res.users` é gravado como o usuário de verdade (o administrador), sem `sudo`; nunca pelo MCP (regra
do projeto).
"""
from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

GRUPO_CONFERENCIA = "gz_clinica_adesao.group_conferencia"
#: grupos técnicos (preferências, não papéis): não contam como "outro grupo interno"
GRUPOS_TECNICOS = ("base.group_no_one", "base.group_multi_company", "base.group_multi_currency",
                   "base.group_allow_export")


class GzRecepcaoArquivarConferencia(models.TransientModel):
    _name = "gz.recepcao.arquivar.conferencia"
    _description = "Arquivar os usuários de Conferência da unidade"

    unidade_id = fields.Many2one("res.company", "Unidade", required=True,
                                 default=lambda self: self.env.company)
    acao = fields.Selection([("arquivar", "Arquivar (a unidade já usa a Gestão de Contratos)"),
                             ("reativar", "Reativar (desfazer)")],
                            default="arquivar", required=True)
    usuario_ids = fields.Many2many(
        "res.users", string="Usuários", compute="_compute_usuario_ids", store=True,
        readonly=False, context={"active_test": False}, domain=[("share", "=", False)],
        help="Os usuários internos com \"Conferência da unidade\" e esta unidade marcada. Tire da "
             "lista quem não deve mudar.")
    aviso = fields.Text(compute="_compute_aviso")

    def _gz_conferir_admin(self):
        if not self.env.user.has_group("base.group_system"):
            raise AccessError(self.env._("Só o administrador arquiva ou reativa usuários."))

    @api.model
    def _gz_outros_grupos(self, usuario):
        """Os grupos internos do usuário ALÉM da Conferência (e do que ela já implica), sem os
        técnicos; só os "de cima" (o que outro desses já implica não se repete)."""
        grupo = self.env.ref(GRUPO_CONFERENCIA, raise_if_not_found=False)
        if not grupo:
            return self.env["res.groups"]
        tecnicos = self.env["res.groups"].browse(
            [g.id for g in (self.env.ref(x, raise_if_not_found=False) for x in GRUPOS_TECNICOS)
             if g])
        extras = usuario.sudo().all_group_ids - grupo.sudo().all_implied_ids - tecnicos
        implicados = {g.id for e in extras for g in (e.all_implied_ids - e)}
        return extras.filtered(lambda g: g.id not in implicados)

    @api.model
    def _gz_da_unidade(self, unidade, acao):
        """Os usuários internos com Conferência nesta unidade, fora o administrador, quem usa o
        assistente e os responsáveis do autoatendimento."""
        grupo = self.env.ref(GRUPO_CONFERENCIA, raise_if_not_found=False)
        if not grupo or not unidade:
            return self.env["res.users"]
        usuarios = self.env["res.users"].with_context(active_test=False).search(
            [("all_group_ids", "in", grupo.ids), ("company_ids", "in", unidade.ids),
             ("share", "=", False), ("active", "=", acao != "reativar")])
        responsaveis = self.env["res.company"].sudo().search([]).mapped(
            "gz_adesao_responsavel_ids")
        return usuarios.filtered(lambda u: u != self.env.user
                                 and not u.has_group("base.group_system")
                                 and u not in responsaveis)

    @api.model
    def _gz_candidatos(self, unidade, acao):
        usuarios = self._gz_da_unidade(unidade, acao)
        if acao == "reativar":
            return usuarios
        return usuarios.filtered(lambda u: not self._gz_outros_grupos(u))

    @api.model
    def _gz_nao_arquivados(self, unidade):
        """{usuário: grupos} — os que têm Conferência nesta unidade e também outro papel."""
        return {usuario: outros for usuario in self._gz_da_unidade(unidade, "arquivar")
                for outros in [self._gz_outros_grupos(usuario)] if outros}

    @api.depends("unidade_id", "acao")
    def _compute_usuario_ids(self):
        for wiz in self:
            wiz.usuario_ids = wiz._gz_candidatos(wiz.unidade_id, wiz.acao)

    @api.depends("usuario_ids", "unidade_id", "acao")
    def _compute_aviso(self):
        for wiz in self:
            linhas = []
            outras = wiz.usuario_ids.filtered(lambda u: u.company_ids - wiz.unidade_id)
            if outras and wiz.acao == "arquivar":
                linhas.append(self.env._(
                    "Têm também outra unidade (arquivar tira o acesso em todas): %s.",
                    ", ".join(outras.mapped("name"))))
            if wiz.acao == "arquivar":
                for usuario, outros in wiz._gz_nao_arquivados(wiz.unidade_id).items():
                    linhas.append(self.env._(
                        "Não arquivado: %(u)s usa também %(g)s. Tire a Conferência no usuário, "
                        "à mão.", u=usuario.name,
                        g=", ".join(sorted(outros.mapped("display_name")))))
            if wiz.acao == "arquivar" and wiz.unidade_id and not wiz.unidade_id.gz_rc_ligada:
                linhas.append(self.env._("A Gestão de Contratos ainda está DESLIGADA nesta "
                                         "unidade: a recepção ficaria sem ferramenta."))
            wiz.aviso = "\n".join(linhas) or False

    def action_aplicar(self):
        self.ensure_one()
        self._gz_conferir_admin()
        permitidos = self._gz_candidatos(self.unidade_id, self.acao)
        fora = self.usuario_ids - permitidos
        if fora:
            raise UserError(self.env._(
                "Estes usuários não podem ser %(a)s por aqui: %(u)s.",
                a=self.env._("arquivados") if self.acao == "arquivar" else self.env._("reativados"),
                u=", ".join(fora.mapped("name"))))
        if not self.usuario_ids:
            raise UserError(self.env._("Nenhum usuário para %s.",
                                       self.env._("arquivar") if self.acao == "arquivar"
                                       else self.env._("reativar")))
        ativo = self.acao == "reativar"
        for usuario in self.usuario_ids:
            usuario.write({"active": ativo})
            self._gz_registrar(usuario, ativo)
        return {"type": "ir.actions.act_window_close"}

    def _gz_registrar(self, usuario, ativo):
        """A nota no contato do usuário: quem arquivou (ou reativou) e quando."""
        usuario.partner_id.sudo().message_post(body=self.env._(
            "%(o)s por %(u)s (Gestão de Contratos: %(e)s já usa a área da recepção).",
            o=self.env._("Usuário reativado") if ativo else self.env._(
                "Usuário de Conferência da unidade arquivado"),
            u=self.env.user.name, e=self.unidade_id.name),
            message_type="comment", subtype_xmlid="mail.mt_note")

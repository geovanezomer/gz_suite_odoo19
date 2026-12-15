# -*- coding: utf-8 -*-
"""Assumir a sessão de outro usuário, para ver o sistema pelos olhos dele.

**Para que serve.** O administrador precisa conferir o que o paciente vê
no portal, ou o que a recepcionista vê na fila. Descrever a tela não
substitui abri-la: metade dos defeitos desta base apareceu justamente
porque quem testava estava logado como interno, e o interno lê tudo.

---

**O que este módulo faz diferente dos dois de mercado que avaliei**
(`auth_impersonate_user` e `impersonate_login`, ambos em 31/08/2026):

**1. Registra sempre, e o registro é imutável.**
Os dois de mercado permitem trocar de sessão; só um deles registra. Aqui
a trilha é obrigatória e não pode ser editada nem apagada — é dado de
auditoria, e auditoria que o auditado pode alterar não é auditoria.

**2. Recusa alvo com mais poder que o autor.**
Nenhum dos dois verifica isso. Sem a guarda, um usuário com o direito de
personificar poderia assumir a sessão do administrador — o que
transforma a funcionalidade numa escada de privilégio.

**3. Não personifica quem tem dado clínico aberto.**
Assumir a sessão de um médico dá acesso ao prontuário de todos os
pacientes dele, sem que nenhum deles saiba. Personificar profissional de
saúde exige o grupo dedicado, separado do de administrador comum.

**4. Marca a sessão visualmente.**
Quem esquece que está personificando toma decisão achando que é outra
pessoa. A faixa fica visível o tempo todo.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

_logger = logging.getLogger(__name__)


class GzImpersonateLog(models.Model):
    """A trilha: quem assumiu quem, quando, e por quê.

    **Imutável por desenho.** `write` e `unlink` recusam sempre — nem
    para o administrador. O registro existe para responder "quem estava
    logado como o Dr. Silva quando aquele prontuário foi alterado?", e
    uma trilha editável não responde nada.
    """

    _name = "gz.impersonate.log"
    _description = "Trilha de personificação"
    _order = "inicio desc, id desc"
    _rec_name = "inicio"

    autor_id = fields.Many2one(
        "res.users", string="Quem assumiu", required=True,
        readonly=True, index=True, ondelete="restrict")
    alvo_id = fields.Many2one(
        "res.users", string="Sessão assumida", required=True,
        readonly=True, index=True, ondelete="restrict")
    motivo = fields.Char(
        string="Motivo", readonly=True,
        help="Por que foi necessário. Em branco quando não informado — "
             "a personificação não é bloqueada por falta de motivo, "
             "mas a ausência fica registrada.")
    inicio = fields.Datetime(
        string="Início", required=True, readonly=True,
        default=fields.Datetime.now, index=True)
    fim = fields.Datetime(
        string="Fim", readonly=True,
        help="Quando voltou à própria sessão. Vazio significa que a "
             "sessão terminou por expiração, não por saída explícita.")
    ip = fields.Char(string="IP de origem", readonly=True)
    company_id = fields.Many2one(
        "res.company", string="Empresa", readonly=True,
        default=lambda self: self.env.company)

    def write(self, vals):
        """Só o `fim` pode ser gravado, e uma vez só.

        Fechar o registro é parte do ciclo — o resto é imutável. Sem a
        exceção o log ficaria eternamente aberto; com ela irrestrita,
        alguém reescreveria a trilha.
        """
        if set(vals) - {"fim"}:
            raise UserError(_(
                "A trilha de personificação não pode ser alterada. "
                "Ela existe para responder quem assumiu qual sessão e "
                "quando — e trilha editável não responde nada."))
        if any(rec.fim for rec in self):
            raise UserError(_(
                "Este registro já foi encerrado."))
        return super().write(vals)

    def unlink(self):
        raise UserError(_(
            "A trilha de personificação não pode ser apagada. Se o "
            "volume incomodar, filtre por período em vez de excluir."))


class ResUsers(models.Model):
    _inherit = "res.users"

    gz_pode_personificar = fields.Boolean(
        string="Pode personificar", compute="_compute_gz_pode_personificar",
        help="Se este usuário tem o direito de assumir a sessão de "
             "outro. Uso interno da tela.")

    @api.depends_context("uid")
    def _compute_gz_pode_personificar(self):
        """Quem PODE personificar é sempre o usuário da sessão.

        Não é propriedade do registro que está sendo lido — daí o
        `depends_context("uid")`. Sem ele o campo ficaria em cache com
        o valor de outro usuário.
        """
        pode = self.env.user.has_group("gz_addons.group_gz_impersonate")
        for rec in self:
            rec.gz_pode_personificar = pode

    # ------------------------------------------------------------------
    def _gz_checar_personificacao(self):
        """As guardas, antes de trocar a sessão.

        Método separado do controller porque as verificações precisam
        rodar também quando alguém chama o botão pela API — controller
        que valida sozinho deixa o modelo desprotegido.
        """
        self.ensure_one()
        autor = self.env.user

        if not autor.has_group("gz_addons.group_gz_impersonate"):
            raise AccessError(_(
                "Você não tem permissão para assumir a sessão de "
                "outro usuário."))

        if self == autor:
            raise UserError(_("Você já está nesta sessão."))

        if not self.active:
            raise UserError(_(
                "%s está arquivado. Reative o usuário antes."
            ) % self.display_name)

        # **Alvo com mais poder que o autor é escada de privilégio.**
        #
        # Sem esta guarda, quem tem o direito de personificar assume a
        # sessão do administrador e passa a poder tudo — inclusive
        # conceder a si mesmo o que faltava.
        if self.has_group("base.group_system") and not \
                autor.has_group("base.group_system"):
            raise AccessError(_(
                "Não é possível assumir a sessão de um administrador "
                "do sistema."))

        # **Profissional de saúde tem prontuário aberto.**
        #
        # Assumir a sessão de um médico dá acesso ao histórico clínico
        # de todos os pacientes dele, sem que nenhum saiba. Exige o
        # grupo dedicado — que a clínica concede a quem responde pela
        # LGPD, não a todo administrador.
        clinico = (
            self.has_group("gz_clinica.group_medico")
            or self.has_group("gz_clinica.group_dentista")
        ) if "gz.clinica.consulta" in self.env else False
        if clinico and not autor.has_group(
                "gz_addons.group_gz_impersonate_clinico"):
            raise AccessError(_(
                "%s é profissional de saúde, e a sessão dele dá acesso "
                "ao prontuário dos pacientes.\n\n"
                "Personificar profissional exige a permissão "
                "'Personificar profissional de saúde', concedida "
                "separadamente."
            ) % self.display_name)
        return True

    def action_gz_personificar(self):
        """Botão na ficha do usuário.

        Devolve `ir.actions.act_url` porque trocar a sessão é operação
        de HTTP — o ORM não tem como fazê-lo, e a URL leva ao
        controller que faz.
        """
        self.ensure_one()
        self._gz_checar_personificacao()
        return {
            "type": "ir.actions.act_url",
            "target": "self",
            "url": "/gz/impersonate/%s" % self.id,
        }

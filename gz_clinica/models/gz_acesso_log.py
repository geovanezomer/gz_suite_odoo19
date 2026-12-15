# -*- coding: utf-8 -*-
"""Registro de acesso a prontuário.

**Por que existe.** A decisão de produto é que todos leem tudo — o que
é razoável numa clínica pequena, onde restringir leitura atrapalha mais
que protege: a recepção precisa ver a agenda, a enfermagem precisa ver
alergia, o médico cobre férias do colega.

Mas dado de saúde é **sensível** pela LGPD, e a defesa deixa de ser
"ninguém vê" e passa a ser **"sabe-se quem viu"**. Numa auditoria ou
numa reclamação, a pergunta não é se havia restrição — é quem abriu o
prontuário de fulano em tal dia.

Registrar custa pouco e muda a conversa inteira.

## Por que só abertura de formulário

Registrar toda leitura encheria a tabela com listagens e relatórios, e
volume demais é a forma mais eficaz de tornar um log inútil — ninguém
audita um milhão de linhas por mês.

O que importa é **alguém abriu o prontuário deste paciente**. Isso
acontece no `read` de um registro específico, com o contexto de
formulário. É o evento que uma auditoria procura.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class GzClinicaAcessoLog(models.Model):
    _name = "gz.clinica.acesso.log"
    _description = "Acesso a prontuário"
    _order = "create_date desc"
    _rec_name = "paciente_id"

    user_id = fields.Many2one(
        "res.users", string="Usuário", required=True, index=True,
        ondelete="restrict", help="Quem acessou o prontuário.")
    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", required=True, index=True,
        ondelete="restrict", help="Paciente cujo prontuário foi acessado.")
    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta", index=True,
        ondelete="set null", help="Atendimento acessado.")
    data = fields.Datetime(
        "Momento", required=True, index=True,
        default=fields.Datetime.now, help="Quando o acesso ocorreu. Registro exigido pela LGPD; não se altera.")
    papeis = fields.Char(
        "Papéis do usuário",
        help="Guardado no momento do acesso. O papel de hoje não explica "
             "um acesso de dois anos atrás.")
    company_id = fields.Many2one(
        "res.company", string="Empresa", default=lambda self: self.env.company)

    def write(self, vals):
        """Log não se edita — seria a negação do que ele serve.

        **Inclusive para o administrador**, que por decisão de produto
        tem acesso a tudo o mais. Isto não é restrição de papel: é
        propriedade do registro.

        Auditoria que o auditado pode editar não é auditoria. O ACL
        reflete isso — `perm_write=0` para todos os grupos, sem
        exceção.

        `UserError` de `odoo.exceptions`, não `models.UserError`: o
        segundo não existe, e a primeira versão só falharia quando
        alguém tentasse editar — que é justamente quando o log mais
        precisa funcionar.
        """
        raise UserError(_(
            "Registros de acesso a prontuário não podem ser alterados. "
            "Log editável não serve como auditoria."))

    def unlink(self):
        """Nem se apaga. Expurgo por retenção é outra coisa, e passaria
        por cron com critério de idade — não por exclusão manual."""
        raise UserError(_(
            "Registros de acesso a prontuário não podem ser excluídos."))

    @api.private
    @api.model
    def gz_registrar(self, paciente, consulta=None):
        """Registra um acesso, sem derrubar nada se falhar.

        Falha aqui não pode impedir o atendimento: o log é acessório, e
        travar a consulta de um paciente porque a auditoria não gravou
        seria inverter a hierarquia entre as duas coisas.

        Mas a falha vai para o log do sistema — silêncio total faria a
        auditoria parecer completa quando não está.

        O savepoint é o que separa "não derruba" de "derruba depois":
        falha de BANCO no INSERT, sem ele, deixava a transação abortada
        no PostgreSQL, e o passo seguinte do atendimento (abrir o
        prontuário, gravar a evolução) caía com "current transaction is
        aborted". Com ele, só o registro do log é desfeito.
        """
        if not paciente:
            return False
        try:
            Mixin = self.env["gz.clinica.papeis.mixin"]
            with self.env.cr.savepoint():
                return self.sudo().create({
                    "user_id": self.env.user.id,
                    "paciente_id": paciente.id,
                    "consulta_id": consulta.id if consulta else False,
                    "papeis": ", ".join(Mixin._gz_papeis_do_usuario()) or "—",
                })
        except Exception:  # noqa: BLE001
            _logger.exception(
                "GZ clínica: falha ao registrar acesso ao prontuário do "
                "paciente %s por %s", paciente.id, self.env.user.login)
            return False


class GzClinicaConsultaComLog(models.Model):
    _inherit = "gz.clinica.consulta"

    @api.private
    def gz_abrir_prontuario(self):
        """Ponto único de registro, chamado ao abrir a consulta.

        Método explícito em vez de sobrescrever `read`: `read` é chamado
        dezenas de vezes por listagem, relatório e campo relacionado, e
        registrar tudo produziria volume que ninguém audita.

        O que interessa é a abertura deliberada do prontuário.
        """
        self.ensure_one()
        self.env["gz.clinica.acesso.log"].gz_registrar(
            self.paciente_id, self)
        return {
            "type": "ir.actions.act_window",
            "res_model": "gz.clinica.consulta",
            "res_id": self.id,
            "view_mode": "form",
        }

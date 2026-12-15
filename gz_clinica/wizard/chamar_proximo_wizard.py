# -*- coding: utf-8 -*-
from odoo import _, api, fields, models
from odoo.exceptions import UserError


class ChamarProximoWizard(models.TransientModel):
    _name = "gz.clinica.chamar.proximo.wizard"
    _description = "Chamar Próximo Paciente"

    profissional_id = fields.Many2one(
        "hr.employee",
        string="Profissional",
        required=True,
        domain=[("is_profissional_saude", "=", True)],
        default=lambda self: self._default_profissional(), help="Profissional que vai chamar.")
    proximo_paciente_id = fields.Many2one(
        "res.partner",
        string="Próximo da Fila",
        compute="_compute_proximo", help="Próximo paciente da fila deste profissional.")
    qtd_aguardando = fields.Integer(
        string="Pacientes Aguardando", compute="_compute_proximo", help="Pacientes esperando este profissional.")

    @api.model
    def _default_profissional(self):
        """Sugere o profissional conectado.

        sudo() obrigatório: sem ele o Odoo redireciona a busca em
        hr.employee para hr.employee.public quando o usuário não tem
        permissão de RH — e lá is_profissional_saude não existe. O erro
        é "Invalid field hr.employee.public.is_profissional_saude", que
        não sugere permissão.

        E o médico comum não tem permissão de RH: prescreve e não vê
        ficha de funcionário. Ou seja, quebrava justamente para quem
        mais usa este wizard, ao abrir "Chamar Próximo".

        Buscar o próprio vínculo com sudo é seguro: o domínio prende em
        env.uid, então ninguém descobre nada sobre outro funcionário.
        """
        emp = self.env["hr.employee"].sudo().search(
            [
                ("is_profissional_saude", "=", True),
                ("user_id", "=", self.env.uid),
            ],
            limit=1,
        )
        return emp.id if emp else False

    @api.depends("profissional_id")
    def _compute_proximo(self):
        for rec in self:
            if not rec.profissional_id:
                rec.proximo_paciente_id = False
                rec.qtd_aguardando = 0
                continue
            dominio = [
                ("profissional_id", "=", rec.profissional_id.id),
                ("estado", "=", "aguardando"),
            ]
            Fila = self.env["gz.clinica.fila"]

            # Duas consultas enxutas, no lugar de trazer a fila inteira.
            #
            # A versão anterior fazia `search()` sem limite e usava o
            # resultado para duas coisas: o primeiro da fila e a
            # contagem. Com quarenta pacientes aguardando, carregava
            # quarenta registros — e seus pacientes, e seus profissionais
            # pelo prefetch — para ler UM nome e um número.
            #
            # `search(limit=1)` traz um. `search_count` devolve um
            # inteiro do banco, sem materializar nada. Este compute roda
            # a cada abertura do wizard, na recepção, o dia todo.
            proximo = Fila.search(dominio, order="hora_entrada_fila asc",
                                  limit=1)
            rec.proximo_paciente_id = proximo.paciente_id.id if proximo else False
            rec.qtd_aguardando = Fila.search_count(dominio)

    def action_chamar_proximo(self):
        self.ensure_one()
        fila = self.env["gz.clinica.fila"].search(
            [
                ("profissional_id", "=", self.profissional_id.id),
                ("estado", "=", "aguardando"),
            ],
            order="hora_entrada_fila asc",
            limit=1,
        )
        if not fila:
            raise UserError(_("Não há pacientes aguardando para este profissional."))
        fila.action_chamar()
        return {
            "type": "ir.actions.act_window",
            "name": _("Atendimento"),
            "res_model": "gz.clinica.consulta",
            "view_mode": "form",
            "res_id": fila.consulta_id.id,
        }

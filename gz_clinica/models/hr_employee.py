# -*- coding: utf-8 -*-
"""
Extensão de hr.employee — dados de profissional de saúde.

Aproveita o módulo Funcionários nativo do Odoo (presença, departamento,
cargo, usuário vinculado) e adiciona apenas os campos clínicos.
O campo user_id já é nativo do hr.employee — não precisa de
clinica_user_id como antes.
"""
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    is_profissional_saude = fields.Boolean(
        "Profissional de Saúde", default=False,
        help="Quando marcado, este funcionário aparece no campo 'Profissional' "
             "ao agendar consultas.",
    )
    faz_triagem = fields.Boolean(
        "Faz Triagem", default=False,
        help="Quando marcado (junto com 'Profissional de Saúde'), este "
             "funcionário aparece na lista de 'Responsável pela Triagem'. "
             "Normalmente usado para enfermeiros e técnicos.",
    )
    tipo_profissional = fields.Selection(
        [
            ("recepcionista", "Recepcionista"),
            ("medico", "Médico(a)"),
            ("dentista", "Dentista"),
            ("enfermeiro", "Enfermeiro(a)"),
            ("tecnico", "Técnico(a)"),
            ("supervisor", "Supervisor(a)"),
        ],
        string="Tipo", help="Função na clínica. Define o que aparece no atendimento (odontograma para dentista, triagem para enfermagem).")
    perfil_acesso = fields.Selection(
        [
            ("recepcao", "Recepção"),
            ("triagem", "Triagem / Enfermagem"),
            ("medico", "Médico"),
            ("dentista", "Dentista"),
            ("gestor", "Gestor Clínico"),
            ("gestor_rede", "Gestor da Rede (Admin)"),
        ],
        string="Perfil de Acesso",
        groups="base.group_system",
        help="Define quais menus do sistema clínico este funcionário "
             "enxerga. Ao salvar, os grupos de segurança do usuário "
             "vinculado são ajustados automaticamente.\n\n"
             "• Recepção — Recepção, Sala Espera, Triagem\n"
             "• Triagem — Recepção, Sala Espera, Triagem\n"
             "• Médico — Consultório Médico\n"
             "• Dentista — Consultório Odontológico\n"
             "• Gestor — Tudo da filial\n"
             "• Gestor Rede — Tudo + Configurações + Multi-filial\n\n"
             "⚠ Somente administradores do sistema podem alterar este campo.",
    )
    registro_conselho = fields.Char(
        "Registro no Conselho",
        help="CRM (médico), CRO (dentista), COREN (enfermagem)",
    )
    especialidade_id = fields.Many2one(
        "gz.clinica.especialidade", string="Especialidade", help="Especialidade exibida ao paciente no agendamento e na lista de espera.")
    consultorio_id = fields.Many2one(
        "gz.clinica.consultorio", string="Consultório Padrão", help="Sala sugerida ao agendar com este profissional.")

    def _sincronizar_perfil_acesso(self):
        """Sincroniza o campo 'Perfil de Acesso' com os grupos de
        segurança nativos do Odoo. Chamado automaticamente ao
        salvar o funcionário."""
        mapa_perfil_grupo = {
            "recepcao":     "gz_clinica.group_recepcao",
            "triagem":      "gz_clinica.group_recepcao",
            "medico":       "gz_clinica.group_medico",
            "dentista":     "gz_clinica.group_dentista",
            "gestor":       "gz_clinica.group_gestor",
            "gestor_rede":  "gz_clinica.group_gestor_rede",
        }
        # Grupos adicionais por perfil
        mapa_extras = {
            "triagem": ["gz_clinica.group_recepcao"],
        }
        todos_grupos = [
            "gz_clinica.group_recepcao",
            "gz_clinica.group_medico",
            "gz_clinica.group_dentista",
            "gz_clinica.group_gestor",
            "gz_clinica.group_gestor_rede",
        ]
        for rec in self:
            if not rec.user_id or not rec.perfil_acesso:
                continue
            user = rec.user_id.sudo()
            # Remover todos os grupos da clínica primeiro
            for xmlid in todos_grupos:
                grupo = self.env.ref(xmlid, raise_if_not_found=False)
                # group_ids: campo renomeado no Odoo 19. Estava com o nome
                # antigo desde a migração — a vinculação de grupo por
                # cargo simplesmente não funcionava.
                if grupo and grupo in user.group_ids:
                    user.write({"group_ids": [(3, grupo.id)]})
            # Adicionar o grupo principal do perfil
            xmlid_principal = mapa_perfil_grupo.get(rec.perfil_acesso)
            if xmlid_principal:
                grupo = self.env.ref(xmlid_principal, raise_if_not_found=False)
                if grupo:
                    user.write({"group_ids": [(4, grupo.id)]})
            # Adicionar extras
            for xmlid_extra in mapa_extras.get(rec.perfil_acesso, []):
                grupo = self.env.ref(xmlid_extra, raise_if_not_found=False)
                if grupo:
                    user.write({"group_ids": [(4, grupo.id)]})

    def write(self, vals):
        result = super().write(vals)
        if "perfil_acesso" in vals:
            self._sincronizar_perfil_acesso()
        return result

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        records.filtered(lambda r: r.perfil_acesso)._sincronizar_perfil_acesso()
        return records

    # Disponibilidade
    disponibilidade_ids = fields.One2many(
        "gz.clinica.profissional.disponibilidade",
        "profissional_id",
        string="Disponibilidade", help="Dias e horários de atendimento. A agenda só oferece horários dentro destas faixas.")
    # Exceções à disponibilidade semanal: férias, feriados, ausências
    # pontuais. Bloqueiam agendamento mesmo em dia de agenda.
    ausencia_ids = fields.One2many(
        "gz.clinica.profissional.ausencia",
        "profissional_id",
        string="Ausências", help="Férias, congressos e faltas. Bloqueiam novas marcações e listam as consultas a remarcar.")

    # Consultas vinculadas a este profissional
    consulta_profissional_ids = fields.One2many(
        "gz.clinica.consulta", "profissional_id", string="Consultas", help="Consultas deste profissional.")
    consulta_profissional_count = fields.Integer(
        compute="_compute_consulta_count", help="Quantidade de consultas do profissional.")

    def _compute_consulta_count(self):
        for rec in self:
            rec.consulta_profissional_count = len(rec.consulta_profissional_ids)

    def action_ver_consultas(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Consultas"),
            "res_model": "gz.clinica.consulta",
            "view_mode": "list,form",
            "domain": [("profissional_id", "=", self.id)],
        }

    def action_capturar_foto_camera(self):
        """Mesma acao OWL usada pelo paciente - a captura e generica
        (recebe res_model / res_id / field por params)."""
        self.ensure_one()
        return {
            "type": "ir.actions.client",
            "tag": "gz_clinica.captura_foto",
            "name": _("Capturar foto - %s", self.name or _("Profissional")),
            "target": "new",
            "params": {
                "res_model": "hr.employee",
                "res_id": self.id,
                "field": "image_1920",
                "record_name": self.name or "",
            },
            "context": {
                "dialog_size": "large",
                "footer": False,
            },
        }


class ProfissionalDisponibilidade(models.Model):
    _name = "gz.clinica.profissional.disponibilidade"
    _description = "Disponibilidade do Profissional"
    _order = "dia_semana, hora_inicio"

    profissional_id = fields.Many2one(
        "hr.employee", required=True, ondelete="cascade",
        domain=[("is_profissional_saude", "=", True)],
        help="Profissional que atende nesta faixa.",
    )
    # Upgrade clínico (T1a): a faixa não tinha empresa, e quem tinha
    # acesso a duas filiais via as agendas das duas misturadas. É a do
    # profissional — a faixa é dele, e o fuso da hora local também.
    company_id = fields.Many2one(
        related="profissional_id.company_id", store=True, index=True,
        string="Filial",
        help="Filial do profissional. As horas da faixa são do relógio "
             "dela.")
    dia_semana = fields.Selection(
        [
            ("0", "Segunda-feira"),
            ("1", "Terça-feira"),
            ("2", "Quarta-feira"),
            ("3", "Quinta-feira"),
            ("4", "Sexta-feira"),
            ("5", "Sábado"),
            ("6", "Domingo"),
        ],
        string="Dia da Semana",
        required=True, help="Dia da semana desta faixa de atendimento.")
    hora_inicio = fields.Float("Hora de Início", required=True, help="Primeiro horário da faixa (ex.: 8,5 = 08:30).")
    hora_fim = fields.Float("Hora de Fim", required=True, help="Fim da faixa. Consulta que termina depois não é oferecida.")
    consultorio_id = fields.Many2one("gz.clinica.consultorio", string="Consultório", help="Sala usada nesta faixa, se diferente da padrão.")

    @api.constrains("hora_inicio", "hora_fim")
    def _check_horas(self):
        """Achado da auditoria: nada impedia cadastrar 'atende das 18h
        às 8h'. Uma faixa invertida faz a validação de agendamento
        rejeitar TODOS os horários daquele dia, sem que ninguém entenda
        por quê — o profissional simplesmente 'não tem agenda'."""
        for rec in self:
            if not (0 <= rec.hora_inicio < 24):
                raise ValidationError(_(
                    "A hora de início deve estar entre 00:00 e 23:59."
                ))
            if not (0 < rec.hora_fim <= 24):
                raise ValidationError(_(
                    "A hora de fim deve estar entre 00:01 e 24:00."
                ))
            if rec.hora_fim <= rec.hora_inicio:
                raise ValidationError(_(
                    "A hora de fim deve ser maior que a de início. "
                    "Para turnos partidos (manhã e tarde), cadastre "
                    "duas linhas separadas."
                ))

    @api.constrains("profissional_id", "dia_semana", "hora_inicio", "hora_fim")
    def _check_sobreposicao(self):
        """Impede cadastrar duas faixas que se sobrepõem no mesmo dia.

        Sem isso, 'Seg 08-12' e 'Seg 10-14' coexistiriam. Não quebra o
        agendamento (a validação usa `any()`), mas confunde quem lê a
        agenda e mascara erro de digitação."""
        for rec in self:
            outras = self.search([
                ("id", "!=", rec.id),
                ("profissional_id", "=", rec.profissional_id.id),
                ("dia_semana", "=", rec.dia_semana),
            ])
            for outra in outras:
                if (rec.hora_inicio < outra.hora_fim
                        and outra.hora_inicio < rec.hora_fim):
                    raise ValidationError(_(
                        "Esta faixa se sobrepõe a outra já cadastrada "
                        "para o mesmo dia (%(ini)s–%(fim)s). Ajuste os "
                        "horários ou edite a faixa existente."
                    ) % {
                        "ini": "%02d:%02d" % (
                            int(outra.hora_inicio),
                            int(round((outra.hora_inicio % 1) * 60)),
                        ),
                        "fim": "%02d:%02d" % (
                            int(outra.hora_fim),
                            int(round((outra.hora_fim % 1) * 60)),
                        ),
                    })


class HrEmployeePublicClinica(models.Model):
    """Os campos CLÍNICOS na ficha pública (26/09/2026).

    No Odoo 19 quem não é do RH lê o funcionário pela ficha pública, e a
    leitura é recusada se algum campo pré-carregável não existir nela. Sem
    isto, a recepção não conseguia nem ler o NOME do profissional (o
    check-in pela API falhava). São os dados que a agenda precisa; os de
    RH e financeiro ficam exclusivos do RH (gz_rh_clts_pjs).
    """
    _inherit = "hr.employee.public"

    is_profissional_saude = fields.Boolean(related="employee_id.is_profissional_saude", readonly=True)
    faz_triagem = fields.Boolean(related="employee_id.faz_triagem", readonly=True)
    tipo_profissional = fields.Selection(related="employee_id.tipo_profissional", readonly=True)
    registro_conselho = fields.Char(related="employee_id.registro_conselho", readonly=True)
    especialidade_id = fields.Many2one(related="employee_id.especialidade_id", readonly=True)
    consultorio_id = fields.Many2one(related="employee_id.consultorio_id", readonly=True)

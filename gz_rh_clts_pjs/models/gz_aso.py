# -*- coding: utf-8 -*-
"""ASO — Atestado de Saúde Ocupacional (NR-7).

POR QUE ISTO EXISTE
===================
O PCMSO (NR-7) obriga cinco tipos de exame ocupacional. A fiscalização
pede o ASO em formato físico e o prazo de validade é o que define se o
funcionário pode ou não estar no posto.

Admissional sem ASO é admissão irregular. Periódico vencido é multa.
Demissional ausente impede a homologação.

Numa clínica de saúde a ironia é que o exame é feito em casa — mas o
registro é o mesmo que qualquer empresa.

O QUE ELE NÃO FAZ
==================
Não emite o ASO. O médico do trabalho emite; o RH registra. Aqui fica
a data, o tipo, a aptidão, a validade e o documento escaneado.
"""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class GzRhAso(models.Model):
    _name = "gz.rh.aso"
    _description = "ASO — Atestado de Saúde Ocupacional"
    _order = "data desc, employee_id"
    _inherit = ["mail.thread"]
    _rec_name = "display_name"

    employee_id = fields.Many2one(
        "hr.employee", string="Funcionário", required=True,
        tracking=True, index=True)
    company_id = fields.Many2one(
        string="Empresa",
        related="employee_id.company_id", store=True, index=True)

    tipo = fields.Selection(
        [("admissional", "Admissional"),
         ("periodico", "Periódico"),
         ("retorno", "Retorno ao trabalho"),
         ("mudanca", "Mudança de risco"),
         ("demissional", "Demissional")],
        string="Tipo", required=True, tracking=True,
        help="Admissional: antes de começar. Periódico: a cada 12 "
             "meses (anual) ou conforme o risco. Retorno: após "
             "afastamento de 30+ dias. Mudança: ao trocar de função. "
             "Demissional: até 10 dias após o desligamento.")

    data = fields.Date(
        string="Data do exame", required=True, tracking=True,
        default=lambda s: fields.Date.today())
    validade = fields.Date(
        string="Válido até", tracking=True,
        help="Normalmente 12 meses para risco baixo, 6 meses para "
             "risco alto. Demissional não tem validade.")
    resultado = fields.Selection(
        [("apto", "Apto"),
         ("apto_restricao", "Apto com restrição"),
         ("inapto", "Inapto")],
        string="Resultado", required=True, tracking=True)
    restricao = fields.Char(
        string="Restrição",
        help="Descreva a restrição quando o resultado for 'apto com "
             "restrição'. Ex: 'Não pode carregar peso acima de 10kg'.")

    medico = fields.Char(
        string="Médico do Trabalho",
        help="Nome e CRM do médico que assinou o ASO.")
    crm = fields.Char(string="CRM")

    anexo_ids = fields.Many2many(
        "ir.attachment", string="Documento",
        help="O ASO escaneado. Sem ele é registro sem prova.")

    observacao = fields.Text(string="Observações")

    # Controle de vencimento.
    dias_para_vencer = fields.Integer(
        compute="_compute_vencimento", store=True, string="Dias p/ vencer")
    situacao = fields.Selection(
        [("vigente", "Vigente"),
         ("atencao", "Vence em 30 dias"),
         ("vencido", "Vencido"),
         ("sem_validade", "Sem validade")],
        compute="_compute_vencimento", store=True, string="Situação")

    display_name = fields.Char(compute="_compute_display_name")

    # ------------------------------------------------------------------
    @api.depends("validade")
    def _compute_vencimento(self):
        hoje = fields.Date.context_today(self)
        for a in self:
            if not a.validade:
                a.dias_para_vencer = 0
                a.situacao = "sem_validade"
                continue
            delta = (a.validade - hoje).days
            a.dias_para_vencer = delta
            if delta < 0:
                a.situacao = "vencido"
            elif delta <= 30:
                a.situacao = "atencao"
            else:
                a.situacao = "vigente"

    @api.depends("employee_id", "tipo", "data")
    def _compute_display_name(self):
        rotulos = dict(self._fields["tipo"].selection)
        for a in self:
            a.display_name = "%s · %s · %s" % (
                a.employee_id.name or "?",
                rotulos.get(a.tipo, "?"),
                a.data.strftime("%d/%m/%Y") if a.data else "?")

    @api.constrains("data", "validade")
    def _check_validade(self):
        for a in self:
            if a.validade and a.data and a.validade < a.data:
                raise ValidationError(_(
                    "A validade não pode ser anterior à data do exame."))

    @api.constrains("resultado", "restricao")
    def _check_restricao(self):
        for a in self:
            if a.resultado == "apto_restricao" and not a.restricao:
                raise ValidationError(_(
                    "Resultado 'apto com restrição' precisa descrever "
                    "a restrição — sem ela, ninguém sabe o que limitar."))

    @api.model_create_multi
    def create(self, vals_list):
        """A mesma regra do onchange, na CRIAÇÃO (26/09/2026).

        A validade só era sugerida na tela: ASO criado por importação,
        MCP ou rotina nascia SEM validade, nunca vencia, e o alerta de
        periódico vencido (NR-7) nunca disparava para o funcionário."""
        registros = super().create(vals_list)
        registros.filtered(
            lambda a: a.tipo != "demissional" and a.data and not a.validade
        )._onchange_validade_sugerida()
        return registros

    @api.onchange("tipo", "data")
    def _onchange_validade_sugerida(self):
        """Sugere 12 meses para periódico, nada para demissional."""
        for a in self:
            if a.tipo == "demissional":
                a.validade = False
            elif a.data and not a.validade:
                dias = self.env["gz.rh.config"].gz_get(
                    "gz_rh.aso_validade_dias")
                a.validade = a.data + timedelta(days=dias)

    @api.model
    def _cron_alertar_vencimento(self):
        """Cria atividade para RH quando ASO vence em 30 dias.

        Roda diariamente, com teto para não travar.
        """
        hoje = fields.Date.context_today(self)
        limite = hoje + timedelta(days=self.env["gz.rh.config"]
                                 .gz_get("gz_rh.aso_alerta_dias"))
        asos = self.search([
            ("validade", "<=", limite),
            ("validade", ">=", hoje),
            ("resultado", "!=", "inapto"),
        ], limit=500)
        for a in asos:
            with self.env.cr.savepoint():  # um registro com problema não para os demais
                # Não criar atividade duplicada.
                existente = self.env["mail.activity"].search_count([
                    ("res_model", "=", self._name),
                    ("res_id", "=", a.id),
                    ("activity_type_id", "=",
                     self.env.ref("mail.mail_activity_data_todo",
                                  raise_if_not_found=False).id or 0),
                ])
                if not existente:
                    a.activity_schedule(
                        "mail.mail_activity_data_todo",
                        date_deadline=a.validade,
                        summary=_("ASO de %s vence em %s dias")
                        % (a.employee_id.name, a.dias_para_vencer),
                        note=_("Agende o exame periódico antes do "
                               "vencimento."))
        return True

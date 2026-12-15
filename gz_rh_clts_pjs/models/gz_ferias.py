# -*- coding: utf-8 -*-
"""Férias: o controle que toda clínica pequena faz em planilha.

POR QUE NÃO `hr_holidays`
==========================
O módulo nativo do Odoo (hr_holidays) é grande: ausências, alocações,
aprovação multinível, dashboard. Numa clínica de cinco funcionários,
90% disso não se usa e a configuração custa mais que o benefício.

O que se precisa de verdade é:
1. Saber QUANDO vence o período aquisitivo de cada um.
2. Registrar QUANDO tirou férias e quantos dias.
3. Alertar quando está perto de vencer (dobra após 12 meses).

Se um dia o hr_holidays for instalado, este modelo convive — ele
registra o FATO, não duplica a alocação.

POR QUE PERÍODO AQUISITIVO
===========================
A CLT (art. 130) dá 30 dias de férias a cada 12 meses de trabalho. O
"período aquisitivo" é o intervalo de 12 meses; o "concessivo" é o
seguinte, onde a empresa TEM que dar férias. Passar do concessivo
dobra o valor (art. 137).

É esse vencimento que pega a clínica de surpresa, porque ninguém
controla — e a multa vem na reclamatória, anos depois.
"""
from datetime import timedelta

from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class GzRhFerias(models.Model):
    _name = "gz.rh.ferias"
    _description = "Férias"
    _order = "data_inicio desc, employee_id"
    _inherit = ["mail.thread"]
    _rec_name = "display_name"

    employee_id = fields.Many2one(
        "hr.employee", string="Funcionário", required=True,
        tracking=True, index=True)
    company_id = fields.Many2one(
        string="Empresa",
        related="employee_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(
        related="company_id.currency_id", readonly=True)

    # Período aquisitivo: 12 meses de trabalho que geram o direito.
    periodo_inicio = fields.Date(
        string="Início do período aquisitivo", required=True,
        tracking=True,
        help="Primeiro dia dos 12 meses que geram o direito.")
    periodo_fim = fields.Date(
        string="Fim do período aquisitivo",
        compute="_compute_periodo_fim", store=True)
    vencimento = fields.Date(
        string="Vencimento (concessivo)",
        compute="_compute_periodo_fim", store=True,
        help="Último dia para conceder. Depois disso, o valor dobra "
             "(CLT art. 137).")

    # Gozo: quando tirou.
    data_inicio = fields.Date(
        string="Início das férias", tracking=True,
        help="Preencha quando as férias forem marcadas.")
    data_fim = fields.Date(string="Fim das férias", tracking=True)
    dias = fields.Integer(
        string="Dias de gozo", compute="_compute_dias", store=True,
        help="30 dias é o padrão. Pode ser fracionado em até 3 "
             "períodos, nenhum menor que 5 dias (art. 134 §1º).")

    abono_pecuniario = fields.Boolean(
        string="Abono pecuniário (venda)",
        help="O funcionário pode 'vender' até 1/3 das férias — 10 "
             "dias de 30 (art. 143). Deve ser solicitado até 15 dias "
             "antes do fim do período aquisitivo.")
    dias_abono = fields.Integer(
        string="Dias vendidos", default=0,
        help="Máximo: 10 dias (1/3 de 30).")

    valor_ferias = fields.Monetary(
        string="Valor das férias",
        help="Salário + 1/3 constitucional. A contabilidade calcula; "
             "aqui fica o registro para o fluxo de caixa.")
    adiantamento_13 = fields.Boolean(
        string="Adiantamento do 13º",
        help="O funcionário pode pedir junto com as férias (art. 2º "
             "da Lei 4.749/65).")

    state = fields.Selection(
        [("programada", "Programada"),
         ("em_gozo", "Em gozo"),
         ("concluida", "Concluída"),
         ("vencida", "Vencida")],
        string="Situação", compute="_compute_state", store=True)

    observacao = fields.Text(string="Observações")
    display_name = fields.Char(compute="_compute_display_name")

    # ------------------------------------------------------------------
    @api.depends("periodo_inicio")
    def _compute_periodo_fim(self):
        for f in self:
            if f.periodo_inicio:
                # 12 meses de trabalho.
                f.periodo_fim = (f.periodo_inicio
                                 + relativedelta(months=12, days=-1))
                # 12 meses de concessivo após o aquisitivo.
                f.vencimento = (f.periodo_inicio
                                + relativedelta(months=24, days=-1))
            else:
                f.periodo_fim = False
                f.vencimento = False

    @api.depends("data_inicio", "data_fim")
    def _compute_dias(self):
        for f in self:
            if f.data_inicio and f.data_fim:
                f.dias = (f.data_fim - f.data_inicio).days + 1
            else:
                f.dias = 0

    @api.depends("data_inicio", "data_fim", "vencimento")
    def _compute_state(self):
        hoje = fields.Date.context_today(self)
        for f in self:
            if f.data_inicio and f.data_fim and f.data_fim < hoje:
                f.state = "concluida"
            elif f.data_inicio and f.data_inicio <= hoje:
                f.state = "em_gozo"
            elif f.vencimento and f.vencimento < hoje and not f.data_inicio:
                f.state = "vencida"
            else:
                f.state = "programada"

    @api.depends("employee_id", "periodo_inicio")
    def _compute_display_name(self):
        for f in self:
            f.display_name = "%s · %s–%s" % (
                f.employee_id.name or "?",
                f.periodo_inicio.strftime("%m/%Y")
                if f.periodo_inicio else "?",
                f.periodo_fim.strftime("%m/%Y")
                if f.periodo_fim else "?")

    @api.constrains("data_inicio", "data_fim")
    def _check_datas(self):
        for f in self:
            if f.data_inicio and f.data_fim and f.data_fim < f.data_inicio:
                raise ValidationError(_(
                    "A data final é anterior à inicial."))

    @api.constrains("dias_abono")
    def _check_abono(self):
        for f in self:
            if f.dias_abono and f.dias_abono > 10:
                raise ValidationError(_(
                    "O abono pecuniário é de no máximo 10 dias "
                    "(1/3 de 30 — CLT art. 143)."))

    @api.model
    def gz_gerar_periodos(self, employee_id):
        """Cria os períodos aquisitivos a partir da admissão.

        Só cria os que não existem — reimportar não duplica.
        """
        emp = self.env["hr.employee"].browse(employee_id)
        # `gz_data_admissao`, NÃO `contract_date_start` (08/09/2026).
        #
        # Os dois eram a mesma data em dois campos, e o formulário os
        # mostrava lado a lado — "Admissão" e "Início". A duplicidade
        # saiu da tela, e a data que RESTA é `gz_data_admissao`: ela é
        # computada do início do contrato quando há um, e digitável
        # quando não há — que é o caso de 22 dos 23 CLT hoje.
        #
        # Ler o campo antigo aqui deixaria o período aquisitivo sem
        # gerar para todos eles, em silêncio: o método devolve 0 e
        # ninguém descobre até faltar férias na tela.
        admissao = emp.gz_data_admissao or emp.contract_date_start
        if not admissao:
            return 0
        hoje = fields.Date.context_today(self)
        # Carrega datas existentes num set para evitar search_count
        # dentro do laço (era N+1 por período).
        existentes = set(self.search([
            ("employee_id", "=", emp.id),
        ]).mapped("periodo_inicio"))

        inicio = admissao
        criados = 0
        while inicio <= hoje:
            if inicio not in existentes:
                self.create({
                    "employee_id": emp.id,
                    "periodo_inicio": inicio,
                })
                criados += 1
            inicio += relativedelta(months=12)
        return criados

    @api.model
    def _cron_alertar_vencimento(self):
        """Alerta quando férias vencem em 60 dias."""
        hoje = fields.Date.context_today(self)
        limite = hoje + timedelta(days=self.env["gz.rh.config"]
                                 .gz_get("gz_rh.ferias_alerta_dias"))
        ferias = self.search([
            ("vencimento", "<=", limite),
            ("vencimento", ">=", hoje),
            ("data_inicio", "=", False),
        ], limit=500)
        for f in ferias:
            with self.env.cr.savepoint():  # um registro com problema não para os demais
                existente = self.env["mail.activity"].search_count([
                    ("res_model", "=", self._name),
                    ("res_id", "=", f.id),
                ])
                if not existente:
                    dias = (f.vencimento - hoje).days
                    f.activity_schedule(
                        "mail.mail_activity_data_todo",
                        date_deadline=f.vencimento,
                        summary=_("Férias de %s vencem em %s dias — "
                                  "após o prazo, o valor dobra (art. 137)")
                        % (f.employee_id.name, dias))
        return True

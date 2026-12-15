# -*- coding: utf-8 -*-
"""Razão do banco de horas — movimentos além da apuração.

A apuração do ponto gera o saldo NATURAL do mês (trabalhado −
previsto). Este modelo registra o que acontece com esse saldo DEPOIS:

  pago_folha     — a empresa pagou X horas como extra na folha
                   (com adicional). As horas SAEM do banco: pagar e
                   manter o crédito seria pagar duas vezes.
  falta_descontada — a folha descontou a falta em dinheiro. O débito
                   da apuração é NEUTRALIZADO com um crédito igual:
                   descontar em folha E deixar o banco negativo é
                   dupla punição (vedada — art. 59 CLT, compensação).
  compensacao    — falta/atraso coberto pelo banco: o débito FICA
                   (é a compensação em si) e a folha NÃO desconta.
                   Este movimento só documenta a decisão.
  ajuste         — acerto manual do gestor, com motivo obrigatório.

REGRAS LEGAIS QUE O SISTEMA VIGIA (não substitui o acordo escrito):
  - Banco exige acordo: individual = compensar em 6 meses (art. 59
    §5º), coletivo = 12 meses (§2º). Sem acordo, extra se paga no
    mês (+50% mínimo).
  - Nunca descontar em folha E debitar o banco pela mesma falta.
  - Crédito que vence o prazo do acordo → pagar com adicional.
"""
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class GzBancoHorasMov(models.Model):
    _name = "gz.banco.horas.mov"
    _description = "Movimento do banco de horas"
    _order = "data desc, id desc"

    employee_id = fields.Many2one(
        "hr.employee", string="Funcionário", required=True, index=True)
    company_id = fields.Many2one(
        string="Empresa",
        related="employee_id.company_id", store=True, index=True)
    data = fields.Date(
        string="Data", required=True,
        default=fields.Date.context_today)
    competencia = fields.Date(
        string="Competência", required=True,
        help="Mês do fechamento de ponto que este movimento afeta.")
    horas = fields.Float(
        string="Horas", required=True,
        help="Positivo credita o banco; negativo debita.")
    origem = fields.Selection(
        [("pago_folha", "Extras pagas na folha"),
         ("falta_descontada", "Falta descontada na folha"),
         ("compensacao", "Compensação de falta/atraso"),
         ("ajuste", "Ajuste manual")],
        string="Origem", required=True)
    folha_id = fields.Many2one(
        "gz.rh.folha", string="Folha", ondelete="set null")
    observacao = fields.Char(string="Motivo")

    @api.model_create_multi
    def create(self, vals_list):
        # AUDITORIA 07/09: o check de grupo rodava DEPOIS do super —
        # funcionava (rollback no raise), mas validar antes é o certo.
        if not self.env.su and not self.env.user.has_group(
                "hr.group_hr_user"):
            raise UserError(_(
                "Somente o RH movimenta o banco de horas."))
        for v in vals_list:
            if v.get("origem") == "ajuste" and not v.get("observacao"):
                raise UserError(_(
                    "Ajuste manual do banco exige o motivo."))
            if v.get("competencia"):
                v["competencia"] = fields.Date.to_date(
                    v["competencia"]).replace(day=1)
        recs = super().create(vals_list)
        recs._gz_recalcular_fechamentos()
        return recs

    def write(self, vals):
        res = super().write(vals)
        if any(k in vals for k in ("horas", "competencia",
                                   "employee_id")):
            self._gz_recalcular_fechamentos()
        return res

    def unlink(self):
        pares = [(m.employee_id.id, m.competencia) for m in self]
        res = super().unlink()
        for emp_id, comp in pares:
            self._gz_recalcular_par(emp_id, comp)
        return res

    def _gz_recalcular_fechamentos(self):
        for m in self:
            self._gz_recalcular_par(m.employee_id.id, m.competencia)

    def _gz_recalcular_par(self, emp_id, comp):
        """Recomputa o acumulado do fechamento afetado. Se existir
        fechamento POSTERIOR, o saldo_anterior dele foi gravado na
        apuração — não propaga sozinho: avisa no chatter para
        reapurar (caso raro: movimento retroativo)."""
        Fech = self.env["gz.ponto.fechamento"].sudo()
        f = Fech.search([("employee_id", "=", emp_id),
                         ("competencia", ">=", comp),
                         ("competencia", "<", comp
                          + relativedelta(months=1))], limit=1)
        if not f:
            return
        f._compute_totais()
        posterior = Fech.search([
            ("employee_id", "=", emp_id),
            ("competencia", ">=", comp + relativedelta(months=1)),
        ], limit=1)
        if posterior:
            posterior.message_post(body=_(
                "O banco de horas de %s mudou (movimento retroativo). "
                "Reapure esta competência para atualizar o saldo "
                "anterior.") % comp.strftime("%m/%Y"))


class GzPontoFechamentoBanco(models.Model):
    _inherit = "gz.ponto.fechamento"

    gz_mov_ids = fields.One2many(
        "gz.banco.horas.mov", compute="_compute_gz_movs",
        string="Movimentos do banco")
    gz_mov_total = fields.Float(
        compute="_compute_gz_movs", string="Ajustes do mês",
        help="Soma dos movimentos (extras pagas, faltas descontadas, "
             "ajustes) desta competência.")

    def _compute_gz_movs(self):
        Mov = self.env["gz.banco.horas.mov"]
        for f in self:
            movs = Mov.search([
                ("employee_id", "=", f.employee_id.id),
                ("competencia", "=", f.competencia.replace(day=1)
                 if f.competencia else False),
            ])
            f.gz_mov_ids = movs
            f.gz_mov_total = sum(movs.mapped("horas"))

    # saldo_acumulado passa a considerar os movimentos.
    def _gz_saldo_com_movs(self):
        """saldo_anterior + saldo do mês + movimentos do mês."""
        self.ensure_one()
        return (self.saldo_anterior or 0.0) + (self.saldo_banco or 0.0) \
            + self.gz_mov_total


class HrEmployeeBanco(models.Model):
    _inherit = "hr.employee"

    gz_acordo_banco = fields.Selection(
        [("nenhum", "Sem acordo (extras pagas no mês)"),
         ("individual", "Acordo individual (compensa em 6 meses)"),
         ("coletivo", "Acordo/convenção coletiva (12 meses)")],
        string="Acordo de banco de horas", default="nenhum",
        groups="hr.group_hr_user", tracking=True,
        help="Art. 59 CLT: sem acordo escrito, hora extra deve ser "
             "PAGA no próprio mês com adicional mínimo de 50%. O "
             "acordo individual permite compensar em até 6 meses; o "
             "coletivo, em até 12.")
    gz_acordo_banco_data = fields.Date(
        string="Acordo assinado em", groups="hr.group_hr_user")

    def gz_prazo_compensacao_meses(self):
        self.ensure_one()
        return {"individual": 6, "coletivo": 12}.get(
            self.gz_acordo_banco, 0)

    def gz_alertas_banco(self, saldo_atual, competencia_mais_antiga):
        """Alertas legais do banco — texto pronto para painel/chatter."""
        self.ensure_one()
        alertas = []
        if saldo_atual > 0 and self.gz_acordo_banco == "nenhum":
            alertas.append(_(
                "%s tem +%.2fh no banco SEM acordo escrito — pela "
                "CLT, extras sem acordo se pagam no mês (+50%%).")
                % (self.name, saldo_atual))
        prazo = self.gz_prazo_compensacao_meses()
        if prazo and saldo_atual > 0 and competencia_mais_antiga:
            limite = competencia_mais_antiga + relativedelta(
                months=prazo)
            hoje = fields.Date.context_today(self)
            if hoje > limite:
                alertas.append(_(
                    "%s: crédito de banco vencido (acordo de %s "
                    "meses, mais antigo de %s) — pagar com adicional.")
                    % (self.name, prazo,
                       competencia_mais_antiga.strftime("%m/%Y")))
            elif hoje > limite - relativedelta(months=1):
                alertas.append(_(
                    "%s: crédito do banco vence em %s — compense ou "
                    "pague este mês.") % (
                        self.name, limite.strftime("%d/%m/%Y")))
        return alertas

# -*- coding: utf-8 -*-
"""Reajuste em lote, com aviso prévio e saída sem multa.

Valores (mensalidade do convênio) e, se marcado, regras (versão do plano)
mudam para todas as famílias na data de vigência. Antes disso, todos os
titulares são avisados (com prova) e a cooperativa também, se houver
e-mail. Quem não concordar sai sem multa dentro da janela configurada.
"""
from datetime import timedelta

from markupsafe import Markup, escape

import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from .constantes_suite import constante
from .gz_marcas import MARCA, gz_marca

#: obra 2811 (F4.2): o aviso mínimo é constante da suíte (`constantes_suite.REAJUSTE_AVISO_DIAS`)
AVISO = "gz_clinica.reajuste_aviso_dias"

_logger = logging.getLogger(__name__)

MENSAGEM_PADRAO = (
    "Olá, {nome}. A partir de {vigencia}, a mensalidade do programa "
    "{convenio} passa de R$ {titular_antes} para R$ {titular_novo} "
    "(titular) e de R$ {dependente_antes} para R$ {dependente_novo} por "
    "dependente. Se não concordar, você pode cancelar sem multa até "
    "{limite}, pelo telefone {telefone} ou na clínica.")


def _moeda(valor):
    return "{:,.2f}".format(valor or 0.0).replace(",", "X").replace(
        ".", ",").replace("X", ".")


def _param(env, chave, padrao):
    try:
        return int(env["ir.config_parameter"].sudo().get_param(
            "gz_clinica.reajuste_" + chave, padrao))
    except (TypeError, ValueError):
        return int(padrao)


class GzClinicaReajuste(models.Model):
    _name = "gz.clinica.reajuste"
    _description = "Reajuste programado do convênio"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "vigencia desc, id desc"

    convenio_id = fields.Many2one(
        "res.partner", string="Convênio", required=True, readonly=True,
        domain="[('is_convenio', '=', True)]", index=True, help='Convênio (cooperativa) cujas famílias são reajustadas.')
    currency_id = fields.Many2one("res.currency",
                                  default=lambda s: s.env.company.currency_id)
    titular_antes = fields.Monetary(string="Titular (atual)", readonly=True, help='Mensalidade do titular antes do reajuste.')
    dependente_antes = fields.Monetary(string="Dependente (atual)",
                                       readonly=True, help='Mensalidade por dependente antes do reajuste.')
    titular_novo = fields.Monetary(string="Mensalidade do titular",
                                   required=True, help='Mensalidade do titular a partir da vigência.')
    dependente_novo = fields.Monetary(string="Mensalidade por dependente",
                                      required=True, help='Mensalidade por dependente a partir da vigência.')
    levar_para_plano = fields.Boolean(
        string="Levar as famílias atuais para outra versão das regras",
        help="Na vigência, todas as famílias passam para a versão escolhida "
             "(taxas, limites, multa), sem reiniciar a permanência.")
    plano_destino_id = fields.Many2one(
        "gz.clinica.plano.comercial", string="Versão das regras",
        domain="[('convenio_id', '=', convenio_id)]", help='Versão das regras para a qual as famílias vão.')
    vigencia = fields.Date(string="Vale a partir de", required=True, help='Data em que os valores e regras novos passam a valer.')
    mensagem = fields.Text(
        string="Mensagem aos associados", required=True,
        default=lambda s: s.env["ir.config_parameter"].sudo().get_param(
            "gz_clinica.reajuste_mensagem") or MENSAGEM_PADRAO,
        help="{nome}, {convenio}, {vigencia}, {titular_antes}, "
             "{titular_novo}, {dependente_antes}, {dependente_novo}, "
             "{limite} e {telefone} são preenchidos pelo sistema.")
    avisar_cooperativa = fields.Boolean(
        string="Avisar a cooperativa por e-mail",
        help="Envia à cooperativa os valores novos e a data, para ela "
             "atualizar a cobrança na conta de energia.")
    cooperativa_email = fields.Char(related="convenio_id.email")
    estado = fields.Selection([
        ("rascunho", "Rascunho"), ("programado", "Programado"),
        ("aplicado", "Aplicado"), ("cancelado", "Cancelado"),
    ], default="rascunho", required=True, tracking=True, readonly=True, help='Situação.')
    programado_em = fields.Date(readonly=True, help='Dia em que os titulares foram avisados.')
    aplicado_em = fields.Datetime(readonly=True, help='Quando o reajuste foi aplicado.')
    limite_sem_multa = fields.Date(
        compute="_compute_limite", string="Saída sem multa até",
        help="Último dia em que o titular cancela sem multa.")
    comunicado_id = fields.Many2one("gz.clinica.comunicado", readonly=True, help='Aviso enviado aos titulares.')
    avisados = fields.Integer(related="comunicado_id.enviados")
    sem_contato = fields.Integer(related="comunicado_id.sem_contato")
    na_fila = fields.Integer(related="comunicado_id.pendentes")
    familias = fields.Integer(compute="_compute_familias",
                              string="Famílias", help='Famílias ativas neste convênio.')

    def _vinculos_ativos(self):
        return self.env["gz.clinica.paciente.convenio"].sudo().search([
            ("convenio_id", "=", self.convenio_id.id), ("ativo", "=", True)])

    @api.depends("convenio_id")
    def _compute_familias(self):
        for r in self:
            r.familias = len(r._vinculos_ativos().filtered(
                lambda v: v.tipo_titularidade == "titular")) \
                if r.convenio_id else 0

    @api.depends("vigencia")
    def _compute_limite(self):
        extra = _param(self.env, "janela_extra_dias", 0)
        for r in self:
            r.limite_sem_multa = r.vigencia and (
                r.vigencia - timedelta(days=1) + timedelta(days=extra))

    def _gz_texto(self, mensagem=None):
        self.ensure_one()
        texto = mensagem or self.mensagem or ""
        for chave, valor in {
                "convenio": self.convenio_id.name or "",
                "vigencia": self.vigencia.strftime("%d/%m/%Y"),
                "limite": self.limite_sem_multa.strftime("%d/%m/%Y"),
                "titular_antes": _moeda(self.titular_antes),
                "titular_novo": _moeda(self.titular_novo),
                "dependente_antes": _moeda(self.dependente_antes),
                "dependente_novo": _moeda(self.dependente_novo)}.items():
            texto = texto.replace("{%s}" % chave, valor)
        return texto

    # ── programar ────────────────────────────────────────────────────
    def action_programar(self):
        self.ensure_one()
        if self.estado != "rascunho":
            raise UserError(_("Este reajuste já foi programado."))
        dias = constante(self.env, AVISO)
        minimo = fields.Date.context_today(self) + timedelta(days=dias)
        if self.vigencia < minimo:
            raise UserError(_(
                "O aviso mínimo é de %(d)s dias: a vigência precisa ser a "
                "partir de %(m)s.") % {"d": dias,
                                       "m": minimo.strftime("%d/%m/%Y")})
        if self.levar_para_plano and not self.plano_destino_id:
            raise UserError(_("Escolha a versão das regras."))
        if self.search_count([("convenio_id", "=", self.convenio_id.id),
                              ("estado", "=", "programado")]):
            raise UserError(_("Já há um reajuste programado para este "
                              "convênio. Cancele-o antes."))
        self.write({"estado": "programado",
                    "programado_em": fields.Date.context_today(self),
                    "titular_antes": self.convenio_id.valor_mensalidade,
                    "dependente_antes": self.convenio_id.valor_dependente})
        self.comunicado_id = self.env["gz.clinica.comunicado"]._gz_criar(
            _("Reajuste do programa %s") % self.convenio_id.name,
            self._gz_texto(), self._vinculos_ativos())
        if self.avisar_cooperativa and self.convenio_id.email:
            self._gz_avisar_cooperativa()
        self.message_post(body=_("Reajuste programado para %s.")
                          % self.vigencia.strftime("%d/%m/%Y"))
        return True

    def _gz_avisar_cooperativa(self):
        linhas = [
            _("Reajuste do programa CONVSUL — %s") % self.convenio_id.name,
            _("Vale a partir de %s.") % self.vigencia.strftime("%d/%m/%Y"),
            _("Mensalidade do titular: R$ %(a)s → R$ %(n)s") % {
                "a": _moeda(self.titular_antes),
                "n": _moeda(self.titular_novo)},
            _("Mensalidade por dependente: R$ %(a)s → R$ %(n)s") % {
                "a": _moeda(self.dependente_antes),
                "n": _moeda(self.dependente_novo)},
            _("Famílias ativas: %s") % self.familias,
            _("Pedimos atualizar a cobrança na conta de energia a partir "
              "dessa data."),
        ]
        self.env["mail.mail"].sudo().create({
            "subject": _("Reajuste do programa CONVSUL a partir de %s")
            % self.vigencia.strftime("%d/%m/%Y"),
            "email_from": self.env.company.email_formatted,
            "email_to": self.convenio_id.email,
            "body_html": Markup("<p>%s</p>") % Markup("<br/>").join(
                escape(l) for l in linhas),
        })
        self.message_post(body=_("Cooperativa avisada em %s.")
                          % self.convenio_id.email)

    def action_cancelar(self):
        for r in self:
            if r.estado != "programado":
                raise UserError(_("Só se cancela reajuste programado."))
            r.estado = "cancelado"
            r.comunicado_id.destinatario_ids.filtered(
                lambda d: d.estado == "pendente").write(
                {"estado": "sem_contato", "erro": _("Reajuste cancelado")})
            r.message_post(body=_("Reajuste cancelado antes da vigência."))

    # ── aplicar na vigência ──────────────────────────────────────────
    def _gz_aplicar(self):
        self.ensure_one()
        self.convenio_id.sudo().with_context(gz_reajuste=MARCA).write({
            "valor_mensalidade": self.titular_novo,
            "valor_dependente": self.dependente_novo})
        texto = _("Reajuste de %(v)s: mensalidade R$ %(t)s (titular), "
                  "R$ %(d)s (dependente).") % {
            "v": self.vigencia.strftime("%d/%m/%Y"),
            "t": _moeda(self.titular_novo), "d": _moeda(self.dependente_novo)}
        for vinculo in self._vinculos_ativos():
            nota = texto
            if self.levar_para_plano and self.plano_destino_id and \
                    vinculo.plano_id != self.plano_destino_id:
                nota += " " + _("Regras: %(de)s → %(para)s.") % {
                    "de": vinculo.plano_id.name or "-",
                    "para": self.plano_destino_id.name}
                vinculo.sudo().plano_id = self.plano_destino_id
            vinculo._gz_evento("reajuste", motivo=nota)
        self.write({"estado": "aplicado",
                    "aplicado_em": fields.Datetime.now()})

    @api.model
    def _cron_gz_reajustes(self, limite=20):
        hoje = fields.Date.context_today(self)
        for reajuste in self.sudo().search([("estado", "=", "programado"),
                                            ("vigencia", "<=", hoje)],
                                           limit=limite):
            try:
                with self.env.cr.savepoint():
                    reajuste._gz_aplicar()
            except Exception as erro:  # noqa: BLE001 — um não para os outros
                _logger.exception("GZ reajuste %s não aplicado", reajuste.id)
                reajuste.message_post(body=_(
                    "O reajuste NÃO foi aplicado na vigência: %s. Corrija a "
                    "causa; a rotina tenta de novo a cada dia.") % erro)
                reajuste.activity_schedule(
                    "mail.mail_activity_data_todo",
                    user_id=reajuste.create_uid.id or self.env.uid,
                    summary=_("Reajuste não aplicado"),
                    note=str(erro)[:500])

    @api.private
    @api.model
    def gz_janela_sem_multa(self, convenio, data=None):
        """O reajuste cuja janela de saída sem multa contém a data."""
        if not convenio:
            return self.browse()
        data = data or fields.Date.context_today(self)
        for reajuste in self.sudo().search([
                ("convenio_id", "=", convenio.id),
                ("estado", "in", ("programado", "aplicado")),
                ("programado_em", "<=", data)], order="vigencia desc"):
            if data <= reajuste.limite_sem_multa:
                return reajuste
        return self.browse()


class ResPartnerReajuste(models.Model):
    _inherit = "res.partner"

    gz_reajuste_ids = fields.One2many("gz.clinica.reajuste", "convenio_id",
                                      string="Reajustes", help='Reajustes programados e aplicados neste convênio.')

    def action_gz_programar_reajuste(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window",
                "res_model": "gz.clinica.reajuste", "view_mode": "form",
                "target": "new",
                "name": _("Programar reajuste — %s") % self.name,
                "context": {
                    "default_convenio_id": self.id,
                    "default_titular_novo": self.valor_mensalidade,
                    "default_dependente_novo": self.valor_dependente,
                    "default_titular_antes": self.valor_mensalidade,
                    "default_dependente_antes": self.valor_dependente,
                    "default_avisar_cooperativa": bool(self.email),
                    "default_vigencia": fields.Date.to_string(
                        fields.Date.context_today(self) + timedelta(
                            days=constante(self.env, AVISO)))}}

    def write(self, vals):
        if {"valor_mensalidade", "valor_dependente"} & set(vals) and not (
                gz_marca(self.env, "gz_reajuste") or self.env.is_superuser()
                or self.env.user.has_group("base.group_system")):
            com_familias = self.filtered("is_convenio").filtered(
                lambda c: self.env["gz.clinica.paciente.convenio"].sudo(
                ).search_count([("convenio_id", "=", c.id),
                                ("ativo", "=", True)]))
            if com_familias:
                raise UserError(_(
                    "%s tem associados: a mensalidade muda por \"Programar "
                    "reajuste\", com aviso prévio a todos.")
                    % com_familias[0].name)
        return super().write(vals)

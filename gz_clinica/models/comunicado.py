# -*- coding: utf-8 -*-
"""Aviso a todos os titulares, com prova de quem recebeu.

Serve ao reajuste e à revisão dos documentos públicos. E-mail pela fila
nativa; WhatsApp por gancho (`_gz_enviar_whatsapp`), implementado pelo
gz_clinica_whatsapp. Limite da hora atingido: a linha espera a próxima
rodada, sem perder o aviso.
"""
import logging

from markupsafe import Markup, escape

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class GzClinicaComunicado(models.Model):
    _name = "gz.clinica.comunicado"
    _description = "Comunicado aos associados"
    _order = "id desc"

    name = fields.Char(string="Assunto", required=True, help='Assunto do aviso (título do e-mail).')
    mensagem = fields.Text(
        required=True,
        help="Texto enviado. {nome} vira o nome de cada titular.")
    destinatario_ids = fields.One2many(
        "gz.clinica.comunicado.destinatario", "comunicado_id",
        string="Destinatários", help='Um por titular, com o resultado do envio.')
    total = fields.Integer(compute="_compute_totais", help='Titulares incluídos no aviso.')
    enviados = fields.Integer(compute="_compute_totais", help='Titulares que receberam por algum canal.')
    sem_contato = fields.Integer(compute="_compute_totais", help='Titulares sem e-mail nem WhatsApp, ou com envio recusado.')
    pendentes = fields.Integer(compute="_compute_totais", help='Ainda na fila (ex.: limite de WhatsApp da hora).')

    @api.depends("destinatario_ids.estado")
    def _compute_totais(self):
        for com in self:
            estados = com.destinatario_ids.mapped("estado")
            com.total = len(estados)
            com.enviados = estados.count("enviado")
            com.sem_contato = estados.count("sem_contato")
            com.pendentes = estados.count("pendente")

    @api.model
    def _gz_criar(self, assunto, mensagem, vinculos):
        """Um destinatário por titular (sem repetir quem tem dois vínculos)."""
        vistos, linhas = set(), []
        for v in vinculos.filtered(
                lambda x: x.ativo and x.tipo_titularidade == "titular"):
            if v.paciente_id.id in vistos:
                continue
            vistos.add(v.paciente_id.id)
            linhas.append((0, 0, {"paciente_id": v.paciente_id.id,
                                  "vinculo_id": v.id}))
        comunicado = self.sudo().create({
            "name": assunto, "mensagem": mensagem,
            "destinatario_ids": linhas})
        self.env.ref("gz_clinica.cron_gz_comunicados")._trigger()
        return comunicado

    @api.model
    def _cron_gz_comunicados(self, limite=300):
        linhas = self.env["gz.clinica.comunicado.destinatario"].sudo().search(
            [("estado", "=", "pendente")], limit=limite, order="id")
        for linha in linhas:
            try:
                with self.env.cr.savepoint():
                    linha._gz_enviar()
            except Exception as erro:  # noqa: BLE001 — um não para os outros
                _logger.info("GZ comunicado: falha em %s: %s", linha.id, erro)
                linha.write({"estado": "sem_contato",
                             "erro": str(erro)[:200]})
        if linhas:
            self.env.ref("mail.ir_cron_mail_scheduler_action")._trigger()


class GzClinicaComunicadoDestinatario(models.Model):
    _name = "gz.clinica.comunicado.destinatario"
    _description = "Destinatário de comunicado"
    _order = "id"

    comunicado_id = fields.Many2one("gz.clinica.comunicado", required=True,
                                    ondelete="cascade", index=True, help='Aviso enviado aos titulares.')
    paciente_id = fields.Many2one("res.partner", string="Titular",
                                  required=True, help='Titular que recebe o aviso.')
    vinculo_id = fields.Many2one("gz.clinica.paciente.convenio", help='Convênio do titular.')
    estado = fields.Selection([
        ("pendente", "Na fila"), ("enviado", "Avisado"),
        ("sem_contato", "Sem contato"),
    ], default="pendente", required=True, index=True, help='Situação.')
    canais = fields.Char(help="Por onde o aviso saiu.")
    email_ok = fields.Boolean(help='O e-mail já foi enviado (o WhatsApp pode estar na fila).')
    enviado_em = fields.Datetime(help='Quando o aviso saiu.')
    erro = fields.Char(help='Por que não saiu.')

    def _gz_empresa(self):
        return self.paciente_id.company_id or self.env.company

    def _gz_texto(self):
        return (self.comunicado_id.mensagem or "").replace(
            "{nome}", self.paciente_id.name or "").replace(
            "{telefone}", self._gz_empresa().phone or "")

    def _gz_enviar_whatsapp(self, telefone, texto):
        """"sent", "adiar" (limite da hora) ou "falhou". Sem o módulo de
        WhatsApp da clínica, o aviso vai só por e-mail."""
        return "falhou"

    def _gz_enviar(self):
        self.ensure_one()
        parceiro = self.paciente_id
        # Obra 0811 (N1a, BUG-08): falecimento informado ou confirmado — nada vai a esta PESSOA
        # (nem e-mail nem WhatsApp); a linha fica registrada com o porquê.
        if not parceiro._gz_recebe_mensagens():
            self.write({"estado": "sem_contato",
                        "erro": _("Não recebe mensagens (falecimento informado ou confirmado)")})
            return
        texto = self._gz_texto()
        canais = [c for c in (self.canais or "").split(", ") if c]
        if parceiro.email and not self.email_ok:
            empresa = self._gz_empresa()
            rodape = " · ".join(filter(None, [empresa.name, empresa.phone]))
            self.env["mail.mail"].sudo().create({
                "subject": self.comunicado_id.name,
                "email_from": empresa.email_formatted or
                self.env.company.email_formatted,
                "email_to": parceiro.email,
                "body_html": Markup(
                    "<div style='font-family:Arial,sans-serif;font-size:14px;"
                    "max-width:600px'>%s<p style='color:#777;font-size:12px;"
                    "border-top:1px solid #ddd;margin-top:20px;"
                    "padding-top:8px'>%s</p></div>") % (Markup("<br/>").join(
                        escape(l) for l in texto.splitlines()), rodape),
                "auto_delete": True,
            })
            self.email_ok = True
            canais.append(_("e-mail"))
        resultado = "falhou"
        if parceiro.phone:
            resultado = self._gz_enviar_whatsapp(parceiro.phone, texto)
            if resultado == "sent":
                canais.append(_("WhatsApp"))
        if resultado == "adiar":
            self.canais = ", ".join(canais)
            return
        if canais:
            self.write({"estado": "enviado", "canais": ", ".join(canais),
                        "enviado_em": fields.Datetime.now()})
        else:
            self.write({"estado": "sem_contato",
                        "erro": _("Sem e-mail e sem WhatsApp")})

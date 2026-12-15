# -*- coding: utf-8 -*-
"""Operação do pedido: documentos adicionais, responsável e avisos,
cancelamento com motivo, painel e a rotina diária de lembretes e prazo."""
import base64
import io
import logging
from datetime import timedelta

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)


def _leitor_escritor():
    try:
        from pypdf import PdfReader, PdfWriter
    except ImportError:
        from PyPDF2 import PdfReader, PdfWriter
    return PdfReader, PdfWriter


class GzSignRequestDocumento(models.Model):
    _name = "gz.sign.request.documento"
    _description = "Documento adicional do pedido de assinatura"
    _order = "sequence, id"

    request_id = fields.Many2one("gz.sign.request", required=True,
                                 ondelete="cascade", index=True)
    sequence = fields.Integer(default=10)
    nome = fields.Char(required=True, help="Como o documento é chamado.")
    arquivo = fields.Binary(required=True, attachment=True,
                            help="PDF juntado ao documento principal no envio.")
    arquivo_nome = fields.Char()

    @api.constrains("arquivo")
    def _check_pdf(self):
        for doc in self.filtered("arquivo"):
            if not base64.b64decode(doc.arquivo)[:5].startswith(b"%PDF"):
                raise ValidationError(_("\"%s\" não é um PDF.") % doc.nome)

    def write(self, vals):
        if not self.env.is_superuser() and self.mapped("request_id").filtered(
                lambda p: p.state != "rascunho"):
            raise UserError(_("Documentos do pedido enviado não mudam."))
        return super().write(vals)

    def unlink(self):
        if not self.env.is_superuser() and self.mapped("request_id").filtered(
                lambda p: p.state != "rascunho"):
            raise UserError(_("Documentos do pedido enviado não se apagam."))
        return super().unlink()


class GzSignRequestExperiencia(models.Model):
    _inherit = "gz.sign.request"

    responsavel_id = fields.Many2one(
        "res.users", string="Responsável", default=lambda s: s.env.user,
        tracking=True,
        help="Recebe os avisos: assinaturas, recusa, conclusão e prazo "
             "vencido.")
    enviado_em = fields.Datetime(readonly=True, copy=False,
                                 help="Quando o pedido foi enviado.")
    motivo_cancelamento = fields.Text(readonly=True, copy=False,
                                      help="Mostrado a quem abrir o link.")
    documento_principal = fields.Binary(
        attachment=True, readonly=True, copy=False,
        help="O documento principal antes de juntar os adicionais.")
    documento_extra_ids = fields.One2many(
        "gz.sign.request.documento", "request_id",
        string="Documentos adicionais", copy=True,
        help="Outros PDFs do mesmo pedido. No envio, tudo vira um único "
             "documento, assinado de uma vez.")
    anexos_solicitados = fields.Text(
        string="Documentos solicitados",
        help="Um por linha. Ex.: Documento com foto. O signatário precisa "
             "enviar cada um antes de assinar.")
    anexos_recebidos_ids = fields.Many2many(
        "ir.attachment", compute="_compute_anexos_recebidos",
        string="Documentos recebidos",
        help="O que os signatários enviaram.")
    faltam_resumo = fields.Char(string="Aguardando",
                                compute="_compute_painel",
                                help="Quem ainda não assinou.")
    dias_aguardando = fields.Integer(compute="_compute_painel",
                                     help="Dias desde o envio.")
    progresso = fields.Float(compute="_compute_painel",
                             help="Percentual de quem já assinou.")
    visto_sem_assinar = fields.Boolean(
        compute="_compute_painel",
        help="Alguém abriu o link e ainda não assinou.")

    @api.depends("signatario_ids.anexo_ids")
    def _compute_anexos_recebidos(self):
        for pedido in self:
            pedido.anexos_recebidos_ids = pedido.signatario_ids.mapped(
                "anexo_ids")

    @api.depends("signatario_ids.state", "enviado_em", "state")
    def _compute_painel(self):
        agora = fields.Datetime.now()
        for pedido in self:
            faltam = pedido.signatario_ids.filtered(
                lambda s: s.funcao != "copia" and
                s.state in ("pendente", "visualizado"))
            aberto = pedido.state in ("enviado", "vencido")
            pedido.faltam_resumo = ", ".join(faltam.mapped("nome")) \
                if aberto else ""
            pedido.dias_aguardando = (agora - pedido.enviado_em).days \
                if aberto and pedido.enviado_em else 0
            pedido.progresso = 100.0 * pedido.total_assinados / \
                pedido.total_signatarios if pedido.total_signatarios else 0.0
            pedido.visto_sem_assinar = aberto and bool(faltam.filtered(
                lambda s: s.state == "visualizado"))

    # ── consultas da página de quem assina ───────────────────────────
    # Ajudantes do QWeb e do controller (página por token, já em `sudo`), não API: privados
    # para o RPC (varredura da auditoria de 16/10/2026 — o `call_kw` não confere acesso).
    @api.private
    def gz_anexos_do_signatario(self, signatario):
        """[{item, recebido}] — o que pedir a este signatário."""
        self.ensure_one()
        if signatario.funcao not in ("assinar", "aprovar"):
            return []
        recebidos = set(signatario.sudo().anexo_ids.mapped("description"))
        return [{"item": linha.strip(), "recebido": linha.strip() in recebidos}
                for linha in (self.anexos_solicitados or "").splitlines()
                if linha.strip()]

    @api.private
    def gz_exige_percorrer(self):
        return self.env["gz.sign.config"].sudo().gz_ler()[
            "percorrer_documento"]

    # ── envio ────────────────────────────────────────────────────────
    def _gz_juntar_documentos(self):
        """Principal + adicionais num único PDF, antes do congelamento."""
        self.ensure_one()
        if not self.documento_extra_ids or not self.documento:
            return
        principal = self.documento_principal or self.documento
        PdfReader, PdfWriter = _leitor_escritor()
        escritor = PdfWriter()
        for conteudo in [principal] + self.documento_extra_ids.mapped(
                "arquivo"):
            for pagina in PdfReader(io.BytesIO(base64.b64decode(
                    conteudo))).pages:
                escritor.add_page(pagina)
        saida = io.BytesIO()
        escritor.write(saida)
        self.sudo().with_context(gz_sign_juntando=True).write({
            "documento": base64.b64encode(saida.getvalue()),
            "documento_principal": principal})
        self._gz_log("enviado", notas=_("Documentos juntados: %s") % ", ".join(
            [self.documento_nome or _("principal")] +
            self.documento_extra_ids.mapped("nome")))

    def write(self, vals):
        # FE2 (varredura de contextos): a marca só vale no servidor (`sudo`) — vinda do RPC, não
        # preserva o "documento principal" de um documento trocado.
        if "documento" in vals and not (self.env.su and self.env.context.get(
                "gz_sign_juntando")):
            vals = dict(vals, documento_principal=False)
        return super().write(vals)

    def action_enviar(self):
        # Botão: confere o acesso ANTES do `sudo` de `_gz_juntar_documentos` (varredura da
        # auditoria de 16/10/2026). Quem chama em `sudo` (rotinas, termos) passa direto.
        self.check_access("write")
        for pedido in self.filtered(lambda p: p.state == "rascunho"):
            pedido._gz_juntar_documentos()
        resultado = super().action_enviar()
        self.filtered(lambda p: p.state == "enviado").sudo().write(
            {"enviado_em": fields.Datetime.now()})
        return resultado

    # ── avisos ao responsável (notificação nativa do Odoo) ───────────
    def _gz_avisar_responsavel(self, texto):
        for pedido in self.filtered("responsavel_id"):
            pedido.sudo().message_post(
                body=Markup("<p>%s</p>") % texto,
                partner_ids=pedido.responsavel_id.partner_id.ids,
                subtype_xmlid="mail.mt_comment")

    def _gz_verificar_todos_assinaram(self):
        antes = self.state
        resultado = super()._gz_verificar_todos_assinaram()
        if self.state != antes and self.state == "assinado":
            self._gz_avisar_responsavel(_(
                "%(n)s: todos assinaram — %(a)s. O documento final está no "
                "pedido e no Cofre.") % {"n": self.name,
                                         "a": self.assunto or ""})
        elif self.state != antes and self.state == "recusado":
            recusou = self.signatario_ids.filtered(
                lambda s: s.state == "recusado")[:1]
            self._gz_avisar_responsavel(_(
                "%(n)s foi RECUSADO por %(p)s. Motivo: %(m)s") % {
                "n": self.name, "p": recusou.nome or "",
                "m": recusou.motivo_recusa or "-"})
        return resultado

    # ── cancelamento com motivo e aviso ──────────────────────────────
    def action_abrir_cancelamento(self):
        self.ensure_one()
        return {"type": "ir.actions.act_window", "name": _("Cancelar pedido"),
                "res_model": "gz.sign.cancelar", "view_mode": "form",
                "target": "new", "context": {"default_request_id": self.id}}

    def action_cancelar(self):
        # Antes do `sudo` que grava o motivo (varredura da auditoria de 16/10/2026).
        self.check_access("write")
        motivo = self.env.context.get("gz_sign_motivo")
        avisar = self.env.context.get("gz_sign_avisar")
        esperando = {p.id: p.signatario_ids.filtered(
            lambda s: s.token_hash and s.funcao != "copia" and
            s.state in ("pendente", "visualizado")) for p in self}
        if motivo:
            self.sudo().write({"motivo_cancelamento": motivo})
        resultado = super().action_cancelar()
        if avisar:
            for pedido in self:
                pedido._gz_avisar_cancelamento(esperando[pedido.id])
        return resultado

    def _gz_avisar_cancelamento(self, signatarios):
        # Obra 0811 (BUG-08): o aviso não vai a quem está com as mensagens suspensas.
        signatarios = signatarios.filtered(lambda s: s._gz_recebe_mensagens())
        modelo = self.env.ref("gz_sign.mail_template_gz_sign_cancelado",
                              raise_if_not_found=False)
        cfg = self.env["gz.sign.config"].gz_ler()
        texto = _("%(e)s cancelou o documento \"%(d)s\" que aguardava sua "
                  "assinatura.%(m)s") % {
            "e": self.company_id.name or "", "d": self.assunto or self.name,
            "m": (_(" Motivo: %s") % self.motivo_cancelamento)
            if self.motivo_cancelamento else ""}
        for signatario in signatarios:
            if modelo and signatario.email and cfg["link_email"]:
                modelo.sudo().send_mail(signatario.id, force_send=False,
                                        email_values={
                                            "email_to": signatario.email,
                                            "recipient_ids": [(5, 0, 0)]})
            if cfg["link_whatsapp"] and signatario.telefone:
                self._gz_whatsapp_enviar(signatario.telefone, texto,
                                         "gz_sign_cancelado")
        if signatarios:
            self.env.ref("mail.ir_cron_mail_scheduler_action")._trigger()
            self._gz_log("cancelado", notas=_("Aviso de cancelamento a: %s")
                         % ", ".join(signatarios.mapped("nome")))

    # ── rotina diária: prazo vencido e lembretes ─────────────────────
    @api.model
    def _cron_gz_sign_diario(self, limite=500):
        hoje = fields.Date.context_today(self)
        vencidos = self.sudo().search([("state", "=", "enviado"),
                                       ("validade", "<", hoje)], limit=limite)
        for pedido in vencidos:
            try:
                with self.env.cr.savepoint():
                    pedido.state = "vencido"
                    pedido._gz_log("vencido", notas=_(
                        "Prazo terminou em %s sem todas as assinaturas.")
                        % pedido.validade.strftime("%d/%m/%Y"))
                    pedido._gz_avisar_origem("_gz_sign_vencido")
                    pedido._gz_avisar_responsavel(_(
                        "%(n)s: o prazo terminou e faltam %(f)s. Para "
                        "retomar, ajuste \"Válido até\" e use \"Reenviar "
                        "link\".") % {"n": pedido.name,
                                      "f": pedido.faltam_resumo or "-"})
            except Exception:  # noqa: BLE001 — um não derruba os demais
                _logger.exception("GZ Sign: vencimento falhou em %s",
                                  pedido.name)
        cfg = self.env["gz.sign.config"].gz_ler()
        if not cfg["lembrete_ativo"]:
            return
        corte = fields.Datetime.now() - timedelta(
            days=cfg["lembrete_intervalo_dias"])
        for pedido in self.sudo().search([("state", "=", "enviado")],
                                         limit=limite):
            # Obra 0811: quem não pode receber o link agora (`_gz_bloqueio`) não está "devido" —
            # sem lembrete nem linha na trilha a cada dia.
            devidos = pedido._gz_grupo_da_vez().filtered(
                lambda s: s.link_enviado_em and s.link_enviado_em <= corte
                and s.lembretes_enviados < cfg["lembrete_max"] and not s._gz_bloqueio())
            if not devidos:
                continue
            try:
                with self.env.cr.savepoint():
                    pedido._gz_entregar_links(devidos, reenvio=True,
                                              lembrete=True)
                    pedido._gz_log("enviado", notas=_("Lembrete a: %s")
                                   % ", ".join(devidos.mapped("nome")))
            except Exception:  # noqa: BLE001
                _logger.exception("GZ Sign: lembrete falhou em %s",
                                  pedido.name)


class GzSignSignerExperiencia(models.Model):
    _inherit = "gz.sign.signer"

    def _gz_registrar_assinatura(self, *args, **kwargs):
        resultado = super()._gz_registrar_assinatura(*args, **kwargs)
        pedido = self.request_id
        if resultado and pedido.state == "enviado" and self.env[
                "gz.sign.config"].gz_ler()["avisar_cada_assinatura"]:
            pedido._gz_avisar_responsavel(_(
                "%(p)s assinou %(n)s (%(a)s de %(t)s).") % {
                "p": self.nome, "n": pedido.name,
                "a": pedido.total_assinados, "t": pedido.total_signatarios})
        return resultado


class GzSignCancelar(models.TransientModel):
    _name = "gz.sign.cancelar"
    _description = "Cancelar pedido de assinatura"

    request_id = fields.Many2one("gz.sign.request", required=True,
                                 readonly=True)
    motivo = fields.Text(required=True,
                         help="Aparece para quem abrir o link.")
    avisar = fields.Boolean(
        string="Avisar quem ainda não assinou", default=True,
        help="Envia o aviso de cancelamento, com o motivo, pelos canais "
             "configurados.")

    def action_confirmar(self):
        self.ensure_one()
        self.request_id.with_context(
            gz_sign_motivo=self.motivo, gz_sign_avisar=self.avisar
        ).action_cancelar()
        return {"type": "ir.actions.act_window_close"}

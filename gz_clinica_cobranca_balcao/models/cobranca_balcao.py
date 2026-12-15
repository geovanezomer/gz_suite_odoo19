# -*- coding: utf-8 -*-
"""Cobrar no balcão — a coparticipação da consulta numa janela (PRD-1/2/3).

**O que havia.** Dois caminhos que não se falavam: o da consulta ("Gerar
fatura" em rascunho → fatura → Confirmar → "Receber" → assistente de
pagamento), que exige o direito de Faturamento e passa por tela contábil,
e o da emissão rápida (uma tela, recibo sempre), que não conhece o
atendimento — a consulta ficava com "Falta faturar" para sempre e o "A
receber" do gestor inflava.

**O que este botão faz.** Uma janela com as linhas (procedimentos com valor
ao associado), o total, a forma de pagamento (as que a emissão rápida da
unidade tem) e nota/recibo. Ao confirmar, o caminho é o da emissão rápida
(`gz.emissao.registro.gz_processar` — o modelo, não a rota pública):
recebe, emite recibo/NFS-e e entrega; a fatura sai das linhas e baixa a
pendência. A confirmação humana continua — é esta janela, com as linhas e o
total (decisão Q13 de 11/11, no lugar da fatura em rascunho de 30/08).

**Quem pode.** A recepção (ou o gestor da clínica, ou quem fatura) da
UNIDADE da consulta. A conferência vem ANTES do `sudo`: as escritas
contábeis rodam como sistema porque a recepcionista não precisa — nem deve
— ver o menu de faturas da empresa.

**Uma cobrança só.** A consulta é travada (`FOR UPDATE`) e o que está
pendente é relido sob a trava; a janela que já cobrou devolve o mesmo
recibo; a que abriu antes de outra cobrar recusa ("Nada a cobrar").
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.gz_emissao_rapida.models.gz_emissao_pagamento import FORMAS

from .emissao_registro import CTX_CONSULTA

_logger = logging.getLogger(__name__)

#: quem cobra no balcão: a recepção, o gestor da clínica e quem já fatura
GRUPOS_COBRAM = ("gz_clinica.group_recepcao", "gz_clinica.group_gestor",
                 "account.group_account_invoice")
#: a unidade da janela, para a lista de formas mostrar só as configuradas
CTX_EMPRESA = "gz_cobranca_company_id"


class GzClinicaCobrancaBalcao(models.TransientModel):
    _name = "gz.clinica.cobranca.balcao"
    _description = "Cobrar no balcão"

    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Atendimento", required=True,
        readonly=True, ondelete="cascade", help="A consulta que está sendo cobrada.")
    company_id = fields.Many2one(related="consulta_id.company_id",
                                 string="Unidade",
                                 help="A cobrança é feita na unidade da consulta.")
    paciente_id = fields.Many2one(related="consulta_id.paciente_id",
                                  string="Atendido",
                                  help="Quem foi atendido; vai na descrição da linha.")
    faturar_para_id = fields.Many2one(related="consulta_id.faturar_para_id",
                                      string="Cobrar de",
                                      help="O titular da família (\"Faturar para\" da consulta).")
    currency_id = fields.Many2one(related="consulta_id.currency_id",
                                  help="Moeda da unidade.")
    linha_ids = fields.Many2many(
        "gz.clinica.consulta.procedimento", string="O que será cobrado",
        readonly=True,
        help="Os procedimentos com valor ao associado que ainda não foram "
             "cobrados, com o preço guardado no atendimento.")
    total = fields.Monetary(
        string="Total", readonly=True,
        help="A soma das linhas, como estavam quando a janela abriu. Se "
             "algo mudar antes de confirmar, a cobrança é recusada.")
    forma = fields.Selection(
        selection="_gz_selecao_formas", string="Forma de pagamento",
        help="As formas com diário configurado na emissão rápida desta "
             "unidade. Dinheiro entra no caixa do dia.")
    documento = fields.Selection(
        [("nota", "Nota fiscal (NFS-e)"), ("recibo", "Só recibo")],
        string="Documento", default="nota", required=True,
        help="O comprovante de pagamento sai nos dois casos. Com nota "
             "fiscal, a NFS-e é pedida à prefeitura na hora; se demorar, "
             "a emissão rápida tenta de novo sozinha.")
    motivo = fields.Char(
        string="Por que sem nota",
        help="Opcional. Fica registrado no recibo e na emissão.")
    registro_id = fields.Many2one(
        "gz.emissao.registro", string="Cobrança", readonly=True,
        help="O registro da emissão rápida criado pela cobrança.")
    recibo_anexo_id = fields.Many2one(
        "ir.attachment", string="Comprovante", readonly=True,
        help="O comprovante em PDF, anexado à consulta.")
    numero_documento = fields.Char(
        string="Nº do comprovante", readonly=True,
        help="Número do recibo, ou da fatura quando há nota fiscal.")
    situacao_texto = fields.Char(
        string="Situação", readonly=True,
        help="Recibo emitido, nota emitida ou nota pendente (a emissão "
             "rápida tenta de novo sozinha).")

    @api.model
    def _gz_selecao_formas(self):
        empresa_id = self.env.context.get(CTX_EMPRESA)
        if empresa_id:
            formas = self.env["res.company"].sudo().browse(
                empresa_id).exists().gz_emissao_formas_disponiveis()
            if formas:
                return [(f["chave"], f["rotulo"]) for f in formas]
        return list(FORMAS)

    # ------------------------------------------------------------------
    @api.model
    def _gz_conferir_quem_cobra(self, consulta):
        """Papel e unidade, ANTES de qualquer `sudo`."""
        if self.env.su:
            return
        usuario = self.env.user
        if not any(usuario.has_group(g) for g in GRUPOS_COBRAM):
            raise AccessError(_(
                "Só a recepção cobra no balcão. Peça a quem está no balcão."))
        consulta.check_access("read")
        if consulta.company_id not in self.env.companies:
            raise UserError(_(
                "Esta consulta é da unidade %s. Cobre na unidade dela: "
                "marque-a no seletor de empresas, no alto da tela."
            ) % consulta.company_id.name)

    @api.model
    def _gz_abrir(self, consulta):
        """Cria a janela com o que falta cobrar e devolve a ação."""
        consulta.ensure_one()
        self._gz_conferir_quem_cobra(consulta)
        sistema = consulta.sudo()
        pendentes = sistema._gz_procedimentos_a_faturar()
        if not pendentes:
            raise UserError(_(
                "Nada a cobrar neste atendimento: os procedimentos com valor "
                "já foram cobrados."))
        sistema._gz_conferir_faturavel()
        formas = sistema.company_id.gz_emissao_formas_disponiveis()
        if not formas:
            raise UserError(_(
                "A unidade %s não tem forma de pagamento configurada para "
                "cobrar no balcão (Emissão rápida: diário do dinheiro, cartão "
                "ou PIX). Peça ao financeiro."
            ) % sistema.company_id.name)
        contexto = {CTX_EMPRESA: sistema.company_id.id}
        janela = self.with_context(**contexto).create({
            "consulta_id": consulta.id,
            "linha_ids": [fields.Command.set(pendentes.ids)],
            "total": sum(pendentes.mapped("total")),
            "forma": formas[0]["chave"],
        })
        return {
            "type": "ir.actions.act_window",
            "name": _("Cobrar no balcão"),
            "res_model": self._name,
            "res_id": janela.id,
            "view_mode": "form",
            "views": [[False, "form"]],
            "target": "new",
            "context": contexto,
        }

    def action_confirmar(self):
        """Recebe, emite e baixa a pendência — uma vez."""
        self.ensure_one()
        if self.registro_id:
            return self._gz_reabrir()
        consulta = self.consulta_id
        self._gz_conferir_quem_cobra(consulta)
        sistema = consulta.sudo()
        # A trava: duas janelas (ou dois cliques) da mesma consulta esperam
        # uma pela outra, e a segunda relê o que ainda está pendente.
        self.env.cr.execute(
            "SELECT id FROM gz_clinica_consulta WHERE id = %s FOR UPDATE",
            [consulta.id])
        sistema.invalidate_recordset()
        sistema.procedimento_ids.invalidate_recordset()
        pendentes = sistema._gz_procedimentos_a_faturar()
        if not pendentes:
            raise UserError(_(
                "Nada a cobrar neste atendimento: ele já foi cobrado. Feche "
                "esta janela e abra a consulta de novo."))
        moeda = sistema.company_id.currency_id
        total = sum(pendentes.mapped("total"))
        if set(pendentes.ids) != set(self.linha_ids.ids) \
                or moeda.compare_amounts(total, self.total) != 0:
            raise UserError(_(
                "Os procedimentos mudaram desde que esta janela abriu. Feche "
                "e clique em \"Cobrar no balcão\" de novo para conferir o "
                "total."))
        sistema._gz_conferir_faturavel()
        empresa = sistema.company_id
        formas = [f["chave"] for f in empresa.gz_emissao_formas_disponiveis()]
        if self.forma not in formas:
            raise UserError(_("Escolha a forma de pagamento."))

        Registro = self.env["gz.emissao.registro"].sudo().with_company(
            empresa).with_context(**{CTX_CONSULTA: consulta.id})
        link = Registro.env["gz.emissao.link"]._gz_link_do_balcao(
            self.env.user, empresa)
        nomes = ", ".join(pendentes.mapped("procedimento_id.name"))
        dados = {
            "nome": sistema.faturar_para_id.name,
            "descricao": _("Atendimento %(consulta)s: %(procs)s") % {
                "consulta": sistema.name, "procs": nomes},
            "valor": total,
            "forma": self.forma,
            "formas": [{"forma": self.forma, "valor": total}],
            "tipo": self.documento,
            "motivo": self.motivo or "",
            "email": sistema.faturar_para_id.email or "",
        }
        registro = Registro.gz_processar(link, dados)
        # Daqui em diante o dinheiro foi registrado e a NFS-e pode já ter ido
        # à prefeitura: o PDF do comprovante que falha não pode desfazer a
        # cobrança (a nota ficaria sem fatura no sistema). A falha vai para a
        # consulta, à vista de quem cobrou, e não só para o log.
        try:
            with self.env.cr.savepoint():
                anexo = self._gz_anexar_comprovante(registro, sistema)
        except Exception:  # noqa: BLE001 — ver o comentário acima
            _logger.exception("GZ balcão: comprovante do registro %s não "
                              "gerado.", registro.id)
            anexo = self.env["ir.attachment"]
            sistema.message_post(body=_(
                "O comprovante em PDF não pôde ser gerado agora; a cobrança "
                "foi registrada. Peça a segunda via ao financeiro (Emissão "
                "rápida › %s).") % registro.display_name,
                subtype_xmlid="mail.mt_note")
        rotulos = dict(self._fields["documento"].selection)
        self.write({
            "registro_id": registro.id,
            "recibo_anexo_id": anexo.id,
            "numero_documento": registro.numero_documento,
            "situacao_texto": dict(registro._fields["situacao"]._description_selection(
                registro.env)).get(registro.situacao, registro.situacao),
        })
        sistema.message_post(body=_(
            "Cobrado no balcão: R$ %(valor).2f em %(forma)s — %(doc)s %(num)s "
            "(por %(quem)s)."
        ) % {"valor": total, "forma": registro.formas_resumo,
             "doc": rotulos.get(self.documento), "num": registro.numero_documento,
             "quem": self.env.user.name},
            attachment_ids=anexo.ids,
            subtype_xmlid="mail.mt_note")
        _logger.info("GZ balcão: consulta %s cobrada (registro %s, R$ %.2f).",
                     sistema.id, registro.id, total)
        return self._gz_reabrir()

    def _gz_anexar_comprovante(self, registro, consulta):
        """O comprovante da emissão rápida, anexado ao ATENDIMENTO — onde a
        recepção o reabre (o registro da emissão é do financeiro)."""
        conteudo, formato = self.env["ir.actions.report"].sudo() \
            ._render_qweb_pdf("gz_emissao_rapida.action_report_recibo",
                              registro.ids)
        extensao = "pdf" if formato == "pdf" else "html"
        nome = "Comprovante-%s.%s" % (
            (registro.numero_documento or str(registro.id)).replace("/", "-"),
            extensao)
        return self.env["ir.attachment"].sudo().create({
            "name": nome,
            "raw": conteudo,
            "res_model": "gz.clinica.consulta",
            "res_id": consulta.id,
            "mimetype": ("application/pdf" if formato == "pdf"
                         else "text/html"),
        })

    def _gz_reabrir(self):
        return {
            "type": "ir.actions.act_window",
            "name": _("Cobrado"),
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "views": [[False, "form"]],
            "target": "new",
            "context": {CTX_EMPRESA: self.consulta_id.company_id.id},
        }

    def action_imprimir(self):
        self.ensure_one()
        if not self.recibo_anexo_id:
            raise UserError(_("A cobrança ainda não foi feita."))
        return {
            "type": "ir.actions.act_url",
            "url": "/web/content/%s" % self.recibo_anexo_id.id,
            "target": "new",
        }


class GzClinicaConsultaBalcao(models.Model):
    _inherit = "gz.clinica.consulta"

    def action_gz_cobrar_balcao(self):
        self.ensure_one()
        return self.env["gz.clinica.cobranca.balcao"]._gz_abrir(self)

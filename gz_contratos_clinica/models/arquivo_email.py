# -*- coding: utf-8 -*-
"""FR7 (24/10/2026): o ARQUIVO DIÁRIO dos termos assinados por e-mail.

Pedido do dono: "todo contrato aprovado seja enviado automaticamente por um cronjob DIÁRIO para um
e-mail pré-cadastrado, com o anexo em PDF. Vale para todo site, todas as empresas. Texto básico, é
para arquivo próprio da empresa."

* **quais termos**: os cinco tipos de termo da clínica (adesão, inclusão, exclusão, cancelamento,
  aditivo) ASSINADOS e com o efeito vigente — a mesma "situação" da página dos termos
  (`_gz_termos_pagina_info`): no balcão, efeito executado; no autoatendimento (o gancho do
  `gz_clinica_adesao`), o pedido aprovado ("concluida"). Só os assinados a partir da data de corte
  (`gz_termos.arquivo_email_corte`, gravada na instalação/-u): o histórico não é despejado;
* **para onde**: o "E-mail de arquivo dos contratos" da unidade do termo (`res.company`); vazio,
  o parâmetro global (`gz_termos.arquivo_email`); os dois vazios → não envia (1 aviso no log por
  execução da rotina, que é diária);
* **como**: um e-mail por termo, pela fila do Odoo (`mail.mail`), remetente = e-mail da unidade, com
  o PDF assinado anexado; `gz_arquivo_email_em` (só do servidor) marca o enviado — não reenvia. Teto
  por execução (1000 desde 19/11; antes 300): o resto vai no dia seguinte.
* **o que leva**: os 6 itens pedidos (titular, UC, dependentes, convênio, data da assinatura, link de
  verificação do `gz_sign`) — sem CPF.

19/11/2026 (dono): vira o BACKUP dos PDFs dos termos — "qualquer PDF gerado eu gostaria de um
backup no e-mail":
* **cada tipo diz se arquiva** (`gz.contrato.tipo.gz_arquivo_email`), em vez da lista fixa: os cinco
  da clínica marcados aqui, os do sistema antigo marcados pelo `gz_portal_recepcao` — uma vez só
  (`_gz_arquivo_marcar_padrao`): o -u não religa o tipo que o dono desmarcou;
* **assinado**: só aprovado (como antes). O termo SEM efeito (sistema antigo) assinado é concluído
  (`_gz_termos_pagina_info`: "aprovado");
* **cancelado** com PDF gerado: vai também, marcado "CANCELADO — sem assinatura";
* **o histórico**: a 19.0.2.26.0 volta o corte a 2000 (`migrations/19.0.2.26.0`) — a primeira
  execução depois da atualização manda tudo o que ainda não foi.
"""
import logging

from markupsafe import Markup, escape

from odoo import _, api, fields, models
from odoo.exceptions import AccessError

_logger = logging.getLogger(__name__)

PARAM_GLOBAL = "gz_termos.arquivo_email"
PARAM_CORTE = "gz_termos.arquivo_email_corte"
#: 19/11: 1000 — o backup inteiro do histórico (desde o 1º termo) cabe na primeira execução
TETO_POR_EXECUCAO = 1000
TIPOS_DA_CLINICA = tuple("gz_contratos_clinica.tipo_termo_%s" % t for t in (
    "adesao", "inclusao", "exclusao", "cancelamento", "aditivo"))
FUSO_PADRAO = "America/Sao_Paulo"


class ResCompanyArquivoContratos(models.Model):
    _inherit = "res.company"

    # R7-I1 (segurança): só o administrador lê o e-mail de arquivo (a rotina lê em `sudo`).
    gz_contratos_email_arquivo = fields.Char(
        "E-mail de arquivo dos contratos", groups="base.group_system",
        help="Recebe, uma vez por dia, um e-mail por termo desta unidade (assinado e aprovado, ou "
             "cancelado), com o PDF. "
             "Vazio: vale o e-mail de arquivo de todas as unidades.")


class GzContratoTipoArquivo(models.Model):
    _inherit = "gz.contrato.tipo"

    gz_arquivo_email = fields.Boolean(
        "Arquivar por e-mail", default=False,
        help="Os termos deste tipo vão para o e-mail de arquivo dos contratos, com o PDF: o "
             "assinado depois de aprovado, e o cancelado (PDF gerado, sem assinatura).")

    @api.model
    def _gz_arquivo_marcar_padrao(self, xmlids, chave):
        """Marca "Arquivar por e-mail" nos tipos `xmlids` UMA vez por `chave` (cada módulo marca os
        seus na instalação/-u; depois, a escolha é do dono)."""
        icp = self.env["ir.config_parameter"].sudo()
        parametro = "gz_termos.arquivo_tipos_%s" % chave
        if icp.get_param(parametro):
            return False
        tipos = self.browse()
        for xmlid in xmlids:
            tipos |= self.env.ref(xmlid, raise_if_not_found=False) or tipos
        tipos.sudo().write({"gz_arquivo_email": True})
        icp.set_param(parametro, fields.Datetime.to_string(fields.Datetime.now()))
        return True


class ResConfigSettingsArquivoContratos(models.TransientModel):
    _inherit = "res.config.settings"

    gz_contratos_email_arquivo = fields.Char(
        related="company_id.gz_contratos_email_arquivo", readonly=False,
        groups="base.group_system")
    gz_contratos_email_arquivo_global = fields.Char(
        "E-mail de arquivo dos contratos (todas as unidades)",
        config_parameter=PARAM_GLOBAL,
        help="Usado pelas unidades sem e-mail de arquivo próprio.")
    gz_contratos_arquivo_pendentes = fields.Integer(
        "Termos assinados a arquivar", compute="_compute_gz_contratos_arquivo_pendentes")

    def _compute_gz_contratos_arquivo_pendentes(self):
        total = len(self.env["gz.contrato"]._gz_arquivo_pendentes()) \
            if self.env.user.has_group("base.group_system") else 0
        for registro in self:
            registro.gz_contratos_arquivo_pendentes = total

    def action_gz_contratos_arquivo_enviar(self):
        """"Enviar agora os pendentes": só o administrador."""
        if not self.env.user.has_group("base.group_system"):
            raise AccessError(_("Só o administrador envia o arquivo dos contratos."))
        enviados = self.env["gz.contrato"].sudo()._gz_arquivo_enviar()
        return {"type": "ir.actions.client", "tag": "display_notification",
                "params": {"type": "success" if enviados else "warning",
                           "message": _("%s termo(s) colocado(s) na fila de e-mail.") % enviados
                           if enviados else _("Nenhum termo enviado (nada pendente ou sem e-mail "
                                              "de arquivo)."),
                           "next": {"type": "ir.actions.client", "tag": "soft_reload"}}}


class GzContratoArquivoEmail(models.Model):
    _inherit = "gz.contrato"

    gz_arquivo_email_em = fields.Datetime(
        "Arquivado por e-mail em", readonly=True, copy=False, index="btree_not_null",
        help="Quando o termo assinado foi para o e-mail de arquivo da unidade (servidor).")

    # ── o campo é do servidor ───────────────────────────────────────────
    def _gz_arquivo_so_do_servidor(self, vals_list):
        if not self.env.su and any("gz_arquivo_email_em" in vals for vals in vals_list):
            raise AccessError(_("A data do arquivo por e-mail é gravada só pelo sistema."))

    @api.model_create_multi
    def create(self, vals_list):
        self._gz_arquivo_so_do_servidor(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        self._gz_arquivo_so_do_servidor([vals])
        return super().write(vals)

    @api.model
    def default_get(self, campos):
        return super().default_get([c for c in campos if c != "gz_arquivo_email_em"])

    # ── a data de corte ─────────────────────────────────────────────────
    @api.model
    def _gz_arquivo_gravar_corte(self):
        """Na instalação/-u (`data/arquivo_email_dados.xml`): grava a data de corte uma vez só."""
        icp = self.env["ir.config_parameter"].sudo()
        if not icp.get_param(PARAM_CORTE):
            icp.set_param(PARAM_CORTE, fields.Datetime.to_string(fields.Datetime.now()))

    def _gz_arquivo_corte(self):
        valor = self.env["ir.config_parameter"].sudo().get_param(PARAM_CORTE)
        corte = fields.Datetime.to_datetime(valor) if valor else False
        if not corte:            # parâmetro apagado: daqui em diante, nunca o histórico
            self._gz_arquivo_gravar_corte()
            corte = fields.Datetime.to_datetime(
                self.env["ir.config_parameter"].sudo().get_param(PARAM_CORTE))
        return corte

    # ── quais termos ────────────────────────────────────────────────────
    @api.model
    def _gz_arquivo_pendentes(self):
        """Os termos (`sudo`) dos tipos que arquivam, ainda não arquivados, desde o corte: o
        assinado APROVADO (efeito vigente / pedido concluído) e o CANCELADO com PDF gerado."""
        Contrato = self.sudo().with_context(active_test=False)
        corte = self._gz_arquivo_corte()
        candidatos = Contrato.search([
            ("tipo_id.gz_arquivo_email", "=", True), ("gz_arquivo_email_em", "=", False),
            "|", "&", ("estado", "=", "assinado"), ("data_assinatura", ">=", corte),
            "&", ("estado", "=", "cancelado"), ("create_date", ">=", corte)], order="id")
        assinados = candidatos.filtered(lambda c: c.estado == "assinado")
        info = assinados._gz_termos_pagina_info()
        vale = set(assinados.filtered(
            lambda c: info.get(c.id, {}).get("situacao") == "aprovado").ids)
        vale |= set(candidatos.filtered(lambda c: c.estado == "cancelado" and c.pdf).ids)
        return candidatos.filtered(lambda c: c.id in vale)

    def _gz_arquivo_destino(self, unidade):
        return (unidade.sudo().gz_contratos_email_arquivo or "").strip() or (
            self.env["ir.config_parameter"].sudo().get_param(PARAM_GLOBAL) or "").strip()

    # ── o e-mail ────────────────────────────────────────────────────────
    def _gz_arquivo_dados(self):
        """Os 6 itens do e-mail (texto puro, sem CPF)."""
        self.ensure_one()
        termo = self.sudo()
        vinculo = termo.vinculo_id
        titular = vinculo.paciente_id.name or termo.parte_ids.filtered(
            lambda p: p.papel == "contratante")[:1].nome or "—"
        unidade = termo._gz_termos_pagina_unidade()
        fuso = unidade.partner_id.tz or FUSO_PADRAO
        assinatura = fields.Datetime.context_timestamp(
            termo.with_context(tz=fuso), termo.data_assinatura).strftime("%d/%m/%Y %H:%M") \
            if termo.data_assinatura else "—"
        pedido = termo.request_id
        cancelado = termo.estado == "cancelado"
        if cancelado:
            link = _("Não assinado (termo cancelado)")
        elif termo.assinatura_meio == "papel":
            # FR9: não há verificação eletrônica — o papel assinado vai anexado.
            link = _("Assinado em papel (anexo)")
        else:
            link = pedido.gz_url_verificacao() if pedido and pedido.codigo_verificacao else "—"
        return {
            "numero": termo.name,
            "titular": titular,
            "uc": vinculo.uc_id.numero or vinculo.numero_identificacao or "—",
            "dependentes": termo.dependente_vinculo_ids.paciente_id.mapped("name"),
            "convenio": vinculo.convenio_id.name or "—",
            "assinatura": assinatura,
            "link": link,
            "papel": termo.assinatura_meio == "papel",
            "cancelado": cancelado,
            "unidade": unidade,
        }

    def _gz_arquivo_corpo(self, dados):
        dependentes = dados["dependentes"]
        if dependentes:
            lista = Markup("<ul>%s</ul>") % Markup("").join(
                Markup("<li>%s</li>") % nome for nome in dependentes)
        else:
            lista = Markup("—")
        linhas = [
            (_("Nome do titular"), escape(dados["titular"])),
            (_("UC"), escape(dados["uc"])),
            (_("Dependentes"), lista),
            (_("Convênio"), escape(dados["convenio"])),
            (_("Data da assinatura"), escape(dados["assinatura"])),
            (_("Assinatura") if dados.get("papel") or dados.get("cancelado")
             else _("Link para verificação da assinatura"), escape(dados["link"])),
        ]
        if dados.get("cancelado"):
            linhas.insert(0, (_("Situação"), escape(_("Cancelado — sem assinatura"))))
        corpo = Markup("").join(Markup("<p><strong>%s:</strong> %s</p>") % (rotulo, valor)
                                for rotulo, valor in linhas)
        return Markup("<div>%s<p>%s</p></div>") % (
            corpo, _("Arquivo interno da %s.") % dados["unidade"].name)

    def _gz_arquivo_anexo(self):
        """O PDF assinado (o final do pedido; sem ele, o documento do termo). FR9: assinado em
        papel, o termo anexado (foto ou PDF) no lugar do PDF selado."""
        self.ensure_one()
        termo = self.sudo()
        final = termo._gz_documento_final()
        if final.get("meio") == "papel":
            return self.env["ir.attachment"].sudo().create({
                "name": final["nome"], "datas": final["conteudo"], "mimetype": final["mimetype"],
                "res_model": "gz.contrato", "res_id": termo.id})
        pedido = termo.request_id
        conteudo = pedido.documento_assinado or termo.pdf
        if not conteudo:
            return self.env["ir.attachment"]
        nome = (pedido.documento_assinado_nome if pedido.documento_assinado else termo.pdf_nome) \
            or "%s.pdf" % termo.name.replace("/", "-")
        return self.env["ir.attachment"].sudo().create({
            "name": nome, "datas": conteudo, "mimetype": "application/pdf",
            "res_model": "gz.contrato", "res_id": termo.id})

    def _gz_arquivo_enviar_um(self, destino):
        self.ensure_one()
        dados = self._gz_arquivo_dados()
        unidade = dados["unidade"]
        termo = self.sudo().with_company(unidade)
        anexo = termo._gz_arquivo_anexo()
        assunto = _("Termo CANCELADO (sem assinatura) — %(n)s — %(t)s") if dados["cancelado"] \
            else _("Contrato assinado — %(n)s — %(t)s")
        valores = {
            "subject": assunto % {"n": dados["numero"], "t": dados["titular"]},
            "body_html": termo._gz_arquivo_corpo(dados),
            "email_to": destino,
            "auto_delete": False,
            "attachment_ids": [(6, 0, anexo.ids)],
        }
        if unidade.email:
            valores["email_from"] = unidade.email_formatted
        email = self.env["mail.mail"].sudo().with_company(unidade).create(valores)
        termo.write({"gz_arquivo_email_em": fields.Datetime.now()})
        return email

    @api.model
    def _gz_arquivo_enviar(self, limite=TETO_POR_EXECUCAO):
        """Coloca na fila um e-mail por termo pendente (até `limite`). Devolve quantos."""
        if not self.env.su:
            raise AccessError(_("O arquivo dos contratos é enviado só pelo sistema."))
        enviados, sem_destino = 0, set()
        for termo in self._gz_arquivo_pendentes():
            if enviados >= limite:
                break
            unidade = termo._gz_termos_pagina_unidade()
            destino = self._gz_arquivo_destino(unidade)
            if not destino:
                sem_destino.add(unidade.name or "-")
                continue
            try:
                with self.env.cr.savepoint():
                    termo._gz_arquivo_enviar_um(destino)
                enviados += 1
            except Exception:  # noqa: BLE001 — um termo não derruba a rotina
                _logger.exception("GZ Termos: arquivo por e-mail falhou em %s", termo.name)
        if sem_destino:
            _logger.warning(
                "GZ Termos: arquivo dos contratos sem e-mail de destino para %s — preencha o "
                "\"E-mail de arquivo dos contratos\" em Definições › Contratos.",
                ", ".join(sorted(sem_destino)))
        return enviados

    @api.model
    def _cron_gz_arquivo_email(self):
        return self.sudo()._gz_arquivo_enviar()

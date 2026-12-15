# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)

import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.safe_eval import safe_eval

from .wl_provider import (MOTIVO_RESTRITO, WlProviderError, get_provider,
                          modo_restrito)


# Teto por rodada dos crons deste arquivo. `search` sem `limit` num cron
# carrega a tabela inteira: numa base com anos de histórico isso estoura
# de madrugada, e o sintoma é o cron parar — não um erro visível.
# O que sobra entra na rodada seguinte, porque o domínio continua
# casando com ele.
GZ_TETO_CRON = 200

_logger = logging.getLogger(__name__)


class WlCampaign(models.Model):
    """Campanha de disparo em massa via WhatsApp — o equivalente do
    'mailing.mailing' (Email Marketing) do próprio Odoo, mas para
    WhatsApp. Cada campanha tem uma lista de destinatários (contatos,
    grupos, ou ambos), uma mensagem, anexos opcionais, e pode ser
    disparada agora ou agendada."""

    _name = "wl.campaign"
    _description = "Campanha WhatsApp"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "create_date desc"

    # ── Identificação ────────────────────────────────────────────────
    name = fields.Char(string="Nome da campanha", required=True, tracking=True)
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True,
        default=lambda self: self.env.company,
    )
    state = fields.Selection(
        selection=[
            ("draft", "Rascunho"),
            ("scheduled", "Agendada"),
            ("sending", "Enviando"),
            ("sent", "Enviada"),
            ("cancelled", "Cancelada"),
        ],
        string="Situação", default="draft", tracking=True, index=True,
    )

    # ── Conteúdo ─────────────────────────────────────────────────────
    template_id = fields.Many2one(
        "wl.message.template", string="Usar template",
        help="Selecione um template pronto para preencher a mensagem "
             "automaticamente. Você ainda pode editar o texto depois.",
    )
    body = fields.Text(
        string="Mensagem", required=True,
        help="Texto que será enviado. Variáveis trocadas por destinatário: "
             "{nome} (primeiro nome), {nome_completo} e {telefone} — e as dos "
             "módulos instalados (ex.: {link_dependentes}).",
    )
    attachment_ids = fields.Many2many(
        "ir.attachment", "wl_campaign_attachment_rel",
        "campaign_id", "attachment_id", string="Anexos",
        help="Imagem, vídeo, áudio ou documento enviado junto com a mensagem.",
    )
    preview_text = fields.Char(
        string="Prévia", compute="_compute_preview_text",
        help="Como a mensagem aparece resumida nas listas.",
    )

    # ── Destinatários ────────────────────────────────────────────────
    recipient_type = fields.Selection(
        selection=[
            ("partners", "Contatos"),
            ("groups", "Grupos de WhatsApp"),
            ("recipient_list", "Lista de Destinatários"),
            ("system", "Definido pelo sistema (uso interno)"),
        ],
        string="Enviar para", default="partners", required=True,
    )
    partner_domain = fields.Char(
        string="Filtro de contatos",
        default="[('phone', '!=', False)]",
        help="Domínio técnico para selecionar os contatos. Padrão: todos "
             "os contatos com telefone preenchido.",
    )
    partner_ids = fields.Many2many(
        "res.partner", "wl_campaign_partner_rel",
        "campaign_id", "partner_id", string="Contatos selecionados",
        compute="_compute_partner_ids", store=True, readonly=False,
    )
    group_ids = fields.Many2many(
        "wl.group", "wl_campaign_group_rel",
        "campaign_id", "group_id", string="Grupos destinatários",
    )
    recipient_list_id = fields.Many2one(
        "wl.recipient.list", string="Lista de destinatários",
    )
    recipient_count = fields.Integer(
        string="Total de destinatários", compute="_compute_recipient_count",
    )

    # ── Envio / anti-ban ─────────────────────────────────────────────
    scheduled_date = fields.Datetime(
        string="Agendar para",
        help="Deixe vazio para enviar assim que confirmar.",
    )

    # ── Rastreamento ─────────────────────────────────────────────────
    recipient_result_ids = fields.One2many(
        "wl.campaign.recipient", "campaign_id", string="Resultado por destinatário",
    )
    sent_count = fields.Integer(compute="_compute_result_counts", store=True)
    delivered_count = fields.Integer(compute="_compute_result_counts", store=True)
    read_count = fields.Integer(compute="_compute_result_counts", store=True)
    failed_count = fields.Integer(compute="_compute_result_counts", store=True)

    # ── Computes ─────────────────────────────────────────────────────
    @api.depends("body")
    def _compute_preview_text(self):
        for rec in self:
            text = (rec.body or "").strip().replace("\n", " ")
            rec.preview_text = (text[:80] + "…") if len(text) > 80 else text

    @api.onchange("template_id")
    def _onchange_template_id(self):
        if self.template_id:
            self.body = self.template_id.body

    @api.depends("partner_domain", "recipient_type")
    def _compute_partner_ids(self):
        """Resolve o filtro de contatos de cada campanha.

        Duas correções em relação à primeira versão, e a segunda é a que
        importa:

        **N+1.** Um `search` por campanha, dentro do laço. Abrir a lista
        com trinta campanhas disparava trinta consultas a `res.partner`,
        cada uma podendo varrer a base inteira. Campanhas que
        compartilham o mesmo filtro — o caso comum, porque a pessoa
        duplica a anterior — agora consultam uma vez só.

        **`raise` dentro de compute.** Domínio inválido em UMA campanha
        derrubava a leitura de TODAS: o Odoo computa em lote, e a
        exceção sobe antes de qualquer `rec` receber valor. O sintoma
        era a lista inteira falhando com erro de sintaxe, sem dizer qual
        registro tem o filtro quebrado.

        Compute é leitura. Recusar leitura por causa de dado ruim em um
        registro é desproporcional — o certo é aquele registro ficar
        vazio, e a validação impedir que o filtro ruim seja GRAVADO
        (ver `_check_partner_domain`).
        """
        Partner = self.env["res.partner"]
        cache = {}

        for rec in self:
            if rec.recipient_type != "partners" or not rec.partner_domain:
                rec.partner_ids = [(5, 0, 0)]
                continue

            bruto = rec.partner_domain
            if bruto not in cache:
                try:
                    cache[bruto] = Partner.search(safe_eval(bruto))
                except Exception:  # noqa: BLE001
                    _logger.warning(
                        "Campanha %s: filtro de contatos inválido (%s). "
                        "A campanha fica sem destinatários até o filtro "
                        "ser corrigido.", rec.display_name or rec.id, bruto)
                    cache[bruto] = Partner.browse()
            rec.partner_ids = cache[bruto]

    @api.constrains("partner_domain", "recipient_type")
    def _check_partner_domain(self):
        """Recusa o filtro ruim na GRAVAÇÃO, não na leitura.

        É aqui que o `raise` pertence: quem está salvando tem o
        contexto para corrigir, e a mensagem chega na tela certa.
        """
        for rec in self:
            if rec.recipient_type != "partners" or not rec.partner_domain:
                continue
            try:
                dominio = safe_eval(rec.partner_domain)
                self.env["res.partner"].search(dominio, limit=1)
            except Exception as exc:  # noqa: BLE001
                raise ValidationError(_(
                    "Filtro de contatos inválido em '%(campanha)s'.\n\n"
                    "Detalhe: %(erro)s\n\n"
                    "Exemplo de filtro válido:\n"
                    "[('phone', '!=', False)]"
                ) % {"campanha": rec.name or "", "erro": str(exc)[:150]})

    @api.depends("recipient_type", "partner_ids", "group_ids", "recipient_list_id.line_count",
                 "recipient_result_ids")
    def _compute_recipient_count(self):
        for rec in self:
            if rec.recipient_type == "groups":
                rec.recipient_count = len(rec.group_ids)
            elif rec.recipient_type == "recipient_list":
                rec.recipient_count = rec.recipient_list_id.line_count
            elif rec.recipient_type == "system":
                rec.recipient_count = len(rec.recipient_result_ids)
            else:
                rec.recipient_count = len(rec.partner_ids)

    @api.depends(
        "recipient_result_ids.state"
    )
    def _compute_result_counts(self):
        for rec in self:
            results = rec.recipient_result_ids
            rec.sent_count = len(results.filtered(lambda r: r.state in ("sent", "delivered", "read")))
            rec.delivered_count = len(results.filtered(lambda r: r.state in ("delivered", "read")))
            rec.read_count = len(results.filtered(lambda r: r.state == "read"))
            rec.failed_count = len(results.filtered(lambda r: r.state == "failed"))

    # ── Ações de ciclo de vida ───────────────────────────────────────
    def action_schedule(self):
        for rec in self:
            if not rec.scheduled_date:
                raise UserError(_("Defina uma data de agendamento antes."))
            rec.state = "scheduled"

    def action_cancel(self):
        self.write({"state": "cancelled"})

    def action_reset_draft(self):
        self.write({"state": "draft"})

    def action_send_test(self):
        """Envia a mensagem (com anexos) diretamente para o número de
        teste configurado em Configurações, sem afetar o estado da
        campanha nem os destinatários reais — equivalente ao 'Enviar
        amostra' do Email Marketing nativo.

        Conferência antes do sudo (onda a4): o ``call_button`` não confere
        os ids; quem testa é quem pode operar ESTA campanha (ACL + regra
        multiempresa)."""
        self.check_access("write")
        self.ensure_one()
        test_phone = self.env["ir.config_parameter"].sudo().get_param("wl.test_phone", "")
        if not test_phone:
            raise UserError(
                _("Nenhum número de teste configurado. Defina um em "
                  "Whats MKT ▸ Configurações ▸ Comportamento de Envio.")
            )
        test_phone = self.env["wl.lead"].normalize_phone(test_phone)
        if not test_phone:
            raise UserError(
                _("O número de teste configurado não é um telefone válido. "
                  "Corrija em Whats MKT ▸ Configurações.")
            )
        if not (self.body or "").strip() and not self.attachment_ids:
            raise UserError(_("A mensagem está vazia — nada para enviar."))

        # FW1: o teste é um clique humano para o número de teste — envio manual.
        provider = get_provider(self.env, liberado=True)
        try:
            if self.attachment_ids:
                if len(self.attachment_ids) == 1:
                    provider.send_media(test_phone, self.attachment_ids[0], caption=self.body)
                else:
                    for attachment in self.attachment_ids:
                        provider.send_media(test_phone, attachment)
                    if self.body:
                        provider.send_text(test_phone, self.body)
            else:
                provider.send_text(test_phone, self.body)
        except WlProviderError as exc:
            raise UserError(str(exc)) from exc

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Teste enviado ✅"),
                "message": _("Mensagem de teste enviada para %s.") % test_phone,
                "type": "success",
            },
        }

    def action_send_now(self):
        """Dispara a campanha a partir do clique do botão. Sem delay
        artificial entre mensagens neste primeiro lote — evita travar
        a resposta ao usuário por vários segundos/minutos. O intervalo
        anti-bloqueio configurado passa a valer a partir do próximo
        lote (processado pelo cron em segundo plano, sem bloquear
        ninguém)."""
        if modo_restrito(self.env):
            # FW1: campanha é envio em massa — no modo restrito não sai, nem por clique.
            raise UserError(_("O WhatsApp está em modo restrito (Whats MKT ▸ Configurações ▸ "
                              "Envios de WhatsApp): campanhas não são enviadas. Só saem o código "
                              "de validação da assinatura e os envios manuais, um a um."))
        for rec in self:
            rec._prepare_recipients()
            rec.state = "sending"
            rec._send_batch(apply_delay=False)

    def _prepare_recipients(self):
        """Cria os registros de rastreamento (wl.campaign.recipient), um
        por destinatário, se ainda não existirem."""
        self.ensure_one()
        if self.recipient_type == "system":
            # Destinatários já foram criados diretamente por código
            # (ex: sequência de mensagens, lembrete transacional) —
            # nada a fazer aqui.
            return
        Recipient = self.env["wl.campaign.recipient"]
        Lead = self.env["wl.lead"]
        # existing_keys sempre em telefone NORMALIZADO (recipient.phone
        # já é gravado normalizado) — comparar contra telefone bruto do
        # contato/lista causaria duplicidade não detectada.
        existing_keys = set(
            self.recipient_result_ids.mapped(lambda r: r.phone or r.group_id.id)
        )

        if self.recipient_type == "groups":
            for group in self.group_ids:
                if group.id in existing_keys:
                    continue
                Recipient.create({
                    "campaign_id": self.id,
                    "group_id": group.id,
                    "state": "pending",
                })
        elif self.recipient_type == "recipient_list":
            candidate_phones = [
                line.phone for line in self.recipient_list_id.line_ids
                if line.phone
            ]
            allowed = self.env["wl.consent"].filter_allowed_phones(candidate_phones)
            for line in self.recipient_list_id.line_ids:
                if not line.phone:
                    continue
                normalized_phone = Lead.normalize_phone(line.phone)
                if not normalized_phone or normalized_phone in existing_keys:
                    continue
                if normalized_phone not in allowed:
                    continue
                Recipient.create({
                    "campaign_id": self.id,
                    "phone": normalized_phone,
                    "state": "pending",
                })
        else:
            candidate_phones = [p.phone for p in self.partner_ids if p.phone]
            allowed = self.env["wl.consent"].filter_allowed_phones(candidate_phones)
            for partner in self.partner_ids:
                if not partner.phone:
                    continue
                normalized_phone = Lead.normalize_phone(partner.phone)
                if not normalized_phone or normalized_phone in existing_keys:
                    continue
                if normalized_phone not in allowed:
                    continue
                Recipient.create({
                    "campaign_id": self.id,
                    "partner_id": partner.id,
                    "phone": normalized_phone,
                    "state": "pending",
                })

    def _send_batch(self, apply_delay=True):
        """Envia um LOTE dos destinatários pendentes desta campanha
        (não necessariamente todos), respeitando o tamanho de lote e o
        limite de mensagens por hora configurados. Se sobrar
        destinatário pendente após o lote, a campanha permanece em
        'sending' e o cron continua depois — assim campanhas grandes
        não travam a tela nem estouram o tempo de uma requisição HTTP.

        `apply_delay=False` é usado no clique síncrono do botão
        "Enviar Agora" — evita travar a resposta HTTP por vários
        segundos. Chamadas feitas pelo cron (lotes seguintes de uma
        campanha grande) usam o intervalo normal, já que rodam em
        segundo plano e não bloqueiam ninguém esperando a tela.
        """
        self.ensure_one()
        pending = self.recipient_result_ids.filtered(lambda r: r.state == "pending")
        if not pending:
            self.state = "sent"
            return
        if modo_restrito(self.env):
            # FW1: modo restrito — a campanha (agendada, em andamento ou o passo de uma
            # sequência) se encerra sem enviar. Os destinatários ficam "Não enviado (modo
            # restrito)": voltar ao Normal não solta o acumulado de uma vez.
            pending.write({"state": "restrito", "error_message": MOTIVO_RESTRITO})
            self.state = "sent"
            _logger.info("Whats MKT: campanha '%s' encerrada sem envio (%s destinatário(s)): "
                         "WhatsApp em modo restrito.", self.name, len(pending))
            return

        ICP = self.env["ir.config_parameter"].sudo()
        delay_seconds = int(ICP.get_param("wl.send_delay_seconds", 3)) if apply_delay else 0
        batch_size = int(ICP.get_param("wl.batch_size", 20)) or len(pending)

        # Reserva no rate limiter central, que é global: o teto protege
        # o NÚMERO do WhatsApp, e campanha, lembrete clínico, cobrança e
        # alerta saem todos pelo mesmo número.
        #
        # `consume_budget` e não `remaining_budget`: este cron roda a
        # cada 5 minutos junto com o de sequências, e o da clínica a cada
        # 10 — em workers distintos. Consultar o saldo e agir depois
        # deixava os três lerem o mesmo número e enviarem por cima uns
        # dos outros.
        RateLimiter = self.env["wl.rate.limiter"]
        reservadas = RateLimiter.consume_budget(
            min(batch_size, len(pending)),
            source="wl_campaign:%s" % self.id, esperar=False)
        if reservadas is None:
            # Outro lote (clínica ou outra campanha) enviando agora.
            return
        if reservadas == 0:
            _logger.info(
                "Whats MKT: limite de %s msg/hora atingido — campanha '%s' "
                "aguarda o próximo ciclo.", RateLimiter.max_per_hour(), self.name,
            )
            return

        to_process = pending[:reservadas]

        provider = get_provider(self.env)
        LinkTracking = self.env["wl.link.tracking"]
        for recipient in to_process:
            # Envolve URLs do texto em links rastreáveis, um conjunto de
            # links por destinatário — assim cada clique é atribuído a
            # quem realmente clicou, não à campanha como um todo.
            # Personaliza ANTES de rastrear: o link pessoal de cada um
            # também vira link rastreado (e o clique é atribuído a ele).
            tracked_body = LinkTracking.wrap_message_urls(
                recipient._wl_personalizar(self.body),
                campaign_id=self.id,
                recipient_id=recipient.id,
                template_id=self.template_id.id,
                target_phone=recipient.phone,
            )
            recipient._send(provider, tracked_body, self.attachment_ids, template=self.template_id)
            # Sem commit manual aqui de propósito: commitar a cada
            # mensagem quebra a atomicidade da transação (se o processo
            # cair no meio, fica um estado parcial impossível de saber
            # se foi enviado de verdade ou não). O tamanho do lote já é
            # limitado (wl.batch_size), então o pior caso de uma falha
            # no meio do caminho é perder o progresso de um lote, não
            # da campanha inteira.
            if delay_seconds:
                import time
                time.sleep(delay_seconds)

        # Devolve ao teto o que foi reservado e não saiu. `_send` marca o
        # destinatário como 'failed' quando o provider recusa, então o
        # que continua fora de 'sent/delivered/read' não consumiu o
        # número — e não pode consumir o teto de quem ainda vai sair.
        enviadas_de_fato = len(to_process.filtered(
            lambda r: r.state in ("sent", "delivered", "read")))
        nao_usadas = reservadas - enviadas_de_fato
        if nao_usadas > 0:
            self.env["wl.rate.limiter"].release_budget(
                nao_usadas, source="wl_campaign:%s" % self.id)

        remaining = self.recipient_result_ids.filtered(lambda r: r.state == "pending")
        self.state = "sending" if remaining else "sent"

    # ── Cron: processa campanhas agendadas e continua envios grandes ──
    @api.model
    def _cron_process_scheduled(self):
        """Dispara campanhas agendadas cujo horário já chegou, e
        continua o envio de campanhas 'sending' que ainda têm
        destinatários pendentes (lote seguinte de uma campanha grande)."""
        now = fields.Datetime.now()
        due = self.search([
            ("state", "=", "scheduled"),
            ("scheduled_date", "<=", now),
        ], limit=GZ_TETO_CRON)
        # savepoint por campanha: sem ele, uma campanha com destinatário
        # inválido aborta o laço e IMPEDE TODAS AS OUTRAS de disparar
        # naquela execução — e o rollback desfaz até as que já tinham
        # saído. O sintoma é ausência: ninguém percebe campanha que não
        # foi enviada.
        #
        # O savepoint é necessário mesmo com try: erro de banco deixa o
        # cursor abortado e derruba as seguintes em cascata, com o log
        # culpando a campanha errada.
        for campaign in due:
            try:
                with self.env.cr.savepoint():
                    _logger.info(
                        "Whats MKT: disparando campanha agendada '%s'",
                        campaign.name)
                    campaign._prepare_recipients()
                    campaign.state = "sending"
                    campaign._send_batch(apply_delay=True)
            except Exception as exc:  # noqa: BLE001
                _logger.warning(
                    "Whats MKT: falha ao disparar a campanha '%s': %s",
                    campaign.name, exc)

        in_progress = self.search([("state", "=", "sending")],
                                  limit=GZ_TETO_CRON)
        for campaign in in_progress:
            has_pending = bool(
                campaign.recipient_result_ids.filtered(lambda r: r.state == "pending")
            )
            if not has_pending:
                continue
            try:
                with self.env.cr.savepoint():
                    _logger.info(
                        "Whats MKT: continuando envio da campanha '%s' "
                        "(lote seguinte)", campaign.name)
                    campaign._send_batch()
            except Exception as exc:  # noqa: BLE001
                _logger.warning(
                    "Whats MKT: falha ao continuar a campanha '%s': %s",
                    campaign.name, exc)

    # ── Ações auxiliares de UI ───────────────────────────────────────
    def action_view_results(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Resultado — %s") % self.name,
            "res_model": "wl.campaign.recipient",
            "view_mode": "list,form",
            "domain": [("campaign_id", "=", self.id)],
        }

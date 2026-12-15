# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
#
# Modelo central: uma regra de automação declarativa. Cada regra define
# UM gatilho (palavra-chave no assunto do lead) e ATÉ DUAS ações
# (e-mail via mail.template + WhatsApp).
#
# Este módulo implementa APENAS o e-mail. O envio de WhatsApp vive no
# módulo-ponte gz_crm_automation_whatsapp, que sobrescreve os três
# pontos de extensão marcados abaixo com "Ponto de extensão".
#
# Até a 19.0.1.1.1 o WhatsApp era enviado daqui, com import defensivo do
# whatsapp_mkt repetido em sete pontos e a lógica de
# degradação reescrita em cada um. A dependência real existia e não era
# declarada no manifest.
#
# Toda execução é rastreada em gz.crm.automation.log — o que permite
# auditar reenvios, entender por que uma regra não disparou e depurar
# templates sem sair do Odoo.

import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)



class GzCrmAutomation(models.Model):
    """Regra de automação de CRM.

    Um registro descreve: "quando um lead é criado com <palavra-chave> no
    assunto, envie <template de e-mail> e/ou <mensagem de WhatsApp>".

    A execução é síncrona (no `create` do lead), então o disparo é
    instantâneo — sem depender de cron.
    """

    _name = "gz.crm.automation"
    _description = "Regra de Automação de CRM"
    _order = "sequence, name"
    _rec_name = "name"

    # ── Identificação ────────────────────────────────────────────────
    name = fields.Char(
        string="Nome da automação",
        required=True,
        translate=True,
        help="Ex: 'Isca Calculadora Investimentos', 'Boas-vindas Site'",
    )
    active = fields.Boolean(
        default=True,
        help="Desative para pausar sem excluir a regra.",
    )
    sequence = fields.Integer(default=10)
    company_id = fields.Many2one(
        "res.company",
        string="Empresa",
        index=True,
        default=lambda self: self.env.company,
        help=(
            "A regra só dispara para leads desta empresa. Deixe em branco "
            "para valer em todas — é o comportamento que existia antes da "
            "19.0.3.0.0, quando não havia este campo e uma regra cadastrada "
            "numa empresa disparava para leads de qualquer outra."
        ),
    )
    description = fields.Text(
        string="Descrição interna",
        help="Anotações sobre a regra — só visíveis para você.",
    )

    # ── Gatilho ──────────────────────────────────────────────────────
    trigger_keyword = fields.Char(
        string="Palavra-chave no assunto",
        required=True,
        help=(
            "A regra dispara quando o assunto do lead (campo Nome) contiver "
            "esta palavra. Não diferencia maiúsculas/minúsculas."
        ),
    )
    trigger_match_mode = fields.Selection(
        [
            ("contains", "Contém"),
            ("equals", "É exatamente igual"),
            ("starts_with", "Começa com"),
            ("regex", "Expressão regular"),
        ],
        string="Modo de correspondência",
        default="contains",
        required=True,
        help=(
            "Contém: mais comum. "
            "É igual: assunto tem que ser exatamente a palavra-chave. "
            "Começa com: útil para prefixos como 'ISCA_'. "
            "Regex: para casos avançados."
        ),
    )
    trigger_type = fields.Selection(
        [
            ("any", "Qualquer (Lead ou Oportunidade)"),
            ("lead", "Apenas Leads"),
            ("opportunity", "Apenas Oportunidades"),
        ],
        string="Tipo de registro",
        default="any",
        required=True,
        help=(
            "Filtra o tipo de registro que dispara a regra. "
            "Use 'Qualquer' se seu formulário pode gerar os dois tipos."
        ),
    )
    team_id = fields.Many2one(
        "crm.team",
        string="Equipe de vendas (opcional)",
        help=(
            "Se preenchido, a regra só dispara para leads dessa equipe. "
            "Deixe em branco para aplicar a leads de qualquer equipe."
        ),
    )

    # ── Ação: E-mail ─────────────────────────────────────────────────
    send_email = fields.Boolean(
        string="Enviar e-mail",
        default=True,
    )
    email_template_id = fields.Many2one(
        "mail.template",
        string="Template de e-mail",
        domain="[('model', '=', 'crm.lead')]",
        help=(
            "Template do Odoo aplicável a Lead/Oportunidade. "
            "Duplique um template existente em Técnico ▸ E-mail ▸ "
            "Modelos de e-mail e customize."
        ),
    )
    email_subject = fields.Char(
        string="Assunto do e-mail",
        help=(
            "Assunto fixo para o e-mail. Se vazio, usa o assunto do template "
            "ou o nome do lead como fallback. "
            "Ex: 'Seu acesso às calculadoras está liberado'"
        ),
    )

    # ── Ação: WhatsApp ───────────────────────────────────────────────
    send_whatsapp = fields.Boolean(
        string="Enviar WhatsApp",
        default=True,
        help=(
            "Requer o módulo-ponte gz_crm_automation_whatsapp, que se "
            "instala junto com o Whats MKT (whatsapp_mkt). Sem "
            "ele a mensagem é registrada no log como 'no_module' e apenas "
            "o e-mail é enviado."
        ),
    )
    whatsapp_module_available = fields.Boolean(
        compute="_compute_whatsapp_available",
        string="WhatsApp disponível?",
    )
    whatsapp_body = fields.Text(
        string="Corpo da mensagem",
        help=(
            "Corpo da mensagem de WhatsApp. Use variáveis entre chaves — "
            "veja a lista de placeholders disponíveis na dica ao lado."
        ),
    )

    # ── Variáveis customizáveis ──────────────────────────────────────
    custom_link = fields.Char(
        string="Link personalizado {link}",
        help=(
            "Disponível como {link} nos templates. Útil para iscas — "
            "ex: https://ci.geovanezomer.com.br"
        ),
    )

    # ── Controle / Auditoria ─────────────────────────────────────────
    tag_id = fields.Many2one(
        "crm.tag",
        string="Tag de controle",
        help=(
            "Tag aplicada ao lead após o disparo. Evita reenvios "
            "duplicados: se o lead já tiver esta tag, a regra não "
            "dispara novamente. Deixe em branco — será criada "
            "automaticamente no primeiro salvamento."
        ),
    )
    prevent_reexecution = fields.Boolean(
        string="Evitar reenvio",
        default=True,
        help=(
            "Se ligado, cada lead só recebe o disparo uma vez — a tag "
            "de controle é verificada antes de executar."
        ),
    )
    log_ids = fields.One2many(
        "gz.crm.automation.log",
        "automation_id",
        string="Histórico de execuções",
    )
    log_count = fields.Integer(
        string="Execuções",
        compute="_compute_log_count",
    )
    last_execution = fields.Datetime(
        string="Última execução",
        compute="_compute_log_count",
    )

    # ────────────────────────────────────────────────────────────────
    # Computes
    # ────────────────────────────────────────────────────────────────
    @api.depends()
    def _compute_whatsapp_available(self):
        disponivel = self._gz_whatsapp_disponivel()
        for rec in self:
            rec.whatsapp_module_available = disponivel

    @api.depends("log_ids", "log_ids.create_date")
    def _compute_log_count(self):
        for rec in self:
            logs = rec.log_ids.sorted(lambda l: l.create_date or fields.Datetime.now(), reverse=True)
            rec.log_count = len(logs)
            rec.last_execution = logs[0].create_date if logs else False

    # ────────────────────────────────────────────────────────────────
    # Constraints
    # ────────────────────────────────────────────────────────────────
    @api.constrains("trigger_keyword", "trigger_match_mode")
    def _check_regex_valid(self):
        for rec in self:
            if rec.trigger_match_mode == "regex" and rec.trigger_keyword:
                try:
                    re.compile(rec.trigger_keyword)
                except re.error as e:
                    raise ValidationError(
                        _("Expressão regular inválida: %s") % str(e)
                    ) from e

    @api.constrains("send_email", "email_template_id")
    def _check_email_template(self):
        for rec in self:
            if rec.send_email and not rec.email_template_id:
                raise ValidationError(
                    _("Você marcou 'Enviar e-mail' mas não escolheu um template. "
                      "Selecione um em Ação ▸ E-mail ou desmarque a opção.")
                )

    @api.constrains("send_whatsapp", "whatsapp_body")
    def _check_whatsapp_body(self):
        for rec in self:
            if rec.send_whatsapp and not (rec.whatsapp_body or "").strip():
                raise ValidationError(
                    _("Você marcou 'Enviar WhatsApp' mas o corpo está vazio. "
                      "Escreva a mensagem ou desmarque a opção.")
                )

    @api.constrains("send_email", "send_whatsapp")
    def _check_at_least_one_action(self):
        for rec in self:
            if not (rec.send_email or rec.send_whatsapp):
                raise ValidationError(
                    _("A automação precisa ter pelo menos uma ação ativa: "
                      "e-mail ou WhatsApp.")
                )

    # ────────────────────────────────────────────────────────────────
    # CRUD
    # ────────────────────────────────────────────────────────────────
    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for rec in records:
            rec._ensure_control_tag()
        return records

    def write(self, vals):
        result = super().write(vals)
        for rec in self:
            rec._ensure_control_tag()
        return result

    def _ensure_control_tag(self):
        """Garante que exista uma tag de controle vinculada."""
        self.ensure_one()
        if self.tag_id:
            return
        tag_name = "AUTO: " + self.name[:30]
        tag = self.env["crm.tag"].search([("name", "=", tag_name)], limit=1)
        if not tag:
            tag = self.env["crm.tag"].create({"name": tag_name})
        self.tag_id = tag

    # ────────────────────────────────────────────────────────────────
    # Matching — determina se a regra se aplica a um lead
    # ────────────────────────────────────────────────────────────────
    def _matches_lead(self, lead):
        """Verifica se a regra deve disparar para este lead.

        Retorna tupla (bool_matches, motivo). O motivo é usado no log
        quando a regra NÃO dispara, para facilitar o debug.
        """
        self.ensure_one()

        if not self.active:
            return False, _("Regra inativa")

        if self.team_id and lead.team_id != self.team_id:
            return False, _(
                "Equipe do lead (%s) não corresponde à equipe da regra (%s)"
            ) % (lead.team_id.name or "—", self.team_id.name)

        # Filtra por tipo (lead vs opportunity)
        if self.trigger_type != "any":
            lead_type = lead.type or "lead"
            if lead_type != self.trigger_type:
                type_label = dict(self._fields["trigger_type"].selection).get(
                    self.trigger_type, self.trigger_type
                )
                return False, _(
                    "Tipo do registro '%s' não corresponde ao filtro '%s'"
                ) % (lead_type, type_label)

        subject = (lead.name or "").strip()
        if not subject:
            return False, _("Lead sem assunto (campo Nome vazio)")

        keyword = (self.trigger_keyword or "").strip()
        if not keyword:
            return False, _("Palavra-chave da regra vazia")

        match = False
        if self.trigger_match_mode == "contains":
            match = keyword.upper() in subject.upper()
        elif self.trigger_match_mode == "equals":
            match = keyword.upper() == subject.upper()
        elif self.trigger_match_mode == "starts_with":
            match = subject.upper().startswith(keyword.upper())
        elif self.trigger_match_mode == "regex":
            try:
                match = bool(re.search(keyword, subject, re.IGNORECASE))
            except re.error as e:
                return False, _("Regex inválido: %s") % str(e)

        if not match:
            return False, _(
                "Assunto '%s' não corresponde a '%s' (modo: %s)"
            ) % (subject, keyword, self.trigger_match_mode)

        if self.prevent_reexecution and self.tag_id and self.tag_id in lead.tag_ids:
            return False, _("Lead já processado por esta regra (tag presente)")

        return True, _("Correspondência OK")

    # ────────────────────────────────────────────────────────────────
    # Rendering — substitui variáveis {nome}, {link}, etc.
    # ────────────────────────────────────────────────────────────────
    def _render_context(self, lead):
        """Devolve o dicionário de variáveis disponíveis nos templates."""
        self.ensure_one()
        nome = lead.contact_name or lead.partner_name or _("Cliente")
        return {
            "nome": nome,
            "email": lead.email_from or "",
            "telefone": lead.phone or "",
            "empresa": lead.partner_name or "",
            "assunto": lead.name or "",
            "link": self.custom_link or "",
        }

    def _render_text(self, template, ctx):
        """Substitui variáveis {var} no texto. Deixa placeholders
        desconhecidos como estão em vez de quebrar."""
        if not template:
            return ""
        result = template
        for key, value in ctx.items():
            result = result.replace("{" + key + "}", str(value or ""))
        return result

    # ────────────────────────────────────────────────────────────────
    # Pontos de extensão — implementados em gz_crm_automation_whatsapp
    # ────────────────────────────────────────────────────────────────
    @api.model
    def _gz_whatsapp_disponivel(self):
        """Há um canal de WhatsApp instalado?

        Sem o módulo-ponte, não. O ponte sobrescreve para True.
        """
        return False

    def _gz_enviar_whatsapp(self, lead, ctx, log_vals, errors):
        """Envia a mensagem de WhatsApp da regra para o lead.

        Implementação vazia por desenho: este módulo não conhece nenhum
        provedor. O gz_crm_automation_whatsapp sobrescreve com o envio
        real — opt-out, teto por hora, retry e contabilização no
        orçamento global do Whats MKT.
        """
        log_vals["whatsapp_status"] = "no_module"
        return False

    # ────────────────────────────────────────────────────────────────
    # Execução
    # ────────────────────────────────────────────────────────────────
    def _execute_on_lead(self, lead):
        """Executa a regra em um único lead. Sempre grava um log.

        Dividido em canais depois de chegar a cinco níveis de
        aninhamento — o método mais profundo do portfólio. Cada canal
        (`_gz_canal_email`, `_gz_canal_whatsapp`) recebe o log e a lista
        de erros e devolve preenchidos; a orquestração aqui em cima fica
        plana e legível de cima a baixo.

        A profundidade importava: o `try/except/finally` do e-mail
        estava no quinto nível, dentro de `if/elif/else` dentro de `if`,
        e o `finally` que limpa `gz_automation_link` era difícil de
        enxergar como o que é — uma limpeza que precisa rodar mesmo com
        o envio falhando.
        """
        self.ensure_one()

        log_vals = {
            "automation_id": self.id,
            "lead_id": lead.id,
            "email_status": "skipped",
            "whatsapp_status": "skipped",
        }

        matches, reason = self._matches_lead(lead)
        if not matches:
            log_vals.update({"state": "skipped", "note": reason})
            self.env["gz.crm.automation.log"].create(log_vals)
            return False

        ctx = self._render_context(lead)
        errors = []

        if self.send_email:
            self._gz_canal_email(lead, log_vals, errors)
        if self.send_whatsapp:
            self._gz_canal_whatsapp(lead, ctx, log_vals, errors)

        if self.tag_id and self.prevent_reexecution:
            lead.write({"tag_ids": [(4, self.tag_id.id)]})

        log_vals.update(self._gz_estado_do_log(log_vals, errors))
        self.env["gz.crm.automation.log"].create(log_vals)
        return log_vals["state"] in ("success", "partial")

    # ── Canais ───────────────────────────────────────────────────────
    #
    # Cada canal preenche `log_vals` e acrescenta a `errors`. Nenhum
    # levanta: a execução de uma regra não pode ser interrompida porque
    # um dos canais falhou — o outro ainda tem chance, e o log precisa
    # ser gravado de qualquer forma.

    def _gz_canal_email(self, lead, log_vals, errors):
        """E-mail via mail.template.

        O template usa QWeb (Odoo 19). Variáveis disponíveis::

            <t t-out="object.contact_name or object.partner_name or ''"/>
            <t t-out="object.email_from or ''"/>
            <t t-out="object.gz_automation_link or ''"/>  ← link da regra
        """
        self.ensure_one()
        if not self.email_template_id:
            log_vals["email_status"] = "error"
            errors.append(_("E-mail: template não configurado"))
            return
        if not lead.email_from:
            log_vals["email_status"] = "no_recipient"
            errors.append(_("E-mail: lead sem endereço de e-mail"))
            return

        try:
            # Grava o link no campo do lead — o template QWeb acessa via
            # object.gz_automation_link.
            lead.sudo().write({"gz_automation_link": self.custom_link or ""})
            assunto = (
                self.email_subject
                or self.email_template_id.subject
                or lead.name
                or self.name
            )
            self.email_template_id.send_mail(
                lead.id,
                force_send=True,
                raise_exception=True,
                email_values={"subject": assunto},
            )
            log_vals["email_status"] = "sent"
        except Exception as exc:  # noqa: BLE001
            log_vals["email_status"] = "error"
            errors.append(_("E-mail: %s") % str(exc)[:300])
            _logger.exception(
                "gz_crm_automation: falha no envio de e-mail "
                "(regra %s, lead %s)", self.id, lead.id)
        finally:
            self._gz_limpar_link(lead)

    def _gz_limpar_link(self, lead):
        """Apaga o link temporário gravado no lead para o template.

        Precisa rodar mesmo com o envio falhando, senão o campo fica
        sujo e o próximo template de outra regra renderiza o link
        errado. Aninhado dentro do `finally` era fácil de perder de
        vista; aqui o nome diz o que é.
        """
        try:
            lead.sudo().write({"gz_automation_link": False})
        except Exception:  # noqa: BLE001
            # except amplo engole erro de programação junto com a falha
            # esperada. O comportamento continua degradando em silêncio —
            # mas fica rastreável no log.
            _logger.debug("Falha ao limpar gz_automation_link", exc_info=True)

    def _gz_canal_whatsapp(self, lead, ctx, log_vals, errors):
        """Decisão de tentar ou não; o envio é do módulo-ponte.

        Aqui só se pergunta: há canal instalado? o lead tem telefone?
        Tudo o que depende de provedor — normalização, opt-out, teto por
        hora, retry — vive em `_gz_enviar_whatsapp`, no
        `gz_crm_automation_whatsapp`.
        """
        self.ensure_one()
        if not self._gz_whatsapp_disponivel():
            log_vals["whatsapp_status"] = "no_module"
            return
        if not lead.phone:
            log_vals["whatsapp_status"] = "no_recipient"
            errors.append(_("WhatsApp: lead sem telefone"))
            return
        self._gz_enviar_whatsapp(lead, ctx, log_vals, errors)

    @api.model
    def _gz_estado_do_log(self, log_vals, errors):
        """Estado final: sucesso, parcial ou erro.

        'partial' existe porque um canal pode ter saído e o outro não —
        e tratar isso como erro esconderia o e-mail que de fato chegou
        ao lead.
        """
        enviou = any(
            log_vals[chave] == "sent"
            for chave in ("email_status", "whatsapp_status"))
        if errors:
            return {"state": "partial" if enviou else "error",
                    "note": "\n".join(errors)}
        return {"state": "success", "note": _("Executada com sucesso")}

    # ────────────────────────────────────────────────────────────────
    # Ações da view
    # ────────────────────────────────────────────────────────────────
    def action_test(self):
        """Abre o wizard de teste para executar a regra em um lead escolhido."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Testar: %s") % self.name,
            "res_model": "gz.crm.automation.test",
            "view_mode": "form",
            "target": "new",
            "context": {"default_automation_id": self.id},
        }

    def action_view_logs(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Histórico — %s") % self.name,
            "res_model": "gz.crm.automation.log",
            "view_mode": "list,form",
            "domain": [("automation_id", "=", self.id)],
            "context": {"search_default_automation_id": self.id},
        }

    def action_toggle_active(self):
        for rec in self:
            rec.active = not rec.active
        return True

    # ────────────────────────────────────────────────────────────────
    # Hook central: chamado pelo override em crm.lead
    # ────────────────────────────────────────────────────────────────
    @api.model
    def _dispatch_for_lead(self, lead):
        """Ponto de entrada único chamado pelo `create` de crm.lead.

        Itera todas as regras ativas em ordem de sequência e executa a
        primeira que corresponder. Retorna True se alguma regra disparou.
        """
        # Filtro por empresa: regra sem empresa vale para todas (compatível
        # com as regras criadas antes de o campo existir); com empresa, só
        # para leads daquela. Sem isto, um lead da filial dispara a regra da
        # matriz e o log fica registrado na empresa errada.
        empresa = lead.company_id
        dominio = [("active", "=", True)]
        if empresa:
            dominio.append(("company_id", "in", [False, empresa.id]))
        rules = self.search(dominio)
        for rule in rules:
            matches, _reason = rule._matches_lead(lead)
            if matches:
                rule._execute_on_lead(lead)
                # Nota de design: só executamos UMA regra por lead — a
                # primeira que corresponder na ordem de sequência. Isso
                # é intencional: evita spam ao lead se duas regras
                # tiverem gatilhos sobrepostos.
                return True
        return False

    # ────────────────────────────────────────────────────────────────
    # Cron: retentar leads adiados pelo teto por hora
    # ────────────────────────────────────────────────────────────────
    @api.model
    def _cron_retry_hourly_limited(self):
        """Ponto de extensão. Sem canal de WhatsApp, não há o que retentar.

        O registro ir.cron fica neste módulo de propósito, e não no
        módulo-ponte: mover um registro de dados entre módulos custa
        migração de ir.model.data e quebra qualquer referência salva.
        O cron roda e não faz nada enquanto o ponte não estiver instalado.
        """
        return False

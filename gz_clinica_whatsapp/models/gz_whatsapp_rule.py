# -*- coding: utf-8 -*-
# Copyright (C) 2025 GZ Consultoria de Negócios & Investimentos
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Motor de regras de WhatsApp para o fluxo clínico.
#
# Três modos de gatilho:
#   evento   — dispara quando a consulta muda para um estado específico
#              (ex: "agendada" → confirmação, "falta" → recuperação)
#   agendado — materializa uma mensagem N horas/dias antes/depois de
#              uma âncora temporal da consulta (ex: data_hora - 1 dia)
#   cron     — "Rotina": a regra não dispara sozinha; quem a enfileira é
#              uma rotina própria (ex.: o recall de plano de tratamento
#              parado, `_cron_recall_planos`). Mudança de estado da
#              consulta NUNCA a usa (upgrade clínico T6, achado A3: o
#              recall era evento "finalizada" e saía minutos depois da
#              consulta, dizendo "faz tempo que não nos vemos").
#
# A janela de envio é HORA LOCAL da filial da consulta
# (`res.company._gz_fuso()`), conferida no despacho.
#
# A regra NÃO envia mensagem diretamente. Ela materializa registros em
# gz.clinica.whatsapp.message (estado "queued"), que são despachados
# pelo cron _cron_dispatch. Isso dá: retry, janela horária, throttle,
# cancelamento em cascata e auditoria.

import logging

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.gz_clinica.models.gz_selecoes import TIPOS_AGENDAMENTO

_logger = logging.getLogger(__name__)


def gz_texto_link_agenda(env, links):
    """Texto do `{link_agenda}`: o link do Google e o .ics (iPhone/Outlook).

    Decisão 4 do dono: "link Google + .ics com UID fixo na confirmação do
    WhatsApp e no portal". `links` é o `gz_links_agenda()` da consulta
    (`{"google": url, "ics": url}`, ou `{}` quando a filial desligou os
    links): vazio, o texto também é vazio. Os links levam só horário,
    unidade e endereço — nada clínico. Fonte única do texto: régua,
    pré-visualização da régua e contatos a fazer.
    """
    if not links:
        return ""
    return env._(
        "Salvar na agenda:\nGoogle: %(google)s\niPhone/Outlook: %(ics)s",
        google=links.get("google") or "", ics=links.get("ics") or "")


def gz_substituir_variaveis(texto, valores):
    """Troca cada `{variavel}` do texto pelo valor.

    A linha que é SÓ uma variável e ficou vazia sai inteira, com a quebra:
    `{link_agenda}` com os links desligados (ou sem consulta) não deixa
    linha em branco a mais na mensagem. Variável no meio de uma frase é
    trocada por vazio, como sempre foi.
    """
    if not texto:
        return texto or ""
    linhas = []
    for linha in texto.split("\n"):
        sozinha = linha.strip()
        chave = sozinha[1:-1] if (sozinha.startswith("{")
                                  and sozinha.endswith("}")) else None
        if chave in valores and not valores[chave]:
            continue
        for nome, valor in valores.items():
            linha = linha.replace("{" + nome + "}", str(valor or ""))
        linhas.append(linha)
    return "\n".join(linhas)


class GzWhatsappRule(models.Model):
    _name = "gz.clinica.whatsapp.rule"
    _description = "Regra de WhatsApp Clínico"
    _order = "sequence, name"
    _check_company_auto = True

    # ── Identificação ────────────────────────────────────────────────
    name = fields.Char("Nome", required=True)
    active = fields.Boolean(default=True)
    sequence = fields.Integer(default=10)
    description = fields.Text("Descrição interna")
    company_id = fields.Many2one(
        "res.company", string="Filial", required=True,
        default=lambda self: self.env.company,
    )

    # ── Gatilho ──────────────────────────────────────────────────────
    trigger_mode = fields.Selection(
        [
            ("evento", "Evento (mudança de estado)"),
            ("agendado", "Agendado (antes/depois de uma data)"),
            ("cron", "Rotina (sem gatilho)"),
        ],
        string="Modo do Gatilho",
        required=True,
        default="evento",
        help="Evento: envia quando a consulta entra no estado escolhido. "
             "Agendado: envia um tempo antes ou depois da data da "
             "consulta. Rotina: a regra não dispara com a consulta — quem "
             "a usa é uma rotina do sistema (ex.: o recall de plano de "
             "tratamento parado, semanal).",
    )

    # -- Modo EVENTO --
    trigger_estado = fields.Selection(
        [
            ("agendada", "Agendada (criação)"),
            ("sala_espera", "Sala de Espera (check-in)"),
            ("aguardando_triagem", "Aguardando Triagem"),
            ("em_triagem", "Em Triagem"),
            ("aguardando_medico", "Aguardando Médico"),
            ("em_atendimento", "Em Atendimento"),
            ("finalizada", "Finalizada"),
            ("cancelada", "Cancelada"),
            ("falta", "Falta"),
        ],
        string="Quando entrar no estado",
        help="A regra dispara quando a consulta transicionar para este estado.",
    )

    # -- Modo AGENDADO --
    anchor_field = fields.Selection(
        [
            ("data_hora", "Data/hora agendada"),
            ("hora_finalizacao", "Hora de finalização"),
        ],
        string="Campo âncora",
        default="data_hora",
        help="De qual campo da consulta o offset é calculado.",
    )
    offset_value = fields.Integer(
        "Offset",
        default=-1,
        help=(
            "Negativo = antes da âncora, positivo = depois. "
            "Ex: -1 com unidade 'dias' = 1 dia antes da consulta."
        ),
    )
    offset_unit = fields.Selection(
        [("hours", "Horas"), ("days", "Dias")],
        string="Unidade do offset",
        default="days",
    )
    send_window_start = fields.Float(
        "Horário inicial de envio",
        default=8.0,
        help="Hora local mínima para enviar (0-24), no fuso da filial da "
             "consulta. Ex: 8.0 = 08:00. Vale para todos os modos: fora da "
             "janela a mensagem espera na fila até o horário abrir.",
    )
    send_window_end = fields.Float(
        "Horário final de envio",
        default=20.0,
        help="Hora local máxima para enviar (0-24), no fuso da filial da "
             "consulta. Ex: 20.0 = 20:00.",
    )

    # ── Filtros (opcionais, AND) ─────────────────────────────────────
    tipo_consulta_ids = fields.Many2many(
        "gz.clinica.tipo.consulta",
        string="Tipos de consulta",
        help="Vazio = qualquer tipo.",
    )
    especialidade_ids = fields.Many2many(
        "gz.clinica.especialidade",
        string="Especialidades",
        help="Vazio = qualquer especialidade.",
    )
    profissional_ids = fields.Many2many(
        "hr.employee",
        string="Profissionais",
        help="Vazio = qualquer profissional.",
    )
    # Mesma lista da consulta (`gz_selecoes.TIPOS_AGENDAMENTO`, D1): com
    # 3 dos 6 valores, uma régua só para teleatendimento ou encaixe era
    # impossível de configurar.
    tipo_visita = fields.Selection(
        TIPOS_AGENDAMENTO,
        string="Tipo de agendamento",
        help="Vazio = qualquer tipo de agendamento (consulta, retorno, "
             "urgência, encaixe, teleatendimento ou sessão de "
             "procedimento).",
    )

    # ── Conteúdo ─────────────────────────────────────────────────────
    body = fields.Text(
        "Mensagem",
        required=True,
        help=(
            "Placeholders disponíveis:\n"
            "  {paciente}        — nome completo\n"
            "  {primeiro_nome}   — primeiro nome\n"
            "  {data}            — data da consulta (DD/MM/AAAA)\n"
            "  {hora}            — hora da consulta (HH:MM)\n"
            "  {profissional}    — nome do profissional\n"
            "  {especialidade}   — especialidade\n"
            "  {consultorio}     — nome do consultório\n"
            "  {endereco}        — endereço da filial\n"
            "  {clinica}         — nome da empresa/filial\n"
            "  {link}            — link personalizado da regra\n"
            "  {link_documento}  — link do documento (Fase 4, prescrição/atestado)\n"
            "  {link_agenda}     — \"Salvar na agenda\": link do Google e\n"
            "                      link .ics (iPhone/Outlook), só com horário,\n"
            "                      unidade e endereço. Use numa linha própria:\n"
            "                      com os links desligados na filial, a linha\n"
            "                      some da mensagem\n"
            "  {preparo}         — preparo dos exames pedidos na consulta\n"
            "                      (jejum, horário, orientações) — CLÍNICO\n"
        ),
    )
    wl_template_id = fields.Many2one(
        "wl.message.template",
        string="Template Whats MKT",
        help=(
            "Se preenchido, usa o template aprovado do Whats MKT em "
            "vez do corpo acima. Necessário para envios fora da janela "
            "de 24h na Meta Cloud API."
        ),
    )
    custom_link = fields.Char(
        "Link personalizado {link}",
        help="Disponível como {link} no corpo da mensagem.",
    )
    recipient_type = fields.Selection(
        [
            ("paciente", "Paciente"),
            ("profissional", "Profissional"),
        ],
        string="Destinatário",
        default="paciente",
        required=True,
    )

    # ── Confirmação interativa (Fase 2) ──────────────────────────────
    use_buttons = fields.Boolean(
        "Enviar com botões de confirmação",
        default=False,
        help=(
            "Envia a mensagem com botões interativos de resposta rápida "
            "(Confirmo / Preciso remarcar). A resposta do paciente "
            "atualiza automaticamente o campo de confirmação da consulta."
        ),
    )
    button_confirm_label = fields.Char(
        "Texto do botão 'Confirmar'",
        default="✅ Confirmo",
    )
    button_reschedule_label = fields.Char(
        "Texto do botão 'Remarcar'",
        default="📅 Remarcar",
    )

    # ── Documento vinculado (Fase 4) ────────────────────────────────
    document_type = fields.Selection(
        [
            ("none", "Nenhum"),
            ("prescricao", "Última prescrição da consulta"),
            ("atestado", "Último atestado da consulta"),
        ],
        string="Documento para {link_documento}",
        default="none",
        help=(
            "Se selecionado, o placeholder {link_documento} é substituído "
            "por um link público com token expirável (72h) para o PDF "
            "do documento. Requer opt-in clínico do paciente."
        ),
    )

    # ── Consentimento ────────────────────────────────────────────────
    is_clinical_content = fields.Boolean(
        "Conteúdo clínico",
        default=False,
        help=(
            "Se marcado, exige opt-in clínico específico do paciente "
            "(gz_wa_clinical_opt_in) além do opt-in de lembrete."
        ),
    )
    somente_com_preparo = fields.Boolean(
        "Só quando houver preparo",
        help="A regra só dispara se algum exame pedido na consulta tiver "
             "preparo (jejum, horário ou orientação) no catálogo.")
    requires_opt_in = fields.Boolean(
        "Exige opt-in",
        default=True,
        help=(
            "Se marcado, só envia para pacientes com gz_wa_opt_in=True. "
            "Desmarque apenas para mensagens operacionais essenciais "
            "(ex: aviso de cancelamento pela clínica)."
        ),
    )

    # ── Estatísticas ─────────────────────────────────────────────────
    message_ids = fields.One2many(
        "gz.clinica.whatsapp.message", "rule_id", string="Mensagens",
    )
    message_count = fields.Integer(
        compute="_compute_message_count",
    )
    sent_count = fields.Integer(
        compute="_compute_message_count",
    )

    @api.depends("message_ids.state")
    def _compute_message_count(self):
        """Contagem por agregação, não por carga em memória.

        A versão anterior fazia search() + len() + filtered() por regra:
        cada abertura da lista de regras materializava TODAS as mensagens
        já enviadas, uma vez por regra. Custo linear no histórico, que
        só cresce — o tipo de lentidão que aparece meses depois e ninguém
        associa à tela. _read_group resolve no banco, em duas consultas
        para o conjunto inteiro.
        """
        Message = self.env["gz.clinica.whatsapp.message"]
        if not self.ids:
            for rec in self:
                rec.message_count = rec.sent_count = 0
            return

        totais = dict(Message._read_group(
            domain=[("rule_id", "in", self.ids)],
            groupby=["rule_id"],
            aggregates=["__count"],
        ))
        enviadas = dict(Message._read_group(
            domain=[("rule_id", "in", self.ids), ("state", "=", "sent")],
            groupby=["rule_id"],
            aggregates=["__count"],
        ))
        for rec in self:
            rec.message_count = totais.get(rec, 0)
            rec.sent_count = enviadas.get(rec, 0)

    # ── Constraints ──────────────────────────────────────────────────
    @api.constrains("trigger_mode", "trigger_estado")
    def _check_trigger_estado(self):
        for rec in self:
            if rec.trigger_mode == "evento" and not rec.trigger_estado:
                raise ValidationError(_(
                    "No modo Evento, selecione o estado que dispara a regra."
                ))

    @api.constrains("trigger_mode", "anchor_field", "offset_unit")
    def _check_agendado(self):
        for rec in self:
            if rec.trigger_mode == "agendado":
                if not rec.anchor_field:
                    raise ValidationError(_(
                        "No modo Agendado, selecione o campo âncora."
                    ))
                if not rec.offset_unit:
                    raise ValidationError(_(
                        "No modo Agendado, selecione a unidade do offset."
                    ))

    @api.constrains("send_window_start", "send_window_end")
    def _check_send_window(self):
        for rec in self:
            if not (0 <= rec.send_window_start < 24):
                raise ValidationError(_(
                    "Horário inicial de envio deve estar entre 0 e 23.99."
                ))
            if not (0 < rec.send_window_end <= 24):
                raise ValidationError(_(
                    "Horário final de envio deve estar entre 0.01 e 24."
                ))
            if rec.send_window_start >= rec.send_window_end:
                raise ValidationError(_(
                    "Horário inicial deve ser menor que o final."
                ))

    # ── Matching ─────────────────────────────────────────────────────
    def _matches_consulta(self, consulta):
        """Verifica se a regra deve se aplicar a esta consulta.
        Retorna (bool, motivo_string)."""
        self.ensure_one()

        if not self.active:
            return False, "Regra inativa"

        if self.company_id and consulta.company_id != self.company_id:
            return False, "Filial diferente"

        if self.tipo_consulta_ids and consulta.tipo_consulta_id not in self.tipo_consulta_ids:
            return False, "Tipo de consulta não corresponde"

        if self.especialidade_ids:
            esp = consulta.profissional_id.especialidade_id if consulta.profissional_id else False
            if esp and esp not in self.especialidade_ids:
                return False, "Especialidade não corresponde"

        if self.profissional_ids and consulta.profissional_id not in self.profissional_ids:
            return False, "Profissional não corresponde"

        if self.tipo_visita and consulta.tipo_visita != self.tipo_visita:
            return False, "Tipo de visita não corresponde"

        if self.somente_com_preparo and not consulta._gz_preparo_exames():
            return False, "Sem exame com preparo nesta consulta"

        return True, "OK"

    # ── Rendering ────────────────────────────────────────────────────
    def _render_context(self, consulta):
        """Dicionário de variáveis para substituição no template.
        NUNCA inclua dados clínicos (CID, diagnóstico, prescrição)."""
        self.ensure_one()
        paciente = consulta.paciente_id
        profissional = consulta.profissional_id

        nome_completo = paciente.name or "Paciente"
        primeiro_nome = nome_completo.split()[0] if nome_completo else "Paciente"

        data_str = ""
        hora_str = ""
        if consulta.data_hora:
            # NO FUSO da clínica (26/09/2026): o valor gravado é UTC, e o
            # lembrete de uma consulta às 09:38 dizia "às 12:38". O fuso é
            # o da filial da consulta (`_gz_fuso`), nunca o de quem está
            # logado: a rotina roda sem usuário de verdade.
            local = consulta._gz_local(consulta.data_hora)
            data_str = local.strftime("%d/%m/%Y")
            hora_str = local.strftime("%H:%M")

        especialidade = ""
        if profissional and hasattr(profissional, "especialidade_id") and profissional.especialidade_id:
            especialidade = profissional.especialidade_id.name or ""

        return {
            "paciente": nome_completo,
            "primeiro_nome": primeiro_nome,
            "data": data_str,
            "hora": hora_str,
            "profissional": profissional.name if profissional else "",
            "especialidade": especialidade,
            "consultorio": consulta.consultorio_id.name if consulta.consultorio_id else "",
            "endereco": consulta.endereco_consultorio_display or "",
            "clinica": consulta.company_id.name or "",
            "link": self.custom_link or "",
            "link_documento": self._resolve_document_link(consulta),
            # Upgrade clínico (R2; auditoria A-05): link do Google E .ics
            # com token HMAC da consulta (decisão 4 do dono) — só horário,
            # unidade e endereço, nada clínico. Vazio quando a filial
            # desligou os links da agenda (`gz_links_agenda`).
            "link_agenda": gz_texto_link_agenda(
                self.env, consulta.gz_links_agenda()),
            # Cita os EXAMES — informação de saúde: a regra que usa
            # {preparo} deve ser marcada como conteúdo clínico.
            "preparo": consulta._gz_preparo_exames(),
        }

    def _render_body(self, consulta):
        """Renderiza o corpo da mensagem com placeholders substituídos."""
        self.ensure_one()
        return gz_substituir_variaveis(
            self.body or "", self._render_context(consulta))

    def _resolve_document_link(self, consulta):
        """Gera o link público com token para o documento vinculado."""
        self.ensure_one()
        if self.document_type == "none" or not self.document_type:
            return ""

        from ..controllers.documento_publico import DocumentoPublicoController

        base_url = self.env["ir.config_parameter"].sudo().get_param(
            "web.base.url", ""
        )

        if self.document_type == "prescricao":
            doc = consulta.prescricao_ids[:1]
            if not doc:
                return ""
            return DocumentoPublicoController.generate_document_url(
                "prescricao", doc.id, doc.create_date, base_url,
                env=self.env)
        elif self.document_type == "atestado":
            doc = self.env["gz.clinica.atestado"].search([
                ("consulta_id", "=", consulta.id),
            ], limit=1, order="create_date desc")
            if not doc:
                return ""
            return DocumentoPublicoController.generate_document_url(
                "atestado", doc.id, doc.create_date, base_url,
                env=self.env)

        return ""

    # ── Resolve telefone ─────────────────────────────────────────────
    def _resolve_phone(self, consulta):
        """Retorna o telefone normalizado do destinatário, ou False."""
        self.ensure_one()
        WlLead = self.env["wl.lead"]

        if self.recipient_type == "profissional":
            prof = consulta.profissional_id
            if not prof:
                return False
            # hr.employee pode ter work_phone ou user_id.partner_id.phone
            raw = prof.work_phone or (
                prof.user_id.partner_id.phone if prof.user_id else False
            )
        else:
            partner = consulta.paciente_id
            # Odoo 19 removeu `mobile` de res.partner — só `phone`
            raw = partner.phone or False

        if not raw:
            return False
        return WlLead.normalize_phone(raw)

    # ── Ações da view ────────────────────────────────────────────────
    def action_view_messages(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Mensagens — %s") % self.name,
            "res_model": "gz.clinica.whatsapp.message",
            "view_mode": "list,form",
            "domain": [("rule_id", "=", self.id)],
        }

    def action_toggle_active(self):
        for rec in self:
            rec.active = not rec.active

    # ────────────────────────────────────────────────────────────────
    # Envio de teste
    # ────────────────────────────────────────────────────────────────
    def action_send_test(self):
        """Envia UMA mensagem de teste imediatamente, sem passar pela
        outbox nem esperar cron.

        Renderiza o corpo usando como amostra a última consulta agendada
        que casa com os filtros desta regra. Se não houver consulta
        compatível, monta um contexto genérico com placeholders textuais
        ("Paciente Exemplo", "01/01/2026" etc.) — o objetivo do teste
        é validar o TEMPLATE, não a integração com uma consulta real.

        Destino: o campo "Telefone de teste" das Configurações
        (gz_clinica_wa.test_phone). Se não estiver preenchido, mostra
        erro amigável em vez de tentar mandar para vazio.
        """
        from odoo.exceptions import UserError
        from odoo.addons.whatsapp_mkt.models.wl_provider import (
            get_provider, WlProviderError,
        )

        self.ensure_one()
        # Só quem altera a regra (o gestor) manda o teste: a recepção lê a regra, e o `call_kw`
        # não confere nada — por RPC ela disparava WhatsApp (INTA4, 16/10/2026, item A.5).
        self.check_access("write")

        ICP = self.env["ir.config_parameter"].sudo()
        # Telefone de teste é o do Whats MKT (wl.test_phone) — mesmo que
        # o "Enviar Teste" das campanhas do manager usa. Único ponto de
        # configuração no sistema.
        test_phone = (ICP.get_param("wl.test_phone", "") or "").strip()
        if not test_phone:
            raise UserError(_(
                "Nenhum telefone de teste configurado.\n\n"
                "Preencha em Configurações → Whats MKT → "
                "\"Número para envio de teste\" (formato com DDI+DDD, "
                "ex: 5548999999999)."
            ))

        # Normaliza para o formato do provedor
        WlLead = self.env["wl.lead"]
        target_phone = WlLead.normalize_phone(test_phone) or test_phone

        # Tenta pegar uma consulta real que case com os filtros da regra
        # para tornar o teste o mais realista possível. Se não houver,
        # cai para o mock de contexto.
        consulta_amostra = self._find_sample_consulta()
        if consulta_amostra:
            body = self._render_body(consulta_amostra)
            fonte_amostra = _("baseado na consulta %s") % consulta_amostra.name
        else:
            body = self._render_body_with_mock()
            fonte_amostra = _("com dados de exemplo (nenhuma consulta real bate com os filtros)")

        # Cabeçalho de teste — deixa claro que é um envio manual
        body_teste = (
            f"🧪 [TESTE — Regra: {self.name}]\n"
            f"[Renderizado {fonte_amostra}]\n"
            f"---\n{body}"
        )

        # Envia AGORA, sem passar pelo outbox nem esperar cron
        try:
            # FW1: "Testar" é clique do gestor, para o número de teste — envio manual.
            provider = get_provider(self.env, liberado=True)
            if self.use_buttons:
                buttons = [
                    {"id": "gz_confirm_test",
                     "title": (self.button_confirm_label or "✅ Confirmo")[:20]},
                    {"id": "gz_reschedule_test",
                     "title": (self.button_reschedule_label or "📅 Remarcar")[:20]},
                ]
                provider.send_interactive_buttons(target_phone, body_teste, buttons)
            else:
                provider.send_text(target_phone, body_teste)
        except WlProviderError as exc:
            raise UserError(_(
                "Erro do provedor WhatsApp:\n\n%s\n\n"
                "Verifique as credenciais e o número de teste."
            ) % str(exc))
        except Exception as exc:
            raise UserError(_(
                "Falha ao enviar teste:\n\n%s"
            ) % str(exc)[:500])

        _logger.info(
            "gz_clinica_whatsapp: teste manual enviado — regra %s, destino %s",
            self.name, target_phone,
        )

        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success",
                "title": _("Teste enviado"),
                "message": _("Mensagem enviada para %s.") % target_phone,
                "sticky": False,
            },
        }

    def _find_sample_consulta(self):
        """Última consulta que casa com os filtros desta regra.
        Serve para renderizar o corpo com dados reais no teste.
        """
        self.ensure_one()
        dominio = [("company_id", "=", self.company_id.id)]
        if self.tipo_consulta_ids:
            dominio.append(("tipo_consulta_id", "in", self.tipo_consulta_ids.ids))
        if self.profissional_ids:
            dominio.append(("profissional_id", "in", self.profissional_ids.ids))
        if self.tipo_visita:
            dominio.append(("tipo_visita", "=", self.tipo_visita))
        return self.env["gz.clinica.consulta"].search(
            dominio, limit=1, order="data_hora desc",
        )

    def _render_body_with_mock(self):
        """Renderiza o corpo usando placeholders textuais quando não
        há consulta real que case com os filtros.
        """
        self.ensure_one()
        from datetime import timedelta

        import pytz
        # No fuso da filial e não datetime.now(): o servidor roda em UTC
        # e a pré-visualização mostraria a data errada perto da meia-noite
        # — o usuário conferindo o texto às 22h veria "amanhã" já virado.
        agora = pytz.UTC.localize(fields.Datetime.now()).astimezone(
            self.company_id._gz_fuso())
        amanha = agora + timedelta(days=1)
        mock = {
            "paciente": "Paciente Exemplo",
            "primeiro_nome": "Paciente",
            "data": amanha.strftime("%d/%m/%Y"),
            "hora": "14:30",
            "profissional": "Dr. Exemplo",
            "especialidade": "Clínica Geral",
            "consultorio": "Consultório 1",
            "endereco": self.company_id.partner_id.contact_address_inline or "",
            "clinica": self.company_id.name or "",
            "link": self.custom_link or "",
            "link_documento": "https://exemplo.com/documento-teste",
            "link_agenda": gz_texto_link_agenda(self.env, {
                "google": "https://calendar.google.com/calendar/render"
                          "?action=TEMPLATE",
                "ics": "https://exemplo.com/agenda-teste.ics"}),
            "preparo": "Jejum de 12 horas.\nColeta pela manhã.\n"
                       "• Parcial de Urina: primeira urina da manhã",
        }
        return gz_substituir_variaveis(self.body or "", mock)

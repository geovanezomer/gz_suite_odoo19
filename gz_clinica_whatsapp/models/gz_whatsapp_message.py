# -*- coding: utf-8 -*-
# Copyright (C) 2025 GZ Consultoria de Negócios & Investimentos
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Outbox centralizada de mensagens de WhatsApp clínicas.
#
# Cada registro é UMA mensagem a enviar (ou já enviada) para UM
# destinatário de UMA consulta. A constraint
# UNIQUE(rule_id, consulta_id, gz_data_hora_consulta) garante idempotência:
# a mesma regra nunca gera duas mensagens para o mesmo horário da mesma
# consulta — remarcada, o horário novo ganha o seu lembrete (Q15, BUG-05).
#
# Ciclo de vida:
#   queued  → cron pega, avalia janela horária e opt-in → sent / failed / skipped
#   queued  → consulta remarcada/cancelada → cancelled (automático)
#   queued  → (na rotina) sending, gravado ANTES de chamar o provedor → sent / failed / queued
#   sending → esquecida há mais de 10 min (a rotina parou no meio) → failed "confira"
#
# O cron _cron_dispatch é o ÚNICO ponto que chama get_provider().send_text().
# Nenhum outro código neste módulo faz I/O externo.

import logging
import re
from datetime import timedelta

from markupsafe import Markup

from odoo import api, fields, models

from odoo.addons.gz_clinica.models.consulta_confirmacao import (
    ESTADOS_SEM_CONFIRMACAO,
)
from odoo.addons.whatsapp_mkt.models.wl_provider import (
    MOTIVO_RESTRITO,
    is_test_mode,
    get_provider,
    modo_restrito,
    WlProviderError,
)


# Padrões de resposta à pergunta da consulta — o botão interativo (o `id` que o despacho manda) ou
# o texto que o paciente digita. A chave é a situação do selo único (`gz_selecoes.CONFIRMACAO`):
# "Remarcar" e "não posso" querem dizer que o paciente não vem no horário marcado — a vaga pode ser
# reoferecida; quem remarca é a recepção. (Veio de `controllers/webhook.py`: as duas rotas, Evolution
# e Meta, interpretam igual.)
CONFIRM_PATTERNS = {
    "confirmada": [
        "gz_confirm",           # ID do botão interativo
        "1",                    # Fallback texto do Evolution
        "confirmo",
        "confirmar",
        "confirmado",
        "sim",
        "ok",
        "vou",
    ],
    "desmarcou": [
        "gz_reschedule",        # ID do botão interativo
        "2",                    # Fallback texto do Evolution
        "remarcar",
        "reagendar",
        "cancelar",
        "nao",
        "não",
        "não posso",
        "nao posso",
    ],
}


def situacao_da_resposta(botao_id, texto):
    """"confirmada", "desmarcou" ou None. O botão manda; o texto, comparado sem pontuação."""
    bruto = (botao_id or texto or "").strip().lower()
    limpo = re.sub(r"[^\w\s]", "", bruto).strip()
    for situacao, padroes in CONFIRM_PATTERNS.items():
        if bruto in padroes or limpo in padroes:
            return situacao
    return None


# Teto por rodada. O cron roda de hora em hora; o que não couber nesta
# passagem entra na seguinte, porque o domínio continua casando.
GZ_TETO_CRON = 1000

#: Q10 (dono, 11/11/2026): o que já terminou sai da fila depois deste prazo (DB-5).
GZ_RETENCAO_DIAS = 180

#: WPP-3 (pacote 0811p): a mensagem "Enviando" há mais que isto é da rotina que parou no meio do envio
#: (o processo morreu entre a chamada ao provedor e a gravação): vira falha "confira", não sai de novo.
GZ_ENVIANDO_MINUTOS = 10

#: WPP-3: o motivo da falha do envio que PODE ter saído (texto puro: traduz-se no uso)
MOTIVO_TALVEZ_SAIU = ("Pode ter saído: o WhatsApp não confirmou o envio. Confira no celular antes "
                      "de reenviar.")

#: Estados finais — a mensagem não volta a sair por conta própria.
ESTADOS_FINAIS = ("sent", "skipped", "cancelled", "failed", "restrito")

#: BUG-01: a resposta vale para consulta "aguardando" a partir de agora menos isto (a mais
#: antiga da lista era a de ontem, que ninguém mais confirma).
GZ_RESPOSTA_HORAS = 12

_logger = logging.getLogger(__name__)


class GzWhatsappMessage(models.Model):
    _name = "gz.clinica.whatsapp.message"
    _description = "Mensagem WhatsApp Clínica"
    _order = "scheduled_at desc, id desc"
    _check_company_auto = True

    # ── Constraint de idempotência ───────────────────────────────────
    # O horário da consulta entra na chave (BUG-05, Q15): a remarcação edita a consulta no lugar,
    # e a D-1/H-2 já enviada do horário antigo trancava o lembrete do novo.
    _unique_rule_consulta = models.Constraint(
        "UNIQUE(rule_id, consulta_id, gz_data_hora_consulta)",
        "Já existe mensagem desta regra para este horário da consulta.",
    )

    # ── Relacionamentos ──────────────────────────────────────────────
    rule_id = fields.Many2one(
        "gz.clinica.whatsapp.rule",
        string="Regra",
        required=True,
        ondelete="cascade",
        index=True,
    )
    consulta_id = fields.Many2one(
        "gz.clinica.consulta",
        string="Consulta",
        required=True,
        ondelete="cascade",
        index=True,
    )
    partner_id = fields.Many2one(
        "res.partner",
        string="Destinatário",
        index=True,
    )
    company_id = fields.Many2one(
        related="consulta_id.company_id",
        store=True,
    )

    gz_data_hora_consulta = fields.Datetime(
        "Horário da consulta", readonly=True, copy=False,
        help="O horário da consulta a que a mensagem se refere (o de quando entrou na fila). "
             "Remarcada a consulta, o lembrete do horário novo é outra mensagem.")

    # ── Conteúdo ─────────────────────────────────────────────────────
    phone = fields.Char("Telefone", index=True)
    body = fields.Text("Corpo da mensagem")

    # ── Temporização ─────────────────────────────────────────────────
    scheduled_at = fields.Datetime(
        "Agendado para",
        index=True,
        help="Quando a mensagem deve ser enviada (UTC).",
    )
    sent_at = fields.Datetime("Enviado em")

    # ── Estado ───────────────────────────────────────────────────────
    state = fields.Selection(
        [
            ("draft", "Rascunho"),
            ("queued", "Na fila"),
            # WPP-3: a rotina gravou antes de chamar o provedor; o desfecho vem logo em seguida.
            ("sending", "Enviando"),
            ("sent", "Enviado"),
            ("failed", "Falha"),
            ("skipped", "Ignorado"),
            ("cancelled", "Cancelado"),
            # FW1: saiu da fila com o WhatsApp em modo restrito — encerrada; não volta sozinha
            # para a fila (nem pelo recall) ao voltar ao Normal.
            ("restrito", "Não enviado (modo restrito)"),
        ],
        string="Estado",
        default="queued",
        required=True,
        index=True,
    )
    skip_reason = fields.Char("Motivo do skip")
    manual = fields.Boolean(
        "Envio manual", readonly=True, copy=False,
        help="Alguém da equipe pediu este envio (o \"Enviar\" da recepção). No modo restrito do "
             "WhatsApp só o envio manual sai; o automático (lembretes, recall, regras) fica como "
             "\"Não enviado (modo restrito)\".")
    error = fields.Text("Erro")
    provider_message_id = fields.Char("ID do provedor")
    retry_count = fields.Integer("Tentativas", default=0)

    # ── Campos computados para a view ────────────────────────────────
    paciente_nome = fields.Char(
        related="consulta_id.paciente_id.name",
        string="Paciente",
        store=True,
    )
    # "Nome da regra" e não "Regra": o rule_id acima já é "Regra", e o
    # par com o mesmo rótulo aparecia duas vezes em filtro e exportação.
    rule_name = fields.Char(
        related="rule_id.name",
        string="Nome da regra",
        store=True,
    )

    @api.model_create_multi
    def create(self, vals_list):
        """O horário da consulta vem dela, se quem cria não disse (todo caminho que enfileira)."""
        Consulta = self.env["gz.clinica.consulta"]
        for vals in vals_list:
            if not vals.get("gz_data_hora_consulta") and vals.get("consulta_id"):
                vals["gz_data_hora_consulta"] = Consulta.browse(vals["consulta_id"]).data_hora
        return super().create(vals_list)

    # ────────────────────────────────────────────────────────────────
    # Enqueue — materializa uma mensagem a partir de regra + consulta
    # ────────────────────────────────────────────────────────────────
    @api.model
    def _enqueue_for_consulta(self, consulta, rules=None):
        """Avalia todas as regras ativas (ou as fornecidas) e cria
        registros 'queued' para as que correspondem. Idempotente:
        a constraint UNIQUE impede duplicatas.

        Chamado por:
        - consulta.create() — regras de evento 'agendada'
        - consulta.write()  — regras de evento para o novo estado
        - cron _cron_enqueue — regras agendadas (D-1, H-2 etc.)

        Regra de ROTINA (`trigger_mode='cron'`) nunca entra por aqui, nem
        se vier na lista: quem a enfileira é a rotina dela (o recall).
        Upgrade clínico T6 (A3): o recall era evento "finalizada" e saía
        minutos depois da consulta, dizendo "faz tempo que não nos vemos".
        """
        ICP = self.env["ir.config_parameter"].sudo()
        enabled = ICP.get_param("gz_clinica_wa.enabled", "False")
        if enabled.lower() not in ("true", "1"):
            return self.browse()

        if rules is None:
            rules = self.env["gz.clinica.whatsapp.rule"].search([
                ("active", "=", True),
                ("trigger_mode", "!=", "cron"),
            ])
        rules = rules.filtered(lambda r: r.trigger_mode != "cron")

        created = self.browse()
        agora = fields.Datetime.now()
        for rule in rules:
            matches, reason = rule._matches_consulta(consulta)
            if not matches:
                continue

            scheduled = self._compute_scheduled_at(rule, consulta)
            if self._gz_tarde_para_enfileirar(rule, consulta, scheduled, agora):
                continue

            phone = rule._resolve_phone(consulta)
            if not phone:
                continue

            body = rule._render_body(consulta)

            vals = {
                "rule_id": rule.id,
                "consulta_id": consulta.id,
                "partner_id": consulta.paciente_id.id,
                "phone": phone,
                "body": body,
                "scheduled_at": scheduled,
                "gz_data_hora_consulta": consulta.data_hora,
                "state": "queued",
            }
            # A regra já pode ter gerado mensagem para esta consulta em
            # ciclo anterior. A agendada (D-1, H-2) é uma por HORÁRIO da
            # consulta: quem remarcou recebe o lembrete do horário novo
            # (BUG-05, Q15); a de evento, uma por consulta, como sempre.
            dominio = [
                ("rule_id", "=", rule.id),
                ("consulta_id", "=", consulta.id),
            ]
            if rule.trigger_mode == "agendado":
                dominio.append(("gz_data_hora_consulta", "=", consulta.data_hora))
            existing = self.search(dominio, limit=1)
            if existing:
                _logger.debug(
                    "Mensagem já existe: regra %s, consulta %s",
                    rule.id, consulta.id,
                )
                continue
            created |= self.create(vals)

        return created

    @api.model
    def _compute_scheduled_at(self, rule, consulta):
        """Calcula o datetime de envio da mensagem."""
        if rule.trigger_mode != "agendado":
            # Evento (e rotina): enviar já — a janela de envio, conferida
            # no despacho, segura o que cair fora do horário.
            return fields.Datetime.now()

        # Agendado: offset a partir do campo âncora
        anchor_value = getattr(consulta, rule.anchor_field, None)
        if not anchor_value:
            return fields.Datetime.now()

        if rule.offset_unit == "hours":
            delta = timedelta(hours=rule.offset_value)
        else:
            delta = timedelta(days=rule.offset_value)

        return anchor_value + delta

    @staticmethod
    def _gz_lembrete_antes(regra):
        """A regra é um lembrete ANTES da consulta (D-1, H-2): agendada, a partir da data/hora da
        consulta, com prazo negativo."""
        return (regra.trigger_mode == "agendado" and regra.anchor_field == "data_hora"
                and regra.offset_value < 0)

    @api.model
    def _gz_tarde_para_enfileirar(self, regra, consulta, scheduled, agora):
        """BUG-02: o lembrete antes da consulta que já passou da METADE do prazo não nasce — a
        consulta das 16h marcada às 10h do mesmo dia não ganha a D-1 (que diria "amanhã"); a de
        amanhã às 9h marcada hoje às 10h ganha."""
        if not self._gz_lembrete_antes(regra) or not scheduled or not consulta.data_hora:
            return False
        metade = (consulta.data_hora - scheduled) / 2
        return agora > scheduled + metade

    def _gz_lembrete_fora_de_hora(self, agora):
        """O motivo para NÃO mandar o lembrete antes da consulta porque a hora dele passou, ou ""
        (BUG-02, avaliação de 11/11/2026).

        * a consulta não está mais agendada (check-in, atendimento, finalizada) — perguntar
          "confirma?" a quem está na sala, ou lembrar a quem já foi atendido;
        * a consulta já começou (a H-2 das 6h que esperou a janela das 8h);
        * régua em DIAS: o dia da consulta (no fuso da filial) não é mais o do texto — a D-1
          ("amanhã") que esperou a janela e chegaria no próprio dia.

        Vale para a régua do paciente e a do profissional: lembrete de consulta passada é errado
        para os dois. Regras de evento e as de depois da consulta não passam por aqui."""
        self.ensure_one()
        regra, consulta = self.rule_id, self.consulta_id
        if not self._gz_lembrete_antes(regra):
            return ""
        if consulta.estado != "agendada":
            return self.env._("A consulta não está mais agendada")
        if not consulta.data_hora or agora >= consulta.data_hora:
            return self.env._("A consulta já passou")
        if regra.offset_unit == "days":
            dias = (consulta._gz_local(consulta.data_hora).date()
                    - consulta._gz_local(agora).date()).days
            if dias != -regra.offset_value:
                return self.env._("A consulta não é mais daqui a %s dia(s)", -regra.offset_value)
        return ""

    def _gz_ja_respondeu(self):
        """O motivo para NÃO mandar esta mensagem porque o paciente já respondeu, ou "" (A1).

        * régua agendada ao paciente + "Avisou que não vem" → "Paciente avisou que não vem";
        * régua que PERGUNTA (com botões) + "Confirmada" → "Presença já confirmada"."""
        self.ensure_one()
        regra, consulta = self.rule_id, self.consulta_id
        if regra.trigger_mode != "agendado" or regra.recipient_type != "paciente":
            return ""
        if consulta.gz_confirmada == "desmarcou":
            return "Paciente avisou que não vem"
        if regra.use_buttons and consulta.gz_confirmada == "confirmada":
            return "Presença já confirmada"
        return ""

    # ────────────────────────────────────────────────────────────────
    # Cancelamento em cascata
    # ────────────────────────────────────────────────────────────────
    def _cancel_queued_for_consulta(self, consulta):
        """Cancela todas as mensagens queued desta consulta.
        Chamado quando a consulta é cancelada, falta ou remarcada."""
        pending = self.search([
            ("consulta_id", "=", consulta.id),
            ("state", "=", "queued"),
        ])
        if pending:
            pending.write({"state": "cancelled", "skip_reason": "Consulta alterada/cancelada"})
            _logger.info(
                "Canceladas %d mensagens queued para consulta %s",
                len(pending), consulta.name,
            )

    # ────────────────────────────────────────────────────────────────
    # Cron: enqueue de regras agendadas
    # ────────────────────────────────────────────────────────────────
    @api.model
    def _cron_enqueue(self):
        """Varre consultas futuras (janela de 7 dias) e materializa
        mensagens para regras de modo 'agendado'. Idempotente."""
        ICP = self.env["ir.config_parameter"].sudo()
        enabled = ICP.get_param("gz_clinica_wa.enabled", "False")
        if enabled.lower() not in ("true", "1"):
            return

        # Regras são CONFIGURAÇÃO — dezenas, não milhares. O teto aqui é
        # generoso de propósito: existe para que a regra do
        # `test_padroes` não precise de exceção, não porque o volume
        # preocupe. O teto que importa é o das consultas, logo abaixo.
        rules = self.env["gz.clinica.whatsapp.rule"].search([
            ("active", "=", True),
            ("trigger_mode", "=", "agendado"),
        ], limit=GZ_TETO_CRON)
        if not rules:
            return

        now = fields.Datetime.now()
        horizon = now + timedelta(days=7)

        # TETO por rodada, ordenado pela consulta mais PRÓXIMA.
        #
        # A janela de 8 dias limita naturalmente o conjunto, mas numa
        # clínica com várias unidades ela pode passar de mil consultas —
        # e o laço abaixo materializa mensagem por consulta e por regra.
        #
        # Ordem por `data_hora`: com teto, o que precisa sair primeiro é
        # a confirmação da consulta de amanhã, não a da semana que vem.
        # Sem ordem explícita, o corte pegaria por id.
        consultas = self.env["gz.clinica.consulta"].search([
            ("estado", "not in", ("cancelada", "falta")),
            ("data_hora", ">=", now - timedelta(days=1)),
            ("data_hora", "<=", horizon),
        ], order="data_hora asc, id asc", limit=GZ_TETO_CRON)

        # savepoint por consulta: materializar a mensagem de uma
        # consulta pode falhar por template mal formado, e isso não pode
        # impedir as demais consultas da janela de 7 dias de serem
        # enfileiradas. O método é idempotente, então a consulta que
        # falhou é retentada na próxima passagem do cron.
        for consulta in consultas:
            try:
                with self.env.cr.savepoint():
                    self._enqueue_for_consulta(consulta, rules=rules)
            except Exception as exc:  # noqa: BLE001
                _logger.warning(
                    "GZ clínica WA: falha ao enfileirar a consulta %s: %s",
                    consulta.name or consulta.id, exc)

    # ────────────────────────────────────────────────────────────────
    # Cron: dispatch — o único ponto que faz I/O externo
    # ────────────────────────────────────────────────────────────────
    @api.model
    def _cron_dispatch(self):
        """Despacha mensagens queued respeitando janela horária,
        opt-in, throttle e test mode.

        POR QUE ESTA FILA NÃO USA `send_text_safe` (07/09/2026):
        o helper do Whats MKT é para envio AVULSO — reserva 1 no teto
        por chamada. Aqui há fila própria, e a reserva é EM LOTE
        (`consume_budget(batch_size)`): um advisory lock para o ciclo
        inteiro em vez de N. Além disso esta fila tem retry por
        mensagem com contador persistido, savepoint por envio,
        janela horária por regra, opt-in duplo (lembrete e clínico) e
        botões interativos — nada disso cabe no helper genérico.
        O que ERA duplicado e estava errado foi cedido ao MKT:
        `wl.consent.is_blocked()` e `is_test_mode()`.
        Regra da casa: fila própria → consume_budget em lote;
        envio avulso → send_text_safe.
        """
        # WPP-3 (pacote 0811p): a mensagem que ficou "Enviando" (a rotina parou entre a chamada ao
        # provedor e a gravação) PODE ter saído — vira falha "confira", nunca sai de novo sozinha.
        self._gz_encerrar_envios_interrompidos()

        ICP = self.env["ir.config_parameter"].sudo()
        enabled = ICP.get_param("gz_clinica_wa.enabled", "False")
        if enabled.lower() not in ("true", "1"):
            return

        # FW1 — modo restrito do WhatsApp: o automático vencido (lembretes, recall, regras) sai
        # da fila como "Não enviado (modo restrito)", sem chegar ao provedor e sem gastar o teto;
        # só o envio manual (o "Enviar" da recepção) segue. Encerrado de vez: voltar ao Normal
        # não solta o acumulado.
        restrito = modo_restrito(self.env)
        if restrito:
            retidas = self.search([
                ("state", "=", "queued"),
                ("scheduled_at", "<=", fields.Datetime.now()),
                ("manual", "=", False),
            ])
            if retidas:
                retidas.write({"state": "restrito", "skip_reason": MOTIVO_RESTRITO})
                _logger.info("gz_clinica_whatsapp: %d mensagem(ns) automática(s) não "
                             "enviada(s) — WhatsApp em modo restrito.", len(retidas))

        # Modo teste: leitura única do sistema (wl.test_mode, com
        # fallback ao gz_clinica_wa.test_mode legado). O prefixo rico
        # de teste desta fila (paciente + regra) continua abaixo — o
        # helper genérico não teria esse contexto.
        is_test = is_test_mode(self.env)
        # Telefone de teste vem do Whats MKT (wl.test_phone), não mais
        # duplicado aqui — um único ponto de configuração no sistema.
        test_phone = ICP.get_param("wl.test_phone", "") or ""

        # Batch e delay agora vêm do Whats MKT (wl.batch_size,
        # wl.send_delay_seconds). Motivo: a proteção contra bloqueio
        # do número é sistêmica — não faz sentido cada módulo-cliente
        # ter seu próprio delay. Se o operador ajusta lá para 5s, todo
        # envio do sistema respeita.
        batch_size = int(ICP.get_param("wl.batch_size", "20"))
        # Mesmos padrões da tela do Whats MKT (20 / 3 s): antes a clínica
        # assumia 8 s e as campanhas 50 por lote, se o parâmetro faltasse.
        delay_seconds = int(ICP.get_param("wl.send_delay_seconds", "3"))

        # Reserva orçamento no rate limiter GLOBAL — se o Whats MKT já
        # disparou muito na hora corrida, adiamos os lembretes clínicos
        # para o próximo ciclo em vez de estourar o teto e derrubar o
        # número.
        #
        # `consume_budget` e não `remaining_budget`: a consulta é um
        # check-then-act, e este cron roda a cada 10 minutos em paralelo
        # com os do Whats MKT (5 min) — dois workers liam o mesmo saldo e
        # ambos enviavam. A reserva é atômica entre processos.
        #
        # Reservar ANTES de enviar significa que uma falha do provider
        # deixa o teto consumido a mais. É o lado certo de errar: a
        # consequência de estourar é o bloqueio do número, a de reservar
        # demais é adiar dez lembretes. O que não sair é devolvido no
        # fim do laço.
        RateLimiter = self.env["wl.rate.limiter"]
        reservadas = RateLimiter.consume_budget(
            batch_size, source="gz_clinica_whatsapp", esperar=False)
        if reservadas is None:
            # Outro lote (uma campanha do Whats MKT) enviando agora: fica
            # para o próximo ciclo, sem esperar e sem estourar o tempo.
            return "ocupado"
        if reservadas == 0:
            _logger.info(
                "gz_clinica_whatsapp: teto de %s msg/h atingido — "
                "adiando envio de lembretes",
                RateLimiter.max_per_hour(),
            )
            return
        batch_size = reservadas
        enviadas_de_fato = 0

        now = fields.Datetime.now()

        # Busca mensagens pendentes
        dominio = [("state", "=", "queued"), ("scheduled_at", "<=", now)]
        if restrito:
            dominio.append(("manual", "=", True))
        pending = self.search(dominio, limit=batch_size, order="scheduled_at asc")

        if not pending:
            # Nada a enviar: a reserva inteira volta ao teto.
            RateLimiter.release_budget(reservadas, source="gz_clinica_whatsapp")
            return

        # No modo restrito só os manuais estão em `pending`: o provedor recebe a marca.
        provider = get_provider(self.env, liberado=restrito)
        sent_count = 0
        # BUG-04 (11/11/2026): dentro da rotina, grava a cada mensagem. A reserva do lote já está
        # no `wl.send.log`; o commit solta a trava do teto (o código pedido no balcão não espera o
        # lote inteiro) e a linha da consulta (o check-in não espera), e o que saiu não volta para
        # a fila se a rotina for interrompida (reenvio no ciclo seguinte). Fora da rotina (o
        # "Rodar agora" das configurações, os testes) fica tudo numa transação, como antes.
        na_rotina = bool(self.env.context.get("cron_id"))

        for msg in pending:
            # savepoint dentro do try: envio faz I/O externo e grava
            # status. O try já cobria erro do provedor; o savepoint cobre
            # erro de banco, que sem ele aborta o cursor e faz TODAS as
            # mensagens seguintes da fila falharem em cascata.
            #
            # WPP-3 (pacote 0811p): dois savepoints — as conferências e o envio. Entre eles, na
            # rotina, a marca "Enviando" é gravada (commit) ANTES de chamar o provedor.
            chamou_provedor = False
            try:
                with self.env.cr.savepoint():
                    # ── Janela horária (hora LOCAL da filial) ────────────
                    # A ajuda da regra sempre disse "hora local", e aqui
                    # se comparava com a hora UTC: a régua "8h–20h" mandava
                    # das 5h às 17h em Brasília (upgrade clínico T6, A5).
                    # O fuso é o da filial da CONSULTA (`_gz_fuso`): são
                    # cinco filiais, e o servidor e quem roda a rotina não
                    # têm fuso que valha para elas.
                    rule = msg.rule_id
                    consulta = msg.consulta_id
                    local = consulta._gz_local(now)
                    current_hour = local.hour + local.minute / 60.0
                    if not (rule.send_window_start <= current_hour < rule.send_window_end):
                        # Fora da janela — não pula, só não processa agora.
                        # O próximo ciclo do cron tenta novamente.
                        continue

                    # ── Verifica se consulta ainda é válida ──────────────
                    if consulta.estado in ("cancelada", "falta"):
                        msg.write({
                            "state": "cancelled",
                            "skip_reason": f"Consulta em estado '{consulta.estado}'",
                        })
                        continue

                    # ── BUG-02 (11/11/2026): a hora do lembrete passou ────
                    motivo = msg._gz_lembrete_fora_de_hora(now)
                    if motivo:
                        msg.write({"state": "skipped", "skip_reason": motivo})
                        continue

                    # ── A1 (11/11/2026): quem já respondeu ───────────────
                    # Quem avisou que não vem não recebe lembrete nem pergunta da consulta; quem
                    # já confirmou (portal, telefone, véspera) não recebe outra PERGUNTA (régua com
                    # botões) — o lembrete simples a quem confirmou continua. Só a régua agendada
                    # ao paciente: a do profissional e as de evento (cancelada, falta) seguem.
                    motivo = msg._gz_ja_respondeu()
                    if motivo:
                        msg.write({"state": "skipped", "skip_reason": motivo})
                        continue

                    # ── Opt-in ───────────────────────────────────────────
                    partner = msg.partner_id or consulta.paciente_id
                    # Obra 0811 (BUG-08): o paciente que não recebe mensagens (falecimento
                    # informado) não recebe nada — a régua do profissional segue.
                    if rule.recipient_type == "paciente" and not partner._gz_recebe_mensagens():
                        msg.write({
                            "state": "skipped",
                            "skip_reason": "Paciente com as mensagens suspensas",
                        })
                        continue
                    if rule.requires_opt_in and not partner.gz_wa_opt_in:
                        msg.write({
                            "state": "skipped",
                            "skip_reason": "Paciente sem opt-in de lembrete",
                        })
                        continue

                    if rule.is_clinical_content and not partner.gz_wa_clinical_opt_in:
                        msg.write({
                            "state": "skipped",
                            "skip_reason": "Paciente sem opt-in clínico",
                        })
                        continue

                    # ── Opt-out global do Whats MKT ──────────────────────
                    # 07/09/2026: aqui comparava com "opt_out" e o
                    # valor gravado é "opted_out" — a checagem NUNCA
                    # disparava e paciente com opt-out recebia
                    # lembrete. Agora pergunta ao dono do dado
                    # (`is_blocked`), que conhece a própria grafia.
                    if self.env["wl.consent"].is_blocked(msg.phone):
                        msg.write({
                            "state": "skipped",
                            "skip_reason": "Opt-out global no Whats MKT",
                        })
                        continue

                    # ── Envio ────────────────────────────────────────────
                    target_phone = test_phone if is_test else msg.phone
                    if not target_phone:
                        msg.write({
                            "state": "skipped",
                            "skip_reason": "Sem telefone de destino",
                        })
                        continue

                    body = msg.body or ""
                    if is_test:
                        body = (
                            f"[TESTE — destino real: {msg.phone}]\n"
                            f"[Paciente: {consulta.paciente_id.name}]\n"
                            f"[Regra: {rule.name}]\n"
                            f"---\n{body}"
                        )

                # ── WPP-3: "Enviando" gravado antes de chamar o provedor (só na rotina) ──
                # Se o processo morrer entre a chamada e a gravação do "Enviado", a mensagem não
                # fica "Na fila" para sair de novo no próximo ciclo: fica "Enviando", e o próximo
                # ciclo a encerra como falha "confira" (`_gz_encerrar_envios_interrompidos`).
                if na_rotina:
                    msg.write({"state": "sending"})
                    self.env["ir.cron"]._commit_progress(0)

                with self.env.cr.savepoint():
                    chamou_provedor = True
                    # ── Envio com ou sem botões interativos ──────────
                    if rule.use_buttons:
                        buttons = [
                            {"id": "gz_confirm", "title": (rule.button_confirm_label or "✅ Confirmo")[:20]},
                            {"id": "gz_reschedule", "title": (rule.button_reschedule_label or "📅 Remarcar")[:20]},
                        ]
                        result = provider.send_interactive_buttons(
                            target_phone, body, buttons,
                        )
                        # Pedido de confirmação enviado: o selo único fica
                        # "aguardando resposta" — o webhook procura por ele
                        # quando o paciente responde. Só se ninguém
                        # respondeu ainda: quem já confirmou (telefone,
                        # portal) não volta a "aguardando".
                        if (not consulta.gz_confirmada
                                and consulta.estado not in ESTADOS_SEM_CONFIRMACAO):
                            consulta.gz_marcar_confirmacao(
                                "aguardando", "whatsapp")
                    else:
                        result = provider.send_text(target_phone, body)
                    provider_msg_id = ""
                    if isinstance(result, dict):
                        provider_msg_id = result.get("provider_message_id", "")

                    msg.write({
                        "state": "sent",
                        "sent_at": fields.Datetime.now(),
                        "provider_message_id": provider_msg_id,
                        "error": False,
                    })

                    # A reserva já foi feita antes do laço, em
                    # `consume_budget` — registrar aqui contaria duas
                    # vezes. Só levamos a conta do que saiu de fato,
                    # para devolver a diferença ao teto no fim.
                    if not is_test:
                        enviadas_de_fato += 1

                    # Log no chatter da consulta. `Markup(...) % x`
                    # escapa o nome da regra (texto de configuração) e
                    # preserva a marcação nossa.
                    consulta.message_post(
                        body=Markup("📱 <b>WhatsApp enviado</b> (regra: %s)%s") % (
                            rule.name,
                            Markup("<br/>⚠️ MODO TESTE") if is_test else "",
                        ),
                        message_type="comment",
                        subtype_xmlid="mail.mt_note",
                    )

                    sent_count += 1

            except (WlProviderError, Exception) as exc:
                msg.retry_count += 1
                # max_retries também vem do Whats MKT (wl.max_retries).
                # Antes era hardcoded 3 aqui e 2 lá — inconsistente.
                max_retries = int(ICP.get_param("wl.max_retries", 2))
                if self._gz_pode_ter_saido(exc, chamou_provedor):
                    # WPP-3 = FIX-9 (pacote 0811p): tempo de leitura esgotado, conexão caída no
                    # meio, 5xx, ou erro depois de o provedor aceitar — a mensagem pode ter saído.
                    # Antes contava como tentativa e voltava à fila: D-1 ou "Confirma?" em dobro.
                    msg.write({
                        "state": "failed",
                        "error": "%s\n%s" % (MOTIVO_TALVEZ_SAIU, str(exc)[:400]),
                    })
                    _logger.warning(
                        "gz_clinica_whatsapp: msg %s pode ter saído (%s) — falha, sem reenvio.",
                        msg.id, exc)
                elif msg.retry_count >= max_retries:
                    msg.write({
                        "state": "failed",
                        "error": str(exc)[:500],
                    })
                    _logger.exception(
                        "gz_clinica_whatsapp: falha definitiva msg %s (consulta %s)",
                        msg.id, msg.consulta_id.name,
                    )
                else:
                    msg.write({
                        # WPP-3: volta à fila (na rotina ela estava "Enviando"): nada saiu.
                        "state": "queued",
                        "error": f"Tentativa {msg.retry_count}/{max_retries}: {str(exc)[:300]}",
                    })
                    _logger.warning(
                        "gz_clinica_whatsapp: retry %d/%d msg %s — %s",
                        msg.retry_count, max_retries, msg.id, exc,
                    )
            finally:
                # `finally`: também nos `continue` (pulada, fora da janela).
                if na_rotina:
                    self.env["ir.cron"]._commit_progress(1)
            # Throttle: pausa entre envios para não ser banido — depois do commit, sem segurar a
            # trava nem a linha da consulta.
            if msg.state == "sent" and delay_seconds > 0 and sent_count < len(pending):
                import time
                time.sleep(delay_seconds)

        # Devolve o que foi reservado e não saiu — falha do provider,
        # retry, modo teste. Sem isto, um ciclo com muitas falhas comeria
        # o teto de mensagens que nunca chegaram a ninguém, e o próximo
        # ciclo adiaria envio legítimo por causa disso.
        nao_usadas = reservadas - enviadas_de_fato
        if nao_usadas > 0:
            RateLimiter.release_budget(
                nao_usadas, source="gz_clinica_whatsapp")

        _logger.info(
            "gz_clinica_whatsapp: dispatch concluído — %d enviadas de %d "
            "pendentes (%d reservadas, %d devolvidas ao teto)",
            sent_count, len(pending), reservadas, max(nao_usadas, 0),
        )

    @staticmethod
    def _gz_pode_ter_saido(exc, chamou_provedor):
        """WPP-3: o envio que falhou PODE ter saído? O provedor diz (`WlProviderError.uncertain`:
        tempo de leitura esgotado, conexão caída no meio, 5xx); fora dele, qualquer erro que não
        seja do provedor depois de chamá-lo (a resposta veio estranha, a gravação do "Enviado"
        falhou) também — o provedor pode ter aceitado. O erro do provedor sem `uncertain` (conexão
        recusada, DNS, 4xx, modo restrito, sem configuração) prova que nada saiu: repete."""
        if getattr(exc, "uncertain", False):
            return True
        return chamou_provedor and not isinstance(exc, WlProviderError)

    @api.model
    def _gz_encerrar_envios_interrompidos(self):
        """WPP-3: "Enviando" há mais de `GZ_ENVIANDO_MINUTOS` = a rotina parou no meio (o processo
        morreu entre a chamada ao provedor e a gravação). Pode ter saído: falha "confira", sem
        reenvio. A recepção confere no celular e, se preciso, manda de novo pelo "Enviar"."""
        corte = fields.Datetime.now() - timedelta(minutes=GZ_ENVIANDO_MINUTOS)
        presas = self.search([("state", "=", "sending"), ("write_date", "<", corte)])
        if presas:
            presas.write({
                "state": "failed",
                "error": "%s\n(A rotina parou no meio do envio.)" % MOTIVO_TALVEZ_SAIU,
            })
            _logger.warning("gz_clinica_whatsapp: %d mensagem(ns) presa(s) em \"Enviando\" — "
                            "falha, sem reenvio (podem ter saído).", len(presas))
        return len(presas)

    # ────────────────────────────────────────────────────────────────
    # Cron: limpeza da fila (DB-5, decisão Q10)
    # ────────────────────────────────────────────────────────────────
    @api.model
    def _cron_limpar_fila(self, limite=GZ_TETO_CRON):
        """Apaga da fila o que já terminou (enviada, pulada, cancelada, falhou, não enviada no modo
        restrito) há mais de `GZ_RETENCAO_DIAS` dias, no máximo `limite` por rodada (o resto sai
        na próxima). A mensagem guarda o telefone e o texto (nome, data, local da consulta):
        minimização (LGPD) e backup menor. A consulta mantém o "WhatsApp enviado" no histórico.

        O recall (régua de ROTINA) não é apagado: a mensagem dele é a trava de "não repetir" do
        `_cron_recall_planos` (um recall por última consulta). Dele sai só o texto e o telefone."""
        corte = fields.Datetime.now() - timedelta(days=GZ_RETENCAO_DIAS)
        base = [("state", "in", ESTADOS_FINAIS), ("scheduled_at", "<", corte)]
        velhas = self.sudo().with_context(active_test=False).search(
            base + [("rule_id.trigger_mode", "!=", "cron")], limit=limite, order="id")
        apagadas = len(velhas)
        velhas.unlink()
        trancas = self.sudo().with_context(active_test=False).search(
            base + [("rule_id.trigger_mode", "=", "cron"), "|", ("body", "!=", False),
                    ("phone", "!=", False)], limit=limite, order="id")
        trancas.write({"body": False, "phone": False})
        if apagadas or trancas:
            _logger.info("gz_clinica_whatsapp: limpeza da fila — %d apagada(s), %d recall(s) sem "
                         "o texto (mais de %d dias).", apagadas, len(trancas), GZ_RETENCAO_DIAS)
        return apagadas

    # ────────────────────────────────────────────────────────────────
    # Resposta do paciente (BUG-01) — as duas rotas chamam isto
    # ────────────────────────────────────────────────────────────────
    @api.model
    def _gz_processar_resposta(self, telefone, texto, botao_id):
        """A resposta do paciente à pergunta da consulta ("Confirmo"/"Remarcar", o botão ou o
        texto). True se foi uma resposta e gravou na consulta; False se não era (o chamador segue
        com o tratamento padrão: opt-out, CRM...).

        Quem respondeu: os donos do celular pelo NÚCLEO (`res.partner._gz_donos_do_celular`, a
        `chave_celular` da suíte — com ou sem o 55 e o nono dígito, como quer que esteja gravado).
        Antes comparava os dígitos do remetente por igualdade com o texto gravado
        (`+55 48 99999-8888`) e nunca casava (BUG-01). Qual consulta: a "aguardando resposta" mais
        próxima, das últimas `GZ_RESPOSTA_HORAS` horas para a frente (a de ontem ninguém mais
        confirma). Webhook do Evolution e da Meta: `controllers/webhook.py`."""
        normalizado = self.env["wl.lead"].normalize_phone(telefone)
        if not normalizado:
            return False
        situacao = situacao_da_resposta(botao_id, texto)
        if not situacao:
            return False
        donos = self.env["res.partner"].sudo()._gz_donos_do_celular(telefone)
        if not donos:
            return False
        consulta = self.env["gz.clinica.consulta"].sudo().search([
            ("gz_confirmada", "=", "aguardando"),
            ("estado", "not in", ESTADOS_SEM_CONFIRMACAO),
            ("paciente_id", "in", donos.ids),
            ("data_hora", ">=", fields.Datetime.now() - timedelta(hours=GZ_RESPOSTA_HORAS)),
        ], order="data_hora asc, id asc", limit=1)
        if not consulta:
            return False

        consulta.gz_marcar_confirmacao(situacao, "whatsapp")
        if situacao == "confirmada":
            texto_nota = self.env._("✅ <b>Confirmação via WhatsApp:</b> Confirmada")
        else:
            texto_nota = self.env._(
                "📅 <b>Confirmação via WhatsApp:</b> Precisa remarcar — a "
                "vaga pode ser reoferecida")
        # `Markup(...) % x`: o telefone entra escapado; a marcação é nossa.
        consulta.message_post(
            body=Markup("%s<br/>%s") % (
                Markup(texto_nota), self.env._("Telefone: %s", normalizado)),
            message_type="comment",
            subtype_xmlid="mail.mt_note",
        )
        _logger.info("gz_clinica_whatsapp: confirmação recebida — consulta %s → %s (final %s)",
                     consulta.name, situacao, normalizado[-4:])
        return True

    # ────────────────────────────────────────────────────────────────
    # Cron: recall de planos de tratamento parados
    # ────────────────────────────────────────────────────────────────
    @api.model
    def _cron_recall_planos(self, limite=1000):
        """Identifica planos de tratamento aprovados ou em execução
        cuja última consulta do paciente foi há mais de N dias,
        e enfileira uma mensagem de recall.

        O intervalo é configurável via ir.config_parameter
        gz_clinica_wa.recall_dias (default 30).

        A regra é `rule_recall_tratamento`, achada pelo XMLID e só se
        estiver ativa (upgrade clínico T6, A3). Antes era a primeira regra
        com "recall" no NOME: renomear a régua desligava o recall, e
        qualquer régua com a palavra no nome passava a fazer o papel dela.
        A regra é de ROTINA (`trigger_mode='cron'`): a mudança de estado da
        consulta não a usa — só esta rotina."""
        ICP = self.env["ir.config_parameter"].sudo()
        enabled = ICP.get_param("gz_clinica_wa.enabled", "False")
        if enabled.lower() not in ("true", "1"):
            return

        recall_rule = self.env.ref(
            "gz_clinica_whatsapp.rule_recall_tratamento",
            raise_if_not_found=False)
        if not recall_rule or not recall_rule.active:
            _logger.info(
                "gz_clinica_whatsapp: cron recall — a regra de recall do "
                "plano de tratamento está desligada ou foi apagada"
            )
            return

        recall_dias = int(ICP.get_param("gz_clinica_wa.recall_dias", "30"))
        cutoff = fields.Datetime.now() - timedelta(days=recall_dias)

        # Planos aprovados ou em execução com paciente com opt-in
        # Teto por rodada: planos de tratamento crescem com o uso.
        #
        # O `_cron_enqueue` acima não precisa de teto porque já tem
        # JANELA DE TEMPO — busca só o horizonte à frente. Aqui não há
        # janela: todo plano ativo entra, e a lista só cresce.
        PlanoTrat = self.env["gz.clinica.plano.tratamento"]
        planos = PlanoTrat.search([
            ("estado", "in", ("aprovado", "em_execucao")),
            ("paciente_id.gz_wa_opt_in", "=", True),
        ], limit=limite)

        if not planos:
            return

        enqueued = 0
        # savepoint por plano: gerar o recall de um plano pode falhar
        # por template ou por paciente sem telefone válido. Sem
        # isolamento, um plano impede o recall de todos os outros — e
        # recall que não sai é receita que não volta.
        for plano in planos:
            try:
                with self.env.cr.savepoint():
                    # Verificar última consulta do paciente
                    ultima_consulta = self.env["gz.clinica.consulta"].search([
                        ("paciente_id", "=", plano.paciente_id.id),
                        ("estado", "=", "finalizada"),
                    ], limit=1, order="data_hora desc")

                    if not ultima_consulta:
                        continue

                    # Se a última consulta foi antes do cutoff, é candidato a recall
                    if not (ultima_consulta.data_hora
                            and ultima_consulta.data_hora < cutoff):
                        continue
                    # Um recall por última consulta (UNIQUE regra ×
                    # consulta). O que já SAIU não se repete; o que nunca
                    # saiu (pulado, cancelado, falhou — inclusive o que o
                    # defeito antigo criava ao finalizar a consulta) volta
                    # para a fila com o texto atual, senão trancaria o
                    # recall daquela consulta para sempre.
                    existing = self.search([
                        ("rule_id", "=", recall_rule.id),
                        ("consulta_id", "=", ultima_consulta.id),
                    ], limit=1)
                    # FW1: o recall retido no modo restrito também não volta (o acumulado nunca
                    # sai de uma vez ao voltar ao Normal).
                    if existing and existing.state in ("sent", "queued", "draft", "restrito"):
                        continue
                    phone = recall_rule._resolve_phone(ultima_consulta)
                    if not phone:
                        continue
                    vals = {
                        "partner_id": plano.paciente_id.id,
                        "phone": phone,
                        "body": recall_rule._render_body(ultima_consulta),
                        "scheduled_at": fields.Datetime.now(),
                        "state": "queued",
                    }
                    if existing:
                        existing.write(dict(
                            vals, skip_reason=False, error=False,
                            retry_count=0))
                    else:
                        self.create(dict(
                            vals, rule_id=recall_rule.id,
                            consulta_id=ultima_consulta.id))
                    enqueued += 1

            except Exception as exc:  # noqa: BLE001
                _logger.warning(
                    "GZ clínica WA: falha no recall do plano %s: %s",
                    plano.id, exc)
        if enqueued:
            _logger.info(
                "gz_clinica_whatsapp: recall — %d mensagens enfileiradas",
                enqueued,
            )

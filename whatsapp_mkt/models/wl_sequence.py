# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Sequência de mensagens (drip campaign): inscreve leads que atendem um
# critério e envia uma série de mensagens automaticamente, com intervalo
# configurável entre cada passo — o mesmo princípio de "automação" que
# plataformas como ActiveCampaign/Mailchimp oferecem para email.

import logging
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools.safe_eval import safe_eval


# Teto por rodada dos crons deste arquivo. `search` sem `limit` num cron
# carrega a tabela inteira: numa base com anos de histórico isso estoura
# de madrugada, e o sintoma é o cron parar — não um erro visível.
# O que sobra entra na rodada seguinte, porque o domínio continua
# casando com ele.
GZ_TETO_CRON = 200

_logger = logging.getLogger(__name__)


class WlSequence(models.Model):
    _name = "wl.sequence"
    _description = "Sequência de Mensagens WhatsApp"
    _order = "name"

    name = fields.Char(string="Nome", required=True)
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True,
        default=lambda self: self.env.company,
    )
    active = fields.Boolean(string="Ativa", default=True)
    description = fields.Text(string="Descrição")

    trigger_type = fields.Selection(
        selection=[
            ("manual", "Manual"),
            ("joined_group", "Quando entrar em um grupo"),
            ("joined_event", "Quando se inscrever em um evento"),
            ("invoice_posted", "Quando uma fatura de cliente for confirmada"),
            ("order_confirmed", "Quando um pedido de venda for confirmado"),
        ],
        string="Gatilho", default="manual", required=True,
    )
    trigger_group_id = fields.Many2one(
        "wl.group", string="Grupo gatilho",
        help="Restringe a inscrição automática a leads deste grupo.",
    )
    trigger_event_id = fields.Many2one(
        "event.event", string="Evento gatilho",
        help="Inscreve automaticamente os leads cujo telefone corresponda "
             "a um inscrito deste evento (módulo Eventos do Odoo).",
    )
    lead_domain = fields.Char(
        string="Filtro adicional (avançado)", default="[]",
        help="Domínio técnico opcional para refinar quais leads entram "
             "na sequência.",
    )

    step_ids = fields.One2many("wl.sequence.step", "sequence_id", string="Passos")
    enrollment_ids = fields.One2many(
        "wl.sequence.enrollment", "sequence_id", string="Leads inscritos"
    )
    enrollment_count = fields.Integer(string="Total de inscritos", compute="_compute_counts")
    active_enrollment_count = fields.Integer(
        string="Em andamento", compute="_compute_counts"
    )

    @api.depends("enrollment_ids.state")
    def _compute_counts(self):
        for rec in self:
            rec.enrollment_count = len(rec.enrollment_ids)
            rec.active_enrollment_count = len(
                rec.enrollment_ids.filtered(lambda e: e.state == "active")
            )

    def _build_candidate_domain(self):
        self.ensure_one()
        domain = [("state", "=", "active")]
        if self.trigger_group_id:
            domain.append(("group_id", "=", self.trigger_group_id.id))
        extra_domain = safe_eval(self.lead_domain or "[]")
        return domain + extra_domain

    def _event_registrant_phones(self):
        """Telefones normalizados dos inscritos do evento gatilho —
        usado para casar com leads existentes (leads não têm vínculo
        direto com event.registration, então o casamento é por
        telefone)."""
        self.ensure_one()
        if not self.trigger_event_id:
            return set()

        Lead = self.env["wl.lead"]
        regs = self.env["event.registration"].search([
            ("event_id", "=", self.trigger_event_id.id),
            ("state", "!=", "cancel"),
        ])
        phones = set()
        for reg in regs:
            phone = reg.phone or reg.partner_id.phone
            normalized = Lead.normalize_phone(phone)
            if normalized:
                phones.add(normalized)
        return phones

    def _eligible_leads(self):
        self.ensure_one()
        if self.trigger_type == "joined_event":
            phones = self._event_registrant_phones()
            if not phones:
                return self.env["wl.lead"]
            domain = [("state", "=", "active"), ("phone", "in", list(phones))]
            domain += safe_eval(self.lead_domain or "[]")
            return self.env["wl.lead"].search(domain)
        return self.env["wl.lead"].search(self._build_candidate_domain())

    @api.model
    def _auto_enroll_partner(self, partner, trigger_type):
        """Ponto de entrada para gatilhos orientados a EVENTO (fatura
        confirmada, pedido de venda confirmado) — diferente dos
        gatilhos por VARREDURA periódica (tag, grupo, evento), que são
        reavaliados pelo cron. Aqui, um evento de negócio específico
        (ex: account.move virando 'posted') já sabe o partner exato,
        então inscrevemos direto, sem esperar o próximo ciclo do cron.

        Localiza (ou cria) o wl.lead correspondente ao telefone do
        partner e o inscreve em toda sequência ATIVA deste trigger_type
        exato. Idempotente — se já estiver inscrito, não duplica."""
        if not partner:
            return

        phone = partner.phone
        normalized = self.env["wl.lead"].normalize_phone(phone)
        if not normalized:
            return

        lead = self.env["wl.lead"].search([("phone", "=", normalized)], limit=1)
        if not lead:
            matching_crm_lead = self.env["crm.lead"].search([
                ("partner_id", "=", partner.id),
            ], limit=1, order="create_date desc")
            lead = self.env["wl.lead"].create({
                "name": partner.name or normalized,
                "phone": normalized,
                "partner_id": partner.id,
                "crm_lead_id": matching_crm_lead.id if matching_crm_lead else False,
                "state": "active",
                "joined_at": fields.Datetime.now(),
            })
        elif lead.state != "active":
            # Lead existente mas marcado como saído/removido — um evento
            # de negócio real (fatura/pedido) é um sinal forte de que a
            # pessoa continua um contato válido, então reativamos.
            lead.write({"state": "active"})

        sequences = self.search([
            ("active", "=", True),
            ("trigger_type", "=", trigger_type),
        ])
        for sequence in sequences:
            sequence._enroll_leads(lead)

    def action_enroll_eligible_leads(self):
        total_created = 0
        for rec in self:
            total_created += rec._enroll_leads(rec._eligible_leads())
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Sequência atualizada"),
                "message": _("%s lead(s) inscritos na sequência.") % total_created,
                "type": "success",
            },
        }

    def _enroll_leads(self, leads):
        self.ensure_one()
        first_step = self.step_ids.filtered("active").sorted(
            lambda s: (s.sequence, s.id)
        )[:1]
        if not first_step:
            raise UserError(
                _("Adicione ao menos um passo ativo na sequência antes de "
                  "inscrever leads.")
            )

        Enrollment = self.env["wl.sequence.enrollment"]

        # Uma consulta para TODOS os leads, e não uma por lead.
        #
        # Inscrever mil leads fazia mil consultas de duplicidade antes
        # de criar qualquer coisa — e o cron de inscrição automática
        # chama isto sem que ninguém esteja olhando.
        ja_inscritos = set(Enrollment.search([
            ("sequence_id", "=", self.id),
            ("lead_id", "in", leads.ids),
        ]).mapped("lead_id.id"))

        # `fields.Datetime.now()` uma vez, fora do laço: dentro dele,
        # leads inscritos no mesmo lote ganhavam horários ligeiramente
        # diferentes, e o `next_run_at` de cada um saía deslocado por
        # segundos — o que espalha o disparo sem motivo.
        agora = fields.Datetime.now()
        proximo = first_step._compute_next_run_at(self, agora)

        novos = [{
            "sequence_id": self.id,
            "lead_id": lead.id,
            "state": "active",
            "current_step_id": first_step.id,
            "next_run_at": proximo,
        } for lead in leads if lead.id not in ja_inscritos]

        if novos:
            # Create em lote: o Odoo agrupa os INSERT e dispara os
            # computes uma vez só.
            Enrollment.create(novos)
        return len(novos)

    @api.model
    def _cron_auto_enroll(self):
        """Inscreve automaticamente leads elegíveis nas sequências com
        gatilho automático (não-manual)."""
        sequences = self.search(
            [("active", "=", True), ("trigger_type", "!=", "manual")],
            limit=GZ_TETO_CRON)
        # savepoint por sequência: uma sequência com filtro mal
        # configurado não pode impedir as demais de inscrever leads.
        for sequence in sequences:
            try:
                with self.env.cr.savepoint():
                    sequence._enroll_leads(sequence._eligible_leads())
            except Exception as exc:  # noqa: BLE001
                _logger.warning(
                    "Whats MKT: falha ao inscrever leads na sequência "
                    "'%s': %s", sequence.name, exc)


class WlSequenceStep(models.Model):
    _name = "wl.sequence.step"
    _description = "Passo da Sequência WhatsApp"
    _order = "sequence, id"

    sequence_id = fields.Many2one(
        "wl.sequence", string="Sequência", required=True, ondelete="cascade"
    )
    sequence = fields.Integer(string="Ordem", default=10)
    active = fields.Boolean(string="Ativo", default=True)
    name = fields.Char(string="Nome do passo", required=True)
    anchor_type = fields.Selection(
        selection=[
            ("enrollment", "A partir da inscrição"),
            ("event_start", "Em relação ao início do evento"),
            ("event_end", "Em relação ao fim do evento"),
        ],
        string="Referência do tempo", default="enrollment", required=True,
        help="'A partir da inscrição': conta o tempo desde quando o lead "
             "entrou na sequência (padrão, funciona para qualquer gatilho). "
             "'Em relação ao evento': ancora na data do Evento vinculado à "
             "sequência, não em quando cada pessoa se inscreveu — assim "
             "todo mundo recebe o lembrete no mesmo momento relativo ao "
             "evento, independente de ter se inscrito 30 dias ou 2h antes.",
    )
    delay_value = fields.Integer(
        string="Aguardar", default=0, required=True,
        help="Pode ser negativo quando a referência for o evento — ex: "
             "-1 dia significa 'um dia ANTES do evento'.",
    )
    delay_unit = fields.Selection(
        selection=[
            ("minutes", "Minutos"),
            ("hours", "Horas"),
            ("days", "Dias"),
        ],
        string="Unidade", default="days", required=True,
    )
    template_id = fields.Many2one("wl.message.template", string="Template")
    message_text = fields.Text(string="Mensagem", required=True)

    @api.onchange("template_id")
    def _onchange_template_id(self):
        if self.template_id:
            self.message_text = self.template_id.body

    def _delay_delta(self):
        self.ensure_one()
        value = self.delay_value
        if self.anchor_type == "enrollment":
            # Passos a partir da inscrição não fazem sentido "antes" —
            # trava em 0 pra evitar agendar no passado por engano.
            value = max(value, 0)
        if self.delay_unit == "minutes":
            return timedelta(minutes=value)
        if self.delay_unit == "hours":
            return timedelta(hours=value)
        return timedelta(days=value)

    def _compute_next_run_at(self, sequence, fallback_now):
        """Calcula a data/hora do próximo envio deste passo. Para passos
        ancorados no evento, usa a data do Evento vinculado à sequência
        (mesmo instante pra todo mundo); para os demais, conta a partir
        de `fallback_now` (quando o passo anterior terminou/a pessoa
        entrou na sequência)."""
        self.ensure_one()
        if self.anchor_type in ("event_start", "event_end") and sequence.trigger_event_id:
            event = sequence.trigger_event_id
            anchor = event.date_begin if self.anchor_type == "event_start" else event.date_end
            if anchor:
                return anchor + self._delay_delta()
        return fallback_now + self._delay_delta()


class WlSequenceEnrollment(models.Model):
    _name = "wl.sequence.enrollment"
    _description = "Inscrição de Lead em Sequência"
    _order = "next_run_at asc, id asc"

    sequence_id = fields.Many2one(
        "wl.sequence", string="Sequência", required=True, ondelete="cascade"
    )
    lead_id = fields.Many2one("wl.lead", string="Lead", required=True, ondelete="cascade")
    state = fields.Selection(
        selection=[
            ("active", "Em andamento"),
            ("done", "Concluída"),
            ("stopped", "Interrompida"),
        ],
        string="Situação", default="active", required=True,
    )
    enrolled_at = fields.Datetime(string="Inscrito em", default=fields.Datetime.now)
    current_step_id = fields.Many2one("wl.sequence.step", string="Próximo passo")
    last_step_id = fields.Many2one("wl.sequence.step", string="Último passo enviado")
    next_run_at = fields.Datetime(string="Próximo envio em")
    campaign_id = fields.Many2one("wl.campaign", string="Última campanha")
    completed_steps = fields.Integer(string="Passos concluídos", default=0)

    _lead_unique = models.Constraint(
        "unique(sequence_id, lead_id)",
        "Este lead já está inscrito nesta sequência.",
    )

    def action_stop(self):
        _logger.warning("método marcado para remoção chamado: %s.%s por uid %s", self._name, "action_stop", self.env.uid)
        self.write({"state": "stopped"})

    @api.model
    def _cron_process_enrollments(self):
        """Processa inscrições cujo horário de próximo envio já chegou:
        envia o passo atual e agenda o próximo (ou conclui).

        Cada inscrição roda isolada por savepoint. É o laço mais
        delicado dos crons: cada volta CRIA uma campanha, DISPARA o
        envio e escreve o próximo passo. Sem isolamento, uma falha no
        meio deixa a inscrição num estado que não corresponde ao que foi
        enviado — mensagem que saiu sem o passo avançar, ou passo
        avançado sem a mensagem ter saído. E, pior, aborta as demais
        inscrições da rodada.

        O rollback do savepoint desfaz a campanha órfã junto, que é o
        comportamento desejado: melhor reprocessar na volta seguinte do
        cron do que deixar rastro pela metade.
        """
        now = fields.Datetime.now()
        enrollments = self.search([
            ("state", "=", "active"),
            ("next_run_at", "!=", False),
            ("next_run_at", "<=", now),
        ], order="next_run_at asc, id asc", limit=100)

        processadas = falhas = 0
        for enrollment in enrollments:
            try:
                with self.env.cr.savepoint():
                    enrollment._processar_passo_atual(now)
                processadas += 1
            except Exception as exc:  # noqa: BLE001
                falhas += 1
                _logger.warning(
                    "Whats MKT: falha ao processar a inscrição %s "
                    "(lead %s): %s", enrollment.id,
                    enrollment.lead_id.display_name, exc)

        if enrollments:
            _logger.info(
                "Whats MKT: %s inscrição(ões) processada(s), %s falha(s).",
                processadas, falhas)
        return True

    def _processar_passo_atual(self, now):
        """Envia o passo corrente e agenda o próximo (ou conclui).

        Extraído do corpo do cron para caber dentro do savepoint sem
        `continue` — dentro de um `with`, `continue` sai do bloco e
        confirma o savepoint, o que aqui daria a impressão de sucesso
        num caminho que só encerrou a inscrição.
        """
        self.ensure_one()
        if not self.lead_id.phone or self.lead_id.state != "active":
            self.state = "stopped"
            return

        step = self.current_step_id
        if not step or not step.active:
            self.state = "done"
            return

        # Campanha "de sistema" com um único destinatário — reaproveita
        # toda a infraestrutura de envio/rastreamento (provedor, anexos,
        # link tracking, status de entrega) sem duplicar lógica.
        campaign = self.env["wl.campaign"].create({
            "name": f"{self.sequence_id.name} — {self.lead_id.name} — {step.name}",
            "recipient_type": "system",
            "template_id": step.template_id.id,
            "body": (step.message_text or "").strip(),
        })
        self.env["wl.campaign.recipient"].create({
            "campaign_id": campaign.id,
            "phone": self.lead_id.phone,
            "state": "pending",
        })
        campaign.state = "sending"
        campaign._send_batch(apply_delay=True)

        proximos = self.sequence_id.step_ids.filtered("active").sorted(
            lambda s: (s.sequence, s.id))
        proximo = False
        achou_atual = False
        for candidato in proximos:
            if achou_atual:
                proximo = candidato
                break
            if candidato.id == step.id:
                achou_atual = True

        vals = {
            "campaign_id": campaign.id,
            "last_step_id": step.id,
            "completed_steps": self.completed_steps + 1,
        }
        if proximo:
            vals.update({
                "current_step_id": proximo.id,
                "next_run_at": proximo._compute_next_run_at(
                    self.sequence_id, now),
            })
        else:
            vals.update({
                "state": "done",
                "current_step_id": False,
                "next_run_at": False,
            })
        self.write(vals)


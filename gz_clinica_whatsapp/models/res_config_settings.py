# -*- coding: utf-8 -*-
# Copyright (C) 2025 GZ Consultoria de Negócios & Investimentos
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)

from odoo import _, api, fields, models


CRON_XMLIDS = {
    # (chave nos vals -> xmlid do cron)
    "dispatch": "gz_clinica_whatsapp.cron_wa_dispatch",
    "enqueue":  "gz_clinica_whatsapp.cron_wa_enqueue",
    "recall":   "gz_clinica_whatsapp.cron_wa_recall",
}

UNIDADES = [
    ("minutes", "Minutos"),
    ("hours", "Horas"),
    ("days", "Dias"),
    ("weeks", "Semanas"),
]


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    # ── Kill switch ──────────────────────────────────────────────────
    gz_wa_enabled = fields.Boolean(
        "WhatsApp Clínico habilitado",
        config_parameter="gz_clinica_wa.enabled",
        default=False,
        help=(
            "Interruptor geral. Enquanto desligado, nenhuma mensagem "
            "clínica é enfileirada ou enviada — o módulo fica inerte."
        ),
    )

    # ── Test mode ────────────────────────────────────────────────────
    gz_wa_test_mode = fields.Boolean(
        "Modo teste",
        related="wl_test_mode", readonly=False,
        help=(
            "Em modo teste, TODAS as mensagens são redirecionadas para "
            "o número configurado no Whats MKT (wl.test_phone), "
            "independente do paciente real. O corpo da mensagem indica "
            "o destino real e o paciente."
        ),
    )

    # Nota: batch_size, delay_seconds e test_phone NÃO existem mais
    # aqui. Foram deletados na v19.0.1.2.0 porque duplicavam parâmetros
    # do Whats MKT (wl.batch_size, wl.send_delay_seconds, wl.test_phone).
    # O dispatch agora lê direto de lá — um único ponto de configuração
    # de throttle, delay, retries e telefone de teste no sistema inteiro.

    # ── Recall (Fase 3) ──────────────────────────────────────────────
    gz_wa_recall_dias = fields.Integer(
        "Recall após (dias)",
        config_parameter="gz_clinica_wa.recall_dias",
        default=30,
        help=(
            "Planos de tratamento aprovados/em execução cuja última "
            "consulta do paciente foi há mais dias que este valor "
            "recebem mensagem de recall semanal."
        ),
    )

    # ── Intervalos dos crons ─────────────────────────────────────────
    #
    # Estes campos gravam DIRETO no ir.cron correspondente (via
    # set_values), em vez de passar por ir.config_parameter. Motivo:
    # o Odoo lê interval_number/interval_type do ir.cron ao agendar o
    # próximo tick — se guardássemos num parameter, precisaríamos de
    # código adicional para sincronizar. Escrever direto no ir.cron
    # é a fonte da verdade natural do Odoo.
    #
    # Os campos NÃO usam config_parameter porque o valor vive no
    # ir.cron. compute/inverse lê e grava lá.

    gz_wa_dispatch_interval = fields.Integer(
        "Intervalo do despacho (envio)",
        compute="_compute_cron_intervals",
        inverse="_inverse_dispatch_interval",
        help="A cada quanto tempo o cron sai buscando mensagens na fila para enviar.",
    )
    gz_wa_dispatch_unit = fields.Selection(
        UNIDADES,
        string="Unidade do despacho",
        compute="_compute_cron_intervals",
        inverse="_inverse_dispatch_interval",
    )

    gz_wa_enqueue_interval = fields.Integer(
        "Intervalo do enfileiramento (agendadas)",
        compute="_compute_cron_intervals",
        inverse="_inverse_enqueue_interval",
        help="A cada quanto tempo o cron varre consultas futuras para preparar lembretes (D-1, H-2 etc.).",
    )
    gz_wa_enqueue_unit = fields.Selection(
        UNIDADES,
        string="Unidade do enfileiramento",
        compute="_compute_cron_intervals",
        inverse="_inverse_enqueue_interval",
    )

    gz_wa_recall_interval = fields.Integer(
        "Intervalo do recall",
        compute="_compute_cron_intervals",
        inverse="_inverse_recall_interval",
        help="A cada quanto tempo o cron identifica pacientes com plano de tratamento parado.",
    )
    gz_wa_recall_unit = fields.Selection(
        UNIDADES,
        string="Unidade do recall",
        compute="_compute_cron_intervals",
        inverse="_inverse_recall_interval",
    )

    # ── Leitura dos intervalos do ir.cron ───────────────────────────
    @api.depends()
    def _compute_cron_intervals(self):
        """Lê os intervalos dos 3 crons e preenche os campos.

        Uma única leitura para os 3 crons — evita 3 idas ao banco por
        campo em uma tela de configurações que já é pesada.
        """
        crons = self._get_crons()
        for rec in self:
            d = crons.get("dispatch")
            e = crons.get("enqueue")
            r = crons.get("recall")
            rec.gz_wa_dispatch_interval = d.interval_number if d else 10
            rec.gz_wa_dispatch_unit = d.interval_type if d else "minutes"
            rec.gz_wa_enqueue_interval = e.interval_number if e else 1
            rec.gz_wa_enqueue_unit = e.interval_type if e else "hours"
            rec.gz_wa_recall_interval = r.interval_number if r else 7
            rec.gz_wa_recall_unit = r.interval_type if r else "days"

    def _get_crons(self):
        """Devolve dict {chave: recordset ir.cron} sem levantar erro
        se algum dos crons foi apagado manualmente."""
        Cron = self.env["ir.cron"].sudo()
        out = {}
        for chave, xmlid in CRON_XMLIDS.items():
            out[chave] = self.env.ref(xmlid, raise_if_not_found=False) or Cron.browse()
        return out

    # ── Escrita nos crons ───────────────────────────────────────────
    #
    # Um inverse por par (número + unidade) — o Odoo chama o inverse
    # de cada campo separadamente, então escrever no cron em ambos é
    # redundante mas idempotente. Alternativa seria um único inverse
    # compartilhado, mas Odoo não suporta bem isso em transient models.

    def _write_cron(self, chave, number, unit):
        cron = self._get_crons().get(chave)
        if cron:
            cron.sudo().write({
                "interval_number": max(1, number or 1),
                "interval_type": unit or "hours",
            })

    def _inverse_dispatch_interval(self):
        for rec in self:
            rec._write_cron(
                "dispatch",
                rec.gz_wa_dispatch_interval,
                rec.gz_wa_dispatch_unit,
            )

    def _inverse_enqueue_interval(self):
        for rec in self:
            rec._write_cron(
                "enqueue",
                rec.gz_wa_enqueue_interval,
                rec.gz_wa_enqueue_unit,
            )

    def _inverse_recall_interval(self):
        for rec in self:
            rec._write_cron(
                "recall",
                rec.gz_wa_recall_interval,
                rec.gz_wa_recall_unit,
            )

    # ── Ação: rodar cron agora ──────────────────────────────────────
    def _gz_conferir_administrador(self):
        """Conferência ANTES do `sudo` dos botões "Rodar … agora" (onda a5, AC8).

        Rodam os crons do WhatsApp Clínico em `sudo`. A ACL de
        `res.config.settings` é só do administrador (`base.group_system`),
        mas o `call_button` do Odoo 19 não confere ACL nem ids: o portal e
        qualquer interno disparavam os lembretes por RPC, com um id qualquer.
        O mesmo dos botões do Whats MKT (`_wl_conferir_gestor`)."""
        self.check_access("write")

    def action_run_dispatch_now(self):
        """Roda o dispatch imediatamente, sem esperar o cron.
        Útil pra testar o pipeline inteiro depois de configurar."""
        self._gz_conferir_administrador()
        situacao = self.env["gz.clinica.whatsapp.message"].sudo()._cron_dispatch()
        if situacao == "ocupado":
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "type": "warning",
                    "title": _("Outro envio em andamento"),
                    "message": _("Uma campanha do Whats MKT está enviando agora. "
                                 "Os lembretes saem no próximo ciclo."),
                    "sticky": False,
                },
            }
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success",
                "title": _("Despacho executado"),
                "message": _("O cron de despacho rodou agora. Veja o resultado em WhatsApp Clínico → Mensagens."),
                "sticky": False,
            },
        }

    def action_run_enqueue_now(self):
        """Roda o enqueue de agendadas imediatamente."""
        self._gz_conferir_administrador()
        self.env["gz.clinica.whatsapp.message"].sudo()._cron_enqueue()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "type": "success",
                "title": _("Enfileiramento executado"),
                "message": _("O cron de enfileiramento rodou agora."),
                "sticky": False,
            },
        }

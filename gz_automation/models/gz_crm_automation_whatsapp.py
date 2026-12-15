# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
#
# Canal WhatsApp. Era um módulo-ponte separado com auto_install=True;
# virou arquivo deste módulo na consolidação para gz_automation.
#
# Continua em arquivo próprio de propósito: a fusão é de MÓDULO, não de
# arquivo. Separar o motor da automação do canal de entrega é a divisão
# que faz sentido ler — e é a mesma que permitiria, um dia, acrescentar
# um canal novo sem tocar no motor.
#
# O whatsapp_mkt agora é dependência declarada do módulo, então os
# imports são diretos. Não há try/except de import aqui, e não deve
# haver: sem o módulo, este arquivo não carregaria.
import logging
import time
from datetime import timedelta

from markupsafe import Markup

from odoo import _, api, fields, models

from odoo.addons.whatsapp_mkt.models.wl_provider import (
    MOTIVO_RESTRITO,
    WlProviderError,
    get_provider,
    modo_restrito,
)

_logger = logging.getLogger(__name__)


class GzCrmAutomation(models.Model):
    _inherit = "gz.crm.automation"

    # ────────────────────────────────────────────────────────────────
    # Ponto de extensão 1 — disponibilidade
    # ────────────────────────────────────────────────────────────────
    @api.model
    def _gz_whatsapp_disponivel(self):
        return True

    # ────────────────────────────────────────────────────────────────
    # Ponto de extensão 2 — envio
    # ────────────────────────────────────────────────────────────────
    def _gz_enviar_whatsapp(self, lead, ctx, log_vals, errors):
        """Envia a mensagem da regra, respeitando os serviços transversais.

        Ordem, e a razão dela:

        1. **Normalizar** com ``wl.lead.normalize_phone`` — a mesma função
           que o ``wl.crm.send.wizard`` usa. Ter uma normalização por
           chamador produz números que divergem entre si e furam o
           opt-out, que é indexado pelo número normalizado.
        2. **Opt-out** em ``wl.consent`` — vale para o número inteiro,
           independente de qual módulo tenta enviar. É requisito da LGPD e
           da política da Meta, não preferência de produto.
        3. **Teto por hora** em ``wl.rate.limiter`` — orçamento
           compartilhado com campanhas em massa e lembretes da clínica. Se
           estiver cheio, marca ``hourly_limit`` e deixa para o cron; não
           adianta insistir agora.
        4. **Enviar** com retry sob falha transitória.
        """
        self.ensure_one()

        # FW1: resposta automática de CRM — no modo restrito do WhatsApp não sai (nem fica para
        # a rotina de "retentar": o status não é "hourly_limit"). O e-mail da regra segue.
        if modo_restrito(self.env):
            log_vals["whatsapp_status"] = "restrito"
            errors.append(_("WhatsApp: %s") % MOTIVO_RESTRITO)
            return False

        normalized = self.env["wl.lead"].normalize_phone(lead.phone)
        if not normalized:
            log_vals["whatsapp_status"] = "error"
            errors.append(_("WhatsApp: telefone inválido: %s") % lead.phone)
            return False

        # ── Opt-out global ───────────────────────────────────────────
        # 07/09/2026: era == "opt_out" e o valor gravado é
        # "opted_out" — nunca barrava. is_blocked pergunta ao dono.
        if self.env["wl.consent"].is_blocked(normalized):
            log_vals["whatsapp_status"] = "opt_out"
            errors.append(_(
                "WhatsApp: número %s tem opt-out registrado — envio bloqueado."
            ) % normalized)
            return False

        # ── Teto por hora ────────────────────────────────────────────
        # Reserva atômica: `remaining_budget` só consulta, e este método
        # roda em resposta a evento de CRM — vários leads podem entrar
        # no mesmo instante, em workers diferentes, e todos lerem o
        # mesmo saldo.
        RateLimiter = self.env["wl.rate.limiter"]
        if not RateLimiter.consume_budget(1, source="gz_crm"):
            # Sem retry aqui — _cron_retry_hourly_limited tenta de novo
            # quando o teto abrir.
            log_vals["whatsapp_status"] = "hourly_limit"
            errors.append(_(
                "WhatsApp: teto de %s msg/hora atingido — envio adiado."
            ) % RateLimiter.max_per_hour())
            return False

        return self._gz_whatsapp_com_retry(
            lead, normalized, ctx, log_vals, errors)

    def _gz_whatsapp_com_retry(self, lead, normalized_phone, ctx,
                               log_vals, errors):
        """Envia com retry sob falha transitória do provedor.

        A Evolution API responde 502/timeout momentâneo quando o Baileys
        reconecta internamente. Antes do retry, uma única falha marcava
        erro definitivo e a mensagem era perdida.

        Todas as tentativas ficam no MESMO log: uma linha por
        (regra, lead), com o status final. Vários logs por retry tornam a
        auditoria mais difícil, não mais completa.
        """
        ICP = self.env["ir.config_parameter"].sudo()
        # Mesmo parâmetro que campanhas e lembretes clínicos usam.
        max_retries = max(1, int(ICP.get_param("wl.max_retries", 2)))

        msg_template = self.whatsapp_body or (
            "Olá, {nome}!\n\n"
            "Seu acesso está liberado:\n"
            "{link}\n\n"
            "Geovane Zomer — Consultor CVM 3354-5"
        )
        msg = self._render_text(msg_template, ctx)

        # Modo teste (07/09/2026): opt-out e reserva já foram feitos;
        # faltava o desvio. Sem ele, testar a automação de CRM manda
        # mensagem para o LEAD REAL — que é como se queima um contato
        # comercial numa manhã de testes.
        from odoo.addons.whatsapp_mkt.models.wl_provider import (
            is_test_mode)
        if is_test_mode(self.env):
            fone_teste = self.env["ir.config_parameter"].sudo().get_param(
                "wl.test_phone", "")
            if not fone_teste:
                log_vals["whatsapp_status"] = "error"
                errors.append(_(
                    "WhatsApp: modo teste sem wl.test_phone "
                    "configurado."))
                return False
            msg = "[TESTE p/ %s] %s" % (normalized_phone, msg)
            normalized_phone = fone_teste

        provider = get_provider(self.env)

        last_error = None
        for attempt in range(1, max_retries + 1):
            try:
                provider.send_text(normalized_phone, msg)

                # A reserva já foi feita por `consume_budget` antes de
                # chegar aqui — o `record_sent` que existia neste ponto
                # contaria a mesma mensagem duas vezes. O retry também
                # não reserva de novo: é a MESMA mensagem tentando sair,
                # não uma nova.

                lead.message_post(
                    body=Markup(_(
                        "📱 WhatsApp enviado automaticamente "
                        "(regra: %(rule)s%(retry)s):<br/>%(msg)s"
                    )) % {
                        "rule": self.name,
                        "retry": (" — tentativa %d/%d" % (attempt, max_retries)
                                  if attempt > 1 else ""),
                        "msg": Markup("<br/>").join(msg.split("\n")),
                    },
                )
                log_vals["whatsapp_status"] = "sent"
                return True

            except WlProviderError as exc:
                last_error = exc
                _logger.warning(
                    "gz_crm_automation_whatsapp: tentativa %d/%d falhou "
                    "(regra %s, lead %s): %s",
                    attempt, max_retries, self.id, lead.id, str(exc)[:200],
                )
                if attempt < max_retries:
                    # Curto por ser síncrono — roda dentro do create do lead.
                    time.sleep(2)
                    continue

            except Exception as exc:  # noqa: BLE001
                # Erro não transitório: credencial errada, bug, telefone
                # rejeitado pelo provedor. Retentar não ajuda.
                last_error = exc
                _logger.exception(
                    "gz_crm_automation_whatsapp: erro não-transitório "
                    "(regra %s, lead %s)", self.id, lead.id,
                )
                break

        # Esgotaram as tentativas: a mensagem não saiu, então devolve ao
        # teto o que `consume_budget` reservou antes do laço. Sem isto,
        # um provider fora do ar consumiria o orçamento inteiro da hora
        # com mensagens que nunca chegaram a ninguém — e a cobrança e os
        # lembretes de consulta seriam adiados por causa disso.
        self.env["wl.rate.limiter"].release_budget(1, source="gz_crm")

        log_vals["whatsapp_status"] = "error"
        errors.append(_("WhatsApp: %s") % str(last_error)[:300])
        return False

    # ────────────────────────────────────────────────────────────────
    # Ponto de extensão 3 — cron de retentativa
    # ────────────────────────────────────────────────────────────────
    @api.model
    def _cron_retry_hourly_limited(self):
        """Retenta leads cujo envio foi adiado pelo teto por hora.

        Escopo: logs das últimas 24h com status ``hourly_limit``. O corte
        existe porque as mensagens deste módulo são de janela curta —
        isca digital, confirmação de agendamento, boas-vindas. Um lead
        que não recebeu em 24h já não precisa receber.

        Não retenta ``error`` (falha definitiva do provedor) nem
        ``opt_out`` (compliance permanente).

        Dividido depois de chegar a quatro níveis de aninhamento: o
        laço continha um ``try`` que continha um ``savepoint`` que
        continha o ``if`` do opt-out. A tentativa de um lead virou
        ``_gz_retry_lead``, e o laço aqui em cima passou a tratar só do
        que é do laço — orçamento, contagem, parada.
        """
        pendentes = self._gz_logs_para_retry()
        if not pendentes:
            return True

        # Consulta, não reserva: aqui só se decide se vale abrir o ciclo.
        # Cada reenvio faz a própria reserva dentro de `_gz_whatsapp_lead`.
        limitador = self.env["wl.rate.limiter"]
        # Outro lote (campanha, clínica) enviando: pula o ciclo em vez de
        # esperar e estourar o tempo da rotina (26/09/2026).
        if limitador.lote_em_andamento(source="gz_crm_retry"):
            return True
        restante = limitador.remaining_budget()
        if restante == 0:
            _logger.info(
                "gz_crm_automation_whatsapp: teto ainda cheio, aguardando "
                "próximo ciclo (%d leads pendentes)", len(pendentes))
            return True

        reenviados = 0
        for log in pendentes:
            if not log.lead_id or not log.automation_id:
                continue  # lead ou regra apagados
            if restante is not None and restante <= 0:
                break
            if self._gz_retry_lead(log):
                reenviados += 1
                if restante is not None:
                    restante -= 1

        if reenviados:
            _logger.info(
                "gz_crm_automation_whatsapp: %d lead(s) reenviado(s) "
                "com sucesso", reenviados)
        return True

    def _gz_logs_para_retry(self):
        """Logs adiados pelo teto nas últimas 24 horas, do mais antigo."""
        Log = self.env["gz.crm.automation.log"].sudo()
        cutoff = fields.Datetime.now() - timedelta(hours=24)
        return Log.search([
            ("whatsapp_status", "=", "hourly_limit"),
            ("create_date", ">=", cutoff),
        ], order="create_date asc")

    def _gz_retry_lead(self, log):
        """Uma tentativa. Devolve True se a mensagem saiu.

        Nunca levanta: o retry existe justamente para não perder envio,
        e uma falha num lead não pode derrubar os seguintes.

        O ``savepoint`` fica DENTRO do ``try`` de propósito. O ``try``
        sozinho protegia contra erro Python, não contra erro de banco —
        cursor abortado derruba as tentativas seguintes em cascata, e o
        log culpa o lead errado.
        """
        regra, lead = log.automation_id, log.lead_id
        log_vals = {"whatsapp_status": "skipped"}
        errors = []
        try:
            with self.env.cr.savepoint():
                normalizado = self.env["wl.lead"].normalize_phone(lead.phone)
                if not normalizado:
                    return False
                if self._gz_saiu_da_lista(log, normalizado):
                    return False
                ctx = regra._render_context(lead)
                regra._gz_whatsapp_com_retry(
                    lead, normalizado, ctx, log_vals, errors)
        except Exception as exc:  # noqa: BLE001
            _logger.exception(
                "gz_crm_automation_whatsapp: falha inesperada no retry "
                "(log %s, lead %s): %s", log.id, lead.id, exc)
            return False

        update = {"whatsapp_status": log_vals["whatsapp_status"]}
        if errors:
            update["note"] = ((log.note or "") + "\n[Retry] "
                              + " | ".join(errors))
        log.write(update)
        return log_vals["whatsapp_status"] == "sent"

    def _gz_saiu_da_lista(self, log, normalizado):
        """Opt-out registrado entre a tentativa original e agora.

        Rechecagem obrigatória: o teto por hora pode ter adiado o envio
        por horas, e nesse intervalo o lead pode ter pedido saída. Mandar
        assim mesmo é o descumprimento que o consentimento existe para
        evitar.
        """
        # 07/09/2026: era != "opt_out" — como a string não batia,
        # SEMPRE retornava False e a rechecagem de opt-out no retry
        # nunca acontecia. A intenção ("não bloqueado → segue") está
        # preservada, agora com a pergunta certa.
        if not self.env["wl.consent"].is_blocked(normalizado):
            return False
        log.write({
            "whatsapp_status": "opt_out",
            "note": (log.note or "") + _(
                "\n[Retry] Opt-out registrado depois da tentativa "
                "original."),
        })
        return True

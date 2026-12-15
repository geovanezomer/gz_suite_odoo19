# -*- coding: utf-8 -*-
"""De onde a notificação nasce, sem passar pela régua de mensagens.

A régua do `gz_clinica_whatsapp` cobre o ciclo da consulta — lembrete,
confirmação, pós-atendimento. Estes são os avisos que ela não cobre
porque não têm consulta por trás: um documento que ficou pronto, uma
fatura que venceu, um chamado respondido.

**Por que aqui e não num cron que varre tudo.** Varredura periódica
descobre o fato horas depois e não sabe se já avisou — precisaria de
uma marca de "já notifiquei" em cada modelo. Notificar no momento em
que o registro é criado é exato, e a constraint de unicidade do
`gz.clinica.notificacao` já impede o aviso repetido.

A exceção é a fatura vencida: vencimento não é um evento que alguém
grava, é uma data que passa. Essa vai por cron.
"""
import logging

from odoo import api, fields, models, _

_logger = logging.getLogger(__name__)


class GzNotificaMixin(models.AbstractModel):
    """O que os modelos precisam para avisar sem repetir código."""

    _name = "gz.portal.notifica.mixin"
    _description = "Gera notificação no portal do associado"

    def _gz_notificar_portal(self, titulo, corpo="", tipo="sistema",
                             url=None, paciente=None):
        """Cria a notificação, e NUNCA derruba quem chamou.

        Este método é chamado de dentro de `create` de receita, atestado
        e exame. Uma falha ao avisar não pode impedir o médico de emitir
        a receita — o documento é o que importa, o aviso é o extra.
        """
        self.ensure_one()
        alvo = paciente or getattr(self, "paciente_id", False)
        if not alvo:
            return
        try:
            self.env["gz.clinica.notificacao"].sudo().gz_notificar(
                alvo, titulo, corpo=corpo, tipo=tipo, url=url, origem=self)
        except Exception:  # noqa: BLE001
            _logger.exception(
                "gz_portal: falha ao notificar %s sobre %s/%s.",
                alvo.display_name, self._name, self.id)


class GzClinicaPrescricao(models.Model):
    _name = "gz.clinica.prescricao"
    _inherit = ["gz.clinica.prescricao", "gz.portal.notifica.mixin"]

    @api.model_create_multi
    def create(self, vals_list):
        registros = super().create(vals_list)
        for rec in registros:
            rec._gz_notificar_portal(
                _("Sua receita está disponível"),
                corpo=_("Emitida por %s. Baixe pelo portal quando "
                        "precisar.") % (rec.profissional_id.name or ""),
                tipo="documento",
                url="/my/documentos")
        return registros


class GzClinicaAtestado(models.Model):
    _name = "gz.clinica.atestado"
    _inherit = ["gz.clinica.atestado", "gz.portal.notifica.mixin"]

    @api.model_create_multi
    def create(self, vals_list):
        registros = super().create(vals_list)
        for rec in registros:
            rec._gz_notificar_portal(
                _("Seu atestado está disponível"),
                corpo=_("%s dia(s) de afastamento.") % (
                    rec.dias_afastamento or 0),
                tipo="documento",
                url="/my/documentos")
        return registros


class GzClinicaExame(models.Model):
    _name = "gz.clinica.exame"
    _inherit = ["gz.clinica.exame", "gz.portal.notifica.mixin"]

    def write(self, vals):
        """Avisa quando o RESULTADO fica pronto, não quando é pedido.

        O pedido o paciente já sabe — ele saiu da consulta com ele. O
        que ele fica esperando é o resultado, e é a espera sem notícia
        que gera a ligação para a recepção.
        """
        antes = {r.id: r.estado for r in self}
        resultado = super().write(vals)
        if vals.get("estado") == "resultado_disponivel":
            for rec in self:
                if antes.get(rec.id) != "resultado_disponivel":
                    rec._gz_notificar_portal(
                        _("Resultado do seu exame saiu"),
                        corpo=rec.tipo_exame or "",
                        tipo="documento",
                        url="/my/documentos")
        return resultado


class AccountMove(models.Model):
    _inherit = "account.move"

    @api.model
    def _cron_gz_notificar_vencidas(self, teto=500):
        """Fatura vencida — o único aviso que precisa de cron.

        Vencimento não é evento que alguém grava: é uma data que passa.
        Não há `write` para escutar.

        Avisa UMA vez por fatura, e é a constraint de unicidade da
        notificação que garante isso — não uma marca no `account.move`,
        que sujaria um modelo do core por causa de um aviso de portal.

        Teto por rodada, pela razão de sempre.
        """
        hoje = fields.Date.context_today(self.env.user)
        vencidas = self.sudo().search([
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("invoice_date_due", "<", hoje),
            ("partner_id.is_paciente", "=", True),
        ], order="invoice_date_due asc", limit=teto)

        Notif = self.env["gz.clinica.notificacao"].sudo()
        criadas = 0
        for fatura in vencidas:
            # **Savepoint por fatura.**
            #
            # Sem ele, uma fatura problemática — parceiro apagado,
            # dado inconsistente — derruba a transação inteira, e
            # NENHUM associado recebe o aviso naquela madrugada. O
            # cron falha em silêncio e ninguém percebe até a cobrança
            # atrasar.
            #
            # Achado pela regra `test_todo_cron_com_laco_isola_por_
            # savepoint`, na primeira execução dela.
            try:
                with self.env.cr.savepoint():
                    criadas += self._gz_avisar_uma(fatura, hoje, Notif)
            except Exception:  # noqa: BLE001
                _logger.exception(
                    "gz_portal: falha ao avisar sobre a fatura %s; "
                    "as demais seguem.", fatura.name or fatura.id)
        if criadas:
            _logger.info(
                "gz_portal: %s aviso(s) de fatura vencida criado(s).",
                criadas)
        return True

    def _gz_avisar_uma(self, fatura, hoje, Notif):
        """Um aviso. Separado para caber dentro do savepoint."""
        dias = (hoje - fatura.invoice_date_due).days
        nova = Notif.gz_notificar(
            fatura.partner_id,
            _("Fatura %s venceu") % (fatura.name or ""),
            corpo=_("R$ %(valor).2f, vencida há %(dias)s dia(s). "
                    "Pague pelo portal para manter o plano em dia.")
            % {"valor": fatura.amount_residual, "dias": dias},
            tipo="financeiro",
            url="/my/invoices/%s" % fatura.id,
            origem=fatura)
        return 1 if nova else 0

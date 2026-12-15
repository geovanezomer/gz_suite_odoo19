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
"""Entrega dos alertas internos por WhatsApp."""
import logging

from odoo import _, models

from odoo.addons.whatsapp_mkt.models.wl_provider import (
    WlProviderError,
    get_provider,
)

_logger = logging.getLogger(__name__)

PREFIXO = {
    "critico": "🔴",
    "atencao": "🟡",
    "informativo": "🔵",
}


class GzAlerta(models.Model):
    _inherit = "gz.alerta"

    def _gz_canal_extra(self, destinatario):
        """Envia o alerta por WhatsApp.

        :returns: True se enviou, string com o motivo se falhou, False se
            o destinatário não tem telefone.
        """
        self.ensure_one()
        if not destinatario.telefone:
            return False

        normalizado = self.env["wl.lead"].normalize_phone(
            destinatario.telefone)
        if not normalizado:
            return "whatsapp/%s: %s" % (
                destinatario.name,
                _("telefone '%s' não forma um número válido")
                % destinatario.telefone)

        # ---- Opt-out NÃO é consultado aqui ------------------------------
        #
        # Decisão consciente, e não checagem esquecida. wl.consent protege
        # o consumidor de marketing indesejado. Este canal é o telefone que
        # a própria empresa cadastrou como via de trabalho, e um analista
        # que tenha dado opt-out em algum momento não pode deixar de saber
        # que a emissão de nota foi rejeitada.
        #
        # Quem não quer receber remove o cadastro em Alertas Financeiros >
        # Destinatários — que é o controle correto para este caso.

        # ---- Teto por hora, com prioridade para o crítico ---------------
        #
        # O envio debita do mesmo orçamento das campanhas, porque a
        # reputação do número é a mesma. Mas alerta crítico passa com o
        # orçamento no limite: prazo legal correndo vale mais que uma
        # mensagem de marketing.
        # Alerta crítico é a única exceção ao teto em todo o portfólio, e
        # ela é deliberada: prazo legal correndo vale mais que a margem
        # de reputação do número. Por isso ele NÃO reserva — ele estoura
        # e registra depois, para que o consumo apareça na conta de quem
        # vier em seguida em vez de ficar invisível.
        # FW1: alerta é envio automático — no modo restrito do WhatsApp não sai (nem o crítico;
        # o e-mail e a notificação no Odoo continuam).
        from odoo.addons.whatsapp_mkt.models.wl_provider import (
            MOTIVO_RESTRITO, modo_restrito)
        if modo_restrito(self.env):
            return "whatsapp/%s: %s" % (destinatario.name, MOTIVO_RESTRITO)

        limitador = self.env["wl.rate.limiter"]
        critico = self.severidade == "critico"
        if not critico and not limitador.consume_budget(
                1, source="gz_alerta"):
            return "whatsapp/%s: %s" % (
                destinatario.name,
                _("teto de mensagens por hora atingido; alerta não "
                  "crítico adiado"))

        texto = "%s *%s*\n\n%s" % (
            PREFIXO.get(self.severidade, ""), self.titulo, self.mensagem)

        # Modo teste (07/09/2026): sem isto, um teste mandaria alerta
        # para o telefone real do gestor. O opt-out NÃO se aplica aqui
        # de propósito: é comunicação interna de trabalho com o
        # destinatário cadastrado, não marketing — quem não quer
        # receber se remove da lista de destinatários. A reserva no
        # teto já aconteceu acima (com bypass para alerta crítico).
        from odoo.addons.whatsapp_mkt.models.wl_provider import (
            is_test_mode)
        if is_test_mode(self.env):
            ICP = self.env["ir.config_parameter"].sudo()
            fone_teste = ICP.get_param("wl.test_phone", "")
            if not fone_teste:
                return "whatsapp/%s: %s" % (
                    destinatario.name,
                    _("modo teste sem wl.test_phone configurado"))
            texto = "[TESTE p/ %s] %s" % (normalizado, texto)
            normalizado = fone_teste

        try:
            get_provider(self.env).send_text(normalizado, texto)
            if critico:
                limitador.record_sent(1, source="gz_alerta:critico")
        except WlProviderError as exc:
            if not critico:
                # Reservado e não enviado: devolve ao teto.
                limitador.release_budget(1, source="gz_alerta")
            _logger.warning(
                "gz_alertas_whatsapp: falha ao enviar para %s: %s",
                normalizado, str(exc)[:200])
            return "whatsapp/%s: %s" % (destinatario.name, str(exc)[:200])
        except Exception as exc:  # noqa: BLE001
            _logger.exception(
                "gz_alertas_whatsapp: erro inesperado ao enviar para %s",
                normalizado)
            return "whatsapp/%s: %s" % (destinatario.name, str(exc)[:200])

        return True

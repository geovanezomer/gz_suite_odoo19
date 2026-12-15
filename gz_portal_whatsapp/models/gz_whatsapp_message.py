# -*- coding: utf-8 -*-
"""Toda mensagem enviada por WhatsApp também aparece no portal.

**A regra, definida em 30/08/2026:** as notificações do portal são as
MESMAS do WhatsApp. Ao enviar para o WhatsApp, posta no portal do
associado.

**Por que espelhar no ENVIO e não no enfileiramento.** A mensagem passa
por `queued` → `sent`, e entre os dois há janela horária, opt-in,
throttle, modo de teste e reserva de orçamento no rate limiter. Muita
coisa é enfileirada e nunca sai.

Espelhar no enfileiramento faria o portal mostrar aviso que o paciente
nunca recebeu — pior que não avisar, porque ele vai à clínica achando
que confirmou algo que não confirmou.

**Modo de teste não espelha.** Em `test_mode` o WhatsApp desvia tudo
para um telefone único de teste; postar isso no portal do paciente real
seria vazar mensagem de outra pessoa para ele.

**Falha ao espelhar nunca derruba o envio.** A mensagem foi entregue —
o registro no portal é o extra. Estourar aqui reverteria o `write` que
marca `sent`, e o cron reenviaria a mesma mensagem na rodada seguinte.
"""
import logging

from odoo import models

_logger = logging.getLogger(__name__)

#: Como cada gatilho da régua vira um tipo de notificação.
#:
#: O tipo decide o ícone e a cor no portal — é o que o associado
#: reconhece de relance, não uma categoria de arquivo.
TIPO_POR_GATILHO = {
    "agendada": "consulta",
    "sala_espera": "consulta",
    "aguardando_triagem": "consulta",
    "em_triagem": "consulta",
    "aguardando_medico": "consulta",
    "em_atendimento": "consulta",
    "finalizada": "documento",
    "cancelada": "consulta",
    "falta": "consulta",
}


class GzWhatsappMessage(models.Model):
    _inherit = "gz.clinica.whatsapp.message"

    def _gz_espelhar_no_portal(self):
        """Cria a notificação equivalente à mensagem enviada.

        O TÍTULO vem da régua, não do corpo: o corpo é o texto que vai
        no WhatsApp, com saudação e assinatura, e usá-lo como título
        encheria a lista de "Olá, Maria! Tudo bem?".

        O CORPO da notificação é o mesmo do WhatsApp — o associado que
        apagou a conversa consegue reler ali, que é metade do valor de
        espelhar.
        """
        Notif = self.env["gz.clinica.notificacao"].sudo()
        for msg in self:
            if not msg.partner_id:
                continue
            consulta = msg.consulta_id
            titulo = (msg.rule_id.name or msg.rule_name
                      or "Mensagem da clínica")
            tipo = TIPO_POR_GATILHO.get(
                msg.rule_id.trigger_estado, "consulta")
            url = "/my/consulta/%s" % consulta.id if consulta else "/my"
            try:
                Notif.gz_notificar(
                    msg.partner_id, titulo,
                    corpo=(msg.body or "").strip(),
                    tipo=tipo, url=url,
                    origem=msg, regra=msg.rule_id)
            except Exception:  # noqa: BLE001
                # A mensagem JÁ FOI ENTREGUE. Estourar aqui reverteria o
                # `write` que a marca como `sent`, e o cron a reenviaria
                # na rodada seguinte — o paciente receberia duas vezes
                # por causa de uma falha do portal.
                _logger.exception(
                    "gz_portal_whatsapp: falha ao espelhar a mensagem %s "
                    "no portal de %s. O WhatsApp foi enviado.",
                    msg.id, msg.partner_id.display_name)

    def write(self, vals):
        """Espelha quando a mensagem PASSA a `sent`.

        `antes` é lido fora do super porque depois dele todo registro já
        está em `sent` — e o espelho aconteceria de novo a cada `write`
        posterior (`provider_message_id`, `retry_count`).

        A constraint de unicidade da notificação já barraria o
        duplicado, mas depender dela para o caso comum transformaria um
        erro esperado em rotina, e o log de debug encheria.
        """
        virou_enviada = vals.get("state") == "sent"
        antes = {m.id: m.state for m in self} if virou_enviada else {}
        resultado = super().write(vals)

        if virou_enviada:
            # Leitura única do modo teste (wl.test_mode, com fallback
            # ao param legado) — mesma função que a clínica, o RH e o
            # send_text_safe usam.
            from odoo.addons.whatsapp_mkt.models.wl_provider \
                import is_test_mode
            modo_teste = is_test_mode(self.env)
            if modo_teste:
                # Em teste tudo é desviado para um telefone único; o
                # paciente real não recebeu nada.
                return resultado
            novas = self.filtered(lambda m: antes.get(m.id) != "sent")
            if novas:
                novas._gz_espelhar_no_portal()
        return resultado

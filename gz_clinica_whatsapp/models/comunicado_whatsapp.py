# -*- coding: utf-8 -*-
from odoo import models


class GzComunicadoWhatsapp(models.Model):
    _inherit = "gz.clinica.comunicado.destinatario"

    def _gz_enviar_whatsapp(self, telefone, texto):
        from odoo.addons.whatsapp_mkt.models.wl_provider import send_text_safe
        status = (send_text_safe(self.env, telefone, texto,
                                 source="gz_comunicado") or {}).get("status")
        if status == "sent":
            return "sent"
        return "adiar" if status == "rate_limited" else "falhou"

    def _gz_enviar(self):
        """FW1: o aviso aos associados é envio automático (rotina) — no modo restrito do WhatsApp
        ele vai só por e-mail. Quem não tem e-mail fica "sem contato" com o motivo certo (não
        "sem WhatsApp"), sem nova tentativa depois.

        Obra 0811 (BUG-08): o titular que não recebe mensagens (falecimento informado) não recebe
        o aviso por canal nenhum — a linha fica "sem contato", com o motivo."""
        from odoo.addons.whatsapp_mkt.models.wl_provider import MOTIVO_RESTRITO, modo_restrito
        self.ensure_one()
        if not self.paciente_id._gz_recebe_mensagens():
            self.write({"estado": "sem_contato",
                        "erro": self.env._("Mensagens suspensas para esta pessoa.")})
            return None
        resultado = super()._gz_enviar()
        if modo_restrito(self.env):
            for destinatario in self.filtered(
                    lambda d: d.estado == "sem_contato" and d.paciente_id.phone):
                destinatario.erro = self.env._("Sem e-mail. %s", MOTIVO_RESTRITO)
        return resultado

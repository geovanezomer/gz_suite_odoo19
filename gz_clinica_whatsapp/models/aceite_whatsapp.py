# -*- coding: utf-8 -*-
"""Ponte: código do aceite do contrato por WhatsApp (23/09/2026).

O `gz_clinica` define o aceite e chama `_gz_enviar_codigo_aceite`; aqui
ele ganha o envio, pelo `send_text_safe` — que respeita opt-out, modo
teste e o teto de envios do número. FW2b: devolve o resultado (o `gz_clinica` junta o
WhatsApp e o e-mail e escreve o aviso para a recepção).
"""
from odoo import _, models

from odoo.addons.whatsapp_mkt.models.wl_provider import send_text_safe

#: Texto puro no nível do módulo: `_()` aqui rodaria na importação, sem
#: ambiente. Traduz-se no uso.
MOTIVOS = {
    "opted_out": "este número pediu para não receber mensagens",
    "rate_limited": "o limite de envios da hora foi atingido",
    "skipped_test": "o WhatsApp está em modo teste",
    "failed": "o provedor recusou o envio",
}


class VinculoAceiteWhatsapp(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    def _gz_enviar_codigo_aceite(self, telefone, texto):
        """O código do aceite pelo WhatsApp. FW2b (22/10/2026): devolve o resultado do envio (o
        dicionário de `send_text_safe`) em vez de recusar — o mesmo código vai também pelo e-mail
        (`gz_clinica`), e quem decide o aviso é quem junta os dois canais. Isolado: nenhuma
        exceção do provedor sobe."""
        if any(not pessoa._gz_recebe_mensagens() for pessoa in self.sudo().paciente_id):
            # Obra 0811 (BUG-08): falecimento informado — o código não sai para esta pessoa.
            return {"status": "failed", "error": _("as mensagens para esta pessoa estão suspensas")}
        # FW1: é o CÓDIGO do aceite — sai também no modo restrito do WhatsApp; FW2: espera curta
        # e disjuntor (o `codigo=True`).
        try:
            with self.env.cr.savepoint():
                resultado = send_text_safe(self.env, telefone, texto,
                                           source="gz_aceite_contrato", codigo=True) or {}
        except Exception as erro:  # noqa: BLE001 — vira o resultado
            resultado = {"status": "failed", "error": str(erro)[:160]}
        if resultado.get("status") != "sent" and not resultado.get("error"):
            resultado = dict(resultado, error=_(MOTIVOS.get(
                resultado.get("status"), resultado.get("status") or "sem resposta")))
        return resultado

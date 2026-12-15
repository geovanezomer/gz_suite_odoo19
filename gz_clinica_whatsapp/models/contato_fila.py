# -*- coding: utf-8 -*-
"""A fila de lembretes da clínica e o contato do paciente (obra 0811 — ENG-CONTATO-5, a última linha
da tabela das credenciais, e §2.4; BUG-08).

* **a troca do contato** (`res.partner._gz_contato_trocado`, o gancho do `gz_clinica`, chamado
  DEPOIS de gravar o contato novo): as mensagens da clínica ainda na fila (`queued`) para este
  paciente passam ao celular NOVO. O telefone é gravado no enfileiramento (`_enqueue_for_consulta`,
  o recall): sem isto, o lembrete marcado antes da troca sairia para o número antigo — que pode já
  ser de outra pessoa. A régua do PROFISSIONAL (`recipient_type="profissional"`) não muda: o
  telefone dela é o do profissional;
* **quem não recebe mensagens** (`res.partner._gz_recebe_mensagens`: falecimento informado, as
  mensagens suspensas) — os quatro remetentes do módulo perguntam antes de mandar: a fila
  (`_cron_dispatch`), o comunicado (`comunicado_whatsapp.py`), o contato a fazer
  (`contato_whatsapp.py`) e o código do aceite (`aceite_whatsapp.py`).
"""
from odoo import _, models

#: a régua cujo destino é o PACIENTE (a do profissional manda ao profissional)
DESTINO_PACIENTE = "paciente"


class ResPartnerContatoFila(models.Model):
    _inherit = "res.partner"

    def _gz_contato_trocado(self, troca):
        """O gancho do `gz_clinica`: o celular mudou → a fila deste paciente vai ao celular novo
        (normalizado como no enfileiramento, `wl.lead.normalize_phone`). Devolve o que mudou de
        destino, sem o número."""
        revogados = super()._gz_contato_trocado(troca)
        self.ensure_one()
        if not troca.trocou_celular:
            return revogados
        fila = self.env["gz.clinica.whatsapp.message"].sudo().search([
            ("partner_id", "=", self.id), ("state", "=", "queued"),
            ("rule_id.recipient_type", "=", DESTINO_PACIENTE)])
        if not fila:
            return revogados
        fila.write({"phone": self.env["wl.lead"].normalize_phone(self.phone or "")})
        return revogados + [_("%s mensagem(ns) da clínica na fila: passam ao celular novo")
                            % len(fila)]

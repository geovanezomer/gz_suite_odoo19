# -*- coding: utf-8 -*-
"""Dois campos INFORMATIVOS no convênio para o Relatório de inclusão (D-R1, conselho 21/10/2026
23:50): a periodicidade combinada no contrato do convênio para enviar o relatório à cooperativa e o
e-mail oficial dela. Não disparam nada (o envio é da recepcionista, por e-mail); a aba do relatório
os mostra ao lado do botão de exportar, e a dica da aba fala da periodicidade."""
from odoo import api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.gz_clinica_adesao.models.cadastro import EMAIL_RE

PERIODICIDADES = [("semanal", "Toda semana"), ("quinzenal", "A cada 15 dias"),
                  ("mensal", "Todo mês"), ("outra", "Outra (ver o contrato)")]


class ResPartnerConvenioRelatorio(models.Model):
    _inherit = "res.partner"

    gz_rc_periodicidade = fields.Selection(
        PERIODICIDADES, "Relatório de inclusão: periodicidade",
        help="Informativo: de quanto em quanto tempo a recepção envia o Relatório de inclusão à "
             "cooperativa (o combinado no contrato do convênio). Aparece na aba do relatório da "
             "Gestão de Contratos.")
    gz_rc_email_cooperativa = fields.Char(
        "Relatório de inclusão: e-mail oficial da cooperativa",
        help="Informativo: o e-mail OFICIAL da cooperativa para o relatório (nunca WhatsApp "
             "pessoal). Aparece na aba do relatório da Gestão de Contratos.")

    @api.constrains("gz_rc_email_cooperativa")
    def _check_gz_rc_email_cooperativa(self):
        for parceiro in self:
            email = (parceiro.gz_rc_email_cooperativa or "").strip()
            if email and not EMAIL_RE.fullmatch(email):
                raise ValidationError(self.env._(
                    "Confira o e-mail da cooperativa: ele precisa ter o @ e o final."))

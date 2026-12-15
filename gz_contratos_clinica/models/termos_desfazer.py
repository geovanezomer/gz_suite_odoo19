# -*- coding: utf-8 -*-
"""O5A (obra 2011, onda 5 — D6/C15): "Desfazer cancelamento" na ponte dos termos.

O cancelamento gera o termo automático de cancelamento (e, fora da cascata, o de exclusão) para a
família assinar. Desfeito o cancelamento (engano), esse termo — se ainda NÃO foi assinado — perde o
sentido: a família assinaria o fim de um contrato que continua. Ele é cancelado, com a nota (nada
se apaga). O termo já assinado fica: é a prova do que aconteceu, e o evento "cancelamento desfeito"
diz o resto."""
import logging

from odoo import _, api, models

from .termos import TIPO_DO_EVENTO

_logger = logging.getLogger(__name__)

#: os termos que o cancelamento gerou e que o desfazer torna sem efeito
TIPOS_DO_CANCELAMENTO = ("cancelamento", "exclusao")


class PacienteConvenioTermosDesfazer(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    @api.private
    def _gz_termos_do_cancelamento(self, cancelamento):
        """Os termos de cancelamento/exclusão NÃO assinados deste contrato (o titular `self`, ou
        dependente dele) criados a partir do cancelamento (`create_date` é o instante da
        transação: o mesmo do evento)."""
        self.ensure_one()
        titular = self.sudo()
        tipos = self.env["gz.contrato.tipo"]
        for evento in TIPOS_DO_CANCELAMENTO:
            tipos |= self.env.ref(TIPO_DO_EVENTO[evento], raise_if_not_found=False) or tipos
        if not tipos or not cancelamento:
            return self.env["gz.contrato"].sudo()
        familia = titular.search([("titular_id", "=", titular.paciente_id.id),
                                  ("convenio_id", "=", titular.convenio_id.id)])
        return self.env["gz.contrato"].sudo().search([
            ("estado", "in", ("rascunho", "gerado", "em_assinatura")),
            ("tipo_id", "in", tipos.ids),
            ("create_date", ">=", cancelamento.create_date),
            "|", ("vinculo_id", "=", titular.id),
            ("dependente_vinculo_ids", "in", familia.ids or [0])])

    @api.private
    def _gz_abertos_ao_desfazer_cancelamento(self, cancelamento):
        frases = super()._gz_abertos_ao_desfazer_cancelamento(cancelamento)
        for termo in self._gz_termos_do_cancelamento(cancelamento):
            frases.append(_("termo %(n)s (%(t)s), ainda sem assinatura") % {
                "n": termo.name or "", "t": termo.tipo_id.name or ""})
        return frases

    @api.private
    def _gz_encerrar_ao_desfazer_cancelamento(self, cancelamento, motivo):
        frases = super()._gz_encerrar_ao_desfazer_cancelamento(cancelamento, motivo)
        for termo in self._gz_termos_do_cancelamento(cancelamento):
            try:
                with self.env.cr.savepoint():
                    termo.envio_pendente = False
                    termo.action_cancelar()
                    termo.message_post(body=_("Encerrado sem efeito: %s.") % motivo,
                                       subtype_xmlid="mail.mt_note")
                frases.append(_("termo %(n)s (%(t)s) cancelado") % {
                    "n": termo.name or "", "t": termo.tipo_id.name or ""})
            except Exception as erro:  # noqa: BLE001 — o desfazer não para aqui
                _logger.info("GZ Termos: termo %s não cancelado ao desfazer o cancelamento: %s",
                             termo.name, erro)
                frases.append(_("termo %(n)s NÃO cancelado (%(e)s): cancele à mão em Contratos")
                              % {"n": termo.name or "", "e": erro})
        return frases

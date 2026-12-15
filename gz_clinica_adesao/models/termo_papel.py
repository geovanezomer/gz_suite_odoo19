# -*- coding: utf-8 -*-
"""FR9 (24/10/2026): o pedido com o termo assinado EM PAPEL (offline).

A pessoa está no balcão sem celular e sem e-mail: a recepção salva o contrato SEM enviar nada,
imprime o termo, a pessoa assina à mão e a recepção anexa a foto ou o PDF do papel
(`gz.contrato._gz_assinar_em_papel`, no `gz_contratos`). A partir daí o caminho é o de sempre: o
termo "assinado" leva o pedido a "Para conferir" (`_gz_termo_assinado`) e a aprovação é humana.

O que muda aqui, só para o pedido com `assinatura_papel` (gravado pelo servidor, no nascimento —
`_gz_pedido_novo(sem_celular=True)`):

* o termo nasce só como DOCUMENTO (o PDF para imprimir): nenhum pedido no gz_sign, nenhum link,
  nenhum código (`_gz_termo_para_papel`);
* NENHUMA mensagem à pessoa (o "recebido", os lembretes, o "em aprovação", o "aprovado"): ela não
  deu canal, e uma mensagem que falha não pode levar o pedido à lista de ligações. A equipe continua
  avisada como sempre (DECISÃO A VALIDAR: o associado sem celular não recebe nem o "aprovado").
"""
import logging

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .mensagens import MOMENTOS_PESSOA

_logger = logging.getLogger(__name__)

CAMPO_PAPEL = "assinatura_papel"


class GzClinicaAdesaoTermoPapel(models.Model):
    _inherit = "gz.clinica.adesao"

    assinatura_papel = fields.Boolean(
        "Termo em papel (offline)", readonly=True, copy=False, index=True,
        help="A pessoa não tinha celular nem e-mail no momento: o termo foi impresso para ser "
             "assinado à mão e anexado pela recepção. Nenhuma mensagem vai para a pessoa.")

    # ── o campo é do servidor ───────────────────────────────────────────
    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su and any(CAMPO_PAPEL in vals for vals in vals_list):
            raise AccessError(self.env._("O termo em papel é marcado só pelo sistema."))
        return super().create(vals_list)

    def write(self, vals):
        if self and not self.env.su and CAMPO_PAPEL in vals:
            raise AccessError(self.env._("O termo em papel é marcado só pelo sistema."))
        return super().write(vals)

    @api.model
    def default_get(self, campos):
        return super().default_get([campo for campo in campos if campo != CAMPO_PAPEL])

    # ── o termo: só o documento para imprimir ──────────────────────────
    def _gz_termo_para_papel(self, contrato):
        """Gera o PDF do termo (o mesmo texto do termo eletrônico) e o tira da fila do envio. Devolve
        os motivos (lista de textos) quando o documento não pôde ser gerado."""
        self.ensure_one()
        termo = contrato.sudo()
        try:
            with self.env.cr.savepoint():
                if termo.estado == "rascunho":
                    termo.action_gerar_documento()
                termo.write({"envio_pendente": False, "envio_erro": False})
        except UserError as erro:
            motivo = str(erro.args[0] if erro.args else erro)[:200]
            termo.write({"envio_pendente": False, "envio_erro": motivo})
            return [self.env._("O termo para imprimir não foi gerado: %s", motivo)]
        return []

    # ── nada vai para a pessoa ─────────────────────────────────────────
    # Uma porta só: toda mensagem à pessoa passa por `_gz_avisar` (o "recebido" do envio, os
    # lembretes, o "em aprovação", o "aprovado") — calada aqui para o pedido em papel.
    def _gz_avisar(self, momento, chave=None, destinatario="solicitante", user=None,
                   contexto=None, imediato=False, manual=False, pessoa=None, empresa=None):
        # Obra 0811: as mensagens à PESSOA (protocolo, 2ª via) vão ao cadastro dela, e não ao
        # canal do pedido — o pedido em papel não as cala.
        if destinatario == "solicitante" and momento not in MOMENTOS_PESSOA \
                and self.sudo().assinatura_papel:
            _logger.info("GZ autoatendimento: %s é termo em papel — a mensagem %s não vai à "
                         "pessoa.", self.name, momento)
            return self.env["gz.clinica.adesao.envio"].sudo()
        return super()._gz_avisar(momento, chave=chave, destinatario=destinatario, user=user,
                                  contexto=contexto, imediato=imediato, manual=manual,
                                  pessoa=pessoa, empresa=empresa)

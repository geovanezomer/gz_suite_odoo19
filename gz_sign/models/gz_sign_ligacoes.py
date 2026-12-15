# -*- coding: utf-8 -*-
"""Onde o `gz.sign.mixin` é ligado: os casos de uso reais.

Cada modelo responde por si — quem assina e qual documento. O núcleo
não sabe nada disto, e é essa separação que permite acrescentar um
quarto caso sem tocar no que já funciona.
"""
import base64
import logging

from odoo import _, models

_logger = logging.getLogger(__name__)


# ─────────────────────────────────────────────────────────────────────
# POR QUE `account.move` E `sale.order` FICARAM DE FORA
#
# O Odoo JÁ assina cotação e pedido pelo portal: `require_signature`,
# `signature`, `signed_by`, `signed_on`, com a tela "Aceitar e assinar"
# que o cliente conhece.
#
# Pôr um segundo botão ao lado criou exatamente a confusão que se
# esperaria: duas telas para o mesmo ato, e ninguém sabendo qual usar.
#
# A decisão foi manter UM sistema. O nativo assume onde existe; este
# módulo cobre o que ele não alcança:
#
#   * documento EXTERNO — um PDF que não nasceu no Odoo;
#   * VÁRIOS signatários — contrato de trabalho precisa de empregado E
#     empresa; termo de menor, de paciente E responsável. O nativo
#     guarda uma assinatura só, em quatro campos da própria tabela;
#   * trilha com IP e hash — o que sustenta a assinatura numa disputa.
#
# O que o nativo NÃO registra (IP, hash, log imutável) TEM implementação
# em `gz_sign_nativo.py` e NÃO ESTÁ LIGADO: nada chama
# `_gz_sign_registrar_nativa`. Ver o rodapé de `controllers/main.py`
# para o que falta conferir antes de ligá-lo.
class HrEmployee(models.Model):
    """Contrato de trabalho, CLT ou PJ.

    **Por que `hr.employee` e não `hr.contract`.** Conferido contra a
    base: `hr.contract` NÃO EXISTE nesta instalação — saiu do core na
    v19, e o que resta é `hr.contract.type` como classificação.

    O empregado é o registro que existe e ao qual o contrato pertence.
    """

    _name = "hr.employee"
    _inherit = ["hr.employee", "gz.sign.mixin"]

    def _gz_sign_signatarios(self):
        """O empregado assina; a empresa contra-assina.

        Contrato de trabalho com uma assinatura só é meia prova. A
        empresa entra como signatário próprio, e quem assina por ela é
        quem tiver o link — decisão de quem envia.
        """
        self.ensure_one()
        signatarios = []
        # `work_contact_id` é o campo padrão do Odoo 19 para o contato
        # do empregado. `getattr` porque nem toda base o tem preenchido,
        # e o signatário vale pelo nome mesmo sem parceiro ligado.
        contato = getattr(self, "work_contact_id", False)
        signatarios.append({
            "partner_id": contato.id if contato else False,
            "nome": self.name,
            "email": (self.work_email or self.private_email
                      or (contato.email if contato else "") or ""),
            "telefone": (self.mobile_phone or self.work_phone or ""),
            "papel": _("Contratado"),
        })
        empresa = self.company_id
        if empresa and empresa.partner_id:
            signatarios.append({
                "partner_id": empresa.partner_id.id,
                "nome": empresa.name,
                "email": empresa.email or "",
                "documento": empresa.vat or "",
                "papel": _("Contratante"),
            })
        return signatarios

    def _gz_sign_documento(self):
        """O contrato anexado à ficha.

        Procura entre os anexos do empregado o PDF mais recente cujo
        nome mencione contrato. Gerar o contrato automaticamente
        exigiria um modelo por vínculo — CLT e PJ têm cláusulas
        diferentes — e isso é decisão jurídica, não de sistema.
        """
        self.ensure_one()
        anexo = self.env["ir.attachment"].sudo().search([
            ("res_model", "=", "hr.employee"),
            ("res_id", "=", self.id),
            ("mimetype", "=", "application/pdf"),
            "|", ("name", "ilike", "contrato"),
                 ("name", "ilike", "contract"),
        ], order="create_date desc", limit=1)
        if anexo and anexo.raw:
            return anexo.raw, anexo.name
        return None, None

    def _gz_sign_assunto(self):
        self.ensure_one()
        return _("Contrato de trabalho — %s") % (self.name or "")

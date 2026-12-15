# -*- coding: utf-8 -*-
"""O histórico do pedido na gaveta "Histórico e notas" (F11; FR0 §4): o MESMO histórico mascarado da
página dos termos (1710d, `gz_clinica_adesao/models/pagina_parados_crm.py`), com as duas extensões
que a FR0 aponta — por herança, sem gancho no módulo original:

1. **A data sem link.** `_gz_item_historico` formata a hora por `self._gz_data_local(...)`, que tem
   `ensure_one` (`gz_contratos_clinica/models/termo_link.py`): a área não tem `gz.termo.link`. Sem
   registro e com a unidade, a hora sai no fuso da unidade — o mesmo resultado do link, nada muda
   para ele (com registro, o de sempre).
2. **A recepcionista é pessoa.** `_gz_eh_anotacao`/`_gz_dominio_anotacao` só contam como pessoa o
   usuário INTERNO; a nota da recepcionista (usuário portal com o grupo da área) sumiria da gaveta e
   do contador. Aqui, quem tem o grupo também conta — com as mesmas condições (nota interna, sem
   ninguém de fora).

A leitura é a da 1710d: CPF, telefone e e-mail digitados saem mascarados (`texto_seguro`); de
mensagem ao associado, só o rótulo ("Mensagem enviada: WhatsApp"), nunca o corpo.
"""
import pytz

from odoo import api, models
from odoo.fields import Domain

from .res_users import GRUPO_RECEPCAO


class GzTermoLinkHistoricoRecepcao(models.Model):
    _inherit = "gz.termo.link"

    def _gz_data_local(self, momento, formato="%d/%m/%Y %H:%M", empresa=None):
        if not self and empresa:
            if not momento:
                return ""
            return pytz.utc.localize(momento).astimezone(empresa._gz_fuso()).strftime(formato)
        return super()._gz_data_local(momento, formato=formato, empresa=empresa)

    def _gz_rc_da_area(self, parceiro):
        """O parceiro é de um usuário ATIVO OU NÃO com o grupo da área (a autoria de uma nota antiga
        de quem saiu continua sendo dela)."""
        grupo = self.env.ref(GRUPO_RECEPCAO, raise_if_not_found=False)
        if not grupo or not parceiro:
            return False
        return bool(parceiro.sudo().with_context(active_test=False).user_ids.filtered(
            lambda usuario: grupo in usuario.all_group_ids))

    def _gz_eh_anotacao(self, mensagem, raiz, externo):
        if super()._gz_eh_anotacao(mensagem, raiz, externo):
            return True
        if mensagem.message_type != "comment" or externo or not (
                mensagem.subtype_id == self.env.ref("mail.mt_note") or mensagem.is_internal):
            return False
        return self._gz_rc_da_area(mensagem.author_id)

    @api.model
    def _gz_dominio_anotacao(self):
        grupo = self.env.ref(GRUPO_RECEPCAO, raise_if_not_found=False)
        if not grupo:
            return super()._gz_dominio_anotacao()
        da_area = Domain.AND([
            Domain("message_type", "=", "comment"),
            Domain("subtype_id", "=", self.env.ref("mail.mt_note").id)
            | Domain("is_internal", "=", True),
            Domain("author_id.user_ids", "any", [("all_group_ids", "in", grupo.ids)]),
            self._gz_dominio_interno(),
        ])
        return super()._gz_dominio_anotacao() | da_area

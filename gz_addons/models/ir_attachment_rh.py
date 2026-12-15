# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Documentos de funcionário no motor do gz_addons.

Duas mudanças, ambas mínimas de propósito:

1. hr.employee entra na lista de modelos documentáveis, via o método
   plugável _gz_modelos_documentaveis. Nenhuma alteração no gz_addons
   além de ter transformado a constante num método.

2. Um marcador de origem, para a tela "Documentos" do gz_addons
   continuar mostrando SÓ contatos. Sem ele, documento de funcionário —
   contrato, exame admissional, dado salarial — apareceria numa lista
   aberta a quem administra cadastro de clientes.

Sobre o acesso
--------------
A regra de leitura do ir.attachment nativo delega ao registro
relacionado: quem lê o hr.employee lê o anexo dele. Como hr.employee já
é restrito a hr.group_hr_user, os documentos herdam essa proteção sem
regra adicional.

O que precisa de regra própria é o confidencial: contrato, exame e
qualquer coisa com dado sensível ficam limitados a hr.group_hr_manager.
Ver security/gz_rh_security.xml.
"""
from odoo import api, fields, models


class IrAttachment(models.Model):
    _inherit = "ir.attachment"

    gz_documento_rh = fields.Boolean(
        string="Documento de RH",
        default=False,
        index="btree_not_null",
        copy=False,
        help="Marca os anexos que são documentação admissional. Separa a "
             "base de documentos do RH da base de documentos de contatos, "
             "que têm públicos e sensibilidades diferentes.",
    )

    @api.model
    def _gz_modelos_documentaveis(self):
        return super()._gz_modelos_documentaveis() + ["hr.employee"]

    @api.model_create_multi
    def create(self, vals_list):
        """Anexo tipificado em funcionário é, por definição, doc de RH.

        Marcar na criação em vez de depender do contexto: o upload pelo
        chatter da ficha do funcionário não passa pela ação e ficaria de
        fora, aparecendo depois numa lista onde não deveria estar.

        Consequência que precisa ficar clara, e que a tela agora explica:
        arrastar um arquivo no CHATTER não vale como entrega de
        documento admissional. Sem gz_tipo_documento_id o anexo não tem
        tipo nem validade, não sai da lista de pendências e não gera
        aviso de vencimento — ele fica lá, e o operador acha que
        resolveu.

        É deliberado. O que dá valor ao documento aqui é o TIPO: é ele
        que diz se aquele arquivo é o exame admissional que vence em 365
        dias ou o comprovante de endereço que vence em 90. Aceitar anexo
        sem tipo seria aceitar um arquivo que ninguém sabe o que é.
        """
        for vals in vals_list:
            if (vals.get("res_model") == "hr.employee"
                    and vals.get("gz_tipo_documento_id")
                    and not vals.get("gz_documento_rh")):
                vals["gz_documento_rh"] = True
        return super().create(vals_list)

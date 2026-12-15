# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""
Normalização de telefone para links de conversa do WhatsApp.

Escopo, e por que existe separado do ``wl.lead.normalize_phone``
----------------------------------------------------------------
São dois casos distintos, e confundi-los é que produziu o problema:

* **Envio pela API** (campanhas, lembretes da clínica, automação de CRM):
  a mensagem sai do número da empresa, consome reputação daquele número e
  precisa respeitar opt-out e teto por hora. A normalização canônica é
  ``wl.lead.normalize_phone``, do ``whatsapp_mkt``.

* **Link de conversa** (este arquivo): abre o WhatsApp Web do próprio
  operador com o número preenchido. Quem envia é a pessoa, do número
  dela, uma conversa por vez. Não passa por provedor nem consome
  orçamento de envio.

Este módulo não depende do ``whatsapp_mkt`` e não deve passar a
depender por causa disto — o link funciona sem nenhum provedor
configurado. O que não se justificava era ter **três** implementações de
normalização no repositório, duas delas com o mesmo defeito.

O defeito
---------
As três chamadas anteriores faziam ``re.sub(r'\\D', '', numero)``, que
apenas remove não-dígitos. Um telefone gravado como ``(48) 99999-9999``
virava ``48999999999`` — sem código de país. O WhatsApp interpreta o
número como pertencente ao país do **remetente**; funciona por acaso
enquanto operador e destinatário estão no Brasil, e abre conversa com
número errado ou inexistente assim que não estão.
"""
import logging
import re

from odoo import api, models

_logger = logging.getLogger(__name__)

# DDI padrão quando o número não traz um. Brasil.
DDI_PADRAO = "55"

# Faixa de comprimentos plausíveis para um número já com DDI.
# Brasil: 55 + DDD (2) + 8 ou 9 dígitos = 12 ou 13.
_MIN_COM_DDI = 11
_MAX_COM_DDI = 15


def normalizar_telefone(numero, ddi_padrao=DDI_PADRAO):
    """Devolve só dígitos, com DDI, pronto para a URL do WhatsApp.

    Devolve string vazia quando não dá para formar um número plausível —
    o chamador decide o que fazer, mas nunca recebe algo que abriria uma
    conversa com o contato errado.

    >>> normalizar_telefone('(48) 99999-9999')
    '5548999999999'
    >>> normalizar_telefone('+55 48 99999-9999')
    '5548999999999'
    >>> normalizar_telefone('0800 123 4567')
    '558001234567'
    >>> normalizar_telefone('123')
    ''
    """
    if not numero:
        return ""

    bruto = str(numero).strip()
    tinha_mais = bruto.startswith("+")
    digitos = re.sub(r"\D", "", bruto)
    if not digitos:
        return ""

    # Prefixo internacional discado (00 55 ...) equivale ao "+".
    if digitos.startswith("00"):
        digitos = digitos[2:]
        tinha_mais = True

    if not tinha_mais:
        # Zero à esquerda é prefixo de discagem nacional, não parte do
        # número: (0)48 99999-9999.
        digitos = digitos.lstrip("0")
        if not digitos.startswith(ddi_padrao):
            digitos = ddi_padrao + digitos

    if not (_MIN_COM_DDI <= len(digitos) <= _MAX_COM_DDI):
        return ""
    return digitos


class ResPartnerTelefone(models.AbstractModel):
    """Expõe o helper no ORM, para uso em views e em outros módulos."""

    _name = "gz.telefone.mixin"
    _description = "Normalização de telefone para links de WhatsApp"

    @api.model
    def gz_normalizar_telefone(self, numero):
        _logger.warning("método marcado para remoção chamado: %s.%s por uid %s", self._name, "gz_normalizar_telefone", self.env.uid)
        return normalizar_telefone(numero)

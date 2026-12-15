# -*- coding: utf-8 -*-
"""Cláusula de aceite eletrônico nos termos de adesão e de inclusão (FM1, 21/10/2026, 2110a).

Decisão m, condição 5: a assinatura do autoatendimento passa a valer com o código confirmado no
início do atendimento (sem um segundo código). O termo precisa dizer que as partes reconhecem
essa forma de assinatura. O termo de adesão tinha só "Reconheço a validade da assinatura
eletrônica deste termo, registrada com data, hora, endereço de rede e código de integridade"; o de
inclusão, nada. **Texto PADRÃO, a validar pelo jurídico** (CHANGELOG).

**Onde o texto mora.** No corpo da versão do modelo de cada termo (`gz.contrato.modelo.versao`,
`gz_contratos`), escolhido nas Configurações (`gz_termos.<evento>_modelo_id`) — é o lugar
configurável: Contratos › Modelos › versões. Versão publicada não muda (os termos já emitidos
apontam para ela); por isso a cláusula entra numa VERSÃO NOVA, publicada, com os mesmos anexos.
O rascunho em aberto (se houver) também a recebe — senão, publicado depois, ele sairia sem ela.
Instalação nova: a versão 1 dos dados (`data/termos_data.xml`) já vem com a cláusula.
"""
import logging
import re

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

CLAUSULA_ACEITE_ELETRONICO = (
    "As partes reconhecem a validade da assinatura eletrônica realizada por confirmação de código "
    "enviado ao celular do signatário, nos termos do art. 10, §2º, da MP 2.200-2/2001.")
#: Como se reconhece que o texto já tem a cláusula (também a escrita pelo cliente).
MARCA_DA_CLAUSULA = "2.200-2"
#: Os termos assinados pelo autoatendimento.
EVENTOS_COM_CLAUSULA = ("adesao", "inclusao")
_PARAGRAFO = re.compile(r"<p[\s>]")


def gz_corpo_com_clausula(corpo):
    """O corpo com a cláusula — antes do parágrafo do local e data (`{{ data_documento }}`) ou,
    sem ele, no fim —, ou `None` quando o corpo já a tem."""
    texto = str(corpo or "")
    if MARCA_DA_CLAUSULA in texto:
        return None
    paragrafo = "<p>%s</p>\n" % CLAUSULA_ACEITE_ELETRONICO
    data = texto.rfind("data_documento")
    inicio = None
    if data >= 0:
        for achado in _PARAGRAFO.finditer(texto, 0, data):
            inicio = achado.start()
    if inicio is None:
        return texto.rstrip() + "\n" + paragrafo
    return texto[:inicio] + paragrafo + texto[inicio:]


class GzContratoModeloClausula(models.Model):
    _inherit = "gz.contrato.modelo"

    @api.model
    def _gz_garantir_clausula_aceite(self):
        """Os modelos de termo de adesão e de inclusão das Configurações: a versão em uso sem a
        cláusula ganha uma versão nova, publicada, com ela; o rascunho aberto também a recebe.
        Idempotente. Devolve as versões publicadas aqui."""
        Parametro = self.env["ir.config_parameter"].sudo()
        modelos = self.sudo().browse()
        for evento in EVENTOS_COM_CLAUSULA:
            valor = Parametro.get_param("gz_termos.%s_modelo_id" % evento) or "0"
            modelos |= self.sudo().browse(int(valor) if valor.isdigit() else 0).exists()
        novas = self.env["gz.contrato.modelo.versao"].sudo()
        for modelo in modelos:
            for rascunho in modelo.versao_ids.filtered(lambda v: v.estado == "rascunho"):
                corpo = gz_corpo_com_clausula(rascunho.corpo)
                if corpo is not None:
                    rascunho.with_context(gz_publicando=True).write({"corpo": corpo})
                    _logger.info("GZ Termos: cláusula de aceite eletrônico no rascunho %s.",
                                 rascunho.display_name)
            atual = modelo.versao_atual_id
            corpo = gz_corpo_com_clausula(atual.corpo) if atual else None
            if corpo is None:
                continue
            maior = max(modelo.versao_ids.mapped("numero") or [0])
            nova = atual.with_context(gz_publicando=True).copy({
                "numero": maior + 1, "estado": "rascunho", "publicada_em": False,
                "corpo": corpo})
            nova.with_context(gz_publicando=True).write({
                "estado": "publicada", "publicada_em": fields.Datetime.now()})
            modelo.invalidate_recordset(["versao_atual_id"])
            novas |= nova
            _logger.info("GZ Termos: %s publicada com a cláusula de aceite eletrônico (antes: "
                         "%s).", nova.display_name, atual.display_name)
        return novas

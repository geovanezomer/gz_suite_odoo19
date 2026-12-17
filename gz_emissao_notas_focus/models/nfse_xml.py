# -*- coding: utf-8 -*-
"""Leitor do XML AUTORIZADO da NFS-e Nacional: os valores de IBS/CBS e de ISS (RT27 E6).

Função PURA (sem ORM) e o DONO da leitura (PLANO RT27 §2.9/§3). A conferência com a fatura
(grupo B, E11) e, depois, o ``nfse_parser`` do gz_mcp chamam esta função — não copiam o parser.

Os caminhos são ABSOLUTOS sob ``NFSe/infNFSe`` (namespace ``http://www.sped.fazenda.gov.br/nfse``),
conferidos no XML real da NFS-e 14 da GPR (04/11/2026):

* ``infNFSe/IBSCBS/valores/vBC`` — a base do IBS/CBS (28.609,36). **Nunca** ``infNFSe/valores/vBC``,
  que é a base do ISS (29.494,19), nem a ``DPS``, que só traz CST/cClassTrib/indicadores;
* ``infNFSe/IBSCBS/totCIBS/gCBS/vCBS``, ``…/gIBS/gIBSUFTot/vIBSUF``, ``…/gIBS/gIBSMunTot/vIBSMun``
  e ``…/totCIBS/vTotNF``;
* ``infNFSe/valores/vISSQN`` e ``infNFSe/valores/pAliqAplic`` (o ISS que a Sefin aplicou).

O XML vem de fora (Focus/Sefin) e é tratado como hostil: lxml com entidades, rede e DTD
desligados, ``<!DOCTYPE`` recusado, teto de 2 MB, um único grupo ``IBSCBS`` e cada número
conferido por expressão regular antes de virar ``Decimal``. Qualquer coisa fora disso devolve
``None`` — nunca exceção: quem chama está processando uma nota JÁ autorizada.
"""
import logging
import re
from decimal import Decimal

from lxml import etree

_logger = logging.getLogger(__name__)

NAMESPACE = "http://www.sped.fazenda.gov.br/nfse"
_NS = {"n": NAMESPACE}
#: O XML de uma NFS-e tem ~11 KB; 2 MB é folga larga e corta o "XML de 50 MB".
TETO_BYTES = 2 * 1024 * 1024
_NUMERO = re.compile(r"^\d{1,13}(\.\d{1,2})?$")

#: chave → caminho relativo a ``infNFSe``.
CAMINHOS = {
    "vBC": "n:IBSCBS/n:valores/n:vBC",
    "vCBS": "n:IBSCBS/n:totCIBS/n:gCBS/n:vCBS",
    "vIBSUF": "n:IBSCBS/n:totCIBS/n:gIBS/n:gIBSUFTot/n:vIBSUF",
    "vIBSMun": "n:IBSCBS/n:totCIBS/n:gIBS/n:gIBSMunTot/n:vIBSMun",
    "vTotNF": "n:IBSCBS/n:totCIBS/n:vTotNF",
    "vISSQN": "n:valores/n:vISSQN",
    "pAliqAplic": "n:valores/n:pAliqAplic",
}


def _parser():
    return etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False,
                           huge_tree=False, remove_comments=True, remove_pis=True)


def ler_ibs_cbs(xml_bytes):
    """``{vBC, vCBS, vIBSUF, vIBSMun, vTotNF, vISSQN, pAliqAplic}`` em ``Decimal``, ou ``None``.

    ``None`` quando o XML não tem o grupo IBSCBS (o Simples, ou nota de antes da reforma),
    quando falta ou sobra algum dos campos, quando um número não tem o formato do leiaute, e em
    qualquer XML suspeito (DOCTYPE, acima do teto, malformado). Nunca levanta."""
    try:
        if isinstance(xml_bytes, str):
            xml_bytes = xml_bytes.encode("utf-8")
        if not isinstance(xml_bytes, bytes) or not xml_bytes or len(xml_bytes) > TETO_BYTES:
            return None
        if b"<!doctype" in xml_bytes.lower():
            return None
        raiz = etree.fromstring(xml_bytes, _parser())
        if raiz.tag != "{%s}NFSe" % NAMESPACE:
            return None
        infs = raiz.xpath("n:infNFSe", namespaces=_NS)
        if len(infs) != 1 or len(infs[0].xpath("n:IBSCBS", namespaces=_NS)) != 1:
            return None
        valores = {}
        for chave, caminho in CAMINHOS.items():
            nos = infs[0].xpath(caminho, namespaces=_NS)
            if len(nos) != 1:
                return None
            texto = (nos[0].text or "").strip()
            if not _NUMERO.match(texto):
                return None
            valores[chave] = Decimal(texto)
        return valores
    except Exception:  # noqa: BLE001 — XML de fora: qualquer falha é "não deu para ler"
        _logger.info("NFS-e: XML autorizado não pôde ser lido para IBS/CBS.", exc_info=True)
        return None

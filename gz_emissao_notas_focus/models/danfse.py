# -*- coding: utf-8 -*-
"""
Geração local da DANFSE a partir do XML da NFS-e.

Módulo canônico — implementação única, usada por dois caminhos:

* **Nota emitida** (``gz_emissao_notas_focus``): fallback. O PDF oficial vem
  da administração tributária e é o documento com validade. Quando ele não
  chega — indisponibilidade, timeout, URL não informada —, a nota fica
  autorizada mas sem representação visual, e o usuário só descobre quando
  precisa dela.
* **Nota tomada** (``gz_importacao_mcp_notas``): o prestador emite e manda o
  XML, mas nem sempre manda o PDF. Reconstruir o espelho visual permite
  conferir a nota contra o boleto sem depender do que o fornecedor anexou
  ao e-mail.

Nos dois casos o arquivo gerado é uma **representação**, não o documento
oficial — daí o sufixo no nome. A biblioteca aceita qualquer XML do padrão
nacional, não apenas os emitidos pela própria empresa.

A dependência é opcional por desenho. Sem ela, a emissão segue normalmente
e apenas a reconstrução deixa de existir.
"""

import logging

_logger = logging.getLogger(__name__)

try:
    from brazilfiscalreport.danfse import Danfse
    DISPONIVEL = True
except ImportError:  # pragma: no cover - depende do ambiente
    Danfse = None
    DISPONIVEL = False


class DanfseIndisponivel(Exception):
    """A DANFSE não pôde ser gerada. Nunca é fatal para a emissão."""


def gerar_danfse(xml):
    """Converte o XML de uma NFS-e no PDF da DANFSE.

    Args:
        xml: conteúdo do XML como str ou bytes.

    Returns:
        bytes do PDF.

    Raises:
        DanfseIndisponivel: biblioteca ausente, extra ``danfse`` não
            instalado (exige o pacote ``qrcode``), ou XML que ela não
            reconhece — o layout municipal antigo, por exemplo.
    """
    if not DISPONIVEL:
        raise DanfseIndisponivel(
            "A geração da DANFSE exige brazilfiscalreport com o extra "
            "'danfse' (pip install 'brazilfiscalreport[danfse]')."
        )
    if isinstance(xml, bytes):
        for codificacao in ("utf-8", "latin-1", "cp1252"):
            try:
                xml = xml.decode(codificacao)
                break
            except UnicodeDecodeError:
                continue
        else:
            xml = xml.decode("utf-8", errors="replace")
    try:
        return bytes(Danfse(xml=xml).output())
    except Exception as exc:  # noqa: BLE001 — a biblioteca levanta vários tipos
        raise DanfseIndisponivel(
            "Não foi possível gerar a DANFSE: %s" % exc
        ) from exc


def gerar_danfse_ou_none(xml):
    """Versão que nunca levanta: devolve (bytes, None) ou (None, motivo)."""
    try:
        return gerar_danfse(xml), None
    except DanfseIndisponivel as exc:
        _logger.info("FiscalEmission: DANFSE não gerada — %s", exc)
        return None, str(exc)

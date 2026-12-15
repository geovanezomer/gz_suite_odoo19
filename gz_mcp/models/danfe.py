# -*- coding: utf-8 -*-
"""
Geração da DANFE (representação impressa da NF-e) a partir do XML.

A DANFE é derivável do XML, então não faz sentido exigir que alguém guarde
e envie o PDF: a biblioteca ``brazilfiscalreport`` reconstrói a partir do
próprio documento fiscal.

A dependência é **opcional por desenho**. Se não estiver instalada, a
importação segue normalmente e apenas o espelho visual deixa de ser
anexado — a falta de um PDF não deve impedir o lançamento contábil.
"""
import logging

_logger = logging.getLogger(__name__)

# Import protegido: o módulo precisa instalar mesmo sem a biblioteca.
try:
    from brazilfiscalreport.danfe import Danfe
    DISPONIVEL = True
except ImportError:  # pragma: no cover - depende do ambiente
    Danfe = None
    DISPONIVEL = False


class DanfeIndisponivel(Exception):
    """A DANFE não pôde ser gerada. Nunca é fatal para a importação."""


def gerar_danfe(xml):
    """Converte o XML de uma NF-e no PDF da DANFE.

    Args:
        xml: conteúdo do XML como str ou bytes.

    Returns:
        bytes do PDF.

    Raises:
        DanfeIndisponivel: biblioteca ausente ou XML que ela não reconhece.
    """
    if not DISPONIVEL:
        raise DanfeIndisponivel(
            'A biblioteca brazilfiscalreport não está instalada. '
            'Acrescente-a ao requirements.txt da imagem do Odoo.'
        )
    if isinstance(xml, bytes):
        for codificacao in ('utf-8', 'latin-1', 'cp1252'):
            try:
                xml = xml.decode(codificacao)
                break
            except UnicodeDecodeError:
                continue
        else:
            xml = xml.decode('utf-8', errors='replace')
    # Barreira antes de chamar a biblioteca: DANFE é de NF-e. Passar uma
    # NFS-e faz a lib estourar com "'NoneType' object has no attribute
    # 'attrib'" — mensagem que não diz nada a quem lê.
    if 'infNFe' not in xml[:6000] and 'portalfiscal.inf.br/nfe' not in xml[:6000]:
        raise DanfeIndisponivel(
            'O XML não é de NF-e. A DANFE é a representação da NF-e; '
            'para NFS-e a representação é a DANFSE.'
        )
    try:
        danfe = Danfe(xml=xml)
        # output() sem argumento devolve os bytes; não toca em disco.
        return bytes(danfe.output())
    except Exception as exc:  # noqa: BLE001 — a biblioteca levanta vários tipos
        raise DanfeIndisponivel(
            'Não foi possível gerar a DANFE: %s' % exc
        ) from exc


def gerar_danfe_ou_none(xml):
    """Versão que nunca levanta: devolve (bytes, None) ou (None, motivo)."""
    try:
        return gerar_danfe(xml), None
    except DanfeIndisponivel as exc:
        _logger.info('GZ NFe: DANFE não gerada — %s', exc)
        return None, str(exc)

# -*- coding: utf-8 -*-
"""
Leitura de XML de NFS-e do padrão nacional.

Documento diferente da NF-e, apesar do nome parecido:

* raiz ``<NFSe>`` e bloco ``<infNFSe>``, contra ``<nfeProc>``/``<infNFe>``;
* documenta serviço, não mercadoria — não há itens com quantidade e
  unidade, apenas um serviço com valor;
* **não tem duplicatas**. A NF-e traz ``<cobr><dup>`` com o cronograma de
  vencimentos; a NFS-e não traz nada equivalente, porque o prazo vem do
  contrato ou do boleto, fora do documento fiscal.

Por isso o vencimento é definido como a **data de emissão** — à vista.
Usar a data de importação faria uma nota de três semanas atrás nascer em
dia, mascarando atraso real.

Parser puro: recebe texto, devolve dicionário. Sem dependência de Odoo,
para poder ser testado isoladamente.
"""
import re
import xml.etree.ElementTree as ET

NS = {'n': 'http://www.sped.fazenda.gov.br/nfse'}


class NFSeParseError(Exception):
    """O arquivo não é uma NFS-e nacional válida."""


def _texto(elemento, caminho, padrao=''):
    if elemento is None:
        return padrao
    achado = elemento.find(caminho, NS)
    return (achado.text or '').strip() if achado is not None else padrao


def _decimal(elemento, caminho, padrao=0.0):
    valor = _texto(elemento, caminho)
    if not valor:
        return padrao
    try:
        return float(valor.replace(',', '.'))
    except ValueError:
        return padrao


def _digitos(valor):
    return re.sub(r'\D', '', valor or '')


def _endereco(bloco):
    """Extrai endereço de um <enderNac> ou <end>."""
    if bloco is None:
        return {}
    return {
        'logradouro': _texto(bloco, 'n:xLgr'),
        'numero': _texto(bloco, 'n:nro'),
        'complemento': _texto(bloco, 'n:xCpl'),
        'bairro': _texto(bloco, 'n:xBairro'),
        'codigo_municipio': _texto(bloco, 'n:cMun'),
        'uf': _texto(bloco, 'n:UF'),
        'cep': _digitos(_texto(bloco, 'n:CEP')),
    }


def _parte(bloco):
    """Extrai prestador ou tomador."""
    if bloco is None:
        return {}
    cnpj = _digitos(_texto(bloco, 'n:CNPJ'))
    cpf = _digitos(_texto(bloco, 'n:CPF'))
    documento = cnpj or cpf
    dados = {
        'documento': documento,
        'tipo_documento': 'CNPJ' if cnpj else ('CPF' if cpf else ''),
        'nome': _texto(bloco, 'n:xNome'),
        'inscricao_municipal': _texto(bloco, 'n:IM'),
        'email': _texto(bloco, 'n:email'),
        'telefone': _texto(bloco, 'n:fone'),
    }
    endereco = bloco.find('n:enderNac', NS)
    if endereco is None:
        endereco = bloco.find('n:end', NS)
    dados.update(_endereco(endereco))
    return dados


def parse_nfse(xml):
    """Lê o XML e devolve os dados normalizados da NFS-e.

    Returns:
        dict com chave, número, emissão, prestador, tomador, valores e
        um item único representando o serviço.

    Raises:
        NFSeParseError: quando o arquivo não é NFS-e nacional.
    """
    if isinstance(xml, bytes):
        for codificacao in ('utf-8', 'latin-1', 'cp1252'):
            try:
                xml = xml.decode(codificacao)
                break
            except UnicodeDecodeError:
                continue
        else:
            xml = xml.decode('utf-8', errors='replace')

    try:
        raiz = ET.fromstring(xml.strip())
    except ET.ParseError as exc:
        raise NFSeParseError('XML mal formado: %s' % exc) from exc

    # A raiz pode ser <NFSe> ou um envelope que a contenha.
    inf = raiz.find('.//n:infNFSe', NS)
    if inf is None:
        raise NFSeParseError(
            'Elemento <infNFSe> não encontrado — o arquivo não parece ser '
            'uma NFS-e do padrão nacional.'
        )

    dps = inf.find('.//n:infDPS', NS)
    prestador = _parte(inf.find('n:emit', NS))
    # O tomador só existe no DPS; a NFS-e emitida repete o prestador.
    tomador = _parte(dps.find('n:toma', NS) if dps is not None else None)

    valores = inf.find('n:valores', NS)
    valor_liquido = _decimal(valores, 'n:vLiq')
    base_calculo = _decimal(valores, 'n:vBC')
    valor_iss = _decimal(valores, 'n:vISSQN')

    # Descrição: prefere a discriminação livre do DPS; cai na descrição do
    # código de tributação nacional, que é genérica mas sempre existe.
    descricao = ''
    if dps is not None:
        descricao = (_texto(dps, './/n:xDescServ')
                     or _texto(dps, './/n:xServ'))
    if not descricao:
        descricao = _texto(inf, 'n:xTribNac')

    emissao = (_texto(inf, 'n:dhProc')
               or (_texto(dps, 'n:dhEmi') if dps is not None else ''))
    data_emissao = emissao[:10] if emissao else ''

    total = valor_liquido or base_calculo

    return {
        'tipo_documento': 'NFSe',
        'chave': (inf.get('Id') or '').replace('NFS', ''),
        'numero': _texto(inf, 'n:nNFSe'),
        'serie': (_texto(dps, 'n:serie') if dps is not None else ''),
        'data_emissao': data_emissao,
        'data_competencia': (_texto(dps, 'n:dCompet')
                             if dps is not None else data_emissao),
        'municipio_emissao': _texto(inf, 'n:xLocEmi'),
        'municipio_prestacao': _texto(inf, 'n:xLocPrestacao'),
        'codigo_municipio_incidencia': _texto(inf, 'n:cLocIncid'),
        'natureza_operacao': _texto(inf, 'n:xTribNac'),
        'emitente': prestador,
        'destinatario': tomador,
        'itens': [{
            'codigo': _texto(inf, 'n:cLocIncid'),
            'descricao': descricao or 'Serviço prestado',
            'quantidade': 1.0,
            'valor_unitario': total,
            'valor_liquido': total,
        }],
        'totais': {
            'valor_nota': total,
            'valor_servicos': base_calculo or total,
            'base_calculo_iss': base_calculo,
            'aliquota_iss': _decimal(valores, 'n:pAliqAplic'),
            'valor_iss': valor_iss,
            # Retenção: o líquido vem menor que a base quando o ISS foi
            # retido na fonte. Comparar é mais confiável que procurar a
            # flag, que nem todo emissor preenche.
            'iss_retido': bool(base_calculo and valor_liquido
                               and valor_liquido < base_calculo),
        },
        # NFS-e não tem cronograma de vencimento no XML: o prazo vem do
        # contrato ou do boleto. Lista vazia sinaliza "à vista" para quem
        # aplicar o documento.
        'duplicatas': [],
        'informacoes_adicionais': _texto(inf, 'n:xInfComp'),
    }


def resumo_nfse(nfse):
    """Uma linha descrevendo a nota, para logs e mensagens."""
    return 'NFS-e %s — %s — R$ %.2f' % (
        nfse.get('numero') or '?',
        (nfse.get('emitente') or {}).get('nome') or '?',
        (nfse.get('totais') or {}).get('valor_nota') or 0.0,
    )


def detectar_tipo(xml):
    """Diz se o XML é NF-e, NFS-e ou desconhecido.

    Permite que o wizard aceite os dois formatos no mesmo botão, sem
    obrigar o usuário a escolher o tipo antes de enviar o arquivo.
    """
    if isinstance(xml, bytes):
        xml = xml.decode('utf-8', errors='replace')
    amostra = xml[:4000]
    if 'infNFSe' in amostra or 'sped.fazenda.gov.br/nfse' in amostra:
        return 'nfse'
    if 'infNFe' in amostra or 'portalfiscal.inf.br/nfe' in amostra:
        return 'nfe'
    return 'desconhecido'

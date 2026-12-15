# -*- coding: utf-8 -*-
"""
Parser de NF-e / NFC-e (layout 4.00) independente do Odoo.

Mantido sem qualquer import de Odoo para poder ser testado isoladamente e
reaproveitado fora do módulo. Toda a conversão para objetos Odoo acontece em
``mcp_nfe.py``.

Aceita tanto o XML de distribuição (``<nfeProc>`` com ``<protNFe>``) quanto o
XML "cru" (``<NFe>``), com ou sem declaração de namespace.
"""
import re
import xml.etree.ElementTree as ET
from decimal import Decimal, InvalidOperation

NFE_NS = 'http://www.portalfiscal.inf.br/nfe'

# Códigos de tPag (Meio de Pagamento) da NF-e 4.00 — usados só para exibição.
TPAG_LABELS = {
    '01': 'Dinheiro',
    '02': 'Cheque',
    '03': 'Cartão de Crédito',
    '04': 'Cartão de Débito',
    '05': 'Crédito Loja',
    '10': 'Vale Alimentação',
    '11': 'Vale Refeição',
    '12': 'Vale Presente',
    '13': 'Vale Combustível',
    '14': 'Duplicata Mercantil',
    '15': 'Boleto Bancário',
    '16': 'Depósito Bancário',
    '17': 'PIX Dinâmico',
    '18': 'Transferência Bancária / Carteira Digital',
    '19': 'Programa de Fidelidade / Cashback',
    '20': 'PIX Estático',
    '21': 'Crédito em Loja',
    '22': 'Pagamento Eletrônico não Informado',
    '90': 'Sem Pagamento',
    '99': 'Outros',
}


class NFeParseError(ValueError):
    """XML não reconhecido como NF-e válida."""


def _strip_namespaces(root):
    """Remove o namespace das tags para permitir busca por nome simples."""
    for el in root.iter():
        if isinstance(el.tag, str) and '}' in el.tag:
            el.tag = el.tag.split('}', 1)[1]
    return root


def _txt(node, path, default=''):
    """Texto de um subelemento, ou *default* se ausente/vazio."""
    if node is None:
        return default
    found = node.find(path)
    if found is None or found.text is None:
        return default
    return found.text.strip()


def _dec(node, path, default='0'):
    """Valor decimal de um subelemento. Nunca levanta exceção."""
    raw = _txt(node, path, default) or default
    try:
        return Decimal(raw)
    except (InvalidOperation, ValueError):
        return Decimal(default)


def _f(value):
    """Decimal -> float arredondado a 2 casas, para trafegar em JSON."""
    return float(round(Decimal(value), 2))


def _only_digits(value):
    return re.sub(r'\D', '', value or '')


def _date(value):
    """Extrai YYYY-MM-DD de um dhEmi (ISO com timezone) ou dEmi (data pura)."""
    if not value:
        return False
    return value[:10] or False


def parse_nfe(xml_content):
    """
    Converte o XML de uma NF-e num dicionário plano.

    Args:
        xml_content: str ou bytes com o conteúdo do XML.

    Returns:
        dict com chaves: chave, numero, serie, modelo, data_emissao,
        tipo_operacao, natureza_operacao, finalidade, emitente, destinatario,
        itens, totais, duplicatas, pagamentos, protocolo.

    Raises:
        NFeParseError: XML malformado ou sem elemento infNFe.
    """
    if isinstance(xml_content, bytes):
        xml_content = xml_content.decode('utf-8', errors='replace')
    xml_content = xml_content.strip()
    # Remove BOM e qualquer lixo antes da primeira tag.
    xml_content = xml_content.lstrip('\ufeff')
    idx = xml_content.find('<')
    if idx > 0:
        xml_content = xml_content[idx:]

    try:
        root = _strip_namespaces(ET.fromstring(xml_content))
    except ET.ParseError as exc:
        raise NFeParseError('XML inválido: %s' % exc) from exc

    inf = root.find('.//infNFe')
    if inf is None:
        raise NFeParseError(
            'Elemento <infNFe> não encontrado — o arquivo não parece ser uma NF-e.'
        )

    ide = inf.find('ide')
    emit = inf.find('emit')
    dest = inf.find('dest')
    total = inf.find('.//ICMSTot')
    cobr = inf.find('cobr')
    pag = inf.find('pag')
    transp = inf.find('transp')

    chave = _only_digits(inf.get('Id', ''))

    # tpNF: 0 = entrada (compra), 1 = saída (venda)
    tp_nf = _txt(ide, 'tpNF', '1')

    data = {
        'chave': chave,
        'numero': _txt(ide, 'nNF'),
        'serie': _txt(ide, 'serie'),
        'modelo': _txt(ide, 'mod'),
        'data_emissao': _date(_txt(ide, 'dhEmi') or _txt(ide, 'dEmi')),
        'data_saida_entrada': _date(_txt(ide, 'dhSaiEnt') or _txt(ide, 'dSaiEnt')),
        'tipo_operacao': 'entrada' if tp_nf == '0' else 'saida',
        'natureza_operacao': _txt(ide, 'natOp'),
        'finalidade': _txt(ide, 'finNFe', '1'),
        'emitente': _parse_pessoa(emit, is_emit=True),
        'destinatario': _parse_pessoa(dest, is_emit=False),
        'itens': _parse_itens(inf),
        'totais': _parse_totais(total, transp),
        'duplicatas': _parse_duplicatas(cobr),
        'pagamentos': _parse_pagamentos(pag),
        'informacoes_adicionais': _txt(inf.find('infAdic'), 'infCpl'),
        'protocolo': _txt(root.find('.//infProt'), 'nProt'),
    }
    return data


def _parse_pessoa(node, is_emit):
    """Extrai dados de emitente/destinatário, incluindo endereço."""
    if node is None:
        return {}
    ender = node.find('enderEmit' if is_emit else 'enderDest')
    cnpj = _only_digits(_txt(node, 'CNPJ'))
    cpf = _only_digits(_txt(node, 'CPF'))
    return {
        'cnpj': cnpj,
        'cpf': cpf,
        'documento': cnpj or cpf,
        'tipo_documento': 'CNPJ' if cnpj else ('CPF' if cpf else ''),
        'nome': _txt(node, 'xNome'),
        'fantasia': _txt(node, 'xFant'),
        'ie': _txt(node, 'IE'),
        'crt': _txt(node, 'CRT'),
        'logradouro': _txt(ender, 'xLgr'),
        'numero': _txt(ender, 'nro'),
        'complemento': _txt(ender, 'xCpl'),
        'bairro': _txt(ender, 'xBairro'),
        'municipio': _txt(ender, 'xMun'),
        'codigo_municipio': _txt(ender, 'cMun'),
        'uf': _txt(ender, 'UF'),
        'cep': _only_digits(_txt(ender, 'CEP')),
        'telefone': _txt(ender, 'fone'),
        'email': _txt(node, 'email'),
    }


def _parse_itens(inf):
    """Extrai as linhas de produto (<det>) com impostos por item."""
    itens = []
    for det in inf.findall('det'):
        prod = det.find('prod')
        imposto = det.find('imposto')
        icms_node = imposto.find('ICMS') if imposto is not None else None
        # ICMS vem dentro de um sub-elemento variável (ICMS00, ICMS20, ICMSSN102...)
        icms = list(icms_node)[0] if icms_node is not None and len(icms_node) else None

        v_prod = _dec(prod, 'vProd')
        v_desc = _dec(prod, 'vDesc')
        itens.append({
            'item': int(det.get('nItem', 0) or 0),
            'codigo': _txt(prod, 'cProd'),
            'ean': _txt(prod, 'cEAN'),
            'descricao': _txt(prod, 'xProd'),
            'ncm': _txt(prod, 'NCM'),
            'cest': _txt(prod, 'CEST'),
            'cfop': _txt(prod, 'CFOP'),
            'unidade': _txt(prod, 'uCom'),
            'quantidade': float(_dec(prod, 'qCom', '0')),
            'valor_unitario': float(_dec(prod, 'vUnCom', '0')),
            'valor_produto': _f(v_prod),
            'valor_desconto': _f(v_desc),
            'valor_liquido': _f(v_prod - v_desc),
            'valor_frete': _f(_dec(prod, 'vFrete')),
            'valor_seguro': _f(_dec(prod, 'vSeg')),
            'valor_outros': _f(_dec(prod, 'vOutro')),
            'icms_cst': _txt(icms, 'CST') or _txt(icms, 'CSOSN'),
            'icms_base': _f(_dec(icms, 'vBC')),
            'icms_aliquota': float(_dec(icms, 'pICMS', '0')),
            'icms_valor': _f(_dec(icms, 'vICMS')),
            'icms_st_valor': _f(_dec(icms, 'vICMSST')),
            'ipi_valor': _f(_dec(imposto.find('.//IPITrib') if imposto is not None else None, 'vIPI')),
            'pis_valor': _f(_dec(imposto.find('.//PIS') if imposto is not None else None, './/vPIS')),
            'cofins_valor': _f(_dec(imposto.find('.//COFINS') if imposto is not None else None, './/vCOFINS')),
        })
    return itens


def _parse_totais(total, transp=None):
    """Extrai o bloco <ICMSTot> — a base para fechar o valor da fatura."""
    if total is None:
        return {}
    modalidade_frete = _txt(transp, 'modFrete') if transp is not None else ''
    return {
        'valor_produtos': _f(_dec(total, 'vProd')),
        'valor_desconto': _f(_dec(total, 'vDesc')),
        'valor_frete': _f(_dec(total, 'vFrete')),
        'valor_seguro': _f(_dec(total, 'vSeg')),
        'valor_outros': _f(_dec(total, 'vOutro')),
        'valor_ipi': _f(_dec(total, 'vIPI')),
        'valor_ipi_devolvido': _f(_dec(total, 'vIPIDevol')),
        'valor_ii': _f(_dec(total, 'vII')),
        'valor_icms': _f(_dec(total, 'vICMS')),
        'valor_icms_st': _f(_dec(total, 'vST')),
        'valor_fcp_st': _f(_dec(total, 'vFCPST')),
        'base_icms': _f(_dec(total, 'vBC')),
        'valor_pis': _f(_dec(total, 'vPIS')),
        'valor_cofins': _f(_dec(total, 'vCOFINS')),
        'valor_total_tributos': _f(_dec(total, 'vTotTrib')),
        'valor_nota': _f(_dec(total, 'vNF')),
        'modalidade_frete': modalidade_frete,
    }


def _parse_duplicatas(cobr):
    """
    Extrai as duplicatas (<cobr><dup>) — o cronograma de vencimentos.

    Este é o bloco mais importante para contas a pagar/receber: é ele que
    define quantos títulos a nota gera e em que datas.
    """
    if cobr is None:
        return []
    dups = []
    for dup in cobr.findall('dup'):
        dups.append({
            'numero': _txt(dup, 'nDup'),
            'vencimento': _date(_txt(dup, 'dVenc')),
            'valor': _f(_dec(dup, 'vDup')),
        })
    return sorted(dups, key=lambda d: (d['vencimento'] or '9999-12-31', d['numero']))


def _parse_pagamentos(pag):
    """Extrai as formas de pagamento (<pag><detPag>)."""
    if pag is None:
        return []
    pagamentos = []
    for det in pag.findall('detPag'):
        tpag = _txt(det, 'tPag')
        pagamentos.append({
            'meio': tpag,
            'meio_descricao': TPAG_LABELS.get(tpag, 'Não identificado'),
            'valor': _f(_dec(det, 'vPag')),
            'indicador_pagamento': _txt(det, 'indPag'),
        })
    return pagamentos


def resumo_nfe(data):
    """Devolve uma linha-resumo legível da nota, para logs e confirmações."""
    emit = data.get('emitente', {}).get('nome', '?')
    totais = data.get('totais', {})
    return 'NF-e %s/%s — %s — R$ %s (%s)' % (
        data.get('numero') or '?',
        data.get('serie') or '?',
        emit,
        totais.get('valor_nota', 0),
        data.get('tipo_operacao', '?'),
    )

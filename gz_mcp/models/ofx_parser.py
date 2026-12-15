# -*- coding: utf-8 -*-
"""
Parser de extratos OFX, independente do Odoo.

Bancos brasileiros exportam OFX em dois dialetos incompatíveis:

* **OFX 1.x (SGML)** — tags sem fechamento (``<TRNAMT>-150.00``), cabeçalho em
  texto puro. É o formato dominante em Itaú, Bradesco, Banco do Brasil, Sicredi
  e Caixa.
* **OFX 2.x (XML)** — XML bem-formado de verdade.

Em vez de tentar um parser XML (que quebra no dialeto SGML), este módulo faz
varredura por tags via expressão regular, o que atende aos dois casos. É a
abordagem usada pelas bibliotecas maduras de OFX pela mesma razão.
"""
import re
from decimal import Decimal, InvalidOperation

# Captura <TAG>valor — parando na próxima tag. Serve para SGML e XML.
_TAG_RE = re.compile(r'<([A-Z0-9._]+)>([^<\r\n]*)', re.IGNORECASE)
_BLOCK_RE = re.compile(
    r'<STMTTRN>(.*?)(?:</STMTTRN>|(?=<STMTTRN>)|(?=</BANKTRANLIST>))',
    re.IGNORECASE | re.DOTALL,
)


class OFXParseError(ValueError):
    """Conteúdo não reconhecido como extrato OFX."""


def _clean(value):
    return (value or '').strip()


def _normalizar_numero(raw):
    """"1.234,56", "1234,56", "1,234.56", "-12.50" → texto que o Decimal lê.

    B14 (09/10/2026): trocar toda vírgula por ponto transformava
    "1.234,56" em "1.234.56", que o Decimal recusa — e o valor virava
    ZERO, sem erro. Regra: com ponto e vírgula, o separador decimal é o
    que vem por ÚLTIMO; só vírgula, ela é a decimal; vários pontos sem
    vírgula, são milhar."""
    raw = raw.replace(' ', '').replace('\xa0', '')
    if ',' in raw and '.' in raw:
        if raw.rfind(',') > raw.rfind('.'):
            raw = raw.replace('.', '').replace(',', '.')
        else:
            raw = raw.replace(',', '')
    elif ',' in raw:
        raw = raw.replace('.', '').replace(',', '.')
    elif raw.count('.') > 1:
        raw = raw.replace('.', '')
    return raw


def _dec(value, default='0'):
    raw = _normalizar_numero(_clean(value))
    if not raw:
        raw = default
    try:
        return Decimal(raw)
    except (InvalidOperation, ValueError):
        return Decimal(default)


def _ofx_date(value):
    """
    Converte data OFX (YYYYMMDD, YYYYMMDDHHMMSS, com ou sem [-3:BRT]) em
    YYYY-MM-DD. Devolve False se não conseguir interpretar.
    """
    raw = _clean(value)
    if not raw:
        return False
    raw = raw.split('[')[0].strip()
    digits = re.sub(r'\D', '', raw)
    if len(digits) < 8:
        return False
    return '%s-%s-%s' % (digits[0:4], digits[4:6], digits[6:8])


def _first(fields, *names):
    """Primeiro valor não-vazio dentre *names* no dicionário *fields*."""
    for name in names:
        value = _clean(fields.get(name.upper()))
        if value:
            return value
    return ''


def _tags_to_dict(chunk):
    """Converte um trecho de OFX num dict {TAG: valor}, primeira ocorrência."""
    result = {}
    for tag, value in _TAG_RE.findall(chunk):
        tag = tag.upper()
        value = _clean(value)
        if tag not in result and value:
            result[tag] = value
    return result


def parse_ofx(content):
    """
    Converte um extrato OFX num dicionário.

    Args:
        content: str ou bytes com o conteúdo do arquivo .ofx.

    Returns:
        dict com: banco, agencia, conta, tipo_conta, moeda, data_inicio,
        data_fim, saldo_final, saldo_data, transacoes (lista) e totais.

    Raises:
        OFXParseError: se nenhuma transação for encontrada.
    """
    if isinstance(content, bytes):
        # OFX brasileiro costuma vir em latin-1; utf-8 falha em acentos.
        # B14: cp1252 ANTES de latin-1. O latin-1 decodifica qualquer
        # byte, então nada depois dele era tentado — e o cp1252 (o do
        # Windows, de vários bancos) nunca era lido: travessão, aspas e
        # "€" viravam caracteres de controle.
        for encoding in ('utf-8', 'cp1252', 'latin-1'):
            try:
                content = content.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            content = content.decode('utf-8', errors='replace')

    if '<OFX' not in content.upper() and '<STMTTRN>' not in content.upper():
        raise OFXParseError(
            'Conteúdo não parece um arquivo OFX (nenhum bloco <OFX> ou <STMTTRN>).'
        )

    header = _tags_to_dict(content.split('<BANKTRANLIST>')[0])

    transacoes = []
    for bloco in _BLOCK_RE.findall(content):
        fields = _tags_to_dict(bloco)
        valor = _dec(_first(fields, 'TRNAMT'))
        data = _ofx_date(_first(fields, 'DTPOSTED', 'DTUSER', 'DTAVAIL'))
        if not data and valor == 0:
            continue
        memo = _first(fields, 'MEMO')
        name = _first(fields, 'NAME')
        # Muitos bancos jogam a contraparte em NAME e o histórico em MEMO;
        # outros usam só MEMO. Concatena sem duplicar.
        if name and memo and name.upper() not in memo.upper():
            descricao = '%s - %s' % (name, memo)
        else:
            descricao = memo or name or 'Lançamento sem descrição'
        transacoes.append({
            'id_unico': _first(fields, 'FITID'),
            'data': data,
            'tipo': _first(fields, 'TRNTYPE') or ('CREDIT' if valor >= 0 else 'DEBIT'),
            'valor': float(round(valor, 2)),
            'natureza': 'credito' if valor >= 0 else 'debito',
            'descricao': descricao,
            'contraparte': name,
            'memo': memo,
            'documento': _first(fields, 'CHECKNUM', 'REFNUM'),
        })

    if not transacoes:
        raise OFXParseError('Nenhuma transação (<STMTTRN>) encontrada no arquivo.')

    transacoes.sort(key=lambda t: (t['data'] or '', t['id_unico']))

    creditos = sum(t['valor'] for t in transacoes if t['valor'] > 0)
    debitos = sum(t['valor'] for t in transacoes if t['valor'] < 0)

    # LEDGERBAL/BALAMT é o saldo final; DTASOF a data de referência.
    saldo_bloco = content.upper().split('<LEDGERBAL>')
    saldo_fields = _tags_to_dict(saldo_bloco[1]) if len(saldo_bloco) > 1 else {}

    return {
        'banco': _first(header, 'BANKID', 'ORG', 'FI'),
        'agencia': _first(header, 'BRANCHID'),
        'conta': _first(header, 'ACCTID'),
        'tipo_conta': _first(header, 'ACCTTYPE'),
        'moeda': _first(header, 'CURDEF') or 'BRL',
        'data_inicio': _ofx_date(_first(header, 'DTSTART')) or transacoes[0]['data'],
        'data_fim': _ofx_date(_first(header, 'DTEND')) or transacoes[-1]['data'],
        'saldo_final': float(round(_dec(saldo_fields.get('BALAMT')), 2)),
        'saldo_data': _ofx_date(saldo_fields.get('DTASOF')),
        'transacoes': transacoes,
        'totais': {
            'quantidade': len(transacoes),
            'creditos': float(round(Decimal(creditos), 2)),
            'debitos': float(round(Decimal(debitos), 2)),
            'liquido': float(round(Decimal(creditos + debitos), 2)),
        },
    }

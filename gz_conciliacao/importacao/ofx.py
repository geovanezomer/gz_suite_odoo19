# -*- coding: utf-8 -*-
"""Parser de extratos OFX, puro (porte de ``gz_mcp/models/ofx_parser.py``).

Bancos brasileiros exportam OFX em dois dialetos incompatíveis:

* **OFX 1.x (SGML)** — elementos sem fechamento (``<TRNAMT>-150.00``),
  cabeçalho em texto puro (``OFXHEADER:100``).
* **OFX 2.x (XML)** — XML bem-formado.

Varredura por tags com expressão regular atende aos dois (um parser XML
quebra no SGML). Mesma abordagem do parser antigo, com o que ele não
tinha:

* ``DTSTART``/``DTEND`` lidos de verdade. O antigo procurava o período
  só no trecho ANTES de ``<BANKTRANLIST>``, mas as duas tags ficam DENTRO
  dele — o período declarado nunca era lido e caía sempre na primeira e
  na última transação.
* ``LEDGERBAL`` com ``None`` quando ausente (o antigo devolvia 0,00, que
  é indistinguível de saldo zero e quebraria a conferência de saldo).
  ``AVAILBAL`` lido.
* Última ``<STMTTRN>`` sem fechamento e sem ``</BANKTRANLIST>`` não é
  mais perdida.
* Valor ilegível RECUSA o arquivo. O antigo transformava em 0,00 sem
  erro: um lançamento de R$ 0,00 entrava no lugar do real.
* Entidades (``&amp;``) decodificadas no histórico.
* Valores em centavos inteiros e datas como ``datetime.date``.
"""
import html
import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from . import ErroImportacao, ExtratoArquivo, Transacao

# Captura <TAG>valor — parando na próxima tag ou no fim da linha.
_TAG_RE = re.compile(r'<([A-Z0-9._]+)>([^<\r\n]*)', re.IGNORECASE)
_BLOCK_RE = re.compile(
    r'<STMTTRN>(.*?)(?:</STMTTRN>|(?=<STMTTRN>)|(?=</BANKTRANLIST>)'
    r'|(?=<LEDGERBAL>)|(?=</STMTRS>)|(?=</CCSTMTRS>)|\Z)',
    re.IGNORECASE | re.DOTALL,
)
_BAL_RE = {
    nome: re.compile(
        r'<%s>(.*?)(?:</%s>|(?=<(?:LEDGERBAL|AVAILBAL|BALLIST)>)|(?=</STMTRS>)'
        r'|(?=</CCSTMTRS>)|\Z)' % (nome, nome),
        re.IGNORECASE | re.DOTALL)
    for nome in ('LEDGERBAL', 'AVAILBAL')
}
_ACCTFROM_RE = re.compile(
    r'<(?:BANK|CC)ACCTFROM>(.*?)(?:</(?:BANK|CC)ACCTFROM>|(?=<BANKTRANLIST>))',
    re.IGNORECASE | re.DOTALL)
_CENTAVO = Decimal('0.01')


class OFXParseError(ErroImportacao):
    """Conteúdo não reconhecido como extrato OFX (ou com dado ilegível)."""


def _clean(value):
    value = (value or '').strip()
    if '&' in value:
        value = html.unescape(value)
    return value


def _normalizar_numero(raw):
    """"1.234,56", "1234,56", "1,234.56", "-12.50" → texto que o Decimal lê.

    Igual ao antigo (B14, 09/10/2026): com ponto e vírgula, a decimal é o
    que vem por ÚLTIMO; só vírgula, ela é a decimal; vários pontos sem
    vírgula, são milhar.
    """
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


def para_centavos(raw):
    """Texto de valor OFX → centavos (int). ``None`` se ilegível ou vazio."""
    texto = _normalizar_numero(_clean(raw))
    if texto.startswith('+'):
        texto = texto[1:]
    if not texto:
        return None
    try:
        valor = Decimal(texto)
    except (InvalidOperation, ValueError):
        return None
    if not valor.is_finite():
        return None
    return int((valor.quantize(_CENTAVO, rounding=ROUND_HALF_UP) * 100))


def para_data(raw):
    """YYYYMMDD[HHMMSS[.XXX]][[-3:BRT]] → ``date``. ``None`` se ilegível."""
    raw = _clean(raw)
    if not raw:
        return None
    digits = re.sub(r'\D', '', raw.split('[')[0])
    if len(digits) < 8:
        return None
    try:
        return date(int(digits[0:4]), int(digits[4:6]), int(digits[6:8]))
    except ValueError:
        return None


def _first(fields, *names):
    for name in names:
        value = fields.get(name.upper())
        if value:
            return value
    return ''


def _tags_to_dict(chunk):
    """Trecho de OFX → {TAG: valor}, primeira ocorrência não vazia."""
    result = {}
    for tag, value in _TAG_RE.findall(chunk):
        tag = tag.upper()
        value = _clean(value)
        if tag not in result and value:
            result[tag] = value
    return result


def decodificar(content):
    """bytes → (texto, encoding). Ordem do antigo (B14): utf-8, cp1252, latin-1.

    cp1252 antes de latin-1 porque latin-1 decodifica QUALQUER byte: nada
    depois dele seria tentado, e travessão/aspas do Windows viravam
    caracteres de controle.
    """
    if isinstance(content, str):
        return content.lstrip('﻿'), 'str'
    if content.startswith(b'\xef\xbb\xbf'):
        content = content[3:]
    for encoding in ('utf-8', 'cp1252', 'latin-1'):
        try:
            return content.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    return content.decode('utf-8', errors='replace'), 'utf-8-replace'  # pragma: no cover


def _saldo(texto, nome):
    m = _BAL_RE[nome].search(texto)
    if not m:
        return None, None, None
    campos = _tags_to_dict(m.group(1))
    bruto = campos.get('BALAMT')
    centavos = para_centavos(bruto) if bruto else None
    aviso = None
    if bruto and centavos is None:
        aviso = '%s/BALAMT unreadable: %r' % (nome, bruto)
    return centavos, para_data(campos.get('DTASOF')), aviso


def parse_ofx(content):
    """Converte um extrato OFX (str ou bytes) em ``ExtratoArquivo``.

    Raises:
        OFXParseError: não é OFX; nenhuma transação; valor ou data
            ilegível numa transação; mais de uma conta no arquivo.
    """
    texto, encoding = decodificar(content)
    upper = texto.upper()
    if '<OFX' not in upper and '<STMTTRN>' not in upper:
        raise OFXParseError(
            'not_ofx',
            'Content does not look like an OFX file (no <OFX> or <STMTTRN> block).')

    contas = {_tags_to_dict(c).get('ACCTID', '') for c in _ACCTFROM_RE.findall(texto)}
    contas.discard('')
    if len(contas) > 1:
        raise OFXParseError(
            'multiple_accounts',
            'The OFX file contains statements of %s accounts (%s). '
            'Export one account per file.' % (len(contas), ', '.join(sorted(contas))),
            contas=sorted(contas))

    # Cabeçalho = tudo antes da 1ª transação. Inclui BANKACCTFROM e
    # também DTSTART/DTEND, que ficam dentro de <BANKTRANLIST>.
    pos = upper.find('<STMTTRN>')
    header = _tags_to_dict(texto[:pos] if pos >= 0 else texto)

    avisos = []
    transacoes = []
    for ordem, bloco in enumerate(_BLOCK_RE.findall(texto)):
        fields = _tags_to_dict(bloco)
        fitid = _first(fields, 'FITID')
        bruto_valor = _first(fields, 'TRNAMT')
        bruto_data = _first(fields, 'DTPOSTED', 'DTUSER', 'DTAVAIL')
        centavos = para_centavos(bruto_valor) if bruto_valor else 0
        data = para_data(bruto_data)
        if centavos is None:
            raise OFXParseError(
                'invalid_amount',
                'Transaction #%s (FITID %s): unreadable amount %r.'
                % (ordem + 1, fitid or '-', bruto_valor),
                ordem=ordem, fitid=fitid, valor=bruto_valor)
        if data is None:
            if centavos == 0:
                # Mesmo critério do antigo: bloco vazio/zerado é ignorado.
                avisos.append('Transaction #%s ignored: no date and zero amount.'
                              % (ordem + 1))
                continue
            raise OFXParseError(
                'invalid_date',
                'Transaction #%s (FITID %s): missing or invalid date %r.'
                % (ordem + 1, fitid or '-', bruto_data),
                ordem=ordem, fitid=fitid, data=bruto_data)
        memo = _first(fields, 'MEMO')
        name = _first(fields, 'NAME')
        # Contraparte em NAME e histórico em MEMO (ou só MEMO): concatena
        # sem duplicar — idêntico ao antigo.
        if name and memo and name.upper() not in memo.upper():
            historico = '%s - %s' % (name, memo)
        else:
            historico = memo or name or 'Lançamento sem descrição'
        transacoes.append(Transacao(
            ordem=ordem,
            data=data,
            centavos=centavos,
            historico=historico,
            fitid=fitid,
            tipo=_first(fields, 'TRNTYPE') or ('CREDIT' if centavos >= 0 else 'DEBIT'),
            contraparte=name,
            memo=memo,
            documento=_first(fields, 'CHECKNUM', 'REFNUM'),
        ))

    if not transacoes:
        raise OFXParseError('no_transactions',
                            'No transaction (<STMTTRN>) found in the file.')

    transacoes.sort(key=lambda t: (t.data, t.fitid, t.ordem))

    saldo_final, saldo_data, aviso = _saldo(texto, 'LEDGERBAL')
    if aviso:
        avisos.append(aviso)
    disponivel, disponivel_data, aviso = _saldo(texto, 'AVAILBAL')
    if aviso:
        avisos.append(aviso)
    if saldo_final is None:
        avisos.append('The file has no LEDGERBAL: closing balance cannot be checked.')

    dtstart = para_data(header.get('DTSTART'))
    dtend = para_data(header.get('DTEND'))
    return ExtratoArquivo(
        formato='ofx',
        transacoes=tuple(transacoes),
        banco=_first(header, 'BANKID', 'ORG', 'FI'),
        agencia=_first(header, 'BRANCHID'),
        conta=_first(header, 'ACCTID'),
        tipo_conta=_first(header, 'ACCTTYPE'),
        moeda=_first(header, 'CURDEF') or 'BRL',
        data_inicio=dtstart or transacoes[0].data,
        data_fim=dtend or transacoes[-1].data,
        periodo_declarado=bool(dtstart and dtend),
        saldo_final_centavos=saldo_final,
        saldo_data=saldo_data,
        saldo_disponivel_centavos=disponivel,
        saldo_disponivel_data=disponivel_data,
        encoding=encoding,
        avisos=tuple(avisos),
    )


def como_dict_legado(extrato):
    """``ExtratoArquivo`` no formato do ``parse_ofx`` antigo (gz_mcp).

    Para as pontes/MCP que ainda falam o dicionário antigo e para o teste
    de equivalência. Diferenças assumidas: ``data_inicio``/``data_fim``
    são os declarados (o antigo não os lia) e ``saldo_final`` é 0.0
    quando o arquivo não informa (como o antigo).
    """
    def iso(d):
        return d.isoformat() if d else False

    def reais(c):
        return float(Decimal(c or 0) / 100)

    totais = extrato.totais
    return {
        'banco': extrato.banco,
        'agencia': extrato.agencia,
        'conta': extrato.conta,
        'tipo_conta': extrato.tipo_conta,
        'moeda': extrato.moeda,
        'data_inicio': iso(extrato.data_inicio),
        'data_fim': iso(extrato.data_fim),
        'saldo_final': reais(extrato.saldo_final_centavos),
        'saldo_data': iso(extrato.saldo_data),
        'transacoes': [{
            'id_unico': t.fitid,
            'data': iso(t.data),
            'tipo': t.tipo,
            'valor': reais(t.centavos),
            'natureza': t.natureza,
            'descricao': t.historico,
            'contraparte': t.contraparte,
            'memo': t.memo,
            'documento': t.documento,
        } for t in extrato.transacoes],
        'totais': {
            'quantidade': totais['quantidade'],
            'creditos': reais(totais['creditos_centavos']),
            'debitos': reais(totais['debitos_centavos']),
            'liquido': reais(totais['liquido_centavos']),
        },
    }

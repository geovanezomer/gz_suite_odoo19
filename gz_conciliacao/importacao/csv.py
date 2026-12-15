# -*- coding: utf-8 -*-
"""Leitor de extrato CSV com mapeamento de colunas, puro.

Mapeamento (todas as chaves opcionais; o que faltar é detectado)::

    {
        'data': 'Data' | 0,              # nome do título ou índice (0-based)
        'historico': 'Histórico' | 1,
        'valor': 'Valor (R$)' | 3,       # OU débito + crédito:
        'debito': 'Débito', 'credito': 'Crédito',
        'documento': 'Documento' | 2,
        'formato_data': '%d/%m/%Y',
        'decimal': ',' | '.',
        'separador': ';' | ',' | '\\t' | '|',
        'linhas_cabecalho': 3,           # linhas NÃO-dados no topo, INCLUINDO a dos títulos
        'encoding': 'latin-1',
    }

O que o extrato brasileiro real traz e o importador genérico do kit não
aguentava (ver ``gz_financeiro_br/models/import_bank_statement.py``):
latin-1, ``;`` como separador, linhas de identificação ANTES dos títulos
(``AGENCIA;"3339";CONTA;"130050968"``) e "141.635,98" com ponto de milhar.
Aqui tudo isso é detectado, e cada linha ruim vira um ``ErroLinha``
legível em vez de derrubar o arquivo ou virar zero calado.

Linhas cujo histórico começa com SALDO (SALDO ANTERIOR, SALDO DO DIA...)
são saldo, não transação: ignoradas e contadas em ``avisos``.
"""
import csv as _csv
import io
import re
import unicodedata
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from . import ErroImportacao, ErroLinha, ExtratoArquivo, Transacao

__all__ = ['parse_csv', 'ErroCSV']

SEPARADORES = (';', '\t', '|', ',')
FORMATOS_DATA = ('%d/%m/%Y', '%d/%m/%y', '%Y-%m-%d', '%d-%m-%Y', '%d.%m.%Y', '%Y/%m/%d')
_PALAVRAS_TITULO = ('DATA', 'HISTORICO', 'DESCRICAO', 'VALOR', 'LANCAMENTO',
                    'DEBITO', 'CREDITO', 'DOCUMENTO', 'SALDO')
_SALDO_RE = re.compile(r'^S\s?A\s?L\s?D\s?O\b')
_CENTAVO = Decimal('0.01')


class ErroCSV(ErroImportacao):
    """Arquivo CSV recusado por inteiro (não é CSV, títulos ou mapeamento)."""


def _norm(texto):
    texto = unicodedata.normalize('NFKD', texto or '')
    texto = ''.join(c for c in texto if not unicodedata.combining(c)).upper()
    return ' '.join(re.sub(r'[^A-Z0-9]+', ' ', texto).split())


def _decodificar(bruto, encoding=None):
    if isinstance(bruto, str):
        return bruto.lstrip('﻿'), 'str'
    tentativas = (encoding,) if encoding else ('utf-8-sig', 'cp1252', 'latin-1')
    for enc in tentativas:
        try:
            return bruto.decode(enc), enc
        except (UnicodeDecodeError, LookupError):
            continue
    raise ErroCSV('csv_encoding', 'The file is not valid %s text.' % encoding,
                  encoding=encoding)


def _celulas(linha, sep):
    return next(_csv.reader([linha], delimiter=sep), [])


def _detectar_separador(linha):
    melhor, n_melhor = None, 1
    for sep in SEPARADORES:
        n = len(_celulas(linha, sep))
        if n > n_melhor:
            melhor, n_melhor = sep, n
    return melhor


def _parece_titulo(linha):
    n = _norm(linha)
    return sum(1 for p in _PALAVRAS_TITULO if p in n) >= 2


def _achar_coluna(titulos, ref, rotulo):
    """Resolve nome/índice do mapeamento → índice. ``None`` se ``ref`` vazio."""
    if ref is None or ref == '':
        return None
    if isinstance(ref, int):
        if ref < 0 or (titulos and ref >= len(titulos)):
            raise ErroCSV('csv_column_index', 'Column index %s for "%s" is out of range.'
                          % (ref, rotulo), campo=rotulo, coluna=ref)
        return ref
    alvo = _norm(ref)
    for i, t in enumerate(titulos):
        if _norm(t) == alvo:
            return i
    raise ErroCSV('csv_column_missing', 'Column "%s" (for "%s") not found. Columns: %s'
                  % (ref, rotulo, ', '.join(titulos)), campo=rotulo, coluna=ref,
                  colunas=list(titulos))


def _auto_colunas(titulos):
    """Adivinha as colunas pelos títulos. Só preenche o que reconhece."""
    achadas = {}
    normas = [_norm(t) for t in titulos]

    def primeira(teste):
        for i, n in enumerate(normas):
            if i not in achadas.values() and teste(n):
                return i
        return None

    regras = (
        ('data', lambda n: n.startswith('DATA') or n == 'DT'),
        ('valor', lambda n: 'VALOR' in n and 'SALDO' not in n),
        ('debito', lambda n: n.startswith('DEBITO') or n.startswith('SAIDA')),
        ('credito', lambda n: n.startswith('CREDITO') or n.startswith('ENTRADA')),
        ('documento', lambda n: 'DOCUMENTO' in n or n in ('DOC', 'N DOC', 'NUM DOC')),
        ('historico', lambda n: any(p in n for p in ('HISTORICO', 'DESCRICAO', 'DETALHE', 'MEMO'))
                                or n in ('LANCAMENTO', 'LANCAMENTOS')),
    )
    for campo, teste in regras:
        i = primeira(teste)
        if i is not None:
            achadas[campo] = i
    return achadas


def _detectar_decimal(amostras):
    virgula = ponto = 0
    for s in amostras:
        s = s.strip()
        m = re.search(r'([.,])(\d{1,2})\s*[-)]?\s*[DC]?$', s, re.IGNORECASE)
        if not m:
            continue
        if m.group(1) == ',':
            virgula += 1
        else:
            # "1.234" (milhar sem centavos) não decide; "12.50" decide.
            ponto += 1
    if ponto and not virgula:
        return '.'
    return ','  # padrão brasileiro, e o que decide quando há vírgula


def _so_data(texto):
    """'10/09/2026 14:32' ou '2026-09-10T14:32' → só a parte da data."""
    texto = (texto or '').strip()
    return re.split(r'[ T]', texto, maxsplit=1)[0] if texto else ''


def _detectar_formato_data(amostras):
    amostras = [_so_data(a) for a in amostras if a and a.strip()]
    for fmt in FORMATOS_DATA:
        try:
            for a in amostras:
                datetime.strptime(a, fmt)
            if amostras:
                return fmt
        except ValueError:
            continue
    return None


def _valor_centavos(bruto, decimal):
    """Texto → centavos ou (None, motivo)."""
    s = (bruto or '').strip().replace('\xa0', ' ')
    s = re.sub(r'(?i)R\$', '', s).strip()
    if not s:
        return None, 'empty'
    negativo = False
    m = re.match(r'(?i)^(.*?)\s*([DC])$', s)
    if m and m.group(1):
        s, negativo = m.group(1).strip(), m.group(2).upper() == 'D'
    if s.startswith('(') and s.endswith(')'):
        s, negativo = s[1:-1].strip(), True
    if s.endswith('-'):
        s, negativo = s[:-1].strip(), not negativo
    if s.startswith('-'):
        s, negativo = s[1:].strip(), not negativo
    elif s.startswith('+'):
        s = s[1:].strip()
    s = s.replace(' ', '')
    if decimal == ',':
        s = s.replace('.', '').replace(',', '.')
    else:
        s = s.replace(',', '')
    if not re.fullmatch(r'\d+(\.\d+)?', s):
        return None, 'invalid'
    if '.' in s and len(s.split('.')[1]) > 2:
        return None, 'too_many_decimals'
    try:
        valor = Decimal(s)
    except InvalidOperation:  # pragma: no cover - a regex já filtra
        return None, 'invalid'
    centavos = int(valor.quantize(_CENTAVO, rounding=ROUND_HALF_UP) * 100)
    return (-centavos if negativo else centavos), None


_MSG_VALOR = {
    'invalid': 'unreadable amount %r',
    'too_many_decimals': 'amount %r has more than 2 decimal places: check the decimal separator',
}


def _conta_do_preambulo(linhas, sep):
    """AGENCIA;"3339";CONTA;"130050968" → ('3339', '130050968')."""
    agencia = conta = ''
    for linha in linhas:
        cel = [c.strip() for c in _celulas(linha, sep)]
        for i, c in enumerate(cel[:-1]):
            n = _norm(c)
            if n.startswith('AGENCIA') and not agencia:
                agencia = cel[i + 1]
            elif n.startswith('CONTA') and not conta:
                conta = cel[i + 1]
    return agencia, conta


def parse_csv(conteudo, mapeamento=None):
    """Lê o CSV (str ou bytes) → ``ExtratoArquivo`` (``formato='csv'``).

    Linhas com problema NÃO derrubam o arquivo: vão para ``erros`` (tupla de
    ``ErroLinha`` com número da linha, coluna e motivo) e ficam fora de
    ``transacoes``. O importador deve recusar importar enquanto houver
    erros, ou pedir confirmação explícita.

    ``mapeamento`` do resultado traz o que foi usado/detectado, pronto para
    salvar no diário e reutilizar.

    Raises:
        ErroCSV: arquivo vazio, títulos não encontrados, coluna do
            mapeamento inexistente, mapeamento sem data ou sem valor.
    """
    mapa = dict(mapeamento or {})
    texto, encoding = _decodificar(conteudo, mapa.get('encoding'))
    linhas = texto.splitlines()
    if not any(l.strip() for l in linhas):
        raise ErroCSV('csv_empty', 'The file is empty.')

    # ---- títulos ---------------------------------------------------------
    n_cab = mapa.get('linhas_cabecalho')
    usa_nomes = any(isinstance(mapa.get(k), str) and mapa.get(k)
                    for k in ('data', 'historico', 'valor', 'debito', 'credito', 'documento'))
    if n_cab is None:
        n_cab = 0
        for i, linha in enumerate(linhas[:30]):
            if _parece_titulo(linha):
                n_cab = i + 1
                break
        else:
            so_indices = 'data' in mapa and not usa_nomes
            if not so_indices:
                raise ErroCSV('csv_header_not_found',
                              'Column titles not found in the first 30 lines. '
                              'Map the columns by index and set "linhas_cabecalho".')
    n_cab = int(n_cab)
    linha_titulo = linhas[n_cab - 1] if n_cab > 0 else ''

    sep = mapa.get('separador') or _detectar_separador(
        linha_titulo or next((l for l in linhas if l.strip()), ''))
    if not sep:
        raise ErroCSV('csv_separator', 'Could not detect the column separator. '
                      'Set "separador" (";", ",", tab or "|").')

    titulos = [t.strip() for t in _celulas(linha_titulo, sep)] if linha_titulo else []
    auto = _auto_colunas(titulos) if titulos else {}
    col = {}
    for campo in ('data', 'historico', 'valor', 'debito', 'credito', 'documento'):
        if campo in mapa and mapa[campo] not in (None, ''):
            col[campo] = _achar_coluna(titulos, mapa[campo], campo)
        elif campo in auto:
            col[campo] = auto[campo]
    # Valor único e débito/crédito são excludentes; o explícito manda.
    if 'valor' in col and ('debito' in mapa or 'credito' in mapa):
        col.pop('valor')
    elif 'valor' in col and 'valor' not in mapa:
        if 'debito' in col and 'credito' in col and 'valor' in auto:
            col.pop('debito')
            col.pop('credito')
    if 'data' not in col:
        raise ErroCSV('csv_mapping_incomplete', 'Date column not identified. Columns: %s'
                      % ', '.join(titulos), campo='data', colunas=titulos)
    if 'valor' not in col and not ('debito' in col and 'credito' in col):
        raise ErroCSV('csv_mapping_incomplete',
                      'Amount column not identified (map "valor" or "debito" + "credito"). '
                      'Columns: %s' % ', '.join(titulos), campo='valor', colunas=titulos)

    # ---- dados -----------------------------------------------------------
    corpo = '\n'.join(linhas[n_cab:])
    leitor = _csv.reader(io.StringIO(corpo), delimiter=sep)
    linhas_dados = []
    fim_anterior = 0
    for cel in leitor:
        inicio = n_cab + fim_anterior + 1        # 1-based no arquivo
        fim_anterior = leitor.line_num
        linhas_dados.append((inicio, [c.strip() for c in cel]))

    def cel(row, campo):
        i = col.get(campo)
        return row[i] if i is not None and i < len(row) else ''

    valores_amostra = [cel(r, c) for _n, r in linhas_dados for c in ('valor', 'debito', 'credito')
                       if cel(r, c)]
    decimal = mapa.get('decimal') or _detectar_decimal(valores_amostra)
    if decimal not in (',', '.'):
        raise ErroCSV('csv_decimal', 'Decimal separator must be "," or ".".', decimal=decimal)
    formato = mapa.get('formato_data') or _detectar_formato_data(
        [cel(r, 'data') for _n, r in linhas_dados
         if cel(r, 'data') and not _SALDO_RE.match(_norm(cel(r, 'historico')))][:50]) or '%d/%m/%Y'

    transacoes, erros = [], []
    ignoradas_saldo = 0
    precisa = max(col.values()) + 1
    for n_linha, row in linhas_dados:
        if not any(row):
            continue
        historico = cel(row, 'historico')
        if _SALDO_RE.match(_norm(historico)):
            ignoradas_saldo += 1
            continue
        conteudo_linha = sep.join(row)[:200]
        if len(row) < precisa:
            erros.append(ErroLinha(n_linha, 'csv_too_few_columns',
                                   'expected at least %s columns, found %s' % (precisa, len(row)),
                                   conteudo=conteudo_linha))
            continue
        bruto_data = cel(row, 'data')
        try:
            data = datetime.strptime(_so_data(bruto_data), formato).date()
        except ValueError:
            erros.append(ErroLinha(n_linha, 'csv_invalid_date',
                                   'invalid date %r (expected format %s)' % (bruto_data, formato),
                                   coluna=titulos[col['data']] if titulos else str(col['data']),
                                   conteudo=conteudo_linha))
            continue

        if 'valor' in col:
            centavos, motivo = _valor_centavos(cel(row, 'valor'), decimal)
            nome_col = titulos[col['valor']] if titulos else str(col['valor'])
            if motivo == 'empty':
                erros.append(ErroLinha(n_linha, 'csv_missing_amount', 'empty amount',
                                       coluna=nome_col, conteudo=conteudo_linha))
                continue
            if motivo:
                erros.append(ErroLinha(n_linha, 'csv_invalid_amount',
                                       _MSG_VALOR[motivo] % cel(row, 'valor'),
                                       coluna=nome_col, conteudo=conteudo_linha))
                continue
        else:
            partes = {}
            falhou = False
            for campo in ('debito', 'credito'):
                c, motivo = _valor_centavos(cel(row, campo), decimal)
                if motivo and motivo != 'empty':
                    erros.append(ErroLinha(n_linha, 'csv_invalid_amount',
                                           _MSG_VALOR[motivo] % cel(row, campo),
                                           coluna=titulos[col[campo]] if titulos else str(col[campo]),
                                           conteudo=conteudo_linha))
                    falhou = True
                    break
                partes[campo] = abs(c) if c else 0
            if falhou:
                continue
            if partes['debito'] and partes['credito']:
                erros.append(ErroLinha(n_linha, 'csv_debit_and_credit',
                                       'both debit and credit are filled', conteudo=conteudo_linha))
                continue
            if not partes['debito'] and not partes['credito']:
                erros.append(ErroLinha(n_linha, 'csv_missing_amount',
                                       'debit and credit are both empty or zero',
                                       conteudo=conteudo_linha))
                continue
            centavos = partes['credito'] - partes['debito']

        transacoes.append(Transacao(
            ordem=len(transacoes),
            data=data,
            centavos=centavos,
            historico=historico or 'Lançamento sem descrição',
            fitid='',
            tipo='CREDIT' if centavos >= 0 else 'DEBIT',
            documento=cel(row, 'documento'),
            linha=n_linha,
        ))

    if not transacoes and not erros:
        raise ErroCSV('csv_no_transactions', 'No transaction found in the file.')

    avisos = []
    if ignoradas_saldo:
        avisos.append('%s balance line(s) (SALDO ...) ignored.' % ignoradas_saldo)
    agencia, conta = _conta_do_preambulo(linhas[:max(n_cab - 1, 0)], sep)
    transacoes.sort(key=lambda t: (t.data, t.ordem))

    efetivo = {
        'separador': sep, 'decimal': decimal, 'formato_data': formato,
        'linhas_cabecalho': n_cab, 'encoding': encoding if encoding != 'str' else None,
    }
    for campo, i in col.items():
        efetivo[campo] = titulos[i] if titulos and titulos[i] else i
    return ExtratoArquivo(
        formato='csv',
        transacoes=tuple(transacoes),
        agencia=agencia,
        conta=conta,
        data_inicio=transacoes[0].data if transacoes else None,
        data_fim=transacoes[-1].data if transacoes else None,
        encoding=encoding,
        avisos=tuple(avisos),
        erros=tuple(erros),
        mapeamento=efetivo,
    )

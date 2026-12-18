# -*- coding: utf-8 -*-
"""Importador de extratos (T7): prévia, importação e desfazer — a camada ORM fina.

Quem lê o arquivo e classifica as duplicatas é o pacote PURO
``importacao/`` (T2). Aqui só se faz o que precisa do banco:

* buscar as linhas já gravadas no diário (janela de datas do arquivo) e
  entregar a ``dedupe.classificar`` — os três níveis de D9:
  (1) sha256 do arquivo contra ``gzc.importacao`` (índice parcial da T3),
  (2) FITID, (3) data + centavos por CONTAGEM;
* criar UM ``account.bank.statement`` por arquivo, com
  ``balance_end_real`` = LEDGERBAL e o arquivo anexado, deixando o núcleo
  calcular ``balance_start``/``is_complete``/``is_valid``;
* gravar ``gzc.importacao`` (trilha) e disparar o cron de sugestões.

Fluxo (decisao_admin §2.4)::

    previa(env, journal, nome, conteudo) -> {token, ...}     # nada gravado além do anexo temporário
    importar(env, token, forcar_indices, chave) -> {...}     # idempotente por token + chave
    desfazer(env, importacao, chave) -> {...}                # só sem linha conciliada

TOKEN
=====
``"<id do ir.attachment>:<sha256>"``. O anexo temporário tem
``res_model='gzc.importacao'`` e ``res_id=0``: pela regra de acesso do
``ir.attachment``, anexo sem registro só é legível por quem o criou (ou
pelo sistema) — então o token de um usuário não serve para outro, sem
``sudo``. Validade: ``VALIDADE_TOKEN``; o cron diário
``gzc.importacao._cron_gzc_limpar_temporarios`` apaga os vencidos.

IDEMPOTÊNCIA
============
Ao importar, o anexo temporário vira o anexo da ``gzc.importacao``
(``res_id`` = id da importação) e guarda a ``chave`` na descrição. Repetir
``importar`` com o mesmo token e a mesma chave devolve o mesmo resultado
com ``repetida=True``; com outra chave, é uma segunda importação do mesmo
arquivo e cai na recusa por sha256. Em conflito de serialização o Odoo
repete a requisição inteira (até 5×) numa transação nova: como tudo é uma
transação só, a repetição recomeça do zero.

MENSAGENS
=========
O pacote puro devolve erros com ``codigo`` estável e texto em inglês.
Aqui cada código vira uma mensagem com ``env._()`` (fonte em inglês,
pt_BR pelo .po — regra da suíte).
"""
import json
import logging
from datetime import date, timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tools.misc import format_date, formatLang

from odoo.addons.gz_conciliacao.importacao import ErroImportacao
from odoo.addons.gz_conciliacao.importacao import csv as gzc_csv
from odoo.addons.gz_conciliacao.importacao import dedupe, ofx

_logger = logging.getLogger(__name__)

#: Validade do token da prévia (decisao_admin §2.4: 30 min).
VALIDADE_TOKEN = timedelta(minutes=30)
#: Prefixo do nome do anexo temporário (o cron só apaga o que tem este prefixo).
PREFIXO_TEMPORARIO = 'gzc_tmp_'
#: Cron de sugestões (T9). Pode não existir enquanto a T9 não for instalada.
XMLID_CRON_SUGERIR = 'gz_conciliacao.gzc_cron_sugerir_pendentes'
#: Grupo mínimo para importar.
GRUPO_OPERADOR = 'gz_conciliacao.group_gzc_operador'
#: Data-sentinela para linha cancelada que só participa do nível FITID.
_DATA_FORA = date(1900, 1, 1)


# ---------------------------------------------------------------------------
# Mensagens por código
# ---------------------------------------------------------------------------
def _num(env, valor):
    """Amount in the user's language (1.234,56 in pt_BR), as the rest of the screen shows it."""
    return formatLang(env, valor) if isinstance(valor, (int, float)) and not isinstance(valor, bool) else valor


def _data(env, valor):
    return format_date(env, valor) if valor else valor


def _mensagem_erro(env, codigo, params=None, original=''):
    """Traduz o ``codigo`` de um erro do pacote puro (ou deste serviço)."""
    p = dict(params or {})
    if codigo == 'not_ofx':
        return env._("The file is not a valid OFX statement. Export the statement again in OFX "
                 "(Money/Quicken) format or use CSV.")
    if codigo == 'multiple_accounts':
        return env._("The OFX file has statements of more than one account (%(contas)s). "
                 "Export one file per account.", contas=', '.join(p.get('contas') or []))
    if codigo == 'invalid_amount':
        return env._("Transaction #%(n)s has an unreadable amount (%(valor)s). The file was not "
                 "imported: export it again.", n=(p.get('ordem') or 0) + 1, valor=p.get('valor') or '')
    if codigo == 'invalid_date':
        return env._("Transaction #%(n)s has a missing or invalid date (%(data)s). The file was not "
                 "imported: export it again.", n=(p.get('ordem') or 0) + 1, data=p.get('data') or '')
    if codigo == 'no_transactions':
        return env._("The file has no transactions. Check the period you exported.")
    if codigo == 'csv_empty':
        return env._("The CSV file is empty. Export the statement again and choose the new file.")
    if codigo == 'csv_encoding':
        return env._("The CSV file encoding could not be read. Save it as UTF-8 or Latin-1.")
    if codigo == 'csv_header_not_found':
        return env._("Column titles were not found in the first 30 lines. Map the columns by "
                 "position and set the number of header lines.")
    if codigo == 'csv_separator':
        return env._("The column separator could not be detected. Choose ';', ',', tab or '|'.")
    if codigo == 'csv_mapping_incomplete':
        return env._("The %(campo)s column was not identified. Map it manually. Columns found: "
                 "%(colunas)s.", campo=p.get('campo') or '',
                 colunas=', '.join(str(c) for c in (p.get('colunas') or [])))
    if codigo in ('csv_column_missing', 'csv_column_index'):
        return env._("A mapped column does not exist in the file. Review the column mapping. "
                 "(%(detalhe)s)", detalhe=original)
    if codigo == 'csv_decimal':
        return env._("The decimal separator must be ',' or '.'. Choose one of them.")
    if codigo == 'csv_no_transactions':
        return env._("No transaction was found in the CSV file. Check the file and the column "
                     "mapping.")
    # Erros de linha do CSV (ErroLinha): o detalhe técnico vai junto.
    if codigo == 'csv_too_few_columns':
        return env._("Line %(linha)s: fewer columns than expected.", linha=p.get('linha'))
    if codigo == 'csv_invalid_date':
        return env._("Line %(linha)s: invalid date (%(detalhe)s).", linha=p.get('linha'), detalhe=original)
    if codigo == 'csv_missing_amount':
        return env._("Line %(linha)s: amount is empty.", linha=p.get('linha'))
    if codigo == 'csv_invalid_amount':
        return env._("Line %(linha)s: unreadable amount (%(detalhe)s).", linha=p.get('linha'), detalhe=original)
    if codigo == 'csv_debit_and_credit':
        return env._("Line %(linha)s: both debit and credit are filled.", linha=p.get('linha'))
    # Deste serviço
    if codigo == 'already_imported':
        return env._("This file was already imported into journal %(diario)s on %(data)s by %(usuario)s. "
                 "Undo that import first if you really need to import it again.",
                 diario=p.get('diario'), data=p.get('data'), usuario=p.get('usuario'))
    if codigo == 'account_mismatch':
        return env._("The file is from account %(arquivo)s but journal %(diario)s is account %(conta)s. "
                 "Check that you chose the right journal before importing.",
                 arquivo=p.get('arquivo'), diario=p.get('diario'), conta=p.get('conta'))
    if codigo == 'account_unknown':
        return env._("Journal %(diario)s has no bank account number: the file account (%(arquivo)s) "
                 "could not be checked. Set the bank account on the journal.",
                 diario=p.get('diario'), arquivo=p.get('arquivo') or '-')
    if codigo == 'currency_mismatch':
        return env._("The file currency (%(arquivo)s) is not the journal currency (%(diario)s). "
                     "Choose the right journal or export the file in its currency.",
                 arquivo=p.get('arquivo'), diario=p.get('diario'))
    if codigo == 'no_closing_balance':
        return env._("The file has no closing balance (LEDGERBAL): the statement balance cannot be checked.")
    if codigo == 'balance_mismatch':
        return env._("After the import the system balance would be %(previsto)s but the bank says "
                 "%(banco)s (difference %(diferenca)s). A transaction may be missing or duplicated.",
                 previsto=_num(env, p.get('previsto')), banco=_num(env, p.get('banco')),
                 diferenca=_num(env, p.get('diferenca')))
    if codigo == 'gap':
        return env._("No statement covers %(de)s to %(ate)s (%(dias)s days) between the last import "
                 "and this file. Import that period too.", de=_data(env, p.get('de')), ate=_data(env, p.get('ate')),
                 dias=p.get('dias'))
    if codigo == 'rows_with_errors':
        return env._("%(n)s line(s) of the file have errors. Fix the file or confirm importing "
                 "while skipping them.", n=p.get('n'))
    if codigo == 'rows_skipped':
        return env._("%(n)s line(s) with errors were skipped at the user's request.", n=p.get('n'))
    if codigo == 'parser_warning':
        return original
    return original or codigo


def _erro_linha_dict(env, erro):
    return {
        'codigo': erro.codigo,
        'mensagem': _mensagem_erro(env, erro.codigo, {'linha': erro.linha}, erro.mensagem),
        'linha': erro.linha,
        'coluna': erro.coluna,
        'conteudo': erro.conteudo,
    }


# ---------------------------------------------------------------------------
# Auxiliares
# ---------------------------------------------------------------------------
def _so_digitos(texto):
    return ''.join(c for c in (texto or '') if c.isdigit())


def conta_confere(conta_arquivo, conta_diario):
    """A conta do arquivo é a do diário? True / False / None (não dá para afirmar).

    Porte de ``gz_mcp.mcp_banco._gz_conta_bate``: o Santander traz ACCTID
    com agência e conta grudadas ("0001012345678") e o diário guarda
    "01234567-8". Normaliza os dois e casa por SUFIXO com ≥5 dígitos —
    substring casaria "8764" com a conta de outra empresa.
    """
    arquivo = _so_digitos(conta_arquivo)
    diario = _so_digitos(conta_diario)
    if not arquivo or not diario:
        return None
    menor, maior = sorted((arquivo, diario), key=len)
    return len(menor) >= 5 and maior.endswith(menor)


def _reais(centavos):
    return None if centavos is None else round(centavos / 100.0, 2)


def _iso(d):
    return fields.Date.to_string(d) if d else None


def _checar_grupo(env):
    if not env.user.has_group(GRUPO_OPERADOR):
        raise AccessError(env._(
            "You need the Bank Reconciliation / Operator group to import statements. "
            "Ask your manager to grant it."))


def _resolver_diario(env, journal):
    """Diário legível pelo usuário nas empresas marcadas, ou AccessError."""
    if isinstance(journal, int):
        journal = env['account.journal'].browse(journal)
    journal = journal.with_env(env)
    if not journal.exists():
        raise UserError(env._("The journal does not exist anymore. Reload the page."))
    journal.check_access('read')
    if journal.company_id not in env.companies:
        raise AccessError(env._(
            "Journal %(diario)s belongs to %(empresa)s, which is not selected. Select the company "
            "in the company switcher (or ask for access to it).",
            diario=journal.display_name, empresa=journal.company_id.name))
    if journal.type not in ('bank', 'cash', 'credit'):
        raise UserError(env._(
            "Journal %(diario)s is not a bank, cash or credit card journal. Choose the bank "
            "account the statement belongs to.",
            diario=journal.display_name))
    return journal.with_company(journal.company_id)


def _detectar_formato(nome, conteudo):
    nome = (nome or '').lower()
    if nome.endswith('.ofx'):
        return 'ofx'
    if nome.endswith(('.csv', '.txt')):
        return 'csv'
    inicio = conteudo[:2048].upper() if isinstance(conteudo, (bytes, bytearray)) else b''
    return 'ofx' if (b'OFXHEADER' in inicio or b'<OFX' in inicio) else 'csv'


def _ler(formato, conteudo, mapeamento):
    if formato == 'ofx':
        return ofx.parse_ofx(conteudo)
    return gzc_csv.parse_csv(conteudo, mapeamento or None)


def _existentes(journal, extrato):
    """Linhas do diário na janela de datas das transações, como ``dedupe.Existente``.

    Linha cancelada não conta para a chave (data + valor): a transação foi
    rejeitada e reimportar deve trazê-la. Mas o FITID dela ainda ocupa o
    ``UniqueIndex(journal_id, gzc_fitid)``: entra só com a data-sentinela,
    que nunca casa por chave.
    """
    StLine = journal.env['account.bank.statement.line']
    transacoes = extrato.transacoes
    if not transacoes:
        return []
    datas = [t.data for t in transacoes]
    linhas = StLine.search_fetch(
        [('journal_id', '=', journal.id),
         ('date', '>=', min(datas)), ('date', '<=', max(datas))],
        ['date', 'amount', 'payment_ref', 'gzc_fitid', 'state'],
        order='internal_index, id')
    fitids = {t.fitid for t in transacoes if t.fitid}
    fora = StLine.browse()
    if fitids:
        fora = StLine.search_fetch(
            [('journal_id', '=', journal.id), ('gzc_fitid', 'in', list(fitids)),
             ('id', 'not in', linhas.ids)],
            ['gzc_fitid'])
    moeda = journal.currency_id or journal.company_id.currency_id
    resultado = []
    for linha in linhas:
        if linha.state == 'cancel':
            if linha.gzc_fitid:
                resultado.append(dedupe.Existente(linha.gzc_fitid, _DATA_FORA, 0, '', linha.id))
            continue
        centavos = int(round(moeda.round(linha.amount) * 100))
        resultado.append(dedupe.Existente(
            fitid=linha.gzc_fitid or '', data=linha.date, centavos=centavos,
            historico_norm=dedupe.normalizar_historico(linha.payment_ref), ref=linha.id))
    for linha in fora:
        # FITID igual FORA da janela de datas (ex.: banco que reaproveita a
        # data): duplicata certa para o índice único, nunca por chave.
        resultado.append(dedupe.Existente(linha.gzc_fitid, _DATA_FORA, 0, '', linha.id))
    return resultado


def _linha_existente_dict(linhas_por_id, ref):
    linha = linhas_por_id.get(ref)
    if not linha:
        return None
    return {'id': linha.id, 'data': _iso(linha.date), 'valor': linha.amount,
            'historico': linha.payment_ref or '', 'estado': linha.state}


def _transacao_dict(item):
    t = item.transacao
    return {'indice': item.indice, 'data': _iso(t.data), 'valor': _reais(t.centavos),
            'historico': t.historico, 'fitid': t.fitid, 'documento': t.documento,
            'linha': t.linha}


def _saldo_antes(journal, data_primeira):
    """Saldo do sistema imediatamente antes de uma linha nova em ``data_primeira``.

    Mesma regra do núcleo em ``account.bank.statement._compute_balance_start``:
    ``balance_end_real`` do último extrato antes da posição + linhas
    postadas entre ele e a posição. Linha nova numa data entra DEPOIS das
    existentes da mesma data (``internal_index`` termina no id do move).

    Devolve ``(saldo, tem_historico)``; ``tem_historico`` False = diário sem
    nenhuma linha nem extrato antes da posição.
    """
    StLine = journal.env['account.bank.statement.line']
    base = [('journal_id', '=', journal.id), ('state', '=', 'posted'),
            ('date', '<=', data_primeira)]
    anterior = StLine.search(base + [('statement_id', '!=', False)],
                             order='internal_index desc', limit=1)
    saldo = anterior.statement_id.balance_end_real if anterior else 0.0
    entre = base + ([('internal_index', '>', anterior.internal_index)] if anterior else [])
    grupos = StLine._read_group(entre, [], ['amount:sum', '__count'])
    soma, quantidade = grupos[0] if grupos else (0.0, 0)
    return (saldo or 0.0) + (soma or 0.0), bool(anterior or quantidade)


def _ultimo_periodo(journal, antes_de):
    """Fim do último período coberto por extrato antes de ``antes_de``.

    O fim é o ``data_fim`` da importação (DTEND do arquivo, que pode passar
    da última transação) ou, para extrato sem importação, a data do
    extrato (última linha).
    """
    env = journal.env
    imp = env['gzc.importacao'].search(
        [('journal_id', '=', journal.id), ('estado', '=', 'importada'),
         ('data_fim', '<', antes_de)], order='data_fim desc, id desc', limit=1)
    stmt = env['account.bank.statement'].search(
        [('journal_id', '=', journal.id), ('date', '<', antes_de)],
        order='date desc, id desc', limit=1)
    candidatos = []
    if imp:
        candidatos.append((imp.data_fim, imp.statement_id or stmt, imp))
    if stmt:
        candidatos.append((stmt.date, stmt, env['gzc.importacao'].search(
            [('statement_id', '=', stmt.id)], limit=1)))
    if not candidatos:
        return None
    return max(candidatos, key=lambda c: c[0])


def _lacuna(journal, extrato):
    """Período sem extrato entre o último importado e este arquivo, ou None.

    Só olha para trás: se já existe extrato DEPOIS deste arquivo, o arquivo
    preenche um buraco (não cria um). Um dia de diferença não é lacuna
    (fim em 10/09, início em 11/09).
    """
    inicio = extrato.data_inicio
    if not inicio:
        return None
    ultimo = _ultimo_periodo(journal, inicio)
    if not ultimo:
        return None
    fim, stmt, imp = ultimo
    if inicio - fim <= timedelta(days=1):
        return None
    de, ate = fim + timedelta(days=1), inicio - timedelta(days=1)
    return {
        'de': _iso(de), 'ate': _iso(ate), 'dias': (ate - de).days + 1,
        'ultimo_extrato': {
            'statement_id': stmt.id or False, 'nome': stmt.name or '',
            'importacao_id': imp.id or False, 'data_fim': _iso(fim),
        },
    }


def _ja_importado(journal, sha):
    imp = journal.env['gzc.importacao'].search(
        [('journal_id', '=', journal.id), ('sha256', '=', sha), ('estado', '=', 'importada')],
        limit=1)
    if not imp:
        return None
    return {'importacao_id': imp.id, 'data': fields.Datetime.to_string(imp.create_date),
            'usuario': imp.user_id.name, 'diario': journal.display_name}


def _metadados(anexo):
    try:
        return json.loads(anexo.description or '{}')
    except ValueError:
        return {}


# ---------------------------------------------------------------------------
# Análise (comum a previa e importar)
# ---------------------------------------------------------------------------
def _analisar(journal, nome, conteudo, formato, mapeamento):
    """Lê o arquivo e classifica. Não grava nada.

    Returns: dict interno com ``extrato``, ``classificacao``, ``linhas_por_id``
    — ou ``{'erro': ErroImportacao}`` quando o arquivo é recusado inteiro.
    """
    try:
        extrato = _ler(formato, conteudo, mapeamento)
    except ErroImportacao as exc:
        return {'erro': exc}
    existentes = _existentes(journal, extrato)
    classificacao = dedupe.classificar(extrato.transacoes, existentes)
    refs = {e.ref for e in existentes if e.ref}
    linhas = journal.env['account.bank.statement.line'].browse(sorted(refs))
    return {
        'extrato': extrato,
        'classificacao': classificacao,
        'linhas_por_id': {l.id: l for l in linhas},
    }


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
def previa(env, journal, nome, conteudo_bytes, mapeamento=None):
    """Lê o arquivo, classifica as duplicatas e guarda o arquivo para ``importar``.

    Grava só o anexo temporário (o token). Formato do resultado no
    relatório da T7 / docstring do módulo; resumo:

    ``{token, expira_em, diario, arquivo, banco, agencia, conta_arquivo,
    conta_diario, conta_confere, moeda, periodo, saldo_inicial, saldo_final,
    saldo_data, saldo_inicial_sistema, saldo_final_previsto, saldo_confere,
    n, totais_novas, novas, duplicadas, lacuna, ja_importado, erros,
    erros_linhas, avisos, mapeamento, pode_importar, exige_confirmacao_erros}``
    """
    _checar_grupo(env)
    journal = _resolver_diario(env, journal)
    env = journal.env
    if isinstance(conteudo_bytes, str):
        conteudo_bytes = conteudo_bytes.encode('utf-8')
    if not conteudo_bytes:
        raise UserError(env._("The file is empty. Export the statement again from your bank and "
                              "choose the new file."))
    nome = nome or 'extrato'
    formato = _detectar_formato(nome, conteudo_bytes)
    if formato == 'csv' and not mapeamento:
        mapeamento = journal.gzc_csv_mapeamento or None
    sha = dedupe.sha256_arquivo(conteudo_bytes)
    moeda = journal.currency_id or journal.company_id.currency_id

    resultado = {
        'token': None,
        'expira_em': None,
        'diario': {'id': journal.id, 'nome': journal.display_name,
                   'empresa': {'id': journal.company_id.id, 'nome': journal.company_id.name}},
        'arquivo': {'nome': nome, 'formato': formato, 'sha256': sha, 'encoding': ''},
        'banco': '', 'agencia': '', 'conta_arquivo': '',
        'conta_diario': journal.bank_account_id.acc_number or '',
        'conta_confere': None,
        'moeda': moeda.name,
        'periodo': {'de': None, 'ate': None, 'declarado': False},
        'saldo_inicial': None, 'saldo_final': None, 'saldo_data': None,
        'saldo_inicial_sistema': None, 'saldo_final_previsto': None, 'saldo_confere': None,
        'n': {'arquivo': 0, 'novas': 0, 'dup_fitid': 0, 'dup_chave': 0, 'erros': 0},
        'totais_novas': {'creditos': 0.0, 'debitos': 0.0, 'liquido': 0.0},
        'novas': [], 'duplicadas': [],
        'lacuna': None,
        'ja_importado': _ja_importado(journal, sha),
        'erros': [], 'erros_linhas': [], 'avisos': [],
        'mapeamento': None,
        'pode_importar': False,
        'exige_confirmacao_erros': False,
    }
    if resultado['ja_importado']:
        resultado['erros'].append({
            'codigo': 'already_imported',
            'mensagem': _mensagem_erro(env, 'already_imported', resultado['ja_importado'])})

    analise = _analisar(journal, nome, conteudo_bytes, formato, mapeamento)
    if 'erro' in analise:
        exc = analise['erro']
        resultado['erros'].append({
            'codigo': exc.codigo,
            'mensagem': _mensagem_erro(env, exc.codigo, exc.params, str(exc)),
            'params': {k: v for k, v in exc.params.items()
                       if isinstance(v, (str, int, float, list, tuple, type(None)))},
        })
        return resultado

    extrato = analise['extrato']
    classificacao = analise['classificacao']
    linhas_por_id = analise['linhas_por_id']

    resultado['arquivo']['encoding'] = extrato.encoding
    resultado.update({
        'banco': extrato.banco, 'agencia': extrato.agencia, 'conta_arquivo': extrato.conta,
        'periodo': {'de': _iso(extrato.data_inicio), 'ate': _iso(extrato.data_fim),
                    'declarado': extrato.periodo_declarado},
        'saldo_inicial': _reais(extrato.saldo_inicial_calculado_centavos),
        'saldo_final': _reais(extrato.saldo_final_centavos),
        'saldo_data': _iso(extrato.saldo_data),
        'mapeamento': extrato.mapeamento,
    })
    contagens = classificacao.contagens
    resultado['n'] = dict(contagens, erros=len(extrato.erros))
    resultado['novas'] = [dict(_transacao_dict(i), possivel_duplicata=i.possivel_duplicata)
                          for i in classificacao.novas]
    for item in sorted(classificacao.dup_fitid + classificacao.dup_chave, key=lambda i: i.indice):
        resultado['duplicadas'].append(dict(
            _transacao_dict(item),
            motivo=item.motivo,
            linha_existente=_linha_existente_dict(
                linhas_por_id, item.existente.ref if item.existente else None),
            pode_forcar=item.motivo == 'chave',
        ))
    creditos = sum(i.transacao.centavos for i in classificacao.novas if i.transacao.centavos > 0)
    debitos = sum(i.transacao.centavos for i in classificacao.novas if i.transacao.centavos < 0)
    resultado['totais_novas'] = {'creditos': _reais(creditos), 'debitos': _reais(debitos),
                                 'liquido': _reais(creditos + debitos)}

    # Conta do arquivo × diário: aviso, não bloqueio.
    confere = conta_confere(extrato.conta, journal.bank_account_id.acc_number)
    resultado['conta_confere'] = confere
    if confere is False:
        resultado['avisos'].append({'codigo': 'account_mismatch', 'mensagem': _mensagem_erro(
            env, 'account_mismatch', {'arquivo': extrato.conta, 'diario': journal.display_name,
                                      'conta': journal.bank_account_id.acc_number})})
    elif confere is None and extrato.conta:
        resultado['avisos'].append({'codigo': 'account_unknown', 'mensagem': _mensagem_erro(
            env, 'account_unknown', {'arquivo': extrato.conta, 'diario': journal.display_name})})
    if extrato.formato == 'ofx' and extrato.moeda and extrato.moeda != moeda.name:
        resultado['avisos'].append({'codigo': 'currency_mismatch', 'mensagem': _mensagem_erro(
            env, 'currency_mismatch', {'arquivo': extrato.moeda, 'diario': moeda.name})})

    # Saldo: o que o sistema terá depois da importação × LEDGERBAL.
    if classificacao.novas:
        primeira = min(i.transacao.data for i in classificacao.novas)
        saldo_antes, _historico = _saldo_antes(journal, primeira)
        if not _historico and extrato.saldo_inicial_calculado_centavos is not None:
            saldo_antes = _reais(extrato.saldo_inicial_calculado_centavos)
        previsto = moeda.round(saldo_antes + creditos / 100.0 + debitos / 100.0)
        resultado['saldo_inicial_sistema'] = moeda.round(saldo_antes)
        resultado['saldo_final_previsto'] = previsto
        if extrato.saldo_final_centavos is not None:
            banco = _reais(extrato.saldo_final_centavos)
            resultado['saldo_confere'] = moeda.compare_amounts(previsto, banco) == 0
            if not resultado['saldo_confere']:
                resultado['avisos'].append({'codigo': 'balance_mismatch', 'mensagem': _mensagem_erro(
                    env, 'balance_mismatch',
                    {'previsto': previsto, 'banco': banco,
                     'diferenca': moeda.round(banco - previsto)})})
    if extrato.formato == 'ofx' and extrato.saldo_final_centavos is None:
        resultado['avisos'].append({'codigo': 'no_closing_balance',
                                    'mensagem': _mensagem_erro(env, 'no_closing_balance')})

    resultado['lacuna'] = _lacuna(journal, extrato)
    if resultado['lacuna']:
        resultado['avisos'].append({'codigo': 'gap',
                                    'mensagem': _mensagem_erro(env, 'gap', resultado['lacuna'])})
    for aviso in extrato.avisos:
        resultado['avisos'].append({'codigo': 'parser_warning', 'mensagem': aviso})

    if extrato.erros:
        resultado['erros_linhas'] = [_erro_linha_dict(env, e) for e in extrato.erros]
        resultado['exige_confirmacao_erros'] = True
        resultado['avisos'].append({'codigo': 'rows_with_errors', 'mensagem': _mensagem_erro(
            env, 'rows_with_errors', {'n': len(extrato.erros)})})

    if resultado['ja_importado']:
        return resultado

    # Anexo temporário = token. Sem sudo: anexo sem registro só é legível pelo criador.
    anexo = env['ir.attachment'].create({
        'name': '%s%s' % (PREFIXO_TEMPORARIO, sha),
        'raw': conteudo_bytes,
        'res_model': 'gzc.importacao',
        'res_id': 0,
        'mimetype': 'application/x-ofx' if formato == 'ofx' else 'text/csv',
        'description': json.dumps({
            'journal_id': journal.id, 'nome': nome, 'formato': formato, 'sha256': sha,
            'mapeamento': mapeamento or None,
        }),
    })
    resultado['token'] = '%s:%s' % (anexo.id, sha)
    resultado['expira_em'] = fields.Datetime.to_string(anexo.create_date + VALIDADE_TOKEN)
    resultado['pode_importar'] = True
    return resultado


def _resultado_importacao(imp, repetida=False, cron_disparado=False):
    stmt = imp.statement_id
    return {
        'importacao_id': imp.id,
        'statement_id': stmt.id or False,
        'n_novas': imp.n_novas,
        'n_forcadas': imp.n_forcadas,
        'n_ignoradas': imp.n_ignoradas,
        'n_dup_fitid': imp.n_dup_fitid,
        'n_dup_chave': imp.n_dup_chave,
        'is_complete': bool(stmt.is_complete) if stmt else None,
        # Sem saldo final no arquivo, o núcleo iguala balance_end_real ao
        # calculado e is_complete fica True por construção: não é conferência.
        'saldo_confere': (bool(stmt.is_complete) if stmt and not any(
            a.get('codigo') == 'no_closing_balance' for a in (imp.avisos_json or []))
            else None),
        'cron_disparado': cron_disparado,
        'repetida': repetida,
    }


def _abrir_token(env, token):
    try:
        anexo_id, sha = str(token or '').split(':', 1)
        anexo_id = int(anexo_id)
    except ValueError:
        raise UserError(env._("Invalid import token. Upload the file again.")) from None
    anexo = env['ir.attachment'].browse(anexo_id).exists()
    if not anexo or anexo.res_model != 'gzc.importacao':
        raise UserError(env._("The import preview expired. Upload the file again."))
    meta = _metadados(anexo)
    if meta.get('sha256') != sha or dedupe.sha256_arquivo(anexo.raw or b'') != sha:
        raise UserError(env._("Invalid import token. Upload the file again."))
    return anexo, meta


def importar(env, token, forcar_indices=(), chave=None, ignorar_linhas_com_erro=False):
    """Grava o que a prévia mostrou. Idempotente por (token, chave).

    ``forcar_indices``: índices (``indice`` da prévia) de duplicatas por
    data + valor a importar mesmo assim — registrados em ``forcadas_json``.
    Duplicata por FITID não pode ser forçada (o índice único recusaria).
    """
    _checar_grupo(env)
    if not chave:
        raise UserError(env._("Missing request key. Reload the page and try again."))
    anexo, meta = _abrir_token(env, token)

    # Repetição (mesmo token já importado).
    if anexo.res_id:
        imp = env['gzc.importacao'].browse(anexo.res_id)
        imp.check_access('read')
        if meta.get('chave') == chave:
            return _resultado_importacao(imp, repetida=True)
        raise UserError(_mensagem_erro(env, 'already_imported', {
            'diario': imp.journal_id.display_name,
            'data': fields.Datetime.to_string(imp.create_date), 'usuario': imp.user_id.name}))
    if fields.Datetime.now() - anexo.create_date > VALIDADE_TOKEN:
        raise UserError(env._("The import preview expired. Upload the file again."))

    journal = _resolver_diario(env, meta.get('journal_id') or 0)
    env = journal.env
    sha = meta['sha256']
    ja = _ja_importado(journal, sha)
    if ja:
        raise UserError(_mensagem_erro(env, 'already_imported', ja))

    raw = anexo.raw
    analise = _analisar(journal, meta.get('nome'), raw, meta.get('formato'), meta.get('mapeamento'))
    if 'erro' in analise:
        exc = analise['erro']
        raise UserError(_mensagem_erro(env, exc.codigo, exc.params, str(exc)))
    extrato = analise['extrato']
    classificacao = analise['classificacao']
    linhas_por_id = analise['linhas_por_id']

    if extrato.erros and not ignorar_linhas_com_erro:
        detalhes = '\n'.join(_erro_linha_dict(env, e)['mensagem'] for e in extrato.erros[:10])
        raise UserError('%s\n%s' % (
            _mensagem_erro(env, 'rows_with_errors', {'n': len(extrato.erros)}), detalhes))

    # Forçadas: só duplicata por chave.
    forcar = {int(i) for i in (forcar_indices or ())}
    por_indice = {i.indice: i for i in classificacao.novas + classificacao.dup_fitid
                  + classificacao.dup_chave}
    invalidos = sorted(i for i in forcar if i not in por_indice)
    if invalidos:
        raise UserError(env._(
            "Transactions %(indices)s are not in the file. Upload the file again.",
            indices=', '.join(map(str, invalidos))))
    nao_forcaveis = sorted(i for i in forcar if por_indice[i].motivo in ('fitid', 'fitid_repetido_no_arquivo'))
    if nao_forcaveis:
        raise UserError(env._(
            "Transactions %(indices)s have the same bank id (FITID) as a line already in the "
            "journal: they are certain duplicates and cannot be imported again.",
            indices=', '.join(str(i + 1) for i in nao_forcaveis)))
    forcadas = [por_indice[i] for i in sorted(forcar) if por_indice[i].motivo == 'chave']
    entram = sorted(list(classificacao.novas) + forcadas, key=lambda i: i.indice)

    avisos = []
    confere = conta_confere(extrato.conta, journal.bank_account_id.acc_number)
    if confere is False:
        avisos.append({'codigo': 'account_mismatch', 'mensagem': _mensagem_erro(
            env, 'account_mismatch', {'arquivo': extrato.conta, 'diario': journal.display_name,
                                      'conta': journal.bank_account_id.acc_number})})
    if extrato.erros:
        avisos.append({'codigo': 'rows_skipped', 'mensagem': _mensagem_erro(
            env, 'rows_skipped', {'n': len(extrato.erros)}),
            'linhas': [_erro_linha_dict(env, e) for e in extrato.erros]})
    if extrato.saldo_final_centavos is None:
        avisos.append({'codigo': 'no_closing_balance',
                       'mensagem': _mensagem_erro(env, 'no_closing_balance')})
    lacuna = _lacuna(journal, extrato)
    if lacuna:
        avisos.append({'codigo': 'gap', 'mensagem': _mensagem_erro(env, 'gap', lacuna),
                       'lacuna': lacuna})

    # Audit N-2 (V30): the trail is read-only for users; this service writes it as superuser,
    # with ``user_id`` = the real user, for a journal the user could resolve above.
    imp = env['gzc.importacao'].sudo().create({
        'journal_id': journal.id,
        'nome_arquivo': meta.get('nome') or anexo.name,
        'sha256': sha,
        'formato': extrato.formato,
        'data_inicio': extrato.data_inicio,
        'data_fim': extrato.data_fim,
        'saldo_inicial_arquivo': _reais(extrato.saldo_inicial_calculado_centavos) or 0.0,
        'saldo_final_arquivo': _reais(extrato.saldo_final_centavos) or 0.0,
        'n_arquivo': classificacao.contagens['arquivo'],
        'n_novas': len(entram),
        'n_dup_fitid': len(classificacao.dup_fitid),
        'n_dup_chave': len(classificacao.dup_chave) - len(forcadas),
        'n_forcadas': len(forcadas),
        'forcadas_json': [dict(
            _transacao_dict(i), motivo=i.motivo,
            linha_existente=_linha_existente_dict(linhas_por_id, i.existente.ref if i.existente else None),
            usuario_id=env.uid, em=fields.Datetime.to_string(fields.Datetime.now()),
        ) for i in forcadas] or False,
        'n_ignoradas': len(extrato.erros) if ignorar_linhas_com_erro else 0,
        'avisos_json': avisos or False,
        'user_id': env.uid,
        'estado': 'importada',
    })

    if entram:
        forcadas_ids = {i.indice for i in forcadas}
        vals_linhas = []
        for item in entram:
            t = item.transacao
            vals = {
                'journal_id': journal.id,
                'date': t.data,
                'payment_ref': t.historico,
                'amount': float(t.valor),
                'ref': t.documento or False,
                'transaction_type': t.tipo or False,
                'gzc_fitid': t.fitid or False,
                'gzc_importacao_id': imp.id,
                'gzc_possivel_duplicata': item.possivel_duplicata or item.indice in forcadas_ids,
            }
            if t.contraparte:
                vals['partner_name'] = t.contraparte
            vals_linhas.append(Command.create(vals))
        anexo_extrato = env['ir.attachment'].create({
            'name': meta.get('nome') or anexo.name,
            'raw': raw,
            'res_model': 'account.bank.statement',
            'mimetype': anexo.mimetype,
        })
        vals_stmt = {
            'reference': meta.get('nome') or False,
            'line_ids': vals_linhas,
            'attachment_ids': [Command.set(anexo_extrato.ids)],
        }
        if extrato.saldo_final_centavos is not None:
            vals_stmt['balance_end_real'] = _reais(extrato.saldo_final_centavos)
        primeira = min(i.transacao.data for i in entram)
        _saldo, historico = _saldo_antes(journal, primeira)
        if not historico and extrato.saldo_inicial_calculado_centavos is not None:
            # Primeiro extrato de um diário sem nenhuma linha: o saldo de
            # abertura vem do arquivo (o núcleo assumiria 0,00).
            vals_stmt['balance_start'] = _reais(extrato.saldo_inicial_calculado_centavos)
        stmt = env['account.bank.statement'].create(vals_stmt)
        imp.statement_id = stmt

    # O anexo temporário vira o arquivo da importação (trilha) e guarda a chave. sudo: ligar o
    # anexo ao registro exige escrita nele, que o usuário não tem (N-2); o anexo é o que ele
    # mesmo enviou na prévia (``_abrir_token`` conferiu o sha256).
    meta['chave'] = chave
    anexo.sudo().write({'res_id': imp.id, 'name': imp.nome_arquivo, 'description': json.dumps(meta)})
    imp.attachment_id = anexo
    imp = imp.with_env(env)

    if extrato.formato == 'csv' and extrato.mapeamento and journal.gzc_csv_mapeamento != extrato.mapeamento:
        # sudo só para este campo: escrever em account.journal é do
        # account_manager, e o mapeamento é preferência do diário que o
        # próprio Operador acabou de confirmar na prévia.
        journal.sudo().gzc_csv_mapeamento = extrato.mapeamento

    cron_disparado = _disparar_sugestoes(env) if entram else False
    return _resultado_importacao(imp, cron_disparado=cron_disparado)


def _disparar_sugestoes(env):
    """Agenda o cron de sugestões (T9), se instalado.

    ``ir.cron._trigger()`` cria um ``ir.cron.trigger`` NESTA transação e
    registra o NOTIFY aos workers em ``cr.postcommit`` (ver
    ``odoo/addons/base/models/ir_cron.py::_trigger_list``). Resultado: o
    cálculo roda em outra transação, só depois do commit da importação, e
    se a importação for desfeita por conflito de serialização o gatilho
    some junto — não há cron acordado para linhas que não existem.
    """
    cron = env.ref(XMLID_CRON_SUGERIR, raise_if_not_found=False)
    if not cron or cron._name != 'ir.cron':
        return False
    cron.sudo()._trigger()
    return True


#: Context key + token that let ``desfazer`` delete lines with decisions (see
#: ``account.bank.statement.line._gzc_exigir_sem_decisao``). The token is a Python object:
#: no RPC context can carry it.
CONTEXTO_DESFAZER = 'gzc_desfazer_importacao'
PERMISSAO_DESFAZER = object()


def desfazer(env, importacao, chave=None):
    """Desfaz uma importação: apaga extrato e linhas, estado ``desfeita``.

    Recusa se alguma linha já foi (mesmo parcialmente) conciliada. Linha conciliada e depois
    desfeita (com decisões na trilha): só o Gestor da conciliação desfaz a importação (decisão
    do dono, 15/12); as decisões guardam cópia de data, valor e histórico da linha
    (``gzc.decisao.linha_data``/``valor``/``linha_historico``) e a trilha sobrevive. Repetir
    com a importação já desfeita devolve ``repetida=True``.
    """
    _checar_grupo(env)
    if isinstance(importacao, int):
        importacao = env['gzc.importacao'].browse(importacao)
    imp = importacao.with_env(env).exists()
    if not imp:
        raise UserError(env._("The import does not exist anymore. Reload the page."))
    # Operators read the trail (N-2): the group check above and the company rule decide.
    imp.check_access('read')
    if imp.company_id not in env.companies:
        raise AccessError(env._(
            "This import belongs to %(empresa)s, which is not selected. Select the company "
            "in the company switcher.", empresa=imp.company_id.name))
    imp = imp.with_company(imp.company_id)
    env = imp.env
    if imp.estado == 'desfeita':
        return {'ok': True, 'repetida': True,
                'mensagem': env._("This import was already undone.")}

    linhas = imp.linha_ids
    tocadas = linhas.browse()
    for linha in linhas:
        if linha.is_reconciled:
            tocadas |= linha
            continue
        _liquidez, _suspensa, outras = linha._seek_for_lines()
        if outras:
            tocadas |= linha
    if tocadas:
        raise UserError(env._(
            "%(n)s line(s) of this import are already reconciled (%(exemplos)s). Undo those "
            "reconciliations first, then undo the import.",
            n=len(tocadas),
            exemplos=', '.join('%s %s' % (l.date, l.payment_ref or '') for l in tocadas[:3])))

    com_decisao = env['gzc.decisao'].sudo().search_count(
        [('statement_line_id', 'in', linhas.ids)])
    if com_decisao and not env.user.has_group('gz_conciliacao.group_gzc_gestor'):
        raise UserError(env._(
            "%(n)s reconciliation decision(s) of this import's lines are in the audit trail. "
            "Only a Reconciliation Manager can undo this import; the trail keeps a copy of "
            "each line.", n=com_decisao))
    n = len(linhas)
    stmt = imp.statement_id
    # Mudança de estado só por este serviço (N-2, V30): o usuário só lê a trilha.
    imp.sudo().write({'estado': 'desfeita'})
    # O índice parcial (journal_id, sha256) WHERE estado='importada' só
    # libera o arquivo quando o UPDATE chega ao banco: sem o flush, criar a
    # nova importação na mesma transação colide com a antiga.
    imp.flush_recordset(['estado'])
    if stmt:
        stmt.unlink()
    linhas.with_context(**{CONTEXTO_DESFAZER: PERMISSAO_DESFAZER}).unlink()
    # sudo keeps the real user as author (same uid); posting needs write on the record.
    imp.sudo().message_post(body=env._(
        "Import undone: %(n)s statement line(s) deleted (request key %(chave)s).",
        n=n, chave=chave or '-'))
    return {'ok': True, 'repetida': False, 'n_apagadas': n,
            'mensagem': env._("Import undone: %(n)s line(s) deleted.", n=n)}

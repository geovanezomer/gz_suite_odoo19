# -*- coding: utf-8 -*-
"""Switch-over of the old reconciliation data to ``gz_conciliacao`` (decisao_admin §1.1(c), T14).

``post_init_hook`` runs on install only (V4: ``pre-migrate`` scripts do not
run on install, and an ``auto_install`` module is installed, never
upgraded). Everything is guarded by ``table_exists``/``column_exists``: the
old columns live in ``gz_financeiro_br`` and the old decision table in
``gz_mcp``, which may be absent or already cleaned (V-B).

Idempotent: every copy only fills an empty destination (``IS NULL`` column,
missing ``gzc.*`` record identified by a legacy key), so running the hook
again -- or reinstalling the bridge -- copies nothing twice.

Destination table (§1.1(c)):

* ``gz_fitid`` -> ``gzc_fitid`` (first line per journal+FITID; conflicts listed)
* ``gz.extrato.importado`` (+ file) -> ``gzc.importacao`` (+ ``ir.attachment``,
  sha256), ``gz_importacao_id`` -> ``gzc_importacao_id``; no statement is
  created retroactively
* ``gz_adiada_ate/_motivo`` -> ``gzc_adiada_ate/_motivo`` (still due only)
* ``gz_cc_*`` not posted -> ``gzc.sugestao`` ``lancar``, band blue / "Check",
  origin ``manual``
* ``gz_resolucao*`` and ``gz.conciliacao.decisao`` -> ``gzc.decisao`` channel
  ``legado`` (history only: out of the metrics and of the learning)
* ``gz_sugestao_*``, ``gz_situacao``: discarded (the engine recomputes)
* ``gz.conciliacao.memoria``: NOT migrated (D-3/D-5); the learning rebuild is
  triggered instead
* ``account.reconcile.model``: ``gzc_sentido`` inferred from the history
"""
import hashlib
import json
import logging
import re

from odoo import SUPERUSER_ID, fields
from odoo.tools import SQL
from odoo.tools.sql import column_exists, table_exists

_logger = logging.getLogger(__name__)

PARAM_MIGRACAO = 'gz_conciliacao.migracao_ok'
CHAVE_RESOLUCAO = 'legado:resolucao'
PREFIXO_DECISAO = 'legado:decisao:'
LEGADO_CC = 'gz_cc'
LOTE = 500
#: At most this many conflicting line ids are stored in the marker (all are logged).
MAX_IDS_MARCADOR = 200

#: Old reconciliation crons, located by the method they call (they are ``noupdate``).
CRONS_ANTIGOS = ('_cron_gz_marcar_resolucoes', '_cron_gz_reabrir_adiadas')
#: Old menus hidden by views/menus_antigos.xml (reactivated on uninstall).
MENUS_ANTIGOS = (
    'gz_financeiro_br.menu_gz_extratos',
    'gz_financeiro_br.menu_gz_cash_coding',
    'gz_financeiro_br.menu_gz_importar_ofx',
    'gz_financeiro_br.menu_gz_extrato_importado',
    'gz_financeiro_br.menu_gz_importar_extrato',
    'gz_financeiro_br.menu_gz_automatch',
    'gz_financeiro_br.menu_gz_regras_conciliacao',
)

T_LINHA = 'account_bank_statement_line'


def _ctx_silencioso(env):
    return env(su=True, context=dict(env.context, tracking_disable=True, mail_create_nolog=True,
                                     mail_notrack=True, mail_create_nosubscribe=True))


def _contar(cr, query):
    cr.execute(query)
    return cr.fetchone()[0] or 0


def _sha256(dados):
    return hashlib.sha256(dados).hexdigest()


def _datas_de_criacao(cr, tabela, pares):
    """Keep the original date of a migrated record (create_date is not writable by the ORM)."""
    pares = [(i, d) for i, d in pares if d]
    if not pares:
        return
    ids, datas = zip(*pares)
    cr.execute(SQL(
        "UPDATE %s t SET create_date = v.data FROM unnest(%s::int[], %s::timestamp[]) AS v(id, data) "
        "WHERE t.id = v.id",
        SQL.identifier(tabela), list(ids), list(datas)))


# ---------------------------------------------------------------------------
# FITID
# ---------------------------------------------------------------------------
def migrar_fitid(env):
    """``gz_fitid`` -> ``gzc_fitid`` respecting ``UniqueIndex(journal_id, gzc_fitid)``.

    For each (journal, FITID) only the first line (lowest id) is copied, and
    only if no line of that journal already carries that ``gzc_fitid``. The
    others are conflicts: logged and listed in the marker, never guessed.
    """
    cr = env.cr
    if not column_exists(cr, T_LINHA, 'gz_fitid'):
        return {'origem': 0, 'destino': 0, 'copiadas': 0, 'conflitos': 0, 'conflito_ids': []}
    cr.execute(SQL("""
        WITH cand AS (
            SELECT id, journal_id, gz_fitid,
                   row_number() OVER (PARTITION BY journal_id, gz_fitid ORDER BY id) AS rn
              FROM account_bank_statement_line
             WHERE gz_fitid IS NOT NULL AND gz_fitid <> '' AND gzc_fitid IS NULL
        ), livres AS (
            SELECT c.id, c.gz_fitid
              FROM cand c
             WHERE c.rn = 1
               AND NOT EXISTS (SELECT 1 FROM account_bank_statement_line o
                                WHERE o.journal_id = c.journal_id AND o.gzc_fitid = c.gz_fitid)
        )
        UPDATE account_bank_statement_line l
           SET gzc_fitid = livres.gz_fitid
          FROM livres
         WHERE l.id = livres.id
    """))
    copiadas = cr.rowcount
    origem = _contar(cr, SQL(
        "SELECT count(*) FROM account_bank_statement_line WHERE gz_fitid IS NOT NULL AND gz_fitid <> ''"))
    destino = _contar(cr, SQL(
        "SELECT count(*) FROM account_bank_statement_line "
        "WHERE gz_fitid IS NOT NULL AND gz_fitid <> '' AND gzc_fitid = gz_fitid"))
    cr.execute(SQL(
        "SELECT id FROM account_bank_statement_line "
        "WHERE gz_fitid IS NOT NULL AND gz_fitid <> '' AND gzc_fitid IS DISTINCT FROM gz_fitid "
        "ORDER BY id"))
    conflitos = [r[0] for r in cr.fetchall()]
    if conflitos:
        _logger.warning("gzc migration: %s statement line(s) keep their FITID only in gz_fitid "
                        "(same FITID already used in the journal): %s", len(conflitos), conflitos)
    env['account.bank.statement.line'].invalidate_model(['gzc_fitid'])
    return {'origem': origem, 'destino': destino, 'copiadas': copiadas,
            'conflitos': len(conflitos), 'conflito_ids': conflitos[:MAX_IDS_MARCADOR]}


# ---------------------------------------------------------------------------
# Imported files
# ---------------------------------------------------------------------------
def migrar_importacoes(env):
    """``gz.extrato.importado`` -> ``gzc.importacao`` (+ file copy and sha256).

    ``estado``: ``importada`` while the import still has lines or skipped
    duplicates; an import whose lines were all deleted (old "undo") becomes
    ``desfeita`` so it does not block importing that file again. Two live
    imports of the same file in the same journal cannot share the sha256
    (unique index): the later ones get a synthetic sha256 and a warning
    holding the real one. No ``account.bank.statement`` is created.
    """
    cr = env.cr
    vazio = {'origem': 0, 'destino': 0, 'criadas': 0, 'linhas_origem': 0, 'linhas_destino': 0,
             'sem_arquivo': 0, 'sha256_repetido': 0}
    if not table_exists(cr, 'gz_extrato_importado'):
        return vazio
    env = _ctx_silencioso(env)
    Imp = env['gzc.importacao']
    Anexo = env['ir.attachment']
    mapa = {r['legado_extrato_id']: r['id'] for r in Imp.with_context(active_test=False).search_read(
        [('legado_extrato_id', '!=', False)], ['legado_extrato_id'])}
    ocupados = {(r['journal_id'][0], r['sha256']) for r in Imp.search_read(
        [('estado', '=', 'importada')], ['journal_id', 'sha256'])}
    tem_linhas = column_exists(cr, T_LINHA, 'gz_importacao_id')
    n_linhas = {}
    if tem_linhas:
        cr.execute(SQL("SELECT gz_importacao_id, count(*) FROM account_bank_statement_line "
                       "WHERE gz_importacao_id IS NOT NULL GROUP BY gz_importacao_id"))
        n_linhas = dict(cr.fetchall())
    cr.execute(SQL("SELECT res_id, max(id) FROM ir_attachment WHERE res_model = 'gz.extrato.importado' "
                   "AND res_field = 'arquivo' GROUP BY res_id"))
    anexos = dict(cr.fetchall())
    cr.execute(SQL("""
        SELECT id, journal_id, nome_arquivo, formato, conta_arquivo, data_importacao, user_id,
               data_inicio, data_fim, saldo_final, duplicadas_puladas
          FROM gz_extrato_importado ORDER BY id"""))
    colunas = [d[0] for d in cr.description]
    linhas_antigas = [dict(zip(colunas, r)) for r in cr.fetchall()]
    criadas, datas, sem_arquivo, repetidos = 0, [], 0, 0
    for antiga in linhas_antigas:
        if antiga['id'] in mapa:
            continue
        anexo = Anexo.browse(anexos[antiga['id']]) if antiga['id'] in anexos else Anexo
        bruto = anexo.raw if anexo else b''
        avisos = {'legado': {'modelo': 'gz.extrato.importado', 'id': antiga['id'],
                             'formato': antiga['formato'], 'conta_arquivo': antiga['conta_arquivo']}}
        if bruto:
            sha_real = _sha256(bruto)
            sha = sha_real
            if (antiga['journal_id'], sha_real) in ocupados:
                sha = _sha256(('legado:%d:%s' % (antiga['id'], sha_real)).encode())
                avisos['sha256_real'] = sha_real
                avisos['sha256_repetido'] = True
                repetidos += 1
        else:
            sha = _sha256(('legado:gz.extrato.importado:%d' % antiga['id']).encode())
            avisos['sem_arquivo'] = True
            sem_arquivo += 1
        n = n_linhas.get(antiga['id'], 0)
        dup = antiga['duplicadas_puladas'] or 0
        estado = 'desfeita' if not n and not dup else 'importada'
        if estado == 'importada':
            ocupados.add((antiga['journal_id'], sha))
        imp = Imp.create({
            'legado_extrato_id': antiga['id'],
            'journal_id': antiga['journal_id'],
            'nome_arquivo': antiga['nome_arquivo'] or 'legado-%d' % antiga['id'],
            'sha256': sha,
            'formato': 'legado',
            'data_inicio': antiga['data_inicio'],
            'data_fim': antiga['data_fim'],
            'saldo_final_arquivo': antiga['saldo_final'] or 0.0,
            'n_arquivo': n + dup,
            'n_novas': n,
            'n_dup_fitid': dup,
            'user_id': antiga['user_id'] or SUPERUSER_ID,
            'estado': estado,
            'avisos_json': avisos,
        })
        if bruto:
            novo_anexo = Anexo.create({
                'name': imp.nome_arquivo,
                'raw': bruto,
                'res_model': 'gzc.importacao',
                'res_id': imp.id,
            })
            imp.attachment_id = novo_anexo
        mapa[antiga['id']] = imp.id
        datas.append((imp.id, antiga['data_importacao']))
        criadas += 1
    _datas_de_criacao(cr, 'gzc_importacao', datas)

    linhas_origem = linhas_destino = 0
    if tem_linhas and mapa:
        antigos, novos = zip(*mapa.items())
        cr.execute(SQL("""
            UPDATE account_bank_statement_line l
               SET gzc_importacao_id = m.novo
              FROM unnest(%s::int[], %s::int[]) AS m(antigo, novo)
             WHERE l.gz_importacao_id = m.antigo AND l.gzc_importacao_id IS NULL""",
            list(antigos), list(novos)))
        env['account.bank.statement.line'].invalidate_model(['gzc_importacao_id'])
    if tem_linhas:
        linhas_origem = _contar(cr, SQL(
            "SELECT count(*) FROM account_bank_statement_line WHERE gz_importacao_id IS NOT NULL"))
        linhas_destino = _contar(cr, SQL("""
            SELECT count(*) FROM account_bank_statement_line l
              JOIN gzc_importacao i ON i.id = l.gzc_importacao_id
             WHERE i.legado_extrato_id = l.gz_importacao_id"""))
    return {
        'origem': len(linhas_antigas),
        'destino': _contar(cr, SQL(
            "SELECT count(*) FROM gzc_importacao WHERE legado_extrato_id IS NOT NULL")),
        'criadas': criadas,
        'linhas_origem': linhas_origem,
        'linhas_destino': linhas_destino,
        'sem_arquivo': sem_arquivo,
        'sha256_repetido': repetidos,
    }


# ---------------------------------------------------------------------------
# Postponed lines
# ---------------------------------------------------------------------------
def migrar_adiadas(env):
    """``gz_adiada_ate/_motivo`` -> ``gzc_adiada_ate/_motivo``, only postponements still due.

    A past date already means "back in the queue" in both suites (the daily
    jobs clear it), so it is not copied. ``gzc_estado`` is recomputed for the
    copied lines (the SQL write does not trigger it).
    """
    cr = env.cr
    if not column_exists(cr, T_LINHA, 'gz_adiada_ate'):
        return {'origem': 0, 'destino': 0, 'copiadas': 0}
    hoje = fields.Date.context_today(env['account.bank.statement.line'])
    cr.execute(SQL("""
        UPDATE account_bank_statement_line
           SET gzc_adiada_ate = gz_adiada_ate,
               gzc_adiada_motivo = COALESCE(gzc_adiada_motivo, gz_adiada_motivo)
         WHERE gz_adiada_ate > %s AND gzc_adiada_ate IS NULL
     RETURNING id""", hoje))
    ids = [r[0] for r in cr.fetchall()]
    Linha = env['account.bank.statement.line']
    Linha.invalidate_model(['gzc_adiada_ate', 'gzc_adiada_motivo'])
    if ids:
        env.add_to_compute(Linha._fields['gzc_estado'], Linha.browse(ids))
        Linha.flush_model(['gzc_estado'])
    return {
        'origem': _contar(cr, SQL(
            "SELECT count(*) FROM account_bank_statement_line WHERE gz_adiada_ate > %s", hoje)),
        'destino': _contar(cr, SQL(
            "SELECT count(*) FROM account_bank_statement_line "
            "WHERE gz_adiada_ate > %s AND gzc_adiada_ate = gz_adiada_ate", hoje)),
        'copiadas': len(ids),
    }


# ---------------------------------------------------------------------------
# Mass classification typed but not posted
# ---------------------------------------------------------------------------
def migrar_cash_coding(env):
    """``gz_cc_*`` of unreconciled lines -> ``gzc.sugestao`` ``lancar`` in "Check".

    The proposal is built with the engine's own types (``motor.tipos``) so the
    API reads it like any other; ``origem='manual'`` and ``dados['legado']``
    mark it. It is a *suggestion*: like every ``gzc.sugestao`` it is replaced
    when the engine recalculates the line (any later reconciliation or
    posting in the company moves the watermark) -- the typed classification
    is a hint for the first pass, not a durable record.
    """
    cr = env.cr
    resultado = {'origem': 0, 'destino': 0, 'criadas': 0, 'ja_com_sugestao': 0,
                 'conta_de_outra_empresa': 0}
    if not column_exists(cr, T_LINHA, 'gz_cc_account_id'):
        return resultado
    from odoo.addons.gz_conciliacao import motor as pacote_motor
    from odoo.addons.gz_conciliacao.motor import alocacao, tipos
    from odoo.addons.gz_conciliacao.services import contexto as svc_contexto
    from odoo.addons.gz_conciliacao.services.snapshot import centavos
    from odoo.addons.gz_conciliacao.services.sugestoes import impressao, proposta

    cr.execute(SQL("""
        SELECT l.id, l.gz_cc_account_id, l.gz_cc_analytic_id, l.gz_cc_partner_id,
               EXISTS (SELECT 1 FROM gzc_sugestao s WHERE s.statement_line_id = l.id) AS tem
          FROM account_bank_statement_line l
         WHERE l.gz_cc_account_id IS NOT NULL AND NOT COALESCE(l.is_reconciled, FALSE)
         ORDER BY l.company_id, l.id"""))
    pendentes = cr.fetchall()
    resultado['origem'] = len(pendentes)
    env = env(su=True)
    Linha = env['account.bank.statement.line']
    vals_list, hashes = [], {}
    agora = fields.Datetime.now()
    for linha_id, conta_id, analitica_id, parceiro_id, tem in pendentes:
        if tem:
            resultado['ja_com_sugestao'] += 1
            continue
        linha = Linha.browse(linha_id)
        conta = env['account.account'].browse(conta_id)
        if linha.company_id not in conta.company_ids or not linha.amount:
            resultado['conta_de_outra_empresa'] += 1
            continue
        company = linha.company_id
        if company.id not in hashes:
            hashes[company.id] = svc_contexto.hash_config(
                svc_contexto.config_empresa(company, com_historico=False))
        valor = centavos(linha.amount)
        parceiro = parceiro_id or None
        rateio = tipos.Rateio(account_id=conta_id, valor=valor, partner_id=parceiro,
                              analytic=((str(analitica_id), 100.0),) if analitica_id else (),
                              rotulo=linha.payment_ref or '')
        sug = tipos.Sugestao(
            linha_id=linha.id, acao=tipos.ACAO_LANCAR, faixa=tipos.FAIXA_AZUL,
            exibicao=tipos.EXIBICAO_CONFIRA, camada=tipos.CAMADA_NADA, valor=valor,
            alvo=tipos.Alvo(rateio=(rateio,), partner_id=parceiro),
            motivos=("Classification typed in the old mass classification grid, never posted",),
            origem='manual', versao_motor=pacote_motor.VERSAO_MOTOR)
        dados = sug.to_dict()
        # The fingerprint covers the proposal (engine 2.0.1, audit A-1), as the service does.
        marca = impressao(linha.id, valor, [], '', pacote_motor.VERSAO_MOTOR, hashes[company.id],
                          proposta=proposta(sug.acao, sug.faixa, sug.exibicao, None, dados))
        dados.update({
            'impressao': marca,
            'chave_k': list(alocacao.chave(sug.camada, 0, 0, linha.date, linha.id)),
            'config_hash': hashes[company.id],
            'legado': LEGADO_CC,
        })
        vals_list.append({
            'statement_line_id': linha.id,
            'acao': sug.acao,
            'faixa_motor': sug.faixa,
            'pronto': False,
            'exibicao': sug.exibicao,
            'camada': sug.camada,
            'dados': dados,
            'impressao': marca,
            'versao_motor': pacote_motor.VERSAO_MOTOR,
            'calculada_em': agora,
        })
    for i in range(0, len(vals_list), LOTE):
        env['gzc.sugestao'].create(vals_list[i:i + LOTE])
    resultado['criadas'] = len(vals_list)
    resultado['destino'] = _contar(cr, SQL("""
        SELECT count(*) FROM gzc_sugestao s
          JOIN account_bank_statement_line l ON l.id = s.statement_line_id
         WHERE s.dados ->> 'legado' = %s AND l.gz_cc_account_id IS NOT NULL
           AND NOT COALESCE(l.is_reconciled, FALSE)""", LEGADO_CC))
    return resultado


# ---------------------------------------------------------------------------
# Decisions
# ---------------------------------------------------------------------------
RESULTADO_RESOLUCAO = {
    'aceita': 'aceitou',
    'lote': 'aceitou',
    'ajustada': 'ajustou',
    'manual': 'manual',
    # "applied to similar lines": a human choice spread by hand, not an accepted suggestion.
    'regra_lote': 'manual',
}


def _criar_decisoes(env, vals_list, datas):
    Decisao = _ctx_silencioso(env)['gzc.decisao']
    criadas = Decisao
    for i in range(0, len(vals_list), LOTE):
        criadas |= Decisao.create(vals_list[i:i + LOTE])
    _datas_de_criacao(env.cr, 'gzc_decisao', list(zip(criadas.ids, datas)))
    return len(criadas)


def migrar_resolucoes(env):
    """``gz_resolucao*`` of the statement lines -> ``gzc.decisao`` channel ``legado``.

    The action is read from the line's own entry: a partial reconciliation on
    it means it was matched (``casar``), otherwise it was classified
    (``lancar``); an accepted transfer suggestion stays ``transferir``.
    ``create`` only (gzc.decisao refuses writes, not creates).
    """
    cr = env.cr
    if not column_exists(cr, T_LINHA, 'gz_resolucao'):
        return {'origem': 0, 'destino': 0, 'criadas': 0}
    tem_acao = column_exists(cr, T_LINHA, 'gz_sugestao_acao')
    cr.execute(SQL("""
        SELECT l.id, l.company_id, l.journal_id, l.move_id, l.amount, l.gz_resolucao,
               l.gz_resolucao_confianca, l.gz_resolucao_em, %s, l.write_uid,
               EXISTS (SELECT 1 FROM account_move_line aml
                         JOIN account_partial_reconcile p
                           ON p.debit_move_id = aml.id OR p.credit_move_id = aml.id
                        WHERE aml.move_id = l.move_id) AS casou
          FROM account_bank_statement_line l
         WHERE l.gz_resolucao IS NOT NULL
           AND NOT EXISTS (SELECT 1 FROM gzc_decisao d
                            WHERE d.statement_line_id = l.id AND d.chave = %s)
         ORDER BY l.id""",
        SQL("l.gz_sugestao_acao") if tem_acao else SQL("NULL"), CHAVE_RESOLUCAO))
    vals_list, datas = [], []
    for (linha_id, company_id, journal_id, move_id, amount, resolucao, confianca, em, sug_acao,
         autor, casou) in cr.fetchall():
        if sug_acao == 'transferencia' and resolucao in ('aceita', 'lote'):
            acao = 'transferir'
        else:
            acao = 'casar' if casou else 'lancar'
        vals_list.append({
            'statement_line_id': linha_id,
            'company_id': company_id,
            'journal_id': journal_id,
            'acao': acao,
            'valor': amount,
            'diferenca': 0.0,
            'move_ids': [(6, 0, [move_id])] if move_id else [],
            'resultado': RESULTADO_RESOLUCAO.get(resolucao, 'manual'),
            'canal': 'legado',
            'user_id': autor or SUPERUSER_ID,
            'chave': CHAVE_RESOLUCAO,
            'versao_motor': 'legado',
            'sugestao_json': {'legado': {'origem': 'gz_resolucao', 'resolucao': resolucao,
                                         'confianca': confianca, 'sugestao_acao': sug_acao}},
        })
        datas.append(em)
    criadas = _criar_decisoes(env, vals_list, datas)
    return {
        'origem': _contar(cr, SQL(
            "SELECT count(*) FROM account_bank_statement_line WHERE gz_resolucao IS NOT NULL")),
        'destino': _contar(cr, SQL(
            "SELECT count(*) FROM gzc_decisao d JOIN account_bank_statement_line l "
            "ON l.id = d.statement_line_id WHERE d.chave = %s AND l.gz_resolucao IS NOT NULL",
            CHAVE_RESOLUCAO)),
        'criadas': criadas,
    }


def migrar_decisoes_mcp(env):
    """``gz.conciliacao.decisao`` (gz_mcp) -> ``gzc.decisao`` channel ``legado``.

    Key ``legado:decisao:<old id>`` makes it idempotent (also for decisions
    whose statement line was deleted). The company is the line's when the
    line still exists (the old trail could record the user's company, D-4).
    """
    cr = env.cr
    if not table_exists(cr, 'gz_conciliacao_decisao'):
        return {'origem': 0, 'destino': 0, 'criadas': 0}
    cr.execute(SQL("""
        SELECT d.id, d.statement_line_id, COALESCE(l.company_id, d.company_id), l.journal_id,
               l.move_id, d.valor, d.move_line_id, d.account_id, d.partner_id, d.origem,
               d.pontuacao, d.aceita, d.sugeriu, d.decidido_por, d.decidido_em, d.descricao
          FROM gz_conciliacao_decisao d
     LEFT JOIN account_bank_statement_line l ON l.id = d.statement_line_id
         WHERE NOT EXISTS (SELECT 1 FROM gzc_decisao g WHERE g.chave = %s || d.id::text)
         ORDER BY d.id""", PREFIXO_DECISAO))
    vals_list, datas = [], []
    for (antigo_id, linha_id, company_id, journal_id, move_id, valor, aml_id, conta_id,
         parceiro_id, origem, pontuacao, aceita, sugeriu, autor, em, descricao) in cr.fetchall():
        if aceita:
            resultado = 'aceitou'
        elif sugeriu and sugeriu != aml_id:
            resultado = 'ajustou'
        else:
            resultado = 'manual'
        vals_list.append({
            'statement_line_id': linha_id or False,
            'company_id': company_id,
            'journal_id': journal_id or False,
            'acao': 'lancar' if (conta_id and not aml_id) else 'casar',
            'aml_ids': [(6, 0, [aml_id])] if aml_id else [],
            'move_ids': [(6, 0, [move_id])] if move_id else [],
            'valor': valor or 0.0,
            'diferenca': 0.0,
            'rateio_json': [{'account_id': conta_id, 'partner_id': parceiro_id}] if conta_id else False,
            'resultado': resultado,
            'canal': 'legado',
            'user_id': autor or SUPERUSER_ID,
            'chave': '%s%d' % (PREFIXO_DECISAO, antigo_id),
            'versao_motor': 'legado',
            'sugestao_json': {'legado': {'origem': 'gz.conciliacao.decisao', 'id': antigo_id,
                                         'camada': origem, 'pontuacao': pontuacao,
                                         'sugeriu': sugeriu, 'descricao': descricao}},
        })
        datas.append(em)
    criadas = _criar_decisoes(env, vals_list, datas)
    return {
        'origem': _contar(cr, SQL("SELECT count(*) FROM gz_conciliacao_decisao")),
        'destino': _contar(cr, SQL("SELECT count(*) FROM gzc_decisao WHERE chave LIKE %s",
                                   PREFIXO_DECISAO + '%')),
        'criadas': criadas,
    }


# ---------------------------------------------------------------------------
# Reconciliation models: direction inferred from history
# ---------------------------------------------------------------------------
def _casa_rotulo(regra, texto):
    texto = texto or ''
    param = regra.match_label_param or ''
    if not regra.match_label or not param:
        return True
    if regra.match_label == 'contains':
        return param.lower() in texto.lower()
    if regra.match_label == 'not_contains':
        return param.lower() not in texto.lower()
    try:
        return bool(re.search(param, texto))
    except re.error:
        return False


def inferir_sentido_regras(env):
    """Set ``gzc_sentido`` of the rules still at ``ambos`` from the reconciled lines.

    History = reconciled statement lines of the rule's company (and journals,
    if the rule restricts them) whose entry has a counterpart on one of the
    rule's accounts and whose label satisfies the rule's label condition.
    Only incoming -> ``entrada``; only outgoing -> ``saida``; mixed or no
    history -> unchanged. Written by SQL (no rule constraint involved) and
    listed in the marker for review.
    """
    cr = env.cr
    if not column_exists(cr, 'account_reconcile_model', 'gzc_sentido'):
        return {'analisadas': 0, 'inferidas': []}
    Regra = env['account.reconcile.model'].sudo()
    regras = Regra.search([('gzc_sentido', '=', 'ambos')])
    inferidas = []
    for regra in regras:
        contas = regra.line_ids.account_id.ids
        if not contas:
            continue
        diarios = regra.match_journal_ids.ids
        cr.execute(SQL("""
            SELECT DISTINCT l.id, l.amount, l.payment_ref
              FROM account_bank_statement_line l
              JOIN account_move_line aml ON aml.move_id = l.move_id
             WHERE l.company_id = %s AND l.is_reconciled
               AND aml.account_id = ANY(%s) %s""",
            regra.company_id.id, contas,
            SQL("AND l.journal_id = ANY(%s)", diarios) if diarios else SQL("")))
        entradas = saidas = 0
        for _id, amount, texto in cr.fetchall():
            if not _casa_rotulo(regra, texto):
                continue
            if amount > 0:
                entradas += 1
            elif amount < 0:
                saidas += 1
        sentido = 'entrada' if entradas and not saidas else 'saida' if saidas and not entradas else None
        if not sentido:
            continue
        cr.execute(SQL("UPDATE account_reconcile_model SET gzc_sentido = %s "
                       "WHERE id = %s AND gzc_sentido = 'ambos'", sentido, regra.id))
        inferidas.append({'id': regra.id, 'nome': regra.name, 'company_id': regra.company_id.id,
                          'sentido': sentido, 'entradas': entradas, 'saidas': saidas})
    Regra.invalidate_model(['gzc_sentido'])
    return {'analisadas': len(regras), 'inferidas': inferidas}


# ---------------------------------------------------------------------------
# Old crons, rebuild trigger, marker
# ---------------------------------------------------------------------------
def desativar_crons_antigos(env, ativo=False):
    """Deactivate (or, on uninstall, reactivate) the old reconciliation crons, by method."""
    Cron = env['ir.cron'].sudo().with_context(active_test=False)
    crons = Cron.browse()
    for metodo in CRONS_ANTIGOS:
        crons |= Cron.search([('model_id.model', '=', 'account.bank.statement.line'),
                              ('code', 'ilike', metodo)])
    crons.filtered(lambda c: c.active != ativo).write({'active': ativo})
    return crons.ids


def disparar_aprendizado_e_sugestoes(env):
    """V14: no synchronous rebuild; queue every company and wake the crons up."""
    from odoo.addons.gz_conciliacao.services import aprendizado
    aprendizado.agendar_reconstrucao(env, env['res.company'].sudo().search([]))
    cron = env.ref('gz_conciliacao.gzc_cron_sugerir_pendentes', raise_if_not_found=False)
    if cron:
        cron.sudo()._trigger()


def _informativo(env):
    """What is deliberately NOT migrated (counted for the record)."""
    cr = env.cr
    info = {'sugestoes_antigas_descartadas': 0, 'memoria_conciliacao_nao_migrada': 0}
    if column_exists(cr, T_LINHA, 'gz_sugestao_acao'):
        info['sugestoes_antigas_descartadas'] = _contar(cr, SQL(
            "SELECT count(*) FROM account_bank_statement_line "
            "WHERE gz_sugestao_acao IS NOT NULL AND gz_sugestao_acao <> 'nenhuma'"))
    if table_exists(cr, 'gz_conciliacao_memoria'):
        info['memoria_conciliacao_nao_migrada'] = _contar(
            cr, SQL("SELECT count(*) FROM gz_conciliacao_memoria"))
    return info


def migrar(env):
    """Run every copy and return the counts (origin / destination per item)."""
    env = env(su=True)
    resumo = {
        'fitid': migrar_fitid(env),
        'importacoes': migrar_importacoes(env),
        'adiadas': migrar_adiadas(env),
        'cash_coding': migrar_cash_coding(env),
        'decisoes_resolucao': migrar_resolucoes(env),
        'decisoes_mcp': migrar_decisoes_mcp(env),
        'regras_sentido': inferir_sentido_regras(env),
        'nao_migrado': _informativo(env),
    }
    env.flush_all()
    return resumo


def gravar_marcador(env, resumo):
    resumo = dict(resumo, executado_em=fields.Datetime.to_string(fields.Datetime.now()))
    env['ir.config_parameter'].sudo().set_param(PARAM_MIGRACAO, json.dumps(resumo, default=str))
    _logger.info("gzc migration: %s", json.dumps(
        {k: {kk: vv for kk, vv in v.items() if not isinstance(vv, list)}
         for k, v in resumo.items() if isinstance(v, dict)}, default=str))
    return resumo


def post_init_hook(env):
    resumo = migrar(env)
    desativar_crons_antigos(env)
    gravar_marcador(env, resumo)
    disparar_aprendizado_e_sugestoes(env)


def uninstall_hook(env):
    """Give the old suite its menus and crons back (V-A is reversible)."""
    for xmlid in MENUS_ANTIGOS:
        menu = env.ref(xmlid, raise_if_not_found=False)
        if menu:
            menu.sudo().active = True
    desativar_crons_antigos(env, ativo=True)

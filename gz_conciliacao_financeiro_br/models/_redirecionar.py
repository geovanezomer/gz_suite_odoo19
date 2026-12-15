# -*- coding: utf-8 -*-
"""Where the old entry points now lead (one place, used by models and tests)."""

XMLID_CONCILIAR = 'gz_conciliacao.conciliar'

#: Old window actions -> new action (decisao_admin §2.1: "actions antigas redirecionadas").
REDIRECIONAR = {
    'gz_financeiro_br.action_gz_extratos': XMLID_CONCILIAR,
    'gz_financeiro_br.action_gz_conciliacao': XMLID_CONCILIAR,
    'gz_financeiro_br.action_gz_cash_coding': XMLID_CONCILIAR,
    'gz_financeiro_br.action_gz_importar_ofx': XMLID_CONCILIAR,
    'gz_financeiro_br.action_gz_extrato_importado': 'gz_conciliacao.action_gzc_importacao',
}


def acao_conciliar(env, linha=None, aba=None):
    """Client action of the new workspace, optionally focused on one line and panel tab."""
    acao = env['ir.actions.actions']._for_xml_id(XMLID_CONCILIAR)
    params = dict(acao.get('params') or {})
    if linha:
        params.update({
            'statement_line_id': linha.id,
            'journal_id': linha.journal_id.id,
            'company_ids': [linha.company_id.id],
        })
    if aba:
        params['aba'] = aba
    acao['params'] = params
    return acao

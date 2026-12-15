# -*- coding: utf-8 -*-
"""
Renomeação dos menus do financeiro no vocabulário brasileiro.

Por que isto é um hook e não um arquivo de tradução
---------------------------------------------------
Um ``<menuitem>`` com ``name=`` grava o valor no **idioma base** (en_US).
Se a base roda em pt_BR, a tela continua exibindo a tradução original do
Odoo — o sintoma típico é "a ordem mudou mas os nomes não".

A saída natural seria um ``pt_BR.po``, mas o carregador de traduções do
Odoo **só aplica entradas cuja referência pertence ao próprio módulo**.
Uma entrada ``#: model:ir.ui.menu,name:account.menu_...`` dentro do ``.po``
do ``gz_financeiro_br`` é simplesmente ignorada. E editar o ``.po`` do
``account``, que é core, some na próxima atualização da imagem.

Restou gravar por código. O hook roda na instalação e em toda atualização
do módulo, o que também significa: se um ``-u account`` reaplicar a
tradução padrão por cima, basta um ``-u gz_financeiro_br`` para refazer.

Tudo num arquivo só — os nomes ficam versionados junto do código, em vez
de existirem apenas no banco de alguém.
"""
import logging

_logger = logging.getLogger(__name__)

# XML ID -> nome desejado.
# Inclui menus do account (core), do base_accounting_kit e do
# base_account_budget. Concentrar aqui é deliberado: dividir entre .po e
# hook obrigaria a lembrar qual nome mora onde.
MENUS = {
    # ---------- Clientes ----------
    'account.menu_finance_receivables': 'Clientes',
    'account.menu_action_move_out_invoice_type': 'Contas a Receber',
    'account.menu_account_customer': 'Cadastro de Clientes',
    'base_accounting_kit.menu_account_recurring_invoice':
        'Faturas Recorrentes (Planos)',
    'account.menu_action_account_payments_receivable': 'Pagamentos Clientes',
    'account.menu_action_move_out_refund_type': 'Notas de Crédito Clientes',
    'account.product_product_menu_sellable': 'Produtos & Serviços',
    'base_accounting_kit.customer_statements_menu': 'Relatórios de Cobrança',

    # ---------- Fornecedores ----------
    'account.menu_finance_payables': 'Fornecedores',
    'account.menu_action_move_in_invoice_type': 'Contas a Pagar',
    'account.menu_account_supplier': 'Cadastro de Fornecedores',
    'base_accounting_kit.menu_account_bulk_payment': 'Pagamentos em Lote',
    'account.menu_action_account_payments_payable': 'Pagamentos Fornecedores',
    'account.menu_action_move_in_refund_type': 'Notas de Crédito Fornecedores',
    'account.product_product_menu_purchasable': 'Produtos & Serviços',

    # ---------- Financeiro ----------
    'account.menu_finance_entries': 'Financeiro',
    'account.menu_action_move_journal_line_form': 'Lançamentos de Diário',
    # Diário é o livro; conta é o que ele movimenta. O nome duplo
    # evita a confusão com "Lançamentos de Diário", que é outra
    # tela — e é dali que se chega ao painel com o link de
    # conciliação do base_accounting_kit.
    'account.menu_action_account_journal_form': 'Diários | Contas',
    'account.menu_action_analytic_lines_tree': 'Itens Analíticos Avulsos',
    'base_account_budget.menu_act_budget_view': 'Definição de Orçamento',
    'base_accounting_kit.menu_action_account_asset_asset_form':
        'Gestão de Ativos',
    'base_accounting_kit.menu_lock_dates': 'Datas de Bloqueio',
    'account.account_closing_menu': 'Fechamento',
    'account.menu_action_secure_entries': 'Proteger Lançamentos',

    # ---------- Revisar ----------
    'account.account_audit_menu': 'Revisar',
    'account.menu_action_account_moves_all': 'Itens de Diário',
    'account.account_audit_trail_menu': 'Trilha de Auditoria',

    # ---------- Relatórios ----------
    'account.menu_finance_reports': 'Relatórios',
    'base_accounting_kit.account_reports_generic_statements': 'Demonstrações',
    'base_accounting_kit.account_reports_daily_reports': 'Livros Diários',
    'base_accounting_kit.menu_aged_trial_balance': 'Antiguidade de Saldos',
    'base_accounting_kit.account_reports_audit': 'Auditoria',
    'base_accounting_kit.account_reports_partner': 'Por Parceiro',
    'account.account_reports_management_menu': 'Gerenciais',
    'base_account_budget.menu_act_crossovered_budget_lines_view':
        'Acompanhamento de Orçamento',
    'base_accounting_kit.menu_account_fx_revaluation': 'Reavaliação Cambial',

    # ---------- Deste módulo ----------
    # O grupo "Posições Consolidadas" e os itens Contas a Pagar/Receber
    # dele saíram na 19.0.7.0.0: duplicavam telas que já existiam em
    # Fornecedores e Clientes. Os xmlids removidos não constam mais aqui —
    # o hook tolera ausência, mas manter descreveria um menu que não existe.
    'gz_financeiro_br.menu_gz_vencidos_pagar': 'Vencidos',
    'gz_financeiro_br.menu_gz_vencidos_receber': 'Vencidos',
    'gz_financeiro_br.menu_gz_acc_conciliacao': 'Conciliação Bancária',
    'gz_financeiro_br.menu_gz_relatorio_pagamentos': 'Relatórios de Pagamentos',
    'gz_financeiro_br.menu_gz_notas_fiscais': 'Notas Fiscais',
    'gz_financeiro_br.menu_gz_notas_saida': 'Listar Notas de Saída',
    # A tela de entrada vive no gz_mcp, dono do modelo
    # gz.nfe.recebida. Aqui só renomeamos e reparentamos, se existir.
    'gz_mcp.menu_gz_nfe_recebidas':
        'Listar Notas de Entrada',
    'gz_mcp.menu_gz_nfe_sincronizar':
        'Sincronizar NF-e Recebidas',
    'gz_fechamento.menu_gz_fechamento_mes': 'Fechamento do Mês',
    'gz_fechamento.menu_gz_fechamento_historico':
        'Histórico de Fechamentos',
    # Menus do gz_emissao_rapida: o hook aplica se o módulo estiver
    # instalado e ignora em silêncio se não estiver.
    'gz_emissao_rapida.menu_gz_emissao_registro': 'Emissões Rápidas',
    'gz_emissao_rapida.menu_gz_emissao_link': 'Link de Acesso',
}

# Ações cujo nome aparece no cabeçalho da tela.
ACOES = {
    'gz_financeiro_br.action_gz_contas_pagar': 'Contas a Pagar',
    'gz_financeiro_br.action_gz_contas_receber': 'Contas a Receber',
    'gz_financeiro_br.action_gz_vencidos_pagar': 'Títulos a Pagar Vencidos',
    'gz_financeiro_br.action_gz_vencidos_receber':
        'Títulos a Receber Vencidos',
    'gz_financeiro_br.action_gz_conciliacao': 'Conciliação Bancária',
    'gz_financeiro_br.action_gz_relatorio_pagamentos': 'Relatórios de Pagamentos',
    'gz_mcp.action_gz_nfe_recebida': 'Notas de Entrada',
    'gz_financeiro_br.action_gz_notas_saida': 'Notas de Saída',
}


# Menus de outros módulos que devem ser realocados para dentro dos
# containers deste. Chave -> (xml id do menu, xml id do novo pai, sequência).
#
# Existe porque a tela e o menu pertencem ao módulo dono do modelo, e a
# organização dos menus pertence a este. Antes a view de gz.nfe.recebida
# era declarada aqui, o que obrigava este módulo a depender do
# gz_mcp — e, por transitividade, do odoo_mcp_manager
# com pydantic, mcp e jinja2. Uma camada de apresentação de 341 linhas
# arrastando a stack de IA inteira.
#
# Reparentar resolve sem dependência em nenhuma das direções: se o outro
# módulo não estiver instalado, o menu não existe e nada acontece.
REPARENTAR = {
    'gz_mcp.menu_gz_nfe_recebidas': (
        'gz_financeiro_br.menu_gz_notas_fiscais', 20),
    # A sincronização nasce sob Fornecedores, ao lado da tela que ela
    # alimenta. Mas o operador procura por ela em "Notas Fiscais", junto
    # das notas de entrada e saída — que é onde ele já está quando pensa
    # em buscar nota nova. Fica logo depois de "Listar Notas de Entrada".
    'gz_mcp.menu_gz_nfe_sincronizar': (
        'gz_financeiro_br.menu_gz_notas_fiscais', 25),
    # O gz_fechamento já ancora seus menus em account.account_audit_menu,
    # que este módulo renomeia para "Revisar". Reparentar aqui garante a
    # posição mesmo que o Odoo mude o padrão do menu de auditoria.
    'gz_fechamento.menu_gz_fechamento_mes': (
        'account.account_audit_menu', 5),
    'gz_fechamento.menu_gz_fechamento_historico': (
        'account.account_audit_menu', 6),
}


def _reparentar(env):
    """Move menus de outros módulos para dentro dos containers daqui."""
    movidos, ausentes = 0, []
    for xmlid, (pai_xmlid, sequencia) in REPARENTAR.items():
        menu = env.ref(xmlid, raise_if_not_found=False)
        pai = env.ref(pai_xmlid, raise_if_not_found=False)
        if not menu or not pai:
            ausentes.append(xmlid)
            continue
        try:
            menu.write({'parent_id': pai.id, 'sequence': sequencia})
            movidos += 1
        except Exception as exc:  # noqa: BLE001
            _logger.warning('GZ menus: falha ao reparentar %s: %s', xmlid, exc)
    return movidos, ausentes


def _idiomas_ativos(env):
    """Idiomas instalados na base, mais o idioma base.

    Gravar em todos evita o caso de alguém trocar o idioma do usuário e
    ver metade dos menus voltar ao original.
    """
    codigos = env['res.lang'].with_context(active_test=False).search(
        [('active', '=', True)]
    ).mapped('code')
    return sorted(set(codigos) | {'en_US'})


def _renomear(env, mapa, modelo):
    aplicados, ausentes = 0, []
    idiomas = _idiomas_ativos(env)
    for xmlid, nome in mapa.items():
        registro = env.ref(xmlid, raise_if_not_found=False)
        if not registro:
            # Módulo não instalado nesta base. Não é erro: o hook precisa
            # funcionar mesmo onde o base_accounting_kit não existe.
            ausentes.append(xmlid)
            continue
        try:
            for lang in idiomas:
                registro.with_context(lang=lang).name = nome
            aplicados += 1
        except Exception as exc:  # noqa: BLE001
            _logger.warning('GZ menus: falha ao renomear %s: %s', xmlid, exc)
    return aplicados, ausentes


def renomear_menus(env):
    """Aplica os nomes brasileiros aos menus e ações do financeiro."""
    # Reparentar antes de renomear: o menu movido também está no mapa
    # MENUS, e assim recebe nome e posição na mesma passada.
    movidos, mov_faltando = _reparentar(env)
    menus_ok, menus_faltando = _renomear(env, MENUS, 'ir.ui.menu')
    acoes_ok, acoes_faltando = _renomear(env, ACOES, 'ir.actions.act_window')

    _logger.info(
        'GZ menus: %s menu(s) reparentado(s).', movidos)
    _logger.info(
        'GZ menus: %s menus e %s ações renomeados em %s. '
        '%s registro(s) ausente(s) (módulo não instalado).',
        menus_ok, acoes_ok, ', '.join(_idiomas_ativos(env)),
        len(menus_faltando) + len(acoes_faltando),
    )
    if menus_faltando or acoes_faltando:
        _logger.info('GZ menus: ausentes -> %s',
                     ', '.join(menus_faltando + acoes_faltando))
    return {'menus': menus_ok, 'acoes': acoes_ok, 'reparentados': movidos,
            'ausentes': menus_faltando + acoes_faltando + mov_faltando}


# ══════════════════════════════════════════════════════════════════════
# Absorvido do gz_financeiro_br na consolidação (etapa 3).
#
# <menuitem name="..."/> grava APENAS no en_US. Em base pt_BR o menu
# aparece com o texto inglês até que alguém escreva a tradução. O hook
# resolve na instalação; o <function> em data/fluxo_traducoes.xml
# reaplica a cada atualização, porque o hook NÃO roda em update.
#
# Os xmlids foram reescritos de gz_financeiro_br.* para
# gz_financeiro_br.* — sem isso o env.ref devolveria vazio e as
# traduções silenciosamente não seriam aplicadas.
MENUS_PT_BR = {
    "gz_financeiro_br.menu_gz_fluxo_em_account_root": "Fluxo de Caixa",
    "gz_financeiro_br.menu_gz_fluxo_projetado_em_account": "FC Projetado",
    "gz_financeiro_br.menu_gz_fluxo_direto_em_account": "FC Método Direto",
    "gz_financeiro_br.menu_contas_sem_linha_dfc": "Contas sem linha da DFC",
}

ACOES_PT_BR = {
    "gz_financeiro_br.action_gz_fluxo_dashboard": "Fluxo de Caixa Projetado",
    "gz_financeiro_br.action_gz_fluxo_direto": "Fluxo de Caixa - Método Direto",
    "gz_financeiro_br.action_contas_sem_linha_dfc": "Contas sem linha da DFC",
}


def _pt_br_ativo(env):
    """O idioma pt_BR está instalado neste banco?

    **Sem esta verificação a instalação do zero ABORTA** com
    `UserError: Invalid language code: pt_BR`.

    Descoberto em 30/08/2026, na primeira tentativa de rodar a suíte de
    testes num banco limpo. No banco de trabalho o português já estava
    ativo, então o defeito nunca aparecia — e é assim que erro de
    instalação limpa passa meses despercebido.

    **A primeira versão usava `active_test=False` e falhou de novo.**
    O registro de `res.lang` existe no banco mesmo desativado — é o
    catálogo de idiomas que o Odoo instala sempre. O que ele recusa é
    escrever em idioma NÃO ATIVO.

    Por isso a busca precisa respeitar o `active`: o padrão do `search`
    já faz isso, e `active_test=False` era exatamente o oposto do que
    a verificação pede.
    """
    return bool(env["res.lang"].search_count([("code", "=", "pt_BR")]))


def aplicar_traducoes(env):
    # Sem pt_BR instalado não há o que traduzir — e tentar escrever
    # levanta UserError, derrubando a instalação inteira.
    if not _pt_br_ativo(env):
        _logger.info(
            "gz_financeiro_br: pt_BR não ATIVO; traduções puladas. "
            "Ative o idioma em Configurações → Traduções e atualize o "
            "módulo para aplicá-las.")
        return
    for xmlid, nome in MENUS_PT_BR.items():
        menu = env.ref(xmlid, raise_if_not_found=False)
        if menu:
            menu.with_context(lang="pt_BR").name = nome
    for xmlid, nome in ACOES_PT_BR.items():
        acao = env.ref(xmlid, raise_if_not_found=False)
        if acao:
            acao.with_context(lang="pt_BR").name = nome
    _logger.info("gz_financeiro_br: traducoes pt_BR aplicadas")


def aplicar_traducoes_fluxo(env):
    # Sem pt_BR instalado não há o que traduzir — e tentar escrever
    # levanta UserError, derrubando a instalação inteira.
    if not _pt_br_ativo(env):
        _logger.info(
            "gz_financeiro_br: pt_BR não ATIVO; traduções puladas. "
            "Ative o idioma em Configurações → Traduções e atualize o "
            "módulo para aplicá-las.")
        return
    for xmlid, nome in MENUS_PT_BR.items():
        menu = env.ref(xmlid, raise_if_not_found=False)
        if menu:
            menu.with_context(lang="pt_BR").name = nome
    for xmlid, nome in ACOES_PT_BR.items():
        acao = env.ref(xmlid, raise_if_not_found=False)
        if acao:
            acao.with_context(lang="pt_BR").name = nome
    _logger.info("gz_financeiro_br: traduções do fluxo aplicadas")


def post_init_hook(env):
    """Chamado pelo Odoo na instalação e em cada atualização do módulo.

    Os três módulos consolidados na etapa 3 tinham post_init_hook com o
    MESMO nome. Ao juntá-los, só um sobreviveria — e os outros dois
    deixariam de rodar sem erro nenhum: menus em inglês e painel não
    aplicado, sintomas que ninguém associa a hook perdido.

    Encadeados aqui, na ordem em que dependem uns dos outros:
    reparentar/renomear menus primeiro, porque os passos seguintes
    referenciam menus que só existem depois disso.
    """
    renomear_menus(env)
    aplicar_traducoes_fluxo(env)
    # Absorvido do gz_financeiro_br: substitui o menu pelo painel.
    # A lógica vive em models/painel_ir_ui_menu.py e é chamada também
    # por <function> a cada atualização — o hook garante a primeira
    # instalação sem duplicar a regra em dois lugares.
    env["ir.ui.menu"]._gz_aplicar_painel()

# -*- coding: utf-8 -*-
"""Exporta movimentos reais para o formato do corpus dourado (T0.1) — SOMENTE LEITURA.

Este arquivo fica em ``tools/`` (fora do módulo carregado: nem ``__init__.py`` nem o
manifesto o importam).  Ele roda dentro do ``odoo-bin shell``, lê o banco e grava um
JSON no formato de ``motor/tipos.py`` (``CasoCorpus``, sem ``esperado``) mais um
arquivo lateral ``<saida>.feito.json`` com o que foi feito de verdade em cada linha
(dica para a rotulagem).  Nada é gravado no banco: o script termina com
``env.cr.rollback()``.

O JSON gerado contém dados reais (CNPJ, nomes, históricos).  **Nunca** o coloque
dentro do módulo nem no git: grave em pasta temporária e passe-o logo pelo
``tools/anonimizar_corpus.py``; só o resultado anonimizado e rotulado entra em
``tests/corpus/real/``.

Como usar (Docker local sobre CÓPIA da produção; nunca na produção)
-------------------------------------------------------------------

1. Restaure a cópia da produção no Docker local (skill convsul-odoo) e abra o shell::

       odoo-bin shell -c /etc/odoo/odoo.conf -d gzcon --no-http

2. No shell::

       exec(open('/mnt/extra-addons/gz_conciliacao/tools/exportar_corpus_real.py').read())
       exportar(env, empresas=['FOR', 'MFU', 'IMB', 'ICA', 'GPR'],
                inicio='2026-06-01', fim='2026-08-31',
                saida='/tmp/corpus_real_bruto.json')

   ``empresas`` aceita ids de ``res.company`` ou trechos do nome.  Gera um caso por
   empresa e por mês: ``linhas`` = todas as linhas de extrato da empresa no mês
   (inclusive as já conciliadas, exportadas como pendentes para que o motor as
   "reveja"); ``candidatos`` = itens abertos hoje na janela de vencimento + os itens
   que cada linha conciliada efetivamente baixou, com o resíduo de antes da
   conciliação; ``linhas_contraparte`` = linhas das empresas com par ativo
   (``gzc.par.empresa``) no mês ±2 dias; ``regras``, ``padroes`` e ``pares`` quando
   os modelos existem.

3. Fora do Odoo::

       python3 tools/anonimizar_corpus.py anonimizar /tmp/corpus_real_bruto.json \\
           --saida-json /tmp/corpus_real_anon.json --saida-csv /tmp/rotulagem.csv

Limitações conhecidas (aproximações da reconstrução histórica)
--------------------------------------------------------------
* Itens abertos são os abertos **hoje**; um título baixado por uma linha fora do
  período não aparece como candidato.
* Linhas de extrato da mesma empresa ficam só em ``linhas`` (o lote); o motor deve
  tratá-las como contraparte de transferência umas das outras, como o serviço faz.
* Transferências já conciliadas entre si (dois itens de trânsito) não geram
  candidato de trânsito; a dica ``feito`` registra "transferência".
"""
import datetime
import json

TIPOS_LIQUIDEZ = ("asset_cash", "liability_credit_card")


def _centavos(valor):
    return int(round((valor or 0.0) * 100))


def _iso(data):
    return data.isoformat() if data else None


def _texto_detalhes(valor):
    if not valor:
        return ""
    if isinstance(valor, dict):
        return " ".join(_texto_detalhes(v) for v in valor.values())
    if isinstance(valor, (list, tuple)):
        return " ".join(_texto_detalhes(v) for v in valor)
    return str(valor)


def _campo(registro, *nomes, padrao=None):
    """First existing field among ``nomes`` (gzc_* new, gz_* legacy), else ``padrao``."""
    for nome in nomes:
        if nome in registro._fields:
            return registro[nome]
    return padrao


def _id(registro):
    return registro.id if registro else None


def _empresas(env, empresas):
    Company = env["res.company"].sudo()
    if not empresas:
        return Company.search([])
    achadas = Company.browse()
    for item in empresas:
        if isinstance(item, int):
            achadas |= Company.browse(item).exists()
        else:
            achadas |= Company.search([("name", "ilike", item)])
    return achadas


def _meses(inicio, fim):
    atual = inicio.replace(day=1)
    while atual <= fim:
        proximo = (atual.replace(day=28) + datetime.timedelta(days=4)).replace(day=1)
        yield max(atual, inicio), min(proximo - datetime.timedelta(days=1), fim)
        atual = proximo


def _config(company, hoje):
    def g(nome, padrao):
        return company[nome] if nome in company._fields and company[nome] not in (False, None) else padrao

    contas = {}
    for natureza in ("tarifa", "juros_pagos", "juros_recebidos", "desconto_concedido",
                     "desconto_obtido", "arredondamento"):
        conta = g("gzc_conta_%s_id" % natureza, False)
        if conta:
            contas[natureza] = conta.id
    return {
        "company_id": company.id,
        "hoje": _iso(hoje),
        "tol_valor": _centavos(g("gzc_tol_valor", 0.0)),
        "dif_abs": _centavos(g("gzc_dif_abs", 1.0)),
        "dif_pct_bp": int(round(g("gzc_dif_pct", 0.5) * 100)),
        "janela_antes": g("gzc_janela_antes", 90),
        "janela_depois": g("gzc_janela_depois", 30),
        "janela_verde": g("gzc_janela_verde", 10),
        "teto_pronto": _centavos(g("gzc_teto_pronto", 5000.0)),
        "exigir_parceiro": bool(g("gzc_exigir_parceiro", True)),
        "disjuntor_ativo": bool(g("gzc_disjuntor_ativo", False)),
        "contas_diferenca": contas,
        "conta_transferencia_id": company.transfer_account_id.id or None,
        "documentos_empresa": [company.vat] if company.vat else [],
    }


def _linha(st_line, company):
    move = st_line.move_id
    estrangeira = bool(st_line.foreign_currency_id) or (
        st_line.journal_id.currency_id and st_line.journal_id.currency_id != company.currency_id)
    try:
        from odoo.tools import html2plaintext
        narracao = html2plaintext(move.narration or "") if move.narration else ""
    except Exception:  # noqa: BLE001 - narration is only a hint
        narracao = ""
    bloqueado = bool(company._get_lock_date_violations(
        st_line.date, fiscalyear=True, sale=False, purchase=False, tax=False, hard=True))
    dados = {
        "id": st_line.id,
        "company_id": company.id,
        "journal_id": st_line.journal_id.id,
        "data": _iso(st_line.date),
        "valor": _centavos(st_line.amount),
        "texto": st_line.payment_ref or "",
        "texto_bruto": " ".join(p for p in (_texto_detalhes(st_line.transaction_details), narracao) if p),
        "partner_id": st_line.partner_id.id or None,
        "fitid": _campo(st_line, "gzc_fitid", "gz_fitid", padrao=False) or None,
        "moeda_estrangeira": bool(estrangeira),
        "periodo_bloqueado": bloqueado,
        "possivel_duplicata": bool(_campo(st_line, "gzc_possivel_duplicata", padrao=False)),
    }
    if dados["valor"] == 0:
        return None
    return dados


def _candidato(aml, residual_centavos, transferencia_id):
    move = aml.move_id
    if aml.account_id.id == transferencia_id:
        tipo = "transito"
    elif move.origin_payment_id and aml.account_id.account_type not in ("asset_receivable", "liability_payable"):
        tipo = "pagamento"
    else:
        tipo = "titulo"
    return {
        "aml_id": aml.id,
        "move_id": move.id,
        "company_id": aml.company_id.id,
        "account_id": aml.account_id.id,
        "tipo": tipo,
        "residual": residual_centavos,
        "data": _iso(aml.date),
        "vencimento": _iso(aml.date_maturity),
        "account_type": aml.account_id.account_type or "",
        "partner_id": aml.partner_id.id or None,
        "partner_nome": aml.partner_id.name or "",
        "partner_vat": aml.partner_id.vat or None,
        "nome_move": move.name or "",
        "ref": move.ref or "",
    }


def _residual_antes(aml, linhas_extrato):
    """Residual of ``aml`` before the partials that link it to ``linhas_extrato`` moves."""
    residual = aml.amount_residual
    for parcial in aml.matched_debit_ids | aml.matched_credit_ids:
        outra = parcial.credit_move_id if parcial.debit_move_id == aml else parcial.debit_move_id
        if outra.move_id.statement_line_id in linhas_extrato:
            residual += parcial.amount if parcial.debit_move_id == aml else -parcial.amount
    return residual


def _feito(st_line, transferencia_id):
    if not st_line.is_reconciled:
        return "pendente"
    _liquidez, _transitoria, outras = st_line._seek_for_lines()
    partes = []
    for linha in outras:
        casadas = (linha.matched_debit_ids.debit_move_id | linha.matched_credit_ids.credit_move_id) - linha
        if linha.account_id.id == transferencia_id:
            partes.append("transferencia")
        elif casadas:
            partes.append("casou " + ", ".join(sorted(set(casadas.move_id.mapped("name")))))
        else:
            partes.append("lancou %s %s%s" % (linha.account_id.code or "", linha.account_id.name or "",
                                               (" / " + linha.partner_id.name) if linha.partner_id else ""))
    return "; ".join(partes) or "conciliada"


def _regras(env, company):
    if "account.reconcile.model" not in env:
        return []
    saida = []
    for regra in env["account.reconcile.model"].sudo().search(
            [("company_id", "=", company.id)], order="sequence, id"):
        linhas = []
        usa_imposto = False
        for linha in regra.line_ids:
            usa_imposto = usa_imposto or bool(linha.tax_ids)
            if not linha.account_id:
                continue
            linhas.append({
                "account_id": linha.account_id.id,
                "amount_type": linha.amount_type if linha.amount_type in (
                    "fixed", "percentage", "percentage_st_line", "regex") else "percentage",
                "amount_string": linha.amount_string or "100",
                "partner_id": linha.partner_id.id or None,
                "analytic": {str(k): v for k, v in (linha.analytic_distribution or {}).items()},
                "rotulo": linha.label or "",
            })
        saida.append({
            "id": regra.id, "company_id": company.id, "nome": regra.name or "",
            "sequence": regra.sequence, "trigger": regra.trigger or "manual",
            "destino": _campo(regra, "gzc_destino", padrao="sugerir") or "sugerir",
            "sentido": _campo(regra, "gzc_sentido", padrao="ambos") or "ambos",
            "journal_ids": regra.match_journal_ids.ids,
            "match_amount": regra.match_amount or None,
            "match_amount_min": _centavos(regra.match_amount_min),
            "match_amount_max": _centavos(regra.match_amount_max),
            "match_label": regra.match_label or None,
            "match_label_param": regra.match_label_param or "",
            "partner_ids": regra.match_partner_ids.ids,
            "documento": _campo(regra, "gzc_documento", padrao=False) or None,
            "mapped_partner_id": regra.mapped_partner_id.id or None,
            "usa_imposto": bool(_campo(regra, "gzc_usa_imposto", padrao=usa_imposto)),
            "write_date": str(regra.write_date or ""),
            "linhas": linhas,
        })
    return saida


def _padroes(env, company):
    """``gzc.padrao`` (T3).  Field names follow the board decision §3.8."""
    if "gzc.padrao" not in env:
        return []
    saida = []
    for p in env["gzc.padrao"].sudo().search([("company_id", "=", company.id)]):
        saida.append({
            "id": p.id, "company_id": company.id, "sentido": p.sentido, "tipo": p.tipo,
            "tipo_chave": p.tipo_chave, "chave": p.chave,
            "destino_account_id": _id(_campo(p, "destino_account_id")),
            "destino_partner_id": _id(_campo(p, "destino_partner_id")),
            "estado": _campo(p, "estado", padrao="ativo") or "ativo",
            "n_pos": _campo(p, "n_pos", padrao=0) or 0, "n_neg": _campo(p, "n_neg", padrao=0) or 0,
            "predominancia": float(_campo(p, "predominancia", padrao=0.0) or 0.0),
            "ultimo_negativo_em": _iso(_campo(p, "ultimo_negativo_em", padrao=None) or None),
            "mediana_valor": _centavos(_campo(p, "mediana_valor", padrao=0.0)) or None,
        })
    return saida


def _pares(env, company):
    if "gzc.par.empresa" not in env:
        return []
    saida = []
    for par in env["gzc.par.empresa"].sudo().with_context(active_test=False).search(
            [("company_id", "=", company.id)]):
        saida.append({
            "company_id": company.id, "company_par_id": par.company_par_id.id,
            "account_id": par.account_id.id, "partner_id": par.partner_id.id or None,
            "documento": par.company_par_id.vat or "",
            "ativo": bool(_campo(par, "active", "ativo", padrao=True)),
        })
    return saida


def exportar(env, empresas=None, inicio=None, fim=None, saida="/tmp/corpus_real_bruto.json"):
    """Write the raw (NOT anonymized) corpus JSON and ``<saida>.feito.json``; read-only."""
    inicio = datetime.date.fromisoformat(inicio) if isinstance(inicio, str) else inicio
    fim = datetime.date.fromisoformat(fim) if isinstance(fim, str) else fim
    hoje = datetime.date.today()
    StLine = env["account.bank.statement.line"].sudo()
    Aml = env["account.move.line"].sudo()
    casos, feito = [], {}
    try:
        for company in _empresas(env, empresas):
            env_c = env(context=dict(env.context, allowed_company_ids=[company.id]))
            cfg = _config(company, hoje)
            transferencia_id = company.transfer_account_id.id
            pares = _pares(env_c, company)
            regras = _regras(env_c, company)
            padroes = _padroes(env_c, company)
            for ini, fim_mes in _meses(inicio, fim):
                st_lines = StLine.search([("company_id", "=", company.id), ("date", ">=", ini),
                                          ("date", "<=", fim_mes)], order="date, id")
                linhas = [d for d in (_linha(s, company) for s in st_lines) if d]
                if not linhas:
                    continue
                suspensas = st_lines.journal_id.suspense_account_id.ids
                # Items that the period's lines actually settled, with residual before.
                candidatos = {}
                for st_line in st_lines.filtered("is_reconciled"):
                    _liq, _sus, outras = st_line._seek_for_lines()
                    for linha in outras:
                        alvos = (linha.matched_debit_ids.debit_move_id
                                 | linha.matched_credit_ids.credit_move_id) - linha
                        for aml in alvos.filtered(lambda a: not a.move_id.statement_line_id):
                            candidatos[aml.id] = _candidato(
                                aml, _centavos(_residual_antes(aml, st_lines)), transferencia_id)
                # Items open today in the maturity window (core domain, decision §3.2).
                janela_ini = ini - datetime.timedelta(days=cfg["janela_antes"])
                janela_fim = fim_mes + datetime.timedelta(days=cfg["janela_depois"])
                abertos = Aml.search([
                    ("parent_state", "=", "posted"), ("company_id", "=", company.id),
                    ("reconciled", "=", False), ("account_id.reconcile", "=", True),
                    ("account_id", "not in", suspensas),
                    ("account_id.account_type", "not in", TIPOS_LIQUIDEZ),
                    ("statement_line_id", "not in", st_lines.ids),
                    ("display_type", "not in", ("line_section", "line_subsection", "line_note")),
                    "|", ("account_id.account_type", "not in", ("asset_receivable", "liability_payable")),
                    ("payment_id", "=", False),
                    "|", "&", ("date_maturity", ">=", janela_ini), ("date_maturity", "<=", janela_fim),
                    "&", ("date_maturity", "=", False), "&", ("date", ">=", janela_ini), ("date", "<=", janela_fim),
                ], order="date_maturity, id", limit=20000)
                for aml in abertos:
                    if aml.amount_residual and aml.id not in candidatos:
                        candidatos[aml.id] = _candidato(aml, _centavos(aml.amount_residual), transferencia_id)
                contraparte = []
                for par in pares:
                    if not par["ativo"]:
                        continue
                    outras = StLine.search([
                        ("company_id", "=", par["company_par_id"]),
                        ("date", ">=", ini - datetime.timedelta(days=2)),
                        ("date", "<=", fim_mes + datetime.timedelta(days=2))])
                    par_company = env["res.company"].sudo().browse(par["company_par_id"])
                    contraparte += [d for d in (_linha(s, par_company) for s in outras) if d]
                caso_id = "real_%s_%s" % (company.id, ini.strftime("%Y%m"))
                casos.append({
                    "id": caso_id,
                    "descricao": "Movimentos reais da empresa %s em %s (exportado em %s)." % (
                        company.id, ini.strftime("%m/%Y"), hoje.isoformat()),
                    "config": cfg, "linhas": linhas, "linhas_contraparte": contraparte,
                    "candidatos": [c for c in candidatos.values() if c["residual"]],
                    "regras": regras, "padroes": padroes, "pares": pares,
                    "tags": ["real", "empresa_%s" % company.id],
                })
                for st_line in st_lines:
                    feito["%s:%s" % (caso_id, st_line.id)] = _feito(st_line, transferencia_id)
    finally:
        env.cr.rollback()  # read-only by construction
    with open(saida, "w", encoding="utf-8") as arquivo:
        json.dump(casos, arquivo, ensure_ascii=False, indent=1)
    with open(saida + ".feito.json", "w", encoding="utf-8") as arquivo:
        json.dump(feito, arquivo, ensure_ascii=False, indent=1)
    total = sum(len(c["linhas"]) for c in casos)
    print("exportados %d casos, %d linhas -> %s (DADOS REAIS: anonimize antes de versionar)" % (
        len(casos), total, saida))
    return saida

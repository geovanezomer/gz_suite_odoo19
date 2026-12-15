# -*- coding: utf-8 -*-
"""Sombra offline da conciliacao (decisao_admin T19, D2, 1.1(c)) - SOMENTE LEITURA.

Roda dentro do ``odoo shell`` sobre uma COPIA da producao em que a V-A ja foi instalada
(``-u gz_financeiro_br,gz_mcp -i gz_conciliacao``; as pontes entram por auto_install).
Nunca na producao. Nada e gravado: o motor roda em memoria (sem ``gzc.sugestao``) e o
script termina com ``env.cr.rollback()``.

Uso (o shell do Odoo 19 executa o stdin com ``__name__ == '__main__'``)::

    odoo shell -d gzcon_sombra --no-http < /mnt/extra-addons/gz_conciliacao/tools/sombra.py

Variaveis de ambiente opcionais: ``SOMBRA_SAIDA`` (padrao ``/tmp/sombra_relatorio``),
``SOMBRA_MESES`` (padrao 3), ``SOMBRA_PADROES`` (``temporal`` ou ``nenhum``),
``SOMBRA_HOJE`` (AAAA-MM-DD, para ensaio). Para so carregar as funcoes (testes)::

    SOMBRA_SO_DEFINIR = True; exec(open('.../tools/sombra.py').read()); executar(env)

Gera ``<saida>.json``, ``<saida>.md`` e ``<saida>_gate.txt``:

(a) empresas: id, nome, ``parent_id`` e raiz do CNPJ (risco V2);
(b) marcador ``gz_conciliacao.migracao_ok``: origem x destino por item, conflitos de
    FITID e recontagem agora;
(c) pendentes de hoje por empresa e diario: exibicao (pronto/confira/atencao/sem) e camadas
    calculadas pelo pipeline real (snapshot -> candidatos -> contexto -> motor), sem gravar;
(d) comparativo dos ultimos N meses: para cada linha conciliada, reconstroi o estado
    "antes" (como ``tools/exportar_corpus_real.py``: linha pendente, itens que ela baixou
    com o residuo anterior + itens abertos hoje na janela), roda o motor novo e compara com
    a decisao real (o lancamento da linha) e com a sugestao antiga ``gz_sugestao_*``;
(e) gate: verde novo >= 98% e >= antigo em cada empresa; migracao batendo; corpus
    sintetico sem verde falso.

Reconstrucao (limites declarados no relatorio): o parceiro gravado na linha depois da
conciliacao NAO entra (seria a resposta); o periodo conta como aberto na data da decisao;
regras e pares sao os de hoje; os padroes aprendidos sao recalculados em memoria so com as
conciliacoes ANTERIORES ao mes avaliado (12 meses, sem vazamento).

Arquivo fora do modulo carregado (``tools/``): nem ``__init__`` nem o manifesto o importam.
Texto em ASCII de proposito: o shell le o stdin com a codificacao do conteiner.
"""
import collections
import dataclasses
import datetime
import importlib.util
import json
import os
import statistics
import time
import unicodedata

PARAM_MIGRACAO = "gz_conciliacao.migracao_ok"
META_VERDE = 0.98
EMPRESAS_ESPERADAS = 5
MAX_EXEMPLOS = 10
MODULOS = ("gz_conciliacao", "gz_conciliacao_financeiro_br", "gz_conciliacao_mcp",
           "gz_conciliacao_kit", "gz_financeiro_br", "gz_mcp")

APROVADO, REPROVADO, SEM_AMOSTRA, ATENCAO = "APROVADO", "REPROVADO", "SEM AMOSTRA", "ATENCAO"


# ---------------------------------------------------------------------------
# utilidades
# ---------------------------------------------------------------------------
def _ascii(texto):
    texto = unicodedata.normalize("NFKD", str(texto if texto is not None else ""))
    return texto.encode("ascii", "ignore").decode("ascii")


def _pct(valor):
    return "-" if valor is None else "%.1f%%" % (100.0 * valor)


def _razao(a, b):
    return round(a / b, 4) if b else None


def _menos_meses(data, meses):
    ano, mes = data.year, data.month - meses
    while mes <= 0:
        mes += 12
        ano -= 1
    return datetime.date(ano, mes, 1)


def _pasta_modulo():
    import odoo.addons.gz_conciliacao as modulo
    return os.path.dirname(os.path.abspath(modulo.__file__))


def _carregar_arquivo(nome, caminho):
    spec = importlib.util.spec_from_file_location(nome, caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _exportador():
    """``tools/exportar_corpus_real.py``: reaproveita ``_meses`` e ``_residual_antes``."""
    return _carregar_arquivo("gzc_sombra_exportador",
                             os.path.join(_pasta_modulo(), "tools", "exportar_corpus_real.py"))


def _coluna_existe(cr, tabela, coluna):
    cr.execute("SELECT 1 FROM information_schema.columns WHERE table_name = %s AND column_name = %s",
               (tabela, coluna))
    return bool(cr.fetchone())


def _tabela_existe(cr, tabela):
    cr.execute("SELECT to_regclass(%s)", ("public.%s" % tabela,))
    return bool(cr.fetchone()[0])


def _contar(cr, sql, params=()):
    cr.execute(sql, params)
    return cr.fetchone()[0] or 0


def _env_empresa(env, company):
    return env(context=dict(env.context, allowed_company_ids=[company.id], active_test=True))


def _sigla(company):
    from odoo.addons.gz_conciliacao.services import apresentacao
    return apresentacao.sigla(company)


def _rotulo(company):
    """Sigla + id: the initials of two companies may coincide while gzc_sigla is empty."""
    return "%s#%d" % (_ascii(_sigla(company)), company.id)


# ---------------------------------------------------------------------------
# (a) empresas
# ---------------------------------------------------------------------------
def secao_empresas(env):
    from odoo.addons.gz_conciliacao.motor import normalizar
    lista = []
    for company in env["res.company"].sudo().with_context(active_test=False).search([], order="id"):
        doc = normalizar.limpar_documento(company.vat or "")
        lista.append({
            "id": company.id, "nome": company.name, "sigla": _rotulo(company),
            "ativa": bool(company.active),
            "parent_id": company.parent_id.id or None,
            "parent_nome": company.parent_id.name or None,
            "cnpj": doc or None,
            "raiz_cnpj": doc[:8] if len(doc) == 14 else None,
        })
    raizes = collections.defaultdict(list)
    for item in lista:
        if item["raiz_cnpj"]:
            raizes[item["raiz_cnpj"]].append(item["sigla"])
    com_pai = [e for e in lista if e["parent_id"]]
    avisos = []
    if com_pai:
        avisos.append(
            "V2: %d empresa(s) com parent_id (%s). O dominio do nucleo usa company_id child_of: "
            "a filial enxerga titulos das filhas e reconcile() aceita a mesma raiz. O intercompany "
            "entre elas vira conciliacao nativa (L2/L8). Decisao do administrador antes da virada."
            % (len(com_pai), ", ".join("%s->%s" % (e["sigla"], e["parent_id"]) for e in com_pai)))
    ativas = [e for e in lista if e["ativa"]]
    if len(ativas) != EMPRESAS_ESPERADAS:
        avisos.append("esperadas %d empresas ativas, encontradas %d" % (EMPRESAS_ESPERADAS, len(ativas)))
    sem_cnpj = [e["sigla"] for e in ativas if not e["cnpj"]]
    if sem_cnpj:
        avisos.append("empresa(s) sem CNPJ: %s (L1 entre empresas depende do CNPJ)" % ", ".join(sem_cnpj))
    return {"lista": lista, "com_parent": [e["id"] for e in com_pai],
            "raizes_compartilhadas": {r: s for r, s in raizes.items() if len(s) > 1},
            "avisos": avisos}


# ---------------------------------------------------------------------------
# (b) migracao
# ---------------------------------------------------------------------------
def _recontar(cr):
    """Recount, now, the copies the bridge hook made (None when the old side is absent)."""
    agora = {}
    t = "account_bank_statement_line"
    if _coluna_existe(cr, t, "gz_fitid") and _coluna_existe(cr, t, "gzc_fitid"):
        agora["fitid"] = (
            _contar(cr, "SELECT count(*) FROM account_bank_statement_line "
                        "WHERE gz_fitid IS NOT NULL AND gz_fitid <> ''"),
            _contar(cr, "SELECT count(*) FROM account_bank_statement_line "
                        "WHERE gz_fitid IS NOT NULL AND gz_fitid <> '' AND gzc_fitid = gz_fitid"))
    if _tabela_existe(cr, "gz_extrato_importado") and _tabela_existe(cr, "gzc_importacao"):
        agora["importacoes"] = (
            _contar(cr, "SELECT count(*) FROM gz_extrato_importado"),
            _contar(cr, "SELECT count(*) FROM gzc_importacao WHERE legado_extrato_id IS NOT NULL"))
    if _coluna_existe(cr, t, "gz_resolucao") and _tabela_existe(cr, "gzc_decisao"):
        agora["decisoes_resolucao"] = (
            _contar(cr, "SELECT count(*) FROM account_bank_statement_line WHERE gz_resolucao IS NOT NULL"),
            _contar(cr, "SELECT count(*) FROM gzc_decisao d JOIN account_bank_statement_line l "
                        "ON l.id = d.statement_line_id WHERE d.chave = 'legado:resolucao' "
                        "AND l.gz_resolucao IS NOT NULL"))
    if _tabela_existe(cr, "gz_conciliacao_decisao") and _tabela_existe(cr, "gzc_decisao"):
        agora["decisoes_mcp"] = (
            _contar(cr, "SELECT count(*) FROM gz_conciliacao_decisao"),
            _contar(cr, "SELECT count(*) FROM gzc_decisao WHERE chave LIKE 'legado:decisao:%%'"))
    return agora


def secao_migracao(env):
    bruto = env["ir.config_parameter"].sudo().get_param(PARAM_MIGRACAO)
    if not bruto:
        return {"existe": False, "ok": False, "itens": [], "conflitos_fitid": 0,
                "conflito_ids": [], "marcador": None,
                "aviso": "marcador %s ausente: a ponte gz_conciliacao_financeiro_br nao rodou "
                         "(ou gz_financeiro_br nao esta instalado)" % PARAM_MIGRACAO}
    dados = json.loads(bruto)
    agora = _recontar(env.cr)
    itens = []

    def item(chave, nome, origem, destino, extra=0, obs="", recontar=None):
        origem, destino, extra = origem or 0, destino or 0, extra or 0
        registro = {"item": nome, "origem": origem, "destino": destino, "fora": extra, "obs": obs,
                    "ok": origem == destino + extra}
        if recontar and recontar in agora:
            ao, ad = agora[recontar]
            registro["agora_origem"], registro["agora_destino"] = ao, ad
            registro["ok"] = registro["ok"] and ao == origem and ad == destino
        itens.append(registro)

    f = dados.get("fitid") or {}
    item("fitid", "FITID (gz_fitid -> gzc_fitid)", f.get("origem"), f.get("destino"),
         f.get("conflitos"), "conflitos ficam so em gz_fitid", "fitid")
    i = dados.get("importacoes") or {}
    item("importacoes", "importacoes (gz.extrato.importado -> gzc.importacao)", i.get("origem"),
         i.get("destino"), 0, "sem_arquivo=%s sha256_repetido=%s" % (
             i.get("sem_arquivo", 0), i.get("sha256_repetido", 0)), "importacoes")
    item("linhas_importacoes", "linhas ligadas as importacoes", i.get("linhas_origem"),
         i.get("linhas_destino"))
    a = dados.get("adiadas") or {}
    item("adiadas", "adiadas ainda no prazo", a.get("origem"), a.get("destino"))
    c = dados.get("cash_coding") or {}
    item("cash_coding", "classificacao digitada (gz_cc_*) -> gzc.sugestao", c.get("origem"),
         c.get("destino"), (c.get("ja_com_sugestao") or 0) + (c.get("conta_de_outra_empresa") or 0),
         "fora = ja_com_sugestao + conta_de_outra_empresa")
    d = dados.get("decisoes_resolucao") or {}
    item("decisoes_resolucao", "decisoes gz_resolucao -> gzc.decisao (legado)", d.get("origem"),
         d.get("destino"), 0, "", "decisoes_resolucao")
    m = dados.get("decisoes_mcp") or {}
    item("decisoes_mcp", "decisoes gz.conciliacao.decisao -> gzc.decisao (legado)", m.get("origem"),
         m.get("destino"), 0, "", "decisoes_mcp")
    return {
        "existe": True,
        "ok": all(x["ok"] for x in itens),
        "itens": itens,
        "conflitos_fitid": f.get("conflitos", 0) or 0,
        "conflito_ids": f.get("conflito_ids") or [],
        "regras_sentido": dados.get("regras_sentido") or {},
        "nao_migrado": dados.get("nao_migrado") or {},
        "executado_em": dados.get("executado_em"),
        "marcador": dados,
    }


# ---------------------------------------------------------------------------
# motor em memoria (mesmo pipeline de services/sugestoes._recalcular, sem _gravar)
# ---------------------------------------------------------------------------
def _servicos():
    from odoo.addons.gz_conciliacao import motor as pacote_motor
    from odoo.addons.gz_conciliacao.services import (
        aprendizado, candidatos, contexto, snapshot, sugestoes)
    return pacote_motor, aprendizado, candidatos, contexto, snapshot, sugestoes


def _rodar_motor(linhas, candidatos, regras, padroes, pares, config, contraparte, reservas=()):
    _m, _a, _c, _x, _s, sugestoes = _servicos()
    saida, _externas = sugestoes._executar(
        sugestoes._motor_real(), tuple(linhas), tuple(candidatos), tuple(regras), tuple(padroes),
        tuple(pares), config, linhas_contraparte=tuple(contraparte), reservas=tuple(reservas))
    ids = {linha.id for linha in linhas}
    resultado = {}
    for sug in saida:
        if sug.linha_id in ids and sug.linha_id not in resultado:
            resultado[sug.linha_id] = sug
    return resultado


# ---------------------------------------------------------------------------
# (c) pendentes de hoje
# ---------------------------------------------------------------------------
def _dominio_pendentes(company):
    return [("company_id", "=", company.id), ("gzc_estado", "=", "pendente"), ("amount", "!=", 0)]


def _pendentes_empresa(env, company, padroes=None):
    """Today's pending lines through the real pipeline (no write). ``padroes``: learned
    patterns rebuilt in memory (the copy has none until the rebuild job runs); ``None``
    keeps what ``gzc.padrao`` holds."""
    _m, _a, svc_candidatos, svc_contexto, snapshot, svc_sugestoes = _servicos()
    env_c = _env_empresa(env, company)
    registros, linhas = snapshot.carregar(env_c, _dominio_pendentes(company))
    resumo = {"pendentes": len(linhas), "por_exibicao": collections.Counter(),
              "por_camada": collections.Counter(), "bloqueadas_periodo": 0,
              "lote_grande": False, "por_diario": {}}
    StLine = env_c["account.bank.statement.line"]
    resumo["adiadas"] = StLine.search_count([("company_id", "=", company.id), ("gzc_estado", "=", "adiada")])
    resumo["aguardando_par"] = StLine.search_count([("company_id", "=", company.id),
                                                    ("gzc_estado", "=", "aguardando_par")])
    if not linhas:
        return resumo
    config = svc_contexto.config_empresa(company)
    lotes = [(registros, linhas)]
    cands = svc_candidatos.carregar_empresa(registros, linhas, config)
    if cands.excedeu:
        # Too many open items for one batch: one batch per month of the line date (as the
        # hourly job does with its 200-line batches), without cross-batch reservations.
        resumo["lote_grande"] = True
        por_mes = collections.OrderedDict()
        for linha in linhas:
            por_mes.setdefault((linha.data.year, linha.data.month), []).append(linha)
        lotes = [(registros.browse([l.id for l in grupo]), tuple(grupo)) for grupo in por_mes.values()]
    sugestoes = {}
    for regs_lote, linhas_lote in lotes:
        cands_lote = cands if len(lotes) == 1 else svc_candidatos.carregar_empresa(regs_lote, linhas_lote, config)
        if cands_lote.excedeu:
            continue
        ctx = svc_contexto.carregar(env_c, company, linhas_lote, config)
        if padroes is not None:
            ctx = ctx._replace(padroes=padroes)
        por_aml = {c.aml_id: c for c in cands_lote.candidatos}
        reservas = svc_sugestoes.reservas_vigentes(env_c, company.id, {l.id for l in linhas_lote}, por_aml)
        sugestoes.update(_rodar_motor(linhas_lote, cands_lote.candidatos, ctx.regras, ctx.padroes, ctx.pares,
                                      config, ctx.linhas_contraparte, reservas))
    nomes = {j.id: j.name for j in registros.journal_id}
    for linha in linhas:
        sug = sugestoes.get(linha.id)
        exibicao = sug.exibicao if sug else "sem"
        camada = sug.camada if sug else "-"
        resumo["por_exibicao"][exibicao] += 1
        resumo["por_camada"][camada] += 1
        if linha.periodo_bloqueado:
            resumo["bloqueadas_periodo"] += 1
        diario = resumo["por_diario"].setdefault(nomes.get(linha.journal_id, str(linha.journal_id)), {
            "pendentes": 0, "por_exibicao": collections.Counter(), "por_camada": collections.Counter()})
        diario["pendentes"] += 1
        diario["por_exibicao"][exibicao] += 1
        diario["por_camada"][camada] += 1
    return resumo


def secao_pendentes(env, empresas, eventos, hoje):
    saida = {}
    for company in empresas:
        inicio = time.monotonic()
        padroes = None
        if eventos is not None:
            padroes = _padroes_ate(eventos.get(company.id, ()), company.id, hoje + datetime.timedelta(days=1))
        saida[company.id] = _pendentes_empresa(env, company, padroes)
        saida[company.id]["padroes"] = len(padroes) if padroes is not None else "gzc.padrao"
        saida[company.id]["segundos"] = round(time.monotonic() - inicio, 1)
        print("sombra: pendentes %s: %d linhas (%.1fs)" % (
            _rotulo(company), saida[company.id]["pendentes"], saida[company.id]["segundos"]))
    return saida


# ---------------------------------------------------------------------------
# (d) comparativo: reconstrucao do "antes", decisao real, sugestao antiga
# ---------------------------------------------------------------------------
def _antes(linha):
    """The line as it was before the decision: pending, no partner written by the
    reconciliation, open period, not postponed, no intercompany pair."""
    return dataclasses.replace(linha, conciliada=False, partner_id=None, adiada_ate=None,
                               periodo_bloqueado=False, linha_par_id=None)


def _eventos_aprendizado(env_c, company, desde, ate):
    """Learning events of the reconciled lines in ``[desde, ate]`` (what
    ``aprendizado.reconstruir`` would upsert), kept in memory: (date, line, |amount|, item)."""
    _m, aprendizado, _c, _x, _s, _g = _servicos()
    StLine = env_c["account.bank.statement.line"]
    ids = StLine.search([("company_id", "=", company.id), ("is_reconciled", "=", True),
                         ("date", ">=", desde), ("date", "<=", ate)], order="date, id").ids
    excluidas = aprendizado._contas_excluidas(env_c, company)
    eventos = []
    for inicio in range(0, len(ids), 500):
        for st_line in StLine.browse(ids[inicio:inicio + 500]):
            for item in aprendizado._o_que_aprender(st_line, excluidas):
                eventos.append((st_line.date, st_line.id, abs(st_line.amount), item))
        env_c.invalidate_all()
        if inicio and inicio % 5000 == 0:
            print("sombra: aprendizado %s: %d/%d linhas" % (_rotulo(company), inicio, len(ids)))
    return eventos


def secao_eventos(env, empresas, inicio, fim, modo_padroes):
    """Learning events per company (``None`` when patterns are not rebuilt)."""
    if modo_padroes != "temporal":
        return None
    saida = {}
    for company in empresas:
        t0 = time.monotonic()
        saida[company.id] = _eventos_aprendizado(_env_empresa(env, company), company,
                                                 _menos_meses(inicio, 12), fim)
        print("sombra: aprendizado %s: %d eventos (%.1fs)" % (
            _rotulo(company), len(saida[company.id]), time.monotonic() - t0))
    return saida


def _padroes_ate(eventos, company_id, limite, meses=12):
    """Patterns as ``aprendizado.recalcular_estatistica`` would materialize them from the
    events of the 12 months before ``limite`` (exclusive): no event of the month evaluated."""
    from odoo.addons.gz_conciliacao.motor.tipos import PadraoInfo
    desde = _menos_meses(limite, meses)
    grupos = collections.OrderedDict()
    for data, linha_id, valor, item in eventos:
        if not (desde <= data < limite):
            continue
        chave = (item["sentido"], item["tipo"], item["chave"], item["destino_account_id"] or 0,
                 item["destino_partner_id"] or 0)
        g = grupos.setdefault(chave, {"item": item, "linhas": {}, "datas": []})
        g["linhas"][linha_id] = valor
        g["datas"].append(data)
    soma = collections.Counter()
    for (sentido, tipo, chave, _a, _p), g in grupos.items():
        soma[(sentido, tipo, chave)] += len(g["linhas"])
    padroes = []
    for n, ((sentido, tipo, chave, conta, parceiro), g) in enumerate(grupos.items(), start=1):
        n_pos = len(g["linhas"])
        total = soma[(sentido, tipo, chave)]
        padroes.append(PadraoInfo(
            id=n, company_id=company_id, sentido=sentido, tipo=tipo,
            tipo_chave=g["item"]["tipo_chave"], chave=chave,
            destino_account_id=conta or None, destino_partner_id=parceiro or None,
            destino_product_id=g["item"].get("destino_product_id") or None,
            estado="ativo", n_pos=n_pos, n_neg=0,
            predominancia=round(n_pos / total, 4) if total else 0.0,
            ultimo_negativo_em=None,
            mediana_valor=int(round(statistics.median(g["linhas"].values()) * 100)) or None,
            ultima_vez=max(g["datas"])))
    return tuple(padroes)


def _linhas_pagamento_par(pagamento):
    """Statement lines matched with the paired internal-transfer payment (other leg)."""
    if "paired_internal_transfer_payment_id" not in pagamento._fields:
        return set(), False
    par = pagamento.paired_internal_transfer_payment_id
    if not par:
        return set(), False
    casadas = par.move_id.line_ids.matched_debit_ids.debit_move_id \
        | par.move_id.line_ids.matched_credit_ids.credit_move_id
    return set(casadas.move_id.statement_line_id.ids), True


def decisao_real(st_line, conta_transferencia, contas_par):
    """What the reconciled line actually became, read from its own entry."""
    _liq, _susp, outras = st_line._seek_for_lines()
    real = {"tipo": "indeterminado", "aml_ids": set(), "moves": set(), "contas": set(),
            "linhas_par": set(), "transito_ids": set(), "empresas_par": set(),
            "transferencia": False, "intercompany": False, "pagamento_interno": False}
    for outra in outras:
        casadas = (outra.matched_debit_ids.debit_move_id | outra.matched_credit_ids.credit_move_id) - outra
        if conta_transferencia and outra.account_id == conta_transferencia:
            real["transferencia"] = True
            real["transito_ids"] |= set(casadas.ids)
            real["linhas_par"] |= set(casadas.move_id.statement_line_id.ids)
            continue
        if outra.account_id.id in contas_par:
            real["intercompany"] = True
            real["empresas_par"].add(contas_par[outra.account_id.id])
            continue
        if casadas:
            fora = casadas.filtered(lambda a: not a.move_id.statement_line_id)
            extrato = casadas - fora
            real["aml_ids"] |= set(fora.ids)
            real["moves"] |= set(fora.move_id.ids)
            real["linhas_par"] |= set(extrato.move_id.statement_line_id.ids)
            for pagamento in fora.move_id.origin_payment_id:
                linhas, interno = _linhas_pagamento_par(pagamento)
                real["linhas_par"] |= linhas
                real["pagamento_interno"] = real["pagamento_interno"] or interno
            continue
        real["contas"].add(outra.account_id.id)
    real["linhas_par"].discard(st_line.id)
    if real["aml_ids"] and not real["pagamento_interno"]:
        real["tipo"] = "casar"
    elif real["transferencia"] or real["pagamento_interno"] or real["linhas_par"]:
        real["tipo"] = "transferir"
    elif real["intercompany"]:
        real["tipo"] = "intercompany"
    elif real["contas"]:
        real["tipo"] = "lancar"
    return real


def confere_novo(sug, real):
    """True/False when the new proposal agrees with the real decision; None without proposal."""
    if sug is None or sug.acao == "nenhuma":
        return None
    alvo = sug.alvo
    if sug.acao == "casar":
        return bool(alvo) and bool(real["aml_ids"]) and set(alvo.aml_ids) == real["aml_ids"]
    if sug.acao == "transferir":
        if real["tipo"] != "transferir":
            return False
        if alvo is None:
            return True
        if alvo.linha_par_id and real["linhas_par"] and alvo.linha_par_id not in real["linhas_par"]:
            return False
        if alvo.aml_ids and not set(alvo.aml_ids) <= (real["transito_ids"] | real["aml_ids"]):
            return False
        return True
    if sug.acao == "intercompany":
        return real["tipo"] == "intercompany" and (
            alvo is None or alvo.company_destino_id in real["empresas_par"])
    if sug.acao == "lancar":
        return bool(alvo) and real["tipo"] == "lancar" and \
            {r.account_id for r in alvo.rateio} == real["contas"]
    return None


def confere_antigo(antiga, real, env):
    acao = antiga.get("acao")
    if not acao or acao == "nenhuma":
        return None
    if acao == "titulo":
        return bool(antiga.get("move_line_id")) and real["aml_ids"] == {antiga["move_line_id"]}
    if acao == "confirmar_fatura":
        return bool(antiga.get("move_id")) and real["moves"] == {antiga["move_id"]}
    if acao == "lancar_nota":
        if "gz.nfe.recebida" not in env or not antiga.get("nfe_id"):
            return None
        nfe = env["gz.nfe.recebida"].sudo().browse(antiga["nfe_id"]).exists()
        movimento = nfe.move_id.id if nfe and "move_id" in nfe._fields else None
        return bool(movimento) and real["moves"] == {movimento}
    if acao == "transferencia":
        return real["tipo"] in ("transferir", "intercompany")
    if acao == "conta":
        return bool(antiga.get("account_id")) and real["tipo"] == "lancar" and \
            real["contas"] == {antiga["account_id"]}
    return None


COLUNAS_ANTIGAS = (("acao", "gz_sugestao_acao"), ("confianca", "gz_sugestao_confianca"),
                   ("faixa", "gz_sugestao_faixa"), ("move_line_id", "gz_sugestao_move_line_id"),
                   ("account_id", "gz_sugestao_account_id"), ("move_id", "gz_sugestao_move_id"),
                   ("nfe_id", "gz_sugestao_nfe_id"), ("empresa_par_id", "gz_sugestao_empresa_par_id"),
                   ("resolucao", "gz_resolucao"))


def _antigas(cr, ids):
    """Old stored suggestion of the lines (``gz_financeiro_br`` columns), by SQL."""
    if not ids or not _coluna_existe(cr, "account_bank_statement_line", "gz_sugestao_acao"):
        return None
    colunas = [(k, c) for k, c in COLUNAS_ANTIGAS if _coluna_existe(cr, "account_bank_statement_line", c)]
    cr.execute("SELECT id, %s FROM account_bank_statement_line WHERE id = ANY(%%s)"
               % ", ".join(c for _k, c in colunas), (list(ids),))
    return {row[0]: dict(zip([k for k, _c in colunas], row[1:])) for row in cr.fetchall()}


def _descrever_sug(sug):
    if sug is None:
        return "sem sugestao"
    alvo = sug.alvo
    partes = [sug.acao]
    if alvo is not None:
        if alvo.aml_ids:
            partes.append("aml %s" % ",".join(str(a) for a in alvo.aml_ids))
        if alvo.rateio:
            partes.append("conta %s" % ",".join(str(r.account_id) for r in alvo.rateio))
        if alvo.linha_par_id:
            partes.append("par %s" % alvo.linha_par_id)
        if alvo.company_destino_id:
            partes.append("empresa %s" % alvo.company_destino_id)
    return " ".join(partes)


def _descrever_real(real):
    partes = [real["tipo"]]
    if real["aml_ids"]:
        partes.append("aml %s" % ",".join(str(a) for a in sorted(real["aml_ids"])))
    if real["contas"]:
        partes.append("conta %s" % ",".join(str(a) for a in sorted(real["contas"])))
    if real["linhas_par"]:
        partes.append("par %s" % ",".join(str(a) for a in sorted(real["linhas_par"])))
    if real["empresas_par"]:
        partes.append("empresa %s" % ",".join(str(a) for a in sorted(real["empresas_par"])))
    return " ".join(partes)


def _descrever_antiga(antiga):
    acao = antiga.get("acao")
    alvo = antiga.get("move_line_id") or antiga.get("account_id") or antiga.get("move_id") \
        or antiga.get("nfe_id") or antiga.get("empresa_par_id") or ""
    return "%s %s (confianca %s)" % (acao, alvo, antiga.get("confianca"))


def _candidatos_reconstruidos(env_c, company, registros, linhas, config, exportador):
    """Open items today in the window (core domain, services/candidatos) + the items the
    period's reconciled lines actually settled, with the residual before the reconciliation."""
    _m, _a, svc_candidatos, _x, snapshot, _g = _servicos()
    cands = svc_candidatos.carregar_empresa(registros, linhas, config)
    por_id = {c.aml_id: c for c in cands.candidatos}
    baixados = env_c["account.move.line"]
    for st_line in registros.filtered("is_reconciled"):
        _liq, _susp, outras = st_line._seek_for_lines()
        for outra in outras:
            alvos = (outra.matched_debit_ids.debit_move_id | outra.matched_credit_ids.credit_move_id) - outra
            baixados |= alvos.filtered(lambda a: not a.move_id.statement_line_id
                                       and a.company_id == company
                                       and a.currency_id == company.currency_id)
    if baixados:
        tipos = svc_candidatos.tipos_de_conta(env_c, baixados.account_id.ids)
        for aml in baixados:
            residual = snapshot.centavos(exportador._residual_antes(aml, registros))
            if not residual:
                continue
            por_id[aml.id] = dataclasses.replace(svc_candidatos.para_candidato(aml, tipos),
                                                 residual=residual)
    return tuple(sorted(por_id.values(), key=svc_candidatos.chave_ordem)), cands.excedeu


def _novo_resumo():
    return {"conciliadas": 0, "avaliadas": 0, "indeterminadas": 0, "nao_avaliadas_lote_grande": 0,
            "novo": {"verdes": 0, "verdes_certos": 0, "prontos": 0, "prontos_certos": 0,
                     "propostas": 0, "propostas_certas": 0,
                     "por_exibicao": collections.Counter(), "por_camada": collections.Counter(),
                     "verdes_falsos": [], "n_verdes_falsos": 0},
            "antigo": {"existe": False, "verdes": 0, "verdes_certos": 0, "verdes_lote": 0,
                       "verdes_certos_sem_lote": 0, "verdes_sem_lote": 0,
                       "verdes_falsos": [], "n_verdes_falsos": 0, "indeterminados": 0},
            "meses": [], "lote_grande": []}


def _comparar_empresa(env, company, inicio, fim, eventos, exportador):
    _m, _a, _c, svc_contexto, snapshot, _g = _servicos()
    env_c = _env_empresa(env, company)
    StLine = env_c["account.bank.statement.line"]
    resumo = _novo_resumo()
    Par = env_c["gzc.par.empresa"].sudo().with_context(active_test=False)
    pares_reg = Par.search([("company_id", "=", company.id)])
    contas_par = {p.account_id.id: p.company_par_id.id for p in pares_reg}
    empresas_par = sorted({p.company_par_id.id for p in pares_reg if p.active})
    conta_transf = company.transfer_account_id
    eventos = eventos or []
    resumo["eventos_aprendizado"] = len(eventos)
    regras = svc_contexto.regras_empresa(env_c, company)
    pares = svc_contexto.pares_empresa(env_c, company)
    config_base = svc_contexto.config_empresa(company)
    for ini, fim_mes in exportador._meses(inicio, fim):
        st_lines = StLine.search([("company_id", "=", company.id), ("date", ">=", ini),
                                  ("date", "<=", fim_mes)], order="date, id")
        if not st_lines:
            continue
        registros, linhas = snapshot.de_registros(st_lines)
        if not linhas:
            continue
        linhas = tuple(_antes(l) if l.conciliada else l for l in linhas)
        config = dataclasses.replace(config_base, hoje=fim_mes)
        candidatos, excedeu = _candidatos_reconstruidos(env_c, company, registros, linhas, config, exportador)
        if excedeu:
            # The real engine gives no suggestion to a "large batch"; comparing only against
            # the items the lines actually settled would hand the engine the answer.
            n_fora = len(registros.filtered("is_reconciled"))
            resumo["lote_grande"].append(ini.isoformat())
            resumo["conciliadas"] += n_fora
            resumo["nao_avaliadas_lote_grande"] += n_fora
            print("sombra: comparativo %s %s: lote grande (mais de %d itens abertos), %d linhas "
                  "conciliadas fora da medicao" % (_rotulo(company), ini.strftime("%Y-%m"),
                                                   _servicos()[2].TETO_CANDIDATOS, n_fora))
            continue
        folga = datetime.timedelta(days=config.transferencia_janela_dias)
        _regs_cp, contraparte = snapshot.carregar(env_c, [
            ("company_id", "in", [company.id] + empresas_par),
            ("journal_id.type", "in", ("bank", "cash")),
            ("id", "not in", registros.ids),
            ("date", ">=", ini - folga), ("date", "<=", fim_mes + folga)])
        contraparte = tuple(_antes(l) if l.conciliada else l for l in contraparte)
        padroes = _padroes_ate(eventos, company.id, ini) if eventos else ()
        sugestoes = _rodar_motor(linhas, candidatos, regras, padroes, pares, config, contraparte)
        conciliadas = registros.filtered("is_reconciled")
        antigas = _antigas(env.cr, conciliadas.ids)
        if antigas is not None:
            resumo["antigo"]["existe"] = True
        n_mes = 0
        for st_line in conciliadas:
            n_mes += 1
            resumo["conciliadas"] += 1
            real = decisao_real(st_line, conta_transf, contas_par)
            if real["tipo"] == "indeterminado":
                resumo["indeterminadas"] += 1
                continue
            resumo["avaliadas"] += 1
            sug = sugestoes.get(st_line.id)
            novo = resumo["novo"]
            novo["por_exibicao"][sug.exibicao if sug else "sem"] += 1
            novo["por_camada"][sug.camada if sug else "-"] += 1
            certo = confere_novo(sug, real)
            if certo is not None:
                novo["propostas"] += 1
                novo["propostas_certas"] += int(certo)
            if sug is not None and sug.faixa == "verde":
                novo["verdes"] += 1
                novo["verdes_certos"] += int(bool(certo))
                if not certo:
                    novo["n_verdes_falsos"] += 1
                    if len(novo["verdes_falsos"]) < MAX_EXEMPLOS:
                        novo["verdes_falsos"].append({
                            "linha_id": st_line.id, "data": st_line.date.isoformat(),
                            "camada": sug.camada, "exibicao": sug.exibicao,
                            "sugestao": _descrever_sug(sug), "real": _descrever_real(real)})
            if sug is not None and sug.exibicao == "pronto":
                novo["prontos"] += 1
                novo["prontos_certos"] += int(bool(certo))
            if antigas is not None:
                antiga = antigas.get(st_line.id) or {}
                if antiga.get("faixa") == "verde":
                    velho = resumo["antigo"]
                    certo_antigo = confere_antigo(antiga, real, env)
                    if certo_antigo is None:
                        velho["indeterminados"] += 1
                        continue
                    velho["verdes"] += 1
                    velho["verdes_certos"] += int(certo_antigo)
                    if antiga.get("resolucao") == "lote":
                        velho["verdes_lote"] += 1
                    else:
                        velho["verdes_sem_lote"] += 1
                        velho["verdes_certos_sem_lote"] += int(certo_antigo)
                    if not certo_antigo:
                        velho["n_verdes_falsos"] += 1
                        if len(velho["verdes_falsos"]) < MAX_EXEMPLOS:
                            velho["verdes_falsos"].append({
                                "linha_id": st_line.id, "data": st_line.date.isoformat(),
                                "sugestao": _descrever_antiga(antiga), "real": _descrever_real(real)})
        resumo["meses"].append({"inicio": ini.isoformat(), "fim": fim_mes.isoformat(),
                                "linhas": len(linhas), "conciliadas": n_mes,
                                "candidatos": len(candidatos), "padroes": len(padroes)})
        print("sombra: comparativo %s %s: %d linhas, %d conciliadas, %d candidatos, %d padroes" % (
            _rotulo(company), ini.strftime("%Y-%m"), len(linhas), n_mes, len(candidatos),
            len(padroes)))
        env_c.invalidate_all()
    novo, velho = resumo["novo"], resumo["antigo"]
    novo["precisao_verde"] = _razao(novo["verdes_certos"], novo["verdes"])
    novo["precisao_pronto"] = _razao(novo["prontos_certos"], novo["prontos"])
    novo["cobertura_pronto"] = _razao(novo["prontos"], resumo["avaliadas"])
    novo["cobertura_verde"] = _razao(novo["verdes"], resumo["avaliadas"])
    novo["acerto_propostas"] = _razao(novo["propostas_certas"], novo["propostas"])
    velho["precisao_verde"] = _razao(velho["verdes_certos"], velho["verdes"])
    velho["precisao_verde_sem_lote"] = _razao(velho["verdes_certos_sem_lote"], velho["verdes_sem_lote"])
    velho["cobertura_verde"] = _razao(velho["verdes"], resumo["avaliadas"])
    return resumo


def secao_comparativo(env, empresas, inicio, fim, eventos):
    exportador = _exportador()
    saida = {}
    for company in empresas:
        t0 = time.monotonic()
        saida[company.id] = _comparar_empresa(env, company, inicio, fim,
                                              (eventos or {}).get(company.id), exportador)
        saida[company.id]["segundos"] = round(time.monotonic() - t0, 1)
    return saida


# ---------------------------------------------------------------------------
# corpus sintetico (zero verde falso) - motor puro, sem banco
# ---------------------------------------------------------------------------
def secao_sinteticos():
    caminho = os.path.join(_pasta_modulo(), "tests", "test_corpus.py")
    if not os.path.exists(caminho):
        return {"existe": False}
    try:
        corpus = _carregar_arquivo("gzc_sombra_test_corpus", caminho)
        linhas, metricas = corpus.executar_corpus()
    except Exception as exc:  # noqa: BLE001 - reported, never fatal for the shadow run
        return {"existe": True, "erro": _ascii(exc)}
    return {"existe": True, "casos": metricas["casos"], "linhas": metricas["linhas"],
            "verdes": metricas["verdes"], "verdes_falsos": metricas["verdes_falsos"],
            "nunca_verde_violado": sum(1 for x in linhas if x["nunca_verde_violado"]),
            "conferem": metricas["conferem"], "precisao_verde": metricas["precisao_verde"],
            "versao_motor": metricas["versao_motor"]}


# ---------------------------------------------------------------------------
# (e) gate
# ---------------------------------------------------------------------------
def secao_gate(empresas_info, migracao, comparativo, sinteticos, siglas):
    criterios = []

    def criterio(nome, empresa, valor, status):
        criterios.append({"criterio": nome, "empresa": empresa, "valor": valor, "status": status})

    for cid, r in comparativo.items():
        sigla = siglas.get(cid, str(cid))
        novo, velho = r["novo"], r["antigo"]
        pv = novo["precisao_verde"]
        if pv is None:
            criterio("verde novo >= 98%", sigla, "sem verdes (%d avaliadas)" % r["avaliadas"], SEM_AMOSTRA)
        else:
            criterio("verde novo >= 98%", sigla, "%s (%d/%d)" % (_pct(pv), novo["verdes_certos"], novo["verdes"]),
                     APROVADO if pv >= META_VERDE else REPROVADO)
        pa = velho["precisao_verde"]
        if pv is None:
            criterio("verde novo >= antigo", sigla, "novo sem verdes; antigo %s" % _pct(pa), SEM_AMOSTRA)
        elif pa is None:
            criterio("verde novo >= antigo", sigla, "novo %s; antigo %s" % (
                _pct(pv), "sem verdes" if velho["existe"] else "sem colunas gz_sugestao_*"), APROVADO)
        else:
            criterio("verde novo >= antigo", sigla, "novo %s x antigo %s" % (_pct(pv), _pct(pa)),
                     APROVADO if pv >= pa else REPROVADO)
    if not migracao["existe"]:
        criterio("migracao: contagens batendo", "-", "marcador ausente", REPROVADO)
    else:
        ruins = [x["item"] for x in migracao["itens"] if not x["ok"]]
        criterio("migracao: contagens batendo", "-",
                 "todas" if not ruins else "divergem: %s" % "; ".join(ruins),
                 APROVADO if not ruins else REPROVADO)
        if migracao["conflitos_fitid"]:
            criterio("migracao: conflitos de FITID", "-", "%d linha(s) ficam so em gz_fitid"
                     % migracao["conflitos_fitid"], ATENCAO)
    if not sinteticos.get("existe"):
        criterio("sinteticos: zero verde falso", "-", "tests/corpus ausente no pacote", SEM_AMOSTRA)
    elif sinteticos.get("erro"):
        criterio("sinteticos: zero verde falso", "-", "erro: %s" % sinteticos["erro"][:120], REPROVADO)
    else:
        falhas = sinteticos["verdes_falsos"] + sinteticos["nunca_verde_violado"]
        criterio("sinteticos: zero verde falso", "-", "%d verde(s) falso(s) em %d linhas" % (
            falhas, sinteticos["linhas"]), APROVADO if not falhas else REPROVADO)
    if empresas_info["com_parent"]:
        criterio("V2: empresas sem parent_id", "-", "%d com parent_id" % len(empresas_info["com_parent"]),
                 ATENCAO)
    else:
        criterio("V2: empresas sem parent_id", "-", "nenhuma com parent_id", APROVADO)
    ativas = [e for e in empresas_info["lista"] if e["ativa"]]
    criterio("5 empresas ativas", "-", str(len(ativas)),
             APROVADO if len(ativas) == EMPRESAS_ESPERADAS else ATENCAO)
    resultado = REPROVADO if any(c["status"] == REPROVADO for c in criterios) else APROVADO
    ressalvas = sum(1 for c in criterios if c["status"] in (SEM_AMOSTRA, ATENCAO))
    return {"criterios": criterios, "resultado": resultado, "ressalvas": ressalvas}


# ---------------------------------------------------------------------------
# relatorio
# ---------------------------------------------------------------------------
def _tabela(cabecalho, linhas):
    saida = ["| " + " | ".join(cabecalho) + " |", "|" + "|".join("---" for _ in cabecalho) + "|"]
    for linha in linhas:
        saida.append("| " + " | ".join(_ascii(x) for x in linha) + " |")
    return saida


def montar_md(r):
    m = []
    g = r["gate"]
    m.append("# Sombra da conciliacao (T19) - relatorio")
    m.append("")
    m.append("Banco `%s` | gerado em %s | motor %s | comparativo de %s a %s | padroes: %s | %.0f s" % (
        r["banco"], r["gerado_em"], r["versao_motor"], r["periodo"][0], r["periodo"][1],
        r["padroes"], r["segundos"]))
    m.append("")
    m.append("Modulos: " + ", ".join("%s %s" % (k, v or "-") for k, v in r["versoes"].items()))
    m.append("")
    m.append("## Gate: %s%s" % (g["resultado"], (" (%d ressalva(s))" % g["ressalvas"]) if g["ressalvas"] else ""))
    m.append("")
    m += _tabela(["Criterio", "Empresa", "Valor", "Resultado"],
                 [[c["criterio"], c["empresa"], c["valor"], c["status"]] for c in g["criterios"]])
    m.append("")
    m.append("## 1. Empresas (risco V2)")
    m.append("")
    e = r["empresas"]
    m += _tabela(["id", "sigla", "nome", "ativa", "parent_id", "raiz CNPJ"],
                 [[x["id"], x["sigla"], x["nome"], "sim" if x["ativa"] else "nao",
                   x["parent_id"] or "-", x["raiz_cnpj"] or "-"] for x in e["lista"]])
    if e["raizes_compartilhadas"]:
        m.append("")
        m.append("Raiz de CNPJ compartilhada: " + "; ".join(
            "%s: %s" % (k, ", ".join(v)) for k, v in e["raizes_compartilhadas"].items()))
    for aviso in e["avisos"]:
        m.append("")
        m.append("**AVISO** " + aviso)
    m.append("")
    m.append("## 2. Migracao (`%s`)" % PARAM_MIGRACAO)
    m.append("")
    mg = r["migracao"]
    if not mg["existe"]:
        m.append("**%s**" % mg["aviso"])
    else:
        m.append("Executada em %s." % mg.get("executado_em"))
        m.append("")
        m += _tabela(["Item", "Origem", "Destino", "Fora", "Agora (orig/dest)", "Bate", "Obs"],
                     [[x["item"], x["origem"], x["destino"], x["fora"],
                       ("%s/%s" % (x["agora_origem"], x["agora_destino"])) if "agora_origem" in x else "-",
                       "sim" if x["ok"] else "NAO", x["obs"]] for x in mg["itens"]])
        m.append("")
        m.append("Conflitos de FITID: %d%s" % (mg["conflitos_fitid"], (
            " (linhas: %s)" % ", ".join(str(i) for i in mg["conflito_ids"][:50])) if mg["conflito_ids"] else ""))
        inferidas = (mg.get("regras_sentido") or {}).get("inferidas") or []
        m.append("")
        m.append("Regras com sentido inferido pelo historico: %d (revisar em Contabilidade > Regras)."
                 % len(inferidas))
        nao = mg.get("nao_migrado") or {}
        m.append("Nao migrado de proposito: %s sugestoes antigas, %s memorias de conciliacao "
                 "(o aprendizado e reconstruido)." % (nao.get("sugestoes_antigas_descartadas", 0),
                                                      nao.get("memoria_conciliacao_nao_migrada", 0)))
    m.append("")
    m.append("## 3. Pendentes hoje (pipeline real, sem gravar)")
    m.append("")
    linhas = []
    for cid, p in r["pendentes"].items():
        sigla = r["siglas"].get(str(cid), cid)
        ex = p["por_exibicao"]
        linhas.append([sigla, "(todas)", p["pendentes"], ex.get("pronto", 0), ex.get("confira", 0),
                       ex.get("atencao", 0), ex.get("sem", 0), p["bloqueadas_periodo"], p["adiadas"],
                       "sim" if p["lote_grande"] else "-"])
        for diario, d in sorted(p["por_diario"].items()):
            dx = d["por_exibicao"]
            linhas.append(["", diario, d["pendentes"], dx.get("pronto", 0), dx.get("confira", 0),
                           dx.get("atencao", 0), dx.get("sem", 0), "", "", ""])
    m += _tabela(["Empresa", "Diario", "Pendentes", "Pronto", "Confira", "Atencao", "Sem",
                  "Periodo bloqueado", "Adiadas", "Lote grande"], linhas)
    m.append("")
    m.append("Camadas: " + "; ".join("%s: %s" % (r["siglas"].get(str(cid), cid), ", ".join(
        "%s=%d" % (k, v) for k, v in sorted(p["por_camada"].items()))) for cid, p in r["pendentes"].items()))
    m.append("")
    m.append("Padroes aprendidos usados: " + "; ".join(
        "%s: %s" % (r["siglas"].get(str(cid), cid), p.get("padroes")) for cid, p in r["pendentes"].items())
        + " (reconstruidos em memoria com os ultimos 12 meses; a copia ainda nao rodou a rotina). "
        "Lote grande = mais de 20.000 itens abertos na janela: calculado por mes da linha.")
    m.append("")
    m.append("## 4. Comparativo antigo x novo x decisao real")
    m.append("")
    linhas = []
    for cid, c in r["comparativo"].items():
        n, a = c["novo"], c["antigo"]
        linhas.append([r["siglas"].get(str(cid), cid), c["conciliadas"],
                       "%d%s" % (c["avaliadas"], (" (+%d lote grande)" % c["nao_avaliadas_lote_grande"])
                                 if c["nao_avaliadas_lote_grande"] else ""), n["verdes"],
                       _pct(n["precisao_verde"]), n["prontos"], _pct(n["precisao_pronto"]),
                       _pct(n["cobertura_pronto"]), n["n_verdes_falsos"],
                       a["verdes"] if a["existe"] else "-", _pct(a["precisao_verde"]),
                       _pct(a["precisao_verde_sem_lote"]), a["n_verdes_falsos"] if a["existe"] else "-"])
    m += _tabela(["Empresa", "Conciliadas", "Avaliadas", "Verdes novo", "Precisao verde novo",
                  "Prontos", "Precisao Pronto", "Cobertura Pronto", "Verdes falsos novo",
                  "Verdes antigo", "Precisao verde antigo", "Antigo sem lote", "Verdes falsos antigo"],
                 linhas)
    m.append("")
    m.append("Exibicao do motor novo nas linhas avaliadas: " + "; ".join(
        "%s: %s" % (r["siglas"].get(str(cid), cid), ", ".join("%s=%d" % kv for kv in sorted(c["novo"]["por_exibicao"].items())))
        for cid, c in r["comparativo"].items()))
    m.append("")
    m.append("Camadas: " + "; ".join(
        "%s: %s" % (r["siglas"].get(str(cid), cid), ", ".join("%s=%d" % kv for kv in sorted(c["novo"]["por_camada"].items())))
        for cid, c in r["comparativo"].items()))
    exemplos = [(r["siglas"].get(str(cid), cid), x) for cid, c in r["comparativo"].items()
                for x in c["novo"]["verdes_falsos"]]
    m.append("")
    m.append("### Verdes falsos do motor novo (ate %d por empresa)" % MAX_EXEMPLOS)
    m.append("")
    if exemplos:
        m += _tabela(["Empresa", "Linha", "Data", "Camada", "Exibicao", "Sugestao", "Decisao real"],
                     [[s, x["linha_id"], x["data"], x["camada"], x["exibicao"], x["sugestao"], x["real"]]
                      for s, x in exemplos])
    else:
        m.append("Nenhum.")
    exemplos = [(r["siglas"].get(str(cid), cid), x) for cid, c in r["comparativo"].items()
                for x in c["antigo"]["verdes_falsos"]]
    m.append("")
    m.append("### Verdes falsos do motor antigo (ate %d por empresa)" % MAX_EXEMPLOS)
    m.append("")
    if exemplos:
        m += _tabela(["Empresa", "Linha", "Data", "Sugestao antiga", "Decisao real"],
                     [[s, x["linha_id"], x["data"], x["sugestao"], x["real"]] for s, x in exemplos])
    else:
        m.append("Nenhum.")
    s = r["sinteticos"]
    m.append("")
    m.append("## 5. Corpus sintetico")
    m.append("")
    if not s.get("existe"):
        m.append("tests/corpus ausente no pacote.")
    elif s.get("erro"):
        m.append("Erro ao rodar: %s" % s["erro"])
    else:
        m.append("%d casos, %d linhas, %d verdes, %d verdes falsos, %d violacoes de nunca-verde, "
                 "precisao do verde %s (motor %s)." % (s["casos"], s["linhas"], s["verdes"],
                                                     s["verdes_falsos"], s["nunca_verde_violado"],
                                                     _pct(s["precisao_verde"]), s["versao_motor"]))
    m.append("")
    m.append("## Como ler / limites da reconstrucao")
    m.append("")
    m += [
        "- Verde = faixa do motor (antes da politica); Pronto = verde dentro da politica (teto, parceiro, "
        "nao intercompany). O gate usa o verde.",
        "- Decisao real = o lancamento da linha conciliada: titulos baixados (casar), contas (lancar), "
        "conta de transferencia ou pagamento interno (transferir), conta de mutuo dos pares (intercompany).",
        "- Antes da decisao: linha pendente, SEM o parceiro gravado pela conciliacao (seria a resposta), "
        "periodo aberto, sem adiamento; candidatos = abertos hoje na janela + os itens que as linhas do mes "
        "baixaram, com o residuo anterior. Itens baixados por linhas fora do mes nao voltam.",
        "- Regras e pares sao os de hoje. Padroes aprendidos: recalculados em memoria so com conciliacoes "
        "anteriores ao mes (12 meses), sem eventos negativos.",
        "- A decisao real inclui verdes antigos aceitos em lote sem conferencia (coluna 'Antigo sem lote' "
        "mostra a precisao sem eles): isso favorece o motor antigo.",
        "- Sem filestore na copia: anexos ausentes so afetam a migracao das importacoes (sem_arquivo).",
    ]
    return "\n".join(m) + "\n"


def montar_gate_txt(r):
    g = r["gate"]
    linhas = ["GATE DA SOMBRA: %s%s" % (g["resultado"], (" (%d ressalva(s))" % g["ressalvas"]) if g["ressalvas"] else "")]
    for c in g["criterios"]:
        empresa = (" (%s)" % c["empresa"]) if c["empresa"] != "-" else ""
        linhas.append("  [%s] %s%s: %s" % (c["status"], c["criterio"], empresa, _ascii(c["valor"])))
    return "\n".join(linhas) + "\n"


def _json_padrao(valor):
    if isinstance(valor, (set, frozenset)):
        return sorted(valor)
    if isinstance(valor, (datetime.date, datetime.datetime)):
        return valor.isoformat()
    return str(valor)


# ---------------------------------------------------------------------------
# entrada
# ---------------------------------------------------------------------------
def executar(env, meses=3, saida="/tmp/sombra_relatorio", padroes="temporal", hoje=None):
    """Run the whole shadow report; read-only (rollback at the end). Returns the dict."""
    t0 = time.monotonic()
    env = env(su=True)
    if "gzc.sugestao" not in env:
        raise SystemExit("PARADO: gz_conciliacao nao esta instalado neste banco (%s)" % env.cr.dbname)
    from odoo import fields
    hoje = hoje or fields.Date.context_today(env.user)
    if isinstance(hoje, str):
        hoje = datetime.date.fromisoformat(hoje)
    inicio = _menos_meses(hoje, meses)
    pacote_motor = _servicos()[0]
    try:
        empresas = env["res.company"].search([], order="id")
        siglas = {c.id: _rotulo(c) for c in empresas}
        versoes = {}
        for nome in MODULOS:
            mod = env["ir.module.module"].search([("name", "=", nome)], limit=1)
            versoes[nome] = (mod.latest_version if mod.state == "installed" else mod.state) if mod else None
        print("sombra: banco %s, %d empresas, comparativo de %s a %s" % (
            env.cr.dbname, len(empresas), inicio, hoje))
        info_empresas = secao_empresas(env)
        migracao = secao_migracao(env)
        eventos = secao_eventos(env, empresas, inicio, hoje, padroes)
        pendentes = secao_pendentes(env, empresas, eventos, hoje)
        comparativo = secao_comparativo(env, empresas, inicio, hoje, eventos)
        sinteticos = secao_sinteticos()
        gate = secao_gate(info_empresas, migracao, comparativo, sinteticos, siglas)
        relatorio = {
            "banco": env.cr.dbname,
            "gerado_em": fields.Datetime.to_string(fields.Datetime.now()),
            "hoje": hoje.isoformat(),
            "versao_motor": pacote_motor.VERSAO_MOTOR,
            "versoes": versoes,
            "periodo": [inicio.isoformat(), hoje.isoformat()],
            "padroes": padroes,
            "siglas": {str(k): v for k, v in siglas.items()},
            "empresas": info_empresas,
            "migracao": migracao,
            "pendentes": {str(k): v for k, v in pendentes.items()},
            "comparativo": {str(k): v for k, v in comparativo.items()},
            "sinteticos": sinteticos,
            "gate": gate,
        }
        relatorio["segundos"] = round(time.monotonic() - t0, 1)
    finally:
        env.cr.rollback()  # read-only by construction
    with open(saida + ".json", "w", encoding="utf-8") as arquivo:
        json.dump(relatorio, arquivo, ensure_ascii=True, indent=1, default=_json_padrao)
    with open(saida + ".md", "w", encoding="utf-8") as arquivo:
        arquivo.write(_ascii(montar_md(relatorio)))
    texto_gate = montar_gate_txt(relatorio)
    with open(saida + "_gate.txt", "w", encoding="utf-8") as arquivo:
        arquivo.write(texto_gate)
    print(texto_gate)
    print("sombra: relatorio em %s.md / .json (%.0f s)" % (saida, relatorio["segundos"]))
    return relatorio


if __name__ == "__main__" and "env" in globals() and not globals().get("SOMBRA_SO_DEFINIR"):
    executar(globals()["env"],  # provided by odoo shell
             meses=int(os.environ.get("SOMBRA_MESES") or 3),
             saida=os.environ.get("SOMBRA_SAIDA") or "/tmp/sombra_relatorio",
             padroes=os.environ.get("SOMBRA_PADROES") or "temporal",
             hoje=os.environ.get("SOMBRA_HOJE") or None)

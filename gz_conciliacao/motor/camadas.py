# -*- coding: utf-8 -*-
"""Deterministic layers L0..L8 of the reconciliation engine (decision §3.3).

PURO: proibido importar o Odoo (teste estático em ``test_motor_puro``).

Contrato (V10)::

    sugerir(linhas, candidatos, regras, padroes, pares, config,
            linhas_contraparte=(), reservas=()) -> list[Sugestao]

* Uma :class:`~.tipos.Sugestao` por linha de entrada, ordenadas por
  ``linha.id``.  A ordem dos argumentos não muda o resultado (tudo é
  ordenado por chaves totais antes de usar) e a mesma entrada dá a mesma
  saída (teste de determinismo).
* Cada linha percorre L0..L8; a **primeira camada com resultado decide**: 1
  proposta → decide (faixa pela tabela-verdade de :mod:`.confianca`); ≥2 →
  **ambíguo** (Atenção, sem pré-seleção, até 4 alternativas) e para; 0 →
  próxima camada.
* Depois das camadas, :mod:`.alocacao` resolve itens disputados entre linhas
  (inclusive com ``reservas`` de linhas fora do lote); quem perde é
  reavaliado **uma vez** sem o item.
* Só então a faixa é calculada (o critério "não disputada" depende da
  alocação) e a sugestão é montada com motivos (até 3 evidências + 1 "mas").

Defesa em profundidade (D-6): candidatos e linhas de contraparte de outra
empresa são ignorados mesmo que o serviço os entregue (só L1-grupo olha
linhas da empresa do par).

Decisões de implementação registradas no relatório da T5 (resumo):

* L1(a) não se aplica a linha que nomeia um **terceiro** (CNPJ/CPF que não é
  da própria empresa nem de empresa do grupo, ou nome de parceiro com item
  em aberto), nem pareia com contraparte nessa condição: um PIX de cliente
  que coincide com uma saída de mesmo valor noutro banco não é
  transferência.  "Aguardando par" pelo CNPJ próprio só quando nenhum item
  em aberto tem o valor exato.
* ``move.name``/``ref`` só valem como número de documento (L2) com ≥4
  caracteres alfanuméricos **e pelo menos um dígito**, casados por fronteira
  de palavra (V7-c); "NF 001234" no texto equivale à ref "1234".
* Padrão de parceiro identifica (azul) com ``n_pos ≥ parceiro_min_pos`` e
  predominância ≥ ``padrao_pred_classificacao``; libera verde só com
  ``n_neg = 0`` e predominância 1,0 (§3.8).
* L5 só considera candidatos do parceiro com ``|residual| ≤ |valor| + tol``.
"""
import dataclasses
import hashlib
import json
from datetime import timedelta

from . import VERSAO_MOTOR
from . import alocacao as _aloc
from . import combinacao as _comb
from . import confianca as _conf
from . import diferenca as _dif
from . import normalizar as _norm
from . import regras as _regras
from . import tipos as t

#: Words that make a CNPJ root (without exact branch) point to a group
#: transfer (§3.3 L1-b: "raiz + TED/PIX").
TOKENS_TRANSFERENCIA_GRUPO = frozenset(("TED", "PIX"))

TIPOS_COM_VENCIMENTO = ("titulo", "pagamento")

# result kinds
PROPOSTA = "proposta"
AMBIGUO = "ambiguo"
GUARDA = "guarda"
NENHUMA = "nenhuma"
FALTANDO = "faltando"
PULA = "pula"
BLOQUEIO = "bloqueio"


def _ev(codigo, forca, texto, **dado):
    return t.Evidencia(codigo=codigo, forca=forca, texto=texto, dado=dado)


class _Proposta:
    """Internal proposal (before allocation and band)."""
    __slots__ = ("camada", "acao", "alvo", "evidencias", "diferenca", "regra", "padrao",
                 "origem", "consumo", "capacidade", "camada_verde", "unica", "vencimento_ok",
                 "dias", "intercompany", "isento_parceiro", "parceiro_resolvido",
                 "alternativas", "ordem")

    def __init__(self, camada, acao, alvo, evidencias, diferenca=None, regra=None, padrao=None,
                 origem="motor", consumo=None, capacidade=None, camada_verde=False, unica=True,
                 vencimento_ok=True, dias=0, intercompany=False, isento_parceiro=False,
                 parceiro_resolvido=True, ordem=0):
        self.camada = camada
        self.acao = acao
        self.alvo = alvo
        self.evidencias = list(evidencias)
        self.diferenca = diferenca
        self.regra = regra
        self.padrao = padrao
        self.origem = origem
        self.consumo = dict(consumo or {})
        self.capacidade = dict(capacidade or {})
        self.camada_verde = camada_verde
        self.unica = unica
        self.vencimento_ok = vencimento_ok
        self.dias = dias
        self.intercompany = intercompany
        self.isento_parceiro = isento_parceiro
        self.parceiro_resolvido = parceiro_resolvido
        self.alternativas = []
        self.ordem = ordem  # tie-breaker (first aml / pair id)

    @property
    def forca(self):
        return _conf.forca_identificacao(self.evidencias)

    def chave_ordem(self):
        return (t.ordem_camada(self.camada), -self.forca, self.dias, self.ordem)


class _Resultado:
    __slots__ = ("tipo", "proposta", "alternativas", "camada", "acao", "evidencias",
                 "bloqueios", "duplicata", "duplicata_de")

    def __init__(self, tipo, proposta=None, alternativas=(), camada=t.CAMADA_NADA,
                 acao=t.ACAO_NENHUMA, evidencias=(), bloqueios=()):
        self.tipo = tipo
        self.proposta = proposta
        self.alternativas = list(alternativas)
        self.camada = proposta.camada if proposta is not None else camada
        self.acao = proposta.acao if proposta is not None else acao
        self.evidencias = list(evidencias)
        self.bloqueios = list(bloqueios)
        self.duplicata = False
        self.duplicata_de = None


# ---------------------------------------------------------------------------
# Context (indexes built once per call)
# ---------------------------------------------------------------------------

def _vencimento(c):
    return c.vencimento or c.data


class _Contexto:

    def __init__(self, linhas, candidatos, regras, padroes, pares, config, linhas_contraparte):
        self.config = config
        cid = config.company_id
        self.linhas = tuple(sorted(linhas, key=lambda l: l.id))
        self.linhas_por_id = {l.id: l for l in self.linhas}
        self.docs_empresa = frozenset(_norm.limpar_documento(d) for d in config.documentos_empresa)
        # D-6: only the company's own open items.
        cands = sorted((c for c in candidatos if c.company_id == cid and c.residual != 0),
                       key=lambda c: c.aml_id)
        self.candidatos_por_id = {c.aml_id: c for c in cands}
        conta_transf = config.conta_transferencia_id
        self.transito = tuple(c for c in cands
                              if c.tipo == "transito" or (conta_transf and c.account_id == conta_transf))
        ids_transito = {c.aml_id for c in self.transito}
        comuns = [c for c in cands if c.aml_id not in ids_transito]
        ordem = lambda c: (_vencimento(c), c.aml_id)  # noqa: E731
        self.por_sinal = {
            1: tuple(sorted((c for c in comuns if c.residual > 0), key=ordem)),
            -1: tuple(sorted((c for c in comuns if c.residual < 0), key=ordem)),
        }
        # partner name tokens (only partners that have an open item)
        self.tokens_parceiro = {}
        self.parceiros_por_token = {}
        for c in comuns:
            if c.partner_id is None or c.partner_id in self.tokens_parceiro:
                continue
            toks = _norm.tokens_nome(c.partner_nome)
            self.tokens_parceiro[c.partner_id] = toks
            for tok in toks:
                self.parceiros_por_token.setdefault(tok, set()).add(c.partner_id)
        self.regras = tuple(_regras.ordenar(regras, cid))
        self.padroes = {}
        for p in sorted(padroes, key=lambda p: p.id):
            if p.company_id != cid or p.estado != "ativo":
                continue
            self.padroes.setdefault((p.sentido, p.tipo, p.tipo_chave, p.chave), []).append(p)
        self.pares = tuple(sorted((p for p in pares if p.ativo and p.company_id == cid),
                                  key=lambda p: (p.company_par_id, p.documento, p.account_id)))
        self.docs_pares = frozenset(p.documento for p in self.pares)
        self.contraparte = tuple(sorted(
            {l.id: l for l in tuple(linhas_contraparte) + self.linhas}.values(), key=lambda l: l.id))
        self._ident = {}

    # -- helpers ---------------------------------------------------------------
    def docs_terceiros(self, linha):
        return tuple(d for d in linha.documentos if d not in self.docs_empresa)

    def compativeis(self, linha, excl):
        s = 1 if linha.valor > 0 else -1
        return [c for c in self.por_sinal[s] if ("aml", c.aml_id) not in excl]

    def exato(self, c, linha):
        return abs(abs(c.residual) - abs(linha.valor)) <= self.config.tol_valor

    def dias(self, linha, c):
        return abs((linha.data - _vencimento(c)).days)


# ---------------------------------------------------------------------------
# Proposal builders
# ---------------------------------------------------------------------------

def _ref_no_texto(c, linha):
    """Move name or ref cited in the text (token boundary, V7-c)."""
    nfs = {num for tipo, num in linha.numeros if tipo == "nf"}
    texto = " %s " % linha.texto_norm
    for bruto in (c.nome_move, c.ref):
        norm = _norm.normalizar(bruto)
        compacto = norm.replace(" ", "")
        if len(compacto) < 4 or not any(ch.isdigit() for ch in compacto):
            continue
        if (" %s " % norm) in texto:
            return bruto
        if compacto.isdigit() and (compacto.lstrip("0") or "0") in nfs:
            return bruto
    return None


def _contra_candidato(linha, c, ctx):
    """Evidences against matching ``linha`` with ``c`` (§3.4-6)."""
    saida = []
    docs = ctx.docs_terceiros(linha)
    vat = c.partner_vat
    if vat and len(vat) == 14 and vat not in docs:
        raiz = vat[:8]
        for d in docs:
            if len(d) == 14 and d[:8] == raiz and d != vat:
                saida.append(_ev("raiz_cnpj", t.FORCA_CONTRA,
                                 "Same company root, but branch %s differs from the bill's partner" % d[8:12],
                                 documento=d, partner_vat=vat))
                break
    if linha.partner_id and c.partner_id and linha.partner_id != c.partner_id:
        saida.append(_ev("parceiro_na_linha", t.FORCA_CONTRA,
                         "The partner on the line differs from the item's partner",
                         partner_linha_id=linha.partner_id, partner_id=c.partner_id))
    return saida


def _prop_casar(linha, cands, camada, ident, ctx, camada_verde=False, diferenca=None,
                valores=(), consumo=None, linhas_irmas=(), extra=()):
    """Proposal to settle ``linha`` with the open items ``cands``."""
    cfg = ctx.config
    evid = list(ident)
    if diferenca is None or _dif.conta_como_exata(diferenca, cfg):
        evid.append(_ev("valor_exato", t.FORCA_FORTE, "Exact amount"))
    else:
        evid.append(_ev("valor_diferenca", t.FORCA_CONTRA,
                        "Difference of %s (%s)" % (_conf.fmt_valor(diferenca.valor),
                                                   "material" if diferenca.material else "immaterial"),
                        valor=diferenca.valor, modo=diferenca.modo,
                        material=diferenca.material))
    evid.extend(extra)
    com_venc = [c for c in cands if c.tipo in TIPOS_COM_VENCIMENTO]
    dias = max((ctx.dias(linha, c) for c in com_venc), default=0)
    venc_ok = dias <= cfg.janela_verde
    if com_venc:
        primeiro = min(com_venc, key=lambda c: (_vencimento(c), c.aml_id))
        if venc_ok:
            evid.append(_ev("vencimento_proximo", t.FORCA_MEDIA,
                            "Due %s (%d days from the payment)" % (_conf.fmt_data(_vencimento(primeiro)), dias),
                            dias=dias))
        else:
            evid.append(_ev("vencimento_distante", t.FORCA_CONTRA,
                            "Due date %d days away from the payment" % dias, dias=dias))
    for c in cands:
        evid.extend(_contra_candidato(linha, c, ctx))
    parceiros = {c.partner_id for c in cands}
    partner_id = parceiros.pop() if len(parceiros) == 1 else None
    if consumo is None:
        consumo = {("aml", c.aml_id): abs(c.residual) for c in cands}
    capacidade = {("aml", c.aml_id): abs(c.residual) for c in cands}
    alvo = t.Alvo(aml_ids=tuple(c.aml_id for c in cands), valores=tuple(valores),
                  linhas_irmas=tuple(linhas_irmas), partner_id=partner_id)
    return _Proposta(camada, t.ACAO_CASAR, alvo, evid, diferenca=diferenca, consumo=consumo,
                     capacidade=capacidade, camada_verde=camada_verde, vencimento_ok=venc_ok,
                     dias=dias, parceiro_resolvido=all(c.partner_id for c in cands),
                     ordem=min(c.aml_id for c in cands))


def _ambiguo(propostas, camada, acao, texto=None, bloqueios=()):
    props = sorted(propostas, key=lambda p: p.chave_ordem())
    n = len(props)
    evid = [_ev("unico", t.FORCA_CONTRA, texto or "%d options fit equally: choose one" % n, opcoes=n)]
    return _Resultado(AMBIGUO, alternativas=props[:t.MAX_ALTERNATIVAS], camada=camada, acao=acao,
                      evidencias=evid, bloqueios=bloqueios)


# ---------------------------------------------------------------------------
# Partner identification (L4, and the partner used by L5/L6)
# ---------------------------------------------------------------------------

def _padrao_da_linha(linha, ctx, tipo):
    chave = _norm.chave_padrao(linha, ctx.docs_empresa)
    if chave is None:
        return None
    lista = ctx.padroes.get((linha.sentido, tipo, chave[0], chave[1]), ())
    if not lista:
        return None
    return sorted(lista, key=lambda p: (-p.predominancia, -p.n_pos, p.id))[0]


def _padrao_parceiro_valido(p, cfg):
    return (p is not None and p.destino_partner_id is not None
            and p.n_pos >= cfg.parceiro_min_pos and p.predominancia >= cfg.padrao_pred_classificacao)


def _padrao_parceiro_verde(p, cfg):
    return (_padrao_parceiro_valido(p, cfg) and p.n_neg == 0 and p.predominancia >= 0.9999)


def _parceiro_por_nome(linha, ctx):
    """Partner whose distinctive name tokens are in the text, if unique."""
    toks = set(linha.tokens)
    if not toks:
        return None
    candidatos = set()
    for tok in toks:
        candidatos |= ctx.parceiros_por_token.get(tok, set())
    achados = []
    for pid in sorted(candidatos):
        nome = ctx.tokens_parceiro.get(pid, ())
        if not nome:
            continue
        presentes = sum(1 for tok in nome if tok in toks)
        if presentes == len(nome) or (len(nome) >= 3 and presentes >= 2):
            achados.append(pid)
    s = 1 if linha.valor > 0 else -1
    com_aberto = {c.partner_id for c in ctx.por_sinal[s]}
    achados = [pid for pid in achados if pid in com_aberto]
    return achados[0] if len(achados) == 1 else None


def _identificar_l4(linha, ctx):
    """``(partner_id, evidencias, padrao, verde)`` from name or learned pattern, or None."""
    cfg = ctx.config
    padrao = _padrao_da_linha(linha, ctx, "parceiro")
    if not _padrao_parceiro_valido(padrao, cfg):
        padrao = None
    por_nome = _parceiro_por_nome(linha, ctx)
    if padrao is not None and por_nome is not None and padrao.destino_partner_id != por_nome:
        return None  # name and learned pattern disagree: nobody is identified
    evid = []
    pid = None
    verde = False
    if padrao is not None:
        pid = padrao.destino_partner_id
        verde = _padrao_parceiro_verde(padrao, cfg)
        evid.append(_ev("parceiro_aprendido", t.FORCA_FORTE if verde else t.FORCA_MEDIA,
                        "Learned partner (%d confirmations)" % padrao.n_pos,
                        padrao_id=padrao.id, n_pos=padrao.n_pos))
    if por_nome is not None:
        pid = por_nome
        nome = " ".join(ctx.tokens_parceiro.get(por_nome, ()))
        evid.append(_ev("nome_no_texto", t.FORCA_MEDIA, "Name %s in the text" % nome,
                        partner_id=por_nome))
    if pid is None:
        return None
    return pid, evid, padrao, verde


def _parceiro_identificado(linha, ctx, excl):
    """Partner for L5/L6: line partner → document → L4 (name/pattern)."""
    if linha.partner_id:
        return linha.partner_id, [_ev("parceiro_na_linha", t.FORCA_FORTE, "Partner already on the line",
                                      partner_id=linha.partner_id)]
    docs = ctx.docs_terceiros(linha)
    if docs:
        pids = {c.partner_id for c in ctx.compativeis(linha, excl)
                if c.partner_vat and c.partner_vat in docs and c.partner_id}
        if len(pids) == 1:
            pid = pids.pop()
            return pid, [_ev("cnpj_igual", t.FORCA_FORTE, "Tax ID in the text matches the partner",
                             partner_id=pid)]
    ident = _identificar_l4(linha, ctx)
    if ident:
        return ident[0], ident[1]
    return None


def _ident_base(linha, ctx):
    if linha.id not in ctx._ident:
        ident = _parceiro_identificado(linha, ctx, frozenset())
        ctx._ident[linha.id] = ident[0] if ident else None
    return ctx._ident[linha.id]


# ---------------------------------------------------------------------------
# Layers
# ---------------------------------------------------------------------------

def _l1(linha, ctx, excl):
    cfg = ctx.config
    docs = ctx.docs_terceiros(linha)
    janela = cfg.transferencia_janela_dias

    def oposta(cp, empresa):
        return (cp.id != linha.id and cp.company_id == empresa and not cp.conciliada
                and not cp.moeda_estrangeira and cp.valor == -linha.valor
                and abs((cp.data - linha.data).days) <= janela
                and ("linha", cp.id) not in excl)

    # (b) group: a document of a paired company
    exatos = [p for p in ctx.pares if p.documento in docs]
    raiz_pares = []
    if not exatos and TOKENS_TRANSFERENCIA_GRUPO & set(linha.texto_norm.split()):
        raizes = {d[:8] for d in docs if len(d) == 14}
        raiz_pares = [p for p in ctx.pares if p.raiz and p.raiz in raizes]
    if exatos or raiz_pares:
        pares = exatos or raiz_pares
        props = []
        for par in pares:
            for cp in ctx.contraparte:
                if cp.journal_id != linha.journal_id and oposta(cp, par.company_par_id):
                    props.append(_prop_intercompany(linha, par, cp, exato=bool(exatos)))
        if len(props) == 1:
            return _Resultado(PROPOSTA, props[0])
        if len(props) >= 2:
            return _ambiguo(props, t.CAMADA_L1, t.ACAO_INTERCOMPANY,
                            "Opposite entries in %d group companies: which one?" % len(props))
        if exatos and len({p.company_par_id for p in exatos}) == 1:
            return _Resultado(PROPOSTA, _prop_intercompany(linha, exatos[0], None, exato=True))
        return _Resultado(AMBIGUO, camada=t.CAMADA_L1, acao=t.ACAO_INTERCOMPANY, evidencias=[
            _ev("raiz_cnpj", t.FORCA_CONTRA,
                "Group company root without an exact branch: which company?",
                empresas=sorted({p.company_par_id for p in pares}))])

    # (a) same company — never for a line that names a third party (document
    # or the name of a partner with open items), on either end.
    if docs or _parceiro_por_nome(linha, ctx) is not None:
        return None
    props = []
    for cp in ctx.contraparte:
        if cp.journal_id != linha.journal_id and oposta(cp, cfg.company_id) \
                and not ctx.docs_terceiros(cp) and _parceiro_por_nome(cp, ctx) is None:
            alvo = t.Alvo(journal_destino_id=cp.journal_id, linha_par_id=cp.id)
            evid = [_ev("par_transferencia", t.FORCA_FORTE,
                        "Opposite entry on %s in another bank account" % _conf.fmt_data(cp.data),
                        linha_par_id=cp.id, journal_id=cp.journal_id),
                    _ev("valor_exato", t.FORCA_FORTE, "Exact amount")]
            props.append(_Proposta(t.CAMADA_L1, t.ACAO_TRANSFERIR, alvo, evid,
                                   consumo={("linha", cp.id): abs(linha.valor)},
                                   capacidade={("linha", cp.id): abs(cp.valor)},
                                   camada_verde=True, isento_parceiro=True,
                                   dias=abs((cp.data - linha.data).days), ordem=cp.id))
    for c in ctx.transito:
        if (c.residual > 0) == (linha.valor > 0) and ctx.exato(c, linha) and ("aml", c.aml_id) not in excl:
            alvo = t.Alvo(aml_ids=(c.aml_id,))
            evid = [_ev("par_transferencia", t.FORCA_FORTE,
                        "Open item %s in the transfer account" % (c.nome_move or c.aml_id),
                        aml_id=c.aml_id),
                    _ev("valor_exato", t.FORCA_FORTE, "Exact amount")]
            props.append(_Proposta(t.CAMADA_L1, t.ACAO_TRANSFERIR, alvo, evid,
                                   consumo={("aml", c.aml_id): abs(c.residual)},
                                   capacidade={("aml", c.aml_id): abs(c.residual)},
                                   camada_verde=True, isento_parceiro=True,
                                   dias=abs((c.data - linha.data).days), ordem=c.aml_id))
    if len(props) == 1:
        return _Resultado(PROPOSTA, props[0])
    if len(props) >= 2:
        return _ambiguo(props, t.CAMADA_L1, t.ACAO_TRANSFERIR,
                        "%d possible other ends of this transfer" % len(props))
    # "Waiting for the other end" from the own tax ID only when no open item has
    # the exact amount (a client's PIX may carry the receiver's CNPJ too).
    if ctx.docs_empresa & set(linha.documentos) and not any(
            ctx.exato(c, linha) for c in ctx.compativeis(linha, excl)):
        evid = [_ev("aguardando_par", t.FORCA_MEDIA,
                    "Own company's tax ID in the text: waiting for the other end")]
        return _Resultado(PROPOSTA, _Proposta(t.CAMADA_L1, t.ACAO_TRANSFERIR, None, evid,
                                              camada_verde=False, isento_parceiro=True))
    return None


def _prop_intercompany(linha, par, cp, exato=True):
    evid = []
    if cp is not None:
        evid.append(_ev("par_transferencia", t.FORCA_FORTE,
                        "Opposite entry in the group company on %s" % _conf.fmt_data(cp.data),
                        linha_par_id=cp.id, company_id=par.company_par_id))
        evid.append(_ev("valor_exato", t.FORCA_FORTE, "Exact amount"))
        if not exato:
            evid.append(_ev("raiz_cnpj", t.FORCA_MEDIA,
                            "Group company found by the root of the tax ID and the amount",
                            company_id=par.company_par_id))
        consumo = {("linha", cp.id): abs(linha.valor)}
        capacidade = {("linha", cp.id): abs(cp.valor)}
    else:
        evid.append(_ev("aguardando_par", t.FORCA_MEDIA,
                        "Group company's tax ID in the text: waiting for the other end",
                        company_id=par.company_par_id))
        consumo = capacidade = None
    rateio = (t.Rateio(account_id=par.account_id, valor=linha.valor, partner_id=par.partner_id),)
    alvo = t.Alvo(company_destino_id=par.company_par_id, linha_par_id=cp.id if cp else None,
                  partner_id=par.partner_id, rateio=rateio)
    return _Proposta(t.CAMADA_L1, t.ACAO_INTERCOMPANY, alvo, evid, consumo=consumo,
                     capacidade=capacidade, camada_verde=cp is not None, intercompany=True,
                     parceiro_resolvido=par.partner_id is not None,
                     dias=abs((cp.data - linha.data).days) if cp else 0,
                     ordem=cp.id if cp else par.company_par_id)


def _l2(linha, ctx, excl, regra_mapa=None):
    docs = ctx.docs_terceiros(linha)
    compat = ctx.compativeis(linha, excl)
    props = []
    for c in compat:
        if not ctx.exato(c, linha):
            continue
        ident = []
        if c.partner_vat and c.partner_vat in docs:
            ident.append(_ev("cnpj_igual", t.FORCA_FORTE, "Tax ID %s matches %s" % (
                c.partner_vat, c.partner_nome or "the partner"), documento=c.partner_vat,
                partner_id=c.partner_id))
        ref = _ref_no_texto(c, linha)
        if ref:
            ident.append(_ev("numero_doc_no_texto", t.FORCA_FORTE, "Document %s cited in the text" % ref,
                             documento=ref, aml_id=c.aml_id))
        if linha.partner_id and c.partner_id == linha.partner_id:
            texto = ("Partner set by rule %s" % regra_mapa.nome) if regra_mapa else "Partner already on the line"
            ident.append(_ev("parceiro_na_linha", t.FORCA_FORTE, texto, partner_id=c.partner_id))
        if ident:
            dif = _dif.calcular(linha.valor, [c.residual], ctx.config)
            props.append(_prop_casar(linha, [c], t.CAMADA_L2, ident, ctx, camada_verde=True,
                                     diferenca=dif))
    if not props:
        return None
    if len(props) >= 2:
        com_doc = [p for p in props if any(e.codigo == "numero_doc_no_texto" for e in p.evidencias)]
        if len(com_doc) != 1:
            return _ambiguo(props, t.CAMADA_L2, t.ACAO_CASAR)
        # V7-d: the document number picks one of several equal items: blue, never Ready.
        escolhida = com_doc[0]
        escolhida.unica = False
        escolhida.evidencias.append(_ev("unico", t.FORCA_CONTRA,
                                        "Another open item with the same amount"))
        escolhida.alternativas = [p for p in props if p is not escolhida]
        return _Resultado(PROPOSTA, escolhida)
    prop = props[0]
    # V7-d: another open item of the same partner and amount → never green.
    escolhido = prop.alvo.aml_ids[0]
    pid = ctx.candidatos_por_id[escolhido].partner_id
    iguais = [c for c in compat if c.aml_id != escolhido and pid and c.partner_id == pid
              and ctx.exato(c, linha)]
    if iguais:
        prop.unica = False
        prop.evidencias.append(_ev("unico", t.FORCA_CONTRA, "Another open item with the same amount",
                                   aml_ids=[c.aml_id for c in iguais]))
        prop.alternativas = [_prop_casar(linha, [c], t.CAMADA_L2, [], ctx) for c in iguais]
    return _Resultado(PROPOSTA, prop)


def _guarda(linha, ctx, excl, partner_id):
    """Open items that a direct posting would duplicate (§3.3 L3/L7 guard)."""
    docs = ctx.docs_terceiros(linha)
    return [c for c in ctx.compativeis(linha, excl)
            if ctx.exato(c, linha) and ((partner_id and c.partner_id == partner_id)
                                        or (c.partner_vat and c.partner_vat in docs))]


def _resultado_lancar(linha, ctx, excl, prop, partner_id):
    titulos = _guarda(linha, ctx, excl, partner_id)
    if not titulos:
        return _Resultado(PROPOSTA, prop)
    alternativas = [prop] + [_prop_casar(linha, [c], prop.camada, [], ctx) for c in titulos]
    nome = titulos[0].partner_nome or "this partner"
    return _Resultado(GUARDA, alternativas=alternativas[:t.MAX_ALTERNATIVAS], camada=prop.camada,
                      acao=t.ACAO_LANCAR, evidencias=[_ev(
                          "documento_faltando", t.FORCA_CONTRA,
                          "There is an open item of %s with this amount" % nome,
                          aml_ids=[c.aml_id for c in titulos])])


def _l3(linha, ctx, excl, regra_mapa):
    for regra in ctx.regras:
        if regra_mapa is not None and _regras.so_mapeamento(regra):
            continue
        if not _regras.casa(regra, linha, linha.partner_id):
            continue
        if _regras.so_mapeamento(regra):
            if linha.partner_id:
                continue  # the line already has a partner: nothing to map
            linha2 = dataclasses.replace(linha, partner_id=regra.mapped_partner_id)
            return ("mapear", linha2, regra)
        partes = _regras.rateio(regra, linha)
        if partes is None:
            continue
        p_res = _regras.parceiro_resultante(regra, linha)
        evid = [_ev("regra", t.FORCA_FORTE, "Rule %s" % (regra.nome or regra.id), regra_id=regra.id)]
        conta_parceiro = {r.partner_id for r in partes if r.partner_id}
        if linha.partner_id and conta_parceiro and linha.partner_id not in conta_parceiro:
            evid.append(_ev("parceiro_na_linha", t.FORCA_CONTRA,
                            "The partner on the line differs from the rule's partner",
                            partner_linha_id=linha.partner_id))
        alvo = t.Alvo(rateio=partes, partner_id=p_res)
        prop = _Proposta(t.CAMADA_L3, t.ACAO_LANCAR, alvo, evid, regra=regra, origem="regra",
                         camada_verde=regra.destino == "pronto" or regra.trigger == "auto_reconcile",
                         isento_parceiro=p_res is None, parceiro_resolvido=p_res is not None,
                         ordem=regra.id)
        return _resultado_lancar(linha, ctx, excl, prop, p_res)
    return None


def _l4(linha, ctx, excl):
    ident = _identificar_l4(linha, ctx)
    if not ident:
        return None
    pid, evid, padrao, verde = ident
    cands = [c for c in ctx.compativeis(linha, excl) if c.partner_id == pid and ctx.exato(c, linha)]
    if not cands:
        return None
    props = []
    for c in cands:
        extra = []
        if padrao is not None and padrao.mediana_valor and padrao.n_pos >= ctx.config.mediana_min_n \
                and abs(linha.valor) > ctx.config.mediana_fator * abs(padrao.mediana_valor):
            extra.append(_ev("historico_valor", t.FORCA_CONTRA,
                             "Amount above %d× the usual (%s)" % (
                                 ctx.config.mediana_fator, _conf.fmt_valor(padrao.mediana_valor)),
                             mediana=padrao.mediana_valor))
        dif = _dif.calcular(linha.valor, [c.residual], ctx.config)
        p = _prop_casar(linha, [c], t.CAMADA_L4, evid, ctx, camada_verde=verde, diferenca=dif,
                        extra=extra)
        p.padrao = padrao
        props.append(p)
    if len(props) >= 2:
        return _ambiguo(props, t.CAMADA_L4, t.ACAO_CASAR)
    return _Resultado(PROPOSTA, props[0])


def _l5(linha, ctx, excl, ident, notas):
    pid, evid = ident
    cfg = ctx.config
    alvo_valor = abs(linha.valor)
    cands = [c for c in ctx.compativeis(linha, excl)
             if c.partner_id == pid and abs(c.residual) <= alvo_valor + cfg.tol_valor]
    cands = cands[:cfg.comb_max_candidatos]
    por_id = {c.aml_id: c for c in cands}
    gasto = 0
    if len(cands) >= 2:
        r = _comb.combinar(alvo_valor, [(c.aml_id, c.residual) for c in cands],
                           max_itens=cfg.comb_max_itens, orcamento=cfg.comb_orcamento,
                           tol=cfg.tol_valor)
        gasto = r.avaliacoes
        if r.atalho:
            itens = [por_id[k] for k in r.atalho]
            extra = [_ev("ordem_vencimento", t.FORCA_MEDIA,
                         "The %d oldest items close the amount" % len(itens), itens=len(itens))]
            return _Resultado(PROPOSTA, _prop_comb(linha, itens, evid, ctx, extra))
        if len(r.exatas) >= 2:
            props = [_prop_comb(linha, [por_id[k] for k in combo], evid, ctx) for combo in r.exatas[:2]]
            return _ambiguo(props, t.CAMADA_L5, t.ACAO_CASAR,
                            "More than one combination of items closes the amount")
        if len(r.exatas) == 1 and not r.esgotou:
            return _Resultado(PROPOSTA, _prop_comb(linha, [por_id[k] for k in r.exatas[0]], evid, ctx))
        if r.esgotou:
            notas.append("Too many combinations: use Match to pick the items")
    return _l5_n1(linha, ctx, excl, pid, evid, notas, cfg.comb_orcamento - gasto)


def _prop_comb(linha, itens, evid, ctx, extra=()):
    dif = _dif.calcular(linha.valor, [c.residual for c in itens], ctx.config)
    return _prop_casar(linha, itens, t.CAMADA_L5, evid, ctx, diferenca=dif, extra=extra)


def _l5_n1(linha, ctx, excl, pid, evid, notas, orcamento):
    """N:1 — other pending lines of the same partner close one item together."""
    cfg = ctx.config
    if orcamento <= 0:
        return None
    hoje = cfg.hoje
    irmas = [l for l in ctx.linhas
             if l.id != linha.id and l.journal_id == linha.journal_id and l.sentido == linha.sentido
             and abs((l.data - linha.data).days) <= cfg.n1_janela_dias and not l.conciliada
             and not l.moeda_estrangeira and not l.periodo_bloqueado
             and not (l.adiada_ate and l.adiada_ate > hoje)
             and _ident_base(l, ctx) == pid]
    if not irmas:
        return None
    irmas.sort(key=lambda l: (l.data, l.id))
    a = abs(linha.valor)
    titulos = [c for c in ctx.compativeis(linha, excl)
               if c.partner_id == pid and abs(c.residual) > a + cfg.tol_valor]
    solucoes = []
    esgotou = False
    for c in titulos:
        r = _comb.combinar(abs(c.residual) - a, [(l.id, l.valor) for l in irmas],
                           max_itens=cfg.n1_max_linhas - 1, orcamento=orcamento, tol=cfg.tol_valor,
                           min_itens=1)
        orcamento -= r.avaliacoes
        esgotou = esgotou or r.esgotou
        for combo in r.exatas:
            solucoes.append((c, combo))
        if len(solucoes) >= 2 or orcamento <= 0:
            esgotou = esgotou or orcamento <= 0
            break
    if not solucoes:
        if esgotou:
            notas.append("Too many combinations: use Match to pick the items")
        return None
    props = []
    for c, combo in solucoes[:2]:
        irmas_valor = sum(abs(ctx.linhas_por_id[i].valor) for i in combo)
        extra = [_ev("valor_exato", t.FORCA_MEDIA,
                     "With %d other payment(s) (%s) it closes the item" % (len(combo), _conf.fmt_valor(irmas_valor)),
                     linhas_irmas=list(combo))]
        props.append(_prop_casar(linha, [c], t.CAMADA_L5, evid, ctx, valores=((c.aml_id, a),),
                                 consumo={("aml", c.aml_id): a}, linhas_irmas=combo, extra=extra))
    if len(solucoes) >= 2:
        return _ambiguo(props, t.CAMADA_L5, t.ACAO_CASAR,
                        "More than one group of payments closes an item")
    if esgotou:
        notas.append("Too many combinations: use Match to pick the items")
        return None
    return _Resultado(PROPOSTA, props[0])


def _l6(linha, ctx, excl, ident):
    pid, evid = ident
    cfg = ctx.config
    a = abs(linha.valor)
    cands = [c for c in ctx.compativeis(linha, excl)
             if c.partner_id == pid and not ctx.exato(c, linha)
             and a * 100 <= abs(c.residual) * cfg.diferenca_fator_max_pct]
    if not cands:
        return None
    props = []
    for c in cands:
        dif = _dif.calcular(linha.valor, [c.residual], cfg)
        if dif is not None and dif.modo == "parcial":
            valores = ((c.aml_id, a),)
            consumo = {("aml", c.aml_id): a}
        else:
            valores = ()
            consumo = None
        props.append(_prop_casar(linha, [c], t.CAMADA_L6, evid, ctx, diferenca=dif,
                                 valores=valores, consumo=consumo))
    if len(props) >= 2:
        return _ambiguo(props, t.CAMADA_L6, t.ACAO_CASAR,
                        "%d items of this partner could take this payment" % len(props))
    return _Resultado(PROPOSTA, props[0])


def _l7(linha, ctx, excl):
    cfg = ctx.config
    padrao = _padrao_da_linha(linha, ctx, "classificacao")
    if padrao is None or padrao.destino_account_id is None:
        return None
    if padrao.n_pos < cfg.padrao_min_pos or padrao.predominancia < cfg.padrao_pred_classificacao:
        return None
    limite = cfg.hoje - timedelta(days=cfg.padrao_dias_sem_negativo)
    if padrao.ultimo_negativo_em is not None and padrao.ultimo_negativo_em >= limite:
        return None
    evid = [_ev("padrao", t.FORCA_MEDIA, "Learned from %d earlier postings" % padrao.n_pos,
                padrao_id=padrao.id, n_pos=padrao.n_pos)]
    if padrao.mediana_valor and padrao.n_pos >= cfg.mediana_min_n \
            and abs(linha.valor) > cfg.mediana_fator * abs(padrao.mediana_valor):
        evid.append(_ev("historico_valor", t.FORCA_CONTRA, "Amount above %d× the usual (%s)" % (
            cfg.mediana_fator, _conf.fmt_valor(padrao.mediana_valor)), mediana=padrao.mediana_valor))
    rateio = (t.Rateio(account_id=padrao.destino_account_id, valor=linha.valor,
                       partner_id=padrao.destino_partner_id, product_id=padrao.destino_product_id),)
    alvo = t.Alvo(rateio=rateio, partner_id=padrao.destino_partner_id)
    prop = _Proposta(t.CAMADA_L7, t.ACAO_LANCAR, alvo, evid, padrao=padrao, origem="padrao",
                     camada_verde=False, parceiro_resolvido=padrao.destino_partner_id is not None,
                     ordem=padrao.id)
    return _resultado_lancar(linha, ctx, excl, prop, padrao.destino_partner_id)


def _l8(linha, ctx, excl):
    cands = [c for c in ctx.compativeis(linha, excl) if ctx.exato(c, linha)]
    if not cands:
        return None
    extra = [_ev("unico", t.FORCA_FRACA, "Only the amount matches")]
    props = [_prop_casar(linha, [c], t.CAMADA_L8, [], ctx,
                         diferenca=_dif.calcular(linha.valor, [c.residual], ctx.config), extra=extra)
             for c in cands]
    if len(props) >= 2:
        return _ambiguo(props, t.CAMADA_L8, t.ACAO_CASAR,
                        "%d open items with this amount and nothing else to tell them apart" % len(props))
    return _Resultado(PROPOSTA, props[0])


def _nada(linha, ctx, excl, ident, notas):
    cfg = ctx.config
    docs = ctx.docs_terceiros(linha)
    pid = ident[0] if ident else linha.partner_id
    docs_hist = [d for d in docs if d in cfg.documentos_com_historico]
    parc_hist = pid is not None and pid in cfg.parceiros_com_historico
    if docs_hist or parc_hist:
        abertos = [c for c in ctx.compativeis(linha, frozenset())
                   if (pid and c.partner_id == pid) or (c.partner_vat and c.partner_vat in docs_hist)]
        if not abertos:
            return _Resultado(FALTANDO, camada=t.CAMADA_NADA, acao=t.ACAO_NENHUMA, evidencias=[_ev(
                "documento_faltando", t.FORCA_CONTRA,
                "Probable missing bill: this partner was paid against bills before, and none is open",
                documento=(docs_hist[0] if docs_hist else None), partner_id=pid)], bloqueios=notas)
    return _Resultado(NENHUMA, camada=t.CAMADA_NADA, bloqueios=notas)


def _teto_azul(r):
    """Blue ceiling (audit N-1, V29): everything found after a partner-mapping rule that a
    Manager has not approved depends only on the partner that rule filled in — no green.

    (A tax ID or a document number in the text was already looked for in the first L2 pass,
    before any mapping, so nothing independent of the rule is capped here.)
    """
    for p in ([r.proposta] if r.proposta is not None else []) + list(r.alternativas):
        if isinstance(p, _Proposta):
            p.camada_verde = False
            for alt in p.alternativas:
                if isinstance(alt, _Proposta):
                    alt.camada_verde = False


def _camadas(linha, ctx, excl, regra_mapa=None):
    notas = []
    if regra_mapa is None:
        r = _l1(linha, ctx, excl)
        if r is not None:
            return r
    r = _l2(linha, ctx, excl, regra_mapa)
    if r is not None:
        return r
    r = _l3(linha, ctx, excl, regra_mapa)
    if isinstance(r, tuple):  # partner mapping: run again from L2 with the partner filled
        _tag, linha2, regra = r
        r = _camadas(linha2, ctx, excl, regra_mapa=regra)
        if not regra.aprovada:
            _teto_azul(r)
        return r
    if r is not None:
        return r
    r = _l4(linha, ctx, excl)
    if r is not None:
        return r
    ident = _parceiro_identificado(linha, ctx, excl)
    if ident:
        r = _l5(linha, ctx, excl, ident, notas)
        if r is None:
            r = _l6(linha, ctx, excl, ident)
        if r is not None:
            r.bloqueios.extend(n for n in notas if n not in r.bloqueios)
            return r
    for camada in (_l7, _l8):
        r = camada(linha, ctx, excl)
        if r is not None:
            r.bloqueios.extend(n for n in notas if n not in r.bloqueios)
            return r
    return _nada(linha, ctx, excl, ident, notas)


def _avaliar(linha, ctx, excl):
    cfg = ctx.config
    if linha.conciliada:
        return _Resultado(PULA, camada=t.CAMADA_L0, bloqueios=["Already reconciled"])
    if linha.adiada_ate and linha.adiada_ate > cfg.hoje:
        return _Resultado(PULA, camada=t.CAMADA_L0,
                          bloqueios=["Postponed until %s" % _conf.fmt_data(linha.adiada_ate)])
    if linha.moeda_estrangeira:
        return _Resultado(BLOQUEIO, camada=t.CAMADA_L0,
                          bloqueios=["Foreign currency: manual posting only"])
    if linha.periodo_bloqueado:
        return _Resultado(BLOQUEIO, camada=t.CAMADA_L0,
                          bloqueios=["Locked period: ask a Manager to move the lock date"])
    r = _camadas(linha, ctx, excl)
    if linha.possivel_duplicata:
        r.duplicata = True
        r.duplicata_de = linha.duplicata_de
    return r


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------

def _politica(linha, p, cfg):
    return _conf.Politica(valor=linha.valor, teto_pronto=cfg.teto_pronto,
                          exigir_parceiro=cfg.exigir_parceiro, parceiro_resolvido=p.parceiro_resolvido,
                          isento_parceiro=p.isento_parceiro, intercompany=p.intercompany,
                          disjuntor_ativo=cfg.disjuntor_ativo)


def _criterios(p, cfg, disputada=False):
    return _conf.Criterios(
        tem_proposta=True, camada_verde=p.camada_verde,
        valor_exato=_dif.conta_como_exata(p.diferenca, cfg), unica=p.unica,
        nao_disputada=not disputada, vencimento_ok=p.vencimento_ok,
        sem_contra=not _conf.tem_contra(p.evidencias))


def _sugestao_de(linha, p, cfg, faixa=None, exibicao=None, bloqueios=(), alternativas=(),
                 evidencias_extra=(), mas=None):
    if faixa is None:
        faixa = _conf.faixa_motor(_criterios(p, cfg))
        if faixa == t.FAIXA_VERDE:
            exibicao, bloq = _conf.exibicao(faixa, _politica(linha, p, cfg))
            bloqueios = tuple(bloqueios) + bloq
        else:
            exibicao, _b = _conf.exibicao(faixa)
    evid = tuple(p.evidencias) + tuple(evidencias_extra)
    return t.Sugestao(
        linha_id=linha.id, acao=p.acao, faixa=faixa, exibicao=exibicao, camada=p.camada,
        alvo=p.alvo, valor=linha.valor, diferenca=p.diferenca,
        motivos=_conf.motivos(evid, mas), evidencias=evid,
        alternativas=tuple(alternativas)[:t.MAX_ALTERNATIVAS], bloqueios=tuple(bloqueios),
        origem=p.origem, regra_id=p.regra.id if p.regra else None,
        padrao_id=p.padrao.id if p.padrao else None)


def _alternativa(linha, p, cfg):
    """An option shown without pre-selection: never above blue."""
    faixa = _conf.faixa_motor(_criterios(p, cfg))
    if faixa == t.FAIXA_VERDE:
        faixa = t.FAIXA_AZUL
    exib, _b = _conf.exibicao(faixa)
    return _sugestao_de(linha, p, cfg, faixa=faixa, exibicao=exib)


def _vazia(linha, camada, acao, faixa, evidencias=(), bloqueios=(), alternativas=()):
    exib, _b = _conf.exibicao(faixa)
    evid = tuple(evidencias)
    return t.Sugestao(linha_id=linha.id, acao=acao, faixa=faixa, exibicao=exib, camada=camada,
                      alvo=None, valor=linha.valor, motivos=_conf.motivos(evid), evidencias=evid,
                      alternativas=tuple(alternativas)[:t.MAX_ALTERNATIVAS], bloqueios=tuple(bloqueios))


def _categorias(linha, cfg):
    contas = cfg.categorias_entrada if linha.valor > 0 else cfg.categorias_saida
    saida = []
    for conta in contas[:3]:
        saida.append(t.Sugestao(
            linha_id=linha.id, acao=t.ACAO_LANCAR, faixa=t.FAIXA_NENHUMA, exibicao=t.EXIBICAO_SEM,
            camada=t.CAMADA_NADA, valor=linha.valor,
            alvo=t.Alvo(rateio=(t.Rateio(account_id=conta, valor=linha.valor),)),
            motivos=("Habitual category",)))
    return saida


def _montar(linha, r, estado, cfg, notas_alocacao):
    bloqueios = list(r.bloqueios) + list(notas_alocacao)
    if r.tipo == PULA:
        return _vazia(linha, t.CAMADA_L0, t.ACAO_NENHUMA, t.FAIXA_NENHUMA, bloqueios=bloqueios)
    if r.tipo == BLOQUEIO:
        return _vazia(linha, t.CAMADA_L0, t.ACAO_NENHUMA, t.FAIXA_LARANJA, bloqueios=bloqueios)

    if r.tipo == PROPOSTA:
        p = r.proposta
        alternativas = [_alternativa(linha, a, cfg) for a in sorted(p.alternativas, key=lambda a: a.chave_ordem())]
        if r.duplicata:
            ev = _ev("possivel_duplicata", t.FORCA_CONTRA,
                     "Possible duplicate of %s" % _conf.fmt_data(r.duplicata_de) if r.duplicata_de
                     else "Possible duplicate", data=r.duplicata_de.isoformat() if r.duplicata_de else None)
            return _vazia(linha, t.CAMADA_L0, p.acao, t.FAIXA_LARANJA, evidencias=[ev],
                          bloqueios=bloqueios,
                          alternativas=[_alternativa(linha, p, cfg)] + alternativas)
        if estado is not None and estado.tipo == _aloc.DISPUTA:
            if estado.rival_data is not None:
                texto = "Disputed with the transaction of %s (%s)" % (
                    _conf.fmt_data(estado.rival_data), _conf.fmt_valor(estado.rival_valor))
            else:
                texto = "Disputed with a suggestion of another transaction"
            ev = _ev("disputado", t.FORCA_CONTRA, texto, linha_id=estado.rival_linha_id)
            return _vazia(linha, p.camada, p.acao, t.FAIXA_LARANJA, evidencias=[ev] + p.evidencias,
                          bloqueios=bloqueios, alternativas=[_alternativa(linha, p, cfg)] + alternativas)
        return _sugestao_de(linha, p, cfg, bloqueios=bloqueios, alternativas=alternativas)

    if r.tipo in (AMBIGUO, GUARDA):
        alternativas = [_alternativa(linha, a, cfg) for a in r.alternativas]
        evid = list(r.evidencias)
        if r.duplicata:
            evid.insert(0, _ev("possivel_duplicata", t.FORCA_CONTRA, "Possible duplicate of %s" %
                               _conf.fmt_data(r.duplicata_de) if r.duplicata_de else "Possible duplicate"))
        camada = t.CAMADA_L0 if r.duplicata else r.camada
        return _vazia(linha, camada, r.acao, t.FAIXA_LARANJA, evidencias=evid, bloqueios=bloqueios,
                      alternativas=alternativas)

    if r.tipo == FALTANDO:
        return _vazia(linha, t.CAMADA_L0 if r.duplicata else t.CAMADA_NADA, t.ACAO_NENHUMA,
                      t.FAIXA_LARANJA, evidencias=r.evidencias, bloqueios=bloqueios)

    # NENHUMA
    if r.duplicata:
        ev = _ev("possivel_duplicata", t.FORCA_CONTRA, "Possible duplicate of %s" %
                 _conf.fmt_data(r.duplicata_de) if r.duplicata_de else "Possible duplicate")
        return _vazia(linha, t.CAMADA_L0, t.ACAO_NENHUMA, t.FAIXA_LARANJA, evidencias=[ev],
                      bloqueios=bloqueios)
    return _vazia(linha, t.CAMADA_NADA, t.ACAO_NENHUMA, t.FAIXA_NENHUMA, bloqueios=bloqueios,
                  alternativas=_categorias(linha, cfg))


def _arestas(linha, r):
    """Allocation edges of a pre-selected proposal (none for ambiguous/duplicate)."""
    if r.tipo != PROPOSTA or r.duplicata:
        return []
    p = r.proposta
    k = _aloc.chave(p.camada, p.forca, p.dias, linha.data, linha.id)
    return [_aloc.Aresta(recurso, linha.id, consumo, p.capacidade.get(recurso, consumo), k,
                         linha.data, linha.valor)
            for recurso, consumo in sorted(p.consumo.items())]


# ---------------------------------------------------------------------------
# Fingerprint (the applier recomputes it to detect stale suggestions)
# ---------------------------------------------------------------------------

#: Config fields that change a suggestion (context lists such as habitual
#: categories are left out: they move every day and do not change a match).
CAMPOS_CONFIG_IMPRESSAO = (
    "company_id", "tol_valor", "dif_abs", "dif_pct_bp", "janela_antes", "janela_depois",
    "janela_verde", "teto_pronto", "exigir_parceiro", "disjuntor_ativo", "contas_diferenca",
    "conta_transferencia_id", "transferencia_janela_dias", "comb_max_candidatos",
    "comb_max_itens", "comb_orcamento", "n1_max_linhas", "n1_janela_dias",
    "diferenca_fator_max_pct", "padrao_min_pos", "padrao_pred_classificacao",
    "padrao_dias_sem_negativo", "parceiro_min_pos", "mediana_fator", "mediana_min_n",
)


def hash_config(config):
    dados = config.to_dict()
    base = {k: dados.get(k) for k in CAMPOS_CONFIG_IMPRESSAO}
    return hashlib.sha1(json.dumps(base, sort_keys=True, default=str).encode()).hexdigest()


#: Keys of ``Diferenca`` that are part of the proposal (``material`` is derived from them).
_CHAVES_DIFERENCA = ("valor", "modo", "account_id")


def proposta_canonica(acao, faixa, exibicao, regra_id, alvo, diferenca):
    """What the user (or the batch/automatic job) confirms, in a stable JSON form.

    ``alvo``/``diferenca`` are the JSON dicts of ``Sugestao.to_dict()`` (or ``None``): the
    same shape the service stores in ``gzc.sugestao.dados``, so the fingerprint computed by
    the engine, by the service and recomputed from the stored row is the same (audit A-1).
    """
    diferenca = diferenca or {}
    return [acao or "", faixa or "", exibicao or "", int(regra_id or 0), alvo or {},
            {k: diferenca.get(k) for k in _CHAVES_DIFERENCA} if diferenca else {}]


def proposta_da_sugestao(s):
    """:func:`proposta_canonica` of a :class:`~.tipos.Sugestao`."""
    dados = s.to_dict()
    return proposta_canonica(s.acao, s.faixa, s.exibicao, s.regra_id, dados.get("alvo"),
                             dados.get("diferenca"))


def impressao(linha_id, valor, itens, regra_write_date="", config_hash="", versao=VERSAO_MOTOR,
              proposta=None):
    """sha1 of line id, amount, target items + residuals, rule write_date, version, config (§3.5)
    and, since 2.0.1, the proposal itself (action, band, display level, rule and target —
    :func:`proposta_canonica`): a stored suggestion edited afterwards no longer matches.

    ``itens``: iterable of ``(aml_id, residual_centavos)``.
    """
    dados = [int(linha_id), int(valor), sorted((int(a), int(r)) for a, r in itens),
             str(regra_write_date or ""), versao, config_hash]
    if proposta is not None:
        dados.append(proposta)
    return hashlib.sha1(json.dumps(dados, sort_keys=True).encode()).hexdigest()


def _com_impressao(s, ctx, config_hash):
    itens = []
    if s.alvo is not None:
        for aml_id in s.alvo.aml_ids:
            c = ctx.candidatos_por_id.get(aml_id)
            itens.append((aml_id, c.residual if c else 0))
    regra = next((r for r in ctx.regras if r.id == s.regra_id), None) if s.regra_id else None
    imp = impressao(s.linha_id, s.valor, itens, regra.write_date if regra else "", config_hash,
                    proposta=proposta_da_sugestao(s))
    return dataclasses.replace(s, impressao=imp)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

MAX_PASSES_ALOCACAO = 4


def sugerir(linhas, candidatos, regras, padroes, pares, config, linhas_contraparte=(), reservas=()):
    """Suggest one :class:`~.tipos.Sugestao` per line, ordered by line id (V10 contract).

    See :func:`sugerir_detalhado` for the parameters; this wrapper drops the
    list of external lines to recompute.
    """
    return sugerir_detalhado(linhas, candidatos, regras, padroes, pares, config,
                             linhas_contraparte, reservas)[0]


def sugerir_detalhado(linhas, candidatos, regras, padroes, pares, config, linhas_contraparte=(),
                      reservas=()):
    """Suggest one :class:`~.tipos.Sugestao` per line (see module docstring).

    :param linhas: :class:`~.tipos.LinhaExtrato` of ``config.company_id``.
    :param candidatos: :class:`~.tipos.Candidato` (other companies ignored).
    :param regras: :class:`~.tipos.RegraCompilada` (see :func:`.regras.compilar`).
    :param padroes: :class:`~.tipos.PadraoInfo`.
    :param pares: :class:`~.tipos.ParEmpresa`.
    :param config: :class:`~.tipos.ConfigEmpresa`.
    :param linhas_contraparte: pending lines of other journals/companies (L1).
    :param reservas: ``(aml_id, linha_id, chave_k[, consumo])`` of current
        suggestions of lines outside this batch (§3.5, :mod:`.alocacao`).
    :returns: ``(sugestoes, linhas_externas)`` — ``linhas_externas`` are ids of
        lines outside the batch whose reservation was beaten (the service must
        recompute their suggestion).
    """
    linhas = tuple(linhas)
    outras = sorted({l.company_id for l in linhas} - {config.company_id})
    if outras:
        raise ValueError("sugerir: lines of company %s do not belong to config company %s"
                         % (outras, config.company_id))
    ids = [l.id for l in linhas]
    if len(set(ids)) != len(ids):
        raise ValueError("sugerir: duplicated line id")
    ctx = _Contexto(linhas, candidatos, regras, padroes, pares, config, linhas_contraparte)
    excl = {l.id: frozenset() for l in ctx.linhas}
    resultados = {l.id: _avaliar(l, ctx, excl[l.id]) for l in ctx.linhas}
    reavaliadas = set()
    notas = {l.id: [] for l in ctx.linhas}
    reservas = tuple(sorted(tuple(r) for r in reservas))
    estados = {}
    externas_vencidas = ()
    for _passe in range(MAX_PASSES_ALOCACAO + 1):
        arestas = []
        for l in ctx.linhas:
            arestas.extend(_arestas(l, resultados[l.id]))
        aloc = _aloc.alocar(arestas, reservas)
        estados = aloc.estados
        externas_vencidas = aloc.externas_vencidas
        mudou = False
        for lid in sorted(estados):
            est = estados[lid]
            if est.tipo != _aloc.PERDE:
                continue
            linha = ctx.linhas_por_id[lid]
            excl[lid] = excl[lid] | {est.recurso}
            quem = ctx.linhas_por_id.get(est.rival_linha_id)
            nome = ("item %s" % est.recurso[1]) if est.recurso[0] == "aml" else "the other end"
            if quem is not None:
                notas[lid].append("The %s is reserved for the transaction of %s" % (
                    nome, _conf.fmt_data(quem.data)))
            else:
                notas[lid].append("The %s is reserved for another transaction" % nome)
            if lid in reavaliadas or _passe == MAX_PASSES_ALOCACAO:
                resultados[lid] = _Resultado(NENHUMA, camada=t.CAMADA_NADA)
            else:
                reavaliadas.add(lid)
                resultados[lid] = _avaliar(linha, ctx, excl[lid])
            mudou = True
        if not mudou:
            break
    config_hash = hash_config(config)
    saida = []
    for l in ctx.linhas:
        r = resultados[l.id]
        estado = estados.get(l.id)
        notas_l = list(dict.fromkeys(notas[l.id]))
        s = _montar(l, r, estado, config, notas_l)
        saida.append(_com_impressao(s, ctx, config_hash))
    return saida, externas_vencidas

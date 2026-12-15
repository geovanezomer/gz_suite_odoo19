# -*- coding: utf-8 -*-
"""Truth table of the engine band and of the display (decision §3.4).

PURO: nada de Odoo.  **Nenhum número de confiança existe aqui**: a faixa sai
de critérios booleanos, um por linha da tabela, e cada linha tem o seu teste
(``tests/test_motor_confianca.py``).

``faixa_motor = verde`` exige **todos** (:class:`Criterios`):

1. ``camada_verde``: L1 com par achado, L2, L3 com destino pronto/automático,
   L4 com padrão de parceiro válido;
2. ``valor_exato``: valor exato (≤ ``tol_valor``) e sem diferença (V7-a:
   diferença dentro da tolerância lançada no arredondamento conta como exata);
3. ``unica`` (única na camada) e ``nao_disputada`` (após a alocação, §3.5);
4. ``vencimento_ok``: com título, ``|data − vencimento| ≤ janela_verde``;
5. ``moeda_ok`` e ``periodo_ok``;
6. ``sem_contra``: nenhuma evidência ``contra`` (raiz de CNPJ igual com filial
   diferente; parceiro da linha ≠ parceiro do título; valor > 3 × mediana do
   padrão com n ≥ 5).

Falhando qualquer critério com proposta escolhida → ``azul``.  ``laranja`` =
duplicata (L0), ambíguo, disputado, guarda anti-duplicidade, documento
provável faltando, bloqueio de L0 (moeda/período).  ``nenhuma`` = sem proposta.

``exibicao``: ``pronto`` ⇔ verde ∧ ``|valor| ≤ teto_pronto`` ∧ (parceiro
resolvido se ``exigir_parceiro``; isentos: L3 regra sem parceiro e L1 mesma
empresa) ∧ não intercompany ∧ disjuntor desligado.  Verde fora da política →
``confira`` com bloqueio legível.  ``azul`` → ``confira``; ``laranja`` →
``atencao``; ``nenhuma`` → ``sem``.

Textos de interface ficam em inglês na fonte (regra da suíte); o serviço
traduz pelo ``codigo`` + ``dado`` das evidências.
"""
from dataclasses import dataclass

from . import tipos as t

# ---------------------------------------------------------------------------
# Formatting helpers (pure, Brazilian money format: the suite is BRL-only)
# ---------------------------------------------------------------------------


def fmt_valor(centavos):
    """``123456`` -> ``"R$ 1.234,56"`` (sign dropped)."""
    centavos = abs(int(centavos))
    reais, cent = divmod(centavos, 100)
    milhares = "{:,}".format(reais).replace(",", ".")
    return "R$ %s,%02d" % (milhares, cent)


def fmt_data(data):
    return data.strftime("%d/%m") if data else ""


# ---------------------------------------------------------------------------
# Band (faixa_motor)
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Criterios:
    """Inputs of the truth table for one line (all booleans)."""
    tem_proposta: bool = True
    # green requirements (§3.4 rows 1-6)
    camada_verde: bool = False
    valor_exato: bool = True
    unica: bool = True
    nao_disputada: bool = True
    vencimento_ok: bool = True
    moeda_ok: bool = True
    periodo_ok: bool = True
    sem_contra: bool = True
    # orange triggers
    duplicata: bool = False
    ambiguo: bool = False
    disputado: bool = False
    guarda: bool = False
    documento_faltando: bool = False
    bloqueio_l0: bool = False


def criterios_verde(c):
    """Names of the failed green requirements (empty = green)."""
    falhas = []
    if not c.camada_verde:
        falhas.append("camada")
    if not c.valor_exato:
        falhas.append("valor")
    if not c.unica:
        falhas.append("unica")
    if not c.nao_disputada:
        falhas.append("disputa")
    if not c.vencimento_ok:
        falhas.append("vencimento")
    if not c.moeda_ok:
        falhas.append("moeda")
    if not c.periodo_ok:
        falhas.append("periodo")
    if not c.sem_contra:
        falhas.append("contra")
    return falhas


def faixa_motor(c):
    """Engine band for :class:`Criterios` ``c`` (§3.4)."""
    if c.duplicata or c.ambiguo or c.disputado or c.guarda or c.bloqueio_l0:
        return t.FAIXA_LARANJA
    if not c.tem_proposta:
        return t.FAIXA_LARANJA if c.documento_faltando else t.FAIXA_NENHUMA
    if not c.moeda_ok or not c.periodo_ok:
        return t.FAIXA_LARANJA
    if not c.nao_disputada:
        return t.FAIXA_LARANJA
    if criterios_verde(c):
        return t.FAIXA_AZUL
    return t.FAIXA_VERDE


# ---------------------------------------------------------------------------
# Display (exibicao) and policy
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Politica:
    """Display policy inputs for one green proposal (§3.4)."""
    valor: int = 0                      # cents, any sign
    teto_pronto: int = 500000
    exigir_parceiro: bool = True
    parceiro_resolvido: bool = True
    isento_parceiro: bool = False       # L3 rule without partner, L1 same company
    intercompany: bool = False
    disjuntor_ativo: bool = False


BLOQUEIO_TETO = "Above the Ready limit of %s"
BLOQUEIO_INTERCOMPANY = "Involves another company"
BLOQUEIO_PARCEIRO = "Partner not identified"
BLOQUEIO_DISJUNTOR = "Circuit breaker on: green precision below the target"


def bloqueios_politica(p):
    """Readable reasons why a green proposal is not Ready (empty = Ready)."""
    saida = []
    if abs(p.valor) > p.teto_pronto:
        saida.append(BLOQUEIO_TETO % fmt_valor(p.teto_pronto))
    if p.exigir_parceiro and not p.isento_parceiro and not p.parceiro_resolvido:
        saida.append(BLOQUEIO_PARCEIRO)
    if p.intercompany:
        saida.append(BLOQUEIO_INTERCOMPANY)
    if p.disjuntor_ativo:
        saida.append(BLOQUEIO_DISJUNTOR)
    return tuple(saida)


def exibicao(faixa, politica=None):
    """``(exibicao, bloqueios)`` for an engine band (§3.4)."""
    if faixa == t.FAIXA_VERDE:
        bloqueios = bloqueios_politica(politica or Politica())
        return (t.EXIBICAO_CONFIRA if bloqueios else t.EXIBICAO_PRONTO), bloqueios
    if faixa == t.FAIXA_AZUL:
        return t.EXIBICAO_CONFIRA, ()
    if faixa == t.FAIXA_LARANJA:
        return t.EXIBICAO_ATENCAO, ()
    return t.EXIBICAO_SEM, ()


# ---------------------------------------------------------------------------
# Reasons shown to the user
# ---------------------------------------------------------------------------

_PESO_FORCA = {t.FORCA_FORTE: 0, t.FORCA_MEDIA: 1}


def motivos(evidencias, mas=None):
    """Up to 3 ``forte``/``media`` evidence texts + 1 "but" (§3.4).

    Strong evidences come first, keeping their order inside each strength.
    The "but" is ``mas`` when given (e.g. a close alternative), otherwise
    the first ``contra`` evidence.
    """
    positivas = [(i, e) for i, e in enumerate(evidencias)
                 if e.forca in _PESO_FORCA and e.texto]
    positivas.sort(key=lambda par: (_PESO_FORCA[par[1].forca], par[0]))
    saida = [e.texto for _i, e in positivas[:3]]
    if mas is None:
        mas = next((e.texto for e in evidencias if e.forca == t.FORCA_CONTRA and e.texto), None)
    if mas:
        saida.append("But: %s" % mas)
    return tuple(saida)


def forca_identificacao(evidencias):
    """Ranking strength of a proposal (only orders/ties, never shown).

    ``2`` per strong and ``1`` per medium *identification* evidence (who the
    money is from/to).  Amount and due-date evidences do not count: two
    lines with the same identification for the same item must tie and be
    "disputed" (§3.5-4), whatever their dates.
    """
    forca = 0
    for e in evidencias:
        if e.codigo in CODIGOS_IDENTIFICACAO:
            if e.forca == t.FORCA_FORTE:
                forca += 2
            elif e.forca == t.FORCA_MEDIA:
                forca += 1
    return forca


CODIGOS_IDENTIFICACAO = frozenset((
    "cnpj_igual", "parceiro_na_linha", "parceiro_aprendido", "nome_no_texto",
    "numero_doc_no_texto", "regra", "padrao", "par_transferencia", "ordem_vencimento",
))

#: Evidence codes that, as ``contra``, block green (§3.4-6).
CODIGOS_CONTRA_VERDE = frozenset(("raiz_cnpj", "parceiro_na_linha", "historico_valor"))


def tem_contra(evidencias):
    return any(e.forca == t.FORCA_CONTRA and e.codigo in CODIGOS_CONTRA_VERDE for e in evidencias)

# -*- coding: utf-8 -*-
"""Data contracts of the pure reconciliation engine (no Odoo imports).

Convenções
==========

* Imutáveis: ``@dataclass(frozen=True, slots=True)``.  Listas viram tuplas e
  dicionários viram tuplas de pares ordenados pela chave no construtor (o
  objeto continua imutável e comparável); ``to_dict()`` devolve de novo
  listas e dicionários.
* **Dinheiro em centavos inteiros** (``int``, com sinal).  Nada de ``float``
  nem ``Decimal`` dentro do motor; o serviço converte com
  ``currency.round`` e ``round(valor * 100)``.  ``LinhaExtrato.valor``:
  ``+`` entrada, ``-`` saída.  ``Candidato.residual``: o
  ``amount_residual`` do Odoo (recebível ``+``, pagável ``-``), ou seja,
  casa com linhas **do mesmo sinal**.
* Datas são ``datetime.date`` (``datetime`` é recusado); no JSON, ISO
  ``"AAAA-MM-DD"``.
* Sem moeda estrangeira na Fase 1: nenhum campo de ``amount_currency``.  O
  único rastro é ``LinhaExtrato.moeda_estrangeira`` (a L0 bloqueia a linha).
* Sem "rascunho" em ``Candidato.tipo``.
* Os construtores validam tipo e domínio de cada campo (``ValueError``);
  ``from_dict`` recusa chave desconhecida, o que transforma cada classe no
  validador de esquema do corpus.

Formato JSON do corpus dourado (T0.1)
=====================================

Um arquivo ``tests/corpus/**/<id>.json`` contém **um caso** (ou uma lista de
casos) e é lido por :meth:`CasoCorpus.from_dict`::

    {
      "id": "pix_cnpj_titulo_unico",            # único no corpus
      "descricao": "PIX com CNPJ do fornecedor e um título do mesmo valor",
      "config": ConfigEmpresa,                  # obrigatório (inclui "hoje")
      "linhas": [LinhaExtrato, ...],            # linhas a sugerir
      "linhas_contraparte": [LinhaExtrato, ...],# opcional: linhas pendentes de
                                                # outros diários/empresas (L1)
      "candidatos": [Candidato, ...],
      "regras": [RegraCompilada, ...],          # opcional
      "padroes": [PadraoInfo, ...],             # opcional
      "pares": [ParEmpresa, ...],               # opcional
      "esperado": {                             # gabarito por linha
        "<linha_id>": {
          "acao": "casar|lancar|transferir|intercompany|nenhuma",
          "alvo": {"aml_ids": [..], "account_id": 77, "partner_id": 9,
                   "journal_destino_id": 12, "company_destino_id": 2,
                   "linha_par_id": 8820, "linhas_irmas": [..]} | null,
          "faixa_maxima": "verde|azul|laranja|nenhuma",
          "exibicao_maxima": "pronto|confira|atencao|sem"
        }
      },
      "tags": ["d1", "ambiguo"]                 # opcional, livre
    }

Exemplo mínimo de ``LinhaExtrato`` no JSON (valores em centavos)::

    {"id": 1, "company_id": 1, "journal_id": 10, "data": "2026-09-05",
     "valor": -118125, "texto": "PIX ENVIADO 11.222.333/0001-81 TRUXTON"}

Campos derivados (``texto_norm``, ``documentos``, ``tokens``,
``chave_texto``, ``numeros``) **não** vão no JSON: são recalculados por
:mod:`.normalizar` na leitura, para que o corpus não envelheça quando a
normalização melhorar.  ``alvo`` do gabarito compara só as chaves
presentes; ``null`` não confere alvo.  ``faixa_maxima``/``exibicao_maxima``
são tetos: o motor pode entregar menos, nunca mais (:func:`faixa_ate`,
:func:`exibicao_ate`).
"""
import datetime
from dataclasses import MISSING, dataclass, field, fields

from . import VERSAO_MOTOR
from . import normalizar as _norm

# ---------------------------------------------------------------------------
# Vocabulary (fixed lists; tests pin them)
# ---------------------------------------------------------------------------

FAIXA_VERDE = "verde"
FAIXA_AZUL = "azul"
FAIXA_LARANJA = "laranja"
FAIXA_NENHUMA = "nenhuma"
#: Engine band, weakest first.
FAIXAS = (FAIXA_NENHUMA, FAIXA_LARANJA, FAIXA_AZUL, FAIXA_VERDE)

EXIBICAO_PRONTO = "pronto"
EXIBICAO_CONFIRA = "confira"
EXIBICAO_ATENCAO = "atencao"
EXIBICAO_SEM = "sem"
#: What the user sees, weakest first.
EXIBICOES = (EXIBICAO_SEM, EXIBICAO_ATENCAO, EXIBICAO_CONFIRA, EXIBICAO_PRONTO)

ACAO_CASAR = "casar"
ACAO_LANCAR = "lancar"
ACAO_TRANSFERIR = "transferir"
ACAO_INTERCOMPANY = "intercompany"
ACAO_NENHUMA = "nenhuma"
ACOES = (ACAO_CASAR, ACAO_LANCAR, ACAO_TRANSFERIR, ACAO_INTERCOMPANY, ACAO_NENHUMA)

CAMADA_L0 = "L0_prefiltro"
CAMADA_L1 = "L1_transferencia"
CAMADA_L2 = "L2_documento"
CAMADA_L3 = "L3_regra"
CAMADA_L4 = "L4_parceiro"
CAMADA_L5 = "L5_combinacao"
CAMADA_L6 = "L6_diferenca"
CAMADA_L7 = "L7_padrao"
CAMADA_L8 = "L8_valor"
CAMADA_NADA = "nada"
#: Layers in evaluation order; ``nada`` = no layer produced a proposal.
CAMADAS = (CAMADA_L0, CAMADA_L1, CAMADA_L2, CAMADA_L3, CAMADA_L4,
           CAMADA_L5, CAMADA_L6, CAMADA_L7, CAMADA_L8, CAMADA_NADA)

FORCA_FORTE = "forte"
FORCA_MEDIA = "media"
FORCA_FRACA = "fraca"
FORCA_CONTRA = "contra"
FORCAS = (FORCA_FORTE, FORCA_MEDIA, FORCA_FRACA, FORCA_CONTRA)

#: Evidence codes (decision §3.4, closed list).
EVIDENCIAS = (
    "valor_exato", "valor_diferenca", "cnpj_igual", "raiz_cnpj",
    "parceiro_na_linha", "parceiro_aprendido", "nome_no_texto",
    "numero_doc_no_texto", "vencimento_proximo", "vencimento_distante",
    "unico", "disputado", "regra", "padrao", "par_transferencia",
    "aguardando_par", "ordem_vencimento", "historico_valor",
    "possivel_duplicata", "documento_faltando",
)

ORIGENS = ("motor", "regra", "padrao", "manual")
TIPOS_CANDIDATO = ("titulo", "pagamento", "transito")
SENTIDOS = ("entrada", "saida")
SENTIDOS_REGRA = ("entrada", "saida", "ambos")
MODOS_DIFERENCA = ("baixar", "parcial", "adiantamento")
#: Difference accounts configured per company (``res.company.gzc_conta_*``).
CONTAS_DIFERENCA = ("tarifa", "juros_pagos", "juros_recebidos",
                    "desconto_concedido", "desconto_obtido", "arredondamento")
TRIGGERS = ("manual", "auto_reconcile")
DESTINOS_REGRA = ("sugerir", "pronto")
MATCH_AMOUNT = ("lower", "greater", "between")
MATCH_LABEL = ("contains", "not_contains", "match_regex")
AMOUNT_TYPES = ("fixed", "percentage", "percentage_st_line", "regex")
TIPOS_PADRAO = ("classificacao", "parceiro")
TIPOS_CHAVE = _norm.TIPOS_CHAVE
ESTADOS_PADRAO = ("ativo", "revogado")

MAX_ALTERNATIVAS = 4
MAX_MOTIVOS = 4  # até 3 "porquês" + 1 "mas"


def faixa_ate(faixa, maxima):
    """True if ``faixa`` is not stronger than ``maxima``."""
    return FAIXAS.index(faixa) <= FAIXAS.index(maxima)


def exibicao_ate(exibicao, maxima):
    """True if ``exibicao`` is not stronger than ``maxima``."""
    return EXIBICOES.index(exibicao) <= EXIBICOES.index(maxima)


def ordem_camada(camada):
    """Position of a layer (0 = L0 ... 9 = nada); used to rank proposals."""
    return CAMADAS.index(camada)


# ---------------------------------------------------------------------------
# Field descriptors and generic (de)serialization
# ---------------------------------------------------------------------------
# kinds: int, centavos, str, bool, float, date, escolha, obj, objs, ints,
# strs, pares, derivado.  ``opc=True`` also accepts None.

def _campo(kind, default=MISSING, opc=False, **meta):
    meta.update(kind=kind, opc=opc)
    if default is MISSING:
        return field(metadata=meta)
    return field(default=default, metadata=meta)


def _derivado():
    return field(init=False, repr=False, metadata={"kind": "derivado"})


def _classe(nome):
    return globals()[nome]


def _erro(cls, nome, msg):
    return ValueError("%s.%s: %s" % (cls, nome, msg))


def _eh_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _coagir(f, v):
    """Lists -> tuples, dict -> sorted pairs (constructor convenience)."""
    kind = f.metadata["kind"]
    if kind in ("objs", "ints", "strs") and isinstance(v, list):
        return tuple(v)
    if kind == "pares":
        if isinstance(v, dict):
            v = v.items()
        if isinstance(v, (list, tuple)) or hasattr(v, "__iter__") and not isinstance(v, str):
            return tuple(sorted((tuple(p) for p in v), key=lambda p: p[0]))
    return v


def _checar(cls, f, v):
    m = f.metadata
    kind = m["kind"]
    if v is None:
        if m["opc"]:
            return
        raise _erro(cls, f.name, "required, got None")
    if kind in ("int", "centavos"):
        if not _eh_int(v):
            raise _erro(cls, f.name, "expected int%s, got %r" % (
                " (cents)" if kind == "centavos" else "", v))
    elif kind == "str":
        if not isinstance(v, str):
            raise _erro(cls, f.name, "expected str, got %r" % (v,))
    elif kind == "bool":
        if not isinstance(v, bool):
            raise _erro(cls, f.name, "expected bool, got %r" % (v,))
    elif kind == "float":
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            raise _erro(cls, f.name, "expected number, got %r" % (v,))
    elif kind == "date":
        if not isinstance(v, datetime.date) or isinstance(v, datetime.datetime):
            raise _erro(cls, f.name, "expected datetime.date, got %r" % (v,))
    elif kind == "escolha":
        if v not in m["valores"]:
            raise _erro(cls, f.name, "%r not in %s" % (v, m["valores"]))
    elif kind == "obj":
        if not isinstance(v, _classe(m["classe"])):
            raise _erro(cls, f.name, "expected %s, got %r" % (m["classe"], v))
    elif kind == "objs":
        if not isinstance(v, tuple) or not all(isinstance(x, _classe(m["classe"])) for x in v):
            raise _erro(cls, f.name, "expected tuple of %s" % m["classe"])
    elif kind == "ints":
        if not isinstance(v, tuple) or not all(_eh_int(x) for x in v):
            raise _erro(cls, f.name, "expected tuple of int, got %r" % (v,))
    elif kind == "strs":
        if not isinstance(v, tuple) or not all(isinstance(x, str) for x in v):
            raise _erro(cls, f.name, "expected tuple of str, got %r" % (v,))
    elif kind == "pares":
        if not isinstance(v, tuple) or not all(isinstance(p, tuple) and len(p) == 2 for p in v):
            raise _erro(cls, f.name, "expected mapping")
        chaves = m.get("chaves")
        tipo_chave = m.get("tipo_chave", "str")
        for k, _val in v:
            if tipo_chave == "int" and not _eh_int(k):
                raise _erro(cls, f.name, "key %r must be int" % (k,))
            if tipo_chave == "str" and not isinstance(k, str):
                raise _erro(cls, f.name, "key %r must be str" % (k,))
            if chaves and k not in chaves:
                raise _erro(cls, f.name, "key %r not in %s" % (k, chaves))
            if m.get("valor_int") and not _eh_int(_val):
                raise _erro(cls, f.name, "value of %r must be int" % (k,))


def _para_json(f, v):
    kind = f.metadata["kind"]
    if v is None:
        return None
    if kind == "date":
        return v.isoformat()
    if kind == "obj":
        return v.to_dict()
    if kind == "objs":
        return [x.to_dict() for x in v]
    if kind in ("ints", "strs"):
        return list(v)
    if kind == "pares":
        return {str(k): val for k, val in v}
    return v


def _de_json(cls, f, v):
    m = f.metadata
    kind = m["kind"]
    if v is None:
        return None
    try:
        if kind == "date":
            if not isinstance(v, str):
                raise ValueError("expected ISO date string")
            return datetime.date.fromisoformat(v)
        if kind == "obj":
            return _classe(m["classe"]).from_dict(v)
        if kind == "objs":
            return tuple(_classe(m["classe"]).from_dict(x) for x in v)
        if kind in ("ints", "strs"):
            return tuple(v)
        if kind == "pares":
            if not isinstance(v, dict):
                raise ValueError("expected object")
            conv = int if m.get("tipo_chave") == "int" else str
            return tuple(sorted(((conv(k), val) for k, val in v.items()), key=lambda p: p[0]))
    except (TypeError, ValueError) as exc:
        raise _erro(cls, f.name, str(exc)) from None
    return v


class _Tipo:
    """Base: validation, ``to_dict()`` and ``from_dict()`` for every contract."""
    __slots__ = ()

    def __post_init__(self):
        nome = type(self).__name__
        for f in fields(self):
            if f.metadata.get("kind") == "derivado":
                continue
            valor = _coagir(f, getattr(self, f.name))
            object.__setattr__(self, f.name, valor)
            _checar(nome, f, valor)

    def to_dict(self):
        """JSON-serializable dict (derived fields omitted)."""
        return {f.name: _para_json(f, getattr(self, f.name))
                for f in fields(self) if f.metadata.get("kind") != "derivado"}

    @classmethod
    def from_dict(cls, dados):
        """Build from ``to_dict()`` output; unknown keys raise ``ValueError``."""
        if isinstance(dados, cls):
            return dados
        if not isinstance(dados, dict):
            raise ValueError("%s: expected object, got %r" % (cls.__name__, type(dados).__name__))
        aceitos = {f.name: f for f in fields(cls) if f.init}
        desconhecidos = sorted(set(dados) - set(aceitos))
        if desconhecidos:
            raise ValueError("%s: unknown field(s) %s" % (cls.__name__, ", ".join(desconhecidos)))
        faltando = sorted(n for n, f in aceitos.items()
                          if f.default is MISSING and f.default_factory is MISSING and n not in dados)
        if faltando:
            raise ValueError("%s: missing field(s) %s" % (cls.__name__, ", ".join(faltando)))
        return cls(**{n: _de_json(cls.__name__, aceitos[n], v) for n, v in dados.items()})


def _escolha(valores, default=MISSING, opc=False):
    return _campo("escolha", default, opc=opc, valores=tuple(valores))


# ---------------------------------------------------------------------------
# Contracts
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class LinhaExtrato(_Tipo):
    """A bank statement line as the engine sees it.

    ``texto`` = ``payment_ref``; ``texto_bruto`` = ``transaction_details``
    values + ``narration`` (see :func:`.normalizar.juntar_textos`).  The
    derived fields are computed from both on construction.
    """
    id: int = _campo("int")
    company_id: int = _campo("int")
    journal_id: int = _campo("int")
    data: datetime.date = _campo("date")
    valor: int = _campo("centavos")                         # + entrada, - saída
    texto: str = _campo("str", "")
    texto_bruto: str = _campo("str", "")
    partner_id: int = _campo("int", None, opc=True)         # parceiro já na linha
    fitid: str = _campo("str", None, opc=True)
    moeda_estrangeira: bool = _campo("bool", False)         # L0 bloqueia
    conciliada: bool = _campo("bool", False)                # L0 pula
    adiada_ate: datetime.date = _campo("date", None, opc=True)
    periodo_bloqueado: bool = _campo("bool", False)         # lock date (serviço calcula)
    possivel_duplicata: bool = _campo("bool", False)        # gzc_possivel_duplicata
    duplicata_de: datetime.date = _campo("date", None, opc=True)
    linha_par_id: int = _campo("int", None, opc=True)       # gzc_linha_par_id
    # derived (not in JSON)
    texto_norm: str = _derivado()
    documentos: tuple = _derivado()
    tokens: tuple = _derivado()
    chave_texto: str = _derivado()
    numeros: tuple = _derivado()

    def __post_init__(self):
        _Tipo.__post_init__(self)
        if self.valor == 0:
            raise _erro("LinhaExtrato", "valor", "a statement line cannot be zero")
        analise = _norm.analisar(self.texto, self.texto_bruto)
        for nome in analise._fields:
            object.__setattr__(self, nome, getattr(analise, nome))

    @property
    def sentido(self):
        return "entrada" if self.valor > 0 else "saida"


@dataclass(frozen=True, slots=True)
class Candidato(_Tipo):
    """An open journal item that may settle a statement line.

    ``residual`` is Odoo's ``amount_residual`` in cents (receivable ``+``,
    payable ``-``): it can settle lines of the **same sign**.
    """
    aml_id: int = _campo("int")
    move_id: int = _campo("int")
    company_id: int = _campo("int")
    account_id: int = _campo("int")
    tipo: str = _escolha(TIPOS_CANDIDATO)
    residual: int = _campo("centavos")
    data: datetime.date = _campo("date")
    vencimento: datetime.date = _campo("date", None, opc=True)
    account_type: str = _campo("str", "")
    partner_id: int = _campo("int", None, opc=True)
    partner_nome: str = _campo("str", "")
    partner_vat: str = _campo("str", None, opc=True)        # só [0-9A-Z]
    nome_move: str = _campo("str", "")
    ref: str = _campo("str", "")

    def __post_init__(self):
        _Tipo.__post_init__(self)
        if self.partner_vat is not None:
            object.__setattr__(self, "partner_vat", _norm.limpar_documento(self.partner_vat) or None)

    @property
    def partner_raiz(self):
        return _norm.raiz_cnpj(self.partner_vat) if self.partner_vat else None

    @property
    def partner_filial(self):
        return _norm.filial_cnpj(self.partner_vat) if self.partner_vat else None


@dataclass(frozen=True, slots=True)
class Evidencia(_Tipo):
    """One reason for (or against) a proposal; ``texto`` is UI-ready."""
    codigo: str = _escolha(EVIDENCIAS)
    forca: str = _escolha(FORCAS)
    texto: str = _campo("str", "")
    dado: tuple = _campo("pares", ())


@dataclass(frozen=True, slots=True)
class Rateio(_Tipo):
    """One counterpart line of a ``lancar`` (or of a rule)."""
    account_id: int = _campo("int")
    valor: int = _campo("centavos")
    partner_id: int = _campo("int", None, opc=True)
    product_id: int = _campo("int", None, opc=True)
    analytic: tuple = _campo("pares", ())                   # {"<analytic_id>": pct}
    rotulo: str = _campo("str", "")


@dataclass(frozen=True, slots=True)
class Alvo(_Tipo):
    """What a proposal settles against."""
    aml_ids: tuple = _campo("ints", ())                     # casar 1:1 / 1:N
    valores: tuple = _campo("pares", (), tipo_chave="int", valor_int=True)  # aml_id -> centavos usados (parcial)
    linhas_irmas: tuple = _campo("ints", ())                # N:1
    rateio: tuple = _campo("objs", (), classe="Rateio")     # lancar
    partner_id: int = _campo("int", None, opc=True)
    journal_destino_id: int = _campo("int", None, opc=True)  # transferir
    company_destino_id: int = _campo("int", None, opc=True)  # intercompany
    linha_par_id: int = _campo("int", None, opc=True)        # outra ponta já importada


@dataclass(frozen=True, slots=True)
class Diferenca(_Tipo):
    """Gap between the line and what it settles: ``valor = |A| - R`` (decision §3.6)."""
    valor: int = _campo("centavos")
    modo: str = _escolha(MODOS_DIFERENCA)
    natureza: str = _escolha(CONTAS_DIFERENCA, None, opc=True)
    account_id: int = _campo("int", None, opc=True)
    material: bool = _campo("bool", False)


@dataclass(frozen=True, slots=True)
class Sugestao(_Tipo):
    """Engine output for one statement line (stored in ``gzc.sugestao.dados``)."""
    linha_id: int = _campo("int")
    acao: str = _escolha(ACOES)
    faixa: str = _escolha(FAIXAS)
    exibicao: str = _escolha(EXIBICOES)
    camada: str = _escolha(CAMADAS)
    alvo: object = _campo("obj", None, opc=True, classe="Alvo")
    valor: int = _campo("centavos", 0)
    diferenca: object = _campo("obj", None, opc=True, classe="Diferenca")
    motivos: tuple = _campo("strs", ())
    evidencias: tuple = _campo("objs", (), classe="Evidencia")
    alternativas: tuple = _campo("objs", (), classe="Sugestao")
    bloqueios: tuple = _campo("strs", ())
    origem: str = _escolha(ORIGENS, "motor")
    regra_id: int = _campo("int", None, opc=True)
    padrao_id: int = _campo("int", None, opc=True)
    versao_motor: str = _campo("str", VERSAO_MOTOR)
    impressao: str = _campo("str", "")

    def __post_init__(self):
        _Tipo.__post_init__(self)
        if len(self.alternativas) > MAX_ALTERNATIVAS:
            raise _erro("Sugestao", "alternativas", "at most %d" % MAX_ALTERNATIVAS)
        if any(a.alternativas for a in self.alternativas):
            raise _erro("Sugestao", "alternativas", "an alternative cannot have alternatives")
        if len(self.motivos) > MAX_MOTIVOS:
            raise _erro("Sugestao", "motivos", "at most %d" % MAX_MOTIVOS)

    @property
    def pronto(self):
        return self.exibicao == EXIBICAO_PRONTO


@dataclass(frozen=True, slots=True)
class ConfigEmpresa(_Tipo):
    """The single source of tolerances for one company (``res.company.gzc_*``).

    Money in cents; ``dif_pct_bp`` in basis points (0,5 % = 50).  The last
    block is company context computed by the service (own documents,
    habitual categories, payment history).
    """
    company_id: int = _campo("int")
    hoje: datetime.date = _campo("date")
    tol_valor: int = _campo("centavos", 0)
    dif_abs: int = _campo("centavos", 100)
    dif_pct_bp: int = _campo("int", 50)
    janela_antes: int = _campo("int", 90)
    janela_depois: int = _campo("int", 30)
    janela_verde: int = _campo("int", 10)
    teto_pronto: int = _campo("centavos", 500000)
    exigir_parceiro: bool = _campo("bool", True)
    disjuntor_ativo: bool = _campo("bool", False)
    contas_diferenca: tuple = _campo("pares", (), chaves=CONTAS_DIFERENCA, valor_int=True)
    conta_transferencia_id: int = _campo("int", None, opc=True)
    transferencia_janela_dias: int = _campo("int", 2)
    comb_max_candidatos: int = _campo("int", 20)
    comb_max_itens: int = _campo("int", 6)
    comb_orcamento: int = _campo("int", 20000)
    n1_max_linhas: int = _campo("int", 4)
    n1_janela_dias: int = _campo("int", 30)
    diferenca_fator_max_pct: int = _campo("int", 120)       # L6: |valor| <= |residual| * 1,2
    padrao_min_pos: int = _campo("int", 3)
    padrao_pred_classificacao: float = _campo("float", 0.8)
    padrao_dias_sem_negativo: int = _campo("int", 60)
    parceiro_min_pos: int = _campo("int", 3)
    mediana_fator: int = _campo("int", 3)
    mediana_min_n: int = _campo("int", 5)
    documentos_empresa: tuple = _campo("strs", ())          # CNPJs próprios (ignorados na chave)
    categorias_entrada: tuple = _campo("ints", ())          # contas habituais (≤3)
    categorias_saida: tuple = _campo("ints", ())
    documentos_com_historico: tuple = _campo("strs", ())    # "documento faltando"
    parceiros_com_historico: tuple = _campo("ints", ())

    def conta_diferenca(self, natureza):
        return dict(self.contas_diferenca).get(natureza)


@dataclass(frozen=True, slots=True)
class RegraLinha(_Tipo):
    """One ``account.reconcile.model.line``; ``amount_string`` keeps Odoo's semantics."""
    account_id: int = _campo("int")
    amount_type: str = _escolha(AMOUNT_TYPES, "percentage")
    amount_string: str = _campo("str", "100")
    partner_id: int = _campo("int", None, opc=True)
    product_id: int = _campo("int", None, opc=True)
    analytic: tuple = _campo("pares", ())
    rotulo: str = _campo("str", "")


@dataclass(frozen=True, slots=True)
class RegraCompilada(_Tipo):
    """An ``account.reconcile.model`` flattened for the engine (amounts in cents)."""
    id: int = _campo("int")
    company_id: int = _campo("int")
    nome: str = _campo("str", "")
    sequence: int = _campo("int", 10)
    trigger: str = _escolha(TRIGGERS, "manual")
    destino: str = _escolha(DESTINOS_REGRA, "sugerir")
    sentido: str = _escolha(SENTIDOS_REGRA, "ambos")
    journal_ids: tuple = _campo("ints", ())                 # vazio = todos
    match_amount: str = _escolha(MATCH_AMOUNT, None, opc=True)
    match_amount_min: int = _campo("centavos", 0)
    match_amount_max: int = _campo("centavos", 0)
    match_label: str = _escolha(MATCH_LABEL, None, opc=True)
    match_label_param: str = _campo("str", "")
    partner_ids: tuple = _campo("ints", ())
    documento: str = _campo("str", None, opc=True)
    mapped_partner_id: int = _campo("int", None, opc=True)
    usa_imposto: bool = _campo("bool", False)
    write_date: str = _campo("str", "")
    linhas: tuple = _campo("objs", (), classe="RegraLinha")
    # Audit N-1 (V29): approved by a Manager. A partner-mapping rule that is not approved
    # never lets the engine reach green (blue ceiling). Default True: rules of the corpus and
    # of callers that do not send it keep their behaviour.
    aprovada: bool = _campo("bool", True)


@dataclass(frozen=True, slots=True)
class PadraoInfo(_Tipo):
    """A learned pattern (``gzc.padrao``) with its materialized statistics."""
    id: int = _campo("int")
    company_id: int = _campo("int")
    sentido: str = _escolha(SENTIDOS)
    tipo: str = _escolha(TIPOS_PADRAO)
    tipo_chave: str = _escolha(TIPOS_CHAVE)
    chave: str = _campo("str")
    destino_account_id: int = _campo("int", None, opc=True)
    destino_partner_id: int = _campo("int", None, opc=True)
    destino_product_id: int = _campo("int", None, opc=True)
    estado: str = _escolha(ESTADOS_PADRAO, "ativo")
    n_pos: int = _campo("int", 0)
    n_neg: int = _campo("int", 0)
    predominancia: float = _campo("float", 0.0)
    ultimo_negativo_em: datetime.date = _campo("date", None, opc=True)
    mediana_valor: int = _campo("centavos", None, opc=True)
    ultima_vez: datetime.date = _campo("date", None, opc=True)


@dataclass(frozen=True, slots=True)
class ParEmpresa(_Tipo):
    """Intercompany pair ``company_id -> company_par_id`` (``gzc.par.empresa``)."""
    company_id: int = _campo("int")
    company_par_id: int = _campo("int")
    account_id: int = _campo("int")                         # mútuo em company_id
    partner_id: int = _campo("int", None, opc=True)
    documento: str = _campo("str", "")                      # CNPJ da empresa do par
    ativo: bool = _campo("bool", True)

    def __post_init__(self):
        _Tipo.__post_init__(self)
        object.__setattr__(self, "documento", _norm.limpar_documento(self.documento))

    @property
    def raiz(self):
        return _norm.raiz_cnpj(self.documento)


# ---------------------------------------------------------------------------
# Golden corpus
# ---------------------------------------------------------------------------

@dataclass(frozen=True, slots=True)
class AlvoEsperado(_Tipo):
    """Expected target; only the keys present in the JSON are compared."""
    aml_ids: tuple = _campo("ints", None, opc=True)
    account_id: int = _campo("int", None, opc=True)
    partner_id: int = _campo("int", None, opc=True)
    journal_destino_id: int = _campo("int", None, opc=True)
    company_destino_id: int = _campo("int", None, opc=True)
    linha_par_id: int = _campo("int", None, opc=True)
    linhas_irmas: tuple = _campo("ints", None, opc=True)

    def confere(self, alvo):
        """True if ``alvo`` (:class:`Alvo` or None) satisfies every set key."""
        if alvo is None:
            return all(getattr(self, f.name) is None for f in fields(self))
        if self.aml_ids is not None and tuple(sorted(alvo.aml_ids)) != tuple(sorted(self.aml_ids)):
            return False
        if self.linhas_irmas is not None and tuple(sorted(alvo.linhas_irmas)) != tuple(sorted(self.linhas_irmas)):
            return False
        if self.account_id is not None and self.account_id not in {r.account_id for r in alvo.rateio}:
            return False
        if self.partner_id is not None and self.partner_id != alvo.partner_id and \
                self.partner_id not in {r.partner_id for r in alvo.rateio}:
            return False
        for nome in ("journal_destino_id", "company_destino_id", "linha_par_id"):
            if getattr(self, nome) is not None and getattr(self, nome) != getattr(alvo, nome):
                return False
        return True


@dataclass(frozen=True, slots=True)
class Esperado(_Tipo):
    """Gold label for one line: action, target and the bands it may not exceed."""
    acao: str = _escolha(ACOES)
    faixa_maxima: str = _escolha(FAIXAS)
    exibicao_maxima: str = _escolha(EXIBICOES)
    alvo: object = _campo("obj", None, opc=True, classe="AlvoEsperado")

    def confere(self, sugestao):
        """``(ok, motivo)`` for a :class:`Sugestao` against this label."""
        if sugestao.acao != self.acao:
            return False, "acao %s != %s" % (sugestao.acao, self.acao)
        if not faixa_ate(sugestao.faixa, self.faixa_maxima):
            return False, "faixa %s > %s" % (sugestao.faixa, self.faixa_maxima)
        if not exibicao_ate(sugestao.exibicao, self.exibicao_maxima):
            return False, "exibicao %s > %s" % (sugestao.exibicao, self.exibicao_maxima)
        if self.alvo is not None and not self.alvo.confere(sugestao.alvo):
            return False, "alvo diferente"
        return True, ""


@dataclass(frozen=True, slots=True)
class CasoCorpus(_Tipo):
    """One golden-corpus case (format documented in this module's docstring)."""
    id: str = _campo("str")
    config: object = _campo("obj", classe="ConfigEmpresa")
    linhas: tuple = _campo("objs", classe="LinhaExtrato")
    esperado: tuple = _campo("pares", (), tipo_chave="int")  # linha_id -> Esperado
    descricao: str = _campo("str", "")
    linhas_contraparte: tuple = _campo("objs", (), classe="LinhaExtrato")
    candidatos: tuple = _campo("objs", (), classe="Candidato")
    regras: tuple = _campo("objs", (), classe="RegraCompilada")
    padroes: tuple = _campo("objs", (), classe="PadraoInfo")
    pares: tuple = _campo("objs", (), classe="ParEmpresa")
    tags: tuple = _campo("strs", ())

    def __post_init__(self):
        itens = self.esperado.items() if isinstance(self.esperado, dict) else self.esperado
        try:
            object.__setattr__(self, "esperado", tuple(sorted(
                ((int(k), Esperado.from_dict(v)) for k, v in itens), key=lambda p: p[0])))
        except (TypeError, ValueError) as exc:
            raise _erro("CasoCorpus", "esperado", str(exc)) from None
        _Tipo.__post_init__(self)
        if not all(isinstance(v, Esperado) for _k, v in self.esperado):
            raise _erro("CasoCorpus", "esperado", "values must be Esperado")
        ids = [linha.id for linha in self.linhas]
        if len(set(ids)) != len(ids):
            raise _erro("CasoCorpus", "linhas", "duplicated line id")
        sem_linha = sorted(set(dict(self.esperado)) - set(ids))
        if sem_linha:
            raise _erro("CasoCorpus", "esperado", "unknown line id(s) %s" % sem_linha)
        amls = [c.aml_id for c in self.candidatos]
        if len(set(amls)) != len(amls):
            raise _erro("CasoCorpus", "candidatos", "duplicated aml_id")

    def to_dict(self):
        dados = _Tipo.to_dict(self)
        dados["esperado"] = {str(k): v.to_dict() for k, v in self.esperado}
        return dados

    def esperado_de(self, linha_id):
        return dict(self.esperado).get(linha_id)

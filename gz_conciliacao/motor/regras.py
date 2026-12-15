# -*- coding: utf-8 -*-
"""Explicit rules (``account.reconcile.model``) for the pure engine (§3.3 L3).

PURO: nada de Odoo.

* :func:`compilar` converte o ``dict`` lido pelo serviço (nomes de campo do
  Odoo, valores monetários em unidades da moeda) numa
  :class:`~.tipos.RegraCompilada` (centavos).  Aceita também um ``dict`` já no
  formato da própria ``RegraCompilada``.
* :func:`casa` avalia os critérios na ordem barata→cara: diário, sentido,
  valor, parceiro, documento, rótulo.  O rótulo é avaliado sobre a
  **concatenação** de ``payment_ref`` + detalhes + nota (§3.1).
  ``contains``/``not_contains`` sem diferença de caixa nem de acento (e também
  sobre a forma normalizada, para que "SET/26" e "SET 26" se equivalham);
  ``match_regex`` com ``re.IGNORECASE`` sobre o texto bruto, padrão de no
  máximo :data:`MAX_REGEX` caracteres (acima disso, ou inválido, a regra é
  ignorada — o "timeout por tamanho" da decisão).
* :func:`rateio` reparte o valor da linha pelas ``line_ids`` em ordem
  (semântica de ``amount_type`` convertida aqui, V3):

  - ``fixed``: valor fixo (``amount_string`` em unidades da moeda; negativo
    ou maior que o saldo → a regra não se aplica);
  - ``percentage``: % do **saldo restante**;
  - ``percentage_st_line``: % do valor da linha;
  - ``regex``: valor extraído do rótulo (1 grupo: "1.234,56", "1234.56" ou
    "3358,07"; 2 grupos: parte inteira e centavos);
  - **o resto vai para a última linha** (§3.3).

  Devolve ``None`` quando o rateio não fecha (regex sem valor, parte maior
  que o saldo, conta faltando): a regra não se aplica e o motor passa à
  próxima.

``Rateio.valor`` tem o **sinal da linha do extrato** (a parte do valor do banco
destinada à conta); o kernel grava ``balance = −valor``.
"""
import re

from . import normalizar as _norm
from . import tipos as t

MAX_REGEX = 500

_cache_regex = {}


def _regex(padrao):
    """Compiled case-insensitive regex, or ``None`` if invalid / too long."""
    if not padrao or len(padrao) > MAX_REGEX:
        return None
    if padrao not in _cache_regex:
        try:
            _cache_regex[padrao] = re.compile(padrao, re.IGNORECASE)
        except re.error:
            _cache_regex[padrao] = None
    return _cache_regex[padrao]


def regex_valida(padrao):
    return _regex(padrao) is not None


# ---------------------------------------------------------------------------
# Compilation (service dict -> RegraCompilada)
# ---------------------------------------------------------------------------

def _centavos(valor):
    if valor in (None, False, ""):
        return 0
    if isinstance(valor, int) and not isinstance(valor, bool):
        return valor * 100
    return int(round(float(valor) * 100))


def _id(valor):
    """Many2one as id, ``(id, name)`` or ``False`` -> ``int`` or ``None``."""
    if valor in (None, False):
        return None
    if isinstance(valor, (list, tuple)):
        return int(valor[0]) if valor else None
    return int(valor)


def _ids(valor):
    if not valor:
        return ()
    return tuple(sorted(int(v[0] if isinstance(v, (list, tuple)) else v) for v in valor))


def _analytic(valor):
    if not valor:
        return ()
    return tuple(sorted((str(k), v) for k, v in dict(valor).items()))


def compilar_linha(dados):
    """``account.reconcile.model.line`` values -> :class:`~.tipos.RegraLinha`."""
    if isinstance(dados, t.RegraLinha):
        return dados
    if "rotulo" in dados or "analytic" in dados:
        return t.RegraLinha.from_dict(dados)
    return t.RegraLinha(
        account_id=_id(dados.get("account_id")),
        amount_type=dados.get("amount_type") or "percentage",
        amount_string=str(dados.get("amount_string") or "100"),
        partner_id=_id(dados.get("partner_id")),
        product_id=_id(dados.get("product_id")),
        analytic=_analytic(dados.get("analytic_distribution")),
        rotulo=dados.get("label") or "",
    )


def compilar(dados):
    """``account.reconcile.model`` values (as read by the service) -> RegraCompilada.

    Expected keys (Odoo names): ``id``, ``company_id``, ``name``, ``sequence``,
    ``trigger``, ``gzc_destino``, ``gzc_sentido``, ``match_journal_ids``,
    ``match_amount``, ``match_amount_min``/``max`` (currency units),
    ``match_label``, ``match_label_param``, ``match_partner_ids``,
    ``gzc_documento``, ``mapped_partner_id``, ``gzc_usa_imposto``,
    ``write_date``, ``line_ids`` (list of line dicts) and, optionally,
    ``gzc_aprovada_por_id`` (absent = approved).
    """
    if isinstance(dados, t.RegraCompilada):
        return dados
    if "destino" in dados or "linhas" in dados or "sentido" in dados:
        return t.RegraCompilada.from_dict(dados)
    write_date = dados.get("write_date") or ""
    linhas = tuple(compilar_linha(linha) for linha in dados.get("line_ids") or ()
                   if _id(linha.get("account_id")) is not None)
    documento = _norm.limpar_documento(dados.get("gzc_documento") or "") or None
    return t.RegraCompilada(
        id=int(dados["id"]),
        company_id=_id(dados.get("company_id")),
        nome=dados.get("name") or "",
        sequence=int(dados.get("sequence") or 0),
        trigger=dados.get("trigger") or "manual",
        destino=dados.get("gzc_destino") or "sugerir",
        sentido=dados.get("gzc_sentido") or "ambos",
        journal_ids=_ids(dados.get("match_journal_ids")),
        match_amount=dados.get("match_amount") or None,
        match_amount_min=_centavos(dados.get("match_amount_min")),
        match_amount_max=_centavos(dados.get("match_amount_max")),
        match_label=dados.get("match_label") or None,
        match_label_param=dados.get("match_label_param") or "",
        partner_ids=_ids(dados.get("match_partner_ids")),
        documento=documento,
        mapped_partner_id=_id(dados.get("mapped_partner_id")),
        usa_imposto=bool(dados.get("gzc_usa_imposto")),
        write_date=str(write_date),
        linhas=linhas,
        aprovada=bool(dados["gzc_aprovada_por_id"]) if "gzc_aprovada_por_id" in dados else True,
    )


def ordenar(regras, company_id=None):
    """Active rules of the company usable in Phase 1, by ``(sequence, id)``.

    Rules with taxes (``usa_imposto``) are dropped (Phase 2).
    """
    return sorted((r for r in regras
                   if not r.usa_imposto and (company_id is None or r.company_id == company_id)),
                  key=lambda r: (r.sequence, r.id))


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------

def _texto_completo(linha):
    return _norm.juntar_textos(linha.texto, linha.texto_bruto)


def casa_rotulo(regra, linha):
    if not regra.match_label:
        return True
    param = regra.match_label_param or ""
    bruto = _texto_completo(linha)
    if regra.match_label == "match_regex":
        rx = _regex(param)
        return bool(rx and rx.search(bruto))
    contido = False
    if param:
        alvo_bruto = _norm.sem_acento(param)
        alvo_norm = _norm.normalizar(param)
        contido = (alvo_bruto in _norm.sem_acento(bruto)
                   or (bool(alvo_norm) and alvo_norm in linha.texto_norm))
    if regra.match_label == "contains":
        return contido
    return not contido  # not_contains


def casa_valor(regra, linha):
    if not regra.match_amount:
        return True
    valor = abs(linha.valor)
    if regra.match_amount == "lower":
        return valor <= regra.match_amount_max
    if regra.match_amount == "greater":
        return valor >= regra.match_amount_min
    return regra.match_amount_min <= valor <= regra.match_amount_max


def casa(regra, linha, partner_id=None):
    """True if ``regra`` applies to ``linha`` (``partner_id``: effective partner)."""
    if regra.usa_imposto:
        return False
    if regra.journal_ids and linha.journal_id not in regra.journal_ids:
        return False
    if regra.sentido != "ambos" and regra.sentido != linha.sentido:
        return False
    if not casa_valor(regra, linha):
        return False
    if regra.partner_ids:
        parceiro = partner_id if partner_id is not None else linha.partner_id
        if parceiro not in regra.partner_ids:
            return False
    if regra.documento and regra.documento not in linha.documentos:
        return False
    if regra.mapped_partner_id is None and not (
            regra.match_label or regra.match_amount or regra.partner_ids or regra.documento
            or regra.trigger == "auto_reconcile"):
        # Same guard as core ``can_be_proposed``: a rule without any criterion
        # would swallow every line.
        return False
    return casa_rotulo(regra, linha)


def so_mapeamento(regra):
    """Partner-mapping rule: fills the partner, never decides (§3.3 L3)."""
    return regra.mapped_partner_id is not None and not regra.linhas


# ---------------------------------------------------------------------------
# Allocation of the line amount (rateio)
# ---------------------------------------------------------------------------

def _numero(texto):
    """Parse "1.234,56", "1234.56", "3358,07", "1234" -> cents, else None."""
    texto = (texto or "").strip()
    if not texto:
        return None
    if "," in texto:
        texto = texto.replace(".", "").replace(",", ".")
    elif texto.count(".") > 1:
        texto = texto.replace(".", "")
    try:
        return int(round(float(texto) * 100))
    except ValueError:
        return None


def _valor_regex(padrao, linha):
    rx = _regex(padrao)
    if rx is None:
        return None
    achado = rx.search(_texto_completo(linha))
    if not achado:
        return None
    grupos = [g for g in achado.groups() if g is not None]
    if len(grupos) >= 2:
        inteiro = re.sub(r"\D", "", grupos[0]) or "0"
        centavos = (re.sub(r"\D", "", grupos[1]) + "00")[:2]
        return int(inteiro) * 100 + int(centavos)
    return _numero(grupos[0] if grupos else achado.group(0))


def _percentual(texto):
    try:
        return float(texto)
    except (TypeError, ValueError):
        return None


def rateio(regra, linha):
    """Split ``linha.valor`` over the rule lines; ``None`` if it does not close.

    Returns a tuple of :class:`~.tipos.Rateio` whose values (line sign) sum
    exactly to ``linha.valor``.
    """
    linhas = regra.linhas
    if not linhas:
        return None
    s = 1 if linha.valor > 0 else -1
    total = abs(linha.valor)
    restante = total
    partes = []
    for indice, rl in enumerate(linhas):
        ultima = indice == len(linhas) - 1
        if ultima:
            parte = restante
        elif rl.amount_type == "fixed":
            parte = _numero(rl.amount_string)
        elif rl.amount_type == "percentage":
            pct = _percentual(rl.amount_string)
            parte = None if pct is None else int(round(restante * pct / 100.0))
        elif rl.amount_type == "percentage_st_line":
            pct = _percentual(rl.amount_string)
            parte = None if pct is None else int(round(total * pct / 100.0))
        else:  # regex
            parte = _valor_regex(rl.amount_string, linha)
        if parte is None or parte < 0 or parte > restante:
            return None
        restante -= parte
        if parte:
            partes.append(t.Rateio(
                account_id=rl.account_id, valor=s * parte, partner_id=rl.partner_id,
                product_id=rl.product_id, analytic=rl.analytic,
                rotulo=rl.rotulo or regra.nome))
    if restante or not partes:
        return None
    return tuple(partes)


def parceiro_resultante(regra, linha):
    """Partner the rule would post with (first rule line with a partner, else the line's)."""
    for rl in regra.linhas:
        if rl.partner_id:
            return rl.partner_id
    return linha.partner_id

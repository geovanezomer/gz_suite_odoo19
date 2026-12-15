# -*- coding: utf-8 -*-
"""Normalization of Brazilian bank statement text (pure, no Odoo).

Contrato (decisão do administrador §3.1)
========================================

* ``texto`` é o ``payment_ref``; ``texto_bruto`` é ``transaction_details``
  (se dict, os valores) + ``narration``.  Chaves e regras avaliam a
  **concatenação** dos dois (:func:`juntar_textos`).
* Forma canônica (:func:`normalizar`): NFKD sem acento, maiúsculas,
  ``[^A-Z0-9 ]`` vira espaço, espaços colapsados.
* Documentos (:func:`extrair_documentos`): CNPJ de 14 posições (com ou sem
  máscara) e CPF de 11 dígitos, **só se o dígito verificador confere**.
  O CNPJ alfanumérico (IN RFB 2.229/2024, emitido desde julho/2026) também é
  aceito: 12 posições ``[A-Z0-9]`` + 2 dígitos verificadores, DV pelo módulo
  11 com valor do caractere = ``ord(c) - 48``.  Documentos são devolvidos
  sem máscara (só ``[0-9A-Z]``).  ``raiz`` = 8 primeiras posições do CNPJ;
  ``filial`` = posições 9 a 12.
* Tokens distintivos (:func:`tokens`): palavras de ≥3 letras sem dígitos,
  fora de :data:`STOP_TOKENS`, sem repetição, na ordem do texto.
* ``chave_texto``: até 4 primeiros tokens distintivos unidos por espaço;
  válida se houver ≥2 tokens ou 1 token com ≥5 letras; senão ``None``
  (chave genérica: "PIX ENVIADO" sozinho não ensina nada).
* :func:`chave_padrao`: ``documento`` (CNPJ/CPF válido) → ``parceiro``
  (``partner:<id>``) → ``texto`` (``chave_texto``) → ``None``.

Decisões tomadas aqui (documentadas para a revisão)
===================================================

* **TARIFA não é stop-word nem prefixo.**  "TARIFA PACOTE SERVICOS",
  "TARIFA PIX", "TARIFA TED" são exatamente o que uma regra ou um padrão de
  classificação precisa reconhecer (conta de tarifas bancárias), e o texto
  não tem contraparte além do próprio banco.  Tirar "TARIFA" deixaria
  "TARIFA PIX" sem token nenhum (PIX é stop-word) e a chave viraria
  genérica.  O mesmo vale para IOF, JUROS, RENDIMENTO, CHEQUE, ESTORNO e
  DEVOLUCAO: dizem a natureza do lançamento e ficam como tokens.
* A stop-list da decisão (§3.1) foi **ampliada** com variantes que
  aparecem nos extratos reais e não distinguem ninguém (RECEBIDA, ENVIADA,
  plurais, QRS, SISPAG, AGENDADO, INTERNET, FORNECEDORES...).  Sem
  "RECEBIDA", "TED RECEBIDA" geraria a chave "RECEBIDA", válida e
  genérica.  As listas estão separadas em :data:`STOP_TOKENS_DECISAO` e
  :data:`STOP_TOKENS_EXTRA`.
* Nomes de parceiro (:func:`tokens_nome`) descartam também as palavras
  genéricas de razão social (SERVICOS, CLINICA, COMERCIO...), porte da
  lista ``_GZ_PALAVRAS_VAZIAS`` do ``gz_mcp``: "PIX ENVIADO ORTHOPHYSIO"
  precisa casar com "ORTHOPHYSIO SERVICOS MEDICOS E FISIOTERAPIA LTDA".
"""
import re
import unicodedata
from collections import namedtuple

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

#: Stop-list exactly as written in the decision (§3.1).
STOP_TOKENS_DECISAO = frozenset("""
    PIX ENVIADO RECEBIDO REC ENV TED DOC TEF TRANSF TRANSFERENCIA PAG PAGTO
    PAGAMENTO BOLETO TIT TITULO DEB CRED AUT AUTOMATICO DEBITO CREDITO COMPRA
    CARTAO SAQUE DEP DEPOSITO LTDA EIRELI MEI SA ME EPP CIA DA DE DO DOS DAS E
""".split())

#: Variants seen in real Brazilian statements that identify nobody.
STOP_TOKENS_EXTRA = frozenset("""
    RECEBIDA RECEBIDOS RECEBIDAS RECEB ENVIADA ENVIADOS ENVIADAS ENVIO
    TRANSFERENCIAS TRANSFERIDO TRANSFERIDA PAGAMENTOS PAGTOS BOLETOS TITULOS
    DEBITOS CREDITOS DEPOSITOS AUTOM AUTOMATICA QRS EMITIDO EMITIDA
    INTERNET BANKING SISPAG AGENDADO AGENDADA AGENDAMENTO ELETRONICO
    ELETRONICA FORNECEDOR FORNECEDORES BCO AGENCIA CTA PARA POR PELO PELA
    COM
""".split())

#: Tokens that never count as distinctive (decision list + extra variants).
STOP_TOKENS = STOP_TOKENS_DECISAO | STOP_TOKENS_EXTRA

#: Words that appear in almost every company name (port of
#: ``gz_mcp`` ``_GZ_PALAVRAS_VAZIAS``).  Only used for partner names.
PALAVRAS_GENERICAS_NOME = frozenset("""
    SOCIEDADE EMPRESA SERVICOS SERVICO COMERCIO COMERCIAL INDUSTRIA MEDICOS
    MEDICO MEDICA CLINICA CONSULTORIO ODONTOLOGIA ODONTOLOGICA FISIOTERAPIA
    PSICOLOGIA NUTRICAO SAUDE ASSESSORIA CONSULTORIA SOLUCOES SISTEMAS
    TECNOLOGIA TAXA LIQUIDO CONTA BANCO BRASIL BRASILEIRA NACIONAL SEM
    LIMITADA HOLDING PARTICIPACOES
""".split())

#: Bank prefixes stripped before reading the counterparty name, as token
#: tuples, longest first (order matters: "PIX ENVIADO" before "PIX").
PREFIXOS_BANCARIOS = tuple(tuple(p.split()) for p in (
    "PAGAMENTO DE BOLETO", "PAGAMENTO DE TITULO", "PAGAMENTO BOLETO",
    "PAGAMENTO TITULO", "PAGTO BOLETO", "PAGTO TITULO", "PAG BOLETO",
    "PAG TIT", "DEBITO AUTOMATICO", "DEB AUTOMATICO", "DEB AUTOM", "DEB AUT",
    "TRANSFERENCIA ENVIADA", "TRANSFERENCIA RECEBIDA", "TRANSF ENVIADA",
    "TRANSF RECEBIDA", "PIX ENVIADO", "PIX RECEBIDO", "PIX EMITIDO",
    "PIX QR CODE", "PIX QRS", "PIX TRANSF", "PIX ENV", "PIX REC", "PIX DEB",
    "PIX CRED", "TED RECEBIDA", "TED ENVIADA", "TED RECEB", "TED ENV",
    "TED CREDITO", "TED DEBITO", "DOC RECEBIDO", "DOC ENVIADO",
    "COMPRA CARTAO", "TRANSFERENCIA", "TRANSF", "PAGAMENTO", "PAGTO", "PAG",
    "SISPAG", "PIX", "TED", "DOC", "TEF", "DEPOSITO", "DEP",
))

#: Connectors dropped between the prefix and the counterparty name.
CONECTORES = frozenset("DE DA DO DOS DAS PARA P A AO E EM POR".split())

TIPO_CHAVE_DOCUMENTO = "documento"
TIPO_CHAVE_PARCEIRO = "parceiro"
TIPO_CHAVE_TEXTO = "texto"
TIPOS_CHAVE = (TIPO_CHAVE_DOCUMENTO, TIPO_CHAVE_PARCEIRO, TIPO_CHAVE_TEXTO)

MAX_TOKENS_CHAVE = 4
MIN_LETRAS_TOKEN_UNICO = 5
MIN_LETRAS_TOKEN = 3

_RE_NAO_ALNUM = re.compile(r"[^A-Z0-9]+")
_RE_ESPACOS = re.compile(r"\s+")
# Numeric CNPJ, masked or not; digit-only boundaries so "TED86533346000170"
# (glued to letters) is still found, but a 14-digit window inside a longer
# digit run (barcode) is not.
_RE_CNPJ_NUM = re.compile(r"(?<![0-9])\d{2}\.?\d{3}\.?\d{3}/?\d{4}-?\d{2}(?![0-9])")
# Alphanumeric CNPJ (2026+): needs alnum boundaries, otherwise any word
# ending in two digits would be a candidate.
_RE_CNPJ_ALNUM = re.compile(
    r"(?<![A-Z0-9])[A-Z0-9]{2}\.?[A-Z0-9]{3}\.?[A-Z0-9]{3}/?[A-Z0-9]{4}-?\d{2}(?![A-Z0-9])")
_RE_CPF = re.compile(r"(?<![0-9])\d{3}\.?\d{3}\.?\d{3}-?\d{2}(?![0-9])")
# Boleto "linha digitável" (47 digits in 5 groups) and barcode (44 digits).
_RE_LINHA_DIGITAVEL = re.compile(
    r"(?<![0-9])\d{5}\.?\d{5}\s?\d{5}\.?\d{6}\s?\d{5}\.?\d{6}\s?\d\s?\d{14}(?![0-9])")
_RE_CODIGO_BARRAS = re.compile(r"(?<![0-9])\d{44}(?![0-9])")
_RE_NF = re.compile(
    r"\b(?:NOTA FISCAL|NFS E|NF E|NFSE|NFE|NFS|NF)\s?(?:(?:NO|N|NR|NUM)\s)?(\d{1,10})\b")

_PESOS_CNPJ_1 = (5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)
_PESOS_CNPJ_2 = (6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2)

Analise = namedtuple("Analise", "texto_norm documentos tokens chave_texto numeros")


# ---------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------

def sem_acento(texto):
    """``"Clínica São José"`` -> ``"CLINICA SAO JOSE"`` (upper, no marks)."""
    if not texto:
        return ""
    normal = unicodedata.normalize("NFKD", str(texto))
    return "".join(c for c in normal if not unicodedata.combining(c)).upper()


def normalizar(texto):
    """Canonical form: no accents, upper case, only ``[A-Z0-9 ]``, single spaces."""
    limpo = _RE_NAO_ALNUM.sub(" ", sem_acento(texto))
    return _RE_ESPACOS.sub(" ", limpo).strip()


def texto_de_detalhes(valor):
    """Flatten ``transaction_details`` (dict/list/scalar) into one string.

    Dict keys are sorted so the result is deterministic whatever the JSON
    order in the database.
    """
    if valor is None or valor is False:
        return ""
    if isinstance(valor, dict):
        return " ".join(filter(None, (texto_de_detalhes(valor[k]) for k in sorted(valor, key=str))))
    if isinstance(valor, (list, tuple)):
        return " ".join(filter(None, (texto_de_detalhes(v) for v in valor)))
    return str(valor).strip()


def juntar_textos(*partes):
    """Concatenate ``payment_ref`` and the raw details, skipping empties."""
    return " ".join(p for p in (texto_de_detalhes(x) for x in partes) if p)


def tokens(texto):
    """Distinctive tokens of ``texto`` (raw or normalized), deduplicated, in order."""
    vistos = []
    for tok in normalizar(texto).split():
        if (len(tok) >= MIN_LETRAS_TOKEN and tok.isalpha()
                and tok not in STOP_TOKENS and tok not in vistos):
            vistos.append(tok)
    return tuple(vistos)


def chave_texto(texto_ou_tokens):
    """Text key: first 4 distinctive tokens, or ``None`` when generic.

    Accepts the raw text or an already computed token tuple.
    """
    toks = texto_ou_tokens if isinstance(texto_ou_tokens, tuple) else tokens(texto_ou_tokens)
    toks = toks[:MAX_TOKENS_CHAVE]
    if len(toks) >= 2 or (len(toks) == 1 and len(toks[0]) >= MIN_LETRAS_TOKEN_UNICO):
        return " ".join(toks)
    return None


def tokens_nome(nome):
    """Distinctive tokens of a partner name (also drops generic company words)."""
    return tuple(t for t in tokens(nome) if t not in PALAVRAS_GENERICAS_NOME)


# ---------------------------------------------------------------------------
# Documents (CNPJ / CPF)
# ---------------------------------------------------------------------------

def limpar_documento(valor):
    """Keep only ``[0-9A-Z]`` (e.g. ``partner.vat`` "12.345.678/0001-95")."""
    return _RE_NAO_ALNUM.sub("", sem_acento(valor))


def _dv_mod11(valores, pesos):
    resto = sum(v * p for v, p in zip(valores, pesos)) % 11
    return 0 if resto < 2 else 11 - resto


def cnpj_valido(doc):
    """True for a 14-position CNPJ (numeric or alphanumeric) with valid check digits."""
    doc = limpar_documento(doc)
    if len(doc) != 14 or not doc[12:].isdigit() or not doc.isalnum():
        return False
    if len(set(doc)) == 1:
        return False
    valores = [ord(c) - 48 for c in doc]
    if _dv_mod11(valores[:12], _PESOS_CNPJ_1) != valores[12]:
        return False
    return _dv_mod11(valores[:13], _PESOS_CNPJ_2) == valores[13]


def cpf_valido(doc):
    """True for an 11-digit CPF with valid check digits (not all equal digits)."""
    doc = limpar_documento(doc)
    if len(doc) != 11 or not doc.isdigit() or len(set(doc)) == 1:
        return False
    nums = [int(c) for c in doc]
    for n in (9, 10):
        soma = sum(v * p for v, p in zip(nums[:n], range(n + 1, 1, -1)))
        if (soma * 10 % 11) % 10 != nums[n]:
            return False
    return True


def documento_valido(doc):
    """True for a valid CNPJ or CPF."""
    doc = limpar_documento(doc)
    return cnpj_valido(doc) if len(doc) == 14 else cpf_valido(doc)


def raiz_cnpj(doc):
    """First 8 positions of a valid CNPJ (company root), else ``None``."""
    doc = limpar_documento(doc)
    return doc[:8] if cnpj_valido(doc) else None


def filial_cnpj(doc):
    """Positions 9-12 of a valid CNPJ (branch, "0001" = head office), else ``None``."""
    doc = limpar_documento(doc)
    return doc[8:12] if cnpj_valido(doc) else None


def _mascarar(texto, inicio, fim):
    return texto[:inicio] + " " * (fim - inicio) + texto[fim:]


def _sem_boletos(texto):
    for regex in (_RE_LINHA_DIGITAVEL, _RE_CODIGO_BARRAS):
        for m in list(regex.finditer(texto)):
            texto = _mascarar(texto, m.start(), m.end())
    return texto


def extrair_documentos(texto):
    """Valid CNPJs and CPFs found in ``texto``, unmasked, in order, deduplicated.

    Invalid check digits, masked PIX CPFs (``***.456.789-**``) and digit
    windows inside boleto lines/barcodes are ignored.
    """
    base = _sem_boletos(sem_acento(texto))
    achados = []  # (posição, documento)
    for regex in (_RE_CNPJ_NUM, _RE_CNPJ_ALNUM):
        for m in list(regex.finditer(base)):
            doc = limpar_documento(m.group())
            if regex is _RE_CNPJ_ALNUM and (doc.isdigit() or not any(c.isdigit() for c in doc[:12])):
                # all-digit: already handled by the numeric pass; all
                # letters before the DV: a word, not a CNPJ.
                continue
            if cnpj_valido(doc):
                achados.append((m.start(), doc))
                base = _mascarar(base, m.start(), m.end())
    for m in _RE_CPF.finditer(base):
        doc = limpar_documento(m.group())
        if cpf_valido(doc):
            achados.append((m.start(), doc))
    saida = []
    for _pos, doc in sorted(achados):
        if doc not in saida:
            saida.append(doc)
    return tuple(saida)


def extrair_cnpjs(texto):
    return tuple(d for d in extrair_documentos(texto) if len(d) == 14)


def extrair_cpfs(texto):
    return tuple(d for d in extrair_documentos(texto) if len(d) == 11)


# ---------------------------------------------------------------------------
# Prefix, counterparty, document numbers
# ---------------------------------------------------------------------------

def remover_prefixo(texto):
    """Split the bank prefix(es) from the rest.

    Returns ``(prefixo, resto)`` over the normalized text; ``prefixo`` is
    ``None`` when the text does not start with a known bank prefix.
    Prefixes may repeat ("SISPAG FORNECEDORES TED ...") and leading numeric
    tokens (dates, agency numbers) are skipped.
    """
    toks = [t for t in normalizar(texto).split()]
    usados = []
    mudou = True
    while mudou and toks:
        mudou = False
        while toks and any(c.isdigit() for c in toks[0]):
            toks.pop(0)
            mudou = True
        for prefixo in PREFIXOS_BANCARIOS:
            if tuple(toks[:len(prefixo)]) == prefixo:
                usados.extend(prefixo)
                del toks[:len(prefixo)]
                mudou = True
                break
        else:
            if usados and toks and (toks[0] in CONECTORES or toks[0] in STOP_TOKENS):
                toks.pop(0)
                mudou = True
    return (" ".join(usados) or None), " ".join(toks)


def contraparte(texto):
    """Counterparty name after the bank prefix, or ``None``.

    Documents, boleto lines and tokens with digits are removed;
    ``"PIX ENVIADO 12.345.678/0001-95 POSTO SAO JOSE"`` -> ``"POSTO SAO JOSE"``.
    Lines without a prefix return the whole cleaned text ("TARIFA PACOTE
    SERVICOS"); a prefix alone ("PIX ENVIADO") returns ``None``.
    """
    base = _sem_boletos(sem_acento(texto))
    for regex in (_RE_CNPJ_NUM, _RE_CNPJ_ALNUM, _RE_CPF):
        for m in list(regex.finditer(base)):
            if documento_valido(m.group()):
                base = _mascarar(base, m.start(), m.end())
    _prefixo, resto = remover_prefixo(base)
    resto = _RE_NF.sub(" ", resto)
    nome = [t for t in resto.split() if t.isalpha()]
    while nome and (nome[-1] in CONECTORES or nome[-1] in STOP_TOKENS):
        nome.pop()
    while nome and (nome[0] in CONECTORES or nome[0] in STOP_TOKENS):
        nome.pop(0)
    if not any(len(t) >= MIN_LETRAS_TOKEN and t not in STOP_TOKENS for t in nome):
        return None
    return " ".join(nome)


def numeros_documento(texto):
    """Document numbers cited in the text, as ``(tipo, numero)`` tuples.

    * ``("nf", "1234")``: "NF 1234", "NF-e 001234", "NFS-e nº 77",
      "NOTA FISCAL 1234" (leading zeros removed);
    * ``("boleto", <44/47 digits>)``: linha digitável or barcode.
    """
    saida = []
    bruto = sem_acento(texto)
    for regex in (_RE_LINHA_DIGITAVEL, _RE_CODIGO_BARRAS):
        for m in regex.finditer(bruto):
            item = ("boleto", re.sub(r"\D", "", m.group()))
            if item not in saida:
                saida.append(item)
    for m in _RE_NF.finditer(normalizar(_sem_boletos(bruto))):
        item = ("nf", m.group(1).lstrip("0") or "0")
        if item not in saida:
            saida.append(item)
    return tuple(saida)


# ---------------------------------------------------------------------------
# Line analysis and pattern key
# ---------------------------------------------------------------------------

def analisar(texto, texto_bruto=""):
    """Everything the engine derives from a statement line's text, in one pass."""
    completo = juntar_textos(texto, texto_bruto)
    toks = tokens(completo)
    return Analise(
        texto_norm=normalizar(completo),
        documentos=extrair_documentos(completo),
        tokens=toks,
        chave_texto=chave_texto(toks),
        numeros=numeros_documento(completo),
    )


def chave_padrao(linha, documentos_ignorados=()):
    """Learning/rule key of a statement line: ``(tipo_chave, chave)`` or ``None``.

    Priority: ``documento`` (first valid CNPJ/CPF in text order, skipping
    ``documentos_ignorados``, e.g. the company's own CNPJ) → ``parceiro``
    (``"partner:<id>"`` when the line already has a partner) → ``texto``
    (:func:`chave_texto`).  ``None`` means the key is generic and nothing
    may be learned from it.

    ``linha`` is a :class:`~.tipos.LinhaExtrato` or any object with
    ``texto``, ``texto_bruto`` and ``partner_id`` (``documentos`` and
    ``chave_texto`` are used when present).
    """
    documentos = getattr(linha, "documentos", None)
    chave_txt = getattr(linha, "chave_texto", None)
    if documentos is None:
        analise = analisar(getattr(linha, "texto", ""), getattr(linha, "texto_bruto", ""))
        documentos, chave_txt = analise.documentos, analise.chave_texto
    ignorar = {limpar_documento(d) for d in documentos_ignorados}
    for doc in documentos:
        if doc not in ignorar:
            return (TIPO_CHAVE_DOCUMENTO, doc)
    partner_id = getattr(linha, "partner_id", None)
    if partner_id:
        return (TIPO_CHAVE_PARCEIRO, "partner:%d" % partner_id)
    if chave_txt:
        return (TIPO_CHAVE_TEXTO, chave_txt)
    return None

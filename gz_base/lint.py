# -*- coding: utf-8 -*-
"""Verificadores estáticos da suíte (pacote B3, 12/11/2026; ARQ-1, ARQ-2, ARQ-3).

Puros: só a biblioteca padrão (``ast``), sem Odoo — o mesmo arquivo serve ao teste
(``gz_base/tests/test_b3_catracas.py``) e à linha de comando, sem servidor::

    python3 -I gz_base/lint.py <pasta_da_suite>            # contagem por módulo + versão × CHANGELOG
    python3 -I gz_base/lint.py <pasta_da_suite> --docs     # só versão × CHANGELOG (sai 1 se houver)
    python3 -I gz_base/lint.py <pasta_da_suite> --duplicacao                    # lista os grupos de duplicação
    python3 -I gz_base/lint.py <pasta_da_suite> --linha-de-base [arquivo]       # sai 1 só com duplicação NOVA
    python3 -I gz_base/lint.py <pasta_da_suite> --gravar-linha-de-base [arquivo]  # regrava a base

Trazidos do 20 (``gz_base/lint.py``: ``datas_utc``, ``excepts_sem_savepoint``, ``docs_do_modulo``) e
adaptados ao 19: README é opcional (só se confere a versão que ele CITA na abertura); o acoplamento
escondido (``"modelo" in self.env``) é novo.

Cada verificador devolve ``["arquivo:linha função detalhe"]`` ordenado; as pastas ``tests``,
``migrations`` e ``static`` ficam fora. A catraca (``tests/catraca_b3.py``) congela a contagem de
hoje por módulo e só deixa cair.
"""
import ast
import os
import re
import sys

#: Módulos do repositório que não começam com ``gz_`` (os de terceiros ficam fora).
DA_SUITE_SEM_PREFIXO = frozenset({"whatsapp_mkt", "payment_asaas_novo", "payment_cielo_ecommerce"})
_FORA = ("tests", "migrations", "__pycache__", "static")


def _manifesto(caminho):
    with open(os.path.join(caminho, "__manifest__.py"), encoding="utf-8") as arquivo:
        return ast.literal_eval(arquivo.read())


def modulos_da_suite(raiz, pontes=True):
    """``[(nome, caminho)]`` dos módulos da suíte em ``raiz`` (``gz_*`` e os de
    :data:`DA_SUITE_SEM_PREFIXO`), em ordem. ``pontes=False`` deixa de fora os ``auto_install``."""
    saida = []
    for nome in sorted(os.listdir(raiz)):
        caminho = os.path.join(raiz, nome)
        if not os.path.isfile(os.path.join(caminho, "__manifest__.py")):
            continue
        if not (nome.startswith("gz_") or nome in DA_SUITE_SEM_PREFIXO):
            continue
        if not pontes and _manifesto(caminho).get("auto_install"):
            continue
        saida.append((nome, caminho))
    return saida


def _fontes(pasta):
    """``(caminho, texto, árvore)`` de cada .py fora de tests/migrations/static."""
    for raiz, dirs, arquivos in os.walk(pasta):
        dirs[:] = sorted(d for d in dirs if d not in _FORA)
        for nome in sorted(arquivos):
            if not nome.endswith(".py"):
                continue
            caminho = os.path.join(raiz, nome)
            with open(caminho, encoding="utf-8", errors="replace") as arquivo:
                texto = arquivo.read()
            try:
                arvore = ast.parse(texto)
            except SyntaxError:
                continue
            yield caminho, texto, arvore


def _pais(arvore):
    return {filho: pai for pai in ast.walk(arvore) for filho in ast.iter_child_nodes(pai)}


def _funcao(no, pais, classes=True):
    tipos = (ast.FunctionDef, ast.AsyncFunctionDef) + ((ast.ClassDef,) if classes else ())
    atual = pais.get(no)
    while atual is not None and not isinstance(atual, tipos):
        atual = pais.get(atual)
    return atual.name if atual is not None else "-"


def _nome_pontilhado(no):
    partes = []
    while isinstance(no, ast.Attribute):
        partes.append(no.attr)
        no = no.value
    if isinstance(no, ast.Name):
        partes.append(no.id)
    return ".".join(reversed(partes))


# ── ARQ-1: data UTC do servidor ou do fuso do usuário ────────────────────────────────────────
#: Marca de uso revisto, na linha (o motivo vai depois dos dois-pontos).
MARCA_DATA_UTC = "data-utc:"


def _data_utc(no):
    """O padrão de data UTC/do usuário que o nó é (ou None)."""
    if isinstance(no, ast.Attribute):
        nome = _nome_pontilhado(no)
        if no.attr == "context_today":
            return "context_today"
        if no.attr == "today" and nome.split(".")[-2:-1] and \
                nome.split(".")[-2] in ("Date", "date", "datetime", "Datetime"):
            return nome.split(".")[-2] + ".today"
    if isinstance(no, ast.Name) and no.id == "context_today":
        return "context_today"
    # datetime.now().date(), fields.Datetime.now().date(), datetime.utcnow().date()
    if isinstance(no, ast.Call) and isinstance(no.func, ast.Attribute) and no.func.attr == "date" \
            and isinstance(no.func.value, ast.Call) and not no.args:
        interno = _nome_pontilhado(no.func.value.func)
        if interno.split(".")[-1] in ("now", "utcnow") and not no.func.value.args and \
                (interno.split(".")[-2:-1] or [""])[0] in ("datetime", "Datetime"):
            return interno.split(".")[-2] + "." + interno.split(".")[-1] + "().date"
    return None


def datas_utc(pasta):
    """Cada uso de data UTC do servidor ou do fuso do USUÁRIO onde a suíte quer a data da UNIDADE:
    ``fields.Date.today``, ``date.today()``, ``datetime.today()``, ``fields.Date.context_today``
    (chamado ou como ``default=``) e ``datetime.now().date()``/``fields.Datetime.now().date()``.

    O certo é ``odoo.addons.gz_base.hoje.hoje(env, empresa)``. Uso revisto — o dia de um carimbo
    que é UTC por contrato com o provedor, por exemplo — leva ``# data-utc: <motivo>`` na linha."""
    achados = []
    for caminho, texto, arvore in _fontes(pasta):
        linhas = texto.splitlines()
        pais = _pais(arvore)
        vistos = set()
        for no in ast.walk(arvore):
            padrao = _data_utc(no)
            if not padrao or (no.lineno, padrao) in vistos:
                continue
            if MARCA_DATA_UTC in linhas[no.lineno - 1]:
                continue
            vistos.add((no.lineno, padrao))
            achados.append("%s:%s %s %s" % (os.path.relpath(caminho, pasta), no.lineno,
                                            _funcao(no, pais), padrao))
    return sorted(achados)


# ── ARQ-3 (b): `except Exception` que engole erro de banco ───────────────────────────────────
#: Chamadas que gravam (ou podem gravar). Conservador de propósito: `_gz_*`/`gz_*` entram porque
#: podem gravar; o que se provar só leitura recebe `# sem-savepoint: <motivo>` no `except`.
GRAVA_RE = re.compile(
    r"\.(write|create|unlink|copy|action_\w+|button_\w+|_post|message_post|message_subscribe|"
    r"send_mail|activity_schedule|_gz_\w+|gz_\w+|_wl_\w+|wl_\w+)\(")
#: Marca de exceção revista: o `try` não grava, ou grava em outro cursor.
MARCA_SEM_SAVEPOINT = "sem-savepoint:"


def _grava(chamada):
    """A chamada grava (ou pode gravar)? Pelo nome, ou por ser dinâmica
    (``getattr(registro, gancho)(...)``: quem chama o que não conhece assume que grava)."""
    alvo = chamada.func
    if isinstance(alvo, ast.Call) and isinstance(alvo.func, ast.Name) and alvo.func.id == "getattr":
        return True
    return bool(GRAVA_RE.search(ast.unparse(alvo) + "("))


def _tipos_amplos(handler):
    """O `except` pega Exception/BaseException (ou é nu)?"""
    if handler.type is None:
        return True
    tipos = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any(isinstance(t, ast.Name) and t.id in ("Exception", "BaseException") for t in tipos)


def _protegida(no, pais, limite):
    """*no* está dentro de `with ...savepoint()` ou de um cursor próprio (`with ...cursor()`),
    antes de chegar em *limite* (ou no fim da função)?"""
    atual = pais.get(no)
    while atual is not None and atual is not limite:
        if isinstance(atual, (ast.With, ast.AsyncWith)):
            for item in atual.items:
                texto = ast.unparse(item.context_expr)
                if "savepoint" in texto or texto.endswith("cursor()"):
                    return True
        if isinstance(atual, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            return False
        atual = pais.get(atual)
    return False


def excepts_sem_savepoint(pasta):
    """Cada ``except Exception`` (ou ``BaseException``, ou nu) que segue o fluxo — não relança nem
    faz rollback — depois de um ``try`` que grava fora de savepoint.

    O defeito: no PostgreSQL, um erro de banco aborta a transação. O ``except`` "trata" e segue, a
    próxima consulta levanta ``InFailedSqlTransaction`` e o que já estava feito se perde (ou a
    rotina morre no meio do lote, culpando o item errado). Python puro não aborta nada, por isso só
    conta o ``try`` que toca o banco. Revisto: ``# sem-savepoint: <motivo>`` na linha do except."""
    achados = []
    for caminho, texto, arvore in _fontes(pasta):
        linhas = texto.splitlines()
        pais = _pais(arvore)
        for no in ast.walk(arvore):
            if not isinstance(no, ast.Try) or _protegida(no, pais, None):
                continue
            if not any(isinstance(c, ast.Call) and _grava(c) and not _protegida(c, pais, no)
                       for corpo in no.body for c in ast.walk(corpo)):
                continue
            for handler in no.handlers:
                if not _tipos_amplos(handler):
                    continue
                if any(isinstance(x, ast.Raise) for b in handler.body for x in ast.walk(b)):
                    continue
                if any("rollback" in ast.unparse(b) for b in handler.body):
                    continue
                if MARCA_SEM_SAVEPOINT in linhas[handler.lineno - 1]:
                    continue
                achados.append("%s:%s %s" % (os.path.relpath(caminho, pasta), handler.lineno,
                                             _funcao(no, pais, classes=False)))
    return sorted(achados)


# ── ARQ-3 (a): acoplamento escondido ─────────────────────────────────────────────────────────
def acoplamentos_escondidos(pasta):
    """Cada ``"modelo.x" in <algo>.env`` (ou ``not in``): o módulo usa outro sem declarar a
    dependência — a integração é uma ponte ``auto_install`` que falta (`_deploy/REGRA_PONTES.md`).
    Só conta texto com ponto (nome de modelo) comparado com algo que termina em ``env``."""
    achados = []
    for caminho, _texto, arvore in _fontes(pasta):
        pais = _pais(arvore)
        for no in ast.walk(arvore):
            if not isinstance(no, ast.Compare) or not isinstance(no.left, ast.Constant):
                continue
            modelo = no.left.value
            if not isinstance(modelo, str) or "." not in modelo:
                continue
            for operador, alvo in zip(no.ops, no.comparators):
                if isinstance(operador, (ast.In, ast.NotIn)) and \
                        _nome_pontilhado(alvo).split(".")[-1] == "env":
                    achados.append("%s:%s %s %s" % (os.path.relpath(caminho, pasta), no.lineno,
                                                    _funcao(no, pais), modelo))
                    break
    return sorted(achados)


# ── ARQ-2: versão do manifesto × CHANGELOG (× README) ────────────────────────────────────────
#: Primeira versão citada como título no CHANGELOG ("## 19.0.1.2.0 — ...", "## [19.0.1.2.0]").
_VERSAO_CHANGELOG_RE = re.compile(r"^#{1,3}\s+\[?(\d+\.\d+\.\d+\.\d+\.\d+)", re.M)
_VERSAO_README_RE = re.compile(r"(?<![\d.])(\d+\.0\.\d+\.\d+\.\d+)(?![\d.])")
#: Linhas da abertura do README em que uma versão citada tem de ser a do manifesto.
LINHAS_ABERTURA_README = 6


def versao_x_changelog(caminho):
    """Problemas de compasso de um módulo: sem CHANGELOG.md; topo do CHANGELOG diferente da versão do
    manifesto; README.md que CITA na abertura uma versão da série diferente da do manifesto.

    README é opcional no 19 (régua em ``_deploy/VERSIONAMENTO.md``): sem versão na abertura, passa."""
    nome = os.path.basename(os.path.normpath(caminho))
    versao = _manifesto(caminho).get("version", "")
    problemas = []
    changelog = os.path.join(caminho, "CHANGELOG.md")
    if not os.path.isfile(changelog):
        problemas.append("%s: sem CHANGELOG.md" % nome)
    else:
        with open(changelog, encoding="utf-8") as arquivo:
            achado = _VERSAO_CHANGELOG_RE.search(arquivo.read())
        topo = achado.group(1) if achado else None
        if topo != versao:
            problemas.append("%s: manifesto em %s, CHANGELOG começa em %s" % (nome, versao, topo))
    readme = os.path.join(caminho, "README.md")
    if os.path.isfile(readme):
        with open(readme, encoding="utf-8") as arquivo:
            abertura = "".join(arquivo.readlines()[:LINHAS_ABERTURA_README])
        serie = ".".join(versao.split(".")[:2]) + "."
        citadas = sorted({v for v in _VERSAO_README_RE.findall(abertura) if v.startswith(serie)})
        if any(v != versao for v in citadas):
            problemas.append("%s: README abre com %s, manifesto em %s" % (
                nome, ", ".join(citadas), versao))
    return problemas


# ── duplicação (ARQ-7, recriado em 15/12/2026) ───────────────────────────────────────────────
# "Uma fonte de verdade": acusa a mesma função, constante, coleção/seleção e texto em mais de um
# lugar. Só os módulos da raiz (``modulos_da_suite``; ``terceiros/`` fica fora), sem ``tests``.
# Cada grupo é um dict ``tipo, chave, rotulo, membros`` (``membros`` = ``[(id_estavel, onde)]``;
# o id não leva número de linha, para a linha de base não quebrar quando o código anda).
LINHA_DE_BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "duplicacao_base.txt")
MIN_LINHAS_FUNCAO = 8        #: corpo menor que isto não conta como função copiada
SEMELHANCA_FUNCAO = 0.85     #: razão de palavras a partir da qual a função é "parecida"
MIN_CHARS_TEXTO = 25         #: texto de tela mais curto que isto não conta
MIN_ITENS_COLECAO = 3        #: lista/seleção com menos itens não conta
SEMELHANCA_VALOR = 0.6       #: valor longo de mesma constante ≥ isto e diferente = "VALORES DIFERENTES"
_CONST_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_ATRIBUTOS_TEXTO = ("string", "help", "placeholder", "confirm", "title", "aria-label")
_CAMPOS_TEXTO = frozenset({"name", "subject", "body_html", "body", "description", "message",
                           "help", "placeholder", "sms_body", "report_name", "label"})
_TAGS_SEM_TEXTO = frozenset({"script", "style", "attribute", "xpath", "code", "pre"})
_OPERADORES = frozenset({"=", "!=", "<", ">", "<=", ">=", "in", "not in", "like", "ilike", "=like",
                         "=ilike", "not like", "not ilike", "child_of", "parent_of", "any", "not any"})
_ORDEM_TIPO = {"funcao": 0, "constante": 1, "colecao": 2, "texto": 3}


def _hash(texto):
    import hashlib
    return hashlib.sha1(texto.encode("utf-8")).hexdigest()[:12]


def _rel(raiz, caminho):
    return os.path.relpath(caminho, raiz).replace(os.sep, "/")


def _arquivos_da_suite(raiz, sufixo):
    """``(caminho, relativo)`` dos arquivos ``sufixo`` dos módulos da suíte (sem tests/static/...)."""
    for _nome, pasta in modulos_da_suite(raiz):
        for base, dirs, arquivos in os.walk(pasta):
            dirs[:] = sorted(d for d in dirs if d not in _FORA)
            for arquivo in sorted(arquivos):
                if arquivo.endswith(sufixo):
                    caminho = os.path.join(base, arquivo)
                    yield caminho, _rel(raiz, caminho)


def _fontes_da_suite(raiz):
    """``(relativo, árvore)`` de cada .py da suíte (menos ``__manifest__.py``)."""
    for _nome, pasta in modulos_da_suite(raiz):
        for caminho, _texto, arvore in _fontes(pasta):
            if os.path.basename(caminho) != "__manifest__.py":
                yield _rel(raiz, caminho), arvore


# -- funções -------------------------------------------------------------------------------
class _Normaliza(ast.NodeTransformer):
    """Troca argumentos e variáveis locais por ``v0, v1…`` (na ordem em que aparecem)."""

    def __init__(self, locais):
        self.mapa = {nome: "v%d" % i for i, nome in enumerate(locais)}

    def visit_Name(self, no):
        no.id = self.mapa.get(no.id, no.id)
        return no

    def visit_arg(self, no):
        no.arg = self.mapa.get(no.arg, no.arg)
        no.annotation = None
        return no

    def visit_ExceptHandler(self, no):
        if no.name:
            no.name = self.mapa.get(no.name, no.name)
        self.generic_visit(no)
        return no


def _normalizada(no):
    """``(hash, palavras)`` do corpo de uma função, sem docstring, nome, decoradores nem nomes locais."""
    import copy
    copia = copy.deepcopy(no)
    copia.name, copia.decorator_list, copia.returns = "_", [], None
    corpo = copia.body
    if (corpo and isinstance(corpo[0], ast.Expr) and isinstance(corpo[0].value, ast.Constant)
            and isinstance(corpo[0].value.value, str)):
        copia.body = corpo[1:] or [ast.Pass()]
    locais = []
    for filho in ast.walk(copia):
        nome = None
        if isinstance(filho, ast.arg):
            nome = filho.arg
        elif isinstance(filho, ast.Name) and isinstance(filho.ctx, (ast.Store, ast.Del)):
            nome = filho.id
        elif isinstance(filho, ast.ExceptHandler):
            nome = filho.name
        if nome and nome not in locais:
            locais.append(nome)
    copia = _Normaliza(locais).visit(copia)
    ast.fix_missing_locations(copia)
    return _hash(ast.dump(copia)), re.findall(r"\w+", ast.unparse(copia))


def _modelo_da_classe(classe):
    """``_name`` ou o primeiro ``_inherit`` textual da classe (``""`` se não houver)."""
    achado = ""
    for no in classe.body:
        if isinstance(no, ast.Assign) and len(no.targets) == 1 and isinstance(no.targets[0], ast.Name):
            alvo, valor = no.targets[0].id, no.value
            if alvo == "_name" and isinstance(valor, ast.Constant) and isinstance(valor.value, str):
                return valor.value
            if alvo == "_inherit" and not achado:
                if isinstance(valor, ast.Constant) and isinstance(valor.value, str):
                    achado = valor.value
                elif isinstance(valor, (ast.List, ast.Tuple)) and valor.elts \
                        and isinstance(valor.elts[0], ast.Constant):
                    achado = str(valor.elts[0].value)
    return achado


def _tem_super(no):
    return any(isinstance(f, ast.Call) and isinstance(f.func, ast.Name) and f.func.id == "super"
               for f in ast.walk(no))


def _candidatas(raiz):
    """Funções de nível de módulo e métodos de classe com corpo ≥ MIN_LINHAS_FUNCAO, sem ``super()``."""
    saida = []
    for rel, arvore in _fontes_da_suite(raiz):
        pendentes = [(no, None, "") for no in arvore.body]
        for no, classe, modelo in pendentes:
            if isinstance(no, ast.ClassDef):
                pendentes.extend((f, no.name, _modelo_da_classe(no)) for f in no.body)
            elif isinstance(no, (ast.FunctionDef, ast.AsyncFunctionDef)):
                linhas = (no.end_lineno or no.lineno) - no.lineno + 1
                if linhas < MIN_LINHAS_FUNCAO or _tem_super(no):
                    continue
                digest, palavras = _normalizada(no)
                saida.append({
                    "rel": rel, "linha": no.lineno, "nome": no.name, "classe": classe,
                    "modelo": modelo, "linhas": linhas, "hash": digest, "palavras": palavras,
                    "id": "%s:%s" % (rel, ("%s.%s" % (classe, no.name)) if classe else no.name)})
    return saida


def funcoes_duplicadas(raiz):
    """Grupos de funções idênticas (corpo normalizado igual) ou parecidas (≥ SEMELHANCA_FUNCAO) em
    ARQUIVOS diferentes. O mesmo método no mesmo modelo é colisão (outro detector) e não entra."""
    import difflib
    from collections import defaultdict
    funcoes = _candidatas(raiz)
    pai = list(range(len(funcoes)))

    def raiz_de(i):
        while pai[i] != i:
            pai[i] = pai[pai[i]]
            i = pai[i]
        return i

    def ligavel(a, b):
        return a["rel"] != b["rel"] and not (a["modelo"] and a["modelo"] == b["modelo"]
                                            and a["nome"] == b["nome"])

    razoes = {}
    por_hash = defaultdict(list)
    for i, f in enumerate(funcoes):
        por_hash[f["hash"]].append(i)
    for indices in por_hash.values():
        for j in indices[1:]:
            if ligavel(funcoes[indices[0]], funcoes[j]):
                pai[raiz_de(j)] = raiz_de(indices[0])
                razoes[(indices[0], j)] = 1.0
    # candidatas a "parecida": quem divide trechos (4 palavras seguidas) pouco comuns
    indice = defaultdict(list)
    trechos = []
    for i, f in enumerate(funcoes):
        p = f["palavras"]
        conj = {tuple(p[k:k + 4]) for k in range(max(1, len(p) - 3))}
        trechos.append(conj)
        for t in conj:
            indice[t].append(i)
    for i, f in enumerate(funcoes):
        votos = defaultdict(int)
        for t in trechos[i]:
            lista = indice[t]
            if len(lista) <= 120:
                for j in lista:
                    if j > i:
                        votos[j] += 1
        for j, n in votos.items():
            g = funcoes[j]
            if f["hash"] == g["hash"] or not ligavel(f, g):
                continue
            if n < SEMELHANCA_FUNCAO * min(len(trechos[i]), len(trechos[j])) * 0.6:
                continue
            a, b = f["palavras"], g["palavras"]
            if min(len(a), len(b)) < SEMELHANCA_FUNCAO * max(len(a), len(b)):
                continue
            razao = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
            if razao >= SEMELHANCA_FUNCAO:
                pai[raiz_de(j)] = raiz_de(i)
                razoes[(i, j)] = razao
    componentes = defaultdict(list)
    for i in range(len(funcoes)):
        componentes[raiz_de(i)].append(i)
    grupos = []
    for indices in componentes.values():
        if len(indices) < 2:
            continue
        membros = sorted((funcoes[i] for i in indices), key=lambda f: (f["rel"], f["linha"]))
        if len({f["rel"] for f in membros}) < 2:
            continue
        idx = set(indices)
        menor = min([r for (a, b), r in razoes.items() if a in idx and b in idx] or [1.0])
        iguais = len({f["hash"] for f in membros}) == 1
        grupos.append({
            "tipo": "funcao", "chave": membros[0]["nome"],
            "rotulo": "%s — %s" % (membros[0]["nome"],
                                    "idênticas" if iguais else "parecidas ≥ %.2f" % menor),
            "membros": [(f["id"], "%s:%d %s (%d linhas)" % (
                f["rel"], f["linha"], ("%s.%s" % (f["classe"], f["nome"])) if f["classe"] else f["nome"],
                f["linhas"])) for f in membros]})
    return sorted(grupos, key=lambda g: g["membros"][0][0])


# -- constantes e coleções -----------------------------------------------------------------
def _literal(no):
    try:
        return True, ast.literal_eval(no)
    except (ValueError, TypeError, SyntaxError, MemoryError, RecursionError):
        return False, None


def _trivial(valor):
    if valor is None or isinstance(valor, bool):
        return True
    if isinstance(valor, (int, float)):
        return valor in (0, 1, -1)
    return not valor


def _longo(valor):
    return (isinstance(valor, str) and len(valor) >= MIN_CHARS_TEXTO) or (
        isinstance(valor, (list, tuple, set, frozenset, dict)) and len(valor) >= MIN_ITENS_COLECAO)


def _canonico(valor):
    if isinstance(valor, (set, frozenset)):
        return repr(sorted(valor, key=repr))
    return repr(valor)


def _constantes_do_arquivo(arvore):
    """``(nome, valor)`` das CONSTANTES literais do módulo e das classes."""
    pendentes = list(arvore.body)
    for no in pendentes:
        if isinstance(no, ast.ClassDef):
            pendentes.extend(no.body)
            continue
        if isinstance(no, ast.Assign) and len(no.targets) == 1 and isinstance(no.targets[0], ast.Name):
            nome, valor = no.targets[0].id, no.value
        elif isinstance(no, ast.AnnAssign) and isinstance(no.target, ast.Name) and no.value is not None:
            nome, valor = no.target.id, no.value
        else:
            continue
        if _CONST_RE.match(nome):
            ok, v = _literal(valor)
            if ok and not _trivial(v):
                yield nome, v, no.lineno


def _eh_dominio(no):
    """``[(campo, operador, valor), ...]``: domínio de Odoo, não é coleção para consolidar."""
    elementos = [e for e in no.elts if not (isinstance(e, ast.Constant) and e.value in ("&", "|", "!"))]
    if not elementos:
        return False
    for e in elementos:
        if not (isinstance(e, (ast.Tuple, ast.List)) and len(e.elts) == 3
                and isinstance(e.elts[1], ast.Constant) and e.elts[1].value in _OPERADORES):
            return False
    return True


def _selecao(valor):
    """Chaves de uma seleção ``[(chave, rótulo), ...]`` (≥ MIN_ITENS_COLECAO) ou ``None``."""
    if (isinstance(valor, (list, tuple)) and len(valor) >= MIN_ITENS_COLECAO
            and all(isinstance(i, (list, tuple)) and len(i) == 2
                    and all(isinstance(x, str) for x in i) for i in valor)):
        return [i[0] for i in valor]
    return None


def _colecoes_do_arquivo(arvore):
    """``(chave, rotulo, linha)`` das listas/tuplas/conjuntos/dicionários literais (≥ 3 itens) que são
    atribuídos a um nome ou campo, ou passados a ``fields.Selection``; seleção vale pelas chaves."""
    achados = []

    def considerar(no):
        if not isinstance(no, (ast.List, ast.Tuple, ast.Set, ast.Dict)):
            return False
        itens = no.keys if isinstance(no, ast.Dict) else no.elts
        if len(itens) < MIN_ITENS_COLECAO:
            return False
        if not isinstance(no, ast.Dict) and _eh_dominio(no):
            return False
        ok, valor = _literal(no)
        if not ok:
            return False
        chaves = _selecao(valor)
        if chaves is not None:
            achados.append(("sel:" + _hash(repr(sorted(chaves))), "seleção %s" % chaves, no.lineno))
        else:
            achados.append(("col:" + _hash(_canonico(valor)), "coleção %s" % _canonico(valor)[:70], no.lineno))
        return True

    def visita(no, cima_ok):
        if isinstance(no, (ast.Assign, ast.AnnAssign)):
            alvos = no.targets if isinstance(no, ast.Assign) else [no.target]
            nomes = [a.id if isinstance(a, ast.Name) else getattr(a, "attr", "") for a in alvos]
            if any(n in ("_inherit", "_order", "_rec_name", "__all__", "_sql_constraints") for n in nomes):
                return
            if no.value is not None and considerar(no.value):
                return
        if isinstance(no, ast.Call):
            f = no.func
            eh_selecao = isinstance(f, ast.Attribute) and f.attr == "Selection"
            if eh_selecao and no.args and considerar(no.args[0]):
                pass
            for kw in no.keywords:
                if kw.arg in ("selection", "selection_add") and considerar(kw.value):
                    pass
        for filho in ast.iter_child_nodes(no):
            visita(filho, False)

    visita(arvore, False)
    return achados


def constantes_duplicadas(raiz):
    """Constantes de mesmo nome em 2+ arquivos (valor igual, ou valor longo que já divergiu = "VALORES
    DIFERENTES") e coleções/seleções literais repetidas. Valor curto diferente é ajuste local."""
    from collections import defaultdict
    import difflib
    por_nome = defaultdict(list)
    por_colecao = defaultdict(list)
    for rel, arvore in _fontes_da_suite(raiz):
        for nome, valor, linha in _constantes_do_arquivo(arvore):
            por_nome[nome].append((rel, linha, valor))
        for chave, rotulo, linha in _colecoes_do_arquivo(arvore):
            por_colecao[(chave, rotulo)].append((rel, linha))
    grupos = []
    for nome, sitios in por_nome.items():
        if len({s[0] for s in sitios}) < 2:
            continue
        por_valor = defaultdict(list)
        for s in sitios:
            por_valor[_canonico(s[2])].append(s)
        for valor, ss in por_valor.items():
            if len({s[0] for s in ss}) >= 2:
                grupos.append({
                    "tipo": "constante", "chave": "%s=%s" % (nome, _hash(valor)),
                    "rotulo": "%s — = %s" % (nome, valor[:60]),
                    "membros": [("%s:%s" % (s[0], nome), "%s:%d" % (s[0], s[1])) for s in
                                sorted(ss, key=lambda s: (s[0], s[1]))]})
        longos = [s for s in sitios if _longo(s[2])]
        if len(por_valor) > 1 and len({s[0] for s in longos}) >= 2 and any(
                difflib.SequenceMatcher(None, _canonico(a[2]), _canonico(b[2])).ratio() >= SEMELHANCA_VALOR
                for i, a in enumerate(longos) for b in longos[i + 1:]
                if a[0] != b[0] and _canonico(a[2]) != _canonico(b[2])):
            grupos.append({
                "tipo": "constante", "chave": "%s~diferentes" % nome,
                "rotulo": "%s — VALORES DIFERENTES" % nome,
                "membros": [("%s:%s" % (s[0], nome), "%s:%d" % (s[0], s[1])) for s in
                            sorted(longos, key=lambda s: (s[0], s[1]))]})
    for (chave, rotulo), sitios in por_colecao.items():
        if len(sitios) >= 2:
            grupos.append({
                "tipo": "colecao", "chave": chave, "rotulo": rotulo,
                "membros": [(s[0], "%s:%d" % (s[0], s[1])) for s in sorted(sitios)]})
    return sorted(grupos, key=lambda g: (_ORDEM_TIPO[g["tipo"]], g["chave"]))


# -- textos --------------------------------------------------------------------------------
def _textos_python(arvore):
    """``(texto, linha)`` dos literais de ``_()``, ``_lt()`` e ``self.env._()``."""
    for no in ast.walk(arvore):
        if not (isinstance(no, ast.Call) and no.args):
            continue
        f = no.func
        nome = f.id if isinstance(f, ast.Name) else (f.attr if isinstance(f, ast.Attribute) else "")
        if nome not in ("_", "_lt"):
            continue
        primeiro = no.args[0]
        if isinstance(primeiro, ast.Constant) and isinstance(primeiro.value, str):
            yield " ".join(primeiro.value.split()), primeiro.lineno


def _textos_xml(caminho):
    import xml.etree.ElementTree as ET
    try:
        raiz = ET.parse(caminho).getroot()
    except (ET.ParseError, OSError, UnicodeError):
        return
    pendentes = [raiz]
    for no in pendentes:
        if not isinstance(no.tag, str) or no.tag in _TAGS_SEM_TEXTO:
            continue
        for atributo in _ATRIBUTOS_TEXTO:
            if no.get(atributo):
                yield " ".join(no.get(atributo).split()), "%s@%s" % (no.tag, atributo)
        if no.tag != "field" or (no.get("name") in _CAMPOS_TEXTO and not len(no)):
            if no.text and not (no.tag == "field" and no.get("name") not in _CAMPOS_TEXTO):
                yield " ".join(no.text.split()), no.tag
        for filho in no:
            if filho.tail:
                yield " ".join(filho.tail.split()), no.tag
            pendentes.append(filho)


def textos_duplicados(raiz):
    """Textos de tela/mensagem com ≥ MIN_CHARS_TEXTO caracteres em 2+ lugares (Python e XML juntos)."""
    from collections import defaultdict
    achados = defaultdict(list)

    def guardar(texto, rel, onde):
        if (len(texto) >= MIN_CHARS_TEXTO and "{{" not in texto and "${" not in texto
                and "t-esc" not in texto):
            achados[texto].append((rel, onde))

    for rel, arvore in _fontes_da_suite(raiz):
        for texto, linha in _textos_python(arvore):
            guardar(texto, rel, str(linha))
    for caminho, rel in _arquivos_da_suite(raiz, ".xml"):
        for texto, onde in _textos_xml(caminho):
            guardar(texto, rel, onde)
    grupos = []
    for texto, sitios in achados.items():
        if len(sitios) >= 2:
            grupos.append({
                "tipo": "texto", "chave": _hash(texto), "rotulo": '"%s"' % (
                    texto if len(texto) <= 90 else texto[:87] + "..."),
                "membros": [(rel, "%s:%s" % (rel, onde)) for rel, onde in sorted(sitios)]})
    return sorted(grupos, key=lambda g: g["chave"])


def duplicacoes(raiz):
    """Todos os grupos de duplicação, do mais pesado (função) ao mais leve (texto)."""
    return funcoes_duplicadas(raiz) + constantes_duplicadas(raiz) + textos_duplicados(raiz)


# -- linha de base -------------------------------------------------------------------------
def _linha_do_grupo(g):
    return "%s\t%s\t%s" % (g["tipo"], g["chave"], " | ".join(sorted(m[0] for m in g["membros"])))


def gravar_linha_de_base(raiz, caminho=LINHA_DE_BASE):
    grupos = duplicacoes(raiz)
    linhas = sorted(_linha_do_grupo(g) for g in grupos)
    with open(caminho, "w", encoding="utf-8", newline="\n") as arquivo:
        arquivo.write("# Linha de base de duplicação (gz_base/lint.py --gravar-linha-de-base).\n"
                      "# tipo<TAB>chave<TAB>membros. Só deve DESCER: pague a dívida e regrave.\n")
        arquivo.write("\n".join(linhas) + "\n")
    return len(grupos)


def ler_linha_de_base(caminho=LINHA_DE_BASE):
    """``[(tipo, chave, Counter(membros))]`` da linha de base (vazio se o arquivo não existe)."""
    from collections import Counter
    saida = []
    if os.path.isfile(caminho):
        with open(caminho, encoding="utf-8") as arquivo:
            for linha in arquivo:
                linha = linha.rstrip("\n")
                if linha and not linha.startswith("#"):
                    tipo, chave, membros = linha.split("\t")
                    saida.append((tipo, chave, Counter(membros.split(" | "))))
    return saida


def duplicacoes_novas(grupos, base):
    """Grupos de hoje que NÃO cabem em nenhum grupo da base (mesmo tipo; mesma chave, exceto função):
    grupo novo, ou grupo velho que ganhou mais uma cópia."""
    from collections import Counter
    novos = []
    for g in grupos:
        membros = Counter(m[0] for m in g["membros"])
        if not any(t == g["tipo"] and (t == "funcao" or c == g["chave"]) and not (membros - cm)
                   for t, c, cm in base):
            novos.append(g)
    return novos


def _imprimir_grupos(grupos, prefixo=""):
    for n, g in enumerate(grupos, 1):
        modulos = {m[0].split("/")[0] for m in g["membros"]}
        print("%s[%d] %s %s%s" % (prefixo, n, g["tipo"], g["rotulo"],
                                 "  (atravessa módulos: %s)" % ", ".join(sorted(modulos))
                                 if len(modulos) > 1 else "  (dentro de %s)" % next(iter(modulos))))
        for _id, onde in g["membros"]:
            print("%s      %s" % (prefixo, onde))


def _resumo(grupos):
    n = {t: sum(1 for g in grupos if g["tipo"] == t) for t in _ORDEM_TIPO}
    return "%d grupo(s) — %d função(ões), %d constante(s), %d coleção(ões), %d texto(s)" % (
        len(grupos), n["funcao"], n["constante"], n["colecao"], n["texto"])


def _caminho_opcional(args, opcao):
    i = args.index(opcao)
    if i + 1 < len(args) and not args[i + 1].startswith("--"):
        return args[i + 1]
    return LINHA_DE_BASE


# ── linha de comando ─────────────────────────────────────────────────────────────────────────
def _main(argv):
    if not argv:
        print(__doc__)
        return 2
    raiz, resto = argv[0], argv[1:]
    if "--gravar-linha-de-base" in resto:
        n = gravar_linha_de_base(raiz, _caminho_opcional(resto, "--gravar-linha-de-base"))
        print("linha de base gravada: %d grupo(s)" % n)
        return 0
    if "--linha-de-base" in resto:
        grupos = duplicacoes(raiz)
        base = ler_linha_de_base(_caminho_opcional(resto, "--linha-de-base"))
        novos = duplicacoes_novas(grupos, base)
        print("duplicação conhecida (dívida, não trava): %s" % _resumo(grupos))
        if novos:
            print("\nDUPLICAÇÃO NOVA (fora da linha de base): %d grupo(s)" % len(novos))
            _imprimir_grupos(novos, "  ")
        print("duplicação nova: %d grupo(s)" % len(novos))
        return 1 if novos else 0
    if "--duplicacao" in resto:
        grupos = duplicacoes(raiz)
        _imprimir_grupos(grupos)
        print("duplicação: %s" % _resumo(grupos))
        return 0
    so_docs = "--docs" in resto
    modulos = modulos_da_suite(raiz)
    problemas = [p for _nome, caminho in modulos for p in versao_x_changelog(caminho)]
    print("versão × CHANGELOG: %s problema(s)" % len(problemas))
    for problema in problemas:
        print("  " + problema)
    if not so_docs:
        principais = {nome for nome, _c in modulos_da_suite(raiz, pontes=False)}
        print("\n%-34s %9s %9s %11s" % ("módulo", "data UTC", "except", "acoplamento"))
        for nome, caminho in modulos:
            print("%-34s %9d %9d %11s" % (
                nome, len(datas_utc(caminho)), len(excepts_sem_savepoint(caminho)),
                len(acoplamentos_escondidos(caminho)) if nome in principais else "ponte"))
    return 1 if problemas else 0


if __name__ == "__main__":
    sys.exit(_main(sys.argv[1:]))

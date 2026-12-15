# -*- coding: utf-8 -*-
"""Verificadores estáticos da suíte (pacote B3, 12/11/2026; ARQ-1, ARQ-2, ARQ-3).

Puros: só a biblioteca padrão (``ast``), sem Odoo — o mesmo arquivo serve ao teste
(``gz_base/tests/test_b3_catracas.py``) e à linha de comando, sem servidor::

    python3 -I gz_base/lint.py <pasta_da_suite>            # contagem por módulo + versão × CHANGELOG
    python3 -I gz_base/lint.py <pasta_da_suite> --docs     # só versão × CHANGELOG (sai 1 se houver)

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


# ── linha de comando ─────────────────────────────────────────────────────────────────────────
def _main(argv):
    if not argv:
        print(__doc__)
        return 2
    raiz, so_docs = argv[0], "--docs" in argv[1:]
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

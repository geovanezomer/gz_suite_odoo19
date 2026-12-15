# -*- coding: utf-8 -*-
"""Bibliotecas Python de terceiros que a suíte importa — a lista única (ARQ-5, pacote B, 12/11/2026).

O defeito
---------
O ``gz_sign`` (selo PAdES), o ``gz_rh_clts_pjs`` (leitura do holerite em PDF), a DANFSE/DANFE local
(``gz_emissao_notas_focus``, ``gz_mcp``) e o documento da emissão rápida importam bibliotecas que o
Odoo não traz, dentro de ``try/except ImportError`` — de propósito, para não impedir a instalação
(os manifestos não as põem em ``external_dependencies``). Sem a biblioteca, a função some em
silêncio: ninguém lê o log do ``-u`` procurando uma linha INFO.

A lista
-------
:data:`DA_SUITE` é a fonte; ``_deploy/requirements-gz.txt`` repete os mesmos requisitos (o teste
``gz_base/tests/test_b3_bibliotecas.py`` confere que concordam, e que nenhum módulo da suíte importa
biblioteca de terceiros fora desta lista e da do Odoo). Ao subir o servidor, o
``gz.extensivel._register_hook`` escreve um WARNING para cada biblioteca que falta a um módulo
INSTALADO, com o comando de instalação. Os manifestos não mudam.

Uso num módulo, para o erro dizer o que instalar::

    from odoo.addons.gz_base.bibliotecas import instrucao
    raise UserError(instrucao("pdfminer"))
"""
import ast
import importlib
import importlib.util
import os
import sys

#: Módulos importáveis que o próprio Odoo 19 traz (``requirements.txt`` e o pacote .deb) e que a
#: suíte usa. ``pypdf``/``PyPDF2``: o Odoo 19 traz um dos dois conforme o Python (3.13+ ``pypdf``).
DO_ODOO = frozenset({
    "PIL", "PyPDF2", "pypdf", "babel", "cryptography", "dateutil", "docutils", "freezegun",
    "jinja2", "lxml", "markupsafe", "openpyxl", "psycopg2", "pytz", "qrcode", "reportlab",
    "requests", "stdnum", "urllib3", "werkzeug", "xlsxwriter", "zeep", "asn1crypto", "OpenSSL",
    "num2words", "polib", "psutil",
})

#: Trazidas por uma biblioteca de :data:`DA_SUITE` (não se instalam à parte).
INDIRETAS = frozenset({
    "pyhanko_certvalidator",  # dependência do pyHanko (os testes do gz_sign a usam)
})

#: Da suíte: módulo importável -> (requisito pip, módulos que usam, o que deixa de funcionar).
#: A versão é a de ``_deploy/requirements-gz.txt`` (a origem de cada uma está lá).
DA_SUITE = {
    "pyhanko": ("pyHanko==0.21.0", "gz_sign",
                "o selo PAdES do PDF assinado"),
    "pdfminer": ("pdfminer.six==20251107", "gz_rh_clts_pjs",
                 "a leitura do holerite em PDF"),
    "brazilfiscalreport": ("brazilfiscalreport[danfse]==1.1.0", "gz_emissao_notas_focus, gz_mcp",
                           "a DANFSE e a DANFE geradas a partir do XML"),
    "pydantic": ("pydantic==2.14.3", "gz_mcp",
                 "o schema JSON das ferramentas do assistente"),
    "mcp": ("mcp==1.30.0", "gz_mcp",
            "a instalação e a atualização do gz_mcp (external_dependencies)"),
    "erpbrasil": ("erpbrasil.base>=2.4", "gz_emissao_rapida",
                  "a validação do CNPJ/CPF do documento da emissão rápida"),
}

#: O que se procura no disco para dizer que a biblioteca está lá (o pacote raiz pode existir vazio).
_SONDA = {"pyhanko": "pyhanko.sign", "pdfminer": "pdfminer.high_level",
          "erpbrasil": "erpbrasil.base"}


def instrucao(modulo):
    """Mensagem acionável para quando *modulo* não importa."""
    requisito, quem, funcao = DA_SUITE[modulo]
    return (
        "A biblioteca Python '%(mod)s' não está instalada neste servidor. Sem ela, %(quem)s perde "
        "%(funcao)s. Instale com: pip install '%(req)s' (ou pip install -r "
        "_deploy/requirements-gz.txt) no ambiente do Odoo e reinicie." % {
            "mod": modulo, "quem": quem, "funcao": funcao, "req": requisito})


def consumidores(modulo):
    """Módulos da suíte que usam a biblioteca *modulo*."""
    return [nome.strip() for nome in DA_SUITE[modulo][1].split(",")]


def disponivel(modulo, importar=False):
    """True quando *modulo* está lá. Sem ``importar``, só procura no disco (barato, ao subir)."""
    alvo = _SONDA.get(modulo, modulo)
    try:
        if not importar:
            return importlib.util.find_spec(alvo) is not None
        importlib.import_module(alvo)
    except (ImportError, ValueError):
        return False
    return True


def faltando(importar=False):
    """``[(modulo, instrucao)]`` das bibliotecas da suíte ausentes."""
    return [(m, instrucao(m)) for m in sorted(DA_SUITE) if not disponivel(m, importar)]


def requisitos_do_arquivo(caminho):
    """Linhas de requisito (sem comentário) de um requirements.txt."""
    saida = []
    with open(caminho, encoding="utf-8") as arquivo:
        for linha in arquivo:
            linha = linha.split("#", 1)[0].strip()
            if linha:
                saida.append(linha.replace(" ", ""))
    return saida


def _nomes_importados(caminho):
    try:
        with open(caminho, encoding="utf-8") as arquivo:
            arvore = ast.parse(arquivo.read())
    except (SyntaxError, UnicodeDecodeError):
        return
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            for alias in no.names:
                yield no.lineno, alias.name.split(".")[0]
        elif isinstance(no, ast.ImportFrom) and no.level == 0 and no.module:
            yield no.lineno, no.module.split(".")[0]


def importacoes_nao_declaradas(pastas):
    """``"arquivo:linha: nome"`` de cada import de terceiros, nos módulos de *pastas* (testes
    inclusive), que não é da biblioteca padrão, do Odoo, de :data:`INDIRETAS` nem de
    :data:`DA_SUITE`. Biblioteca nova entra pela porta da frente: aqui e no requirements-gz.txt."""
    conhecidos = set(sys.stdlib_module_names) | DO_ODOO | INDIRETAS | set(DA_SUITE) | {"odoo"}
    achados = []
    for pasta in pastas:
        # pastas e arquivos do próprio módulo importados como pacote de topo contam como internos
        locais, fontes = set(), []
        for raiz, dirs, arquivos in os.walk(pasta):
            dirs[:] = [d for d in dirs if d != "__pycache__"]
            locais.update(dirs)
            locais.update(n[:-3] for n in arquivos if n.endswith(".py"))
            fontes.extend(os.path.join(raiz, n) for n in arquivos if n.endswith(".py"))
        for caminho in sorted(fontes):
            for linha, nome_mod in _nomes_importados(caminho) or ():
                if nome_mod in conhecidos or nome_mod in locais or nome_mod.startswith("gz_"):
                    continue
                achados.append("%s:%s: %s" % (os.path.relpath(caminho, os.path.dirname(pasta)),
                                              linha, nome_mod))
    return achados

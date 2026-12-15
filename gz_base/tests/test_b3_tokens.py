# -*- coding: utf-8 -*-
"""UX-7 (pacote B, 12/11/2026): uma fonte só para os tokens do visual teal.

Até a 19.0.2.5.0 os `--cv-*`/`--gz-*` estavam copiados à mão em três módulos — Gestão de Contratos
(`gz_portal_recepcao/static/src/css/area.css`), caixa (`gz_clinica_caixa/.../caixa.scss`) e emissão
rápida (`gz_emissao_rapida/.../emissao.css`). A fonte agora é `gz_base/static/src/css/`:

* `tokens_convsul.css` — o tema claro (o único do caixa e da emissão);
* `tokens_convsul_escuro.css` — o escuro (sistema e escolha gravada), só da Gestão.

Sem `color-scheme` e sem seletor de componente: o arquivo claro entra também no backend (caixa) e não
pode mudar nada do Odoo além de declarar variáveis.

**Zero diferença de cor.** `ANTES_*` são os valores que o caixa e a emissão declaravam no commit
94b7be8 (copiados dos arquivos, não da fonte nova): cada um tem de sair igual da fonte única.

**A Gestão continua com o bloco de tokens no `area.css`** (o portão estático
`qa/estatico_area.py` exige os tokens lá: tema, contraste, "cor só no area.css"). Até o portão ler o
`gz_base`, o `area.css` é ESPELHO conferido aqui: todo token da fonte tem o mesmo valor lá, nos dois
temas. Divergiu = reprova.

Falha na 19.0.2.5.0: a fonte não existia e o caixa/emissão declaravam os tokens.
"""
import ast
import pathlib
import re

from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged

FONTE_CLARO = "gz_base/static/src/css/tokens_convsul.css"
FONTE_ESCURO = "gz_base/static/src/css/tokens_convsul_escuro.css"
ESPELHO = "gz_portal_recepcao/static/src/css/area.css"

#: gz_clinica_caixa/static/src/scss/caixa.scss no 94b7be8 (bloco `.o_gz_caixa`)
ANTES_CAIXA = {
    "--cv-fundo": "#f4f8f9", "--cv-superficie": "#ffffff", "--cv-superficie-2": "#eef6f7",
    "--cv-tinta": "#17363a", "--cv-texto-2": "#4f6a6e", "--cv-borda": "#cfe0e2",
    "--cv-borda-forte": "#5f8a8f", "--cv-acao": "#1b6f78", "--cv-sobre-acao": "#ffffff",
    "--cv-matiz": "#dcefef", "--cv-ok": "#1d6b3a", "--cv-perigo": "#b42318",
    "--cv-perigo-fundo": "#fde8e6", "--cv-verde-botao": "#1d7a45",
    "--cv-veu": "rgba(10, 25, 28, .45)", "--cv-raio-s": "8px", "--cv-raio-m": "10px",
    "--cv-raio-l": "12px",
    "--gz-fonte": '"Montserrat", system-ui, -apple-system, "Segoe UI", Roboto, Arial, sans-serif',
    "--gz-texto-campo": "16px", "--gz-alvo": "44px",
}
#: gz_emissao_rapida/static/src/css/emissao.css no 94b7be8 (bloco `:root`)
ANTES_EMISSAO = {
    "--cv-fundo": "#f4f8f9", "--cv-superficie": "#ffffff", "--cv-tinta": "#17363a",
    "--cv-texto-2": "#4f6a6e", "--cv-borda": "#cfe0e2", "--cv-borda-forte": "#5f8a8f",
    "--cv-acao": "#1b6f78", "--cv-sobre-acao": "#ffffff", "--cv-sobre-fixo": "#ffffff",
    "--cv-matiz": "#dcefef", "--cv-ok": "#1d6b3a", "--cv-ok-fundo": "#e3f4ea",
    "--cv-atencao": "#7a4300", "--cv-atencao-fundo": "#fff1dc", "--cv-perigo": "#b42318",
    "--cv-perigo-fundo": "#fde8e6",
    "--gz-fonte": '"Montserrat", system-ui, -apple-system, "Segoe UI", Roboto, Arial, sans-serif',
    "--gz-alvo": "44px",
}

_COMENTARIO = re.compile(r"/\*.*?\*/|(?<!:)//[^\n]*", re.S)
_DECLARA_TOKEN = re.compile(r"(?<![\w-])(--(?:cv|gz)-[\w-]+)\s*:")


def _raiz():
    return pathlib.Path(get_module_path("gz_base")).parent


def _ler(relativo):
    return (_raiz() / relativo).read_text(encoding="utf-8")


def blocos(css):
    """[(contexto, seletor, {propriedade: valor})] — `contexto` = os @media abertos, juntos."""
    css = _COMENTARIO.sub("", css)
    saida, pilha, inicio, i = [], [], 0, 0
    while i < len(css):
        if css[i] == "{":
            seletor = " ".join(css[inicio:i].split())
            if seletor.startswith("@"):
                pilha.append(seletor)
                i = inicio = i + 1
                continue
            fim = css.index("}", i)
            valores = {}
            for parte in css[i + 1:fim].split(";"):
                nome, dois_pontos, valor = parte.partition(":")
                if dois_pontos and nome.strip():
                    valores[nome.strip()] = " ".join(valor.split())
            saida.append((" ".join(pilha), seletor, valores))
            i = inicio = fim + 1
            continue
        if css[i] == "}":
            pilha.pop()
            inicio = i + 1
        elif css[i] == ";":
            inicio = i + 1
        i += 1
    return saida


def temas(css):
    """(claro, escuro do sistema, escuro escolhido): {token: valor} dos blocos de `:root`."""
    claro, sistema, escolha = {}, {}, {}
    for contexto, seletor, valores in blocos(css):
        contexto = contexto.replace(" ", "")
        if seletor == ":root" and not contexto:
            claro.update(valores)
        elif seletor == ':root:not([data-tema="claro"])' and "prefers-color-scheme:dark" in contexto:
            sistema.update(valores)
        elif seletor == ':root[data-tema="escuro"]' and "prefers-color-scheme" not in contexto:
            escolha.update(valores)
    return claro, sistema, escolha


@tagged("post_install", "-at_install", "gz_base", "gz_b3")
class TestTokensNumaFonteSo(TransactionCase):

    def test_fonte_so_declara_variaveis(self):
        """Entra no backend: nada além de `--*` (nem `color-scheme`, nem componente)."""
        for relativo in (FONTE_CLARO, FONTE_ESCURO):
            for _contexto, seletor, valores in blocos(_ler(relativo)):
                self.assertIn(seletor, (":root", ':root:not([data-tema="claro"])',
                                        ':root[data-tema="escuro"]'), relativo)
                self.assertEqual([p for p in valores if not p.startswith("--")], [],
                                 "%s %s: só variáveis" % (relativo, seletor))
        claro, sistema, escolha = temas(_ler(FONTE_CLARO))
        self.assertTrue(claro)
        self.assertEqual((sistema, escolha), ({}, {}), "o escuro mora no arquivo do escuro")
        _claro, sistema, escolha = temas(_ler(FONTE_ESCURO))
        self.assertTrue(sistema)
        self.assertEqual(sistema, escolha, "os dois blocos do escuro são iguais")
        self.assertEqual(sorted(set(sistema) - set(claro)), [], "o escuro só redefine o que o claro tem")

    def test_zero_diferenca_de_cor(self):
        claro, _s, _e = temas(_ler(FONTE_CLARO))
        for rotulo, antes in (("caixa", ANTES_CAIXA), ("emissão", ANTES_EMISSAO)):
            diferentes = {token: (valor, claro.get(token)) for token, valor in antes.items()
                          if claro.get(token) != valor}
            self.assertEqual(diferentes, {}, "%s: token antes → na fonte única" % rotulo)

    def test_caixa_e_emissao_usam_a_fonte(self):
        caixa = _ler("gz_clinica_caixa/static/src/scss/caixa.scss")
        emissao = _ler("gz_emissao_rapida/static/src/css/emissao.css")
        for rotulo, texto in (("caixa.scss", caixa), ("emissao.css", emissao)):
            self.assertEqual(_DECLARA_TOKEN.findall(_COMENTARIO.sub("", texto)), [],
                             "%s ainda declara token: a fonte é o gz_base" % rotulo)
        manifesto = ast.literal_eval(_ler("gz_clinica_caixa/__manifest__.py"))
        backend = manifesto["assets"]["web.assets_backend"]
        self.assertIn(FONTE_CLARO, backend)
        self.assertLess(backend.index(FONTE_CLARO),
                        backend.index("gz_clinica_caixa/static/src/scss/caixa.scss"))
        self.assertNotIn(FONTE_ESCURO, backend, "o caixa não tem tema escuro")
        template = _ler("gz_emissao_rapida/views/gz_emissao_templates.xml")
        self.assertIn('href="/%s"' % FONTE_CLARO, template)
        self.assertLess(template.index("/" + FONTE_CLARO),
                        template.index("/gz_emissao_rapida/static/src/css/emissao.css"))
        self.assertNotIn(FONTE_ESCURO, template)
        self.assertIn("gz_base", ast.literal_eval(_ler("gz_emissao_rapida/__manifest__.py"))["depends"])

    def test_gestao_e_espelho_conferido(self):
        if not (_raiz() / ESPELHO).is_file():
            self.skipTest("gz_portal_recepcao fora desta instalação")
        fonte_claro, _s, _e = temas(_ler(FONTE_CLARO))
        _c, fonte_sistema, fonte_escolha = temas(_ler(FONTE_ESCURO))
        claro, sistema, escolha = temas(_ler(ESPELHO))
        for rotulo, fonte, espelho in (("claro", fonte_claro, claro),
                                       ("escuro do sistema", fonte_sistema, sistema),
                                       ("escuro escolhido", fonte_escolha, escolha)):
            diferentes = {t: (v, espelho.get(t)) for t, v in fonte.items() if espelho.get(t) != v}
            self.assertEqual(diferentes, {}, "area.css (%s) divergiu da fonte do gz_base" % rotulo)

    def test_nenhuma_copia_nova(self):
        """Fora da fonte e do espelho conferido, nenhum CSS da suíte declara `--cv-*`."""
        from odoo.addons.gz_base import lint
        copias = []
        for nome, caminho in lint.modulos_da_suite(str(_raiz())):
            for arquivo in sorted(pathlib.Path(caminho).rglob("*")):
                if arquivo.suffix not in (".css", ".scss"):
                    continue
                relativo = str(arquivo.relative_to(_raiz()))
                if relativo in (FONTE_CLARO, FONTE_ESCURO, ESPELHO):
                    continue
                texto = _COMENTARIO.sub("", arquivo.read_text(encoding="utf-8", errors="replace"))
                if re.search(r"(?<![\w-])--cv-[\w-]+\s*:", texto):
                    copias.append(relativo)
        self.assertEqual(copias, [], "tokens --cv-* só no gz_base (use a fonte única)")

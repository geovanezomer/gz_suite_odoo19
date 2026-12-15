# -*- coding: utf-8 -*-
"""Obra 0811 (T0, parecer ODO §10): os ganchos que a troca do visual NÃO pode quebrar. Passam no
código de hoje e têm de continuar passando depois de cada lote de tela.

1. As páginas da área (as 4 abas, a busca com resultado, as fichas, os atos, Contrato novo,
   Relatório, Auditoria, Cancelamento e Saída) sem estilo nem script embutido — a CSP da área
   (`style-src 'self'; script-src 'self'`) recusa calada, e o teste de navegador não vê (ODO-9) —
   e todo CSS/JS do módulo com `?v=<versão do manifesto>` (nas telas de `VERSAO_SOBRESCRITA`,
   defeito de hoje, só se exige o `?v=`; a versão certa é a falha esperada de
   `test_versao_dos_estaticos_nas_telas_de_ato`).
2. Os estáticos: CSS sem `@import`, sem recurso de fora, sem fonte em `data:` e com as chaves
   fechadas; JS sem estilo embutido.
3. Os templates do módulo sem ler registro (`request.`, `env`, `.sudo(`, `t-field`, `t-raw`,
   `t-esc`): a página é renderizada como o usuário PORTAL, de ACL zero (ODO §7.3).
4. ODO-4: nada vem marcado no checklist — o Odoo 19 escreve `checked="True"`; a guarda antiga
   (`checked="checked"`) não via nada.
5. ODO-5: a busca não mostra o cadastro de outra unidade (nome, CPF, UC) em lugar nenhum da
   página (sem depender de classe), e a mesma busca, na unidade dele, acha (o teste não passa por
   vazio).
6. Os ajudantes do `comum.py` leem o mesmo formulário com a marcação mudada e com a casca nova
   (formulários com token antes do `main#gz-conteudo`).

Rodar: --test-tags gz_up_0811
"""
import contextlib
import logging
import os
import re
from urllib.parse import parse_qs, urlsplit

from lxml import etree

from odoo.modules.module import get_manifest
from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tools import file_path

from .comum import (AREA, ATO, CSRF, FORM_CONFIRMAR, FORM_PADRAO, VERSAO, CenarioRecepcao,
                    arvore, campos, conteudo, formulario)

_logger = logging.getLogger(__name__)

MODULO = "gz_portal_recepcao"
ESTATICO = "/%s/static/" % MODULO
#: fora da regra "sem registro" (ODO §10): o e-mail semanal ao gestor (vai por e-mail, fora da
#: área) e a página por token substituída (no layout do `gz_contratos_clinica`)
FORA_DA_REGRA_DO_REGISTRO = ("email_relatorio_semanal", "termos_substituida")
LE_REGISTRO = re.compile(r"\brequest\.|\benv\s*[\[.]|\.sudo\s*\(")
DIRETIVAS_PROIBIDAS = ("t-field", "t-raw", "t-esc")
CSS_PROIBIDO = (
    (re.compile(r"@import", re.I), "@import"),
    (re.compile(r"url\(\s*['\"]?\s*(?:https?:)?//", re.I), "recurso de fora (url(http…))"),
    (re.compile(r"data:\s*(?:font/|application/(?:x-)?font)", re.I),
     "fonte em data: (font-src 'self')"),
)
JS_PROIBIDO = (
    (re.compile(r"setAttribute\(\s*[\"'`]style[\"'`]"), 'setAttribute("style")'),
    # o brief (ODO §10) pede: a CSP deixa o CSSOM passar, mas a área não usa `cssText`
    (re.compile(r"\bcssText\b"), "cssText"),
    (re.compile(r"\.style\s*=\s*[\"'`]"), "texto atribuído a .style"),
    # o HTML montado no JS (innerHTML, insertAdjacentHTML, outerHTML) com estilo embutido
    (re.compile(r"\sstyle=\\?[\"']", re.I), "style= no HTML montado pelo JS"),
)
#: `<script>` sem `src` que não executa (dado, não código): a CSP não o barra
SCRIPT_DE_DADOS = ("application/json", "importmap")
#: as telas cujo CSS/JS sai com o `?v=` do ATO (o hash do pedido, ou vazio fora do "Para
#: conferir"), não o do manifesto: o `_gz_valores` (`controllers/area.py`) põe `versao=VERSAO`,
#: mas a `versao` do ato vem no `extra` e a sobrescreve (a ficha em `_gz_valores_pedido`, o
#: Corrigir em `_gz_corrigir_pagina`, o Devolver em `gz_rc_devolver`, o Editar em
#: `_gz_editar_valores`). Corrigido pelo L1b (versao_estaticos): ao corrigir, esvaziar esta lista
#: e tirar o `falha_esperada` do teste que a confere.
VERSAO_SOBRESCRITA = ("ficha do cadastro", "ficha da inclusão", "ficha esperando", "corrigir",
                      "devolver")
#: a única falha que o bloco esperado de `test_versao_dos_estaticos_nas_telas_de_ato` aceita
MENSAGEM_VERSAO_DO_ATO = "?v= do ato no lugar de"


@contextlib.contextmanager
def falha_esperada(teste, motivo, mensagem):
    """O `unittest.expectedFailure`, que o runner do Odoo 19 não trata (`odoo/tests/case.py`: o
    `_Outcome` não conhece `expecting_failure`, e a falha sairia vermelha), só em volta do bloco:
    aceita a falha cuja mensagem traz `mensagem` — qualquer outra sobe, vermelha — e reprova
    quando o bloco passa (quem corrigiu tira a marca)."""
    try:
        yield
    except AssertionError as erro:
        if mensagem not in str(erro):
            raise
        _logger.info("falha esperada (%s): %s", motivo, erro)
        return
    teste.fail("passou: tire a falha esperada (%s) e esvazie a lista que ela cobre" % motivo)


def problemas_de_csp(html):
    """O que a CSP da área recusaria calada (ODO-9): estilo, script e evento embutidos."""
    problemas = []
    for elemento in arvore(html).iter():
        if not isinstance(elemento.tag, str):   # comentário
            continue
        if elemento.tag == "style":
            problemas.append("<style> embutido")
        elif elemento.tag == "script" and not elemento.get("src") and (
                elemento.get("type") or "").strip().lower() not in SCRIPT_DE_DADOS:
            problemas.append("<script> embutido")
        for nome, texto in elemento.attrib.items():
            if nome == "style":
                problemas.append('<%s style="%s">' % (elemento.tag, texto))
            elif nome.startswith("on"):
                problemas.append("<%s %s=…> (evento embutido)" % (elemento.tag, nome))
            if texto.strip().lower().startswith("javascript:"):
                problemas.append('<%s %s="%s">' % (elemento.tag, nome, texto))
    return problemas


def problemas_de_versao(html, versao=None):
    """O CSS/JS do módulo sem `?v=<versao>` (o navegador guarda o estático por 7 dias). Sem
    `versao`, só exige que cada um tenha o `?v=` (as telas de `VERSAO_SOBRESCRITA`)."""
    enderecos = arvore(html).xpath(
        '//link[contains(concat(" ", normalize-space(@rel), " "), " stylesheet ")]/@href'
        ' | //script/@src')
    do_modulo = [url for url in enderecos if url.startswith(ESTATICO)]
    problemas = []
    for url in do_modulo:
        achado = parse_qs(urlsplit(url).query, keep_blank_values=True).get("v")
        if achado is None or (versao is not None and achado != [versao]):
            problemas.append("sem ?v=%s: %s" % (versao or "", url))
    for extensao in (".css", ".js"):
        if not any(urlsplit(url).path.endswith(extensao) for url in do_modulo):
            problemas.append("a página não carrega nenhum %s do módulo" % extensao)
    return problemas


def problemas_do_css(texto):
    """@import, recurso de fora, fonte em data: e chave sem par (comentários e textos à parte)."""
    sem_comentario = re.sub(r"/\*.*?\*/", "", texto, flags=re.S)
    problemas = [rotulo for regra, rotulo in CSS_PROIBIDO if regra.search(sem_comentario)]
    nivel = 0
    for chave in re.findall(r"[{}]", re.sub(r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'', '""',
                                            sem_comentario)):
        nivel += 1 if chave == "{" else -1
        if nivel < 0:
            problemas.append("chave fechada sem abrir")
            nivel = 0
    if nivel:
        problemas.append("%d chave(s) aberta(s) no fim" % nivel)
    return problemas


@tagged("post_install", "-at_install", "gz_up_0811", MODULO)
class TestGanchos0811(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls._montar_recepcao()

    def setUp(self):
        super().setUp()
        self.versao = get_manifest(MODULO)["version"]
        self.d1 = self.dados[self.u1.id]
        self._entrar(self.recep[self.u1.id])

    def _buscar(self, texto, token):
        # Q9 (obra 2811): o CPF ou a UC de UMA família só vai direto à ficha (303) — segue-se o
        # redirecionamento: a página que a recepcionista vê é a ficha
        resposta = self.url_open(AREA + "/buscar", data={"csrf_token": token, "q": texto})
        self.assertEqual(resposta.status_code, 200, self._erros(resposta.text))
        return resposta.text

    def _paginas(self):
        """(rótulo, caminho, a rota do formulário que prova que é a tela certa, ou None)."""
        cadastro, inclusao = self.d1["conferir_cadastro"], self.d1["conferir"]
        pedido = AREA + "/pedido/%d"
        paginas = [("lista: %s" % aba, AREA + "?aba=%s" % aba, None)
                   for aba in ("conferir", "esperando", "ligar", "resolvidos")]
        return paginas + [
            ("ficha do cadastro", pedido % cadastro.id, "/pedido/%d/aprovar" % cadastro.id),
            ("ficha da inclusão", pedido % inclusao.id, "/pedido/%d/aprovar" % inclusao.id),
            ("ficha esperando", pedido % self.d1["reassinatura"].id, None),
            ("algo não confere", pedido % cadastro.id + "/algo", None),
            ("pedir foto nova", pedido % cadastro.id + "/foto_nova", "/foto_nova"),
            ("não aprovar", pedido % cadastro.id + "/nao_aprovar", "/nao_aprovar"),
            ("corrigir", pedido % cadastro.id + "/corrigir", "/corrigir"),
            ("devolver", pedido % cadastro.id + "/devolver", "/devolver"),
            ("contrato novo", AREA + "/contrato/novo", "/contrato/novo"),
            ("relatório", AREA + "/relatorio", None),
            ("auditoria", AREA + "/auditoria", None),
            ("cancelamento", AREA + "/cancelamento", "/cancelamento"),
            # OP (25/11): o /saida sem pessoa vai ao "Alterar dependentes ou editar contrato"; a
            # tela de escolha continua com o `tipo` (o cartão do cadastro antigo sem CPF)
            ("saída", AREA + "/saida?tipo=exclusao", "/saida"),
            ("alterar", AREA + "/alterar", "/alterar"),
        ]

    def _abrir(self, caminho, rota):
        resposta = self._get(caminho)
        self.assertEqual(resposta.status_code, 200,
                         "%s: %s" % (caminho, self._erros(resposta.text)))
        if rota:
            self.assertTrue(conteudo(resposta.text).xpath(
                './/form[contains(@action, $rota)]', rota=rota), "%s sem o formulário" % caminho)
        return resposta.text

    # ── 1. CSP e ?v= nas páginas ────────────────────────────────────────
    def test_paginas_sem_estilo_nem_script_inline(self):
        for rotulo, caminho, rota in self._paginas():
            with self.subTest(pagina=rotulo):
                html = self._abrir(caminho, rota)
                # L1b: o `?v=` é o do manifesto em TODA página (o <head> usa `versao_estaticos`)
                problemas = problemas_de_csp(html) + problemas_de_versao(html, self.versao)
                self.assertEqual(problemas, [], caminho)
        with self.subTest(pagina="busca com resultado"):
            titular = self.d1["titular"]
            # pelo CPF: o nome na página é o do resultado (o campo da busca devolve o CPF)
            html = self._buscar(titular.vat, self._csrf(self._get(AREA).text))
            self.assertIn(titular.name, html, "a busca achou")
            self.assertEqual(problemas_de_csp(html) + problemas_de_versao(html, self.versao), [])

    def test_versao_dos_estaticos_nas_telas_de_ato(self):
        """Corrigido pelo L1b (versao_estaticos): nas telas de `VERSAO_SOBRESCRITA` (as que mandam
        a `versao` do PEDIDO ao template) o CSS/JS sai com o `?v=` do manifesto, não o do ato."""
        telas = {rotulo: self._abrir(caminho, rota) for rotulo, caminho, rota in self._paginas()
                 if rotulo in VERSAO_SOBRESCRITA}
        self.assertEqual(sorted(telas), sorted(VERSAO_SOBRESCRITA), "tela da lista sem página")
        erradas = {}    # tela → os `?v=` que saíram no lugar da versão do manifesto
        for rotulo, html in telas.items():
            enderecos = arvore(html).xpath('//link[@href]/@href | //script/@src')
            saiu = {(parse_qs(urlsplit(url).query, keep_blank_values=True).get("v") or [""])[0]
                    for url in enderecos if url.startswith(ESTATICO) and "?" in url}
            if saiu != {self.versao}:
                erradas[rotulo] = sorted(v[:12] + "…" if len(v) > 12 else v or "(vazio)"
                                         for v in saiu)
        self.assertEqual(erradas, {}, "%s %s" % (MENSAGEM_VERSAO_DO_ATO, self.versao))

    # ── 2. os estáticos ─────────────────────────────────────────────────
    def test_estaticos_sem_estilo_inline_nem_recurso_de_fora(self):
        raiz = file_path("%s/static" % MODULO)
        arquivos = sorted(os.path.join(pasta, nome) for pasta, _subpastas, nomes in os.walk(raiz)
                          for nome in nomes if nome.endswith((".css", ".js")))
        self.assertTrue(any(a.endswith(".css") for a in arquivos), "nenhum CSS no módulo")
        self.assertTrue(any(a.endswith(".js") for a in arquivos), "nenhum JS no módulo")
        problemas = []
        for caminho in arquivos:
            with open(caminho, encoding="utf-8") as arquivo:
                texto = arquivo.read()
            nome = os.path.relpath(caminho, raiz)
            if caminho.endswith(".css"):
                problemas += ["%s: %s" % (nome, p) for p in problemas_do_css(texto)]
            else:
                problemas += ["%s: %s" % (nome, rotulo) for regra, rotulo in JS_PROIBIDO
                              if regra.search(texto)]
        self.assertEqual(problemas, [])

    # ── 3. templates sem registro ───────────────────────────────────────
    def test_templates_sem_registro(self):
        Visao = self.env["ir.ui.view"].sudo()
        problemas = []
        lidos = 0
        for dado in self.env["ir.model.data"].sudo().search(
                [("module", "=", MODULO), ("model", "=", "ir.ui.view")]):
            visao = Visao.browse(dado.res_id)
            if visao.type != "qweb" or dado.name in FORA_DA_REGRA_DO_REGISTRO:
                continue
            lidos += 1
            for elemento in etree.fromstring(visao.arch_db).iter():
                if not isinstance(elemento.tag, str):
                    continue
                for nome, texto in elemento.attrib.items():
                    if nome in DIRETIVAS_PROIBIDAS:
                        problemas.append("%s: %s" % (dado.name, nome))
                    elif nome.startswith("t-") and LE_REGISTRO.search(texto):
                        problemas.append('%s: %s="%s"' % (dado.name, nome, texto))
        self.assertGreater(lidos, 30, "os templates da área não foram lidos")
        self.assertEqual(problemas, [])

    # ── 4. ODO-4: o checklist não vem marcado ───────────────────────────
    def test_checklist_nada_marcado(self):
        # a guarda pega o rádio marcado como o QWeb o escreve, seja qual for a grafia (o Odoo 19
        # escreve `checked="True"`; a guarda antiga, que procurava "checked", não pegava)
        marcado = str(self.env["ir.qweb"]._render(etree.fromstring(
            '<t><input type="radio" name="c1" value="sim" t-att-checked="True"/></t>'), {}))
        self.assertEqual(len(arvore(marcado).xpath("//input[@checked]")), 1, marcado)
        for empresa in self.unidades:
            self._entrar(self.recep[empresa.id])
            for chave in ("conferir", "conferir_cadastro"):
                with self.subTest(unidade=empresa.name, pedido=chave):
                    pedido = self.dados[empresa.id][chave]
                    form = formulario(self._get(AREA + "/pedido/%d" % pedido.id).text,
                                      '//form[contains(@action, "/pedido/%d/aprovar")]' % pedido.id)
                    self.assertIsNotNone(form, "a ficha sem o formulário da conferência")
                    self.assertGreaterEqual(len(form.xpath('.//input[@type="radio"]')), 2,
                                            "a conferência sem o checklist")
                    marcados = form.xpath('.//input[@type="radio" or @type="checkbox"][@checked]')
                    self.assertEqual([dict(m.attrib) for m in marcados], [],
                                     "nada vem marcado na conferência")

    # ── 5. ODO-5: a busca não vaza outra unidade ────────────────────────
    def test_busca_de_outra_unidade_nao_vaza(self):
        unidades = list(self.unidades)
        for posicao, empresa in enumerate(unidades):
            outra = unidades[(posicao + 1) % len(unidades)]
            alheio = self.dados[outra.id]["titular"]
            uc = self.dados[outra.id]["vinculo"].numero_identificacao
            # o que identifica o cadastro alheio na página: nome, CPF e UC (com e sem pontuação)
            marcas = {"nome": (alheio.name,), "CPF": (alheio.vat, re.sub(r"\D", "", alheio.vat)),
                      "UC": (uc, re.sub(r"\D", "", uc))}
            # nenhuma busca tem o nome inteiro: o campo da busca devolve o texto digitado
            buscas = {"nome": " ".join(alheio.name.split()[:2]), "CPF": alheio.vat, "UC": uc}
            self.assertFalse([texto for texto in buscas.values() if alheio.name in texto])
            self._entrar(self.recep[outra.id])
            token = self._csrf(self._get(AREA).text)
            for como, texto in buscas.items():
                with self.subTest(unidade=outra.name, busca=como, de="a própria unidade"):
                    # na unidade dele, a mesma busca acha — e mostra o nome, o CPF e a UC
                    html = self._buscar(texto, token)
                    esperado = (alheio.name, alheio.vat, uc) if como == "nome" else (alheio.name,)
                    self.assertEqual([marca for marca in esperado if marca not in html], [])
            self._entrar(self.recep[empresa.id])
            token = self._csrf(self._get(AREA).text)
            for como, texto in buscas.items():
                with self.subTest(unidade=empresa.name, busca=como, de=outra.name):
                    html = self._buscar(texto, token)
                    for qual, valores in marcas.items():
                        if qual == como and qual != "nome":
                            continue    # o CPF e a UC digitados voltam no campo da busca
                        for marca in valores:
                            onde = html.find(marca)
                            self.assertEqual(onde, -1, "%s de outra unidade na página: …%s…" % (
                                qual, html[max(onde - 300, 0):onde + 100]))


# ── 6. os ajudantes com a marcação mudada ───────────────────────────────
#: a revisão como o QWeb escreve hoje (o molde do `editar_confirmar`, com o layout em volta)
REVISAO_DE_HOJE = """<!DOCTYPE html>
<html lang="pt-BR"><body class="gz-rc">
<header class="gz-topo">
<form class="gz-sair-form" method="post" action="/recepcao/contratos/sair">
<input type="hidden" name="csrf_token" value="tok-1"/><button type="submit">Sair</button></form>
</header>
<main id="gz-conteudo" class="gz-conteudo">
<div class="gz-erro" role="alert">Confira a UC.</div>
<form class="gz-cartao gz-cartao-ato" method="post" action="/recepcao/contratos/editar/7">
<input type="hidden" name="csrf_token" value="tok-1"/>
<input type="hidden" name="ato" value="ato-1"/>
<input type="hidden" name="versao" value="v-1"/>
<input type="hidden" name="nome" value="Ana D&#39;Ávila &amp; Filhos"/>
<input type="hidden" name="ex_vid" value="11"/><input type="hidden" name="ex_vid" value="12"/>
<label><input type="radio" name="c1" value="sim" checked="True"/> Confere</label>
<label><input type="radio" name="c1" value="nao"/> Não confere</label>
<select name="sexo"><option value="F">Feminino</option>
<option value="M" selected="True">Masculino</option></select>
<input type="checkbox" name="titular_aqui" value="1"/>
<input type="text" name="obs" value="digitado"/>
<textarea name="motivo" rows="3">
Falta o número da casa &amp; o CEP</textarea>
<button type="submit" name="etapa" value="editar" class="gz-btn">Voltar e editar</button>
<button type="submit" name="etapa" value="confirmar" class="gz-btn">Enviar</button>
<button type="submit" name="modo" value="papel" class="gz-btn"
 formaction="/recepcao/contratos/editar/7?etapa=confirmar">Imprimir</button>
</form></main>
<form id="gz-form-sair" method="post" action="/recepcao/contratos/sair" hidden="hidden">
<input type="hidden" name="csrf_token" value="tok-1"/></form>
</body></html>"""
#: a MESMA revisão no visual novo: atributos em outra ordem, aspas simples, `class=` a mais nos
#: ocultos, atributo booleano sem valor, e a casca com formulários que levam token (e até um
#: código de ato) ANTES do `main#gz-conteudo`: unidade, tema, busca e Sair
REVISAO_MUDADA = """<!DOCTYPE html>
<html lang='pt-BR' data-tema='escuro'><body class='gz-rc gz-casca'>
<div class='gz-app'><aside class='gz-menu'>
<nav><a href='/recepcao/contratos' aria-current='page'>Meu dia</a></nav>
<form action='/recepcao/contratos/unidade' method='post' class='gz-unidade-form'>
<input value='tok-1' name='csrf_token' type='hidden'>
<select name='unidade'><option value='3' selected>Convsul ALF</option></select></form>
<form action='/recepcao/contratos/preferencias' method='post'>
<input type='hidden' name='csrf_token' value='tok-1'>
<input type='hidden' name='ato' value='ato-casca'>
<label><input type='radio' name='tema' value='claro'> Claro</label>
<label><input type='radio' name='tema' value='escuro' checked> Escuro</label></form>
</aside>
<header class='gz-topo'><form role='search' action='/recepcao/contratos/buscar' method='post'>
<input value='tok-1' class='gz-oculto' name='csrf_token' type='hidden'>
<input name='q' class='gz-campo'></form>
<form action='/recepcao/contratos/sair' method='post' class='gz-sair-form'>
<input name='csrf_token' type='hidden' value='tok-1'>
<button class='gz-btn-icone' type='submit'>Sair</button></form>
</header>
<main class='gz-conteudo gz-coluna' id='gz-conteudo' tabindex='-1'><section class='gz-cartao'>
<p role='alert' class='gz-alerta gz-erro'><span class='gz-icone'></span> Confira a UC.</p>
<form action='/recepcao/contratos/editar/7' class='gz-cartao-ato' method='post'>
<div class='gz-ocultos'>
<input class='gz-oculto' value='tok-1' name='csrf_token' type='hidden'>
<input value='ato-1' type='hidden' class='gz-oculto' name='ato'>
<input name='versao' class='gz-oculto' type='hidden' value='v-1'>
<input value="Ana D'Ávila &#38; Filhos" name='nome' type='hidden'>
<input value='11' name='ex_vid' type='hidden'><input type='hidden' value='12' name='ex_vid'>
</div>
<fieldset class='gz-chk-botoes'>
<label class='gz-chk-sim'><input class='gz-radio' checked value='sim' name='c1' type='radio'>
Confere</label>
<label class='gz-chk-nao'><input value='nao' type='radio' name='c1' class='gz-radio'>
Não confere</label></fieldset>
<select class='gz-campo' name='sexo'><option value='F'>Feminino</option>
<option selected value='M'>Masculino</option></select>
<input value='1' name='titular_aqui' type='checkbox' class='gz-check'>
<textarea rows='3' class='gz-campo' name='motivo'>Falta o número da casa &#38; o CEP</textarea>
<input value='digitado' name='obs' class='gz-campo'>
<div class='gz-barra-acoes'>
<button class='gz-btn' value='editar' name='etapa' type='submit'>Voltar e editar</button>
<button class='gz-btn' type='submit' value='confirmar' name='etapa'>Enviar</button>
<button class='gz-btn' formaction='/recepcao/contratos/editar/7?etapa=confirmar'
 value='papel' name='modo' type='submit'>Imprimir</button>
</div></form></section></main></div>
<form hidden action='/recepcao/contratos/sair' method='post' id='gz-form-sair'>
<input type='hidden' value='tok-1' name='csrf_token'></form>
</body></html>"""
#: o que o navegador manda da revisão (o `input` de digitar e o checkbox desmarcado ficam de fora;
#: o `textarea` vai com o texto que já vem nele, sem a quebra de linha do começo)
CAMPOS_DA_REVISAO = {"csrf_token": "tok-1", "ato": "ato-1", "versao": "v-1",
                     "nome": "Ana D'Ávila & Filhos", "ex_vid": ["11", "12"], "c1": "sim",
                     "sexo": "M", "motivo": "Falta o número da casa & o CEP"}
#: os templates do Corrigir e do Editar: a tela do formulário (a volta com erro cai nela) e a
#: revisão
FORMULARIOS_E_REVISOES = (("corrigir_form", "corrigir_confirmar"),
                          ("editar_form", "editar_confirmar"))


@tagged("post_install", "-at_install", "gz_up_0811", MODULO)
class TestAjudantes0811(TransactionCase):

    def test_ajudantes_leem_a_marcacao_mudada(self):
        antigo = re.compile(r'<input type="hidden" name="([^"]+)" value="([^"]*)"')
        self.assertTrue(antigo.findall(REVISAO_DE_HOJE))
        self.assertEqual(antigo.findall(REVISAO_MUDADA), [],
                         "a marcação mudada derruba o regex de antes")
        for rotulo, html in (("hoje", REVISAO_DE_HOJE), ("mudada", REVISAO_MUDADA)):
            with self.subTest(marcacao=rotulo):
                self.assertEqual(campos(html, FORM_CONFIRMAR), CAMPOS_DA_REVISAO)
                # o padrão e o XPath genérico procuram DENTRO do `main#gz-conteudo`: os
                # formulários da casca (unidade, tema, busca, Sair) não entram nem tornam ambíguo
                self.assertEqual(campos(html), CAMPOS_DA_REVISAO)
                self.assertEqual(campos(html, "//form"), CAMPOS_DA_REVISAO)
                self.assertEqual((CSRF.search(html).group(1), ATO.search(html).group(1),
                                  VERSAO.search(html).group(1)), ("tok-1", "ato-1", "v-1"))
                self.assertEqual(CenarioRecepcao._erros(html), ["Confira a UC."])
                # o portão do _corrigir/_editar: o form que confirma — com papel obrigatório, só o
                # "imprimir" (`formaction=…?etapa=confirmar`); a página do formulário não confirma
                papel = re.sub(r"<button[^>]*value=.confirmar.[^>]*>Enviar</button>", "", html)
                self.assertNotIn(">Enviar<", papel)
                self.assertEqual(campos(papel, FORM_CONFIRMAR), CAMPOS_DA_REVISAO)
                edicao = re.sub(r"<button[^>]*>(Enviar|Imprimir)</button>", "", html, flags=re.S)
                self.assertNotIn("confirmar", edicao)
                self.assertIsNone(formulario(edicao, FORM_CONFIRMAR))

    def test_sem_main_a_pagina_inteira(self):
        # sem o `main` (a página neutra, um fragmento), procura na página inteira
        fragmento = "<form action='/x'><input type='hidden' name='a' value='1'></form>"
        self.assertEqual(campos(fragmento, "//form"), {"a": "1"})
        sem_main = REVISAO_MUDADA.replace("<main", "<div").replace("</main>", "</div>").replace(
            "id='gz-conteudo'", "")
        self.assertEqual(campos(sem_main, FORM_CONFIRMAR), CAMPOS_DA_REVISAO)
        self.assertEqual(ATO.search(sem_main).group(1), "ato-casca", "o 1º da página")
        with self.assertRaises(AssertionError):     # 6 formulários com token: ambíguo
            formulario(sem_main, FORM_PADRAO)
        # o conteúdo sem formulário: o token vem da casca; o código de ato e a versão, não
        so_casca = REVISAO_MUDADA.split("<section")[0] + "</main></div></body></html>"
        self.assertIsNone(formulario(so_casca, FORM_PADRAO))
        self.assertEqual(CSRF.search(so_casca).group(1), "tok-1")
        self.assertIsNone(ATO.search(so_casca), "o ato da casca não serve de reserva")
        self.assertIsNone(VERSAO.search(so_casca))

    def test_falha_esperada_so_aceita_a_falha_do_v(self):
        motivo = "corrigido pelo L1b (versao_estaticos)"
        # a falha do ?v=: aceita
        with falha_esperada(self, motivo, MENSAGEM_VERSAO_DO_ATO):
            self.assertEqual({"ficha": ["2f59…"]}, {}, "%s 19.0" % MENSAGEM_VERSAO_DO_ATO)
        # qualquer outra falha (a tela quebrou): sobe, vermelha
        with self.assertRaises(AssertionError) as outra:
            with falha_esperada(self, motivo, MENSAGEM_VERSAO_DO_ATO):
                self.assertEqual(500, 200, "a tela de ato quebrou")
        self.assertIn("a tela de ato quebrou", str(outra.exception))
        # o bloco passou (o L1b corrigiu): vermelho, para tirar a marca
        with self.assertRaises(AssertionError) as passou:
            with falha_esperada(self, motivo, MENSAGEM_VERSAO_DO_ATO):
                pass
        self.assertIn("passou", str(passou.exception))

    def test_so_a_revisao_confirma(self):
        """A premissa do portão do `_corrigir`/`_editar` (`FORM_CONFIRMAR`): só a revisão tem o
        que confirma — o botão `etapa=confirmar` ou um `formaction` com ele; a tela do formulário,
        onde cai a volta com erro, não tem (senão o ajudante confirmaria por engano)."""
        def confirmam(xmlid):
            arco = etree.fromstring(self.env.ref("%s.%s" % (MODULO, xmlid)).arch_db)
            return [etree.tostring(e)[:80] for e in arco.iter() if isinstance(e.tag, str) and (
                (e.get("name") == "etapa" and e.get("value") == "confirmar")
                or any("formaction" in nome and "etapa=confirmar" in texto
                       for nome, texto in e.attrib.items()))]
        for tela, revisao in FORMULARIOS_E_REVISOES:
            with self.subTest(tela=tela):
                self.assertEqual(confirmam(tela), [])
                self.assertTrue(confirmam(revisao), "%s sem o que confirma" % revisao)

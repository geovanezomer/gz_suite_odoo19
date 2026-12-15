# -*- coding: utf-8 -*-
"""Obra 2011, tarefa OP (dono, 25/11) — a padronização das PORTAS do balcão.

"O botão EDITAR CONTRATO tem que mostrar a tela com as opções 'o que a pessoa quer fazer?'"; o menu
"Tirar dependente ou cancelar" vira "Alterar dependentes ou editar contrato", com o MESMO resultado
da busca do topo; o "Contrato de dependentes" fica, como busca de CONTRATOS, com as linhas dos
"Concluídos" (Editar contrato, Baixar, Notas).

* toda porta leva à ficha da família: a busca do topo (titular, dependente e titular cancelado),
  os Concluídos, a tela Ligar, o "Alterar dependentes ou editar contrato" e o "Contrato de
  dependentes" — e a ficha tem o "O que a pessoa quer fazer?";
* a busca do topo: "Editar contrato" em destaque (cheio), "Atualizar contato" secundário, sem o
  "Ver a família";
* o "Contrato de dependentes" renderiza as linhas no formato dos Concluídos com os três botões;
  o CPF não abre direto o Editar; sem pedido na janela, o "Baixar" da ficha;
* o `/saida` sem pessoa redireciona (com o aviso); com pessoa (POST) continua;
* o menu com os dois itens e os nomes novos; o formulário sem recorte é "Editar contrato".

Vermelho contra o main 5ac1750: o "Editar contrato" leva ao `/editar/<id>` (e some do dependente e
do titular cancelado), o "Ver a família" existe, `/alterar` não existe (404), o `/saida` responde a
tela, o menu diz "Tirar dependente ou cancelar", o "Contrato de dependentes" abre direto o Editar e
lista "Abrir o contrato".

Rodar: --test-tags gz_op
"""
import json
import os
import pathlib
import subprocess
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import AREA, arvore, conteudo, valor
from .comum_r3 import CPF, CPF_DIGITOS, DAVI_CPF
from .comum_r4 import _R4

ALTERAR = AREA + "/alterar"
DEPENDENTES = AREA + "/dependentes"
SAIDA = AREA + "/saida"
PORTA = "O que a pessoa quer fazer?"
PRINTS = os.environ.get("GZ_OP_PRINTS") or ""
NODE = "/opt/node22/bin/node"
NODE_PATH = "/home/claude/.npm-global/lib/node_modules"


def _texto(no):
    return " ".join(no.text_content().split())


class _Portas(_R4):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_portal_recepcao.saida_eletronica", "False")
        self.pedido = self._contrato_aprovado()
        self.vinculo = self.pedido.titular_vinculo_id
        self.davi = self._familia(self.vinculo).filtered(
            lambda v: v.paciente_id.name == "Davi Pereira Dias")
        self.assertTrue(self.davi)
        self.ficha = AREA + "/familia/%d" % self.vinculo.id

    def _abrir(self, url):
        resposta = self.url_open(url)
        self.assertEqual(resposta.status_code, 200, url + " " + resposta.text[-600:])
        return resposta.text

    def _buscar(self, caminho, texto, pagina=AREA, status=200):
        html = self._abrir(pagina)
        with mute_logger(*SILENCIO):
            resposta = self.url_open(caminho, data={"csrf_token": valor(html, "csrf_token"),
                                                    "q": texto}, allow_redirects=False)
        self.assertEqual(resposta.status_code, status, resposta.text[-800:])
        return resposta.headers["Location"] if status == 303 else resposta.text

    def _direto(self, caminho, texto, pagina=AREA):
        """Q9 (obra 2811): CPF ou UC de UMA família só vai direto à ficha — o destino (sem o
        domínio)."""
        destino = self._buscar(caminho, texto, pagina=pagina, status=303)
        return destino[destino.index(AREA):]

    def _editar_contrato(self, html):
        """Os endereços dos "Editar contrato" do conteúdo (o texto do botão começa assim; o resto
        é para o leitor de tela)."""
        return [a.get("href") for a in conteudo(html).xpath('.//a')
                if _texto(a).startswith("Editar contrato")]

    def _cancelar_titular(self):
        self.vinculo.sudo().gz_cancelar_contrato("Termo de cancelamento assinado (OP)")
        self.vinculo.invalidate_recordset()
        self.assertFalse(self.vinculo.ativo)


@tagged("post_install", "-at_install", "gz_op", "gz_portal_recepcao")
class TestOpPortas(_Portas, HttpCase):

    # ── 1. a busca do topo ────────────────────────────────────────────
    def test_busca_do_topo_editar_em_destaque_leva_a_ficha(self):
        html = self._buscar(AREA + "/buscar", "Carlos Pereira")
        self.assertEqual(self._editar_contrato(html), [self.ficha])
        botao = conteudo(html).xpath('.//a[@href="%s"]' % self.ficha)[0]
        classes = botao.get("class").split()
        self.assertIn("gz-btn", classes, "Editar contrato é o botão cheio (destaque)")
        self.assertNotIn("gz-btn-contorno", classes)
        contato = conteudo(html).xpath('.//a[normalize-space()="Atualizar contato"]')
        self.assertEqual([a.get("href") for a in contato],
                         [AREA + "/editar/%d/contato" % self.vinculo.id])
        self.assertIn("gz-btn-contorno", contato[0].get("class"), "secundário")
        self.assertNotIn("Ver a família", html)
        self.assertFalse(conteudo(html).xpath('.//a[contains(@class, "gz-resultado-familia")]'))
        # e a ficha tem a porta única
        self.assertIn(PORTA, self._abrir(self.ficha))

    def test_busca_do_dependente_leva_a_familia_dele(self):
        self.assertEqual(self._direto(AREA + "/buscar", DAVI_CPF),
                         "%s?pessoa=%d" % (self.ficha, self.davi.id))

    def test_titular_cancelado_tambem_leva_a_ficha(self):
        self._cancelar_titular()
        self.assertEqual(self._direto(AREA + "/buscar", CPF), self.ficha)
        ficha = self._abrir(self.ficha)
        self.assertIn(PORTA, ficha)

    # ── 2. as filas ───────────────────────────────────────────────────
    def test_concluidos_e_ligar_levam_a_ficha(self):
        html = self._abrir(AREA + "?aba=resolvidos")
        self.assertIn(self.ficha, self._editar_contrato(html))
        self.assertFalse([h for h in self._editar_contrato(html) if "/editar/" in h])
        tela = self.env["gz.recepcao.consulta"].sudo()._gz_ligar_tela(self.unidade, self.pedido)
        self.assertEqual(tela["editar"], self.ficha)
        # a fonte única
        Editar = self.env["gz.recepcao.editar"].sudo()
        self.assertEqual(Editar._gz_url_porta(self.vinculo, self.unidade), self.ficha)
        self.assertEqual(Editar._gz_url_porta(self.davi, self.unidade),
                         "%s?pessoa=%d" % (self.ficha, self.davi.id))
        outra = self.env["res.company"].sudo().create({"name": "Outra unidade (OP)"})
        self.assertEqual(Editar._gz_url_porta(self.vinculo, outra), "")

    # ── 3. o menu ─────────────────────────────────────────────────────
    def test_menu_com_os_dois_itens(self):
        menu = arvore(self._abrir(AREA)).xpath('//nav[@id="gz-menu"]')[0]
        itens = {_texto(a): a.get("href")
                 for a in menu.xpath('.//a[contains(concat(" ", @class, " "), " gz-aba ")]')}
        self.assertEqual(itens.get("Contrato de dependentes"), DEPENDENTES)
        self.assertEqual(itens.get("Alterar dependentes ou editar contrato"), ALTERAR)
        self.assertNotIn("Tirar dependente ou cancelar", _texto(menu))

    def test_alterar_mesmo_resultado_da_busca_do_topo(self):
        pagina = arvore(self._abrir(ALTERAR))
        self.assertEqual(_texto(pagina.xpath('//main[@id="gz-conteudo"]//h1')[0]),
                         "Alterar dependentes ou editar contrato")
        self.assertEqual(pagina.xpath('//nav[@id="gz-menu"]//a[@aria-current="page"]/@href'),
                         [ALTERAR])
        self.assertTrue(pagina.xpath('//form[@action="%s"][@method="post"]//input[@name="q"]'
                                     % ALTERAR))
        # Q9 (obra 2811): por CPF (uma família só) as duas portas vão à MESMA ficha
        for texto in (CPF, DAVI_CPF):
            with self.subTest(texto=texto):
                self.assertEqual(self._direto(ALTERAR, texto, pagina=ALTERAR),
                                 self._direto(AREA + "/buscar", texto))
        for texto in ("Carlos Pereira",):
            with self.subTest(texto=texto):
                topo = self._buscar(AREA + "/buscar", texto)
                alterar = self._buscar(ALTERAR, texto, pagina=ALTERAR)
                # o MESMO modelo (o mesmo template): as mesmas linhas e os mesmos botões
                self.assertTrue(conteudo(alterar).xpath('.//li[contains(@class, "gz-resultado")]'))
                for xpath in ('.//li[contains(@class, "gz-resultado")]//a/@href',
                              './/li[contains(@class, "gz-resultado")]//b/text()'):
                    self.assertEqual(conteudo(alterar).xpath(xpath), conteudo(topo).xpath(xpath))
                self.assertTrue(self._editar_contrato(alterar))
                self.assertNotIn(CPF_DIGITOS, self._editar_contrato(alterar)[0])

    # ── 4. o "Contrato de dependentes" ─────────────────────────────────
    def test_contrato_de_dependentes_linhas_dos_concluidos(self):
        for texto in ("Carlos Pereira", CPF, DAVI_CPF):
            with self.subTest(texto=texto):
                html = self._buscar(DEPENDENTES, texto, pagina=DEPENDENTES)
                lista = conteudo(html).xpath(
                    './/*[contains(@class, "gz-tela-resolvidos")]//div[contains(@class, "gz-lista")]')
                self.assertEqual(len(lista), 1, "as linhas no formato dos Concluídos")
                self.assertEqual([_texto(s) for s in lista[0].xpath('./div[@class="gz-lin-cab"]/span')],
                                 ["Titular", "Dados", "Resultado", "Situação", "Ações"])
                linhas = lista[0].xpath('./div[@class="gz-linha"]')
                self.assertEqual(len(linhas), 1, "uma linha por família (o dependente traz a dele)")
                linha = linhas[0]
                self.assertIn("Carlos Pereira Dias", _texto(linha))
                self.assertIn(self.pedido.name, _texto(linha), "o número do contrato")
                self.assertIn("CPF %s" % CPF, _texto(linha))
                self.assertIn("Contrato ativo", _texto(linha))
                acoes = linha.xpath('.//div[contains(@class, "gz-acoes-concluidos")]')[0]
                editar = acoes.xpath('./a[contains(@class, "gz-btn")][normalize-space()="Editar contrato"]')
                self.assertEqual([a.get("href") for a in editar], [self.ficha])
                self.assertEqual(acoes.xpath('./a[@title="Baixar contrato (PDF)"]/@href'),
                                 [AREA + "/pedido/%d/contrato" % self.pedido.id])
                self.assertEqual(acoes.xpath('./a[@title="Histórico e notas"]/@href'),
                                 [AREA + "/pedido/%d/historico" % self.pedido.id])
                self.assertNotIn("Abrir o contrato", html)
        # o CPF NÃO abre direto o Editar (o objetivo é achar o contrato)
        html = self._abrir(DEPENDENTES)
        with mute_logger(*SILENCIO):
            resposta = self.url_open(DEPENDENTES, data={"csrf_token": valor(html, "csrf_token"),
                                                        "q": CPF}, allow_redirects=False)
        self.assertEqual(resposta.status_code, 200)
        # os botões funcionam
        self.assertEqual(self.url_open(AREA + "/pedido/%d/contrato" % self.pedido.id).status_code,
                         200)
        self.assertEqual(self.url_open(AREA + "/pedido/%d/historico" % self.pedido.id).status_code,
                         200)

    def test_contrato_de_dependentes_sem_pedido_na_janela(self):
        """O contrato mais antigo que a janela dos Concluídos: a linha do termo assinado, com o
        "Baixar" da ficha (sem "Notas": o histórico do pedido só abre na janela)."""
        self.pedido.sudo().concluida_em = fields.Datetime.now() - timedelta(days=60)
        html = self._buscar(DEPENDENTES, CPF, pagina=DEPENDENTES)
        linhas = conteudo(html).xpath('.//*[contains(@class, "gz-tela-resolvidos")]'
                                      '//div[@class="gz-linha"]')
        self.assertEqual(len(linhas), 1)
        acoes = linhas[0].xpath('.//div[contains(@class, "gz-acoes-concluidos")]')[0]
        self.assertEqual([a.get("href") for a in acoes.xpath('./a[normalize-space()="Editar contrato"]')],
                         [self.ficha])
        baixar = acoes.xpath('./a[@title="Baixar contrato (PDF)"]/@href')
        self.assertEqual(len(baixar), 1)
        self.assertTrue(baixar[0].startswith(self.ficha + "/termo/"), baixar)
        self.assertEqual(self.url_open(baixar[0]).status_code, 200)
        self.assertFalse(acoes.xpath('./a[@title="Histórico e notas"]'))

    # ── 5. o /saida sem pessoa ────────────────────────────────────────
    def test_saida_sem_pessoa_redireciona_e_com_pessoa_continua(self):
        resposta = self.url_open(SAIDA, allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        self.assertTrue(resposta.headers["Location"].endswith(ALTERAR), resposta.headers)
        resposta = self.url_open(SAIDA + "?aviso=repetido", allow_redirects=False)
        self.assertTrue(resposta.headers["Location"].endswith(ALTERAR + "?aviso=repetido"))
        # o cartão "Tirar dependente" da ficha (POST com a pessoa) continua abrindo a saída
        html = self._abrir(SAIDA + "?tipo=exclusao")
        with mute_logger(*SILENCIO):
            resposta = self.url_open(SAIDA, data={
                "csrf_token": valor(html, "csrf_token"), "tipo": "exclusao", "cpf": CPF_DIGITOS,
                "motivo": "pedido_titular", "dep": str(self.davi.id)})
        self.assertEqual(resposta.status_code, 200, resposta.text[-600:])
        self.assertIn("Davi Pereira Dias", resposta.text)
        # REAUD-1 (C3): o passo seguinte do "Tirar dependente" é a prévia do motor
        self.assertIn('name="etapa" value="previa"', resposta.text)
        # as listas dos termos da unidade foram junto para o "Alterar…" (o template é o mesmo)
        View = self.env["ir.ui.view"].sudo()
        self.assertIn("gz_portal_recepcao.saida_listas",
                      View.search([("key", "=", "gz_portal_recepcao.alterar_busca")]).arch_db)

    # ── 6. o formulário sem recorte ───────────────────────────────────
    def test_editar_sem_recorte_se_chama_editar_contrato(self):
        pagina = arvore(self._abrir(AREA + "/editar/%d" % self.vinculo.id))
        self.assertEqual(_texto(pagina.xpath('//main[@id="gz-conteudo"]//h1')[0]), "Editar contrato")
        self.assertEqual(pagina.xpath('//a[contains(@class, "gz-voltar")]/@href'), [ALTERAR])

    def test_templates_novos_sem_estilo_nem_script_em_linha(self):
        from lxml import html as lxml_html
        View = self.env["ir.ui.view"].sudo()
        for chave in ("alterar_busca", "busca_resultados", "linha_concluido", "busca_titular_form",
                      "saida_listas", "dependentes_busca"):
            arch = View.search([("key", "=", "gz_portal_recepcao.%s" % chave)]).arch_db
            self.assertTrue(arch, chave)
            for elemento in lxml_html.fromstring(arch).iter():
                if not isinstance(elemento.tag, str):
                    continue
                self.assertNotIn(elemento.tag, ("style", "script"), chave)
                for atributo in elemento.attrib:
                    self.assertFalse(atributo == "style" or atributo.startswith("on"),
                                     "%s: %s" % (chave, atributo))


# ═══════════════════════════════════════════════════════════════════════════
# Os prints (Playwright) — só com GZ_OP_PRINTS=<pasta>
# ═══════════════════════════════════════════════════════════════════════════
PRINT_JS = r"""
const { chromium } = require('playwright');
(async () => {
  const [base, sid, ua, pasta, roteiro] = process.argv.slice(2);
  const paginas = JSON.parse(roteiro);
  const navegador = await chromium.launch();
  for (const largura of [390, 1280]) {
    const ctx = await navegador.newContext({ viewport: { width: largura, height: largura < 600 ? 844 : 800 },
                                             userAgent: ua, deviceScaleFactor: 1 });
    await ctx.addCookies([{ name: 'session_id', value: sid, url: base }]);
    const pagina = await ctx.newPage();
    for (const [nome, caminho, campo, texto] of paginas) {
      await pagina.goto(base + caminho, { waitUntil: 'networkidle' });
      if (campo) {
        // o envio é o mesmo formulário (no celular a busca do topo abre pelo ícone)
        await Promise.all([
          pagina.waitForNavigation({ waitUntil: 'networkidle' }),
          pagina.evaluate(([c, t]) => { const i = document.querySelector(c); i.value = t; i.form.requestSubmit(); }, [campo, texto]),
        ]);
      }
      const rola = await pagina.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      if (rola > 1) console.log(`ROLA ${nome} ${largura}: ${rola}`);
      if (!(await pagina.$('.gz-tela'))) console.log(`SEM TELA ${nome} ${largura}`);
      await pagina.screenshot({ path: `${pasta}/${nome}_${largura}.png`, fullPage: true });
    }
    await ctx.close();
  }
  await navegador.close();
  console.log('PRINTS OK');
})().catch((e) => { console.error(e.message); process.exit(1); });
"""


def _sem_limite_de_memoria():
    import resource
    _mole, duro = resource.getrlimit(resource.RLIMIT_AS)
    resource.setrlimit(resource.RLIMIT_AS, (duro, duro))


@tagged("post_install", "-at_install", "gz_op", "gz_portal_recepcao")
class TestOpPrints(_Portas, HttpCase):

    def test_prints_390_e_1280(self):
        if not PRINTS or not os.path.exists(NODE):
            self.skipTest("sem GZ_OP_PRINTS (os prints são do relatório)")
        from .comum import NAVEGADOR
        pasta = pathlib.Path(PRINTS)
        pasta.mkdir(parents=True, exist_ok=True)
        roteiro = [["busca_topo", AREA, "#gz-q", "Carlos Pereira"],
                   ["contrato_de_dependentes", DEPENDENTES, "#gz-dep-q", "Carlos Pereira"],
                   ["alterar_dependentes", ALTERAR, "#gz-dep-q", "Pereira Dias"]]
        script = pasta / "_prints.js"
        script.write_text(PRINT_JS)
        sid = self.opener.cookies.get("session_id")
        with self.allow_requests(all_requests=True):
            saida = subprocess.run(
                [NODE, str(script), self.base_url(), sid, NAVEGADOR, str(pasta),
                 json.dumps(roteiro)], capture_output=True, text=True, timeout=240,
                env=dict(os.environ, NODE_PATH=NODE_PATH), preexec_fn=_sem_limite_de_memoria)
        script.unlink()
        self.assertIn("PRINTS OK", saida.stdout, saida.stderr[-1500:])
        self.assertNotIn("ROLA", saida.stdout, saida.stdout)
        self.assertNotIn("SEM TELA", saida.stdout, saida.stdout)

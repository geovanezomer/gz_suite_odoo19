# -*- coding: utf-8 -*-
"""FR8 no navegador (Chromium do teste), no celular (390, toque) e no computador (1280): a página
nunca rola na horizontal; o "Meu dia" no topo (FR13: em texto, com um link por número); a ficha do atrasado com
o bloco no topo e "Ligar para o titular"; a tela "Ligar" (telefone, roteiro, os três botões
coloridos); a aba Auditoria (FR11: período, Visualizar e Imprimir). Vermelhos contra `entrega-2310b`: nada disso existe."""
import odoo
from odoo.tests import HttpCase, tagged

from .comum import AREA
from .test_fr8 import _FR8
from .test_r1_tours import UTIL

LISTA = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const dia = document.querySelector(".gz-meu-dia");
        if (!dia) { falhas.push("sem o Meu dia"); fim(); return; }
        // obra 0811 (D-V1): o menu lateral vem ANTES do conteúdo; o Meu dia fica DENTRO do main
        const abas = document.querySelector("nav.gz-abas");
        if (!dia.closest("main#gz-conteudo") || !abas || abas.closest("main#gz-conteudo")) { falhas.push("Meu dia fora do conteúdo ou menu dentro dele"); }
        // FR13: o Meu dia em texto, com um link por número (os cartões saíram)
        const links = Array.from(dia.querySelectorAll("a.gz-bv-link"));
        if (links.length < 2) { falhas.push("links: " + links.length); }
        if (!document.querySelector('a.gz-aba[href="/recepcao/contratos/auditoria"]')) { falhas.push("sem a aba Auditoria"); }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

FICHA = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const coluna = document.querySelector(".gz-dados-col");
        const primeiro = coluna.firstElementChild;
        if (!primeiro || !primeiro.hasAttribute("data-gz-atrasado")) { falhas.push("o bloco do atrasado não está no topo"); }
        const ligar = document.querySelector("[data-gz-ligar-titular]");
        if (!ligar) { falhas.push("sem Ligar para o titular"); fim(); return; }
        const form = ligar.closest("form");
        const resposta = await fetch(form.action, { method: "POST", body: new FormData(form), credentials: "same-origin" });
        const html = await resposta.text();
        document.open(); document.write(html); document.close();
        await esperar(() => document.querySelector(".gz-ligar") && document.styleSheets.length);
        await new Promise((ok) => setTimeout(ok, 500));
        conferirLargura();
        const tel = document.querySelector('.gz-telefone a[href^="tel:+55"]');
        if (!tel) { falhas.push("sem o telefone clicável"); }
        if (!document.querySelector(".gz-roteiro")) { falhas.push("sem o roteiro"); }
        for (const [r, cls] of [["fechou", "gz-btn-verde"], ["declinou", "gz-btn-vermelho"], ["nao_atendeu", "gz-btn-laranja"]]) {
            const b = document.querySelector(`[data-gz-resultado="${r}"]`);
            if (!b || !b.classList.contains(cls)) { falhas.push("botão " + r); }
        }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

AUDITORIA = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        // obra 0811, O5: "quem fez o quê, e quando", com "Visualizar" e "Exportar" (sem "Autorizado")
        const texto = document.body.textContent.replace(/\s+/g, " ");
        for (const esperado of ["Quem fez o quê, e quando", "Visualizar", "Exportar"]) {
            if (!texto.includes(esperado)) { falhas.push("sem: " + esperado); }
        }
        if (texto.includes("Marcar como autorizados")) { falhas.push("ainda tem a marca Autorizado"); }
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""


class _TelasFR8(_FR8):

    def _rodar(self):
        self.d1["conferir"].sudo().write({"atrasada": True})
        docs = self.d1["documentos"]
        self._atrasar(docs, 5)
        self._inclusao(self.d1["coop"])
        rel = self.url_open(AREA + "/relatorio").text
        self.url_open(AREA + "/relatorio/pdf", data={"csrf_token": self._csrf(rel),
                                                     "periodo": "7"})
        login = self.recep1.login
        self.browser_js(AREA, LISTA, login=login, timeout=120)
        self.browser_js(AREA + "/pedido/%d" % docs.id, FICHA, login=login, timeout=120)
        self.browser_js(AREA + "/auditoria", AUDITORIA, login=login, timeout=120)


@tagged("post_install", "-at_install", "gz_up_fr8", "gz_portal_recepcao")
class TestFR8TelasCelular(_TelasFR8, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_fr8_no_celular(self):
        self._rodar()


@tagged("post_install", "-at_install", "gz_up_fr8", "gz_portal_recepcao")
class TestFR8TelasComputador(_TelasFR8, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_fr8_no_computador(self):
        self._rodar()

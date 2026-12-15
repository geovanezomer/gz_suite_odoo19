# -*- coding: utf-8 -*-
"""Obra 0811 · L1b — a casca no navegador (390×844 com toque, 320×640, 1280×800): sem rolagem
horizontal; o menu do celular abre e fecha SEM JS (#gz-menu:target) e COM JS (inert, foco, Esc devolve o
foco); campos ≥ 16 px; alvos da casca ≥ 44 px no celular; foco visível; tema por cookie; rascunho com
a unidade na chave (UIX-08) e nada no localStorage (ODO-7). A mesma bateria roda sem Odoo no staging
(`staging/l1b/capturar.py`).

Rodar: --test-tags /gz_portal_recepcao:TestVCascaCelular,/gz_portal_recepcao:TestVCascaPequeno,/gz_portal_recepcao:TestVCascaComputador
"""
import odoo
from odoo.tests import HttpCase, tagged

from .comum import AREA, CenarioRecepcao
from .test_r1_tours import UTIL

CASCA = UTIL + r"""
(async () => {
    try {
        const largura = innerWidth;
        conferirLargura();
        const visivel = (el) => { const s = getComputedStyle(el), b = el.getBoundingClientRect();
            return s.display !== "none" && s.visibility !== "hidden" && b.width > 0 && b.height > 0; };
        for (const el of document.querySelectorAll("#gz-q, #gz-unidade-sel")) {
            if (visivel(el) && parseFloat(getComputedStyle(el).fontSize) < 16) { falhas.push("campo < 16 px: " + el.id); }
        }
        const menu = document.getElementById("gz-menu");
        if (largura <= 860) {
            for (const el of document.querySelectorAll(".gz-baixo-item, .gz-topo-menu, .gz-topo-busca, .gz-unidade")) {
                if (visivel(el) && el.getBoundingClientRect().height < 43.5) { falhas.push("alvo < 44 px: " + el.className); }
            }
            if (visivel(menu)) { falhas.push("o menu do celular aparece fechado"); }
            location.hash = "gz-menu";
            await esperar(() => visivel(menu));
            conferirLargura();
            location.hash = "gz-conteudo";
            await esperar(() => !visivel(menu));
            const gatilho = document.querySelector(".gz-topo-menu");
            gatilho.click();
            await esperar(() => document.body.getAttribute("data-gz-menu-aberto") === "1");
            if (!document.querySelector(".gz-principal").inert) { falhas.push("o resto não ficou inerte"); }
            if (!menu.contains(document.activeElement)) { falhas.push("o foco não foi para o menu"); }
            document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
            await esperar(() => !document.body.hasAttribute("data-gz-menu-aberto"));
            if (document.activeElement !== gatilho) { falhas.push("o Esc não devolveu o foco ao ☰"); }
            if (document.querySelector(".gz-principal").inert) { falhas.push("o resto ficou inerte"); }
        } else {
            if (!visivel(menu)) { falhas.push("sem o menu lateral no computador"); }
            const item = menu.querySelector(".gz-menu-item");
            item.focus();
            const estilo = getComputedStyle(item);
            if (estilo.outlineStyle === "none" || parseFloat(estilo.outlineWidth) < 2) { falhas.push("foco invisível no menu"); }
        }
        // tema escuro pelo botão (com JS: na hora; o cookie vale na próxima página)
        const tema = document.querySelector(".gz-so-tema-claro");
        if (tema && visivel(tema)) {
            tema.click();
            await esperar(() => document.documentElement.getAttribute("data-tema") === "escuro");
            const fundo = getComputedStyle(document.body).backgroundColor;
            if (fundo !== "rgb(11, 28, 31)") { falhas.push("fundo no escuro: " + fundo); }
            await new Promise((ok) => setTimeout(ok, 500));
            const seguinte = await (await fetch(location.href, { credentials: "same-origin" })).text();
            if (!seguinte.includes('data-tema="escuro"')) { falhas.push("o cookie do tema não valeu na página seguinte"); }
        }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

RASCUNHO = UTIL + r"""
(async () => {
    try {
        // abre na escolha da unidade (recepcionista de 2 unidades): escolhe a 1ª e carrega o Contrato novo
        const abrir = async (unidade) => {
            const token = document.querySelector('input[name="csrf_token"]').value;
            await fetch("/recepcao/contratos/unidade", { method: "POST", credentials: "same-origin",
                body: new URLSearchParams({ csrf_token: token, unidade: unidade }) });
            const html = await (await fetch("/recepcao/contratos/contrato/novo", { credentials: "same-origin" })).text();
            document.open(); document.write(html); document.close();
            await esperar(() => document.getElementById("gz-nome") && document.body.getAttribute("data-gz-unidade") === unidade);
            await new Promise((ok) => setTimeout(ok, 700));
        };
        await abrir("__UMA__");
        const nome = document.getElementById("gz-nome");
        nome.value = "Rascunho Unidade Um"; nome.dispatchEvent(new Event("input", { bubbles: true }));
        const cpf = document.getElementById("gz-cpf");
        cpf.value = "52998224725"; cpf.dispatchEvent(new Event("input", { bubbles: true }));
        await new Promise((ok) => setTimeout(ok, 700));
        const unidade = document.body.getAttribute("data-gz-unidade");
        const chaves = Object.keys(sessionStorage);
        if (!chaves.length || !chaves.every((k) => k.startsWith("gzrc-rascunho:") && k.includes(":" + unidade + ":"))) {
            falhas.push("chave do rascunho sem a unidade: " + chaves);
        }
        if (localStorage.length) { falhas.push("algo no localStorage: " + Object.keys(localStorage)); }
        if (document.cookie.includes("52998224725")) { falhas.push("CPF no cookie"); }
        // troca de unidade (POST no topo) e abre o Contrato novo da outra: vem vazio (UIX-08)
        await abrir("__OUTRA__");
        if (document.getElementById("gz-nome").value || document.querySelector(".gz-rascunho-aviso")) {
            falhas.push("o rascunho da outra unidade apareceu");
        }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""


class _Casca(CenarioRecepcao):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls._montar_recepcao()

    def _rodar(self):
        recep = self.recep[self.u1.id]
        pedido = self.dados[self.u1.id]["conferir_cadastro"]
        for caminho in (AREA + "?aba=esperando", AREA + "/pedido/%d" % pedido.id, AREA + "/contrato/novo"):
            self.browser_js(caminho, CASCA, login=recep.login, timeout=120)


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVCascaCelular(_Casca, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_casca_no_celular(self):
        self._rodar()


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVCascaPequeno(_Casca, HttpCase):
    browser_size = "320x640"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_casca_em_320(self):
        self._rodar()


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVCascaComputador(_Casca, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_casca_no_computador(self):
        self._rodar()

    @odoo.tests.no_retry
    def test_rascunho_com_a_unidade_na_chave(self):
        codigo = RASCUNHO.replace("__UMA__", str(self.u1.id)).replace("__OUTRA__", str(self.u2.id))
        self.browser_js(AREA + "/unidade", codigo, login=self.recep_12.login, timeout=120)

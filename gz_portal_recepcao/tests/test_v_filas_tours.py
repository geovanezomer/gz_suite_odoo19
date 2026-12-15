# -*- coding: utf-8 -*-
"""Obra 0811 · L2 no navegador (390 com toque, 320 e 1280): o Meu dia, as quatro filas, a busca e a
tela Ligar — sem rolagem horizontal; nada sai da tela; no celular, o alvo de toque ≥ 44 px e as
informações da linha (Como assina, Esperando há…) VISÍVEIS (UIX-06: nada de esconder no celular);
os KPIs em 2×2 até 860 px e numa linha acima; na tela Ligar, os três resultados na largura toda, só
o verde cheio (UI-13) e os dois discretos com a mesma largura.

Vermelhos contra o main de antes do L2: não há `.gz-tela-dia`, `.gz-kpis` nem `.gz-acoes`; a raiz é a
lista antiga."""
import odoo
from odoo.tests import HttpCase, tagged

from .comum import AREA
from .test_fr8 import _FR8
from .test_r1_tours import UTIL

COMUM = UTIL + r"""
const visivel = (el) => { const s = getComputedStyle(el), b = el.getBoundingClientRect();
    return s.display !== "none" && s.visibility !== "hidden" && b.width > 0 && b.height > 0; };
const dentro = (seletor) => {
    for (const el of document.querySelectorAll(seletor)) {
        if (!visivel(el)) { continue; }
        const b = el.getBoundingClientRect();
        if (b.left < -1 || b.right > document.documentElement.clientWidth + 1) { falhas.push("sai da tela: " + seletor); return; }
    }
};
const alvos = () => {
    if (innerWidth > 860) { return; }
    for (const el of document.querySelectorAll("#gz-conteudo .gz-btn, #gz-conteudo .gz-btn-mini, #gz-conteudo .gz-chip, #gz-conteudo .gz-acao, #gz-conteudo .gz-btn-discreto")) {
        if (visivel(el) && el.getBoundingClientRect().height < 43.5) { falhas.push("alvo < 44 px: " + el.className + " " + el.textContent.trim().slice(0, 30)); }
    }
};
"""

DIA = COMUM + r"""
(async () => {
    try {
        conferirLargura();
        const tela = document.querySelector("#gz-conteudo .gz-tela-dia");
        if (!tela) { falhas.push("sem o Meu dia"); fim(); return; }
        const kpis = Array.from(tela.querySelectorAll(".gz-kpis > .gz-kpi"));
        if (kpis.length !== 4) { falhas.push("KPIs: " + kpis.length); }
        const linhas = new Set(kpis.map((k) => Math.round(k.getBoundingClientRect().top))).size;
        if (innerWidth <= 860 ? linhas !== 2 : linhas !== 1) { falhas.push("KPIs em " + linhas + " linha(s)"); }
        if (!tela.querySelector(".gz-acoes .gz-acao")) { falhas.push("sem item no O que fazer agora"); }
        if (tela.querySelectorAll(".gz-semana > li").length !== 7) { falhas.push("semana sem 7 dias"); }
        for (const rect of tela.querySelectorAll(".gz-semana rect")) {
            if (rect.getBoundingClientRect().height < 1) { falhas.push("barra sem altura"); break; }
        }
        // "O associado quer cancelar?": a caixa só com a âncora (sem JS)
        const caixa = document.getElementById("gz-cancelar");
        if (visivel(caixa)) { falhas.push("#gz-cancelar aberto sem a âncora"); }
        location.hash = "gz-cancelar";
        await esperar(() => visivel(caixa));
        location.hash = "gz-conteudo";
        dentro(".gz-kpi"); dentro(".gz-acao"); dentro(".gz-cartao");
        alvos();
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

FILA = COMUM + r"""
(async () => {
    try {
        conferirLargura();
        const tela = document.querySelector("#gz-conteudo .gz-tela-lista");
        if (!tela) { falhas.push("sem a fila"); fim(); return; }
        if (!tela.querySelector(".gz-cab h1, .gz-cab h2")) { falhas.push("sem o cabeçalho da fila"); }
        // UIX-06: no celular as colunas viram linhas curtas — nada escondido
        for (const meta of tela.querySelectorAll(".gz-linha .gz-meta")) {
            if (!visivel(meta) && meta.textContent.trim()) { falhas.push("informação escondida: " + meta.textContent.trim().slice(0, 40)); break; }
        }
        dentro(".gz-linha"); dentro(".gz-chip"); dentro(".gz-cartao"); dentro(".gz-resultado");
        alvos();
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

LIGAR = COMUM + r"""
(async () => {
    try {
        const form = document.querySelector("#gz-conteudo [data-gz-ligar]").closest("form");
        const resposta = await fetch(form.action, { method: "POST", body: new FormData(form), credentials: "same-origin" });
        const html = await resposta.text();
        document.open(); document.write(html); document.close();
        await esperar(() => document.querySelector(".gz-ligar") && document.styleSheets.length);
        await new Promise((ok) => setTimeout(ok, 600));
        conferirLargura();
        const caixa = document.querySelector(".gz-ligar-resultados").getBoundingClientRect();
        for (const r of ["fechou", "declinou", "nao_atendeu"]) {
            const b = document.querySelector(`[data-gz-resultado="${r}"]`);
            if (Math.abs(b.getBoundingClientRect().width - caixa.width) > 2) { falhas.push("largura do " + r); }
        }
        // UI-13: só o verde é cheio; os outros dois em contorno (fundo igual ao do cartão)
        const cartao = getComputedStyle(document.querySelector(".gz-ligar")).backgroundColor;
        const verde = getComputedStyle(document.querySelector('[data-gz-resultado="fechou"]')).backgroundColor;
        if (verde === cartao) { falhas.push("o verde não é cheio"); }
        for (const r of ["declinou", "nao_atendeu"]) {
            const fundo = getComputedStyle(document.querySelector(`[data-gz-resultado="${r}"]`)).backgroundColor;
            if (fundo !== cartao) { falhas.push(r + " não é contorno: " + fundo); }
        }
        const d = ["numero_errado", "caixa_postal"].map((r) => document.querySelector(`[data-gz-resultado="${r}"]`).getBoundingClientRect());
        if (Math.abs(d[0].width - d[1].width) > 2) { falhas.push("discretos com larguras diferentes"); }
        if (innerWidth >= 390 && Math.abs(d[0].top - d[1].top) > 1) { falhas.push("discretos não ficam lado a lado"); }
        if (!document.querySelector('.gz-telefone a[href^="tel:+55"]')) { falhas.push("sem o telefone"); }
        dentro(".gz-btn"); alvos();
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""


class _Telas(_FR8):

    def _rodar(self):
        self.d1["conferir"].sudo().write({"atrasada": True})
        self._atrasar(self.d1["documentos"], 5)
        login = self.recep1.login
        self.browser_js(AREA, DIA, login=login, timeout=120)
        for aba in ("conferir", "esperando", "ligar", "resolvidos"):
            self.browser_js(AREA + "?aba=%s" % aba, FILA, login=login, timeout=120)
        self.browser_js(AREA + "?aba=ligar", LIGAR, login=login, timeout=120)


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVFilasCelular(_Telas, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_filas_no_celular(self):
        self._rodar()


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVFilasPequeno(_Telas, HttpCase):
    browser_size = "320x640"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_filas_em_320(self):
        self._rodar()


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVFilasComputador(_Telas, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_filas_no_computador(self):
        self._rodar()

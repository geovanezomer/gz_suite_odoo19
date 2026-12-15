# -*- coding: utf-8 -*-
"""FR12 no navegador (Chromium do teste), no celular (390, toque) e no computador (1280):

2. a tela **Ligar**: "Número errado" e "Caixa postal" são botões secundários da área (borda,
   cantos, fonte da área — não o botão cru do navegador), numa linha abaixo dos três de resultado,
   que ocupam a largura toda; o roteiro com o fundo da área (a chave que faltava no `area.css` só
   deixava isso valer até 640 px);
4. a **ficha** (Esperando e Para conferir): os três "Upload da …" abaixo da caixa das fotos, o
   "Capturar no balcão" junto, o alerta, o "Enviar" sem JS escondido; nada rola na horizontal.

Vermelhos contra `entrega-2410b`: no computador os dois botões são do navegador e a lista de
resultados não é coluna; a ficha não tem os uploads."""
import odoo
from odoo.tests import HttpCase, tagged

from .comum import AREA
from .test_fr8 import _FR8
from .test_r1_tours import UTIL

LIGAR = UTIL + r"""
(async () => {
    try {
        const form = document.querySelector("[data-gz-ligar-titular]").closest("form");
        const resposta = await fetch(form.action, { method: "POST", body: new FormData(form),
                                                     credentials: "same-origin" });
        const html = await resposta.text();
        document.open(); document.write(html); document.close();
        await esperar(() => document.querySelector(".gz-ligar") && document.styleSheets.length);
        await new Promise((ok) => setTimeout(ok, 700));
        conferirLargura();
        const principal = document.querySelector('[data-gz-resultado="fechou"]');
        const cartao = document.querySelector(".gz-ligar").getBoundingClientRect();
        const caixa = document.querySelector(".gz-ligar-resultados").getBoundingClientRect();
        if (principal.getBoundingClientRect().width < caixa.width - 2) { falhas.push("os três de resultado não ocupam a largura"); }
        const ultimo = document.querySelector('[data-gz-resultado="nao_atendeu"]').getBoundingClientRect();
        const discretos = ["numero_errado", "caixa_postal"].map((r) => document.querySelector(`[data-gz-resultado="${r}"]`));
        for (const botao of discretos) {
            if (!botao) { falhas.push("faltou um botão discreto"); continue; }
            const estilo = getComputedStyle(botao);
            const caixaB = botao.getBoundingClientRect();
            if (parseFloat(estilo.borderTopLeftRadius) < 8) { falhas.push(botao.textContent + ": cantos do navegador"); }
            if (estilo.fontFamily !== getComputedStyle(principal).fontFamily) { falhas.push(botao.textContent + ": fonte do navegador"); }
            if (estilo.backgroundColor !== "rgb(255, 255, 255)") { falhas.push(botao.textContent + ": fundo " + estilo.backgroundColor); }
            if (caixaB.height < 40) { falhas.push(botao.textContent + ": baixo demais " + caixaB.height); }
            if (caixaB.top < ultimo.bottom) { falhas.push(botao.textContent + ": não está abaixo dos três"); }
            if (caixaB.right > cartao.right + 1 || caixaB.left < cartao.left - 1) { falhas.push(botao.textContent + ": sai do cartão"); }
        }
        if (discretos[0] && discretos[1]) {
            const a = discretos[0].getBoundingClientRect(), b = discretos[1].getBoundingClientRect();
            // lado a lado com a mesma largura, ou (no celular) um por linha, cada um com a largura toda
            const linha = Math.abs(a.top - b.top) <= 1;
            if (Math.abs(a.width - b.width) > 2) { falhas.push("os dois discretos com larguras diferentes"); }
            if (!linha && (a.width < caixa.width - 2 || b.top < a.bottom)) { falhas.push("os discretos quebraram torto"); }
            if (window.innerWidth > 640 && !linha) { falhas.push("no computador os dois ficam na mesma linha"); }
        }
        const fundo = getComputedStyle(document.querySelector(".gz-roteiro")).backgroundColor;
        if (fundo === "rgba(0, 0, 0, 0)") { falhas.push("o roteiro sem o fundo da área"); }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

FICHA = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        await esperar(() => document.documentElement.classList.contains("gz-js"));
        const bloco = document.querySelector("[data-gz-substituir]");
        if (!bloco) { falhas.push("sem os uploads"); fim(); return; }
        if (!bloco.closest(".gz-fotos")) { falhas.push("os uploads fora da coluna das fotos"); }
        // V6-FICHA F4: na conferência os botões ficam em "Trocar ou subir foto" (fechado com as fotos completas)
        for (const grupo of bloco.querySelectorAll("details.gz-substituir-grupo:not([open])")) { grupo.open = true; }
        const caixaFotos = document.querySelector(".gz-visor, .gz-sem-foto").getBoundingClientRect();
        // V6-FICHA Q1: "Enviar …" no lugar de "Upload da …"
        const rotulos = ["Enviar nova conta de luz", "Enviar documento com foto", "Enviar selfie"];
        const botoes = Array.from(bloco.querySelectorAll(".gz-substituir-botao"));
        if (botoes.length !== 3) { falhas.push("botões de upload: " + botoes.length); }
        botoes.forEach((botao, i) => {
            const caixa = botao.getBoundingClientRect();
            if (botao.textContent.trim() !== rotulos[i]) { falhas.push("rótulo: " + botao.textContent.trim()); }
            if (caixa.top < caixaFotos.bottom) { falhas.push(rotulos[i] + ": não está abaixo das fotos"); }
            if (caixa.height < 40 || caixa.width < 120) { falhas.push(rotulos[i] + ": pequeno demais"); }
            const arquivo = botao.querySelector("input[type=file]");
            if (!arquivo || arquivo.hasAttribute("capture")) { falhas.push(rotulos[i] + ": o seletor tem de oferecer câmera ou arquivo"); }
        });
        for (const enviar of bloco.querySelectorAll("[data-gz-sem-js]")) {
            if (enviar.offsetParent !== null) { falhas.push("o Enviar sem JS aparece com JS"); }
        }
        const camera = bloco.querySelector('a[href$="/capturar"]');
        if (!camera || camera.offsetParent === null) { falhas.push("sem o Capturar no balcão junto dos uploads"); }
        const alerta = bloco.querySelector(".gz-alerta");
        if (!alerta || !alerta.textContent.includes("Substituí-las não reprova")) { falhas.push("sem o alerta"); }
        else if (alerta.getBoundingClientRect().top < botoes[2].getBoundingClientRect().bottom) { falhas.push("o alerta não está abaixo dos botões"); }
        if (document.querySelectorAll('a[href$="/capturar"]').length !== 1) { falhas.push("Capturar no balcão repetido na ficha"); }
        if (window.innerWidth <= 400) {
            const largura = bloco.getBoundingClientRect().width;
            botoes.forEach((botao) => {
                if (botao.getBoundingClientRect().width < largura * 0.7) { falhas.push("no celular, um por linha"); }
            });
        }
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""


class _TelasFR12(_FR8):

    def _rodar_ligar(self):
        docs = self.d1["documentos"]
        self._atrasar(docs, 5)
        self.browser_js(AREA + "/pedido/%d" % docs.id, LIGAR, login=self.recep1.login,
                        timeout=120)

    def _rodar_fichas(self):
        for chave in ("documentos", "conferir_cadastro"):
            self.browser_js(AREA + "/pedido/%d" % self.d1[chave].id, FICHA,
                            login=self.recep1.login, timeout=120)


@tagged("post_install", "-at_install", "gz_up_fr12", "gz_portal_recepcao")
class TestFR12Celular(_TelasFR12, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_ligar_no_celular(self):
        self._rodar_ligar()

    @odoo.tests.no_retry
    def test_ficha_no_celular(self):
        self._rodar_fichas()


@tagged("post_install", "-at_install", "gz_up_fr12", "gz_portal_recepcao")
class TestFR12Computador(_TelasFR12, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_ligar_no_computador(self):
        self._rodar_ligar()

    @odoo.tests.no_retry
    def test_ficha_no_computador(self):
        self._rodar_fichas()

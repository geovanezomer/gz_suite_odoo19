# -*- coding: utf-8 -*-
"""Obra 0811, L3 — a ficha no navegador (Chromium do teste), com o `conferencia.js` de verdade.

No celular (390×844 e 320×640, toque) e no computador (1280×800 e 1366×768), nos temas claro e escuro
(`data-tema` no `<html>`): a página nunca rola na horizontal; o Aprovar só liga com tudo marcado e a UC
com 4 números (sem veredito no navegador); a contagem e a barra andam; "Não confere" desliga e avisa;
no computador, ao marcar o item 6 a foto continua à vista (a coluna das fotos fica parada) e os
"Upload da …" se alcançam rolando a coluna; as setas movem a foto ampliada (BF-20); o "Algo não
confere…" abre no `<dialog>`, o "Voltar" fecha e devolve o foco; a foto grande sai reduzida a 1600 px
(BF-16); o botão CLICADO fica desligado e o "Voltar" do navegador (pageshow) religa; o texto dos botões
Confere/Não marcados e do Aprovar tem contraste ≥ 4,5 nos dois temas.

Vermelhos contra o main sem o L3: sem `progress`/contagem, sem diálogo, sem as setas, sem a redução,
o "um clique só" desliga todos os botões do formulário e não religa no `pageshow`."""
import odoo
from odoo.tests import HttpCase, tagged

from .comum import AREA
from .test_r1_tours import UTIL
from .test_v_ficha import _Ficha

CONTRASTE = r"""
const rgb = (s) => s.match(/[\d.]+/g).slice(0, 3).map(Number);
const lum = (c) => { const f = (v) => { v /= 255; return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]); };
const fundoDe = (el) => { for (let e = el; e; e = e.parentElement) { const c = getComputedStyle(e).backgroundColor;
    if (!/rgba\(.*, 0\)$/.test(c) && c !== "transparent") return rgb(c); } return [255, 255, 255]; };
const contraste = (el) => { const a = lum(rgb(getComputedStyle(el).color)), b = lum(fundoDe(el));
    return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05); };
"""

FICHA = UTIL + CONTRASTE + r"""
(async () => {
  try {
    const espera = (ms) => new Promise((ok) => setTimeout(ok, ms));
    const largura = document.documentElement.clientWidth;
    for (const tema of ["claro", "escuro"]) {
      document.documentElement.setAttribute("data-tema", tema);
      await espera(100);
      conferirLargura();
      const form = document.getElementById("gz-conf-form");
      const aprovar = form.querySelector("[data-gz-aprovar]");
      const contagem = form.querySelector("[data-gz-contagem]");
      const barra = form.querySelector("progress.gz-prog");
      if (tema === "claro") {
        if (!aprovar.disabled) falhas.push("Aprovar começou ligado");
        for (const n of [1, 2, 3, 5]) form.querySelector(`input[name="c${n}"][value="sim"]`).click();
        const uc = form.querySelector('input[name="uc4"]');
        uc.value = "12a3"; uc.dispatchEvent(new Event("input", { bubbles: true }));
        if (uc.value !== "123") falhas.push("a UC aceitou letra");
        if (!aprovar.disabled) falhas.push("Aprovar ligou com 3 números");
        uc.value = "0000"; uc.dispatchEvent(new Event("input", { bubbles: true }));
        form.querySelector('input[name="c6"][value="sim"]').click();
        await espera(500);
        if (aprovar.disabled) falhas.push("Aprovar não ligou com tudo");
        if (contagem.textContent.trim() !== "Tudo conferido" || barra.value !== barra.max) falhas.push("contagem: " + contagem.textContent);
        const visor = document.querySelector(".gz-visor").getBoundingClientRect();
        if (largura >= 1024 && (visor.top < 0 || visor.top > innerHeight - 120)) falhas.push("foto fora da tela no item 6: " + visor.top);
        form.querySelector('input[name="c2"][value="nao"]').click();
        if (!aprovar.disabled || form.querySelector(".gz-aviso-nao").hidden) falhas.push("Não confere não desligou/avisou");
        form.querySelector('input[name="c2"][value="sim"]').click();
      }
      for (const el of [aprovar, ...form.querySelectorAll(".gz-chk-sim:has(input:checked)")]) {
        const x = contraste(el);
        if (x < 4.5) falhas.push(`contraste ${tema} ${el.className}: ${x.toFixed(2)}`);
      }
      // alvo ≥ 44 px no celular
      if (largura <= 860) {
        for (const el of form.querySelectorAll(".gz-chk-sim, .gz-chk-nao, .gz-btn")) {
          const h = el.getBoundingClientRect().height;
          if (h > 0 && h < 43.5) { falhas.push(`alvo pequeno: ${el.className} "${el.textContent.trim().slice(0, 30)}" ${h.toFixed(1)}px`); break; }
        }
      }
    }
    // uploads alcançáveis (no computador, rolando a coluna das fotos)
    // V6-FICHA F4: o bloco "Trocar ou subir foto" fechado (fotos completas) abre com um toque
    for (const resumo of document.querySelectorAll("details.gz-substituir-grupo:not([open]) > summary")) { resumo.click(); }
    const ultimo = [...document.querySelectorAll(".gz-substituir-botao")].pop();
    ultimo.scrollIntoView({ block: "center", behavior: "instant" });
    await espera(100);
    const u = ultimo.getBoundingClientRect();
    if (u.bottom > innerHeight + 1 || u.top < 0) falhas.push(`upload inalcançável: ${u.top.toFixed(0)}..${u.bottom.toFixed(0)} de ${innerHeight}, rolagem ${scrollY}/${document.documentElement.scrollHeight}`);
    // as setas movem a foto ampliada
    const giro = () => document.querySelector(".gz-visor-painel:not([hidden]) .gz-visor-giro");
    document.querySelector('[data-gz-zoom="1"]').click();
    const visor = document.querySelector(".gz-visor");
    visor.focus();
    visor.dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowLeft", bubbles: true, cancelable: true }));
    // a foto anda para a direita (até o limite da foto ampliada: a foto do teste é pequena)
    const m = /translate\((-?[\d.]+)px/.exec(giro().style.transform || "");
    if (!m || !(+m[1] > 0)) falhas.push("seta: " + giro().style.transform);
    // "Algo não confere…": abre, o Voltar fecha e devolve o foco
    const abrir = document.querySelector("[data-gz-abrir-algo]");
    abrir.focus(); abrir.click(); await espera(100);
    const dlg = document.getElementById("gz-dlg-algo");
    if (!dlg.open) falhas.push("Algo não confere… não abriu");
    dlg.querySelector("[data-gz-fechar-dialogo]").click(); await espera(100);
    if (dlg.open || document.activeElement !== abrir) falhas.push("o diálogo não fechou ou o foco não voltou");
    conferirLargura();
  } catch (e) { falhas.push(e.message); }
  fim();
})();
"""

UPLOAD = UTIL + r"""
(async () => {
  try {
    const form = document.querySelector("[data-gz-enviar-ao-escolher]");
    const campo = form.querySelector("input[type=file]");
    let enviado = null;
    form.submit = () => { enviado = campo.files[0]; };
    const tela = document.createElement("canvas"); tela.width = 3200; tela.height = 2400;
    tela.getContext("2d").fillRect(0, 0, 10, 10);
    const blob = await new Promise((ok) => tela.toBlob(ok, "image/jpeg", 0.9));
    const lista = new DataTransfer(); lista.items.add(new File([blob], "grande.jpg", { type: "image/jpeg" }));
    campo.files = lista.files; campo.dispatchEvent(new Event("change", { bubbles: true }));
    await esperar(() => enviado);
    const img = await createImageBitmap(enviado);
    if (Math.max(img.width, img.height) !== 1600) falhas.push(`não reduziu: ${img.width}x${img.height}`);
    window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
    if (form.hasAttribute("data-gz-enviando")) falhas.push("pageshow não religou o upload");
  } catch (e) { falhas.push(e.message); }
  fim();
})();
"""

UM_CLIQUE = UTIL + r"""
(async () => {
  try {
    // um clique só: o botão CLICADO desliga; o "Voltar" do navegador (pageshow) religa
    const botao = document.querySelector("#gz-conteudo form [data-gz-uma-vez]");
    botao.form.addEventListener("submit", (e) => e.preventDefault());
    botao.click(); await new Promise((ok) => setTimeout(ok, 50));
    if (!botao.disabled) falhas.push("o botão clicado não desligou");
    window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true }));
    if (botao.disabled || botao.form.hasAttribute("data-gz-enviando")) falhas.push("pageshow não religou o botão");
    conferirLargura();
  } catch (e) { falhas.push(e.message); }
  fim();
})();
"""


class _TelasFicha(_Ficha):

    def _rodar(self, upload=False):
        login = self.recep1.login
        pagina = AREA + "/pedido/%d" % self.cad.id
        self.browser_js(pagina, FICHA, login=login, timeout=120)
        if upload:
            self.browser_js(pagina, UPLOAD, login=login, timeout=120)
            self.browser_js(pagina + "/nao_fui_eu", UM_CLIQUE, login=login, timeout=120)


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVFichaTelas390(_TelasFicha, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_ficha_390(self):
        self._rodar(upload=True)


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVFichaTelas320(_TelasFicha, HttpCase):
    browser_size = "320x640"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_ficha_320(self):
        self._rodar()


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVFichaTelas1280(_TelasFicha, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_ficha_1280(self):
        self._rodar(upload=True)


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVFichaTelas1366(_TelasFicha, HttpCase):
    browser_size = "1366x768"

    @odoo.tests.no_retry
    def test_ficha_1366(self):
        self._rodar()

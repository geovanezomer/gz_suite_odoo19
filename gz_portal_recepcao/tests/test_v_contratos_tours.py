# -*- coding: utf-8 -*-
"""Obra 0811 · L4 — as telas de contrato no navegador, no celular (390, toque), no celular estreito
(320) e no computador (1280): o Contrato novo em 3 passos (só o passo atual aparece; "Continuar"
confere o passo; Enter num campo do passo 1 não envia o formulário pela metade — BF-02; o aviso do
passo 3 mostra o celular e o e-mail digitados — D-V9), o CEP pelo SERVIDOR (o JS chama
`/recepcao/contratos/cep`, nunca o ViaCEP), o parentesco que vem "Outro vínculo" no bloco do dependente, e o
Contrato de dependentes (Excluir → "O que vai acontecer" ao vivo; o e-mail não é campo). A página
nunca rola na horizontal.

Vermelho contra o main de antes do L4: não há `#gz-passo-1`, o CEP chama o ViaCEP, o parentesco vem
"Filho(a)" e o Editar não tem a prévia ao vivo."""
import odoo
from odoo.tests import HttpCase, tagged

from .comum import AREA
from .comum_r3 import NOVO
from .comum_r4 import _R4
from .test_r1_tours import UTIL

CONTRATO = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const form = document.getElementById("gz-contrato");
        const passo = (n) => document.getElementById("gz-passo-" + n);
        await esperar(() => form.getAttribute("data-gz-passos") === "js");
        if (passo(2).hidden !== true || passo(3).hidden !== true || passo(1).hidden) { falhas.push("mais de um passo aparece"); }
        // o CEP pelo servidor: a página chama a rota da área (a resposta aqui é de mentira)
        const chamadas = [];
        const original = window.fetch;
        window.fetch = (url, opcoes) => {
            chamadas.push(String(url));
            if (String(url).includes("viacep")) { falhas.push("chamou o ViaCEP"); }
            return Promise.resolve(new Response(JSON.stringify({ok: true, rua: "Rua das Flores", bairro: "Centro",
                cidade: "Morro da Fumaça", uf: "SC", erro: ""}), {headers: {"Content-Type": "application/json"}}));
        };
        const cep = document.getElementById("gz-cep");
        cep.value = "88830-000";
        cep.dispatchEvent(new KeyboardEvent("keydown", {key: "Enter", bubbles: true, cancelable: true}));
        await esperar(() => document.getElementById("gz-rua").value === "Rua das Flores");
        window.fetch = original;
        if (chamadas.join() !== "/recepcao/contratos/cep") { falhas.push("CEP chamou: " + chamadas.join()); }
        if (passo(2).hidden !== true) { falhas.push("Enter no CEP mudou de passo"); }
        // "Continuar" com o passo incompleto não avança
        form.querySelector('[data-gz-continuar="2"]').click();
        if (!passo(2).hidden) { falhas.push("avançou com o passo 1 incompleto"); }
        const valor = (id, v) => { const c = document.getElementById(id); c.value = v; c.dispatchEvent(new Event("input", { bubbles: true })); c.dispatchEvent(new Event("change", { bubbles: true })); };
        document.getElementById("gz-convenio").selectedIndex = 1;
        valor("gz-nome", "Maria da Conceição dos Santos D'Ávila Bittencourt"); valor("gz-cpf", "390.533.447-05");
        valor("gz-sexo", "F");  // V4 (PRD-2): o sexo não vem mais escolhido
        valor("gz-nasc", "1954-02-28"); valor("gz-cel", "(48) 99917-4950");
        valor("gz-email", "maria.da.conceicao@exemplo.com.br");
        valor("gz-uc", "3070333307"); valor("gz-num", "120");
        conferirLargura();
        // BF-02: Enter num campo do passo 1 = "Continuar" (não envia)
        let enviou = false;
        window.addEventListener("submit", (evento) => { enviou = true; evento.preventDefault(); }, true);
        const nome = document.getElementById("gz-nome");
        nome.focus();
        nome.dispatchEvent(new KeyboardEvent("keydown", {key: "Enter", bubbles: true, cancelable: true}));
        await esperar(() => !passo(2).hidden);
        if (enviou) { falhas.push("Enter enviou o formulário"); }
        if (!passo(1).hidden) { falhas.push("o passo 1 continua aparecendo"); }
        // o dependente: o parentesco vem "Outro vínculo" e não é obrigatório (dono, 12:53)
        document.querySelector("[data-gz-add-dep]").click();
        const bloco = await esperar(() => document.querySelector("#gz-deps .gz-dep-bloco"));
        const parentesco = bloco.querySelector('[name="dep_parentesco"]');
        if (parentesco.value !== "outro" || parentesco.required) { falhas.push("parentesco: " + parentesco.value + " / obrigatório " + parentesco.required); }
        bloco.querySelector('[name="dep_nome"]').value = "Ana Bittencourt";
        const nasc = bloco.querySelector('[name="dep_data_nascimento"]');
        nasc.value = "2019-12-31"; nasc.dispatchEvent(new Event("change", { bubbles: true }));
        form.querySelector('[data-gz-continuar="3"]').click();
        await esperar(() => !passo(3).hidden);
        conferirLargura();
        // D-V9: o celular e o e-mail digitados no aviso; sem "Continuar" no último passo
        const canais = passo(3).textContent.replace(/\s+/g, " ");
        for (const esperado of ["O termo vai pelo WhatsApp e o mesmo código vai também pelo e-mail.",
                                "(48) 99917-4950", "maria.da.conceicao@exemplo.com.br"]) {
            if (!canais.includes(esperado)) { falhas.push("passo 3 sem: " + esperado); }
        }
        const visiveis = Array.from(passo(3).querySelectorAll("button")).filter((b) => b.offsetParent);
        if (visiveis.some((b) => b.textContent.includes("Continuar"))) { falhas.push("Continuar no último passo"); }
        for (const b of visiveis) {
            if (window.innerWidth <= 860 && b.getBoundingClientRect().height < 43.5) { falhas.push("alvo pequeno: " + b.textContent.trim()); }
        }
        if (enviou) { falhas.push("algo enviou o formulário"); }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

EDITAR = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const form = document.getElementById("gz-editar");
        await esperar(() => form.hasAttribute("data-gz-pronto"));
        if (form.querySelector('[name="email"]')) { falhas.push("o e-mail é campo no Editar"); }
        const previa = document.querySelector("[data-gz-previa-viva]");
        const excluir = await esperar(() => Array.from(form.querySelectorAll("[data-gz-excluir-dep]")).find((b) => !b.hidden && b.offsetParent));
        const antes = previa.textContent.replace(/\s+/g, " ");
        excluir.click();
        const bloco = excluir.closest(".gz-dep-atual");
        await esperar(() => bloco.classList.contains("gz-dep-sai-on"));
        const motivo = bloco.querySelector("select[data-gz-sai]");
        if (motivo) {
            motivo.selectedIndex = 1; motivo.dispatchEvent(new Event("change", { bubbles: true }));
        }
        await esperar(() => previa.textContent.replace(/\s+/g, " ") !== antes);
        if (!previa.textContent.includes("Termo de exclusão")) { falhas.push("a prévia não mostra a exclusão: " + previa.textContent.replace(/\s+/g, " ")); }
        conferirLargura();
        // Enter num campo não envia a revisão pela metade (BF-02)
        let enviou = false;
        window.addEventListener("submit", (evento) => { enviou = true; evento.preventDefault(); }, true);
        const num = document.getElementById("gz-num");
        num.dispatchEvent(new KeyboardEvent("keydown", {key: "Enter", bubbles: true, cancelable: true}));
        await new Promise((ok) => setTimeout(ok, 300));
        if (enviou) { falhas.push("Enter enviou o Editar"); }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""


class _TelasContratos(_R4):

    def _rodar(self):
        self.browser_js(NOVO, CONTRATO, login=self.recep.login, timeout=120)
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self.browser_js(AREA + "/editar/%d" % vinculo.id, EDITAR, login=self.recep.login,
                        timeout=120)


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVContratosCelular(_TelasContratos, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_contratos_no_celular(self):
        self._rodar()


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVContratosEstreito(_TelasContratos, HttpCase):
    browser_size = "320x640"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_contratos_no_celular_estreito(self):
        self._rodar()


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVContratosComputador(_TelasContratos, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_contratos_no_computador(self):
        self._rodar()

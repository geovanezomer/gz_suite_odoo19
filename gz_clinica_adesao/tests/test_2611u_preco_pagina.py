# -*- coding: utf-8 -*-
"""14/11 (dono): o preço em destaque da landing page acompanha o convênio escolhido no bloco.

A página (HTML do site, fora do módulo) marca os pontos com atributos:
* `data-gz-preco-dependente` — o valor ("R$ 21,81"); sem convênio fica o texto da página;
* `data-gz-preco-convenio` — recebe ", no convênio <nome>" (vazio sem convênio);
* `data-gz-preco-prefixo="por"` — o "a partir de" vira o texto do atributo com convênio;
* `data-gz-chamada` — a frase principal; com convênio que tem "Chamada no site", vira essa frase
  (14/11, dono: "A mensagem da Cooperaliança não pode incluir dentista... Consultas médicas para
  família"). Sem a chamada no convênio: fica o texto da página.
O valor é o `valor_dependente` do convênio e a chamada é `gz_adesao_chamada`, mandados em
`/adesao/api/opcoes`. Página sem os atributos: nada muda.

19/11 (dono): o bloco volta a abrir em "Escolha o seu convênio" (desfaz o "primeiro da lista já
escolhido" de 14/11): sem convênio, a página fica com o texto dela (a chamada e o "a partir de").
Com UM convênio só na lista, ele continua escolhido.

Vermelho contra 0811u: `opcoes` não mandava o valor e o bloco não mexia na página. Vermelho contra
0811v (45b921f): sem a chamada. Vermelho contra 0811w (faab0c0): abria com o primeiro convênio
escolhido."""
from unittest.mock import patch

import odoo.tests
from odoo.tests import HttpCase, tagged
from odoo.tests.common import ChromeBrowser
from odoo.tools import mute_logger

from .test_m2_funil_curto import SILENCIO, _M2, _M2Tour

ORIGINAL = "Médico e dentista para toda a família"
CHAMADA_CARA = "Consultas médicas para família"

# A landing, como no site: os pontos marcados já estão no HTML ANTES de o bloco começar. Vai como
# script de todo documento novo e insere assim que o <body> existe (antes de qualquer script dele).
LANDING = r"""
(() => {
    const por = () => {
        if (!document.body) { return false; }
        const h1 = document.createElement("h1");
        h1.id = "gzqa-h1";
        h1.innerHTML = '<span data-gz-chamada>__ORIGINAL__</span>* '
            + '<span data-gz-preco-prefixo="por">a partir de</span> '
            + '<span data-gz-preco-dependente>R$ 21,81</span> por mês';
        const legenda = document.createElement("p");
        legenda.id = "gzqa-legenda";
        legenda.innerHTML = 'Valor mensal individual, cobrado por dependente<span data-gz-preco-convenio></span>.';
        document.body.prepend(legenda);
        document.body.prepend(h1);
        return true;
    };
    if (!por()) {
        const obs = new MutationObserver(() => { if (por()) { obs.disconnect(); } });
        // no documento novo ainda não há <html>: observa o próprio documento
        obs.observe(document, {childList: true, subtree: true});
    }
})();
"""

ROTEIRO = r"""
(async () => {
    const falhas = [];
    const esperar = async (f, ms) => {
        const fim = Date.now() + (ms || 20000);
        while (Date.now() < fim) { const v = f(); if (v) { return v; } await new Promise((ok) => setTimeout(ok, 100)); }
        throw new Error("tempo esgotado esperando a tela");
    };
    try {
        const qual = await esperar(() => document.querySelector("select[data-gz-convenio]"));
        const h1 = document.getElementById("gzqa-h1");
        const legenda = document.getElementById("gzqa-legenda");
        const preco = h1.querySelector("[data-gz-preco-dependente]");
        const prefixo = h1.querySelector("[data-gz-preco-prefixo]");
        const chamada = h1.querySelector("[data-gz-chamada]");
        const conv = legenda.querySelector("[data-gz-preco-convenio]");
        // ao abrir: "Escolha o seu convênio", e a página com o texto DELA
        if (qual.value !== "") { falhas.push("ao abrir, escolhido: '" + qual.value + "' (esperado nenhum)"); }
        if (preco.textContent !== "R$ 21,81") { falhas.push("preço ao abrir: " + preco.textContent); }
        if (prefixo.textContent !== "a partir de") { falhas.push("prefixo ao abrir: " + prefixo.textContent); }
        if (chamada.textContent !== "__ORIGINAL__") { falhas.push("chamada ao abrir: " + chamada.textContent); }
        if (conv.textContent) { falhas.push("legenda ao abrir: " + conv.textContent); }
        const opcao = [...qual.options].find((o) => /Coop Auto/i.test(o.textContent));
        const outro = [...qual.options].find((o) => /Coop Cara/i.test(o.textContent));
        const escolher = (o) => { qual.value = o; qual.dispatchEvent(new Event("change", {bubbles: true})); };
        escolher(opcao.value);
        if (preco.textContent !== "R$ 36,00") { falhas.push("preço da Coop Auto: " + preco.textContent); }
        if (prefixo.textContent !== "por") { falhas.push("prefixo: " + prefixo.textContent); }
        if (!/no convênio .*Coop Auto/.test(conv.textContent)) { falhas.push("legenda: " + conv.textContent); }
        if (chamada.textContent !== "__ORIGINAL__") { falhas.push("chamada da Coop Auto (sem chamada própria): " + chamada.textContent); }
        escolher(outro.value);
        if (preco.textContent !== "R$ 21,81") { falhas.push("preço da Coop Cara: " + preco.textContent); }
        if (chamada.textContent !== "__CHAMADA_CARA__") { falhas.push("chamada da Coop Cara: " + chamada.textContent); }
        escolher("");
        if (preco.textContent !== "R$ 21,81" || prefixo.textContent !== "a partir de" || conv.textContent
                || chamada.textContent !== "__ORIGINAL__") {
            falhas.push("sem convênio não voltou ao texto da página: " + h1.textContent + " | " + conv.textContent);
        }
    } catch (e) { falhas.push(e.message); }
    if (falhas.length) { console.error("FALHAS: " + falhas.join(" | ")); } else { console.log("test successful"); }
})();
"""


def _reais(valor):
    return "R$ " + ("%.2f" % valor).replace(".", ",")


@tagged("post_install", "-at_install", "gz_adesao_up")
class TestPrecoNaPaginaApi(_M2, HttpCase):

    def test_opcoes_manda_o_valor_e_a_chamada_de_cada_convenio(self):
        self.coop.valor_dependente = 21.81
        self.coop.gz_adesao_chamada = CHAMADA_CARA
        r = self._rpc("/adesao/api/opcoes")
        conv = [c for c in r["convenios"] if c["id"] == self.coop.id][0]
        self.assertEqual(conv["valor_dependente"], 21.81)
        self.assertEqual(conv["chamada"], CHAMADA_CARA)
        # o convênio fixo (?convenio=<endereço ou id>, como no link do anúncio)
        fixo = self._rpc("/adesao/api/opcoes", convenio=str(self.coop.id))
        self.assertEqual(fixo["fixo"]["id"], self.coop.id)
        self.assertEqual(fixo["fixo"]["valor_dependente"], 21.81)
        self.assertEqual(fixo["fixo"]["chamada"], CHAMADA_CARA)
        # sem chamada no convênio: vazio (a página fica com o texto dela)
        self.coop.gz_adesao_chamada = False
        r = self._rpc("/adesao/api/opcoes")
        conv = [c for c in r["convenios"] if c["id"] == self.coop.id][0]
        self.assertEqual(conv["chamada"], "")


@tagged("post_install", "-at_install", "gz_adesao_up")
class TestPrecoNaPaginaNavegador(_M2Tour, HttpCase):
    browser_size = "390x844"

    @odoo.tests.no_retry
    def test_o_preco_e_a_chamada_da_pagina_acompanham_o_convenio(self):
        Partner = self.env["res.partner"]
        self.coop.valor_dependente = 36.0
        cara = Partner.create({
            "name": "Coop Cara", "is_company": True, "is_convenio": True, "gz_adesao_ativo": True,
            "gz_adesao_nome": "Coop Cara", "valor_dependente": 21.81,
            "gz_adesao_chamada": CHAMADA_CARA,
            "convenio_company_id": self.coop.convenio_company_id.id})
        # só os dois na lista (a base de teste pode ter outros convênios ligados)
        Partner.search([("is_convenio", "=", True), ("gz_adesao_ativo", "=", True),
                        ("id", "not in", (self.coop | cara).ids)]).write({"gz_adesao_ativo": False})
        roteiro = (ROTEIRO
                   .replace("__CHAMADA_CARA__", CHAMADA_CARA)
                   .replace("__ORIGINAL__", ORIGINAL))
        landing = LANDING.replace("__ORIGINAL__", ORIGINAL)
        original = ChromeBrowser.navigate_to

        def navegar(navegador, url, wait_stop=False):
            navegador._websocket_request("Page.addScriptToEvaluateOnNewDocument",
                                         params={"source": landing})
            return original(navegador, url, wait_stop=wait_stop)

        with patch.object(ChromeBrowser, "navigate_to", navegar), mute_logger(*SILENCIO):
            self.browser_js("/adesao", roteiro, timeout=120)

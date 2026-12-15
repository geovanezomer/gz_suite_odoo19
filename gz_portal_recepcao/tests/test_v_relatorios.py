# -*- coding: utf-8 -*-
"""Obra 0811 · REL: as telas "Relatórios de contratos" e "Auditoria" no navegador, no celular (390,
toque), no celular estreito (320) e no computador (1280): a página nunca rola na horizontal (a tabela
do relatório rola só dentro do cartão); a pergunta "Você já enviou…?" aparece logo depois de baixar e
o "Ainda não" a fecha com o "Quando enviar…"; o "Intervalo" mostra as datas; na Auditoria, até 640 px
cada linha vira cartão (cada célula com o seu rótulo). E as capturas, claro e escuro (o PNG fica na
pasta `screenshots` do Odoo, em `rel_0811/`; só com `--test-tags gz_capturas`)."""
import base64
import re
import unittest
import pathlib
from unittest.mock import patch

import odoo
from odoo.tests import HttpCase, common, tagged

from .comum import AREA
from .test_0811_relatorios import CenarioRelatorios
from .test_r1_tours import UTIL

RELATORIOS = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const tela = document.querySelector(".gz-tela-relatorio");
        if (!tela) { falhas.push("sem a tela"); fim(); return; }
        // D-V7: só os dois "Baixar"; a tabela rola dentro do cartão, não a página
        const baixar = Array.from(tela.querySelectorAll("[data-gz-exportar]")).map((b) => b.textContent.trim());
        if (baixar.join("|") !== "Baixar relatório em PDF|Baixar pacote (relatório + contratos em PDF)") { falhas.push("os botões: " + baixar); }
        const folha = tela.querySelector(".gz-rel-folha");
        if (!folha || getComputedStyle(folha).overflowX === "visible") { falhas.push("a tabela não rola dentro do cartão"); }
        for (const botao of tela.querySelectorAll("[data-gz-exportar], [data-gz-visualizar]")) {
            if (botao.getBoundingClientRect().right > document.documentElement.clientWidth + 1) { falhas.push("botão sai da tela"); }
            if (window.innerWidth <= 860 && botao.getBoundingClientRect().height < 43.5) { falhas.push("alvo pequeno: " + botao.textContent.trim()); }
        }
        // o "Intervalo" mostra as datas (sem JS: CSS); a data tem 16 px (o iPhone não amplia)
        const intervalo = tela.querySelector('input[name="periodo"][value="intervalo"]');
        intervalo.closest("label").click();
        const de = document.getElementById("gz-rde");
        await esperar(() => getComputedStyle(de).display !== "none" && de.offsetParent);
        if (parseFloat(getComputedStyle(de).fontSize) < 16) { falhas.push("data com letra < 16px"); }
        conferirLargura();
        // item 2: baixar → a pergunta deste arquivo; "Ainda não" fecha e diz o que fazer
        const faixa = document.getElementById("gz-rel-enviou-js");
        window.addEventListener("submit", (evento) => evento.preventDefault());
        tela.querySelector('[data-gz-exportar="relatorio"]').click();
        await esperar(() => !faixa.hidden);
        conferirLargura();
        faixa.querySelector("[data-gz-enviou-depois]").click();
        if (!faixa.hidden || document.getElementById("gz-rel-depois").hidden) { falhas.push("Ainda não"); }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

AUDITORIA = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const celula = document.querySelector(".gz-aud-tabela tbody td");
        if (!celula) { falhas.push("sem linhas"); fim(); return; }
        const rotulo = getComputedStyle(celula, "::before").content;
        const cartao = rotulo && rotulo !== "none" && rotulo !== "normal";
        if (cartao !== (window.innerWidth <= 640)) { falhas.push("cartão errado nesta largura: " + rotulo); }
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

#: a captura: o tema, e a parte da página que interessa no alto
CAPTURA = r"""
document.documentElement.setAttribute("data-tema", "__TEMA__");
const alvo = document.querySelector("__ALVO__");
if (alvo) { alvo.scrollIntoView({block: "start"}); }
setTimeout(() => console.log("test successful"), 400);
"""


class _TelasRelatorios(CenarioRelatorios):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_relatorios()

    def _capturar(self, url, login, nome):
        """A captura logo depois do "test successful" (o navegador do browser_js ainda está
        aberto): o PNG vai para `<screenshots do Odoo>/rel_0811/`."""
        original = common.ChromeBrowser._wait_code_ok
        for tema in ("claro", "escuro"):
            for alvo in (".gz-tela", ".gz-tabela-rolar, .gz-vazio-cartao"):
                prefixo = "rel_%s_%s_%s_%s_" % (nome, tema, re.split(r"[x,]", self.browser_size)[0],
                                                "topo" if alvo == ".gz-tela" else "lista")

                def capturando(navegador, *args, _prefixo=prefixo, **kw):
                    original(navegador, *args, **kw)
                    imagem = navegador._websocket_request("Page.captureScreenshot", params={})
                    pasta = pathlib.Path(odoo.tools.config["screenshots"]) / "rel_0811"
                    pasta.mkdir(parents=True, exist_ok=True)
                    (pasta / (_prefixo.rstrip("_") + ".png")).write_bytes(
                        base64.b64decode(imagem["data"]))

                with patch.object(common.ChromeBrowser, "_wait_code_ok", capturando):
                    self.browser_js(url, CAPTURA.replace("__TEMA__", tema).replace("__ALVO__", alvo),
                                    login=login, timeout=60)

    def _rodar(self, capturar=False):
        recep = self.recep[self.u1.id]
        self._entrar(recep)
        # um relatório baixado e sem resposta: a faixa aparece na página
        html = self.url_open(AREA + "/relatorio?relatorio=cancelamento&periodo=7").text
        self.url_open(AREA + "/relatorio/pdf", data={"csrf_token": self._csrf(html), "relatorio": "cancelamento",
                                                     "periodo": "7"})
        self.env["gz.recepcao.log"].with_user(recep)._gz_registrar(
            "aprovou", empresa=self.u1, pedido=self.dados[self.u1.id]["conferir"])
        for relatorio in ("inclusao", "exclusao", "cancelamento"):
            self.browser_js(AREA + "/relatorio?relatorio=%s&periodo=7" % relatorio, RELATORIOS,
                            login=recep.login, timeout=120)
        self.browser_js(AREA + "/auditoria", AUDITORIA, login=recep.login, timeout=120)
        if capturar:
            self._capturar(AREA + "/relatorio?relatorio=cancelamento&periodo=7", recep.login, "relatorio")
            self._capturar(AREA + "/auditoria", recep.login, "auditoria")


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVRelatoriosCelular(_TelasRelatorios, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_relatorios_no_celular(self):
        self._rodar()


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVRelatoriosEstreito(_TelasRelatorios, HttpCase):
    browser_size = "320x640"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_relatorios_no_celular_estreito(self):
        self._rodar()


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVRelatoriosComputador(_TelasRelatorios, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_relatorios_no_computador(self):
        self._rodar()


# ── as capturas (claro/escuro × 390/1280): fora da suíte padrão ─────────────
# Só com a tag pedida de propósito (`--test-tags gz_capturas`): usam APIs internas do navegador do
# teste do Odoo 19 e fazem 16 páginas a mais. `-standard` as tira do `--test-enable` sem tag; e quem
# roda `/gz_portal_recepcao` (o módulo inteiro) também não as roda sem pedir a tag.
class _CapturasRelatorios(_TelasRelatorios):

    @classmethod
    def setUpClass(cls):
        if "gz_capturas" not in (odoo.tools.config.get("test_tags") or ""):
            raise unittest.SkipTest("capturas só com --test-tags gz_capturas")
        super().setUpClass()


@tagged("post_install", "-at_install", "-standard", "gz_capturas")
class TestCapturasRelatoriosCelular(_CapturasRelatorios, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_capturas_no_celular(self):
        self._rodar(capturar=True)


@tagged("post_install", "-at_install", "-standard", "gz_capturas")
class TestCapturasRelatoriosComputador(_CapturasRelatorios, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_capturas_no_computador(self):
        self._rodar(capturar=True)

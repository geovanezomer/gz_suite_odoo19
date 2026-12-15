# -*- coding: utf-8 -*-
"""BUG (dono, 12/11 11:40): "Começar do zero" não limpava o formulário.

Causa: o botão apagava o rascunho e recarregava a página — mas, ao sair da página, o próprio
rascunho (o `visibilitychange` "hidden" e o salvamento atrasado de 400 ms, disparado pelos campos que
a restauração acabou de preencher) GRAVAVA de novo o que estava na tela. A página voltava com o
aviso "Recuperamos o que você tinha digitado" e tudo preenchido.

O teste precisa atravessar recarregamentos: o roteiro vai para o navegador como script de TODO
documento novo (`Page.addScriptToEvaluateOnNewDocument`) e segue pela fase guardada na aba:
0) digita o nome (o rascunho guarda) e recarrega; 1) confere que foi recuperado e clica "Começar do zero";
2) confere a página nova: sem o aviso, o nome vazio e nada guardado.
Vermelho contra 400bacb: o aviso volta e o nome continua preenchido."""
from unittest.mock import patch

import odoo
from odoo.tests import HttpCase, tagged
from odoo.tests.common import ChromeBrowser

from .comum import AREA, CenarioRecepcao

ROTEIRO = r"""
(() => {
    if (!location.pathname.endsWith("/recepcao/contratos/contrato/novo")) { return; }
    const FASE = "gzqa-zero:fase";
    const falhar = (texto) => console.error("FALHAS: " + texto);
    const chave = () => "gzrc-rascunho:" + (document.body.getAttribute("data-gz-u") || "0") + ":"
        + (document.body.getAttribute("data-gz-unidade") || "0") + ":" + location.pathname;
    window.addEventListener("load", () => setTimeout(() => {
        try {
            const fase = sessionStorage.getItem(FASE) || "0";
            const nome = document.getElementById("gz-nome");
            const aviso = document.querySelector(".gz-rascunho-aviso");
            if (fase === "0") {
                // como a recepcionista: digita, e o rascunho guarda sozinho
                nome.value = "Maria Rascunho Antigo";
                nome.dispatchEvent(new Event("input", {bubbles: true}));
                sessionStorage.setItem(FASE, "1");
                setTimeout(() => {
                    if (!sessionStorage.getItem(chave())) { falhar("cenário: o rascunho não foi guardado"); return; }
                    location.reload();
                }, 900);
            } else if (fase === "1") {
                if (!aviso || nome.value !== "Maria Rascunho Antigo") {
                    falhar("cenário: o rascunho não foi recuperado"); return;
                }
                sessionStorage.setItem(FASE, "2");
                aviso.querySelector("button").click();
            } else if (fase === "2") {
                const erros = [];
                if (aviso) { erros.push("o aviso 'Recuperamos' voltou"); }
                if (nome.value) { erros.push("o nome continua preenchido: " + nome.value); }
                if (sessionStorage.getItem(chave())) { erros.push("o rascunho continua guardado"); }
                sessionStorage.removeItem(FASE);
                if (erros.length) { falhar(erros.join(" | ")); } else { console.log("test successful"); }
            }
        } catch (e) { falhar(e.message); }
    }, 900));
})();
"""


@tagged("post_install", "-at_install", "gz_portal_recepcao")
class TestComecarDoZero(CenarioRecepcao, HttpCase):
    browser_size = "1280x800"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_recepcao()

    @odoo.tests.no_retry
    def test_comecar_do_zero_limpa_o_formulario(self):
        recep = self.recep[self.u1.id]
        original = ChromeBrowser.navigate_to

        def navegar(navegador, url, wait_stop=False):
            navegador._websocket_request("Page.addScriptToEvaluateOnNewDocument",
                                         params={"source": ROTEIRO})
            return original(navegador, url, wait_stop=wait_stop)

        with patch.object(ChromeBrowser, "navigate_to", navegar):
            self.browser_js(AREA + "/contrato/novo", "", login=recep.login, timeout=120)

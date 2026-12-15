# -*- coding: utf-8 -*-
"""As telas no navegador (Chromium do teste), no celular (390) e no computador (1280): a página
nunca rola na horizontal; topo com a unidade, o contador da sessão, o nome e o "Sair"; as quatro
abas; a gaveta abre e fecha sobre o conteúdo; na conferência, a foto carrega pela rota da área, o
zoom e o girar mexem nela e o checklist destaca o dado e troca a foto.

Sem o `web_tour` (a área não carrega os bundles do Odoo, de propósito): o código roda na página
(`browser_js`) e fala "test successful" ou o erro."""
import odoo
from odoo.tests import HttpCase, tagged

from .comum import AREA, CenarioRecepcao

UTIL = r"""
const esperar = (condicao, ms = 8000) => new Promise((ok, erro) => {
    const inicio = Date.now();
    const volta = () => {
        let valor = false;
        try { valor = condicao(); } catch (e) { valor = false; }
        if (valor) { ok(valor); return; }
        if (Date.now() - inicio > ms) { erro(new Error("tempo esgotado: " + condicao)); return; }
        setTimeout(volta, 100);
    };
    volta();
});
const falhas = [];
const conferirLargura = () => {
    const largura = document.documentElement.clientWidth;
    const total = document.documentElement.scrollWidth;
    if (total > largura + 1) { falhas.push(`rola na horizontal: ${total} > ${largura}`); }
};
const fim = () => {
    if (falhas.length) { console.error("FALHAS: " + falhas.join(" | ")); }
    else { console.log("test successful"); }
};
"""

LISTA = UTIL + r"""
(async () => {
    conferirLargura();
    const aviso = document.getElementById("gz-dlg-sessao");
    if (aviso.open || getComputedStyle(aviso).display !== "none") {
        falhas.push("o aviso de fim de sessão aparece sem ter sido aberto");
    }
    const texto = document.body.textContent.replace(/\s+/g, " ");
    for (const esperado of ["Para conferir", "Esperando o associado", "Ligar", "Concluídos",
                            "Sessão fecha em", "Sair", "Dica:",
                            "Convsul ALF"]) {
        if (!texto.includes(esperado)) { falhas.push("sem: " + esperado); }
    }
    // obra 0811 (D-V2): o rótulo "BUSCAR" saiu; a busca é o campo do topo
    if (!document.querySelector('header form[action$="/buscar"] input[name="q"]')) { falhas.push("sem a busca no topo"); }
    const botao = document.querySelector("[data-gz-gaveta]");
    if (!botao) { falhas.push("sem botão Histórico e notas"); fim(); return; }
    botao.click();
    try {
        await esperar(() => !document.getElementById("gz-gaveta").hidden
                            && document.querySelector("#gz-gaveta .gz-tempo"));
        const gaveta = document.getElementById("gz-gaveta").getBoundingClientRect();
        if (gaveta.width > window.innerWidth + 1) { falhas.push("gaveta mais larga que a tela"); }
        conferirLargura();
        document.querySelector("#gz-gaveta [data-gz-fechar-gaveta]").click();
        await esperar(() => document.getElementById("gz-gaveta").hidden);
    } catch (e) { falhas.push("gaveta: " + e.message); }
    fim();
})();
"""

PEDIDO = UTIL + r"""
(async () => {
    conferirLargura();
    try {
        const img = await esperar(() => {
            const i = document.querySelector(".gz-visor-painel:not([hidden]) img");
            return i && i.complete && i.naturalWidth > 0 && i;
        });
        if (!img.getAttribute("src").startsWith("/recepcao/contratos/pedido/")) {
            falhas.push("foto fora da rota da área: " + img.getAttribute("src"));
        }
        document.querySelector('[data-gz-zoom="1"]').click();
        document.querySelector("[data-gz-girar]").click();
        const giro = document.querySelector(".gz-visor-painel:not([hidden]) .gz-visor-giro");
        if (!/scale\(1\.2\).*rotate\(90deg\)/.test(giro.style.transform)) {
            falhas.push("zoom/girar: " + giro.style.transform);
        }
        if (!document.querySelector(".gz-marca-dagua").textContent.includes("Rosana")) {
            falhas.push("sem marca-d'água com o nome");
        }
        // item 4 (UC): destaca a UC e mostra a conta de luz
        document.querySelector('[data-gz-item="4"]').click();
        if (!document.querySelector('[data-gz-hl="uc"]').classList.contains("gz-hl-on")) {
            falhas.push("o item da UC não destacou a UC");
        }
        // item 1 (nome): troca para a foto do documento
        document.querySelector('[data-gz-item="1"]').click();
        const doc = await esperar(() => {
            const p = document.querySelector('[data-gz-painel="foto_documento"]');
            const i = p && !p.hidden && p.querySelector("img");
            return i && i.complete && i.naturalWidth > 0 && i;
        });
        if (!doc) { falhas.push("não trocou para o documento"); }
        if (!document.querySelector('[data-gz-hl="nome"]').classList.contains("gz-hl-on")) {
            falhas.push("o item do nome não destacou o nome");
        }
        conferirLargura();
        document.querySelector("[data-gz-gaveta]").click();
        await esperar(() => !document.getElementById("gz-gaveta").hidden);
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""


class _Telas(CenarioRecepcao):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_recepcao()

    def _rodar(self):
        recep = self.recep[self.u1.id]
        cad = self.dados[self.u1.id]["conferir_cadastro"]
        self.browser_js(AREA + "?aba=esperando", LISTA, login=recep.login, timeout=120)
        self.browser_js(AREA + "/pedido/%d" % cad.id, PEDIDO, login=recep.login, timeout=120)
        fotos = self.env["gz.recepcao.log"].search([("usuario_id", "=", recep.id),
                                                    ("ato", "=", "viu_foto")])
        self.assertEqual(set(fotos.mapped("campo")), {"Conta de luz", "Documento"})


@tagged("post_install", "-at_install", "gz_up_fr1", "gz_portal_recepcao")
class TestR1TelasCelular(_Telas, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_telas_no_celular(self):
        self._rodar()


@tagged("post_install", "-at_install", "gz_up_fr1", "gz_portal_recepcao")
class TestR1TelasComputador(_Telas, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_telas_no_computador(self):
        self._rodar()

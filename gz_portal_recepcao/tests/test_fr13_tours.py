# -*- coding: utf-8 -*-
"""FR13 no navegador (390 com toque e 1280): o "Meu dia" em texto no alto do conteúdo, três links, a
frase da sexta em destaque — negrito, laranja escuro sobre o fundo de atenção, com a borda laranja (o
pedido do dono; obra 0811 · L2: as cores são os tokens de atenção da base, `--cv-atencao` sobre
`--cv-atencao-fundo`, e não mais o #8A3F00 literal) —, sem rolagem horizontal; e, na segunda-feira, a
pergunta do relatório em diálogo MODAL com os três botões dentro da tela.
Obra 0811 (Q4, D-V1): a saudação é a do mockup ("Bom dia, <nome>") e o Meu dia vive dentro do
`main#gz-conteudo`, com o menu lateral (as antigas abas) fora dele.
Vermelhos contra `entrega-2410f`: nada disso existe."""
import odoo
from odoo.tests import HttpCase, tagged

from .comum import AREA
from .test_fr13 import SEGUNDA, SEXTA, _FR13
from .test_r1_tours import UTIL

MEU_DIA = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const dia = document.querySelector(".gz-boas-vindas");
        if (!dia) { falhas.push("sem o Meu dia em texto"); fim(); return; }
        // obra 0811 (D-V1): o menu lateral vem ANTES do conteúdo; o Meu dia fica DENTRO do main
        const abas = document.querySelector("nav.gz-abas");
        if (!dia.closest("main#gz-conteudo") || !abas || abas.closest("main#gz-conteudo")) { falhas.push("Meu dia fora do conteúdo ou menu dentro dele"); }
        const texto = dia.textContent.replace(/\s+/g, " ");
        // Q4 (dono): a saudação do mockup, no título
        if (!/(Bom dia|Boa tarde|Boa noite), \S+/.test(dia.querySelector("h1").textContent)) { falhas.push("sem a saudação"); }
        const links = dia.querySelectorAll("a.gz-bv-link");
        if (links.length !== 3) { falhas.push("links: " + links.length); }
        if (document.querySelector(".gz-dia-cartao")) { falhas.push("ainda há cartões"); }
        for (const a of links) {
            const r = a.getBoundingClientRect();
            if (r.right > window.innerWidth + 1) { falhas.push("link para fora da tela"); }
        }
        const envio = dia.querySelector(".gz-bv-envio a");
        if (!envio) { falhas.push("sem a frase da sexta"); fim(); return; }
        // a cor que um token dá (um elemento de prova, pintado pelo navegador)
        const corDo = (token) => { const i = document.createElement("i");
            i.style.color = getComputedStyle(document.documentElement).getPropertyValue(token).trim();
            document.body.append(i); const cor = getComputedStyle(i).color; i.remove(); return cor; };
        const estilo = getComputedStyle(envio), caixa = getComputedStyle(envio.closest(".gz-bv-envio"));
        if (estilo.color !== corDo("--cv-atencao")) { falhas.push("cor da frase: " + estilo.color); }
        if (parseInt(getComputedStyle(envio.querySelector("b")).fontWeight, 10) < 700) { falhas.push("frase sem negrito"); }
        if (caixa.backgroundColor !== corDo("--cv-atencao-fundo")) { falhas.push("sem o fundo de destaque: " + caixa.backgroundColor); }
        if (parseFloat(caixa.borderLeftWidth) < 4 || caixa.borderLeftColor !== corDo("--cv-laranja")) { falhas.push("sem a borda laranja"); }
        // laranja escuro de verdade (o pedido do dono), no tema claro do teste: R > G > B, escuro
        const [r, g, b] = estilo.color.match(/\d+/g).map(Number);
        if (!(r > g && g > b && r < 160)) { falhas.push("a frase não é laranja escuro: " + estilo.color); }
        if (document.getElementById("gz-dlg-envio")) { falhas.push("pergunta fora da segunda"); }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

PERGUNTA = UTIL + r"""
(async () => {
    try {
        const dlg = await esperar(() => document.getElementById("gz-dlg-envio"));
        await esperar(() => dlg.matches(":modal"));
        conferirLargura();
        const texto = dlg.textContent.replace(/\s+/g, " ");
        if (!texto.includes("na última sexta-feira?")) { falhas.push("sem a pergunta"); }
        const botoes = Array.from(dlg.querySelectorAll("button[name=resposta]"));
        if (botoes.map((b) => b.value).join(",") !== "sim,nao,nao_havia") { falhas.push("botões: " + botoes.map((b) => b.value)); }
        for (const b of botoes) {
            const r = b.getBoundingClientRect();
            if (r.left < 0 || r.right > window.innerWidth + 1 || r.height < 40) { falhas.push("botão fora da tela ou pequeno: " + b.value); }
        }
        if (!dlg.querySelector("input[name=csrf_token]").value) { falhas.push("sem CSRF"); }
        const sessao = document.getElementById("gz-dlg-sessao");
        if (sessao.open) { falhas.push("o aviso de sessão abriu junto"); }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""


class _TelasFR13(_FR13):

    def _rodar(self):
        self.d1["conferir"].sudo().write({"atrasada": True})
        self.d1["ligar"].sudo().write({"aviso_falhou": True})
        papel = self.d1["crm"]
        self.env.cr.execute("UPDATE gz_clinica_adesao SET assinatura_papel = TRUE WHERE id = %s",
                            (papel.id,))
        papel.invalidate_recordset()
        login = self.recep1.login
        self.dia = SEXTA
        self.browser_js(AREA, MEU_DIA, login=login, timeout=120)
        self.dia = SEGUNDA
        self.browser_js(AREA, PERGUNTA, login=login, timeout=120)


@tagged("post_install", "-at_install", "gz_up_fr13", "gz_portal_recepcao")
class TestFR13TelasCelular(_TelasFR13, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_fr13_no_celular(self):
        self._rodar()


@tagged("post_install", "-at_install", "gz_up_fr13", "gz_portal_recepcao")
class TestFR13TelasComputador(_TelasFR13, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_fr13_no_computador(self):
        self._rodar()

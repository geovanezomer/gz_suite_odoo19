# -*- coding: utf-8 -*-
"""BUG (dono, 12/11 07:56, prioridade): no Contrato novo, preencher e clicar "Continuar" (ir aos
dependentes) "dá um refresh e volta à tela inicial".

Causa: o aviso de fim de sessão procurava o PRIMEIRO `[data-gz-continuar]` da página
(`document.querySelector`), mas o Contrato novo tem os botões "Continuar" dos passos com o mesmo
atributo — e eles vêm antes do aviso. O clique no "Continuar" do passo 1 disparava a renovação da
sessão sem o token (sem `data-csrf`), o servidor recusava e o `catch` mandava para
`/recepcao/contratos`: a página inicial, com o que foi digitado perdido.

Vermelho contra 6baf1a3: o clique chama `/recepcao/contratos/continuar`."""
import odoo
from odoo.tests import HttpCase, tagged

from .comum import AREA, CenarioRecepcao
from .test_r1_tours import UTIL

CONTINUAR_DO_PASSO = UTIL + r"""
(async () => {
    try {
        const sessao = [];
        const original = window.fetch;
        window.fetch = function (url, opcoes) {
            if (String(url).includes("/recepcao/contratos/continuar")) {
                sessao.push(String(url));
                return Promise.resolve(new Response('{"segundos": 1800}', {status: 200}));
            }
            return original.apply(this, arguments);
        };
        await esperar(() => document.querySelector('form [data-gz-continuar="2"]'));
        document.querySelector('form [data-gz-continuar="2"]').click();
        await new Promise((ok) => setTimeout(ok, 800));
        if (sessao.length) { falhas.push("o Continuar do passo renovou a sessão (e, sem token, voltava ao início)"); }
        if (!location.pathname.endsWith("/contrato/novo")) { falhas.push("saiu da página: " + location.pathname); }
        // o Continuar do aviso de sessão continua renovando
        const aviso = document.querySelector('#gz-dlg-sessao [data-gz-sessao-continuar]');
        if (!aviso) { falhas.push("o aviso de sessão perdeu o botão Continuar"); }
        else {
            aviso.click();
            await new Promise((ok) => setTimeout(ok, 300));
            if (sessao.length !== 1) { falhas.push("o Continuar do aviso não renovou a sessão"); }
        }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""


@tagged("post_install", "-at_install", "gz_portal_recepcao")
class TestContinuarDoContratoNovo(CenarioRecepcao, HttpCase):
    browser_size = "1280x800"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_recepcao()

    @odoo.tests.no_retry
    def test_continuar_do_passo_nao_derruba_a_pagina(self):
        recep = self.recep[self.u1.id]
        self.browser_js(AREA + "/contrato/novo", CONTINUAR_DO_PASSO, login=recep.login, timeout=120)

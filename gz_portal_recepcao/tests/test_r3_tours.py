# -*- coding: utf-8 -*-
"""As telas do R3 no navegador (Chromium do teste), no celular (390, toque) e no computador (1280):
nunca rola na horizontal, e cada fluxo anda com o JavaScript de verdade:

* Corrigir dados: "Revisar a correção" desligado até alguma alteração; o campo alterado em laranja;
  a UC mudou → aparece (e é obrigatória) a foto da conta nova; a revisão do SERVIDOR com o
  antes → depois;
* Devolver ao associado: o texto do que corrigir e o exemplo da mensagem;
* o SITE do associado: "Assinar agora" → "Revise e assine" com o bloco "Confira o que mudou"
  (`data-gz-mudou`), o antes → depois e "o termo anterior vale até você assinar este";
* Editar contrato: o destaque, "Não tem e-mail" com o motivo, o dependente novo com o CPF por idade
  e a revisão do aditivo.

Vermelhos contra `r2`: as rotas e o bloco do site não existem."""
import os
import re

import odoo
from odoo.tests import HttpCase, tagged

from .comum import AREA
from .comum_r3 import _R3
from .test_r1_tours import UTIL

CORRIGIR = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const form = document.getElementById("gz-corrigir");
        const revisar = form.querySelector("[data-gz-revisar-correcao]");
        if (!revisar.disabled) { falhas.push("Revisar começou ligado"); }
        const nova = form.querySelector("[data-gz-uc-nova]");
        if (!nova.hidden) { falhas.push("a foto da conta nova aparece sem mudar a UC"); }
        const valor = (id, v) => { const c = document.getElementById(id); c.value = v; c.dispatchEvent(new Event("input", { bubbles: true })); return c; };
        const nome = valor("gz-c-nome", "Carlos Pereira Dias Souza");
        if (!nome.classList.contains("gz-mudou")) { falhas.push("o nome alterado não ficou destacado"); }
        if (revisar.disabled) { falhas.push("Revisar não ligou com a alteração"); }
        valor("gz-c-uc", "987654321");
        if (nova.hidden) { falhas.push("UC mudou e a foto da conta nova não apareceu"); }
        if (!nova.querySelector("input[type=file]").required) { falhas.push("a foto da conta nova não é obrigatória"); }
        conferirLargura();
        const uc = valor("gz-c-uc", uc_orig());
        if (!nova.hidden) { falhas.push("UC voltou e a foto continua"); }
        if (uc.classList.contains("gz-mudou")) { falhas.push("UC voltou e continua destacada"); }
        document.getElementById("gz-como").value = "documento";
        // a revisão do servidor (pelo fetch, com o que o navegador montou do formulário)
        const dados = new FormData(form, revisar);
        const resposta = await fetch(form.action, { method: "POST", body: dados, credentials: "same-origin" });
        const pagina = await resposta.text();
        for (const esperado of ["Corrigir os dados e gerar um novo termo?", "Carlos Pereira Dias Souza",
                                "Carlos Pereira Dias"]) {
            if (!pagina.includes(esperado)) { falhas.push("revisão sem: " + esperado); }
        }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
function uc_orig() { return document.getElementById("gz-c-uc").getAttribute("data-gz-orig"); }
"""

DEVOLVER = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const campo = document.getElementById("gz-dev");
        if (!campo || !campo.required) { falhas.push("sem o campo obrigatório do que corrigir"); }
        const texto = document.body.textContent.replace(/\s+/g, " ");
        for (const esperado of ["O que ele precisa corrigir?"]) {
            if (!texto.includes(esperado)) { falhas.push("sem: " + esperado); }
        }
        campo.value = "O número da casa está faltando no endereço.";
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

SITE = UTIL + r"""
(async () => {
    try {
        const assinar = await esperar(() => Array.from(document.querySelectorAll("button"))
            .find((b) => b.textContent.trim() === "Assinar agora"), 20000);
        conferirLargura();
        assinar.click();
        const bloco = await esperar(() => document.querySelector("[data-gz-mudou]"), 20000);
        const texto = bloco.textContent.replace(/\s+/g, " ");
        for (const esperado of ["Confira o que mudou", "Carlos Pereira Dias Souza",
                                "O termo anterior vale até você assinar este."]) {
            if (!texto.includes(esperado)) { falhas.push("o que mudou sem: " + esperado); }
        }
        if (!document.querySelector("[data-gz-assinar]")) { falhas.push("sem o botão de assinar"); }
        if (bloco.getBoundingClientRect().width > window.innerWidth + 1) { falhas.push("o bloco passa da tela"); }
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

EDITAR = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const form = document.getElementById("gz-editar");
        const num = document.getElementById("gz-num");
        num.value = "121"; num.dispatchEvent(new Event("input", { bubbles: true }));
        if (!num.classList.contains("gz-mudou")) { falhas.push("o número alterado não ficou destacado"); }
        // obra 0811 (item 8/Q6): o e-mail é só leitura — sem campo e sem o "Não tem e-mail"
        if (form.querySelector('[name="email"], [name="sem_email"]')) { falhas.push("o e-mail é campo no Editar"); }
        if (!form.textContent.includes("Para trocar, use Atualizar contato.")) { falhas.push("sem o caminho do Atualizar contato"); }
        // o dependente novo: o CPF por idade
        const antes = document.querySelectorAll("#gz-deps .gz-dep-bloco").length;
        form.querySelector("[data-gz-add-dep]").click();
        const blocos = document.querySelectorAll("#gz-deps .gz-dep-bloco");
        if (blocos.length !== antes + 1) { falhas.push("o dependente novo não apareceu"); }
        const bloco = blocos[blocos.length - 1];
        const nasc = bloco.querySelector(".gz-dep-nasc");
        nasc.value = "2016-05-10"; nasc.dispatchEvent(new Event("change", { bubbles: true }));
        if (bloco.querySelector(".gz-dep-cpf").required) { falhas.push("menor com CPF obrigatório"); }
        nasc.value = "1990-05-10"; nasc.dispatchEvent(new Event("change", { bubbles: true }));
        if (!bloco.querySelector(".gz-dep-cpf").required) { falhas.push("maior sem CPF obrigatório"); }
        conferirLargura();
        const remover = bloco.querySelector("[data-gz-remover-dep]");
        if (remover) { remover.click(); }
        if (document.querySelectorAll("#gz-deps .gz-dep-bloco").length !== antes) { falhas.push("remover não tirou o bloco"); }
        // a revisão do servidor (O3T3A, D2: o número da casa muda sem termo)
        const botao = form.querySelector("[data-gz-revisar-editar]");
        const resposta = await fetch(form.action, { method: "POST", body: new FormData(form, botao), credentials: "same-origin" });
        const pagina = await resposta.text();
        for (const esperado of ["Confira os dados antes de enviar", "Muda agora, sem termo:", "121"]) {
            if (!pagina.includes(esperado)) { falhas.push("revisão sem: " + esperado); }
        }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""


class _TelasR3(_R3):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        # O filestore copiado do modelo (`clin_w*`) sem alguns bundles: como na FK2, o Odoo
        # compila de novo (em ambiente são, nada é apagado).
        anexos = self.env["ir.attachment"].sudo().search(
            ["|", ("url", "=like", "/web/assets/%"), "&", ("res_field", "!=", False),
             ("res_model", "in", ["website", "res.company", "res.partner"])])
        anexos.filtered(lambda a: a.store_fname
                        and not os.path.exists(a._full_path(a.store_fname))).unlink()

    def authenticate(self, user, password, **kw):
        # o `browser_js` entra com a senha = login; o `new_test_user` completa até 8 letras
        if user and password == user:
            password = user + "x" * (8 - len(user))
        return super().authenticate(user, password, **kw)

    def _rodar_corrigir_e_site(self):
        pedido = self._cadastro_assinado()
        self.browser_js(AREA + "/pedido/%d/devolver" % pedido.id, DEVOLVER, login=self.recep.login,
                        timeout=120)
        self.browser_js(AREA + "/pedido/%d/corrigir" % pedido.id, CORRIGIR, login=self.recep.login,
                        timeout=120)
        self._como(self.recep)
        _r, confirmacao = self._corrigir(pedido, nome="Carlos Pereira Dias Souza")
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-800:])
        # a PESSOA abre o link da mensagem da correção no navegador dela
        self._rodar_fila()
        textos = [t for f, t in self.enviados if "/adesao/r/" in t and "Não pediu esta correção?" in t
                  and "991234567" in re.sub(r"\D", "", f)]
        self.assertTrue(textos, "a mensagem da correção não chegou")
        link = re.search(r"/adesao/r/\S+", textos[-1]).group(0).rstrip(".")
        self.authenticate(None, None)
        self.browser_js(link, SITE, timeout=180)

    def _rodar_editar(self):
        pedido = self._cadastro_assinado()
        resposta = self._aprovar_na_area(pedido)
        self.assertIn("aviso=aprovado", resposta.headers.get("Location", ""))
        self.browser_js(AREA + "/editar/%d" % pedido.titular_vinculo_id.id, EDITAR,
                        login=self.recep.login, timeout=120)


@tagged("post_install", "-at_install", "gz_up_fr3", "gz_portal_recepcao")
class TestR3TelasCelular(_TelasR3, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_corrigir_devolver_e_o_site_no_celular(self):
        self._rodar_corrigir_e_site()

    @odoo.tests.no_retry
    def test_editar_no_celular(self):
        self._rodar_editar()


@tagged("post_install", "-at_install", "gz_up_fr3", "gz_portal_recepcao")
class TestR3TelasComputador(_TelasR3, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_corrigir_devolver_e_o_site_no_computador(self):
        self._rodar_corrigir_e_site()

    @odoo.tests.no_retry
    def test_editar_no_computador(self):
        self._rodar_editar()

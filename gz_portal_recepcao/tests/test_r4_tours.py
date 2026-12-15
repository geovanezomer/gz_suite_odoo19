# -*- coding: utf-8 -*-
"""As telas do R4 no navegador (Chromium do teste), no celular (390, toque) e no computador (1280):
nunca rola na horizontal, e cada fluxo anda com o JavaScript de verdade:

* Editar contrato: a UC mudou → aparece a foto da conta nova (obrigatória) e o "está no nome do
  titular" (obrigatório); voltar a UC esconde de novo; "Sai do contrato" do dependente; a revisão do
  SERVIDOR com a troca de UC e o termo de exclusão;
* o pedido de cancelamento: o diálogo da lista com "Registrar o pedido", o formulário e a
  confirmação do servidor (os 7 dias, "Nada será cancelado agora").

Vermelhos contra `r3`: o campo da UC, o "sai do contrato" e a rota do cancelamento não existem."""
import odoo
from odoo.tests import HttpCase, tagged

from .comum import AREA
from .comum_r3 import CPF
from .comum_r4 import UC_NOVA
from . import test_r3_tours as r3t

EDITAR_UC = r3t.UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const form = document.getElementById("gz-editar");
        const nova = form.querySelector("[data-gz-uc-nova]");
        if (!nova || !nova.hidden) { falhas.push("a foto da conta nova aparece sem mudar a UC"); }
        const uc = document.getElementById("gz-e-uc");
        const orig = uc.getAttribute("data-gz-orig");
        uc.value = "%(uc)s"; uc.dispatchEvent(new Event("input", { bubbles: true }));
        if (nova.hidden) { falhas.push("UC mudou e a foto da conta nova não apareceu"); }
        if (!nova.querySelector("input[type=file]").required) { falhas.push("a foto não é obrigatória"); }
        const noNome = form.querySelector("[data-gz-conta-no-nome]");
        if (!noNome.required) { falhas.push("o 'no nome do titular' não é obrigatório"); }
        conferirLargura();
        uc.value = orig; uc.dispatchEvent(new Event("input", { bubbles: true }));
        if (!nova.hidden) { falhas.push("UC voltou e a foto continua"); }
        uc.value = "%(uc)s"; uc.dispatchEvent(new Event("input", { bubbles: true }));
        const tela = document.createElement("canvas"); tela.width = 40; tela.height = 30;
        tela.getContext("2d").fillRect(0, 0, 40, 30);
        form.querySelector('input[name="foto_conta_b64"]').value = tela.toDataURL("image/jpeg", 0.9);
        noNome.checked = true;
        const sai = form.querySelector("[data-gz-sai]");
        if (!sai) { falhas.push("sem o 'Continua no contrato?' do dependente"); }
        else { sai.value = "pedido_titular"; sai.dispatchEvent(new Event("change", { bubbles: true })); }
        conferirLargura();
        const botao = form.querySelector("[data-gz-revisar-editar]");
        const resposta = await fetch(form.action, { method: "POST", body: new FormData(form, botao), credentials: "same-origin" });
        const pagina = await resposta.text();
        for (const esperado of ["Confira os dados antes de enviar", "Trocar a conta de luz", "%(uc)s",
                                "Termo de exclusão:", "Saem do contrato:"]) {
            if (!pagina.includes(esperado)) { falhas.push("revisão sem: " + esperado); }
        }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
""" % {"uc": UC_NOVA}

CANCELAMENTO = r3t.UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const form = document.querySelector('form[action="/recepcao/contratos/cancelamento"]');
        if (!form) { falhas.push("sem o formulário do pedido de cancelamento"); fim(); return; }
        const texto = document.body.textContent.replace(/\s+/g, " ");
        if (!texto.includes("nada é cancelado")) { falhas.push("sem o 'nada é cancelado'"); }
        document.getElementById("gz-k-cpf").value = "%(cpf)s";
        document.getElementById("gz-k-canal").value = "balcao";
        conferirLargura();
        const botao = form.querySelector('button[value="revisar"]');
        const resposta = await fetch(form.action, { method: "POST", body: new FormData(form, botao), credentials: "same-origin" });
        const pagina = await resposta.text();
        for (const esperado of ["Registrar o pedido de", "Dentro dos 7 dias da assinatura",
                                "Nada será cancelado agora"]) {
            if (!pagina.includes(esperado)) { falhas.push("confirmação sem: " + esperado); }
        }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
""" % {"cpf": CPF}

LISTA = r3t.UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const link = Array.from(document.querySelectorAll("a")).find((a) => a.textContent.includes("O associado quer cancelar?"));
        if (!link) { falhas.push("sem o 'O associado quer cancelar?'"); }
        else { link.click(); }
        const dialogo = document.getElementById("gz-cancelar");
        const registrar = dialogo && Array.from(dialogo.querySelectorAll("a")).find((a) => a.textContent.includes("Registrar o pedido"));
        if (!registrar) { falhas.push("o diálogo sem 'Registrar o pedido'"); }
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""


class _TelasR4(r3t._TelasR3):

    def _rodar_r4(self):
        pedido = self._cadastro_assinado()
        resposta = self._aprovar_na_area(pedido)
        self.assertIn("aviso=aprovado", resposta.headers.get("Location", ""))
        self.browser_js(AREA + "/editar/%d" % pedido.titular_vinculo_id.id, EDITAR_UC,
                        login=self.recep.login, timeout=120)
        self.browser_js(AREA, LISTA, login=self.recep.login, timeout=120)
        self.browser_js(AREA + "/cancelamento", CANCELAMENTO, login=self.recep.login, timeout=120)


@tagged("post_install", "-at_install", "gz_up_fr4", "gz_portal_recepcao")
class TestR4TelasCelular(_TelasR4, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_editar_uc_exclusao_e_cancelamento_no_celular(self):
        self._rodar_r4()


@tagged("post_install", "-at_install", "gz_up_fr4", "gz_portal_recepcao")
class TestR4TelasComputador(_TelasR4, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_editar_uc_exclusao_e_cancelamento_no_computador(self):
        self._rodar_r4()

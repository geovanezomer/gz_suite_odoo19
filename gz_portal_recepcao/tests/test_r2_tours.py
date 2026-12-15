# -*- coding: utf-8 -*-
"""As telas do R2 no navegador (Chromium do teste), no celular (390, toque) e no computador (1280):
nunca rola na horizontal, e cada fluxo anda com o JavaScript da área:

* conferência: "Confere/Não confere", a UC digitada, "Aprovar" só com tudo certo, o diálogo
  "Aprovar o contrato de …?" e a volta para a lista com o aviso;
* "Algo não confere…" → "Não aprovar": o motivo mostra a mensagem que o associado recebe;
* a gaveta: a nota nova salva sem sair da página, com a autora;
* Ligar: os botões do resultado;
* o Contrato de Dependentes: o dependente novo, o CPF por idade, "Não tem e-mail" com o motivo e a
  revisão antes de enviar (o envio de verdade está em `test_r2_contrato_dependentes`);
* o relatório: o convênio e o período, a tabela com o QR carregado.

Sem o `web_tour` (a área não carrega os bundles do Odoo, de propósito)."""
import re

import odoo
from odoo.tests import HttpCase, tagged

from .comum import AREA, CenarioRecepcao
from .test_r1_tours import UTIL

CONFERIR = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const aprovar = document.querySelector("[data-gz-aprovar]");
        if (!aprovar.disabled) { falhas.push("Aprovar começou ligado"); }
        // tudo "Confere", menos a UC
        for (const n of [1, 2, 3, 5, 6]) {
            document.querySelector(`input[name="c${n}"][value="sim"]`).click();
        }
        if (!aprovar.disabled) { falhas.push("Aprovar ligou sem a UC"); }
        // obra 0811 (item 1): a página não traz a resposta da UC e o navegador não julga os 4
        // números (quem confere é o servidor); os números certos o teste põe no script
        if (document.querySelector("[data-gz-uc-fim]")) { falhas.push("resposta da UC na página"); }
        const uc = document.querySelector('input[name="uc4"]');
        uc.value = "0000"; uc.dispatchEvent(new Event("input", { bubbles: true }));
        const veredito = document.querySelector(".gz-uc-erro");
        if (veredito && veredito.textContent.trim()) { falhas.push("julgou a UC"); }
        uc.value = "__UC4__"; uc.dispatchEvent(new Event("input", { bubbles: true }));
        if (aprovar.disabled) { falhas.push("Aprovar não ligou com tudo certo"); }
        // "Não confere" mostra o aviso e desliga
        document.querySelector('input[name="c2"][value="nao"]').click();
        if (document.querySelector(".gz-aviso-nao").hidden) { falhas.push("sem o aviso do Não confere"); }
        if (!aprovar.disabled) { falhas.push("Aprovar ligado com Não confere"); }
        document.querySelector('input[name="c2"][value="sim"]').click();
        conferirLargura();
        aprovar.click();
        const dialogo = await esperar(() => document.getElementById("gz-dlg-aprovar").open
                                            && document.getElementById("gz-dlg-aprovar"));
        if (!dialogo.textContent.includes("Aprovar o contrato de")) { falhas.push("diálogo sem o texto"); }
        conferirLargura();
        // o "Aprovar" do diálogo envia o formulário: aqui ele é pego no envio (a página não troca,
        // para o teste continuar) e mandado ao servidor pelo fetch, com os dados que o navegador
        // montou do próprio formulário
        const form = document.getElementById("gz-conf-form");
        let enviado = null;
        window.addEventListener("submit", (evento) => {
            if (evento.target === form) { evento.preventDefault(); enviado = new FormData(form, evento.submitter); }
        });
        dialogo.querySelector("[data-gz-confirmar-aprovar]").click();
        await esperar(() => enviado);
        for (const chave of ["csrf_token", "ato", "versao", "uc4", "c1", "c6"]) {
            if (!enviado.get(chave)) { falhas.push("o formulário não levou " + chave); }
        }
        const resposta = await fetch(form.action, { method: "POST", body: enviado, credentials: "same-origin" });
        const pagina = await resposta.text();
        if (!resposta.url.includes("aviso=aprovado") || !pagina.includes(" aprovado \u2713")) {
            falhas.push("não aprovou: " + resposta.url);
        }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

NAO_APROVAR = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const radio = document.getElementById("gz-m-M1");
        document.querySelector('label[for="gz-m-M1"]').click();
        if (!radio.checked) { falhas.push("M1 não marcou"); }
        const detalhe = radio.parentElement.querySelector(".gz-motivo-detalhe");
        if (getComputedStyle(detalhe).display === "none") { falhas.push("a prévia do M1 não apareceu"); }
        if (!detalhe.textContent.includes("A conta de luz precisa estar no nome")) {
            falhas.push("prévia sem o motivo");
        }
        document.querySelector('label[for="gz-m-M5"]').click();
        if (!document.getElementById("gz-motivo-texto")) { falhas.push("M5 sem o campo"); }
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

GAVETA = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        document.querySelector("[data-gz-gaveta]").click();
        await esperar(() => document.querySelector("#gz-gaveta #gz-nota"));
        const endereco = location.href;
        const campo = document.querySelector("#gz-gaveta #gz-nota");
        campo.value = "Disse que traz a conta amanhã (tour).";
        document.querySelector("#gz-gaveta .gz-nota-form button[type=submit]").click();
        await esperar(() => document.querySelector("#gz-gaveta .gz-ok"));
        const texto = document.getElementById("gz-gaveta").textContent;
        if (!texto.includes("Disse que traz a conta amanhã (tour).")) { falhas.push("nota não apareceu"); }
        if (!texto.includes("Nota · Rosana")) { falhas.push("sem a autora"); }
        if (location.href !== endereco) { falhas.push("saiu da página"); }
        conferirLargura();
        // Ligar (FR8): a linha abre a tela "Ligar" única (os resultados ficam nela)
        const ligar = await fetch("/recepcao/contratos?aba=ligar", { credentials: "same-origin" });
        const html = await ligar.text();
        if (!html.includes("data-gz-ligar")) { falhas.push("Ligar sem o botão Ligar"); }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

CONTRATO = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const form = document.getElementById("gz-contrato");
        const valor = (id, v) => { const c = document.getElementById(id); c.value = v; c.dispatchEvent(new Event("change", { bubbles: true })); };
        document.getElementById("gz-convenio").selectedIndex = 1;
        valor("gz-nome", "Carla Tour Pereira"); valor("gz-cpf", "390.533.447-05");
        valor("gz-sexo", "F");  // V4 (PRD-2): o sexo não vem mais escolhido
        valor("gz-nasc", "1985-04-12"); valor("gz-cel", "(48) 99123-4567");
        valor("gz-cep", "88830-000"); valor("gz-uc", "123456789"); valor("gz-rua", "Rua das Flores");
        valor("gz-num", "120"); valor("gz-bairro", "Centro"); valor("gz-cidade", "Morro da Fumaça");
        // "Não tem e-mail": o motivo aparece e o e-mail some
        const sem = document.getElementById("gz-sem-email");
        sem.click();
        if (!document.getElementById("gz-email").hidden || document.getElementById("gz-motivo-email").hidden) {
            falhas.push("Não tem e-mail não trocou os campos");
        }
        valor("gz-motivo-email", "Idosa, não usa e-mail");
        // dependente menor: CPF opcional
        document.querySelector("[data-gz-add-dep]").click();
        const bloco = await esperar(() => document.querySelector("#gz-deps .gz-dep-bloco"));
        bloco.querySelector('[name="dep_nome"]').value = "Lia Tour Pereira";
        const nasc = bloco.querySelector('[name="dep_data_nascimento"]');
        nasc.value = "2016-05-10"; nasc.dispatchEvent(new Event("change", { bubbles: true }));
        if (!bloco.textContent.includes("CPF (opcional)")) { falhas.push("menor sem CPF opcional"); }
        if (!bloco.textContent.includes("Costuma estar na certidão de nascimento")) { falhas.push("sem a dica do menor"); }
        nasc.value = "1990-05-10"; nasc.dispatchEvent(new Event("change", { bubbles: true }));
        if (!bloco.querySelector('[name="dep_cpf"]').required) { falhas.push("maior sem CPF obrigatório"); }
        nasc.value = "2016-05-10"; nasc.dispatchEvent(new Event("change", { bubbles: true }));
        bloco.querySelector('[name="dep_nome_mae"]').value = "Rosa Tour Pereira";
        bloco.querySelector('[name="dep_nome_pai"]').value = "Não declarado";
        conferirLargura();
        // a revisão
        document.querySelector("[data-gz-revisar]").click();
        const dialogo = await esperar(() => document.getElementById("gz-dlg-revisar").open
                                            && document.getElementById("gz-dlg-revisar"));
        const texto = dialogo.textContent;
        for (const esperado of ["Confira os dados antes de enviar", "Carla Tour Pereira",
                                "390.533.447-05", "sem e-mail (Idosa, não usa e-mail)", "Lia Tour Pereira",
                                "(48) 99123-4567", "Enviar pelo WhatsApp e e-mail"]) {
            if (!texto.includes(esperado)) { falhas.push("revisão sem: " + esperado); }
        }
        conferirLargura();
        dialogo.querySelector("[data-gz-fechar-dialogo]").click();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

RELATORIO = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        // V5 (dono, 10/11): na tela, o QR de verdade no link da verificação (nova aba); D-V7: "Baixar…"
        const qrs = Array.from(document.querySelectorAll('.gz-qr a.gz-qr-link[target="_blank"][href*="/gz/verificar/"] img.gz-qr-img'));
        if (!qrs.length) { falhas.push("sem o QR (link da verificação) na tabela"); }
        const texto = document.body.textContent;
        for (const esperado of ["Relatório de inclusão", "Documento de uso interno da Convsul.",
                                "Baixar relatório em PDF", "Dica:", "Ele já sai pronto"]) {
            if (!texto.includes(esperado)) { falhas.push("sem: " + esperado); }
        }
        if (texto.includes("Total")) { falhas.push("quadro de totais"); }
        // FR5: sem filtro de tipo, sem seletor de convênio (o da unidade), aba "Concluídos"
        if (document.querySelector('[name="tipo"]')) { falhas.push("filtro Tipo na tela"); }
        if (document.querySelector('select[name="convenio"]')) { falhas.push("seletor de convênio com um convênio só"); }
        if (texto.includes("Tipo:")) { falhas.push("Tipo no cabeçalho"); }
        if (!texto.includes("Concluídos") || texto.includes("Resolvidos")) { falhas.push("aba sem o nome Concluídos"); }
        if (!document.querySelector(".gz-rel-folha")) { falhas.push("relatório não abriu sem escolher convênio"); }
        // o intervalo só aparece com "Intervalo"
        const intervalo = document.querySelector(".gz-rel-intervalo");
        if (getComputedStyle(intervalo).display !== "none") { falhas.push("intervalo aparecendo sem escolher"); }
        document.querySelector('input[name="periodo"][value="intervalo"]').closest("label").click();
        if (getComputedStyle(intervalo).display === "none") { falhas.push("intervalo não apareceu"); }
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""


class _TelasR2(CenarioRecepcao):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_recepcao()
        for dados in cls.dados.values():
            cadastro = dados["conferir_cadastro"].sudo()
            cadastro.titular_id.name = cadastro.t_nome
        cls.env["gz.clinica.paciente.convenio"].search(
            [("convenio_id", "=", cls.dados[cls.u1.id]["coop"].id)]).flush_recordset()

    def _rodar(self):
        recep = self.recep[self.u1.id]
        d1 = self.dados[self.u1.id]
        cadastro = d1["conferir_cadastro"]
        uc4 = re.sub(r"\D", "", cadastro.t_uc)[-4:]
        self.browser_js(AREA + "/pedido/%d" % cadastro.id, CONFERIR.replace("__UC4__", uc4),
                        login=recep.login, timeout=120)
        cadastro.invalidate_recordset()
        self.assertEqual(cadastro.estado, "concluida")
        self.browser_js(AREA + "/pedido/%d/nao_aprovar" % d1["conferir"].id, NAO_APROVAR,
                        login=recep.login, timeout=120)
        self.browser_js(AREA + "?aba=esperando", GAVETA, login=recep.login, timeout=120)
        self.browser_js(AREA + "/contrato/novo", CONTRATO, login=recep.login, timeout=120)
        self.browser_js(AREA + "/relatorio?periodo=30", RELATORIO,
                        login=recep.login, timeout=120)


@tagged("post_install", "-at_install", "gz_up_fr2", "gz_portal_recepcao")
class TestR2TelasCelular(_TelasR2, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_telas_r2_no_celular(self):
        self._rodar()


@tagged("post_install", "-at_install", "gz_up_fr2", "gz_portal_recepcao")
class TestR2TelasComputador(_TelasR2, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_telas_r2_no_computador(self):
        self._rodar()

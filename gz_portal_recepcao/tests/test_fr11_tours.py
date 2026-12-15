# -*- coding: utf-8 -*-
"""FR11 no navegador (Chromium do teste), no celular (390, toque) e no computador (1280):

1. o **"Editar contrato"** aberto pelos DOIS caminhos — a aba Concluídos e a tela "Ligar" (a
   retenção do cancelamento de um contrato assinado) — é o MESMO endereço e o mesmo formulário, e
   nenhum campo passa de 56 px de altura (a causa: o `.gz-campo` com `flex: 1 1 280px` dentro da
   coluna flex da `.gz-grade`; o `#gz-editar` não estava na lista do `flex: none`);
3. a aba **Auditoria** (a última): período com "Visualizar" laranja, "Imprimir", a lista dos
   enviados, sem rolar na horizontal.

Vermelhos contra `entrega-2410a`: os campos do Editar pelos Concluídos têm ~280 px; a Auditoria
vem antes do Relatório e não tem período nem "Imprimir"."""
import odoo
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import AREA, CSRF, FORM_CANCELAMENTO_LIGAR, campos
from .test_fr8 import _FR8
from .test_r1_tours import UTIL
from .test_r3_tours import _TelasR3

ABRIR_E_MEDIR = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const link = Array.from(document.querySelectorAll('a'))
            .find((a) => a.textContent.trim() === "Editar contrato");
        if (!link) { falhas.push("sem o Editar contrato em " + location.pathname); fim(); return; }
        if (new URL(link.href).pathname !== "%(esperado)s") { falhas.push("outro endereço: " + link.href); }
        // OP (25/11): o "Editar contrato" leva à ficha ("O que a pessoa quer fazer?"); o formulário
        // é o destino dos cartões dela
        const ficha = await (await fetch(link.href, { credentials: "same-origin" })).text();
        if (!ficha.includes("O que a pessoa quer fazer?")) { falhas.push("a ficha não tem a porta única"); }
        const resposta = await fetch("%(form)s", { credentials: "same-origin" });
        const html = await resposta.text();
        document.open(); document.write(html); document.close();
        await esperar(() => document.getElementById("gz-editar") && document.styleSheets.length);
        await new Promise((ok) => setTimeout(ok, 700));
        conferirLargura();
        const campos = Array.from(document.querySelectorAll("#gz-editar .gz-campo"))
            .filter((c) => c.offsetParent !== null && c.tagName !== "TEXTAREA");
        if (campos.length < 8) { falhas.push("poucos campos visíveis: " + campos.length); }
        for (const campo of campos) {
            const altura = campo.getBoundingClientRect().height;
            if (altura > 56) { falhas.push(`${campo.name || campo.id}: ${Math.round(altura)} px`); }
        }
        const nome = document.getElementById("gz-e-nome").getBoundingClientRect().height;
        if (nome < 40) { falhas.push("o nome ficou baixo demais: " + nome); }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

AUDITORIA = UTIL + r"""
(async () => {
    try {
        conferirLargura();
        const abas = Array.from(document.querySelectorAll("#gz-menu a.gz-aba"));
        if (!abas.length || !abas[abas.length - 1].href.endsWith("/recepcao/contratos/auditoria")) { falhas.push("a Auditoria não é a última aba"); }
        // obra 0811: o "Visualizar" é de contorno (CD-V3 Q1); O5: as linhas são "quem fez o quê", e
        // em cartões até 640 px (UI-16/BF-17) sem rolar a página
        const visualizar = document.querySelector("[data-gz-visualizar]");
        if (!visualizar || !visualizar.classList.contains("gz-btn-contorno")) { falhas.push("sem o Visualizar"); }
        if (!document.querySelector("[data-gz-imprimir]")) { falhas.push("sem o Exportar"); }
        const linha = document.querySelector(".gz-aud-tabela tbody tr");
        if (!linha) { falhas.push("sem a linha do envio confirmado"); }
        const celula = linha && linha.querySelector("td");
        const rotulo = celula ? getComputedStyle(celula, "::before").content : "none";
        if (window.innerWidth <= 640 && (!rotulo || rotulo === "none" || rotulo === "normal")) { falhas.push("no celular, a linha não virou cartão"); }
        const texto = document.body.textContent.replace(/\s+/g, " ");
        if (texto.includes("Autorizado")) { falhas.push("ainda fala em Autorizado"); }
        // o Intervalo mostra as datas, sem rolar
        const intervalo = document.querySelector('input[name="periodo"][value="intervalo"]');
        intervalo.click();
        await esperar(() => getComputedStyle(document.querySelector(".gz-rel-intervalo")).display !== "none");
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""


class _EditarFR11(_TelasR3):

    def _retencao_url(self, titular):
        html = self.url_open(AREA + "/cancelamento").text
        with mute_logger(*SILENCIO):
            revisao = self.url_open(AREA + "/cancelamento", data={
                "csrf_token": CSRF.search(html).group(1), "cpf": titular.vat,
                "canal": "telefone", "atendeu": "Rosana", "data": "", "hora": "",
                "etapa": "revisar"})
        dados = campos(revisao.text, FORM_CANCELAMENTO_LIGAR)
        with mute_logger(*SILENCIO):
            aberta = self.url_open(AREA + "/cancelamento/ligar", data=dados,
                                   allow_redirects=False)
        self.assertEqual(aberta.status_code, 303, aberta.text[-500:])
        return aberta.headers["Location"]

    def _rodar_os_dois_caminhos(self):
        pedido = self._cadastro_assinado()
        resposta = self._aprovar_na_area(pedido)
        self.assertIn("aviso=aprovado", resposta.headers.get("Location", ""))
        vinculo = pedido.titular_vinculo_id
        # OP (25/11): o "Editar contrato" dos dois caminhos leva à ficha da família; o formulário
        # medido é o destino dos cartões dela
        esperado = "/recepcao/contratos/familia/%d" % vinculo.id
        medir = ABRIR_E_MEDIR % {"esperado": esperado,
                                 "form": "/recepcao/contratos/editar/%d" % vinculo.id}
        # 1. pela aba Concluídos
        self.browser_js(AREA + "?aba=resolvidos", medir, login=self.recep.login, timeout=120)
        # 2. pela tela "Ligar" (retenção do cancelamento do mesmo contrato)
        self._como(self.recep)
        ligar = self._retencao_url(pedido.titular_id)
        self.assertIn(esperado, self.url_open(ligar).text)
        self.browser_js(ligar, medir, login=self.recep.login, timeout=120)


@tagged("post_install", "-at_install", "gz_up_fr11", "gz_portal_recepcao")
class TestFR11EditarCelular(_EditarFR11, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_editar_pelos_dois_caminhos_no_celular(self):
        self._rodar_os_dois_caminhos()


@tagged("post_install", "-at_install", "gz_up_fr11", "gz_portal_recepcao")
class TestFR11EditarComputador(_EditarFR11, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_editar_pelos_dois_caminhos_no_computador(self):
        self._rodar_os_dois_caminhos()


class _AuditoriaFR11(_FR8):

    def _rodar_auditoria(self):
        self._inclusao(self.d1["coop"])
        rel = self.url_open(AREA + "/relatorio").text
        self.url_open(AREA + "/relatorio/pdf", data={"csrf_token": self._csrf(rel),
                                                     "periodo": "7"})
        # O5 (obra 0811): o que aparece é o "Sim, enviei" (baixar não é enviar)
        exportacao = self.env["gz.recepcao.exportacao"].sudo().search(
            [("usuario_id", "=", self.recep1.id)], order="id desc", limit=1)
        rel = self.url_open(AREA + "/relatorio").text
        self.url_open(AREA + "/relatorio/enviou", data={
            "csrf_token": self._csrf(rel), "exportacao": str(exportacao.id), "resposta": "sim"},
            allow_redirects=False)
        self.browser_js(AREA + "/auditoria", AUDITORIA, login=self.recep1.login, timeout=120)


@tagged("post_install", "-at_install", "gz_up_fr11", "gz_portal_recepcao")
class TestFR11AuditoriaCelular(_AuditoriaFR11, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_auditoria_no_celular(self):
        self._rodar_auditoria()


@tagged("post_install", "-at_install", "gz_up_fr11", "gz_portal_recepcao")
class TestFR11AuditoriaComputador(_AuditoriaFR11, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_auditoria_no_computador(self):
        self._rodar_auditoria()

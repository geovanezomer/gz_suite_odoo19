# -*- coding: utf-8 -*-
"""2610n (pedido do dono, 02/11/2026): os pequenos atritos da Gestão de Contratos.

1. as marcações do checklist sobrevivem à ida a "Algo não confere…" e à volta;
2. o erro dos 4 dígitos da UC não mostra os números certos (obra 0811, item 1: o navegador
   nem julga mais — a página não traz a resposta; quem confere é o servidor);
3. a pergunta de segunda-feira não vem com nenhum botão escolhido (um Enter não grava "Sim");
4. a busca do CEP (obra 0811: pelo servidor) avisa quando não acha, quando não há conexão e quando faltam números;
5. "Excluir este dependente" não escolhe o motivo sozinho;
6. "Confere" leva ao próximo item ainda sem resposta;
7. depois de baixar o relatório, "Você já enviou este relatório…?" (obra 0811 · REL: por arquivo,
   na página) — e o "Sim" do relatório de inclusão responde a pergunta de segunda-feira da semana
   certa.

Vermelhos contra `entrega-2610m`: o erro trazia "(1234)"; nada guardava as marcas nem pulava de
item; o "Sim" da segunda tinha o foco; o CEP não dizia nada; "Excluir" marcava "Pedido do titular";
não havia pergunta depois de exportar nem `_gz_responder_exportou`."""
import re

import odoo
from odoo import fields
from odoo.tests import HttpCase, tagged

from odoo.addons.gz_clinica.models.gz_marcas import MARCA

from .comum import AREA
from .test_fr13 import PROXIMA_SEGUNDA, QUARTA, SEGUNDA, TERCA, _FR13
from .test_r1_tours import UTIL
from .test_r2_tours import _TelasR2
from . import test_r3_tours as r3t
from .test_r4_tours import _TelasR4
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

RELATORIO = AREA + "/relatorio?periodo=30"


# ── 7. o "Sim" depois de baixar (servidor) ─────────────────────────────────────
# Obra 0811 · REL (item 2, "baixar ≠ enviar"): a pergunta é a faixa "Já enviou?" de cada relatório
# baixado (`/relatorio/enviou`); o "Sim" de um relatório de INCLUSÃO responde também a pergunta de
# segunda-feira da semana certa (`gz.recepcao.exportacao._gz_responder_semana`) — V15 (dono, 10/11
# 13:03): a pergunta de segunda voltou.
@tagged("post_install", "-at_install", "gz_up_2610n", "gz_portal_recepcao")
class Test2610nEnviouDepoisDeExportar(_FR13, HttpCase):

    def _semana(self, dia):
        return self.env["gz.recepcao.envio.semana"]._gz_da_semana(self.u1, dia)

    def _baixado(self):
        """O registro de um relatório de inclusão baixado por esta recepcionista (o arquivo em si
        é dos testes do relatório)."""
        hoje = self.u1._gz_hoje()
        return self.env["gz.recepcao.exportacao"].sudo().create({
            "empresa_id": self.u1.id, "convenio_id": self.d1["coop"].id, "tipo": "inclusao",
            "formato": "pdf", "inicio": hoje, "fim": hoje, "linhas": 1,
            "usuario_id": self.recep1.id})

    def _exportou(self, resposta="sim"):
        self.exportacao = self._baixado()
        return self._post(AREA + "/relatorio/enviou", {
            "resposta": resposta, "exportacao": str(self.exportacao.id), "relatorio": "inclusao",
            "periodo": "30"}, pagina=RELATORIO)

    def _log_exportou(self):
        return self.env["gz.recepcao.log"].sudo().search_count(
            [("ato", "=", "confirmou_envio"), ("usuario_id", "=", self.recep1.id)])

    def test_quarta_responde_a_proxima_segunda(self):
        self.dia = QUARTA
        # (a faixa do JS, escondida, sempre vem; a do servidor só com arquivo baixado)
        self.assertNotRegex(self.url_open(RELATORIO).text, r'aria-labelledby="gz-rel-enviou-\d+"',
                            "sem arquivo baixado, sem pergunta")
        resposta = self._exportou()
        self.assertEqual(resposta.status_code, 303)
        self.assertIn("/relatorio?relatorio=inclusao", resposta.headers["Location"])
        self.assertEqual(self.exportacao.resposta, "sim")
        self.assertFalse(self._semana(QUARTA).resposta, "a semana de hoje não muda")
        self.assertEqual(self._semana(PROXIMA_SEGUNDA).resposta, "sim")
        # respondida: a pergunta não vem mais, nem lá nem aqui
        self.assertNotIn('aria-labelledby="gz-rel-enviou-%d"' % self.exportacao.id,
                         self.url_open(RELATORIO).text)
        self.dia = PROXIMA_SEGUNDA
        self.assertFalse(self._tem_pergunta(), "a segunda depois do envio ainda pergunta")
        self.assertEqual(self._log_exportou(), 1)

    def test_segunda_em_aberto_responde_a_semana_de_hoje(self):
        self.dia = SEGUNDA
        self.assertTrue(self._tem_pergunta())
        self._exportou()
        self.assertEqual(self._semana(SEGUNDA).resposta, "sim")
        self.assertFalse(self._tem_pergunta())
        self.assertEqual(self._log_exportou(), 1, "o registro diz que veio do relatório")

    def test_terca_depois_do_nao_responde_a_semana_de_hoje(self):
        self.dia = SEGUNDA
        self._responder("nao")
        self.dia = TERCA
        self._exportou()
        linha = self._semana(TERCA)
        self.assertEqual(linha.resposta, "sim")
        self.assertEqual(linha.nao_vezes, 1, "o histórico do Não fica")
        self.assertEqual(self._log_exportou(), 1)
        self.assertFalse(self._semana(PROXIMA_SEGUNDA))

    def test_so_o_sim_grava(self):
        self.dia = QUARTA
        for forjada in ("nao", "nao_havia", "x"):
            resposta = self._exportou(forjada)
            # V4: só o "Sim" do "Já enviou?" grava (o "Não vou enviar" saiu)
            self.assertIn("aviso=envio_sem_arquivo", resposta.headers.get("Location", ""))
            self.assertFalse(self.exportacao.resposta, forjada)
        self.assertEqual(self._log_exportou(), 0)
        self.assertFalse(self._semana(PROXIMA_SEGUNDA))
        self.assertFalse(self._semana(QUARTA))
        # e a rota antiga não responde mais nada pelo "origem=exportou"
        self._post(AREA + "/envio_semana", {"resposta": "sim", "origem": "exportou"},
                   pagina=RELATORIO)
        self.assertFalse(self._semana(PROXIMA_SEGUNDA))


# ── 2610o: o "?v=" do JS/CSS acompanha a versão do módulo ────────────────
@tagged("post_install", "-at_install", "gz_up_2610n", "gz_portal_recepcao")
class Test2610oVersaoDosArquivos(_FR13, HttpCase):

    def test_js_e_css_com_a_versao_do_manifesto(self):
        from odoo.modules.module import get_manifest
        versao = get_manifest("gz_portal_recepcao")["version"]
        html = self.url_open(AREA).text
        for arquivo in ("area.css", "area.js", "conferencia.js", "correcao.js"):
            self.assertIn("%s?v=%s" % (arquivo, versao), html,
                          "%s sem a versão do manifesto: o navegador fica com o antigo" % arquivo)


# ── no navegador ──────────────────────────────────────────────────────
CONFERIR = UTIL + r"""
(async () => {
    try {
        const form = document.getElementById("gz-conf-form");
        // obra 0811 (item 1): a página não traz a resposta (os números certos o teste põe aqui)
        if (form.querySelector("[data-gz-uc-fim]")) { falhas.push("a resposta da UC na página"); }
        const uc = form.querySelector('input[name="uc4"]');
        const certo = "__UC4__";
        const pressionado = () => Array.from(form.querySelectorAll("[data-gz-item]"))
            .filter((b) => b.getAttribute("aria-pressed") === "true").map((b) => b.getAttribute("data-gz-item")).join(",");
        // 6. "Confere" leva ao próximo
        document.querySelector('input[name="c1"][value="sim"]').click();
        if (pressionado() !== "2") { falhas.push("Confere do 1 não foi ao 2: " + pressionado()); }
        document.querySelector('input[name="c2"][value="sim"]').click();
        document.querySelector('input[name="c3"][value="sim"]').click();
        if (document.activeElement !== uc) { falhas.push("depois do 3 o foco não foi à UC"); }
        // 2. o navegador não julga a UC (nem a errada): quem confere é o servidor, no Aprovar
        uc.value = certo === "0000" ? "1111" : "0000";
        uc.dispatchEvent(new Event("input", { bubbles: true }));
        const erro = (form.querySelector(".gz-uc-erro") || {}).textContent || "";
        if (erro.trim()) { falhas.push("o navegador julgou a UC: " + erro); }
        uc.value = certo; uc.dispatchEvent(new Event("input", { bubbles: true }));
        if (pressionado() !== "5") { falhas.push("UC certa não foi ao 5: " + pressionado()); }
        document.querySelector('input[name="c5"][value="nao"]').click();
        // 1. as marcas ficam na aba — sem a UC — e voltam na página aberta de novo
        const chave = Object.keys(sessionStorage).find((k) => k.startsWith("gzrc-rascunho:conf:"));
        if (!chave) { falhas.push("as marcas não foram guardadas"); fim(); return; }
        if (sessionStorage.getItem(chave).includes(certo) || sessionStorage.getItem(chave).includes("uc4")) {
            falhas.push("a UC foi para o armazenamento");
        }
        // a volta à página: o formulário que o SERVIDOR manda (nada marcado) e o script da
        // página de novo — como quem volta de "Algo não confere…" (o navegador do teste barra
        // janela nova sem clique, por isso não se abre outra aba)
        const html = await (await fetch(location.pathname, { credentials: "same-origin" })).text();
        const novo = new DOMParser().parseFromString(html, "text/html").getElementById("gz-conf-form");
        if (novo.querySelector("input[type=radio]:checked")) { falhas.push("o servidor já mandou marcado"); }
        form.replaceWith(document.importNode(novo, true));
        const script = document.createElement("script");
        script.src = document.querySelector('script[src*="conferencia.js"]').getAttribute("src") + "&volta=1";
        document.body.appendChild(script);
        const pronto = await esperar(() => document.querySelector("#gz-conf-form .gz-chk-ok") && document);
        for (const [nome, valor] of [["c1", "sim"], ["c2", "sim"], ["c3", "sim"], ["c5", "nao"]]) {
            if (!pronto.querySelector(`input[name="${nome}"][value="${valor}"]`).checked) {
                falhas.push("a marca não voltou: " + nome);
            }
        }
        if (pronto.querySelector('input[name="uc4"]').value) { falhas.push("a UC voltou"); }
        if (pronto.querySelector('input[name="c6"]:checked')) { falhas.push("marcou o que não estava marcado"); }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

CEP = UTIL + r"""
(async () => {
    try {
        const cep = document.getElementById("gz-cep");
        const botao = cep.form.querySelector("[data-gz-cep]");
        const aviso = () => (cep.form.querySelector(".gz-cep-aviso") || {}).textContent || "";
        cep.value = "123"; botao.click();
        if (!aviso().includes("Digite os 8 números")) { falhas.push("CEP curto sem aviso: " + aviso()); }
        // obra 0811 (item 4): a página chama a rota do SERVIDOR, que responde {ok, rua, …, erro}
        const urls = [];
        const json = (d) => Promise.resolve(new Response(JSON.stringify(d), { headers: { "Content-Type": "application/json" } }));
        window.fetch = (url) => { urls.push(String(url)); return json(
            { ok: false, erro: "Não achamos este CEP; preencha o endereço à mão." }); };
        cep.value = "88800-000"; botao.click();
        await esperar(() => aviso().includes("Não achamos este CEP"));
        if (urls.join() !== "/recepcao/contratos/cep") { falhas.push("o CEP chamou: " + urls.join()); }
        window.fetch = () => Promise.reject(new TypeError("Failed to fetch"));
        botao.click();
        await esperar(() => aviso().includes("Não deu para buscar o CEP agora"));
        window.fetch = () => json(
            { ok: true, rua: "Rua das Flores", bairro: "Centro", cidade: "Criciúma", uf: "SC", erro: "" });
        const enter = new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true });
        cep.dispatchEvent(enter);
        if (!enter.defaultPrevented) { falhas.push("Enter no CEP enviaria o formulário"); }
        await esperar(() => document.getElementById("gz-rua").value === "Rua das Flores");
        if (!aviso().includes("Endereço preenchido pelo CEP")) { falhas.push("sem o aviso de sucesso"); }
        if (document.activeElement !== document.getElementById("gz-num")) { falhas.push("o foco não foi ao número"); }
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

# obra 0811 · REL (item 2): a pergunta é a faixa da página (não mais o diálogo), por arquivo baixado
EXPORTAR = UTIL + r"""
(async () => {
    try {
        const faixa = document.getElementById("gz-rel-enviou-js");
        if (!faixa) { falhas.push("sem a pergunta depois de baixar"); fim(); return; }
        if (!faixa.hidden) { falhas.push("a pergunta apareceu antes de baixar"); }
        // o arquivo não baixa no teste: o envio é segurado depois dos ouvintes da página
        window.addEventListener("submit", (evento) => evento.preventDefault());
        document.querySelector('[data-gz-exportar="relatorio"]').click();
        await esperar(() => !faixa.hidden);
        if (faixa.contains(document.activeElement)) {
            falhas.push("um botão já vem escolhido: " + document.activeElement.textContent);
        }
        const sim = faixa.querySelector('button[value="sim"]');
        const chave = sim && sim.form.querySelector('input[name="chave"]');
        if (!chave || !chave.value) { falhas.push("o Sim não leva o código da página"); }
        conferirLargura();
        faixa.querySelector("[data-gz-enviou-depois]").click();
        if (!faixa.hidden) { falhas.push("Ainda não não fechou"); }
        if (document.getElementById("gz-rel-depois").hidden) { falhas.push("sem o 'Quando enviar…'"); }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

SEGUNDA_FOCO = UTIL + r"""
(async () => {
    try {
        const dlg = await esperar(() => document.getElementById("gz-dlg-envio"));
        await esperar(() => dlg.matches(":modal"));
        const ativo = document.activeElement;
        if (ativo && ativo.tagName === "BUTTON") { falhas.push("o foco começa num botão: " + ativo.value); }
        if (!dlg.contains(ativo)) { falhas.push("o foco saiu do diálogo"); }
        const cheios = Array.from(dlg.querySelectorAll("button[name=resposta]"))
            .filter((b) => !b.classList.contains("gz-btn-contorno")).map((b) => b.value);
        if (cheios.length) { falhas.push("botão em destaque, parece já escolhido: " + cheios); }
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""

EXCLUIR = r3t.UTIL + r"""
(async () => {
    try {
        const form = document.getElementById("gz-editar");
        const sai = form.querySelector("select[data-gz-sai]");
        if (!sai) { falhas.push("sem dependente que possa sair"); fim(); return; }
        const bloco = sai.closest(".gz-dep-atual");
        bloco.querySelector("[data-gz-excluir-dep]").click();
        if (sai.value !== "") { falhas.push("Excluir escolheu o motivo sozinho: " + sai.value); }
        if (!bloco.classList.contains("gz-dep-sai-on")) { falhas.push("o dependente não ficou marcado para sair"); }
        if (!sai.selectedOptions[0].textContent.includes("escolha o motivo")) { falhas.push("o select não pede o motivo"); }
        if (sai.checkValidity() || form.checkValidity()) { falhas.push("dá para enviar sem o motivo"); }
        sai.value = "mudou"; sai.dispatchEvent(new Event("change", { bubbles: true }));
        if (!sai.checkValidity()) { falhas.push("com o motivo ainda barra"); }
        if (sai.querySelector("[data-gz-escolha-motivo]")) { falhas.push("o 'escolha o motivo' ficou na lista"); }
        bloco.querySelector("[data-gz-desfazer-dep]").click();
        if (sai.value !== "" || !sai.checkValidity() || bloco.classList.contains("gz-dep-sai-on")) {
            falhas.push("Desfazer não voltou ao Continua no contrato");
        }
        conferirLargura();
    } catch (e) { falhas.push(e.message); }
    fim();
})();
"""


class _Telas2610nR2(_TelasR2):

    def _rodar(self):
        recep = self.recep[self.u1.id]
        d1 = self.dados[self.u1.id]
        cadastro = d1["conferir_cadastro"]
        uc4 = re.sub(r"\D", "", cadastro.t_uc)[-4:]
        self.browser_js(AREA + "/pedido/%d" % cadastro.id, CONFERIR.replace("__UC4__", uc4),
                        login=recep.login, timeout=120)
        self.browser_js(AREA + "/contrato/novo", CEP, login=recep.login, timeout=120)
        # obra 0811 · REL: a pergunta é do arquivo baixado — o período precisa de uma linha
        coop, titular = d1["coop"], d1["titular"]
        pessoa = self.env["res.partner"].create({"name": "Iara Inclusão Lima", "is_paciente": True,
                                                 "data_nascimento": NASCIMENTO_ADULTO})
        vinculo = self.env["gz.clinica.paciente.convenio"].with_context(gz_transferencia=MARCA).create({
            "paciente_id": pessoa.id, "convenio_id": coop.id, "tipo_titularidade": "dependente",
            "titular_id": titular.id, "numero_identificacao": "2610n-D"})
        self.env["gz.clinica.vinculo.evento"].create({
            "vinculo_id": vinculo.id, "paciente_id": pessoa.id, "titular_id": titular.id,
            "convenio_id": coop.id, "tipo": "inclusao", "data": fields.Datetime.now()})
        self.browser_js(RELATORIO, EXPORTAR, login=recep.login, timeout=120)


@tagged("post_install", "-at_install", "gz_up_2610n", "gz_portal_recepcao")
class Test2610nTelasCelular(_Telas2610nR2, HttpCase):
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_2610n_no_celular(self):
        self._rodar()


@tagged("post_install", "-at_install", "gz_up_2610n", "gz_portal_recepcao")
class Test2610nTelasComputador(_Telas2610nR2, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_2610n_no_computador(self):
        self._rodar()


@tagged("post_install", "-at_install", "gz_up_2610n", "gz_portal_recepcao")
class Test2610nSegundaSemEscolha(_FR13, HttpCase):

    @odoo.tests.no_retry
    def test_pergunta_de_segunda_sem_botao_escolhido(self):
        self.dia = SEGUNDA
        self.browser_js(AREA, SEGUNDA_FOCO, login=self.recep1.login, timeout=120)


@tagged("post_install", "-at_install", "gz_up_2610n", "gz_portal_recepcao")
class Test2610nExcluirSemMotivo(_TelasR4, HttpCase):
    browser_size = "1280x800"

    @odoo.tests.no_retry
    def test_excluir_dependente_pede_o_motivo(self):
        pedido = self._cadastro_assinado()
        self.assertIn("aviso=aprovado", self._aprovar_na_area(pedido).headers.get("Location", ""))
        self.browser_js(AREA + "/editar/%d" % pedido.titular_vinculo_id.id, EXCLUIR,
                        login=self.recep.login, timeout=120)

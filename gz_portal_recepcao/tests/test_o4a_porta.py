# -*- coding: utf-8 -*-
"""Obra 2011 (ciclo do contrato), onda 4, tarefa O4A — a PORTA ÚNICA no balcão.

* os cartões "O que a pessoa quer fazer?" na ficha da família, decididos no servidor: titular ativo
  (Atualizar dados, Incluir, Tirar, Pôr outra pessoa no lugar, Trocar a conta de luz, Cancelar; e,
  com o gestor, Transferir titularidade e Trocar de cooperativa); titular cancelado (só Voltar a
  ser associado); a pessoa "sem titular" (Entrar como dependente de outro titular e, adulta, Virar
  titular, com o Contrato novo preenchido); cada dependente com as ações DELE (Tirar, Mudar de
  titular — Q44, obra 0512: da recepção, de novo — e, adulto, Virar titular);
* o "Editar contrato" recortado pela intenção (a mesma tela; o servidor diz o que fica aberto);
* "Virar titular": o termo de exclusão que o titular assina, marcado pelo servidor — assinado, a
  saída é a do núcleo (`gz_sair_para_ser_titular`, O2C: não gasta vaga de substituição);
* "Mudar de titular" pela regra do núcleo (S8) e "Trocar de cooperativa" como registro do gestor;
* o GLOSSÁRIO ÚNICO com a catraca (nenhum termo proibido volta às telas) e o vermelho só na recusa;
* os cliques do caso comum (meta do plano, onda 4) contados pelo caminho de verdade.

Vermelho contra o `o2_integra` (ec8474a): não há cartões, rotas nem recorte; as telas usam os nomes
antigos ("Excluir este dependente", "Exclusão ou cancelamento", "troca(s)"…).

Rodar: --test-tags gz_o4a
"""
import base64
import json
import os
import pathlib
import re
import secrets
import subprocess

from lxml import etree

from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.tests.fabrica import cpf as _cpf
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import (AREA, FORM_CONFIRMAR, _opcoes_escolhidas, arvore, campos, conteudo,
                    formulario, jpeg, valor, codigo_da_folha)
from .comum_r4 import UC_NOVA, _R4

MODULO = pathlib.Path(__file__).resolve().parents[1]
#: os termos proibidos (literal: o teste roda também contra o código antigo, para o vermelho)
PROIBIDOS = ("carência", "Carência", "carencia", "CARÊNCIA", "Excluir este dependente",
             "Excluir um dependente", "Excluir dependente", "Sai do contrato",
             "Trocar por outra pessoa", "Troca de UC", "aditivo de UC", "Só registrar o pedido",
             "Exclusão ou cancelamento", "troca(s)", "readesão", "Readesão")
#: as metas do plano (§6, onda 4) e a contagem de HOJE (parecer 04 §7, lida do código)
METAS = {"incluir": (5, 4), "tirar": (11, 7), "conta_luz": (8, 6), "cancelar": (10, 7),
         "voltar": (9, 5)}
BRUNO_CPF = _cpf("622734115")
PRINTS = os.environ.get("GZ_O4A_PRINTS") or ""
NODE = "/opt/node22/bin/node"
NODE_PATH = "/home/claude/.npm-global/lib/node_modules"


def _sem_limite_de_memoria():
    """O Chromium do Playwright não cabe no limite de memória do processo do Odoo (herdado)."""
    import resource
    _mole, duro = resource.getrlimit(resource.RLIMIT_AS)
    resource.setrlimit(resource.RLIMIT_AS, (duro, duro))


def _proibidos(texto):
    return [termo for termo in PROIBIDOS if termo in (texto or "")]


def _texto(html):
    pagina = arvore(html)
    for lixo in pagina.xpath("//script|//style"):
        lixo.getparent().remove(lixo)
    return " ".join(pagina.text_content().split())


def _erros(html):
    return [" ".join(e.text_content().split())
            for e in arvore(html).xpath('//*[contains(@class, "gz-erro")]')]


class _Porta(_R4):

    def setUp(self):
        super().setUp()
        # o padrão do dono: os termos de saída em papel
        self.env["ir.config_parameter"].sudo().set_param(
            "gz_portal_recepcao.saida_eletronica", "False")
        self.pedido = self._contrato_aprovado()
        self.vinculo = self.pedido.titular_vinculo_id
        familia = self._familia(self.vinculo)
        self.lia = familia.filtered(lambda v: v.paciente_id.name == "Lia Pereira Dias")
        self.davi = familia.filtered(lambda v: v.paciente_id.name == "Davi Pereira Dias")
        self.assertTrue(self.lia and self.davi)
        self.ficha_url = AREA + "/familia/%d" % self.vinculo.id
        self.cliques = 0
        # as rotas de Cancelar e Voltar são da O4B (`_gz_o4b_cartoes`); sem ela, os cartões somem
        self.o4b = hasattr(self.env["gz.recepcao.familia"], "_gz_o4b_cartoes")

    # ── a ficha lida pelo servidor ─────────────────────────────────────
    def _ficha(self, destaque=None):
        return self.env["gz.recepcao.familia"].sudo()._gz_ficha(
            self.unidade, self.vinculo, destaque_id=destaque)

    def _codigos(self, cartoes):
        return [c["codigo"] for c in cartoes]

    def _cancelar_titular(self):
        self.vinculo.sudo().gz_cancelar_contrato("Termo de cancelamento assinado (O4A)")
        self.vinculo.invalidate_recordset()
        self.assertFalse(self.vinculo.ativo)

    # ── o navegador, contando os toques ────────────────────────────────
    def _clique(self, n=1):
        self.cliques += n

    def _abrir(self, url):
        resposta = self.url_open(url)
        self.assertEqual(resposta.status_code, 200, url + " " + resposta.text[-600:])
        return resposta.text

    def _da_busca_a_ficha(self, texto):
        """A busca do topo (digitar não conta) e o toque em "Editar contrato" (OP, 25/11: o "Ver a
        família" saiu; o "Editar contrato" leva à mesma ficha)."""
        lista = self._abrir(AREA)
        with mute_logger(*SILENCIO):
            resposta = self.url_open(AREA + "/buscar", data={
                "csrf_token": valor(lista, "csrf_token"), "q": texto})
        self.assertEqual(resposta.status_code, 200, resposta.text[-600:])
        html = resposta.text
        links = arvore(html).xpath('//a[contains(@class, "gz-editar-contrato")]/@href')
        self.assertTrue(links, "a busca não levou à família")
        self._clique()
        return self._abrir(links[0])

    def _cartao(self, html, codigo, pessoa=None):
        """O toque no cartão `codigo` (link ou formulário POST) — com `pessoa`, a ação na linha
        dela: a página seguinte."""
        pagina = arvore(html)
        if pessoa:
            alvo = pagina.xpath('//form[.//input[@name="dep"][@value="%d"]]//*[@data-gz-acao="%s"]'
                                % (pessoa.id, codigo))
        else:
            alvo = pagina.xpath('//*[@data-gz-cartao="%s" or @data-gz-acao="%s"]' % (codigo, codigo))
        self.assertTrue(alvo, "sem o cartão %s" % codigo)
        self._clique()
        alvo = alvo[0]
        if alvo.tag == "a":
            return self._abrir(alvo.get("href"))
        form = alvo.xpath("ancestor::form")[0]
        with mute_logger(*SILENCIO):
            resposta = self.url_open(form.get("action"), data=campos(form))
        self.assertEqual(resposta.status_code, 200, resposta.text[-600:])
        return resposta.text

    @staticmethod
    def _preenchido(form):
        """O que o navegador (com JS) manda do formulário como veio, inclusive o texto já
        preenchido: fica de fora o que está no `<noscript>` e no modelo escondido (`hidden`)."""
        dados = {}
        for campo in form.iter("input", "select", "textarea"):
            nome = campo.get("name")
            if not nome or campo.get("disabled") is not None \
                    or campo.xpath("ancestor::noscript or ancestor::*[@hidden]"):
                continue
            tipo = (campo.get("type") or "text").lower()
            if campo.tag == "select":
                valores = _opcoes_escolhidas(campo)
            elif campo.tag == "textarea":
                valores = [(campo.text or "").lstrip("\n")]
            elif tipo in ("radio", "checkbox"):
                valores = [campo.get("value", "on")] if campo.get("checked") is not None else []
            elif tipo in ("file", "submit", "button"):
                valores = []
            else:
                valores = [campo.get("value") or ""]
            dados.setdefault(nome, []).extend(valores)
        return {nome: (lista if len(lista) > 1 else lista[0])
                for nome, lista in dados.items() if lista}

    def _foto(self, cor=(90, 10, 10)):
        return ("foto.jpg", base64.b64decode(jpeg(cor)), "image/jpeg")


# ═══════════════════════════════════════════════════════════════════════════
# 1. Os cartões: o servidor decide quais valem
# ═══════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_o4a", "gz_portal_recepcao")
class TestO4aCartoes(_Porta, HttpCase):

    def test_titular_ativo_ve_os_cartoes_da_familia(self):
        ficha = self._ficha()
        self.assertEqual(self._codigos(ficha["cartoes"]),
                         ["atualizar", "incluir", "tirar", "trocar", "conta_luz"]
                         + (["cancelar"] if self.o4b else []))
        # obra 2811 (F2.4): óbito e separação pelo registro do gestor, já com o motivo. Q44 (obra
        # 0512): o "Mudar de titular" NÃO é do gestor — voltou para a linha de cada dependente
        self.assertEqual(self._codigos(ficha["cartoes_gestor"]),
                         ["transferir_falecimento", "transferir_separacao", "cooperativa"])
        self.assertFalse(ficha["pessoa_livre"])
        html = self._abrir(self.ficha_url)
        porta = arvore(html).xpath('//*[@data-gz-porta="familia"]')
        self.assertTrue(porta, "a ficha não tem a porta única")
        texto = " ".join(porta[0].text_content().split())
        for titulo in ("O que a pessoa quer fazer?", "Atualizar dados", "Incluir dependente",
                       "Tirar dependente", "Pôr outra pessoa no lugar", "Trocar a conta de luz",
                       "Transferir titularidade", "Trocar de cooperativa"):
            self.assertIn(titulo, texto)
        self.assertNotIn("Voltar a ser associado", texto, "titular ativo não volta")
        # o cartão de Incluir abre o Editar recortado pela intenção
        incluir = arvore(html).xpath('//a[@data-gz-cartao="incluir"]/@href')[0]
        self.assertEqual(incluir, AREA + "/editar/%d?intencao=incluir" % self.vinculo.id)
        # o Tirar leva o CPF por POST (nunca na URL)
        botao = arvore(html).xpath('//button[@data-gz-cartao="tirar"]')
        self.assertTrue(botao)
        form = botao[0].xpath("ancestor::form")[0]
        self.assertEqual(form.get("method"), "post")
        self.assertNotIn("cpf", form.get("action"))
        # o Cancelar é a rota da O4B ("Cancelar a partir da pessoa"); sem ela, o cartão some
        cancelar = arvore(html).xpath('//a[@data-gz-cartao="cancelar"]/@href')
        if self.o4b:
            self.assertEqual(cancelar, [self.env["gz.recepcao.familia"].sudo()._gz_o4b_cartoes(
                self.unidade, self.vinculo)["cancelar_url"]])
        else:
            self.assertEqual(cancelar, [])

    def test_dependentes_tem_as_acoes_deles(self):
        """Davi (adulto): Tirar · Mudar de titular · Virar titular. Lia (criança): sem Virar. Q44
        (obra 0512): o "Mudar de titular" voltou para a linha do dependente, com a recepção (desfaz
        a F3.4 da obra 2811, que o tinha levado a um cartão do gestor). Vermelho no 0811z10: a
        linha não tinha a ação e havia o cartão do gestor."""
        ficha = self._ficha()
        acoes = {p["id"]: [a["codigo"] for a in p["acoes"]] for p in ficha["pessoas"]}
        self.assertEqual(acoes[self.vinculo.id], [], "o titular não tem ação de dependente")
        # Q49 (obra 0512): o adulto também assina a própria saída
        self.assertEqual(acoes[self.davi.id],
                         ["tirar", "mudar_titular", "virar_titular", "sair_proprio"])
        self.assertEqual(acoes[self.lia.id], ["tirar", "mudar_titular"])
        html = self._abrir(self.ficha_url)
        self.assertIn("/familia/%d/virar_titular/%d" % (self.vinculo.id, self.davi.id), html)
        self.assertNotIn("/familia/%d/virar_titular/%d" % (self.vinculo.id, self.lia.id), html)
        self.assertIn("/familia/%d/mudar_titular/%d" % (self.vinculo.id, self.lia.id), html)
        self.assertEqual(len(arvore(html).xpath('//*[@data-gz-acao="mudar_titular"]')), 2)
        self.assertEqual(arvore(html).xpath('//*[@data-gz-cartao="mudar_titular"]'), [],
                         "sem o cartão do gestor")

    def test_titular_cancelado_so_ve_voltar_a_ser_associado(self):
        self._cancelar_titular()
        ficha = self._ficha()
        self.assertEqual(self._codigos(ficha["cartoes"]), ["voltar"] if self.o4b else [])
        self.assertEqual(ficha["cartoes_gestor"], [])
        self.assertTrue(all(not p.get("acoes") for p in ficha["pessoas"]))
        texto = _texto(self._abrir(self.ficha_url))
        if self.o4b:
            self.assertIn("Voltar a ser associado", texto)
        for some in ("Incluir dependente", "Trocar a conta de luz", "Cancelar o contrato",
                     "Transferir titularidade"):
            self.assertNotIn(some, texto)

    def test_sem_titular_ve_entrar_noutra_familia_e_virar_titular(self):
        self._cancelar_titular()
        self.davi.invalidate_recordset()
        self.assertEqual(self.davi.gz_situacao_familia, "sem_titular")
        livre = self._ficha(destaque=self.davi.id)["pessoa_livre"]
        self.assertTrue(livre)
        self.assertEqual(self._codigos(livre["cartoes"]), ["entrar_outro", "virar_titular"])
        self.assertIn("Sem titular", livre["situacao"])
        # Lia (criança) não vira titular
        lia = self._ficha(destaque=self.lia.id)["pessoa_livre"]
        self.assertEqual(self._codigos(lia["cartoes"]), ["entrar_outro"])
        # pela busca: o CPF do Davi leva à ficha com a pessoa em destaque e os dois cartões
        html = self._abrir(self.ficha_url + "?pessoa=%d" % self.davi.id)
        bloco = arvore(html).xpath('//*[@data-gz-porta="livre"]')
        self.assertTrue(bloco)
        texto = " ".join(bloco[0].text_content().split())
        self.assertIn("Entrar como dependente de outro titular", texto)
        self.assertIn("Virar titular", texto)
        # "Virar titular" abre o Contrato novo já preenchido (nome, CPF, nascimento; nunca o
        # contato)
        url = arvore(html).xpath('//a[@data-gz-cartao="virar_titular"]/@href')[0]
        self.assertEqual(url, AREA + "/contrato/novo?livre=%d" % self.davi.id)
        novo = self._abrir(url)
        self.assertEqual(valor(novo, "nome"), "Davi Pereira Dias")
        self.assertEqual(re.sub(r"\D", "", valor(novo, "cpf") or ""), re.sub(r"\D", "", self.davi
                                                                             .paciente_id.vat))
        # o id de outra pessoa (o titular, a Lia criança, um id forjado) abre o formulário vazio
        for forjado in (self.vinculo.id, self.lia.id, 999999999):
            self.assertFalse(valor(self._abrir(AREA + "/contrato/novo?livre=%d" % forjado),
                                   "nome"), forjado)

    def test_pessoa_de_outra_familia_nao_aparece_como_livre(self):
        """O `?pessoa=` só mostra quem foi DESTA família (o id forjado não revela ninguém)."""
        self._cancelar_titular()
        outra = self.env["gz.clinica.paciente.convenio"].sudo().search(
            [("id", "not in", self._familia(self.vinculo).ids + [self.vinculo.id, self.davi.id,
                                                                 self.lia.id])], limit=1)
        for forjado in (outra.id, 999999999):
            self.assertFalse(self._ficha(destaque=forjado)["pessoa_livre"], forjado)

    def test_vagas_de_substituicao_restam_n(self):
        plano = self.vinculo.plano_id.sudo()
        from odoo.addons.gz_clinica.tests.comum import marca_do_servidor
        plano.with_context(gz_plano_sem_versao=marca_do_servidor()).write(
            {"trocas_max": 2, "trocas_periodo_meses": 12})
        ficha = self._ficha()
        self.assertEqual(ficha["vagas"], "trocas: restam 2")      # E5: a palavra é "troca"
        trocar = [c for c in ficha["cartoes"] if c["codigo"] == "trocar"][0]
        self.assertIn("Trocas: restam 2", trocar["frase"])
        self.assertIn("trocas: restam 2", self._abrir(self.ficha_url))


# ═══════════════════════════════════════════════════════════════════════════
# 2. O "Editar contrato" recortado pela intenção
# ═══════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_o4a", "gz_portal_recepcao")
class TestO4aRecorte(_Porta, HttpCase):

    def _partes(self, html):
        pagina = arvore(html)
        return {sec.get("aria-labelledby"): sec.get("data-gz-recorte")
                for sec in pagina.xpath('//form[@id="gz-editar"]//section[@aria-labelledby]')
                if sec.get("aria-labelledby") in ("gz-familia-tit", "gz-incluir-tit",
                                                  "gz-dados-tit")}

    def test_cada_intencao_abre_so_a_parte_dela(self):
        base = AREA + "/editar/%d" % self.vinculo.id
        esperado = {
            "incluir": {"gz-familia-tit": "fora", "gz-incluir-tit": "dentro", "gz-dados-tit": "fora"},
            "trocar": {"gz-familia-tit": "dentro", "gz-incluir-tit": "dentro",
                       "gz-dados-tit": "fora"},
            "conta_luz": {"gz-familia-tit": "fora", "gz-incluir-tit": "fora",
                          "gz-dados-tit": "dentro"},
            "dados": {"gz-familia-tit": "dentro", "gz-incluir-tit": "fora",
                      "gz-dados-tit": "dentro"},
        }
        titulos = {"incluir": "Incluir dependente", "trocar": "Pôr outra pessoa no lugar",
                   "conta_luz": "Trocar a conta de luz", "dados": "Atualizar dados"}
        for intencao, partes in esperado.items():
            html = self._abrir(base + "?intencao=%s" % intencao)
            self.assertEqual(self._partes(html), partes, intencao)
            self.assertEqual(valor(html, "intencao"), intencao, "a intenção volta no formulário")
            tit = arvore(html).xpath('//h1[@data-gz-intencao="%s"]' % intencao)
            self.assertTrue(tit and titulos[intencao] in tit[0].text_content(), intencao)
            # o recolhido continua no formulário (o servidor lê tudo, como sempre)
            self.assertIn('name="cep"', html)
            self.assertIn('id="gz-ver-tudo"', html)
            self.assertIn(self.ficha_url, html, "o Voltar leva à ficha")
        # incluir já traz o primeiro bloco aberto (um toque a menos)
        html = self._abrir(base + "?intencao=incluir")
        blocos = arvore(html).xpath('//div[@id="gz-deps"]//input[@name="dep_nome"]')
        self.assertEqual(len(blocos), 1)
        # sem intenção (ou forjada): a tela inteira, como sempre
        for url in (base, base + "?intencao=<script>", base + "?intencao=cancelar"):
            html = self._abrir(url)
            self.assertEqual(set(self._partes(html).values()), {None}, url)
            self.assertNotIn('id="gz-ver-tudo"', html)

    def test_o_recorte_nunca_esconde_campo_obrigatorio_vazio_nem_o_que_mudou(self):
        Editar = self.env["gz.recepcao.editar"].sudo()
        form = Editar._gz_form(self.vinculo)
        self.assertEqual(Editar._gz_recorte(self.vinculo, "incluir", form)["partes"]["dados"],
                         "fora")
        form["titular"]["cep"] = ""
        self.assertEqual(Editar._gz_recorte(self.vinculo, "incluir", form)["partes"]["dados"],
                         "dentro", "o navegador não enviaria o obrigatório escondido")
        form = Editar._gz_form(self.vinculo)
        recorte = Editar._gz_recorte(self.vinculo, "conta_luz", form,
                                     existentes=[{"vid": self.lia.id, "sai": "mudou"}],
                                     novos=[{"nome": "Theo"}])
        self.assertEqual(recorte["partes"], {"familia": "dentro", "incluir": "dentro",
                                             "dados": "dentro"})
        self.assertEqual(set(Editar._gz_recorte(self.vinculo, "incluir", form, erro="x")
                             ["partes"].values()), {"dentro"})
        self.assertEqual(Editar._gz_recorte(self.vinculo, "nada", form), {})

    def test_incluir_pelo_recorte_gera_o_mesmo_pedido_de_sempre(self):
        _h, revisao, confirmacao = self._editar(self.vinculo, intencao="incluir", novos=[{
            "nome": "Theo Pereira Dias", "data_nascimento": "2021-02-02", "parentesco": "filho",
            "cpf": "", "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}])
        self.assertEqual(valor(revisao.text, "intencao"), "incluir",
                         "a intenção atravessa a revisão (oculto)")
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-800:])
        self.assertTrue(self._pedido_do_vinculo(self.vinculo))


# ═══════════════════════════════════════════════════════════════════════════
# 3. Virar titular (O2C, D4) e Mudar de titular (O2C, S8)
# ═══════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_o4a", "gz_portal_recepcao")
class TestO4aVirarTitular(_Porta, HttpCase):

    def _janela(self, vinculo):
        return AREA + "/familia/%d/virar_titular/%d" % (self.vinculo.id, vinculo.id)

    def _postar(self, caminho, dados, arquivos=None):
        html = self._abrir(caminho)
        dados = dict(dados, csrf_token=valor(html, "csrf_token"),
                     ato=valor(html, "ato") or secrets.token_urlsafe(24),
                     # E5: a versão da prévia do motor que a tela mostrou
                     **({"versao": valor(html, "versao")} if valor(html, "versao") else {}))
        with mute_logger(*SILENCIO):
            return self.url_open(caminho, data=dados, files=arquivos, allow_redirects=False)

    def test_virar_titular_pelo_termo_do_titular_e_a_saida_do_nucleo(self):
        html = self._abrir(self._janela(self.davi))
        texto = _texto(html)
        # E5: as frases são as do motor (o nome inteiro; a palavra é "troca", decisão 15)
        for frase in ("O que vai acontecer", "Davi Pereira Dias sai da família de Carlos Pereira Dias",
                      "não gasta troca", "prazo para uso do desconto",
                      "a mensalidade de Carlos Pereira Dias vai de"):
            self.assertIn(frase, texto)
        # sem o "conferi a conta de luz": recusa, nada nasce
        Contrato = self.env["gz.contrato"].sudo()
        antes = Contrato.search_count([("gz_rc_saida", "=", "exclusao")])
        resposta = self._postar(self._janela(self.davi), {})
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(_erros(resposta.text))
        self.assertEqual(Contrato.search_count([("gz_rc_saida", "=", "exclusao")]), antes)
        # com o "conferi": o termo de exclusão da FR14, marcado pelo servidor, para imprimir
        resposta = self._postar(self._janela(self.davi), {"conferiu": "1"})
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        self.assertIn("imprimir=1", resposta.headers["Location"])
        numero = int(re.search(r"/saida/(\d+)", resposta.headers["Location"]).group(1))
        termo = Contrato.browse(numero)
        self.assertTrue(termo.gz_rc_para_ser_titular)
        self.assertEqual(termo.dependente_vinculo_ids, self.davi)
        self.assertEqual(termo.gz_rc_saida_motivo, "Vai ter o próprio contrato (virar titular)")
        self.assertTrue(self.davi.ativo, "a saída vale quando o papel é assinado")
        # Q56 (correção 1 da obra 0512): quem assina no papel é o PRÓPRIO dependente; anexado, a
        # saída é a do núcleo (O2C): sem gastar vaga
        self.assertEqual(termo.parte_ids.filtered(lambda p: p.papel == "contratante").partner_id,
                         self.davi.paciente_id)
        pagina = self._abrir(AREA + "/saida/%d" % termo.id)
        dados = {"csrf_token": valor(pagina, "csrf_token"), "ato": valor(pagina, "ato"),
                 "codigo_folha": codigo_da_folha(termo)}     # O4B (C6)
        with mute_logger(*SILENCIO):
            anexou = self.url_open(AREA + "/saida/%d/anexar" % termo.id, data=dados,
                                   files={"arquivo": self._foto((20, 90, 20))},
                                   allow_redirects=False)
        self.assertEqual(anexou.status_code, 303, anexou.text[-800:])
        self.davi.invalidate_recordset()
        self.assertFalse(self.davi.ativo)
        saida = self.davi.sudo().evento_ids.filtered(lambda e: e.tipo == "exclusao")
        self.assertEqual(len(saida), 1)
        self.assertTrue(saida.gz_sem_troca, "a saída para virar titular não gasta vaga (D4b)")
        self.assertIn("para ter o próprio contrato", saida.motivo, "o caminho do O2C")
        termo.invalidate_recordset()
        self.assertIn("virar titular", termo.gz_rc_saida_resultado)
        # o "Abrir um Contrato novo" de sempre (BUG-11) aparece para ele
        self.assertIn("/contrato/novo?de=%d&amp;p=%d" % (termo.id, self.davi.id),
                      self._abrir(AREA + "/saida/%d" % termo.id))

    def test_crianca_nao_vira_titular_e_a_marca_e_so_do_servidor(self):
        resposta = self._postar(self._janela(self.lia), {"conferiu": "1"})
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(any("18 anos" in e for e in _erros(resposta.text)), _erros(resposta.text))
        # o cliente não marca o termo
        termo = self.env["gz.contrato"].sudo().search([], limit=1)
        from odoo.exceptions import UserError
        with self.assertRaises(UserError):
            termo.with_user(self.gestor).write({"gz_rc_para_ser_titular": True})
        with self.assertRaises(UserError):
            termo.with_context(gz_rc_vira_titular=True).write({"gz_rc_para_ser_titular": True})
        # o id do titular, de outra família ou forjado: o 404 neutro
        neutro = self.url_open(AREA + "/familia/%d/virar_titular/999999999" % self.vinculo.id)
        self.assertEqual(neutro.status_code, 404)
        self.assertEqual(self.url_open(self._janela(self.vinculo)).status_code, 404)

    def _bruno(self):
        """Um titular ativo de outra família, na mesma unidade."""
        bruno = self.env["res.partner"].sudo().create({
            "name": "Bruno Novo Titular", "is_paciente": True, "vat": BRUNO_CPF,
            "phone": "48999660001", "data_nascimento": "1980-01-01"})
        novo = self.env["gz.clinica.paciente.convenio"].sudo().create({
            "paciente_id": bruno.id, "convenio_id": self.coop.id,
            "numero_identificacao": "55554444"})
        # a família do Bruno já existe: o termo de adesão dele sai da fila (senão quem entra vai
        # no termo de adesão ainda pendente — "família nova recebe um termo só")
        self.env["gz.contrato"].sudo()._cron_gz_termos_enviar()
        return bruno, novo

    def test_mudar_de_titular_pela_recepcao_com_a_previa_e_o_termo(self):
        """Q44 (obra 0512): "Mudar de titular" é da RECEPÇÃO — o CPF do novo titular, a prévia do
        núcleo (sem gravar), o "conferi o documento" e a conclusão pela regra do núcleo; o termo de
        inclusão da família nova é do NOVO titular. Vermelho no 0811z10 (F3.4): a rota da linha
        redirecionava (303) ao registro do gestor e nada mudava no contrato."""
        bruno, novo = self._bruno()
        caminho = AREA + "/familia/%d/mudar_titular/%d" % (self.vinculo.id, self.lia.id)
        # a tela abre (não redireciona ao registro do gestor)
        resposta = self.url_open(caminho, allow_redirects=False)
        self.assertEqual(resposta.status_code, 200, resposta.headers.get("Location"))
        self.assertIn("CPF do novo titular", _texto(resposta.text))
        # a prévia S8, calculada no servidor, sem gravar
        resposta = self._postar(caminho, {"cpf": BRUNO_CPF, "etapa": "previa"})
        self.assertEqual(resposta.status_code, 200)
        texto = _texto(resposta.text)
        # E5: a confirmação devolve a versão da prévia do motor que a tela mostrou
        versao = valor(resposta.text, "versao")
        self.assertTrue(versao, "a prévia leva a versão do motor")
        self.assertIn("sai da família de Carlos Pereira Dias (sem gastar troca) e entra "
                      "na de Bruno Novo Titular", texto)
        self.assertIn("Sim, prosseguir", texto)
        # Q53 (correção 1 da obra 0512): o termo da família nova nasce SEMPRE
        self.assertIn("Bruno Novo Titular assina o termo de inclusão", texto)
        self.lia.invalidate_recordset()
        self.assertTrue(self.lia.ativo, "a prévia não grava")
        # sem o "conferi o documento do novo titular": recusa
        resposta = self._postar(caminho, {"cpf": BRUNO_CPF, "etapa": "confirmar"})
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(_erros(resposta.text))
        self.lia.invalidate_recordset()
        self.assertTrue(self.lia.ativo)
        # confirmado: a pessoa vai para a família do Bruno; a ficha nova abre com ela em destaque
        resposta = self._postar(caminho, {"cpf": BRUNO_CPF, "etapa": "confirmar",
                                          "presente": "1", "versao": versao})
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        self.assertIn("/familia/%d" % novo.id, resposta.headers["Location"])
        lia = self.lia.paciente_id
        self.assertEqual(lia.gz_titular_familia_id, bruno)
        saida = self.lia.sudo().evento_ids.filtered(lambda e: e.tipo == "exclusao")
        self.assertTrue(saida.gz_sem_troca)
        entra = self.env["gz.clinica.paciente.convenio"].sudo().search([
            ("paciente_id", "=", lia.id), ("titular_id", "=", bruno.id)])
        self.assertEqual(len(entra), 1)
        termo = self.env["gz.contrato"].sudo().search([
            ("dependente_vinculo_ids", "in", entra.ids), ("efeito", "=", "inclusao")])
        # o termo de inclusão da família nova: quem assina é o novo titular (Q53: sempre)
        self.assertEqual(len(termo), 1, "o termo de inclusão da família nova")
        self.assertEqual(termo.vinculo_id, novo)
        self.assertEqual(termo.parte_ids.filtered(
            lambda p: p.papel == "contratante").partner_id, bruno)
        self.assertIn("feito=mudou_titular_termo", resposta.headers["Location"])
        self.assertIn("O termo de inclusão vai para este titular assinar",
                      _texto(self._abrir(resposta.headers["Location"])))
        # nenhum registro para o gestor nasceu: a recepção concluiu
        self.assertFalse(self.env["gz.clinica.registro.gestor"].sudo().search([
            ("frase", "ilike", "família de outro titular")]))
        # CPF de quem não é titular ativo da unidade: a recusa, sem revelar nada
        resposta = self._postar(AREA + "/familia/%d/mudar_titular/%d" % (
            self.vinculo.id, self.davi.id), {"cpf": _cpf("111444777"), "etapa": "previa"})
        self.assertTrue(any("Não achamos um titular" in e for e in _erros(resposta.text)))

    def test_mudar_de_titular_sem_o_redirecionamento_do_gestor(self):
        """Q44: a rota do registro do gestor (`/familia/<t>/mudar_titular`, a F3.4) saiu, e o id
        forjado ou de fora da família é o 404 neutro. Vermelho no 0811z10: a rota abria o
        "Registrar para o gestor" (200) com o motivo "outro"."""
        self.assertEqual(self.url_open(AREA + "/familia/%d/mudar_titular" % self.vinculo.id,
                                       allow_redirects=False).status_code, 404)
        for caminho in (AREA + "/familia/%d/mudar_titular/999999999" % self.vinculo.id,
                        AREA + "/familia/%d/mudar_titular/%d" % (self.vinculo.id,
                                                                 self.vinculo.id),
                        AREA + "/familia/999999999/mudar_titular/%d" % self.lia.id):
            self.assertEqual(self.url_open(caminho, allow_redirects=False).status_code, 404,
                             caminho)

    def test_trocar_de_cooperativa_vira_registro_do_gestor(self):
        caminho = AREA + "/familia/%d/cooperativa" % self.vinculo.id
        html = self._abrir(caminho)
        self.assertIn("Trocar de cooperativa", html)
        form = formulario(html)
        dados = self._preenchido(form)
        dados.update(motivo="outro", ato=secrets.token_urlsafe(24))
        self.assertIn("outra cooperativa", dados.get("frase") or "")
        Registro = self.env["gz.clinica.registro.gestor"].sudo()
        antes = Registro.search_count([])
        with mute_logger(*SILENCIO):
            resposta = self.url_open(form.get("action"), data=dados, allow_redirects=False)
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        self.assertEqual(Registro.search_count([]), antes + 1)
        self.assertTrue(self.vinculo.ativo, "nada muda no contrato: o gestor conclui")


# ═══════════════════════════════════════════════════════════════════════════
# 4. O glossário único (a catraca) e o vermelho só na recusa
# ═══════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_o4a", "gz_portal_recepcao")
class TestO4aGlossario(_Porta, HttpCase):

    def test_catraca_nenhum_termo_proibido_nos_templates_e_no_js_do_balcao(self):
        achados = []
        for arquivo in sorted((MODULO / "views").glob("*.xml")):
            fonte = arquivo.read_text()
            if "<template" not in fonte:
                continue   # a tela do Odoo (backend), não o balcão
            raiz = etree.fromstring(fonte.encode(), etree.XMLParser(remove_comments=True))
            textos = [t for t in raiz.xpath("//text()")]
            textos += [v for el in raiz.iter() if isinstance(el.tag, str)
                       for k, v in el.attrib.items() if not k.startswith("t-")]
            for termo in _proibidos("\n".join(textos)):
                achados.append("%s: %s" % (arquivo.name, termo))
        for arquivo in sorted((MODULO / "static" / "src" / "js").glob("*.js")):
            fonte = re.sub(r"/\*.*?\*/", "", arquivo.read_text(), flags=re.S)
            fonte = re.sub(r"(^|[^:\\])//[^\n]*", r"\1", fonte)
            literais = re.findall(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'', fonte)
            for termo in _proibidos("\n".join(literais)):
                achados.append("%s: %s" % (arquivo.name, termo))
        self.assertFalse(achados, "termo proibido de volta às telas: %s" % "; ".join(achados))

    def test_catraca_nas_telas_renderizadas(self):
        base = AREA + "/editar/%d" % self.vinculo.id
        paginas = [AREA, AREA + "/saida?tipo=exclusao", AREA + "/alterar", AREA + "/dependentes",
                   self.ficha_url, base] + [
            base + "?intencao=%s" % i for i in ("dados", "incluir", "trocar", "conta_luz")]
        achados = []
        for url in paginas:
            for termo in _proibidos(_texto(self._abrir(url))):
                achados.append("%s: %s" % (url, termo))
        # a revisão do Editar com uma saída e uma troca de conta de luz, e a tela da FR14
        _h, revisao, _c = self._editar(self.vinculo, confirmar=False, foto=True,
                                       uc=UC_NOVA, conta_no_nome="1",
                                       ex={0: {"sai": "pedido_titular"}})
        for termo in _proibidos(_texto(revisao.text)):
            achados.append("revisão: %s" % termo)
        telas = [("tirar", self._cartao(self._abrir(self.ficha_url), "tirar"))]
        if self.o4b:
            telas.append(("cancelar", self._cartao(self._abrir(self.ficha_url), "cancelar")))
        for nome, html in telas:
            for termo in _proibidos(_texto(html)):
                achados.append("%s: %s" % (nome, termo))
        self.assertFalse(achados, "; ".join(achados))

    def test_vermelho_so_na_recusa(self):
        ficha = self._abrir(self.ficha_url)
        porta = etree.tostring(arvore(ficha).xpath('//*[@data-gz-porta="familia"]')[0],
                               encoding="unicode")
        self.assertNotIn("perigo", porta, "escolha da pessoa não é recusa")
        editar = self._abrir(AREA + "/editar/%d" % self.vinculo.id)
        botao = arvore(editar).xpath('//button[@data-gz-excluir-dep]')[0]
        self.assertNotIn("perigo", botao.get("class"))
        self.assertIn("Tirar dependente", botao.text_content())
        selo = arvore(editar).xpath('//*[contains(@class, "gz-dep-selo")]')[0]
        self.assertNotIn("perigo", selo.get("class"))
        saida = self._abrir(AREA + "/saida?tipo=exclusao")
        self.assertNotIn("gz-tom-perigo", etree.tostring(conteudo(saida), encoding="unicode"))
        # a recusa continua vermelha (com saída): a criança não vira titular
        html = self._abrir(AREA + "/familia/%d/virar_titular/%d" % (self.vinculo.id,
                                                                    self.lia.id))
        self.assertTrue(arvore(html).xpath('//*[contains(@class, "gz-erro")][@role="alert"]'))


# ═══════════════════════════════════════════════════════════════════════════
# 5. Os cliques do caso comum (a meta do plano, onda 4)
# ═══════════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_o4a", "gz_portal_recepcao")
class TestO4aCliques(_Porta, HttpCase):
    """Cada toque da recepcionista conta 1 (link, botão, caixa de marcar, escolha de arquivo ou de
    opção); digitar não conta — a mesma régua do parecer 04 §7. Começa na busca do topo."""

    def _registrar(self, caso):
        antes, meta = METAS[caso]
        self.assertLessEqual(self.cliques, meta, "%s: %d cliques (meta %d)" % (
            caso, self.cliques, meta))
        caminho = pathlib.Path(os.environ.get("GZ_O4A_CLIQUES", "/tmp/gz_o4a_cliques.json"))
        try:
            dados = json.loads(caminho.read_text()) if caminho.exists() else {}
            dados[caso] = {"antes": antes, "meta": meta, "depois": self.cliques}
            caminho.write_text(json.dumps(dados, indent=1, sort_keys=True))
        except OSError:
            pass

    def _confirmar_editar(self, html, extra=None, arquivos=None):
        form = formulario(html, '//form[@id="gz-editar"]')
        dados = self._preenchido(form)
        dados.update(extra or {})
        dados["etapa"] = "revisar"
        self._clique()   # "Revisar e enviar"
        with mute_logger(*SILENCIO):
            revisao = self.url_open(form.get("action"), data=dados, files=arquivos)
        self.assertEqual(revisao.status_code, 200)
        confirmar = formulario(revisao.text, FORM_CONFIRMAR)
        self.assertIsNotNone(confirmar, _erros(revisao.text) or revisao.text[-1200:])
        self._clique()   # "Enviar"
        with mute_logger(*SILENCIO):
            return self.url_open(confirmar.get("action"),
                                 data=dict(campos(confirmar), etapa="confirmar"),
                                 allow_redirects=False)

    def _termo_da_saida(self, html, extra=None):
        """Na tela da FR14: ("Ver o que vai acontecer", REAUD-1/C3: a prévia do motor no "Tirar
        dependente") → "Salvar e gerar PDF" → imprimir → escolher o arquivo → Anexar."""
        previa = arvore(html).xpath('//form[.//button[@name="etapa"][@value="previa"]]')
        if previa and not arvore(html).xpath('//button[@name="etapa"][@value="salvar"]'):
            self._clique()   # "Ver o que vai acontecer"
            with mute_logger(*SILENCIO):
                resposta = self.url_open(previa[0].get("action"),
                                         data=dict(campos(previa[0]), etapa="previa"))
            self.assertEqual(resposta.status_code, 200, _erros(resposta.text))
            html = resposta.text
        form = arvore(html).xpath('//form[.//button[@name="etapa"][@value="salvar"]]')[0]
        dados = dict(campos(form), etapa="salvar", **(extra or {}))
        self._clique()   # "Salvar e gerar PDF"
        with mute_logger(*SILENCIO):
            resposta = self.url_open(form.get("action"), data=dados, allow_redirects=False)
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        numero = int(re.search(r"/saida/(\d+)", resposta.headers["Location"]).group(1))
        pagina = self._abrir(resposta.headers["Location"])
        self._clique()   # "Imprimir"
        self.assertEqual(self.url_open(AREA + "/saida/%d/pdf" % numero).status_code, 200)
        self._clique(2)  # escolher o arquivo + "Anexar"
        with mute_logger(*SILENCIO):
            anexou = self.url_open(AREA + "/saida/%d/anexar" % numero, data={
                "csrf_token": valor(pagina, "csrf_token"), "ato": valor(pagina, "ato"),
                # O4B (C6): o código da folha impressa (digitar não conta como clique)
                "codigo_folha": codigo_da_folha(self.env["gz.contrato"].sudo().browse(numero))},
                files={"arquivo": self._foto((20, 90, 20))}, allow_redirects=False)
        self.assertEqual(anexou.status_code, 303, anexou.text[-600:])
        return self.env["gz.contrato"].sudo().browse(numero)

    def test_incluir_4_cliques(self):
        ficha = self._da_busca_a_ficha("Carlos Pereira")
        editar = self._cartao(ficha, "incluir")
        confirmacao = self._confirmar_editar(editar, {
            "dep_nome": "Theo Pereira Dias", "dep_data_nascimento": "2021-02-02",
            "dep_nome_mae": "Rosa Pereira Dias", "dep_nome_pai": "Não declarado"})
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-800:])
        self._registrar("incluir")

    def test_tirar_ate_7_cliques(self):
        ficha = self._da_busca_a_ficha("Carlos Pereira")
        tela = self._cartao(ficha, "tirar", pessoa=self.davi)   # a linha do Davi: já vem marcado
        termo = self._termo_da_saida(tela)
        self.davi.invalidate_recordset()
        self.assertFalse(self.davi.ativo)
        self.assertEqual(termo.estado, "assinado")
        self._registrar("tirar")

    def test_trocar_a_conta_de_luz_6_cliques(self):
        ficha = self._da_busca_a_ficha("Carlos Pereira")
        editar = self._cartao(ficha, "conta_luz")
        self._clique(2)   # a foto da conta nova + "Conferi: está no nome do titular"
        confirmacao = self._confirmar_editar(editar, {"uc": UC_NOVA, "conta_no_nome": "1"},
                                             arquivos={"foto_conta": self._foto()})
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-800:])
        self._registrar("conta_luz")

    def test_cancelar_ate_7_cliques(self):
        if not self.o4b:
            self.skipTest("o Cancelar da ficha é a rota da O4B (o coordenador junta)")
        ficha = self._da_busca_a_ficha("Carlos Pereira")
        tela = self._cartao(ficha, "cancelar")
        self.assertIn("Saem junto", _texto(tela))
        self._clique()   # o motivo
        self._termo_da_saida(tela, {"motivo": "nao_usa"})
        self.vinculo.invalidate_recordset()
        self.assertFalse(self.vinculo.ativo)
        self._registrar("cancelar")

    def test_voltar_a_ser_associado_tem_porta_na_ficha(self):
        """Até a busca chegar à porta: 2 toques (o formulário pré-preenchido pelo CPF é da O4B)."""
        if not self.o4b:
            self.skipTest("o Voltar da ficha é a rota da O4B (o coordenador junta)")
        self._cancelar_titular()
        ficha = self._da_busca_a_ficha("Carlos Pereira")
        self.assertTrue(arvore(ficha).xpath('//*[@data-gz-cartao="voltar"]'))
        self._cartao(ficha, "voltar")
        self.assertEqual(self.cliques, 2)


# ═══════════════════════════════════════════════════════════════════════════
# 6. Os prints (Playwright) — só com GZ_O4A_PRINTS=<pasta>
# ═══════════════════════════════════════════════════════════════════════════
PRINT_JS = r"""
const { chromium } = require('playwright');
(async () => {
  const [base, sid, ua, pasta, roteiro] = process.argv.slice(2);
  const paginas = JSON.parse(roteiro);
  const navegador = await chromium.launch();
  for (const largura of [390, 1280]) {
    const ctx = await navegador.newContext({ viewport: { width: largura, height: largura < 600 ? 844 : 800 },
                                             userAgent: ua, deviceScaleFactor: 1 });
    await ctx.addCookies([{ name: 'session_id', value: sid, url: base }]);
    const pagina = await ctx.newPage();
    for (const [nome, caminho] of paginas) {
      await pagina.goto(base + caminho, { waitUntil: 'networkidle' });
      const rola = await pagina.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
      if (rola > 1) console.log(`ROLA ${nome} ${largura}: ${rola}`);
      if (!(await pagina.$('.gz-tela'))) console.log(`SEM TELA ${nome} ${largura}`);
      await pagina.screenshot({ path: `${pasta}/${nome}_${largura}.png`, fullPage: true });
    }
    await ctx.close();
  }
  await navegador.close();
  console.log('PRINTS OK');
})().catch((e) => { console.error(e.message); process.exit(1); });
"""


@tagged("post_install", "-at_install", "gz_o4a", "gz_portal_recepcao")
class TestO4aPrints(_Porta, HttpCase):

    def test_prints_390_e_1280(self):
        if not PRINTS or not os.path.exists(NODE):
            self.skipTest("sem GZ_O4A_PRINTS (os prints são do relatório)")
        pasta = pathlib.Path(PRINTS)
        pasta.mkdir(parents=True, exist_ok=True)
        roteiro = [["ficha_titular_ativo", self.ficha_url],
                   ["editar_incluir", AREA + "/editar/%d?intencao=incluir" % self.vinculo.id],
                   ["editar_conta_luz", AREA + "/editar/%d?intencao=conta_luz" % self.vinculo.id],
                   ["virar_titular", AREA + "/familia/%d/virar_titular/%d" % (self.vinculo.id,
                                                                            self.davi.id)]]
        script = pasta / "_prints.js"
        script.write_text(PRINT_JS)
        sid = self.opener.cookies.get("session_id")

        def rodar(paginas):
            # o Chromium de fora não tem o cookie de teste do Odoo: as requisições da janela
            # são liberadas só aqui (`allow_requests`)
            with self.allow_requests(all_requests=True):
                saida = self._rodar_node(script, sid, paginas)
            self.assertIn("PRINTS OK", saida.stdout, saida.stderr[-1500:])
            self.assertNotIn("ROLA", saida.stdout, saida.stdout)
            self.assertNotIn("SEM TELA", saida.stdout, saida.stdout)
        rodar(roteiro)
        self._cancelar_titular()
        rodar([["ficha_titular_cancelado", self.ficha_url],
               ["ficha_sem_titular", self.ficha_url + "?pessoa=%d" % self.davi.id]])
        script.unlink()

    def _rodar_node(self, script, sid, paginas):
        from .comum import NAVEGADOR
        pasta = pathlib.Path(PRINTS)
        return subprocess.run(
            [NODE, str(script), self.base_url(), sid, NAVEGADOR, str(pasta), json.dumps(paginas)],
            capture_output=True, text=True, timeout=240,
            env=dict(os.environ, NODE_PATH=NODE_PATH), preexec_fn=_sem_limite_de_memoria)

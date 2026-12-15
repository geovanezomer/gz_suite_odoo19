# -*- coding: utf-8 -*-
"""Obra 0811 · L2 — o Meu dia e as filas no visual novo (o mockup aprovado), pelo servidor.

* A raiz da área é o **Meu dia** (template `dia`): a saudação (Q4), os 4 números das filas com o link
  de cada uma (nunca `data-gz-dia`), "O que fazer agora" na ordem das faixas (vencido antes de
  ligar; o "Ligar" é um formulário que abre a tela Ligar) e a "Semana na unidade" com a altura da
  barra em atributo do SVG — nada de `style`, `<style>` nem script na página.
* `?aba=` continua abrindo a fila; os chips trazem a quantidade de cada filtro (a mesma conta da
  lista); "Concluídos" separa aprovados e encerrados.
* A busca cai em "Para conferir"; o resultado traz o `vinculo_id` do titular e, com a UC oculta
  (V3: desfeito o O1) a UC inteira.
* Item 13 (R-SEG): o pedido com o número marcado como errado sai do "Ligar" (a conta do menu
  também) e volta ao "Esperando" com o "Número errado", sem o "Reenviar".

Vermelhos contra o main de antes do L2 (`bdd7ae2`): a raiz desenhava a lista; não havia KPI, item,
semana, quantidade nos chips, filtro de Concluídos, `vinculo_id` nem a regra do número errado."""
import re
from datetime import datetime, time, timedelta

import pytz

from odoo import fields
from odoo.tests import HttpCase, tagged

from .comum import AREA, arvore, conteudo
from .test_fr8 import _FR8


def _texto(no):
    return re.sub(r"\s+", " ", no.text_content()).strip()


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVFilas(_FR8, HttpCase):

    def _dia(self):
        return conteudo(self.url_open(AREA).text)

    # ── o Meu dia ──────────────────────────────────────────────────────
    def test_raiz_e_o_meu_dia_com_os_numeros_das_filas(self):
        self.d1["conferir"].sudo().write({"atrasada": True})
        html = self.url_open(AREA).text
        dia = conteudo(html)
        self.assertTrue(dia.xpath('.//div[contains(@class, "gz-tela-dia")]'), "o Meu dia")
        self.assertRegex(_texto(dia.xpath('.//h1[@id="gz-dia-saudacao"]')[0]),
                         r"^(Bom dia|Boa tarde|Boa noite), \w+")
        kpis = dia.xpath('.//nav[contains(@class, "gz-kpis")]/a[contains(@class, "gz-kpi")]')
        self.assertEqual([k.get("href") for k in kpis], [
            AREA + "?aba=conferir", AREA + "?aba=esperando", AREA + "?aba=ligar",
            AREA + "?aba=resolvidos&filtro=aprovados"])
        contadores = self.env["gz.recepcao.consulta"]._gz_contadores(self.u1)
        numeros = [int(_texto(k.xpath('.//span[@class="gz-kpi-n"]')[0])) for k in kpis]
        self.assertEqual(numeros[:3], [contadores["conferir"], contadores["esperando"],
                                       contadores["ligar"]])
        self.assertEqual(numeros[3], 1, "o aprovado de hoje (o de 40 dias fica de fora)")
        self.assertFalse([k for k in kpis if k.get("data-gz-dia")], "KPI nunca é gancho da FR13")
        vencidos = self.env["gz.clinica.adesao"].sudo().search_count(
            self.env["gz.recepcao.consulta"]._gz_dominio_aba(self.u1, "conferir", "vencidos"))
        self.assertIn("%d vencido" % vencidos, _texto(kpis[0]))
        # as filas continuam pela URL de sempre
        lista = conteudo(self.url_open(AREA + "?aba=conferir").text)
        self.assertTrue(lista.xpath('.//div[contains(@class, "gz-tela-conferir")]'))
        self.assertFalse(lista.xpath('.//div[contains(@class, "gz-tela-dia")]'))

    def test_o_que_fazer_na_ordem_e_o_ligar_por_formulario(self):
        self.d1["conferir"].sudo().write({"atrasada": True})
        dia = self._dia()
        itens = dia.xpath('.//ul[contains(@class, "gz-acoes")]/li')
        self.assertTrue(itens)
        primeiro = itens[0]
        self.assertIn("Vencido", _texto(primeiro))
        self.assertIn("Conferir", _texto(primeiro))
        self.assertEqual(primeiro.xpath(".//a/@href"), [AREA + "/pedido/%d" % self.d1["conferir"].id])
        ligar = [i for i in itens if "Ligar para" in _texto(i)]
        self.assertEqual(len(ligar), 1)
        form = ligar[0].xpath(".//form")[0]
        self.assertEqual(form.get("action"), AREA + "/pedido/%d/telefone" % self.d1["ligar"].id)
        self.assertTrue(form.xpath('.//input[@name="csrf_token"]'))
        posicoes = [n for n, i in enumerate(itens) if "Vencido" in _texto(i)] + \
            [n for n, i in enumerate(itens) if "Ligar para" in _texto(i)]
        self.assertEqual(posicoes, sorted(posicoes), "o vencido antes do ligar")
        # a ordem pelo servidor: faixas crescentes, tom só da lista branca
        mostrados, _mais = self.env["gz.recepcao.consulta"]._gz_o_que_fazer_ordenado(self.u1)
        self.assertEqual([i["ordem"] for i in mostrados], sorted(i["ordem"] for i in mostrados))
        self.assertFalse([i for i in mostrados if i["tom"] not in
                          ("perigo", "alerta", "info", "neutro", "ok")])
        # tudo em dia: o texto do vazio (com o gestor da unidade cadastrado: sem ele, o Meu dia avisa
        # que falta gestor — PRD-8, R-FAM)
        self.u1.sudo().gz_adesao_responsavel_ids = [(6, 0, self.interno.ids)]
        self.d1["conferir"].sudo().write({"atrasada": False})
        Adesao = self.env["gz.clinica.adesao"].sudo()
        Adesao.search([("company_id", "=", self.u1.id),
                       ("estado", "not in", ("concluida", "cancelada"))]).write({"estado": "cancelada"})
        self.assertIn("Nada urgente agora. Bom trabalho!", _texto(self._dia()))

    def test_semana_no_svg_sem_style_nem_script(self):
        html = self.url_open(AREA).text
        dia = conteudo(html)
        barras = dia.xpath('.//ol[contains(@class, "gz-semana")]/li')
        self.assertEqual(len(barras), 7)
        self.assertEqual(len([b for b in barras if "gz-semana-hoje" in (b.get("class") or "")]), 1)
        for barra in barras:
            rect = barra.xpath(".//rect")[0]
            self.assertEqual(int(rect.get("y")) + int(rect.get("height")), 100)
            self.assertGreaterEqual(int(rect.get("height")), 2)
        self.assertIn("1 aprovado", _texto(barras[-1]), "o aprovado de hoje na barra de hoje")
        for url in (AREA, AREA + "?aba=conferir", AREA + "?aba=esperando", AREA + "?aba=ligar",
                    AREA + "?aba=resolvidos"):
            pagina = arvore(self.url_open(url).text)
            self.assertFalse(pagina.xpath("//*[@style]"), url)
            self.assertFalse(pagina.xpath("//style"), url)
            self.assertFalse(pagina.xpath("//script[not(@src)][normalize-space()]"), url)
            self.assertFalse(pagina.xpath("//@*[starts-with(name(), 'on')]"), url)

    # ── as filas ───────────────────────────────────────────────────────
    def test_chips_com_a_quantidade_de_cada_filtro(self):
        Adesao = self.env["gz.clinica.adesao"].sudo()
        Consulta = self.env["gz.recepcao.consulta"]
        for aba in ("conferir", "esperando", "resolvidos"):
            lista = conteudo(self.url_open(AREA + "?aba=%s" % aba).text)
            chips = lista.xpath('.//nav[contains(@class, "gz-chips")]/a')
            self.assertTrue(chips, aba)
            for chip in chips:
                filtro = re.search(r"filtro=(\w+)", chip.get("href")).group(1)
                esperado = Adesao.search_count(Consulta._gz_dominio_aba(self.u1, aba, filtro))
                self.assertEqual(int(_texto(chip.xpath('.//span[contains(@class, "gz-qtd")]')[0])),
                                 esperado, (aba, filtro))
        self.assertEqual(
            [_texto(c).rsplit(" ", 1)[0] for c in conteudo(self.url_open(
                AREA + "?aba=conferir").text).xpath('.//nav[contains(@class, "gz-chips")]/a')],
            ["Todos", "Prontos", "Faltam fotos", "Vencidos"])

    def test_concluidos_aprovados_e_encerrados(self):
        encerrado = self.d1["documentos"].sudo()
        encerrado.write({"estado": "cancelada"})
        resolvido = self.d1["resolvido"]
        aprovados = self.url_open(AREA + "?aba=resolvidos&filtro=aprovados").text
        encerrados = self.url_open(AREA + "?aba=resolvidos&filtro=encerrados").text
        todos = self.url_open(AREA + "?aba=resolvidos").text
        self.assertIn(resolvido.name, aprovados)
        self.assertNotIn(encerrado.name, aprovados)
        self.assertIn(encerrado.name, encerrados)
        self.assertNotIn(resolvido.name, encerrados)
        for nome in (resolvido.name, encerrado.name):
            self.assertIn(nome, todos)
        linha = [no for no in conteudo(aprovados).xpath('.//div[contains(@class, "gz-linha")]')
                 if resolvido.name in _texto(no)][0]
        self.assertIn("Aprovado", _texto(linha.xpath('.//span[@class="gz-linha-sit"]')[0]))
        self.assertIn("Aprovados e encerrados nos últimos 30 dias.", _texto(conteudo(todos)))

    def test_busca_em_para_conferir_com_o_vinculo_e_a_uc_inteira(self):
        titular = self.d1["titular"]
        html = self._post(AREA + "/buscar", {"q": titular.name}).text
        tela = conteudo(html)
        self.assertTrue(tela.xpath('.//div[contains(@class, "gz-tela-conferir")]'),
                        "a busca sem aba abre em Para conferir")
        self.assertTrue(tela.xpath('.//div[@class="gz-resultados"]'))
        Consulta = self.env["gz.recepcao.consulta"]
        resultado = Consulta._gz_buscar(self.u1, titular.name)["resultados"][0]
        self.assertEqual(resultado["vinculo_id"], self.d1["vinculo"].id)
        self.assertEqual(resultado["iniciais"], "ML")
        # V3 (dono, 09/11 18:18; desfeito o O1): o cadastro em "Para conferir" com a UC inteira
        cadastro = self.d1["conferir_cadastro"]
        uc = cadastro.t_uc
        html = self._post(AREA + "/buscar", {"q": cadastro.cpf}).text
        bloco = _texto(conteudo(html).xpath('.//div[@class="gz-resultados"]')[0])
        self.assertIn("UC %s" % uc, bloco)
        self.assertNotIn("Confira na conta de luz", bloco)

    # ── item 13: número errado sai do Ligar ────────────────────────────
    def test_numero_errado_sai_do_ligar_e_volta_ao_esperando(self):
        pedido = self.d1["documentos"]
        self._atrasar(pedido, 5)
        self.assertIn(pedido.id, self._ids("ligar"))
        self.assertNotIn(pedido.id, self._ids("esperando"))
        pedido.sudo()._gz_marcar_numero_errado(self.recep1)
        self.assertTrue(pedido.sudo()._gz_numero_bloqueado())
        self.assertNotIn(pedido.id, self._ids("ligar"))
        ligar = self.url_open(AREA + "?aba=ligar").text
        self.assertNotIn(pedido.name, ligar)
        contadores = self.env["gz.recepcao.consulta"]._gz_contadores(self.u1)
        self.assertEqual(contadores["ligar"], len(self._ids("ligar")))
        if pedido.id in self._ids("esperando"):
            esperando = conteudo(self.url_open(AREA + "?aba=esperando").text)
            linha = [no for no in esperando.xpath('.//div[contains(@class, "gz-linha")]')
                     if pedido.name in _texto(no)][0]
            self.assertIn("Número errado", _texto(linha))
            self.assertFalse(linha.xpath('.//form[contains(@action, "/reenviar")]'))

    def test_vence_hoje_igual_na_linha_no_numero_e_no_item(self):
        """O "Vence hoje" é o MESMO na linha da fila, no número do topo e no "O que fazer agora"
        (a frase `_gz_quando_confere` — também para o pedido sem `prazo_em` gravado)."""
        Consulta = self.env["gz.recepcao.consulta"]
        pedido = self.d1["conferir"].sudo()
        agora = fields.Datetime.now()
        # V4 (ENG-08): o `_gz_fim_do_dia_utc` só servia a este teste — a conta fica aqui
        local = Consulta._gz_dia_local(self.u1, agora)
        fim = self.u1._gz_fuso().localize(datetime.combine(
            local.date() + timedelta(days=1), time())).astimezone(pytz.utc).replace(tzinfo=None)
        prazo = min(agora + timedelta(minutes=30), fim - timedelta(minutes=1))
        if prazo <= agora:
            self.skipTest("perto da meia-noite da unidade: não há prazo que vença hoje")
        pedido.write({"atrasada": False, "prazo_em": prazo})
        hoje = Consulta._gz_vencem_hoje(self.u1)
        self.assertIn(pedido, hoje)
        dados = Consulta._gz_dia(self.u1)
        self.assertIn("%d %s hoje" % (len(hoje), "vence" if len(hoje) == 1 else "vencem"),
                      dados["kpis"][0]["detalhe"])
        linha = Consulta._gz_linha_conferir(pedido, agora, None)
        self.assertEqual((linha["prazo_tit"], linha["prazo_tom"]), ("Vence hoje", "alerta"))
        do_dia = [i["pedido_id"] for i in Consulta._gz_o_que_fazer(self.u1) if i["ordem"] == 200]
        self.assertTrue(set(do_dia) <= set(hoje.ids))
        self.assertEqual(len(do_dia), min(3, len(hoje)), "até 3 por faixa")

# -*- coding: utf-8 -*-
"""Obra 0811 · L1b — a casca (servidor): menu em 4 grupos com os contadores das filas (D-V1), topo
(D-V2), barra de baixo (D-V3), tema e menu recolhido por cookie (CD-V2), `?v=` sempre do manifesto
(achado do T0), página neutra sem menu e sem contagem.

Vermelho contra o main de antes do L1b: não há `nav#gz-menu`, nem `/preferencias`, nem `data-tema`; o
`?v=` da ficha sai com a versão do pedido.

Rodar: --test-tags /gz_portal_recepcao:TestVCasca
"""
from unittest.mock import patch

from odoo.modules.module import get_manifest
from odoo.tests import HttpCase, tagged

from .comum import AREA, CenarioRecepcao, arvore

DESTINOS = [AREA, AREA + "?aba=conferir", AREA + "?aba=esperando", AREA + "?aba=ligar", AREA + "?aba=resolvidos",
            AREA + "/contrato/novo", AREA + "/dependentes", AREA + "/alterar", AREA + "/relatorio", AREA + "/auditoria"]


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVCasca(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls._montar_recepcao()

    def setUp(self):
        super().setUp()
        self.recep1 = self.recep[self.u1.id]
        self._entrar(self.recep1)

    def _menu(self, caminho):
        pagina = arvore(self._get(caminho).text)
        return pagina, pagina.xpath('//nav[@id="gz-menu"]')

    # ── D-V1: o menu ──────────────────────────────────────────────────
    def test_menu_dez_destinos_em_quatro_grupos_sem_js(self):
        pagina, menu = self._menu(AREA + "?aba=esperando")
        self.assertEqual(len(menu), 1)
        self.assertIn("gz-abas", menu[0].get("class"))
        self.assertEqual([p.text_content() for p in menu[0].xpath('.//p[@class="gz-menu-grupo"]')],
                         ["Hoje", "Filas", "Contratos", "Relatórios"])
        links = menu[0].xpath('.//a[contains(concat(" ", @class, " "), " gz-aba ")]')
        self.assertEqual([a.get("href") for a in links], DESTINOS)
        self.assertEqual([a.get("href") for a in links if a.get("aria-current") == "page"],
                         [AREA + "?aba=esperando"])
        self.assertIn("Concluídos", menu[0].text_content())
        self.assertNotIn("Resolvidos", menu[0].text_content())
        # os formulários da casca ficam fora do conteúdo (os ajudantes dos testes procuram lá)
        self.assertFalse(pagina.xpath('//main[@id="gz-conteudo"]//form[@action="%s/preferencias"]' % AREA))
        # a barra de baixo: Início, Conferir, Esperando, Ligar e "Mais" (abre o menu pelo #gz-menu)
        baixo = pagina.xpath('//nav[contains(@class, "gz-baixo")]//a')
        self.assertEqual([" ".join(a.text_content().split()).split(" ")[0] for a in baixo],
                         ["Início", "Conferir", "Esperando", "Ligar", "Mais"])
        self.assertEqual(baixo[-1].get("href"), "#gz-menu")
        self.assertEqual(pagina.xpath('//*[@data-gz-abre-menu]/@href'), ["#gz-menu", "#gz-menu"])

    def test_cada_destino_do_menu_responde(self):
        """Revisão do L1b: nenhum item do menu leva à página neutra."""
        _pagina, menu = self._menu(AREA)
        for endereco in menu[0].xpath('.//a[contains(concat(" ", @class, " "), " gz-aba ")]/@href'):
            with self.subTest(destino=endereco):
                self.assertEqual(self._get(endereco.split("#")[0]).status_code, 200)

    def test_tela_ativa_por_endereco(self):
        pedido = self.dados[self.u1.id]["conferir_cadastro"]
        for caminho, ativo in ((AREA, AREA), (AREA + "/pedido/%d" % pedido.id, AREA + "?aba=conferir"),
                               (AREA + "/relatorio", AREA + "/relatorio"), (AREA + "/alterar", AREA + "/alterar"),
                               (AREA + "/cancelamento", AREA + "/alterar"),
                               (AREA + "/contrato/novo", AREA + "/contrato/novo")):
            with self.subTest(caminho=caminho):
                _pagina, menu = self._menu(caminho)
                self.assertEqual(menu[0].xpath('.//a[@aria-current="page"]/@href'), [ativo])

    def test_contadores_iguais_aos_das_filas_e_so_quando_ha(self):
        contadores = self.env["gz.recepcao.consulta"]._gz_contadores(self.u1)
        pedido = self.dados[self.u1.id]["conferir_cadastro"]
        _pagina, menu = self._menu(AREA + "/pedido/%d" % pedido.id)
        for aba in ("conferir", "esperando", "ligar"):
            qtd = menu[0].xpath('.//a[@href="%s?aba=%s"]//span[contains(@class, "gz-qtd")]' % (AREA, aba))
            self.assertEqual([q.text_content() for q in qtd], [str(contadores[aba])] if contadores[aba] else [])
        self.assertFalse(menu[0].xpath('.//a[@href="%s?aba=resolvidos"]//span[contains(@class, "gz-qtd")]' % AREA))
        Consulta = type(self.env["gz.recepcao.consulta"])
        with patch.object(Consulta, "_gz_contadores", return_value={"conferir": 0, "esperando": 3, "ligar": 0,
                                                                     "resolvidos": 9}):
            _pagina, menu = self._menu(AREA + "/pedido/%d" % pedido.id)
        qtds = menu[0].xpath('.//span[contains(@class, "gz-qtd")]')
        self.assertEqual([q.text_content() for q in qtds], ["3"], "contador só onde há trabalho")

    def test_uma_conta_por_pagina_e_nenhuma_na_neutra_e_na_gaveta(self):
        pedido = self.dados[self.u1.id]["conferir_cadastro"]
        Consulta = type(self.env["gz.recepcao.consulta"])
        original = Consulta._gz_contadores
        for caminho, vezes in ((AREA + "/pedido/%d" % pedido.id, 1), (AREA + "/pedido/999999999", 0),
                               (AREA + "/pedido/%d/historico?fragmento=1" % pedido.id, 0)):
            with self.subTest(caminho=caminho), patch.object(Consulta, "_gz_contadores", autospec=True,
                                                             side_effect=original) as conta:
                self._get(caminho)
                self.assertEqual(conta.call_count, vezes)

    # ── D-V2: o topo ──────────────────────────────────────────────────
    def test_topo_busca_unidade_sessao_avatar(self):
        pagina = arvore(self._get(AREA + "?aba=esperando").text)
        topo = pagina.xpath('//header[contains(@class, "gz-topo")]')[0]
        busca = topo.xpath('.//form[@action="%s/buscar"]' % AREA)[0]
        self.assertEqual(busca.xpath('.//input[@name="q"]/@id'), ["gz-q"])
        self.assertEqual(busca.xpath('.//input[@name="aba"]/@value'), ["esperando"])
        self.assertEqual(topo.xpath('.//*[contains(@class, "gz-unidade-fixa")]')[0].text_content().strip(),
                         self.u1._gz_adesao_nome_unidade())
        self.assertTrue(topo.xpath('.//b[contains(@class, "gz-relogio")][@data-segundos]'))
        self.assertTrue(topo.xpath('.//span[contains(@class, "gz-avatar")]')[0].text_content().strip())
        # com duas unidades: a escolha no topo, POST na rota de sempre
        self._entrar(self.recep_12)
        self._escolher(self.u2)
        pagina = arvore(self._get(AREA).text)
        escolha = pagina.xpath('//header//form[@action="%s/unidade"]//select[@name="unidade"]' % AREA)[0]
        self.assertEqual(sorted(int(v) for v in escolha.xpath("./option/@value")), sorted((self.u1 | self.u2).ids))
        self.assertEqual(escolha.xpath("./option[@selected]/@value"), [str(self.u2.id)])
        self.assertEqual(pagina.xpath("//body/@data-gz-unidade"), [str(self.u2.id)])

    def test_sem_unidade_e_escolha_sem_menu(self):
        self._entrar(self.recep_12)
        pagina = arvore(self._get(AREA + "/unidade").text)
        self.assertFalse(pagina.xpath('//nav[@id="gz-menu"]'))
        self.assertTrue(pagina.xpath('//form[contains(@class, "gz-sair-form")]'))

    # ── CD-V2: tema e menu por cookie ─────────────────────────────────
    def test_preferencias_gravam_o_cookie_e_a_pagina_seguinte_obedece(self):
        token = self._csrf(self._get(AREA).text)
        resposta = self.url_open(AREA + "/preferencias", data={"csrf_token": token, "tema": "escuro",
                                                               "volta": AREA + "?aba=ligar"}, allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        self.assertTrue(resposta.headers["Location"].endswith(AREA + "?aba=ligar"))
        cookie = resposta.headers.get("Set-Cookie", "")
        for parte in ("gz_rc_tema=escuro", "Path=/recepcao/contratos", "HttpOnly", "SameSite=Lax", "Max-Age=31536000"):
            self.assertIn(parte, cookie)
        pagina = arvore(self._get(AREA).text)
        self.assertEqual(pagina.xpath("/html/@data-tema"), ["escuro"])
        self.assertEqual(pagina.xpath('//meta[@name="color-scheme"]/@content'), ["dark"])
        neutra = arvore(self._get(AREA + "/pedido/999999999").text)
        self.assertEqual(neutra.xpath("/html/@data-tema"), ["escuro"])
        self.url_open(AREA + "/preferencias", data={"csrf_token": token, "menu": "recolhido", "fragmento": "1"})
        self.assertEqual(arvore(self._get(AREA).text).xpath("//body/@data-menu"), ["recolhido"])

    def test_preferencias_recusam_valor_e_volta_de_fora(self):
        token = self._csrf(self._get(AREA).text)
        resposta = self.url_open(AREA + "/preferencias", data={"csrf_token": token, "tema": "roxo",
                                                               "fragmento": "1"}, allow_redirects=False)
        self.assertEqual(resposta.status_code, 400)
        self.assertNotIn("gz_rc_tema", resposta.headers.get("Set-Cookie", ""))
        for volta in ("https://mal.example/x", "//mal.example", "/web/login", AREA + "//x", "/recepcao/contratosX"):
            with self.subTest(volta=volta):
                resposta = self.url_open(AREA + "/preferencias", data={"csrf_token": token, "tema": "claro",
                                                                       "volta": volta}, allow_redirects=False)
                self.assertEqual(resposta.status_code, 303)
                self.assertTrue(resposta.headers["Location"].endswith(AREA), resposta.headers["Location"])
        self.assertEqual(self._get(AREA + "/preferencias").status_code, 405)
        sem_token = self.url_open(AREA + "/preferencias", data={"tema": "escuro"}, allow_redirects=False)
        self.assertEqual(sem_token.status_code, 400)

    # ── achado do T0: o ?v= é do manifesto também nas telas de ato ─────
    def test_versao_dos_estaticos_na_ficha(self):
        versao = get_manifest("gz_portal_recepcao")["version"]
        pedido = self.dados[self.u1.id]["conferir_cadastro"]
        pagina = arvore(self._get(AREA + "/pedido/%d" % pedido.id).text)
        enderecos = pagina.xpath('//link[@rel="stylesheet"]/@href | //script/@src')
        do_modulo = [e for e in enderecos if e.startswith("/gz_portal_recepcao/static/")]
        self.assertTrue(do_modulo)
        for endereco in do_modulo:
            self.assertTrue(endereco.endswith("?v=%s" % versao), endereco)

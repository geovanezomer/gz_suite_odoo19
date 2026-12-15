# -*- coding: utf-8 -*-
"""Lote V3 (pacote 0811c) — fidelidade ao mockup aprovado, pelo servidor.

* Esperando → andamento (mockup "espera"): sem o visualizador de fotos e sem a dica do checklist; os
  "Upload da …" (FR12) num cartão próprio; "O que fazer" na ordem do mockup; "Histórico e notas"
  à direita do título.
* Ficha de conferência: os botões no cabeçalho, a dica recolhida num "?" (<details> fechado) e as
  duas colunas logo depois da faixa do prazo.
* Fila "Para conferir": cada aviso vira um SELO curto na coluna Situação, com o texto inteiro no
  `title` e para o leitor de tela (nada de linha de aviso embaixo).
* As dicas de todas as telas: <details class="gz-ajuda"> fechado, dentro do cabeçalho.

Vermelhos contra o 0811b (9bc29f6): a ficha do Esperando desenhava `<section class="gz-fotos">` com o
visor e a dica; a dica era uma caixa aberta; a fila mostrava o aviso inteiro numa linha extra."""
from odoo.tests import HttpCase, tagged

from ..models.dia import aviso_curto
from .comum import AREA, arvore
from .test_v_ficha import _Ficha

DICA_CONFERENCIA = "clique em cada item do checklist"


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestV3Fidelidade(_Ficha, HttpCase):

    def test_aviso_curto(self):
        self.assertEqual(aviso_curto("Nome diferente do cadastro: O nome digitado é X"),
                         "Nome diferente do cadastro")
        self.assertEqual(aviso_curto("Já é titular ativo em outro convênio (Coop A, Coop B)"),
                         "Já é titular ativo em outro convênio")
        self.assertEqual(aviso_curto("O titular recusou o termo"), "O titular recusou o termo")
        curto = aviso_curto("A UC informada já é usada por outro titular deste convênio")
        self.assertTrue(curto.endswith("…") and len(curto) <= 41, curto)

    def test_esperando_sem_visor_e_sem_dica(self):
        self.cad.sudo().termo_alerta = "recusado"
        html = self._pagina(self.cad)
        pagina = arvore(html)
        self.assertTrue(pagina.xpath('//*[contains(@class, "gz-ficha-espera")]'))
        self.assertFalse(pagina.xpath('//section[@class="gz-fotos"]'), "o visor das fotos no andamento")
        self.assertFalse(pagina.xpath('//*[contains(@class, "gz-visor")]'))
        self.assertFalse(pagina.xpath('//details[@data-gz-ajuda]'), "a dica do checklist no andamento")
        self.assertNotIn(DICA_CONFERENCIA, html)
        # os uploads (FR12) continuam, num cartão sem o visor
        envio = pagina.xpath('//section[@data-gz-envio-fotos]')
        self.assertTrue(envio and envio[0].xpath('.//*[@data-gz-substituir]'))
        self.assertEqual(len(pagina.xpath('//form[contains(@action, "/substituir")]')), 3)
        # o cabeçalho: "Histórico e notas" à direita do título, com a contagem
        cab = pagina.xpath('//div[contains(@class, "gz-cab-ficha")]')[0]
        self.assertTrue(cab.xpath('./div[contains(@class, "gz-cab-acoes")]//a[@data-gz-gaveta]'))
        # "O que fazer": a ordem do mockup, com o que existe para este pedido
        fazer = pagina.xpath('//section[contains(@class, "gz-fazer")]')[0]
        texto = " ".join(fazer.text_content().split())
        ordem = [t for t in ("Reenviar o link", "Conversar no WhatsApp", "Editar o contrato",
                             "Titular está aqui: imprimir", "Anexar termo assinado em papel",
                             "Algo não confere", "Registrar desistência") if t in texto]
        self.assertIn("Conversar no WhatsApp", ordem)
        self.assertIn("Registrar desistência", ordem)
        self.assertEqual([texto.index(t) for t in ordem], sorted(texto.index(t) for t in ordem))
        # coluna da esquerda (andamento) antes da direita; V5 (dono, 10/11): à direita os dados do
        # associado ACIMA do "O que fazer"
        grade = pagina.xpath('//div[contains(@class, "gz-espera-grade")]')[0]
        self.assertIn("gz-espera-col", grade[0].get("class"))
        self.assertIn("gz-espera-lado", grade[1].get("class"))
        self.assertEqual([("gz-ficha-dados" in c.get("class"), "gz-fazer" in c.get("class"))
                          for c in grade[1]], [(True, False), (False, True)])

    def test_conferencia_com_o_visor_e_a_dica_recolhida(self):
        html = self._pagina(self.cad)
        pagina = arvore(html)
        self.assertTrue(pagina.xpath('//section[@class="gz-fotos"]'))
        ajuda = pagina.xpath('//div[contains(@class, "gz-cab")]/details[@data-gz-ajuda]')
        self.assertEqual(len(ajuda), 1, "a dica é o ? do cabeçalho")
        self.assertIsNone(ajuda[0].get("open"), "fechada por padrão")
        self.assertIn(DICA_CONFERENCIA, ajuda[0].text_content())
        self.assertTrue(ajuda[0].xpath('./summary'))
        # nenhuma caixa de dica aberta fora do "?"
        self.assertFalse([d for d in pagina.xpath('//div[contains(@class, "gz-dica")]')
                          if not d.xpath('ancestor::details')])
        # os botões no cabeçalho, as fotos logo depois da faixa do prazo
        cab = pagina.xpath('//div[contains(@class, "gz-cab-ficha")]')[0]
        self.assertTrue(cab.xpath('.//form[contains(@action, "/whatsapp")]'))
        self.assertLess(html.index("data-gz-prazo"), html.index('class="gz-conf'))

    def test_fila_com_o_aviso_em_selo(self):
        self.cad.sudo().t_sem_email_motivo = "Não tem e-mail."
        lista = arvore(self.url_open(AREA + "?aba=conferir").text)
        linha = [a for a in lista.xpath('//a[@class="gz-linha"]')
                 if a.get("href").endswith("/pedido/%d" % self.cad.id)][0]
        self.assertFalse(linha.xpath('.//*[contains(@class, "gz-linha-extra")]'))
        selos = linha.xpath('.//*[contains(@class, "gz-linha-sit")]//*[@data-gz-aviso]')
        selo = [s for s in selos if "Sem e-mail" in s.get("title", "")]
        self.assertTrue(selo, "o aviso não virou selo")
        self.assertEqual(selo[0].get("title"), "Sem e-mail: Não tem e-mail")
        self.assertIn("Atenção: Sem e-mail: Não tem e-mail",
                      selo[0].xpath('.//span[@class="gz-pular-leitor"]')[0].text_content())
        # o texto inteiro continua na ficha
        self.assertIn("Sem e-mail: Não tem e-mail", self._pagina(self.cad))

    def test_dicas_das_telas_recolhidas(self):
        for rota in ("", "?aba=conferir", "?aba=esperando", "?aba=ligar", "?aba=resolvidos",
                     "/contrato/novo", "/relatorio", "/auditoria"):
            pagina = arvore(self.url_open(AREA + rota).text)
            ajuda = pagina.xpath('//div[contains(@class, "gz-cab")]/details[@data-gz-ajuda]')
            self.assertEqual(len(ajuda), 1, "sem o ? em %s" % (rota or "Meu dia"))
            self.assertIsNone(ajuda[0].get("open"))
            soltas = [d for d in pagina.xpath('//div[contains(@class, "gz-dica")]')
                      if not d.xpath('ancestor::details')]
            self.assertFalse(soltas, "dica aberta em %s" % (rota or "Meu dia"))

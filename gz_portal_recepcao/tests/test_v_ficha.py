# -*- coding: utf-8 -*-
"""Obra 0811, L3 — a ficha no visual novo (servidor): conferência e andamento, e o "Algo não confere…".

* a conferência mostra a UC digitada inteira (V3, dono 09/11 18:18: desfeito o O1);
* a contagem e a barra do checklist SEM JS ("Faltam 6 de 6", `<progress max=6 value=0>`), e a volta de
  um erro do Aprovar já conta o que veio marcado;
* o erro logo abaixo do título, antes das fotos (UI-12); nenhum `style=` nas telas do L3 (CSP);
* o prazo da equipe na conferência (vencido / vence hoje / conferir {quando});
* o andamento do "Esperando": "Esperando há …", a linha do tempo só com o que existe (sem envio, sem
  "Mensagem enviada"; com envio, aparece), "Registrar desistência" com o pedido, o papel só no pedido de
  papel, o `reenviar_bloqueio` de outro lote desliga o Reenviar (`_gz_ficha_extra` com `super()`);
* o "Algo não confere…" (página e diálogo da ficha): as 5 saídas, 3 em destaque antes de "Outros casos";
* o "Voltar" da ficha: "Para conferir" (`?aba=conferir`) — mockup 402/531, UIX §4.3.

Vermelhos contra o main sem o L3: não há `extra`, `progress`, contagem, prazo, linha do tempo, diálogo
nem o voltar novo; a página "algo" tem outra ordem e nenhuma "Outros casos"."""
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import HttpCase, tagged

from ..controllers.ficha_v import contagem_checklist
from ..models.consultas import CHECKLIST, CHECKLIST_INCLUSAO
from ..models.ganchos_visual import GzRecepcaoConsultaGanchosVisual
from .comum import AREA, CenarioRecepcao, arvore

SAIDAS = ["foto_nova", "devolver", "corrigir", "nao_aprovar", "nao_fui_eu"]


class _Ficha(CenarioRecepcao):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls._montar_recepcao()
        for empresa in cls.unidades:
            empresa.write({"gz_adesao_janela_inicio": 0.0, "gz_adesao_janela_fim": 24.0})
            empresa._gz_adesao_mensagens_garantir()

    def setUp(self):
        super().setUp()
        for dados in self.dados.values():
            for chave in ("conferir", "conferir_cadastro", "reassinatura"):
                dados[chave].sudo().primeiro_envio_em = dados[chave].enviada_em
            cadastro = dados["conferir_cadastro"].sudo()
            cadastro.titular_id.name = cadastro.t_nome
        self.recep1 = self.recep[self.u1.id]
        self.d1 = self.dados[self.u1.id]
        self.cad = self.d1["conferir_cadastro"]
        self.inc = self.d1["conferir"]
        # o "Esperando o associado" (o termo recusado espera o termo novo; o assinado sem fotos já
        # está no "Para conferir", FR15)
        self.docs = self.d1["reassinatura"]
        self._entrar(self.recep1)

    def _pagina(self, pedido, resto=""):
        resposta = self.url_open(AREA + "/pedido/%d%s" % (pedido.id, resto))
        self.assertEqual(resposta.status_code, 200, resposta.text[:300])
        return resposta.text

    @staticmethod
    def _texto(html):
        return " ".join(arvore(html).text_content().split())


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVFichaConferencia(_Ficha, HttpCase):

    def test_contagem_pura(self):
        # V4 (dono, 09/11 após 20:15): o item 4 é a UC redigitada (conta com 4 números)
        ficha = {"checklist": [{"n": n, "uc": n == 4} for n in range(1, 7)]}
        self.assertEqual(contagem_checklist(ficha, {}), (6, 0, "Faltam 6 de 6"))
        meio = {"c1": "sim", "c2": "nao", "c3": "sim", "uc4": "12a4"}
        self.assertEqual(contagem_checklist(ficha, meio), (6, 2, "Faltam 4 de 6"))
        quase = {"c1": "sim", "c2": "sim", "c3": "sim", "c5": "sim", "uc4": "0000"}
        self.assertEqual(contagem_checklist(ficha, quase), (6, 5, "Falta 1 de 6"))
        self.assertEqual(contagem_checklist(ficha, dict(quase, c6="sim")), (6, 6, "Tudo conferido"))

    def test_uc_digitada_inteira_na_ficha(self):
        # V3 (dono, 09/11 18:18): desfeito o O1 — a UC digitada aparece inteira (o mockup: "UC
        # DIGITADA 3029 4471 58"); a atendente compara com a foto da conta de luz
        self.cad.sudo().t_uc = "3029-449973"
        html = self._pagina(self.cad)
        self.assertNotIn("data-gz-uc-fim", html)
        uc = arvore(html).xpath('//*[@data-gz-hl="uc"]')
        self.assertTrue(uc, "sem o dado UC destacável")
        self.assertEqual(uc[0].text_content().strip(), "3029-449973")
        self.assertNotIn("Confira na conta de luz", html)
        # V4 (dono, 09/11 após 20:15): E a atendente redigita os 4 últimos números da conta
        self.assertIn('name="uc4"', html)

    def test_contagem_e_barra_sem_js(self):
        pagina = arvore(self._pagina(self.cad))
        barra = pagina.xpath('//form[@id="gz-conf-form"]//progress[contains(@class, "gz-prog")]')
        self.assertEqual(len(barra), 1)
        self.assertEqual((barra[0].get("max"), barra[0].get("value")), (str(len(CHECKLIST)), "0"))
        contagem = pagina.xpath('//*[@data-gz-contagem]')
        self.assertEqual(contagem[0].text_content().strip(), "Faltam 6 de 6")
        self.assertEqual(contagem[0].get("aria-live"), "polite")
        self.assertFalse(pagina.xpath('//form[@id="gz-conf-form"]//input[@checked]'),
                         "nada vem marcado")
        # a inclusão: um item, sem a coluna das fotos
        inclusao = self._pagina(self.inc)
        barra = arvore(inclusao).xpath('//progress[contains(@class, "gz-prog")]')
        self.assertEqual(barra[0].get("max"), str(len(CHECKLIST_INCLUSAO)))
        self.assertNotIn('class="gz-fotos"', inclusao)
        self.assertIn("gz-conf-sem-fotos", inclusao)

    def test_volta_do_erro_ja_conta(self):
        pagina = AREA + "/pedido/%d" % self.cad.id
        resposta = self._ato(pagina + "/aprovar", {"c1": "sim", "c2": "sim", "c3": "sim",
                                                    "uc4": "12"}, pagina)
        html = resposta.text
        self.assertTrue(self._erros(html), "o Aprovar incompleto não recusou")
        arv = arvore(html)
        barra = arv.xpath('//progress[contains(@class, "gz-prog")]')[0]
        self.assertEqual(barra.get("value"), "3")
        self.assertEqual(arv.xpath('//*[@data-gz-contagem]')[0].text_content().strip(),
                         "Faltam 3 de 6")
        # UI-12: o erro logo abaixo do título, antes das fotos e do checklist
        self.assertLess(html.index('class="gz-erro"'), html.index('class="gz-conf'))
        self.assertLess(html.index("<h1"), html.index('class="gz-erro"'))

    def test_prazo_da_equipe(self):
        agora = fields.Datetime.now()
        self.cad.sudo().write({"prazo_em": agora - timedelta(hours=1), "atrasada": False})
        aviso = arvore(self._pagina(self.cad)).xpath('//*[@data-gz-prazo]')
        self.assertTrue(aviso and "gz-aviso-perigo" in aviso[0].get("class"))
        self.assertIn("Prazo vencido.", aviso[0].text_content())
        self.cad.sudo().write({"prazo_em": agora + timedelta(days=3)})
        aviso = arvore(self._pagina(self.cad)).xpath('//*[@data-gz-prazo]')
        self.assertIn("gz-aviso-info", aviso[0].get("class"))
        self.assertIn("Conferir até", aviso[0].text_content())
        # o andamento não tem prazo da equipe
        self.assertFalse(arvore(self._pagina(self.docs)).xpath('//*[@data-gz-prazo]'))

    def test_voltar_para_conferir(self):
        voltar = arvore(self._pagina(self.cad)).xpath('//a[contains(@class, "gz-voltar")]')
        self.assertTrue(voltar)
        self.assertTrue(voltar[0].get("href").endswith("?aba=conferir"))
        self.assertIn("Para conferir", voltar[0].text_content())

    def test_algo_nao_confere(self):
        html = self._pagina(self.cad, "/algo")
        destinos = [a.get("href").rsplit("/", 1)[-1]
                    for a in arvore(html).xpath('//a[contains(@class, "gz-opt")]')]
        self.assertEqual(destinos, SAIDAS)
        self.assertLess(html.index("/corrigir"), html.index("Outros casos"))
        self.assertLess(html.index("Outros casos"), html.index("/nao_aprovar"))
        for frase in ("Uma foto está ruim ou cortada", "o associado está aqui",
                      "o associado não está aqui", "O pedido não pode ser aprovado",
                      "O associado diz que não fez este pedido"):
            self.assertIn(frase, html)
        # a ficha tem o mesmo, num <dialog> que o botão abre (sem JS, o link vai para a página)
        ficha = arvore(self._pagina(self.cad))
        dialogo = ficha.xpath('//dialog[@id="gz-dlg-algo"]')
        self.assertTrue(dialogo)
        self.assertEqual([a.get("href").rsplit("/", 1)[-1]
                          for a in dialogo[0].xpath('.//a[contains(@class, "gz-opt")]')], SAIDAS)
        self.assertTrue(ficha.xpath('//*[@data-gz-abrir-algo]'))

    def test_sem_style_nas_telas(self):
        for pedido, resto in ((self.cad, ""), (self.inc, ""), (self.docs, ""), (self.cad, "/algo"),
                              (self.cad, "/foto_nova"), (self.cad, "/nao_aprovar"),
                              (self.cad, "/nao_fui_eu")):
            html = self._pagina(pedido, resto)
            self.assertFalse(arvore(html).xpath('//*[@id="gz-conteudo"]//*[@style]'),
                             "style= em %s%s" % (pedido.id, resto))
            self.assertNotIn("<style", html.split('id="gz-conteudo"', 1)[-1])


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestVFichaAndamento(_Ficha, HttpCase):

    def test_andamento_do_esperando(self):
        html = self._pagina(self.docs)
        pagina = arvore(html)
        self.assertTrue(pagina.xpath('//*[contains(@class, "gz-ficha-andamento")]'))
        self.assertFalse(pagina.xpath('//form[@id="gz-conf-form"]'), "andamento sem checklist")
        espera = pagina.xpath('//*[@data-gz-espera]')
        self.assertTrue(espera)
        self.assertIn("Esperando há", espera[0].text_content())
        texto = self._texto(html)
        self.assertIn("Andamento", texto)
        self.assertIn("Pedido criado", texto)
        self.assertNotIn("Mensagem enviada", texto)
        desistencia = pagina.xpath('//a[contains(@href, "/cancelamento?pedido=%d")]' % self.docs.id)
        self.assertTrue(desistencia and "Registrar desistência" in desistencia[0].text_content())
        self.assertNotIn("/termo-papel", html, "papel só no pedido de papel")
        voltar = pagina.xpath('//a[contains(@class, "gz-voltar")]')[0]
        self.assertTrue(voltar.get("href").endswith("?aba=esperando"))

    def test_linha_do_tempo_so_com_o_que_existe(self):
        self.env["gz.clinica.adesao.envio"].sudo().create({
            "adesao_id": self.docs.id, "company_id": self.u1.id, "momento": "termo_copia",
            "chave": "termo_copia:l3:%s" % self.docs.id, "destinatario": "solicitante",
            "estado": "enviado", "enviado_em": fields.Datetime.now()})
        texto = self._texto(self._pagina(self.docs))
        self.assertIn("Mensagem enviada:", texto)
        tempo = arvore(self._pagina(self.docs)).xpath('//ol[contains(@class, "gz-tempo")]/li')
        self.assertLessEqual(len(tempo), 11)

    def test_papel_e_bloqueio_de_outro_lote(self):
        Adesao = type(self.env["gz.clinica.adesao"])
        with patch.object(Adesao, "_gz_rc_aguarda_papel", lambda registro: True):
            html = self._pagina(self.docs)
        self.assertIn("/recepcao/contratos/contrato/%d/termo-papel" % self.docs.id, html)
        bloqueio = "Número marcado como errado: atualize o contato para reenviar."
        original = GzRecepcaoConsultaGanchosVisual._gz_ficha_extra

        def com_bloqueio(registro, pedido):
            return dict(original(registro, pedido), reenviar_bloqueio=bloqueio)

        with patch.object(GzRecepcaoConsultaGanchosVisual, "_gz_ficha_extra", com_bloqueio):
            html = self._pagina(self.docs)
        self.assertIn(bloqueio, html)
        reenviar = arvore(html).xpath('//form[contains(@action, "/reenviar")]//button')
        self.assertTrue(reenviar and reenviar[0].get("disabled"), "o Reenviar não desligou")

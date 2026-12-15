# -*- coding: utf-8 -*-
"""Lote V4-AREA2 (pacote 0811c) — as telas que o conselho V3 apontou e o dono aprovou (09/11 19:04/19:07).

* PRD-2: Contrato novo (e Editar) sem sexo escolhido de antemão — "Selecione" vazio e obrigatório;
  o servidor recusa o vazio.
* PRD-4: a unidade com um convênio só já vem com ele escolhido (o select continua).
* UX-5 (Q3): com a busca ativa, só o resultado — sem a fila embaixo — e "Voltar para a fila".
* PRD-5: "Atendeu e fechamos" e "Não atendeu, tento amanhã" no cartão da fila Ligar, com o MESMO POST.
* UX-3: o selo curto das fotos na fila ("Faltam 2 fotos") e, no Meu dia, os pedidos sem foto numa
  linha só.
* UX-7: o motivo do "Número errado" escrito na linha do Esperando (não só no `title`).
* UX-8: o relatório com o rótulo de cada célula (`data-rotulo`), para virar cartões no celular.

Vermelhos contra `int_0811c` (c723ba1): o sexo vinha "Feminino"; o convênio vinha vazio; a fila
inteira aparecia embaixo da busca; o cartão do Ligar só tinha o "Ligar"; o selo dizia a lista inteira
das fotos e o Meu dia repetia um item por pedido; o motivo do número errado só no `title`; as células
do relatório sem rótulo."""
import re
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO, _M2

from ..models.dia import fotos_curto
from . import test_r2_contrato_dependentes as r2
from .comum import AREA, conteudo
from .test_0811_relatorios import REL, CenarioRelatorios
from .test_fr8 import _FR8

#: (o módulo, não a classe: a classe importada aqui rodaria de novo os testes dela)
NOVO = r2.NOVO


def _texto(no):
    return re.sub(r"\s+", " ", no.text_content()).strip()


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestV4ContratoNovo(_M2, HttpCase):
    """O cenário do Contrato de Dependentes (`test_r2_contrato_dependentes`): a mesma recepcionista e
    os mesmos utilitários (sem herdar a classe, que rodaria os testes dela de novo)."""

    _como_recepcionista = r2.TestR2ContratoDependentes._como_recepcionista
    _dados = r2.TestR2ContratoDependentes._dados
    _enviar = r2.TestR2ContratoDependentes._enviar
    _pedido = r2.TestR2ContratoDependentes._pedido

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        self.unidade.write({"gz_rc_ligada": True, "gz_adesao_nome_unidade": "Convsul Teste"})
        self.recep = new_test_user(
            self.env, login="rc_contrato_v4", name="Rosana Contrato V4",
            groups="base.group_portal,gz_portal_recepcao.group_recepcao_contratos",
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        self._como_recepcionista()

    def _form(self):
        return conteudo(self.url_open(NOVO).text).xpath('.//form[@id="gz-contrato"]')[0]

    def test_sexo_sem_padrao_e_obrigatorio(self):
        sexo = self._form().xpath('.//select[@name="sexo"]')[0]
        self.assertEqual(sexo.get("required"), "required")
        opcoes = sexo.xpath("./option")
        self.assertEqual((opcoes[0].get("value"), _texto(opcoes[0])), ("", "Selecione"))
        self.assertEqual([o.get("value") for o in opcoes if o.get("selected")], [""],
                         "nada escolhido de antemão")
        # o servidor recusa o vazio, e nada fica pela metade
        resposta = self._enviar(self._dados(sexo=""))
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Informe o sexo.", resposta.text)
        self.assertFalse(self._pedido(), "nada criado sem o sexo")

    def test_convenio_unico_ja_vem_escolhido(self):
        convenios = self.env["gz.recepcao.contrato"]._gz_convenios(self.unidade)
        self.assertEqual(convenios, self.coop)
        select = self._form().xpath('.//select[@name="convenio"]')[0]
        self.assertEqual([o.get("value") for o in select.xpath("./option") if o.get("selected")],
                         [str(self.coop.id)])
        # com dois convênios, a escolha volta a ser da recepção
        self.env["res.partner"].create({
            "name": "Cooperativa Dois", "is_company": True, "is_convenio": True,
            "gz_adesao_ativo": True, "gz_adesao_cidade_id": self.coop.gz_adesao_cidade_id.id,
            "gz_adesao_nome": "Coop Dois", "gz_adesao_slug": "coop-dois-v4",
            "convenio_company_id": self.unidade.id})
        select = self._form().xpath('.//select[@name="convenio"]')[0]
        self.assertFalse([o for o in select.xpath("./option") if o.get("selected")])


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestV4Filas(_FR8, HttpCase):

    # ── UX-5: a busca esconde a fila ───────────────────────────────────
    def test_busca_ativa_mostra_so_o_resultado(self):
        for texto in (self.d1["titular"].name, "Zzyzxqw Inexistente"):
            with self.subTest(busca=texto):
                tela = conteudo(self._post(AREA + "/buscar", {"q": texto}).text)
                self.assertTrue(tela.xpath('.//div[@class="gz-resultados"]'))
                self.assertFalse(tela.xpath('.//div[contains(@class, "gz-lista")]'), "a fila embaixo")
                self.assertFalse(tela.xpath('.//nav[contains(@class, "gz-chips")]'))
                self.assertNotIn("Para conferir", " ".join(
                    _texto(t) for t in tela.xpath('.//*[contains(@class, "gz-tit")]')))
                voltar = tela.xpath('.//a[@data-gz-voltar-fila]')
                self.assertEqual([a.get("href") for a in voltar], [AREA + "?aba=conferir"])
        # sem busca, a fila de sempre
        fila = conteudo(self.url_open(AREA + "?aba=conferir").text)
        self.assertTrue(fila.xpath('.//div[contains(@class, "gz-lista")]'))
        self.assertFalse(fila.xpath('.//a[@data-gz-voltar-fila]'))

    # ── PRD-5: os resultados mais comuns no cartão do Ligar ────────────
    def _cartao(self, pedido):
        html = self.url_open(AREA + "?aba=ligar").text
        cartoes = [c for c in conteudo(html).xpath('.//section[contains(@class, "gz-ligar-cartao")]')
                   if c.xpath('.//form[@action="%s/pedido/%d/telefone"]' % (AREA, pedido.id))]
        self.assertEqual(len(cartoes), 1)
        return cartoes[0]

    def test_ligar_atendeu_e_nao_atendeu_no_cartao(self):
        pedido = self.d1["ligar"]
        cartao = self._cartao(pedido)
        forms = cartao.xpath('.//form[@action="%s/pedido/%d/ligacao"]' % (AREA, pedido.id))
        self.assertEqual([f.xpath('./input[@name="resultado"]/@value')[0] for f in forms],
                         ["fechou", "nao_atendeu"])
        self.assertIn("Não atendeu, tento amanhã", _texto(cartao))
        nao = forms[1]
        for campo in ("csrf_token", "ato"):
            self.assertTrue(nao.xpath('./input[@name="%s"]/@value' % campo), campo)
        # o MESMO POST da tela Ligar: sai de "Ligar" até amanhã
        with mute_logger(*SILENCIO):
            resposta = self.url_open(AREA + "/pedido/%d/ligacao" % pedido.id, data={
                "csrf_token": nao.xpath('./input[@name="csrf_token"]/@value')[0],
                "ato": nao.xpath('./input[@name="ato"]/@value')[0], "resultado": "nao_atendeu"},
                allow_redirects=False)
        self.assertIn("aviso=ligacao_amanha", resposta.headers.get("Location", ""))
        pedido.invalidate_recordset()
        self.assertEqual(pedido.gz_rc_ligar_depois, self.u1._gz_hoje() + timedelta(days=1))

    # ── UX-3: as fotos que faltam ──────────────────────────────────────
    def test_fotos_curto(self):
        self.assertEqual(fotos_curto(["a foto da conta de luz"]), "Falta a conta de luz")
        self.assertEqual(fotos_curto(["a foto do documento (CNH, RG ou CIN)"]), "Falta o documento")
        self.assertEqual(fotos_curto(["a foto do verso do RG"]), "Falta o verso do RG")
        self.assertEqual(fotos_curto(["documento pedido pela equipe"]), "Falta o documento")
        self.assertEqual(fotos_curto(["a foto da conta de luz", "a selfie"]), "Faltam 2 fotos")
        self.assertEqual(fotos_curto([]), "")

    def _sem_foto_no_prazo(self):
        """Os dois cadastros sem foto da unidade 1, no prazo (fora do "Vencido"/"Vence hoje")."""
        pedidos = self.d1["documentos"] | self.d1["recepcao"]
        pedidos.sudo().write({"atrasada": False,
                              "prazo_em": fields.Datetime.now() + timedelta(days=5)})
        Consulta = self.env["gz.recepcao.consulta"]
        fotos = self.env["gz.clinica.adesao"].sudo().search(
            Consulta._gz_dominio_aba(self.u1, "conferir", "fotos"))
        self.assertGreaterEqual(len(fotos & pedidos), 2, "o cenário tem dois pedidos sem foto")
        return pedidos

    def test_selo_curto_das_fotos_na_fila(self):
        pedido = self._sem_foto_no_prazo()[0]
        faltam = self.env["gz.recepcao.consulta"]._gz_faltam_fotos_texto(pedido)
        self.assertTrue(faltam)
        lista = conteudo(self.url_open(AREA + "?aba=conferir").text)
        linha = lista.xpath('.//a[@class="gz-linha"][@href="%s/pedido/%d"]' % (AREA, pedido.id))[0]
        selo = linha.xpath('.//span[@data-gz-faltam]')[0]
        self.assertEqual(_texto(selo.xpath('./span[@aria-hidden="true"][not(@class)]')[0]),
                         fotos_curto(faltam))
        self.assertEqual(selo.get("title"), "Falta: %s" % ", ".join(faltam))
        self.assertIn("Falta: %s" % ", ".join(faltam),
                      _texto(selo.xpath('./span[@class="gz-pular-leitor"]')[0]))

    def test_meu_dia_junta_os_pedidos_sem_foto(self):
        self._sem_foto_no_prazo()
        itens = [i for i in self.env["gz.recepcao.consulta"]._gz_o_que_fazer(self.u1)
                 if i["ordem"] == 300]
        self.assertEqual(len(itens), 1, "uma linha só para os pedidos sem foto")
        self.assertEqual(itens[0]["selo"], "Faltam fotos")
        self.assertRegex(itens[0]["titulo"], r"^\d+ pedidos sem foto$")
        self.assertEqual(itens[0]["url"], AREA + "?aba=conferir&filtro=fotos")
        dia = _texto(conteudo(self.url_open(AREA).text))
        self.assertNotIn("Pedir a foto", dia)
        # um pedido só: a linha dele, com o nome
        self.d1["recepcao"].sudo().write({"estado": "cancelada"})
        itens = [i for i in self.env["gz.recepcao.consulta"]._gz_o_que_fazer(self.u1)
                 if i["ordem"] == 300]
        self.assertEqual(len(itens), 1)
        self.assertEqual(itens[0]["pedido_id"], self.d1["documentos"].id)
        self.assertTrue(itens[0]["titulo"].startswith("Pedir "))

    # ── UX-7: o motivo do número errado à vista ────────────────────────
    def test_numero_errado_com_o_motivo_escrito(self):
        Adesao = self.env["gz.clinica.adesao"].sudo()
        candidatos = Adesao.browse(sorted(self._ids("esperando"))).filtered(
            lambda p: not p._gz_rc_aguarda_papel())
        if not candidatos:
            self.skipTest("o cenário não tem pedido no Esperando")
        pedido = candidatos[0]
        pedido._gz_marcar_numero_errado(self.recep1)
        html = self.url_open(AREA + "?aba=esperando").text
        linhas = [n for n in conteudo(html).xpath('.//div[contains(@class, "gz-linha")]')
                  if n.xpath('.//a[@href="%s/pedido/%d"]' % (AREA, pedido.id))]
        self.assertTrue(linhas)
        motivo = linhas[0].xpath('.//small[contains(@class, "gz-numero-errado-motivo")]')
        self.assertTrue(motivo and "Número marcado como errado" in _texto(motivo[0]))
        selo = linhas[0].xpath('.//span[contains(@class, "gz-numero-errado-selo")]')[0]
        self.assertIsNone(selo.get("title"), "o motivo não fica escondido no title")


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestV4Relatorio(CenarioRelatorios, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_relatorios()

    def test_cada_celula_com_o_rotulo(self):
        for relatorio in ("inclusao", "exclusao", "cancelamento"):
            with self.subTest(relatorio=relatorio):
                tabela = conteudo(self.url_open("%s?relatorio=%s&periodo=7" % (REL, relatorio)).text
                                  ).xpath('.//table[contains(@class, "gz-rel-tabela")]')[0]
                cabecalho = [_texto(th) for th in tabela.xpath("./thead/tr/th")]
                linhas = tabela.xpath("./tbody/tr")
                self.assertTrue(linhas)
                for linha in linhas:
                    self.assertEqual([td.get("data-rotulo") for td in linha.xpath("./td")], cabecalho)

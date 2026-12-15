# -*- coding: utf-8 -*-
"""FR11 (pedidos do dono, 24/10/2026 13:31):

2. os roteiros da tela "Ligar" são GLOBAIS (um texto para as cinco empresas, `ir.config_parameter`,
   nas Definições, só o administrador) e aceitam HTML — na tela, sanitizado, com as variáveis
   trocadas pelo valor ESCAPADO (XSS pelo roteiro e pelo nome do associado); a migração usa o texto
   da unidade ativa UMA vez;
3. a aba "Auditoria" é a ÚLTIMA, com "Visualizar" e o PDF A4 da unidade; sem nada de "Autorizado";
   o cartão de sexta do "Meu dia" leva ao Relatório de inclusão. (Obra 0811, O5: o conteúdo virou
   "quem fez o quê, e quando" — `test_0811_auditoria`; o "Imprimir" virou "Exportar".)

(O item 1, o "Editar contrato" no padrão, é de navegador: `test_fr11_tours.py`.)

Vermelhos contra `entrega-2410a`: o roteiro é por unidade e texto puro (o HTML sai escapado, o
parâmetro global não existe), a Auditoria vem antes do Relatório e lista o "A enviar" com a marca
"Autorizado", não há período nem `/auditoria/pdf`, e o cartão de sexta leva à Auditoria."""
import re
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import HttpCase, tagged

from .comum import AREA, arvore
from .test_fr8 import _FR8, _texto

P_ATRASADO = "gz_portal_recepcao.roteiro_atrasado"
P_RETENCAO = "gz_portal_recepcao.roteiro_retencao"
P_MARCA = "gz_portal_recepcao.roteiros_globais_migrados"
#: marca perigosa DE VERDADE (dentro de uma tag); o mesmo texto escapado (&lt;img …) é inofensivo
TAG_PERIGOSA = re.compile(r"<\s*(script|style|iframe|img|object|embed)\b|<[^>]*\son\w+\s*=|"
                          r"<[^>]*=\s*[\"']?\s*javascript:", re.I)


def _roteiro(html):
    """O HTML do roteiro na tela "Ligar" (o conteúdo do bloco `data-gz-roteiro`)."""
    achado = re.search(r'data-gz-roteiro="1">(.*?)</div>\s*</div>', html, re.S)
    return achado.group(1) if achado else ""


@tagged("post_install", "-at_install", "gz_up_fr11", "gz_portal_recepcao")
class TestFR11Roteiros(_FR8, HttpCase):

    def setUp(self):
        super().setUp()
        self.Param = self.env["ir.config_parameter"].sudo()

    def _tela(self, pedido):
        return self._post(AREA + "/pedido/%d/telefone" % pedido.id, {}, pagina=AREA + "?aba=ligar")

    def test_roteiro_global_em_html_vale_para_as_cinco(self):
        self.Param.set_param(P_ATRASADO, "<p>Oi <b>{nome}</b>,</p><ul><li>pedido <i>{pedido}</i>"
                                         "</li><li>da {unidade} ({convenio})</li></ul>")
        for empresa in self.unidades:
            html = str(empresa._gz_rc_roteiro("atrasado", "Ana", "Coop X", "AUT/1"))
            self.assertIn("<b>Ana</b>", html, empresa.name)
            self.assertIn("<li>da %s (Coop X)</li>" % empresa._gz_adesao_nome_unidade(), html)
            self.assertIn("<i>AUT/1</i>", html)
        # na tela "Ligar" o HTML sai como HTML (não escapado), também em outra unidade
        docs = self.d1["documentos"]
        self._atrasar(docs, 5)
        roteiro = _roteiro(self._tela(docs).text)
        self.assertIn("<b>", roteiro)
        self.assertIn("<li>pedido <i>%s</i></li>" % docs.name, roteiro)
        self.assertNotIn("&lt;b&gt;", roteiro)
        outra = self.dados[self.u2.id]["documentos"]
        self._atrasar(outra, 5)
        self._entrar(self.recep[self.u2.id])
        self.assertIn("<li>da Convsul BRV", _roteiro(self._tela(outra).text))

    def test_texto_por_unidade_nao_vale_mais(self):
        self.Param.set_param(P_ATRASADO, "<p>Global {nome}</p>")
        self.u1.gz_rc_roteiro_atrasado = "Texto antigo da unidade {nome}"
        html = str(self.u1._gz_rc_roteiro("atrasado", "Ana", "", ""))
        self.assertIn("Global Ana", html)
        self.assertNotIn("Texto antigo", html)
        # sem o global: o padrão (em HTML), nunca o da unidade
        self.Param.set_param(P_ATRASADO, False)
        html = str(self.u1._gz_rc_roteiro("atrasado", "Ana", "", ""))
        self.assertIn("Aqui é da recepção da Convsul ALF", html)
        self.assertNotIn("Texto antigo", html)
        retencao = str(self.u1._gz_rc_roteiro("retencao", "Ana", "Coop", ""))
        self.assertIn("Recebemos o seu pedido para cancelar o convênio Coop", retencao)

    def test_xss_pelo_roteiro_e_pelo_nome(self):
        self.Param.set_param(P_RETENCAO, (
            '<p onclick="roubar()">Oi {nome}</p><script>alert(1)</script>'
            '<style>body{display:none}</style><img src=x onerror="alert(2)">'
            '<iframe src="https://mal.example"></iframe><a href="javascript:alert(3)">x</a>'
            '<b style="color:red" onmouseover="alert(4)">negrito</b>'))
        html = str(self.u1._gz_rc_roteiro("retencao", '<img src=x onerror=alert(9)>"', "C", "P"))
        self.assertFalse(TAG_PERIGOSA.search(html), html)
        self.assertNotIn("alert(1)", html)
        self.assertNotIn("display:none", html)
        self.assertIn("<b>negrito</b>", html)
        self.assertIn("&lt;img src=x onerror=alert(9)&gt;", html, "o nome sai ESCAPADO")
        # o valor da variável não fecha nem abre marca (nem em atributo)
        self.Param.set_param(P_ATRASADO, '<p><a href="{nome}">{nome}</a></p>')
        html = str(self.u1._gz_rc_roteiro("atrasado", "javascript:alert(5)", "", ""))
        self.assertFalse(TAG_PERIGOSA.search(html), html)
        # de ponta a ponta: o nome do associado com <img onerror> na tela "Ligar"
        docs = self.d1["documentos"]
        docs.sudo().write({"t_nome": "<img src=x onerror=alert(7)> Silva"})
        docs.titular_id.sudo().name = "<img src=x onerror=alert(7)> Silva"
        self.Param.set_param(P_ATRASADO, "<p>Oi {nome}<script>alert(8)</script></p>")
        self._atrasar(docs, 5)
        pagina = self._tela(docs).text
        roteiro = _roteiro(pagina)
        self.assertTrue(roteiro.strip(), "o roteiro apareceu")
        self.assertFalse(TAG_PERIGOSA.search(roteiro), roteiro)
        self.assertNotIn("alert(8)", pagina)
        self.assertNotRegex(pagina, r"<img[^>]*onerror")

    def test_definicoes_html_so_do_administrador_e_validadas(self):
        Definicoes = self.env["res.config.settings"]
        definicoes = Definicoes.create({
            "gz_rc_roteiro_atrasado": "<p><b>Oi</b> {nome}<script>x()</script></p>",
            "gz_rc_roteiro_retencao": "<p><i>Fica</i>, {nome}</p>"})
        definicoes.execute()
        salvo = self.Param.get_param(P_ATRASADO)
        self.assertIn("<b>Oi</b> {nome}", salvo)
        self.assertNotIn("<script", salvo)
        self.assertIn("<i>Fica</i>", self.Param.get_param(P_RETENCAO))
        self.assertIn("<b>Oi</b>", str(Definicoes.create({}).gz_rc_roteiro_atrasado))
        with self.assertRaises(ValidationError):
            Definicoes.create({"gz_rc_roteiro_atrasado": "<p>Oi {cpf}</p>"})
        with self.assertRaises(ValidationError):
            Definicoes.create({"gz_rc_roteiro_retencao": "<p>%s</p>" % ("a" * 7000)})
        # só o administrador: o usuário interno comum não grava as Definições (nem o parâmetro)
        with self.assertRaises(AccessError):
            Definicoes.with_user(self.interno).create({"gz_rc_roteiro_atrasado": "<p>x</p>"})
        with self.assertRaises(AccessError):
            self.env["ir.config_parameter"].with_user(self.interno).set_param(P_ATRASADO, "x")

    def test_migracao_usa_a_unidade_ativa_uma_vez(self):
        for chave in (P_ATRASADO, P_RETENCAO, P_MARCA):
            self.Param.set_param(chave, False)
        self.u1.gz_rc_roteiro_atrasado = "Da ALF {nome}"
        self.u2.gz_rc_roteiro_atrasado = "Da BRV {nome}\nsegunda linha"
        self.u3.gz_rc_roteiro_retencao = "Retenção da unidade 3"
        Empresa = self.env["res.company"].with_company(self.u2)
        Empresa._gz_rc_roteiros_migrar()
        atrasado = self.Param.get_param(P_ATRASADO)
        self.assertIn("Da BRV {nome}", atrasado, "a unidade ativa")
        self.assertIn("<br", atrasado, "a quebra de linha vira HTML")
        self.assertIn("Retenção da unidade 3", self.Param.get_param(P_RETENCAO),
                      "a ativa vazia: a primeira unidade com texto")
        self.assertTrue(self.Param.get_param(P_MARCA))
        # uma vez só: mudar a unidade e rodar de novo não troca o global
        self.u2.gz_rc_roteiro_atrasado = "Outro texto"
        self.Param.set_param(P_RETENCAO, False)
        Empresa._gz_rc_roteiros_migrar()
        self.assertIn("Da BRV", self.Param.get_param(P_ATRASADO))
        self.assertFalse(self.Param.get_param(P_RETENCAO), "apagado pelo admin: fica o padrão")


@tagged("post_install", "-at_install", "gz_up_fr11", "gz_portal_recepcao")
class TestFR11Auditoria(_FR8, HttpCase):

    def _exportar(self, periodo="7"):
        rel = self.url_open(AREA + "/relatorio").text
        resposta = self.url_open(AREA + "/relatorio/pdf", data={
            "csrf_token": self._csrf(rel), "periodo": periodo})
        self.assertEqual(resposta.status_code, 200)

    def _imprimir(self, **dados):
        html = self.url_open(AREA + "/auditoria").text
        return self.url_open(AREA + "/auditoria/pdf", data=dict(
            {"csrf_token": self._csrf(html), "periodo": "7"}, **dados), allow_redirects=False)

    def test_auditoria_e_a_ultima_aba(self):
        # obra 0811 (D-V1): as "abas" são o menu lateral da casca; a Auditoria continua a última
        abas = arvore(self.url_open(AREA).text).xpath(
            '//nav[@id="gz-menu"]//a[contains(concat(" ", @class, " "), " gz-aba ")]/@href')
        self.assertTrue(abas)
        self.assertEqual(abas[-1], "/recepcao/contratos/auditoria", abas)
        self.assertEqual(abas[-2], "/recepcao/contratos/relatorio", abas)

    def _confirmar(self):
        """O "Sim, enviei" do último relatório baixado (obra 0811 · REL, item 2)."""
        exportacao = self.env["gz.recepcao.exportacao"].sudo().search(
            [("usuario_id", "=", self.recep1.id)], order="id desc", limit=1)
        self.assertTrue(exportacao, "nada baixado")
        rel = self.url_open(AREA + "/relatorio").text
        self.url_open(AREA + "/relatorio/enviou", data={
            "csrf_token": self._csrf(rel), "exportacao": str(exportacao.id), "resposta": "sim"},
            allow_redirects=False)

    def test_o5_quem_fez_o_que_por_periodo(self):
        """Obra 0811, O5 (ENG-REL §3.4): a Auditoria deixou de ser "os contratos exportados" (FR11) e
        é "quem fez o quê, e quando" — o envio aparece pelo "Sim, enviei", não pelo download."""
        coop = self.d1["coop"]
        self._inclusao(coop)
        html = self.url_open(AREA + "/auditoria").text
        self.assertIn("Quem fez o quê, e quando. Somente leitura.", html)
        self.assertIn("Visualizar", html)
        self.assertRegex(html, r'class="gz-btn gz-btn-contorno" data-gz-visualizar="1"')
        for rotulo in ("Dia anterior", "7 dias", "Quinzena", "Mês", "Intervalo"):
            self.assertIn(rotulo, html)
        self._exportar()
        html = self.url_open(AREA + "/auditoria?acao=enviou").text
        self.assertIn("Nada registrado neste período.", html, "baixar não é enviar (item 2)")
        self._confirmar()
        hoje = self.u1._gz_hoje()
        html = self.url_open(AREA + "/auditoria?acao=enviou").text
        self.assertIn("Enviou ao convênio", html)
        self.assertIn("Relatório de inclusão", html)
        self.assertIn("por declaração", html)
        self.assertIn(self.recep1.name, html)
        self.assertIn("Exportar", html)
        self.assertNotIn("Lucia Auditoria Costa", html, "a Auditoria não lista contratos")
        self.assertNotIn("por declaração", self.url_open(
            AREA + "/auditoria?acao=enviou&periodo=intervalo&de=%s&ate=%s"
            % (hoje - timedelta(days=3), hoje - timedelta(days=2))).text)
        ruim = self.url_open(AREA + "/auditoria?periodo=intervalo&de=%s&ate=%s"
                             % (hoje, hoje - timedelta(days=3))).text
        self.assertIn("A data \"De\" vem antes da data \"Até\"", _texto(ruim).replace("&quot;", '"').replace("&#34;", '"'))

    def test_sem_nada_de_autorizado(self):
        self._inclusao(self.d1["coop"])
        self._exportar()
        html = self.url_open(AREA + "/auditoria").text
        for fora in ("Autorizado", "autorizados", "Marcar como", 'name="l"', "A enviar"):
            self.assertNotIn(fora, html)
        self.assertEqual(self.url_open(AREA + "/auditoria/autorizar", data={
            "csrf_token": self._csrf(html), "l": "l1"}, allow_redirects=False).status_code, 404)
        self.assertNotIn("Marcar como autorizados", self.u1._gz_rc_dica("auditoria"))
        # O5: o "Imprimir" virou "Exportar"
        self.assertIn("Exportar", self.u1._gz_rc_dica("auditoria"))
        semanal = self.env["gz.recepcao.relatorio.semanal"]._gz_dados(
            self.u1, fields.Datetime.now() - timedelta(days=1), fields.Datetime.now())
        self.assertNotIn("coop_nao_autorizados", semanal)
        self.assertIn("coop_a_enviar", semanal)

    def test_imprimir_o_pdf_da_unidade(self):
        self._inclusao(self.d1["coop"])
        self._exportar()
        self._confirmar()
        resposta = self._imprimir()
        self.assertEqual(resposta.status_code, 200)
        texto = _texto(resposta.text)
        # O5: as colunas da tela; sem CPF (a Auditoria não tem dado pessoal além do nome)
        for esperado in ("Documento de uso interno da Convsul.", "Auditoria: quem fez o quê",
                         "Quando", "Ação", "Pedido", "Titular", "Por", "Detalhe",
                         "Enviou ao convênio", self.recep1.name):
            self.assertIn(esperado, texto)
        self.assertTrue(self.env["gz.recepcao.log"].search_count(
            [("usuario_id", "=", self.recep1.id), ("ato", "=", "imprimiu_auditoria")]))
        # sem o token (CSRF): não imprime
        sem_token = self.url_open(AREA + "/auditoria/pdf", data={"periodo": "7"},
                                  allow_redirects=False)
        self.assertNotIn("Enviou ao convênio", sem_token.text)
        # outra unidade não vê o que foi feito aqui (nem no PDF)
        self._entrar(self.recep[self.u2.id])
        self.assertNotIn(self.recep1.name, self._imprimir().text)
        self.assertNotIn(self.recep1.name, self.url_open(AREA + "/auditoria").text)
        # o teto por hora (como o PDF do relatório)
        from ..controllers import area
        self._entrar(self.recep1)
        with patch.dict(area.TETOS, {"imprimiu_auditoria": 0}):
            self.assertEqual(self._imprimir().status_code, 429)

    def test_imprimir_pela_porta(self):
        self._entrar(self.portal_sem_grupo)
        self.assertEqual(self.url_open(AREA + "/auditoria/pdf", data={"periodo": "7"},
                                       allow_redirects=False).status_code in (400, 404), True)
        self.assertEqual(self._get(AREA + "/auditoria").status_code, 404)

    def test_cartao_de_sexta_leva_ao_relatorio(self):
        coop = self.d1["coop"]
        self._inclusao(coop)
        coop.gz_rc_dia_envio = str(self.u1._gz_hoje().weekday())
        html = self.url_open(AREA).text
        # FR13: a frase do dia de envio (no lugar do cartão) leva ao Relatório de inclusão
        cartao = re.search(r'class="gz-bv-envio" data-gz-dia="envio"><a href="([^"]+)"', html)
        self.assertTrue(cartao, "a frase do envio")
        self.assertEqual(cartao.group(1), "/recepcao/contratos/relatorio")

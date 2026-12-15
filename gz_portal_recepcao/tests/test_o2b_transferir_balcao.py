# -*- coding: utf-8 -*-
"""Obra 2011, onda 2, tarefa O2B — o lado do BALCÃO da transferência de titularidade; desde a obra
2811 (F2.4, ENG-5) por UMA porta: o "Registrar para o gestor" (`GES/`), já com o motivo
(`falecimento` ou `separacao`), como a troca de cooperativa. A tela `/familia/<t>/transferir`, em que
a recepção preparava a `gz.clinica.transferencia`, redireciona para o registro e não grava nada; o
modelo, a lista e a conclusão continuam no núcleo (o gestor conclui no Odoo). O balcão roda em
`sudo` com o usuário da recepção: nada aqui transfere — a regra "só o gestor" mora no `gz_clinica`.

Vermelho contra o s_base (168f507): a rota abria a tela (200) e o POST criava o pedido "a conferir";
o cartão levava a ela.

Rodar: --test-tags gz_o2b
"""
import base64
import re
import secrets

from odoo.exceptions import AccessError
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO

from .comum import AREA, arvore, jpeg, valor
from .comum_r4 import _R4


def _erros(html):
    return re.findall(r'class="gz-erro"[^>]*>([^<]*)<', html)


@tagged("post_install", "-at_install", "gz_o2b", "gz_portal_recepcao")
class TestO2bTransferirNoBalcao(_R4, HttpCase):

    def setUp(self):
        super().setUp()
        self.pedido = self._contrato_aprovado()
        self.vinculo = self.pedido.titular_vinculo_id
        familia = self._familia(self.vinculo)
        self.davi = familia.filtered(lambda v: v.paciente_id.name == "Davi Pereira Dias")
        self.assertTrue(self.davi)
        self.ficha_url = AREA + "/familia/%d" % self.vinculo.id
        self.janela = self.ficha_url + "/transferir"
        self.Pedido = self.env["gz.clinica.transferencia"].sudo()

    def _arquivo(self, nome):
        return (nome, base64.b64decode(jpeg((20, 20, 220))), "image/jpeg")

    def _nada_mudou(self):
        self.vinculo.invalidate_recordset()
        self.davi.invalidate_recordset()
        self.assertEqual(self.vinculo.tipo_titularidade, "titular")
        self.assertTrue(self.vinculo.ativo)
        self.assertEqual(self.davi.tipo_titularidade, "dependente")

    def test_cartoes_levam_ao_registro_com_o_motivo(self):
        html = self.url_open(self.ficha_url).text
        self.assertNotIn(self.janela, html, "a ficha não leva mais à tela antiga")
        pagina = arvore(html)
        for codigo, motivo in (("transferir_falecimento", "falecimento"),
                               ("transferir_separacao", "separacao")):
            destino = pagina.xpath('//a[@data-gz-cartao="%s"]/@href' % codigo)
            self.assertEqual(destino, [self.ficha_url + "/gestor?motivo=" + motivo], codigo)
            janela = arvore(self.url_open(destino[0]).text)
            self.assertEqual(janela.xpath('//input[@name="motivo"][@checked]/@value'), [motivo],
                             "o motivo já marcado")
        # na separação, só os dependentes (o titular não entra nesse assunto)
        janela = arvore(self.url_open(self.ficha_url + "/gestor?motivo=separacao").text)
        pessoas = janela.xpath('//select[@name="pessoa"]/option/@value')
        self.assertNotIn(str(self.vinculo.paciente_id.id), pessoas)
        self.assertIn(str(self.davi.paciente_id.id), pessoas)

    def test_tela_antiga_redireciona_e_nao_grava(self):
        resposta = self.url_open(self.janela, allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        self.assertTrue(resposta.headers["Location"].endswith(self.ficha_url + "/gestor"),
                        resposta.headers["Location"])
        # o POST antigo (com os arquivos) também só redireciona: nenhum pedido nasce
        html = arvore(self.url_open(self.ficha_url).text)
        with mute_logger(*SILENCIO):
            resposta = self.url_open(self.janela, data={
                "csrf_token": valor(html, "csrf_token"), "ato": secrets.token_urlsafe(24),
                "motivo": "obito", "novo": str(self.davi.id), "antigo_fica": "sai"},
                files={"prova": self._arquivo("certidao.jpg"),
                       "termo": self._arquivo("termo.jpg")}, allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        self.assertFalse(self.Pedido.search([("vinculo_id", "=", self.vinculo.id)]))
        self._nada_mudou()

    def test_falecimento_pelo_registro_e_o_contrato_nao_muda_ate_o_gestor(self):
        janela = self.ficha_url + "/gestor?motivo=falecimento"
        html = arvore(self.url_open(janela).text)
        form = html.xpath('//form[.//input[@name="motivo"]]')[0]
        Registro = self.env["gz.clinica.registro.gestor"].sudo()
        with mute_logger(*SILENCIO):
            resposta = self.url_open(form.get("action"), data={
                "csrf_token": valor(html, "csrf_token"), "ato": secrets.token_urlsafe(24),
                "motivo": "falecimento", "pessoa": str(self.vinculo.paciente_id.id),
                "data": str(self.unidade._gz_hoje()), "frase": "Davi assume a titularidade."},
                files={"certidao": self._arquivo("certidao.jpg")}, allow_redirects=False)
        self.assertEqual(resposta.status_code, 303, _erros(resposta.text))
        registro = Registro.search([("vinculo_id", "=", self.vinculo.id)])
        self.assertEqual(len(registro), 1)
        self.assertEqual(registro.motivo, "falecimento")
        self.assertTrue(registro.activity_ids, "a tarefa vai ao gestor")
        self.assertFalse(self.Pedido.search([("vinculo_id", "=", self.vinculo.id)]),
                         "o balcão não prepara mais a transferência: o gestor, no Odoo")
        self.vinculo.invalidate_recordset()
        self.assertEqual(self.vinculo.tipo_titularidade, "titular")

    def test_balcao_nao_conclui_a_transferencia(self):
        """O usuário do balcão, mesmo em `sudo`, não é o gestor: transferir é recusado no núcleo."""
        prova = base64.b64encode(base64.b64decode(jpeg((20, 20, 220))))
        with self.assertRaises(AccessError):
            self.vinculo.with_user(self.recep).sudo().gz_transferir_titularidade(
                self.davi, "sai", "Falecimento", motivo_tipo="obito", prova=prova,
                termo_novo=prova)
        self._nada_mudou()

    def test_id_forjado_da_404_neutro(self):
        neutro = self.url_open(AREA + "/familia/999999999")
        for ref in (str(self.davi.id), "999999999", "abc"):
            resposta = self.url_open(AREA + "/familia/%s/transferir" % ref)
            self.assertEqual(resposta.status_code, 404, ref)
            self.assertEqual(resposta.text, neutro.text, ref)

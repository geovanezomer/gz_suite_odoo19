# -*- coding: utf-8 -*-
"""Obra 0811 · REL, item 4 (ENG-REL §3.5): o CEP buscado pelo SERVIDOR — POST pela porta, com o
token, teto por hora, registro sem o CEP, resposta JSON curta e limpa; o que não é CEP não sai da
máquina; qualquer falha da busca vira "preencha à mão". (O 19 — a CSP sem o ViaCEP — é do L4.)"""
import json
from unittest.mock import MagicMock, patch

import requests

from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

from .comum import AREA, CSRF, CenarioRecepcao, senha

CEP = AREA + "/cep"
GET = "odoo.addons.gz_portal_recepcao.models.cep.requests.get"


def _resposta(corpo, status=200):
    resposta = MagicMock()
    resposta.status_code = status
    resposta.iter_content.return_value = [corpo[i:i + 1024] for i in range(0, len(corpo), 1024)]
    resposta.__enter__.return_value = resposta
    return resposta


@tagged("post_install", "-at_install", "gz_up_0811", "gz_portal_recepcao")
class TestCep0811(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_recepcao()
        cls.recep1 = cls.recep[cls.u1.id]

    def setUp(self):
        super().setUp()
        self._entrar(self.recep1)
        self.token = self._csrf(self.url_open(AREA).text)

    def _cep(self, cep):
        return self.url_open(CEP, data={"csrf_token": self.token, "cep": cep})

    def _registros(self):
        return self.env["gz.recepcao.log"].sudo().search(
            [("usuario_id", "=", self.recep1.id), ("ato", "=", "buscou_cep")])

    def test_busca_e_limpa(self):
        corpo = json.dumps({"logradouro": "Rua​ Rui   Barbosa" + "x" * 200, "bairro": "Centro",
                            "localidade": "Forquilhinha", "uf": "SC", "ibge": "4205456"}).encode()
        with patch(GET, return_value=_resposta(corpo)) as chamada:
            resposta = self._cep("88850-000")
        self.assertEqual(chamada.call_args[0][0], "https://viacep.com.br/ws/88850000/json/")
        self.assertFalse(chamada.call_args[1]["allow_redirects"])
        self.assertEqual(chamada.call_args[1]["timeout"], (2, 2))
        self.assertTrue(chamada.call_args[1]["stream"])
        dados = resposta.json()
        self.assertTrue(dados["ok"])
        self.assertTrue(dados["rua"].startswith("Rua Rui Barbosa"))
        self.assertEqual(len(dados["rua"]), 120)
        self.assertEqual((dados["bairro"], dados["cidade"], dados["uf"]),
                         ("Centro", "Forquilhinha", "SC"))
        self.assertEqual(set(dados), {"ok", "rua", "bairro", "cidade", "uf", "erro"})
        self.assertIn("no-store", resposta.headers["Cache-Control"])
        registro = self._registros()
        self.assertEqual(len(registro), 1)
        self.assertNotIn("88850", registro.campo or "")

    def test_o_que_nao_e_cep_nao_sai(self):
        with patch(GET) as chamada:
            for errado in ("123", "8885000a", "88850-0000", "1" * 40, ""):
                dados = self._cep(errado).json()
                self.assertEqual((dados["ok"], dados["erro"]), (False, "Digite os 8 números do CEP."))
        chamada.assert_not_called()
        self.assertFalse(self._registros())

    @mute_logger("odoo.addons.gz_portal_recepcao.models.cep")
    def test_falhas_viram_preencha_a_mao(self):
        casos = ((_resposta(b"[1, 2]"), "não respondeu"),(_resposta(b'{"erro": true}'), "Não achamos este CEP"),
                 (_resposta(b"{}", status=301), "não respondeu"),
                 (_resposta(b"<html>", status=200), "não respondeu"),
                 (_resposta(b"x" * 5000), "não respondeu"),
                 (requests.Timeout(), "não respondeu"),
                 (requests.ConnectionError(), "não respondeu"))
        for efeito, frase in casos:
            with self.subTest(frase=frase), patch(GET, side_effect=[efeito]):
                dados = self._cep("88850000").json()
                self.assertFalse(dados["ok"])
                self.assertIn(frase, dados["erro"])
                self.assertIn("preencha o endereço à mão", dados["erro"])

    def test_porta_csrf_e_teto(self):
        # só POST, com o token
        with mute_logger("odoo.http"):
            self.assertEqual(self.url_open(CEP, data={"cep": "88850000"}).status_code, 400)
        self.assertNotEqual(self.url_open(CEP + "?cep=88850000").status_code, 200)
        # quem não é da área, com o token VÁLIDO da sessão dele (o CSRF passa): a PORTA recusa, com o
        # 404 neutro, e nada sai da máquina
        self.authenticate(self.portal_sem_grupo.login, senha(self.portal_sem_grupo))
        token_portal = CSRF.search(self.url_open("/my/security").text).group(1)
        with patch(GET) as chamada:
            resposta = self.url_open(CEP, data={"csrf_token": token_portal, "cep": "88850000"})
        self.assertEqual(resposta.status_code, 404)
        self.assertIn("Página não disponível", resposta.text)
        chamada.assert_not_called()
        # o teto por hora: 429 em JSON
        self._entrar(self.recep1)
        self.token = self._csrf(self.url_open(AREA).text)
        for _vez in range(120):
            self.env["gz.recepcao.log"].with_user(self.recep1)._gz_registrar("buscou_cep",
                                                                           empresa=self.u1)
        with patch(GET) as chamada:
            resposta = self._cep("88850000")
        chamada.assert_not_called()
        self.assertEqual(resposta.status_code, 429)
        self.assertEqual(resposta.json(), {"ok": False, "erro": "Muitas buscas de CEP nesta hora; "
                                                                "preencha o endereço à mão."})

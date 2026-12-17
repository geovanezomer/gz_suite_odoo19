# -*- coding: utf-8 -*-
"""RT27 E6 (SEG-6/FOCUS-9) — `FocusNFeClient._download`: credencial só para o host da API.

Vermelho contra 19.0.18.12.0: o token ia para ``https://evil.example/x?focusnfe.com.br`` e para
``https://focusnfe.com.br.evil.example`` (regra antiga: ``"focusnfe.com.br" in url``), e a
resposta era lida inteira na memória, sem teto.
"""
from unittest.mock import MagicMock, patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_emissao_notas_focus.models.focus_nfe_client import FocusNFeClient


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e6")
class TestRt27Download(TransactionCase):
    """T28 — SEG-6/FOCUS-9: credencial só para o host da API, por HTTPS."""

    def _auth_enviada(self, url):
        cliente = FocusNFeClient("token-secreto", "production")
        resposta = MagicMock()
        resposta.__enter__.return_value = resposta
        resposta.content = b"%PDF-1.4 conteudo de teste suficiente %%EOF"
        resposta.iter_content.return_value = [resposta.content]
        with patch("requests.get", return_value=resposta) as get:
            cliente._download(url)
        return get.call_args.kwargs.get("auth")

    def test_t28_token_nao_vaza(self):
        for url in ("https://evil.example/x?focusnfe.com.br",
                    "https://focusnfe.com.br.evil.example/arquivo.xml",
                    "http://api.focusnfe.com.br/arquivos/x.xml",
                    "https://bucket.s3.amazonaws.com/danfse.pdf?assinatura=1"):
            with self.subTest(url=url):
                self.assertIsNone(self._auth_enviada(url))
        self.assertIsNotNone(self._auth_enviada("https://api.focusnfe.com.br/arquivos/x.xml"))

    def test_t28_teto_de_bytes(self):
        cliente = FocusNFeClient("token-secreto", "production")
        resposta = MagicMock()
        resposta.__enter__.return_value = resposta
        resposta.iter_content.return_value = iter([b"x" * (1024 * 1024)] * 25)
        with patch("requests.get", return_value=resposta), \
                self.assertRaisesRegex(UserError, "MB"):
            cliente._download("https://api.focusnfe.com.br/arquivos/grande.xml")

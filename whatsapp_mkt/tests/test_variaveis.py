# -*- coding: utf-8 -*-
"""A ajuda da campanha prometia {nome}; ninguém trocava (27/09/2026)."""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestVariaveisCampanha(TransactionCase):

    def test_troca_nome_e_mantem_desconhecida(self):
        contato = self.env["res.partner"].create({"name": "marina souza", "phone": "48999887766"})
        campanha = self.env["wl.campaign"].create({"name": "Teste variáveis", "body": "x"})
        dest = self.env["wl.campaign.recipient"].create({
            "campaign_id": campanha.id, "partner_id": contato.id, "phone": "5548999887766"})
        texto = dest._wl_personalizar("Oi, {nome}! {nao_existe} {telefone}")
        self.assertEqual(texto, "Oi, Marina! {nao_existe} 5548999887766")

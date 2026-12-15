# -*- coding: utf-8 -*-
"""Totem (auditoria de 28/09/2026): token próprio e limite de buscas.

O totem busca paciente por CPF. Com o token da TV (exposta na recepção)
e sem limite, testar CPFs em série revelaria quem é paciente."""
from odoo.tests import HttpCase, tagged

from odoo.addons.gz_clinica.controllers import painel_chamada


@tagged("post_install", "-at_install")
class TestTotemLimite(HttpCase):

    def test_limite_de_buscas(self):
        painel_chamada._buscas_totem.clear()
        chave = "teste-limite"
        resultados = [painel_chamada._gz_busca_permitida(chave)
                      for _i in range(painel_chamada.BUSCAS_MAX + 1)]
        self.assertTrue(all(resultados[:-1]))
        self.assertFalse(resultados[-1])
        self.assertTrue(painel_chamada._gz_busca_permitida("outro-aparelho"))
        painel_chamada._buscas_totem.clear()

    def test_token_proprio_tem_prioridade(self):
        empresa = self.env.company
        empresa.write({"gz_painel_token": "token-da-tv", "gz_checkin_token": "token-do-totem"})
        r_tv = self.url_open("/clinica/autocheckin/buscar", data={
            "cpf": "52998224725", "company_id": str(empresa.id), "token": "token-da-tv"})
        self.assertEqual(r_tv.status_code, 403, "com token próprio, o da TV não abre o totem")
        r_totem = self.url_open("/clinica/autocheckin/buscar", data={
            "cpf": "52998224725", "company_id": str(empresa.id), "token": "token-do-totem"})
        self.assertNotEqual(r_totem.status_code, 403)

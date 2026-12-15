# -*- coding: utf-8 -*-
"""Totem de auto check-in — 22/09/2026. Falha contra o código anterior.

Antes: rota pública, sem token, e a confirmação aceitava QUALQUER id —
de qualquer dia, filial ou paciente — devolvendo o nome. Rodar:
--test-tags gz_totem
"""
from odoo import fields
from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install", "gz_totem")
class TestTotemSeguranca(HttpCase):

    def setUp(self):
        super().setUp()
        self.empresa = self.env.company
        self.token = self.empresa.gz_painel_token
        medico = self.env["hr.employee"].create(
            {"name": "Dr. Totem", "is_profissional_saude": True})
        self.paciente = self.env["res.partner"].create({
            "name": "Paciente Totem", "is_paciente": True,
            "vat": "529.982.247-25"})
        self.consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id, "profissional_id": medico.id,
            "data_hora": fields.Datetime.now(), "company_id": self.empresa.id,
        })

    def _confirmar(self, **dados):
        base = {"consulta_id": self.consulta.id,
                "company_id": self.empresa.id}
        base.update(dados)
        return self.url_open("/clinica/autocheckin/confirmar", data=base)

    def test_sem_token_recusa(self):
        resposta = self._confirmar(cpf="52998224725")
        self.assertEqual(resposta.status_code, 403)
        self.assertEqual(self.consulta.estado, "agendada")

    def test_cpf_de_outro_nao_confirma_nem_revela_nome(self):
        resposta = self._confirmar(cpf="11144477735", token=self.token)
        self.assertFalse(resposta.json()["ok"])
        self.assertNotIn("Paciente Totem", resposta.text)
        self.assertEqual(self.consulta.estado, "agendada")

    def test_consulta_de_outro_dia_nao_confirma(self):
        self.consulta.data_hora = fields.Datetime.add(
            fields.Datetime.now(), days=3)
        resposta = self._confirmar(cpf="52998224725", token=self.token)
        self.assertFalse(resposta.json()["ok"])

    def test_cpf_certo_hoje_com_token_confirma(self):
        resposta = self._confirmar(cpf="52998224725", token=self.token)
        self.assertTrue(resposta.json()["ok"])

    def test_filial_sem_token_nao_fica_publica(self):
        self.empresa.gz_painel_token = False
        resposta = self._confirmar(cpf="52998224725")
        self.assertEqual(resposta.status_code, 403)
        self.assertEqual(self.consulta.estado, "agendada")

    def test_pagina_sem_token_da_404_para_visitante(self):
        resposta = self.url_open(
            "/clinica/autocheckin/%s" % self.empresa.id)
        self.assertEqual(resposta.status_code, 404)


@tagged("post_install", "-at_install", "gz_totem")
class TestTotemTela(HttpCase):
    """A tela nova do auto check-in (26/09/2026)."""

    def setUp(self):
        super().setUp()
        self.empresa = self.env.company
        if not self.empresa.gz_painel_token:
            self.empresa.gz_painel_token = "tokenteste"
        self.token = self.empresa.gz_painel_token
        self.medico = self.env["hr.employee"].create(
            {"name": "Dra. Tela Totem", "is_profissional_saude": True})
        self.paciente = self.env["res.partner"].create({
            "name": "Mariana Souza Lima", "is_paciente": True,
            "vat": "529.982.247-25"})
        self.consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id, "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.now(), "company_id": self.empresa.id})

    def _pagina(self):
        return self.url_open("/clinica/autocheckin/%s/%s"
                             % (self.empresa.id, self.token))

    def test_usa_as_cores_do_painel_e_a_cor_do_botao(self):
        self.empresa.write({"gz_painel_cor_fundo": "#101010",
                            "gz_painel_cor_botao": "#ffcc00"})
        html = self._pagina().text
        self.assertIn("--fundo: #101010", html)
        self.assertIn("--botao: #ffcc00", html)
        # Texto escuro sobre botão claro (contraste automático).
        self.assertIn("--botao-texto: #0b1f33", html)

    def test_cor_invalida_nao_entra_no_css(self):
        self.empresa.gz_painel_cor_fundo = "red; background:url(x)"
        html = self._pagina().text
        self.assertNotIn("url(x)", html)
        self.assertIn("--fundo: #0b1f33", html)

    def test_logo_sai_como_imagem_de_verdade(self):
        import base64
        png = base64.b64encode(
            b"\x89PNG\r\n\x1a\n" + b"\x00" * 16).decode()
        self.empresa.gz_painel_logo = png
        html = self._pagina().text
        # Base64 UMA vez só: o PNG começa com "iVBOR", nunca com "aVZC".
        self.assertIn("data:image/png;base64,iVBOR", html)
        self.assertNotIn("aVZCT1J3", html)

    def test_resumo_so_primeiro_nome_e_sem_convenio(self):
        r = self.url_open("/clinica/autocheckin/buscar", data={
            "cpf": "52998224725", "company_id": self.empresa.id,
            "token": self.token}).json()
        self.assertTrue(r["ok"])
        self.assertEqual(r["paciente_nome"], "Mariana")
        self.assertNotIn("convenio", r["consultas"][0])
        self.assertTrue(r["consultas"][0]["hora"])

    def test_confirmacao_devolve_posicao_na_fila(self):
        r = self.url_open("/clinica/autocheckin/confirmar", data={
            "consulta_id": self.consulta.id, "cpf": "52998224725",
            "company_id": self.empresa.id, "token": self.token}).json()
        self.assertTrue(r["ok"])
        self.assertGreaterEqual(r["posicao"], 1)
        self.assertEqual(r["paciente"], "Mariana")


@tagged("post_install", "-at_install", "gz_totem")
class TestTotemPersonalizacao(HttpCase):
    """Textos e cores do totem configuráveis (26/09/2026)."""

    def setUp(self):
        super().setUp()
        self.empresa = self.env.company
        if not self.empresa.gz_painel_token:
            self.empresa.gz_painel_token = "tokenteste"

    def _pagina(self):
        return self.url_open("/clinica/autocheckin/%s/%s" % (
            self.empresa.id, self.empresa.gz_painel_token)).text

    def test_padroes_quando_em_branco(self):
        html = self._pagina()
        self.assertIn("Bem-vindo", html)
        self.assertIn("Continuar", html)
        self.assertNotIn('class="abaixo"', html)

    def test_textos_e_cores_configurados(self):
        self.empresa.write({
            "gz_checkin_titulo_barra": "Clínica Convsul Içara",
            "gz_checkin_boas_vindas": "Olá, que bom te ver",
            "gz_checkin_instrucao": "Informe seu CPF",
            "gz_checkin_texto_botao": "Buscar meu horário",
            "gz_checkin_texto_abaixo": "Dúvidas? Fale com a recepção.",
            "gz_checkin_cor_tecla": "#224466",
            "gz_checkin_cor_fundo": "#ffffff",
        })
        html = self._pagina()
        for texto in ("Clínica Convsul Içara", "Olá, que bom te ver",
                      "Informe seu CPF", "Buscar meu horário",
                      "Dúvidas? Fale com a recepção.", "--tecla: #224466",
                      "--fundo: #ffffff"):
            self.assertIn(texto, html)

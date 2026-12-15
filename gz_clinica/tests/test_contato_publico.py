# -*- coding: utf-8 -*-
"""Obra 0811, lote N1a (CD-1, PLANO §3.2): a página pública em que a pessoa digita, no PRÓPRIO
aparelho, o código da troca de contato — `/contato/confirmar/<token>`.

GET nunca confirma (a prévia do WhatsApp abre GET); POST com o código errado conta a tentativa;
o certo aplica; link vencido ou inválido → a mesma resposta neutra; sem CSRF → recusado; a página
não mostra nome, CPF nem contato; os cabeçalhos privados.
"""
import re
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import HttpCase, tagged
from odoo.tests.common import new_test_user

#: PLANO §3.2 (o contrato da página)
CSP = ("default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
       "frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
NEUTRO = "Este link não vale mais. Peça um novo na recepção."


@tagged("post_install", "-at_install", "gz_0811_n1a")
class TestContatoPublico(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.unidade = cls.env.company
        convenio = cls.env["res.partner"].create({
            "name": "Coop (página N1a)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano página N1a", "convenio_id": convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "proporcional"})
        cls.recepcao = new_test_user(
            cls.env, login="recep_pagina_n1a", groups="base.group_user,gz_clinica.group_recepcao",
            company_id=cls.unidade.id, company_ids=[cls.unidade.id])
        cls.titular = cls.env["res.partner"].create({
            "name": "Rogério Página Lemos", "is_paciente": True, "data_nascimento": "1985-01-01",
            "phone": "+55 48 99733-7781", "email": "rogerio.pagina@gmail.com",
            "vat": "390.533.447-05"})
        cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": cls.titular.id, "convenio_id": convenio.id,
            "numero_identificacao": "UC-PAGINA-N1A"})

    def setUp(self):
        super().setUp()
        self.whatsapps = []
        self.authenticate(None, None)

    def _remendar(self):
        Troca = type(self.env["gz.clinica.contato.troca"])

        def whatsapp(registro, telefone, texto):
            self.whatsapps.append((telefone, texto))
            return {"ok": True, "motivo": ""}

        def email(registro, para, assunto, texto):
            return {"ok": True, "fila": False, "erro": ""}

        for nome, falso in (("_gz_whatsapp", whatsapp), ("_gz_email", email)):
            remendo = patch.object(Troca, nome, falso)
            remendo.start()
            self.addCleanup(remendo.stop)

    def _troca(self):
        self._remendar()
        troca = self.titular.sudo()._gz_atualizar_contato(
            celular="48999174950", autor=self.recepcao, unidade=self.unidade,
            documento_conferido=True)
        texto = self.whatsapps[-1][1]
        codigo = re.search(r"\*(\d{6})\*", texto).group(1)
        token = re.search(r"/contato/confirmar/([A-Za-z0-9_\-]+)", texto).group(1)
        return troca, codigo, token

    def _abrir(self, token):
        return self.url_open("/contato/confirmar/%s" % token)

    @staticmethod
    def _csrf(resposta):
        return re.search(r'name="csrf_token" value="([^"]+)"', resposta.text).group(1)

    def _enviar(self, token, csrf, **dados):
        return self.url_open("/contato/confirmar/%s" % token, data=dict(dados, csrf_token=csrf))

    def _sem_dado_pessoal(self, html):
        for proibido in ("Rogério", "Lemos", "99733", "99917", "rogerio.pagina", "390.533",
                         "39053344705"):
            self.assertNotIn(proibido, html)

    def test_link_desconhecido_neutro(self):
        """A rota existe e responde neutro, sem dizer se o link existiu (hoje: 404)."""
        resposta = self._abrir("x" * 43)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn(NEUTRO, resposta.text)
        self.assertEqual(resposta.headers["Content-Security-Policy"], CSP)

    def test_get_nao_confirma_e_cabecalhos(self):
        troca, _codigo, token = self._troca()
        resposta = self._abrir(token)
        self.assertEqual(resposta.status_code, 200)
        self.assertTrue(resposta.text.lstrip().startswith("<!DOCTYPE html>"),
                        "sem o DOCTYPE, o navegador abre em modo quirks")
        self.assertIn("Confirme o seu celular", resposta.text)
        self.assertIn(self.unidade.name, resposta.text)
        self.assertIn('autocomplete="one-time-code"', resposta.text)
        self.assertIn('inputmode="numeric"', resposta.text)
        self._sem_dado_pessoal(resposta.text)
        self.assertNotIn("style=", resposta.text)
        self.assertNotIn("<script", resposta.text)
        self.assertEqual(resposta.headers["Content-Security-Policy"], CSP)
        self.assertIn("no-store", resposta.headers["Cache-Control"])
        self.assertEqual(resposta.headers["Referrer-Policy"], "no-referrer")
        self.assertIn("noindex", resposta.headers["X-Robots-Tag"])
        self._abrir(token)
        troca.invalidate_recordset()
        self.assertEqual((troca.estado, troca.tentativas_celular), ("aguardando", 0))
        self.assertEqual(self.titular.phone, "+55 48 99733-7781")

    def test_post_errado_conta_e_certo_aplica(self):
        troca, codigo, token = self._troca()
        csrf = self._csrf(self._abrir(token))
        errado = "%06d" % ((int(codigo) + 1) % 10 ** 6)
        resposta = self._enviar(token, csrf, codigo=errado)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Código errado. Confira os 6 números", resposta.text)
        self.assertIn("Restam 4 tentativas", resposta.text)
        troca.invalidate_recordset()
        self.assertEqual(troca.tentativas_celular, 1)
        resposta = self._enviar(token, csrf, codigo=codigo)
        self.assertIn("Seu celular foi confirmado. Pode voltar ao atendimento.", resposta.text)
        self._sem_dado_pessoal(resposta.text)
        troca.invalidate_recordset()
        self.assertEqual(troca.estado, "confirmada")
        self.titular.invalidate_recordset()
        self.assertEqual(self.titular.phone, "+55 48 99917-4950")
        self.assertIn(NEUTRO, self._abrir(token).text, "usado: o link não vale mais")

    def test_link_vencido_ou_invalido_e_neutro(self):
        troca, codigo, token = self._troca()
        csrf = self._csrf(self._abrir(token))
        self.env.cr.execute("UPDATE gz_clinica_contato_troca SET codigo_validade = %s "
                            "WHERE id = %s", (fields.Datetime.now() - timedelta(minutes=1),
                                              troca.id))
        for alvo in (token, "x" * 43, "nao-existe"):
            with self.subTest(alvo=alvo):
                self.assertIn(NEUTRO, self._abrir(alvo).text)
                resposta = self._enviar(alvo, csrf, codigo=codigo)
                self.assertEqual(resposta.status_code, 200)
                self.assertIn(NEUTRO, resposta.text)
        troca.invalidate_recordset()
        self.assertEqual((troca.estado, troca.tentativas_celular), ("aguardando", 0))
        self.titular.invalidate_recordset()
        self.assertEqual(self.titular.phone, "+55 48 99733-7781")

    def test_sem_csrf_recusado(self):
        troca, codigo, token = self._troca()
        resposta = self.url_open("/contato/confirmar/%s" % token, data={"codigo": codigo})
        self.assertEqual(resposta.status_code, 400)
        troca.invalidate_recordset()
        self.assertEqual(troca.estado, "aguardando")

    def test_nao_pedi(self):
        troca, _codigo, token = self._troca()
        csrf = self._csrf(self._abrir(token))
        resposta = self._enviar(token, csrf, acao="nao_pedi")
        self.assertIn("Tudo bem: nada foi trocado. A recepção já sabe.", resposta.text)
        troca.invalidate_recordset()
        self.assertEqual(troca.estado, "cancelada")
        self.assertIn("Não pedi esta troca", troca.motivo_fim)

    def test_tentativas_esgotadas(self):
        troca, codigo, token = self._troca()
        csrf = self._csrf(self._abrir(token))
        errado = "%06d" % ((int(codigo) + 1) % 10 ** 6)
        for _vez in range(4):
            self._enviar(token, csrf, codigo=errado)
        resposta = self._enviar(token, csrf, codigo=errado)
        self.assertIn("Muitas tentativas. Peça um código novo na recepção.", resposta.text)
        troca.invalidate_recordset()
        self.assertEqual(troca.estado, "cancelada")

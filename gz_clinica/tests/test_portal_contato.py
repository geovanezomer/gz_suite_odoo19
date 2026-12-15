# -*- coding: utf-8 -*-
"""Obra 0811 (N1b): o portal não troca o contato do associado (Q11, SEG-1, ENG-CONTATO-1 e -2) e a
troca de contato derruba o acesso ao aplicativo, que espera 7 dias para mandar código (CD-3, Q10).

Vermelhos contra o código de antes da obra (a worktree `_base`):

* `gz_portal_atualizar` e `/my/dados/salvar` gravavam celular e e-mail livres (ENG-CONTATO-2);
* `/my/address/submit` — o formulário de `/my/account` — gravava, em `sudo`, e-mail, telefone,
  nome e CPF do próprio contato: a trava do Odoo vale só para usuário interno (ENG-CONTATO-1);
* a RPC `res.users.write` do próprio usuário gravava nome, e-mail e telefone (SEG-1);
* `/my/dependentes/<id>/salvar` trocava o contato do dependente;
* a troca de contato não derrubava o código nem as sessões do app; o app mandava código na espera
  de 7 dias e a quem faleceu (BUG-08).

Guardas: o endereço continua mudando pelas duas telas; o titular sem e-mail salva o endereço; a
RPC com o mesmo valor do cadastro passa; o código do app sai fora da espera.

Rodar: --test-tags /gz_clinica:TestPortalContatoModelo,/gz_clinica:TestPortalContatoRotas,
/gz_clinica:TestAppContato
"""
import json
from datetime import date, timedelta
from unittest.mock import patch
from urllib.parse import urljoin

import lxml.html
from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged

from .comum import GzClinicaTestCase
from .test_portal_agendar import _cpf

TEXTO_CONTATO = "Para trocar o celular ou o e-mail, vá à recepção da"
TEXTO_IDENTIDADE = "Para corrigir o nome ou o CPF, vá à recepção da"
CELULAR = "+55 48 99911-2233"
EMAIL = "tereza.n1b@example.com"


def _texto(html):
    return " ".join(lxml.html.fromstring(html).text_content().split())


class _Cenario:
    """A família de teste: titular com contato e endereço completos, dependente, e o usuário portal
    do titular. Não é TestCase (o carregador do Odoo 19 só coleta os métodos da própria classe)."""

    SENHA = "gz_n1b_portal_senha"

    @classmethod
    def _gz_cenario(cls):
        env = cls.env
        cls.unidade = env.company
        cls.unidade.gz_portal_permite_editar_contato = True
        cls.convenio = env["res.partner"].create({
            "name": "Cooperativa (N1b portal)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0,
            "convenio_company_id": cls.unidade.id})
        endereco = {"street": "Rua das Flores, 10", "city": "Cocal do Sul", "zip": "88845-000",
                    "country_id": env.ref("base.br").id,
                    "state_id": env.ref("base.state_br_sc").id}
        Partner = env["res.partner"]
        cls.titular = Partner.create(dict(endereco, **{
            "name": "Tereza Titular (N1b)", "is_paciente": True, "data_nascimento": "1985-01-01", "vat": _cpf(736100001),
            "phone": CELULAR, "email": EMAIL}))
        cls.dependente = Partner.create({
            "name": "Davi Dependente (N1b)", "is_paciente": True, "data_nascimento": "1985-01-01", "vat": _cpf(736100002),
            "phone": "+55 48 99911-4455", "email": "davi.n1b@example.com"})
        cls.sem_email = Partner.create(dict(endereco, **{
            "name": "Sara Sem E-mail (N1b)", "is_paciente": True, "data_nascimento": "1985-01-01", "vat": _cpf(736100003),
            "phone": "+55 48 99911-6677"}))
        Vinculo = env["gz.clinica.paciente.convenio"]
        cls.vinculo = Vinculo.create({"paciente_id": cls.titular.id,
                                      "convenio_id": cls.convenio.id,
                                      "numero_identificacao": "UC-N1B-1"})
        Vinculo.create({"paciente_id": cls.dependente.id, "convenio_id": cls.convenio.id,
                        "tipo_titularidade": "dependente", "titular_id": cls.titular.id,
                        "numero_identificacao": "UC-N1B-1"})
        Vinculo.create({"paciente_id": cls.sem_email.id, "convenio_id": cls.convenio.id,
                        "numero_identificacao": "UC-N1B-2"})
        cls.usuario = cls._gz_usuario(cls.titular, "gz_n1b_tereza")
        cls.usuario_sem_email = cls._gz_usuario(cls.sem_email, "gz_n1b_sara")

    @classmethod
    def _gz_usuario(cls, pessoa, login):
        return cls.env["res.users"].create({
            "name": pessoa.name, "login": login, "password": cls.SENHA, "partner_id": pessoa.id,
            "company_id": cls.unidade.id, "company_ids": [(6, 0, cls.unidade.ids)],
            "group_ids": [(6, 0, cls.env.ref("base.group_portal").ids)]})


@tagged("post_install", "-at_install", "gz_n1b")
class TestPortalContatoModelo(_Cenario, GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._gz_cenario()

    def test_portal_nao_troca_contato(self):
        """Q11 (inverte o antigo `test_contato_e_livre`): a lista livre não tem mais celular nem
        e-mail; o endereço continua."""
        aplicados = self.titular.gz_portal_atualizar({
            "phone": "48988887777", "email": "outro.n1b@example.com", "street": "Rua Nova, 20"})
        self.assertEqual(set(aplicados), {"street"})
        self.assertEqual((self.titular.phone, self.titular.email), (CELULAR, EMAIL))
        self.assertEqual(self.titular.street, "Rua Nova, 20")

    def test_campos_travados(self):
        self.assertEqual(self.titular._gz_portal_campos_travados(),
                         {"phone", "email", "name", "vat"})
        self.assertEqual(self.dependente._gz_portal_campos_travados(),
                         {"phone", "email", "name", "vat"}, "o dependente também é associado")
        comum = self.env["res.partner"].create({"name": "Cliente do site (N1b)",
                                                "email": "cliente.n1b@example.com"})
        self.assertFalse(comum._gz_portal_campos_travados(), "contato comum: a regra do Odoo")

    def test_rpc_do_proprio_usuario_no_modelo(self):
        """A trava do `res.users.write` (o caminho da RPC, sem o HTTP): o associado não troca o
        próprio contato nem o nome; o mesmo valor do cadastro passa."""
        eu = self.usuario.with_user(self.usuario)
        for vals in ({"email": "outro.n1b@example.com"}, {"phone": "48988887777"},
                     {"name": "Outra Pessoa"}):
            with self.subTest(vals=vals), self.assertRaisesRegex(UserError, "vá à recepção"):
                eu.write(vals)
        eu.write({"email": EMAIL, "phone": CELULAR, "name": self.titular.name, "tz": "UTC"})
        self.titular.invalidate_recordset()
        self.assertEqual((self.titular.phone, self.titular.email, self.titular.name),
                         (CELULAR, EMAIL, "Tereza Titular (N1b)"))


@tagged("post_install", "-at_install", "gz_n1b")
class TestPortalContatoRotas(_Cenario, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._gz_cenario()

    # ── utilidades ───────────────────────────────────────────────────────
    def _entrar(self, usuario=None):
        self.authenticate((usuario or self.usuario).login, self.SENHA)

    def _formulario_da_conta(self):
        """Os campos do formulário de `/my/account`, como o navegador os mandaria."""
        pagina = self.url_open("/my/account")
        self.assertEqual(pagina.status_code, 200)
        doc = lxml.html.fromstring(pagina.text)
        [form] = doc.xpath("//form[@action='/my/address/submit']")
        campos = {i.get("name"): i.get("value") or "" for i in form.xpath(".//input[@name]")}
        for select in form.xpath(".//select[@name]"):
            escolhida = select.xpath(".//option[@selected]/@value")
            campos[select.get("name")] = escolhida[0] if escolhida else ""
        return campos, form

    def _enviar_conta(self, campos):
        resposta = self.url_open("/my/address/submit", data=campos)
        self.assertEqual(resposta.status_code, 200, resposta.text[:500])
        return json.loads(resposta.text)

    def _csrf(self):
        tokens = lxml.html.fromstring(self.url_open("/my/dados").text).xpath(
            "//input[@name='csrf_token']/@value")
        self.assertTrue(tokens)
        return tokens[0]

    def _rpc_write(self, usuario, vals):
        """A RPC do cliente web (`/web/dataset/call_kw`); devolve a mensagem do erro, ou ""."""
        self.env.flush_all()
        resposta = self.opener.post(urljoin(self.base_url(), "/web/dataset/call_kw/res.users/write"),
                                    json={"id": 0, "jsonrpc": "2.0", "method": "call", "params": {
                                        "model": "res.users", "method": "write",
                                        "args": [[usuario.id], vals], "kwargs": {}}})
        dados = resposta.json()
        return dados["error"]["data"]["message"] if "error" in dados else ""

    def _cadastro(self, pessoa=None):
        pessoa = pessoa or self.titular
        pessoa.invalidate_recordset()
        return (pessoa.name, pessoa.phone, pessoa.email, pessoa.vat)

    # ── /my/account e /my/address/submit (ENG-CONTATO-1) ─────────────────
    def test_my_account_mostra_contato_e_identidade_so_para_leitura(self):
        self._entrar()
        _campos, form = self._formulario_da_conta()
        for nome in ("name", "email", "phone", "vat"):
            with self.subTest(campo=nome):
                [campo] = form.xpath(".//input[@name=$n]", n=nome)
                self.assertIsNotNone(campo.get("readonly"), "%s editável" % nome)
        texto = " ".join(form.text_content().split())
        self.assertIn(TEXTO_CONTATO, texto)
        self.assertIn(TEXTO_IDENTIDADE, texto)
        self.assertIn("documento com foto. Assim ninguém troca no seu lugar.", texto)

    def test_my_address_submit_recusa_contato_nome_e_cpf_novos(self):
        """O vermelho do ENG-CONTATO-1: o POST real do formulário com o valor trocado."""
        self._entrar()
        antes = self._cadastro()
        for campo, valor, frase in (("email", "intruso.n1b@example.com", TEXTO_CONTATO),
                                    ("phone", "+55 48 98888-7777", TEXTO_CONTATO),
                                    ("name", "Outra Pessoa", TEXTO_IDENTIDADE),
                                    ("vat", _cpf(736100099), TEXTO_IDENTIDADE)):
            with self.subTest(campo=campo):
                campos, _form = self._formulario_da_conta()
                campos[campo] = valor
                resposta = self._enviar_conta(campos)
                self.assertNotIn("redirectUrl", resposta)
                self.assertIn(campo, resposta["invalid_fields"])
                self.assertTrue(any(frase in m for m in resposta["messages"]),
                                resposta["messages"])
                self.assertEqual(self._cadastro(), antes, "nada mudou no cadastro")

    def test_my_address_submit_grava_o_endereco_sem_tocar_no_contato(self):
        """Guarda: o endereço continua mudando, e o portal não regrava celular, e-mail nem CPF."""
        self._entrar()
        antes = self._cadastro()
        campos, _form = self._formulario_da_conta()
        campos["street"] = "Avenida Nova, 300"
        with patch.object(type(self.env["res.partner"]), "write", autospec=True,
                          side_effect=type(self.env["res.partner"]).write) as gravar:
            resposta = self._enviar_conta(campos)
        self.assertIn("redirectUrl", resposta, resposta)
        self.assertEqual(self._cadastro(), antes)
        self.assertEqual(self.titular.street, "Avenida Nova, 300")
        gravados = set().union(*(set(c.args[1]) for c in gravar.call_args_list
                                 if self.titular in c.args[0]))
        self.assertFalse({"phone", "email", "vat"} & gravados, gravados)

    def test_nome_com_espaco_a_mais_nao_e_regravado(self):
        """Revisão N1b, Minor 8: o nome travado que difere só no espaço interno não é regravado."""
        self.titular.sudo().name = "Tereza  Titular (N1b)"
        self._entrar()
        campos, _form = self._formulario_da_conta()
        campos["name"] = "Tereza Titular (N1b)"
        campos["street"] = "Rua do Espaço, 2"
        resposta = self._enviar_conta(campos)
        self.assertIn("redirectUrl", resposta, resposta)
        self.titular.invalidate_recordset()
        self.assertEqual(self.titular.name, "Tereza  Titular (N1b)")
        self.assertEqual(self.titular.street, "Rua do Espaço, 2")

    def test_titular_sem_email_salva_o_endereco(self):
        """Guarda: quem não pode preencher o e-mail não é cobrado por ele (o formulário do Odoo
        manda `required_fields=name,email`)."""
        self._entrar(self.usuario_sem_email)
        campos, _form = self._formulario_da_conta()
        self.assertEqual(campos["email"], "")
        campos["street"] = "Rua da Sara, 5"
        resposta = self._enviar_conta(campos)
        self.assertIn("redirectUrl", resposta, resposta)
        self.sem_email.invalidate_recordset()
        self.assertEqual((self.sem_email.street, self.sem_email.email), ("Rua da Sara, 5", False))

    # ── /my/dados (ENG-CONTATO-2) ─────────────────────────────────────────
    def test_my_dados_mostra_o_contato_so_para_leitura(self):
        self._entrar()
        pagina = self.url_open("/my/dados")
        doc = lxml.html.fromstring(pagina.text)
        [form] = doc.xpath("//form[@action='/my/dados/salvar']")
        self.assertFalse(form.xpath(".//input[@name='phone' or @name='email']"),
                         "celular e e-mail fora do formulário")
        self.assertTrue(form.xpath(".//input[@name='street']"), "o endereço continua")
        texto = _texto(pagina.text)
        self.assertIn(TEXTO_CONTATO, texto)
        self.assertIn(EMAIL, texto)

    def test_my_dados_salvar_ignora_celular_e_email(self):
        self._entrar()
        resposta = self.url_open("/my/dados/salvar", data={
            "csrf_token": self._csrf(), "phone": "48988887777",
            "email": "intruso.n1b@example.com", "street": "Rua Trocada, 7"})
        self.assertEqual(resposta.status_code, 200)
        self.titular.invalidate_recordset()
        self.assertEqual((self.titular.phone, self.titular.email), (CELULAR, EMAIL))
        self.assertEqual(self.titular.street, "Rua Trocada, 7")

    def test_rota_do_contato_do_dependente_saiu(self):
        self._entrar()
        antes = self._cadastro(self.dependente)
        resposta = self.url_open(
            "/my/dependentes/%s/salvar" % self.dependente.id, allow_redirects=False,
            data={"csrf_token": self._csrf(), "phone": "48988887777",
                  "email": "intruso.n1b@example.com"})
        self.assertEqual(resposta.status_code, 404)
        self.assertEqual(self._cadastro(self.dependente), antes)

    # ── RPC res.users.write do próprio usuário (SEG-1) ────────────────────
    def test_rpc_res_users_write_nao_troca_contato_nem_nome(self):
        self._entrar()
        antes = self._cadastro()
        for vals in ({"email": "intruso.n1b@example.com"}, {"phone": "48988887777"},
                     {"name": "Outra Pessoa"}):
            with self.subTest(vals=vals):
                erro = self._rpc_write(self.usuario, vals)
                self.assertIn("vá à recepção", erro)
                self.assertEqual(self._cadastro(), antes)
        self.assertEqual(self._rpc_write(self.usuario, {"email": EMAIL, "tz": "UTC"}), "",
                         "o mesmo e-mail do cadastro passa")


@tagged("post_install", "-at_install", "gz_n1b")
class TestAppContato(GzClinicaTestCase):
    """O app e a troca de contato: CD-3 (derruba código e sessões), Q10 (espera de 7 dias no
    código) e BUG-08 (quem não recebe mensagens não recebe código)."""

    NASCIMENTO = date(1980, 5, 17)

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (N1b app)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "convenio_company_id": cls.env.company.id})
        cls.cpf = _cpf(736100011)
        cls.titular = cls._gz_paciente(
            "Paulo App (N1b)", vat=cls.cpf, data_nascimento=cls.NASCIMENTO,
            phone="+55 48 99922-3344", email="paulo.app.n1b@example.com")
        cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": cls.titular.id, "convenio_id": convenio.id,
            "numero_identificacao": "UC-N1B-APP"})
        cls.Acesso = cls.env["gz.clinica.paciente.acesso"].sudo()

    def setUp(self):
        super().setUp()
        # o aviso ao contato antigo e o código da troca não saem do teste (os canais do núcleo)
        Troca = type(self.env["gz.clinica.contato.troca"])
        for nome, falso in (("_gz_whatsapp", lambda *a, **k: {"ok": True, "motivo": ""}),
                            ("_gz_email", lambda *a, **k: {"ok": True, "fila": False, "erro": ""})):
            remendo = patch.object(Troca, nome, falso)
            remendo.start()
            self.addCleanup(remendo.stop)

    def _trocar_celular(self, novo="48999887766"):
        """Uma troca de contato confirmada pelo núcleo (N1a), com a prova do servidor; a troca
        volta no ambiente de quem chama — lida em `sudo` (a ACL dela é do gestor)."""
        return self.titular.sudo()._gz_atualizar_contato(
            celular=novo, autor=self.env.user, unidade=self.env.company, como="aprovacao",
            prova={"ref": "teste,1", "nome": "TESTE/N1B", "texto": "prova do teste N1b",
                   "celular": novo, "email": None}).sudo()

    def _pedir_codigo(self):
        """O app pede o código; devolve (resposta, quantos envios saíram)."""
        Acesso = type(self.Acesso)
        with patch.object(Acesso, "_gz_enviar_codigo", autospec=True,
                          return_value={"situacao": "ambos"}) as enviar:
            resposta = self.Acesso.gz_solicitar_codigo(self.cpf, self.NASCIMENTO.isoformat())
        return resposta, enviar.call_count

    def test_troca_derruba_codigo_e_sessoes_do_app(self):
        acesso = self.Acesso.create({
            "paciente_id": self.titular.id, "token": "x" * 64, "codigo": "123456",
            "codigo_validade": fields.Datetime.now() + timedelta(minutes=10),
            "validade": fields.Datetime.now() + timedelta(days=180)})
        from odoo.addons.gz_clinica.models.paciente_acesso import _gz_hash_token
        Sessao = self.env["gz.clinica.paciente.sessao"].sudo()
        for token in ("sessao-celular-antigo", "sessao-tablet"):
            Sessao.create({"acesso_id": acesso.id, "token": _gz_hash_token(token),
                           "validade": fields.Datetime.now() + timedelta(days=180)})
        self.assertEqual(self.Acesso.gz_paciente_do_token("sessao-tablet"), self.titular)
        troca = self._trocar_celular()
        self.assertEqual(troca.estado, "confirmada")
        self.assertFalse(acesso.codigo, "o código do app foi ao celular antigo")
        self.assertFalse(acesso.sessao_ids.filtered("ativo"), "nenhuma sessão aberta")
        self.assertIsNone(self.Acesso.gz_paciente_do_token("sessao-tablet"))
        self.assertIsNone(self.Acesso.gz_paciente_do_token("sessao-celular-antigo"))
        self.assertIn("código do app", troca.revogados)
        self.assertIn("sessões do app (2)", troca.revogados)

    def test_codigo_do_app_espera_7_dias_depois_da_troca(self):
        self._trocar_celular()
        resposta, envios = self._pedir_codigo()
        self.assertTrue(resposta["ok"], "a resposta continua neutra")
        self.assertEqual(envios, 0, "na espera de 7 dias o código do app não sai")
        with freeze_time(fields.Datetime.now() + timedelta(days=8)):
            _resposta, envios = self._pedir_codigo()
        self.assertEqual(envios, 1, "no 8º dia, volta ao normal")

    def test_quem_nao_recebe_mensagens_nao_recebe_o_codigo_do_app(self):
        from .comum import marca_do_servidor
        self.titular.sudo().with_context(gz_falecimento=marca_do_servidor()).write(
            {"falecido": True})
        resposta, envios = self._pedir_codigo()
        self.assertTrue(resposta["ok"])
        self.assertEqual(envios, 0)

    def test_codigo_do_app_sai_normalmente(self):
        """Guarda: sem troca e com mensagens, o código sai."""
        _resposta, envios = self._pedir_codigo()
        self.assertEqual(envios, 1)

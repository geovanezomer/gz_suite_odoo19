# -*- coding: utf-8 -*-
"""O "Contrato de Dependentes" (F14/F15) de ponta a ponta, com os termos REAIS do autoatendimento:
a recepcionista preenche (titular, "Não tem e-mail" com motivo, CEP, UC, fotos pela câmera do
balcão, dependentes com o CPF por idade), revisa e "Salva e envia o link"; o link sai NA HORA para o
celular digitado; a PESSOA abre no celular dela, recebe o código, revisa e assina (a prova jurídica
do autoatendimento: código no aparelho dela, trilha do gz_sign); a tela acompanha ("Não chegou?
Reenviar") e leva a "Conferir e aprovar agora"; a recepcionista aprova (A9). O lead do CRM nasce
como no fluxo normal, com a origem "Recepção" (D-R2).

O WhatsApp é SIMULADO (`_Pagina`)."""
import base64
import re

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica_adesao.tests.test_cadastro_titular import DADOS_TITULAR
from odoo.addons.gz_clinica_adesao.tests.test_conferencia import _cpf
from odoo.addons.gz_clinica_adesao.tests.test_m2_funil_curto import SILENCIO, _M2

from .comum import AREA, ATO, CSRF, NAVEGADOR, jpeg, senha, valor
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

NOVO = AREA + "/contrato/novo"
CPF = "390.533.447-05"
CELULAR = "(48) 99123-4567"
CELULAR_DA_PESSOA = "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 Chrome/126.0 Mobile Safari"


@tagged("post_install", "-at_install", "gz_up_fr2", "gz_portal_recepcao")
class TestR2ContratoDependentes(_M2, HttpCase):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.unidade.write({"gz_rc_ligada": True, "gz_adesao_nome_unidade": "Convsul Teste"})
        self.recep = new_test_user(
            self.env, login="rc_contrato", name="Rosana Contrato",
            groups="base.group_portal,gz_portal_recepcao.group_recepcao_contratos",
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        self._como_recepcionista()

    def _como_recepcionista(self):
        self.authenticate(self.recep.login, senha(self.recep))
        self.opener.headers["User-Agent"] = NAVEGADOR

    def _dados(self, **extra):
        dados = {
            "convenio": str(self.coop.id), "cpf": CPF, "celular": CELULAR,
            "nome": DADOS_TITULAR["nome"], "nascimento": DADOS_TITULAR["nascimento"], "sexo": "M",
            "email": "", "sem_email": "1", "motivo_email": "Idoso, não usa e-mail",
            "cep": DADOS_TITULAR["cep"], "endereco": DADOS_TITULAR["endereco"],
            "numero": DADOS_TITULAR["numero"], "complemento": "", "bairro": DADOS_TITULAR["bairro"],
            "cidade": DADOS_TITULAR["cidade"], "uf": "SC", "uc": "123456789",
            "tipo_documento": "cnh", "revisado": "1",
            "dep_nome": ["Lia Pereira Dias", "Davi Pereira Dias"],
            "dep_data_nascimento": ["2016-05-10", "1999-03-02"],
            "dep_parentesco": ["filho", "filho"], "dep_cpf": ["", _cpf("915851260")],
            "dep_nome_mae": ["Rosa Pereira Dias", "Rosa Pereira Dias"],
            "dep_nome_pai": ["Não declarado", "Não declarado"]}
        dados.update(extra)
        return dados

    def _enviar(self, dados=None, fotos=True, ato=None, **kw):
        html = self.url_open(NOVO).text
        dados = dict(dados if dados is not None else self._dados())
        dados["csrf_token"] = CSRF.search(html).group(1)
        dados["ato"] = ato or ATO.search(html).group(1)
        arquivos = {}
        if fotos:
            arquivos = {"foto_conta": ("conta.jpg", base64.b64decode(jpeg((200, 200, 200))),
                                       "image/jpeg"),
                        "foto_documento": ("doc.jpg", base64.b64decode(jpeg((10, 200, 10))),
                                           "image/jpeg")}
        with mute_logger(*SILENCIO):
            return self.url_open(NOVO, data=dados, files=arquivos or None,
                                 allow_redirects=False, **kw)

    def _pedido(self):
        return self.env["gz.clinica.adesao"].sudo().search([("cpf", "=", "39053344705")],
                                                           order="id desc", limit=1)

    def _assinar_no_celular_da_pessoa(self, pedido):
        """A PESSOA, no celular dela (sem a sessão da recepcionista): o link que chegou no WhatsApp
        dela, o código no celular do pedido, a revisão e a assinatura."""
        textos = [t for f, t in self.enviados if "/adesao/r/" in t and "991234567" in
                  re.sub(r"\D", "", f)]
        self.assertTrue(textos, "o link de assinatura não chegou ao celular digitado")
        link = re.search(r"/adesao/r/\S+", textos[-1]).group(0).rstrip(".")
        self.opener.cookies.clear()
        self.authenticate(None, None)
        self.opener.headers["User-Agent"] = CELULAR_DA_PESSOA
        self.url_open(link)
        x = self._rpc("/adesao/api/pedido/assinar")
        self.assertTrue(x["ok"], x)
        self.assertTrue(self._assinar().get("codigo"), "pede o código no aparelho da pessoa")
        self.assertTrue(self._rpc("/adesao/api/assinar_codigo_enviar")["ok"])
        self.assertTrue(self._rpc("/adesao/api/assinar_codigo", codigo=self._codigo())["ok"])
        r = self._assinar()
        self.assertTrue(r["ok"], r)
        pedido.invalidate_recordset()

    # ── o caminho inteiro ──────────────────────────────────────────────
    def test_contrato_de_dependentes_de_ponta_a_ponta(self):
        resposta = self.url_open(NOVO)
        self.assertEqual(resposta.status_code, 200)
        # obra 0811 (D-V1): a tela é o "Contrato novo"
        self.assertIn("Contrato novo", resposta.text)
        self.assertIn(self.coop.gz_adesao_nome, resposta.text)
        self.assertIn("digite os nomes exatamente como estão no documento", resposta.text)
        self.assertIn("camera=(self)", resposta.headers["Permissions-Policy"])
        # obra 0811 (item 4): o CEP vai pelo servidor — a página não fala com o ViaCEP
        self.assertIn("connect-src 'self';", resposta.headers["Content-Security-Policy"])
        self.assertNotIn("viacep", resposta.headers["Content-Security-Policy"])
        resposta = self._enviar()
        self.assertEqual(resposta.status_code, 303, resposta.text[-1500:])
        pedido = self._pedido()
        self.assertIn("/contrato/%d" % pedido.id, resposta.headers["Location"])
        self.assertEqual(pedido.tipo, "cadastro")
        self.assertEqual(pedido.company_id, self.unidade)
        self.assertEqual(pedido.estado, "aguardando_assinatura")
        self.assertEqual(pedido.celular, "48991234567")
        self.assertTrue(pedido.gz_rc_preenchido)
        self.assertEqual(pedido.t_sem_email_motivo, "Idoso, não usa e-mail")
        self.assertTrue(pedido.foto_conta and pedido.foto_documento)
        self.assertEqual(pedido.tipo_documento, "cnh")
        self.assertFalse(pedido._gz_fotos_faltando())
        self.assertEqual(len(pedido.dependente_ids), 2)
        corpos = " | ".join(pedido.message_ids.mapped(lambda m: m.body or ""))
        self.assertIn("Contrato preenchido pela recepção por Rosana Contrato", corpos)
        self.assertIn("Capturado no balcão por Rosana Contrato", corpos)
        self.assertIn("Sem e-mail: Idoso, não usa e-mail", corpos)
        # a área NUNCA autentica o navegador nem assina
        self.assertFalse(pedido.autenticado_em)
        self.assertFalse(pedido.autenticacao_hash)
        # o lead como o fluxo normal, com a origem "Recepção"
        self.assertTrue(pedido.lead_id)
        self.assertEqual(pedido.lead_id.source_id,
                         self.env.ref("gz_portal_recepcao.utm_origem_recepcao"))
        # o "recebido" sai NA HORA (fora da janela)
        recebido = pedido.envio_ids.filtered(lambda e: e.momento == "recebido")
        self.assertEqual(len(recebido), 1)
        self._rodar_fila()
        recebido.invalidate_recordset()
        self.assertEqual(recebido.estado, "enviado")
        # o acompanhamento
        tela = self.url_open(resposta.headers["Location"]).text
        # FR6 (dono, 24/10): o celular inteiro na área
        self.assertIn("Link enviado para o celular (48) 99123-4567", tela)
        self.assertIn("Não chegou? Reenviar", tela)
        # obra 0811 (UIX §4.3): a volta é a fila onde o pedido está
        self.assertIn('href="/recepcao/contratos?aba=esperando"', tela)
        self.assertIn("Esperando o associado", tela)
        # "Não chegou? Reenviar" (teto de 10 min, D-R3)
        token = CSRF.search(tela).group(1)
        reenvio = self.url_open(AREA + "/pedido/%d/reenviar" % pedido.id, data={
            "csrf_token": token, "ato": ATO.search(tela).group(1), "volta": "contrato"},
            allow_redirects=False)
        self.assertIn("/contrato/%d" % pedido.id, reenvio.headers["Location"])
        self.assertTrue(pedido.envio_ids.filtered(lambda e: e.momento == "assinar"))
        tela = self.url_open(AREA + "/contrato/%d" % pedido.id).text
        segundo = self.url_open(AREA + "/pedido/%d/reenviar" % pedido.id, data={
            "csrf_token": token, "ato": ATO.search(tela).group(1), "volta": "contrato"})
        self.assertIn("há menos de 10 minutos", segundo.text)
        self._rodar_fila()
        # a PESSOA assina no celular dela
        self._assinar_no_celular_da_pessoa(pedido)
        self.assertEqual(pedido.estado, "pendente")
        termo = pedido._gz_termos().filtered(lambda t: t.estado == "assinado")
        self.assertTrue(termo)
        signatario = termo.request_id.signatario_ids.filtered(lambda s: s.state == "assinado")
        self.assertEqual(signatario.autenticacao_previa_metodo, "codigo_whatsapp")
        self.assertEqual(signatario.autenticacao_previa_destino, "****4567")
        # volta a recepcionista: "Conferir e aprovar agora"
        self.opener.cookies.clear()
        self._como_recepcionista()
        situacao = self.url_open(AREA + "/contrato/%d/situacao" % pedido.id).json()
        # FW2: a situação traz também o aviso do último código (o mesmo que a pessoa viu)
        self.assertEqual({k: situacao[k] for k in ("assinou", "conferir")},
                         {"assinou": True, "conferir": True})
        self.assertIn("codigo", situacao)
        tela = self.url_open(AREA + "/contrato/%d" % pedido.id).text
        self.assertIn("assinou!", tela)
        self.assertIn("Conferir e aprovar agora", tela)
        # A9: a recepcionista aprova (inclusive o que ela cadastrou)
        html = self.url_open(AREA + "/pedido/%d" % pedido.id).text
        dados = {"csrf_token": CSRF.search(html).group(1), "ato": ATO.search(html).group(1),
                 "versao": valor(html, "versao"),
                 "uc4": "6789"}
        dados.update({"c%d" % n: "sim" for n in (1, 2, 3, 5, 6)})
        with mute_logger(*SILENCIO):
            aprovado = self.url_open(AREA + "/pedido/%d/aprovar" % pedido.id, data=dados,
                                     allow_redirects=False)
        self.assertIn("aviso=aprovado", aprovado.headers["Location"])
        pedido.invalidate_recordset()
        self.assertEqual(pedido.estado, "concluida")
        self.assertEqual(pedido.lead_id.stage_id, self.env.ref("crm.stage_lead4"))

    def test_o_mesmo_envio_duas_vezes_um_pedido_so(self):
        html = self.url_open(NOVO).text
        ato = ATO.search(html).group(1)
        primeira = self._enviar(ato=ato)
        segunda = self._enviar(ato=ato)
        self.assertEqual(primeira.status_code, 303)
        self.assertEqual(segunda.status_code, 303)
        self.assertEqual(primeira.headers["Location"].split("?")[0],
                         segunda.headers["Location"].split("?")[0])
        self.assertIn("aviso=repetido", segunda.headers["Location"])
        self.assertEqual(self.env["gz.clinica.adesao"].sudo().search_count(
            [("cpf", "=", "39053344705")]), 1)

    def test_regras_do_site_valem_no_balcao(self):
        casos = (
            ({"revisado": ""}, "Revise os dados com a pessoa"),
            ({"sem_email": "", "email": ""}, "Informe o seu e-mail"),
            ({"motivo_email": "não"}, "por que a pessoa não tem e-mail"),
            ({"dep_cpf": ["", ""]}, "a partir de 18 anos, o CPF é obrigatório"),
            ({"nascimento": "2012-01-01"}, "maior de idade"),
            ({"convenio": "999999"}, "Escolha o convênio"),
            ({"cpf": "111.111.111-11"}, "CPF inválido"),
            ({"celular": "(48) 3434-0000"}, "celular com WhatsApp"),
        )
        for extra, esperado in casos:
            with self.subTest(esperado=esperado):
                resposta = self._enviar(self._dados(**extra))
                self.assertEqual(resposta.status_code, 200)
                self.assertIn(esperado, resposta.text)
                # o que foi digitado volta (e as fotos, na página)
                self.assertIn("Carlos Pereira Dias", resposta.text)
        self.assertFalse(self.env["gz.clinica.adesao"].sudo().search_count(
            [("cpf", "=", "39053344705")]), "nada fica pela metade")

    def test_menor_sem_cpf_passa_e_sem_fotos_fica_esperando(self):
        resposta = self._enviar(self._dados(dep_nome=["Lia Pereira Dias"],
                                            dep_data_nascimento=["2016-05-10"],
                                            dep_parentesco=["filho"], dep_cpf=[""],
                                            dep_nome_mae=["Rosa Pereira Dias"],
                                            dep_nome_pai=["Não declarado"]), fotos=False)
        self.assertEqual(resposta.status_code, 303, resposta.text[-800:])
        pedido = self._pedido()
        self.assertEqual(pedido._gz_fotos_faltando(), ["foto_conta", "foto_documento"])
        self.assertFalse(pedido.dependente_ids.cpf)

    def test_cpf_com_cadastro_e_outro_celular_e_recusado(self):
        self.env["res.partner"].create({"name": "Carlos Pereira Dias", "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO,
                                        "vat": CPF, "phone": "+55 48 99700-0000"})
        resposta = self._enviar()
        self.assertIn("já tem cadastro com outro celular (+55 48 99700-0000)", resposta.text)
        self.assertFalse(self._pedido())
        # com o celular do cadastro, segue
        resposta = self._enviar(self._dados(celular="(48) 99700-0000"))
        self.assertEqual(resposta.status_code, 303, resposta.text[-800:])

    def test_titular_ativo_vira_inclusao(self):
        dados = self._dados(cpf=self.titular.vat, celular="(48) 99988-7766")
        resposta = self._enviar(dados, fotos=False)
        self.assertEqual(resposta.status_code, 303, resposta.text[-800:])
        pedido = self.env["gz.clinica.adesao"].sudo().search(
            [("titular_id", "=", self.titular.id)], order="id desc", limit=1)
        self.assertEqual(pedido.tipo, "inclusao")
        self.assertEqual(pedido.titular_vinculo_id, self.vinculo)
        # inclusão sem dependentes: recusada
        resposta = self._enviar(self._dados(cpf=self.titular.vat, celular="(48) 99988-7766",
                                            dep_nome=[], dep_data_nascimento=[], dep_parentesco=[],
                                            dep_cpf=[], dep_nome_mae=[], dep_nome_pai=[]))
        self.assertIn("Já existe um pedido em andamento deste CPF", resposta.text)

    def test_quem_nao_e_da_area_nao_cria_contrato(self):
        self.opener.cookies.clear()
        self.authenticate(None, None)
        resposta = self.url_open(NOVO, allow_redirects=False)
        self.assertIn(resposta.status_code, (302, 303))
        portal = new_test_user(self.env, login="rc_contrato_portal", groups="base.group_portal",
                               company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        self.authenticate(portal.login, senha(portal))
        self.assertEqual(self.url_open(NOVO).status_code, 404)
        self.assertEqual(self.url_open(NOVO, data={"csrf_token": "x"}).status_code, 400)

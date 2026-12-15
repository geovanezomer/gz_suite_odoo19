# -*- coding: utf-8 -*-
"""FF3 (19/10/2026, entrega 1910b): o texto e a lista de dependentes pela rota pública.

* **F2-B4 (a)** — o surrogate solto (categoria Cs, ex. U+D800) chega pelo JSON ("\\ud800"), passava
  pela regra de texto (só o Cc era controle) e o INSERT caía com `UnicodeEncodeError`: erro 500 em
  `/adesao/api/enviar` (mãe, pai e nome do dependente) e em `/adesao/api/pedido/salvar` (até a
  recusa que ecoa o nome caía). Agora é controle: a frase de sempre, sem ecoar o valor.
* **F2-B4 (b)** — `dependentes` que não é lista em `/adesao/api/enviar` (número, verdadeiro) dava
  `TypeError` no `len()` (500); texto e dicionário viravam "dependentes" letra a letra. Agora:
  recusa amigável.
* **F2-I1** — uso privado (Co) sai com os invisíveis; o texto fica na forma composta (NFC).

Rodar: --test-tags gz_up_ff3
"""
import json
from unittest.mock import patch

from odoo.tests import HttpCase, TransactionCase, tagged

from .test_adesao import CPF_TITULAR
from .test_edicao import ENVIAR_TERMO, ENVIO, _Base, _codigo_do_texto
from .test_f1_filiacao import ligar_filiacao_obrigatoria
from .test_jornada import NAVEGADOR, _Jornada, _pessoa

SURROGATE = chr(0xD800)
MAE, PAI = "Rosália Aparecida Vieira", "Joaquim Baltazar Vieira"
LISTA_ILEGIVEL = "Não foi possível ler a lista de dependentes"


def _resposta(caso, url, **params):
    """A resposta inteira da rota JSON-RPC: (status, corpo). Um erro 500 vem como página do
    werkzeug (não é JSON) ou com "error" no corpo."""
    r = caso.url_open(url, data=json.dumps({"jsonrpc": "2.0", "method": "call", "params": params}),
                      headers={"Content-Type": "application/json"})
    try:
        corpo = r.json()
    except ValueError:
        corpo = {"_nao_json": r.text[:200]}
    return r.status_code, corpo


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ff3")
class TestFF3TextoNaRota(TransactionCase):
    """A regra do servidor da página (`_gz_validar`, chamada pelo envio e pela alteração)."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.Linha = self.env["gz.clinica.adesao.dependente"]
        ligar_filiacao_obrigatoria(self.env)   # FL1: a 1910b, com a chave da unidade ligada

    def _validar(self, **extra):
        return self.Linha._gz_validar(dict({
            "nome": "Ana  Lima", "data_nascimento": "2015-01-01", "parentesco": "filho",
            "nome_mae": MAE, "nome_pai": PAI}, **extra))

    def test_surrogate_e_controle(self):
        for campo, mensagem in (("nome_mae", "Confira o nome da mãe de Ana Lima."),
                                ("nome_pai", "Confira o nome do pai de Ana Lima.")):
            with self.subTest(campo=campo):
                vals, erro = self._validar(**{campo: "Maria %s Silva" % SURROGATE})
                self.assertIsNone(vals)
                self.assertEqual(erro, mensagem)
        vals, erro = self._validar(nome="Ana %s Lima" % SURROGATE)
        self.assertIsNone(vals)
        self.assertEqual(erro, "Informe o nome completo do dependente.", "sem ecoar o nome")

    def test_uso_privado_sai_e_o_texto_fica_composto(self):
        vals, erro = self._validar(nome="Ana%s Lima" % chr(0xE000),
                                   nome_mae="Jose%sfa Vieira%s" % (chr(0x0301), chr(0xF0001)),
                                   nome_pai="Joaquim%s Vieira" % chr(0x10FFFD))
        self.assertFalse(erro)
        self.assertEqual(vals["nome"], "Ana Lima")
        self.assertEqual(vals["nome_mae"], "Jos%sfa Vieira" % chr(0xE9))
        self.assertEqual(vals["nome_pai"], "Joaquim Vieira")
        vals, erro = self._validar(nome_mae=chr(0xE000) * 4)
        self.assertIsNone(vals)
        self.assertIn("Informe o nome da mãe de Ana Lima", erro, "só uso privado = não informado")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ff3")
class TestFF3EnvioPelaPagina(HttpCase, _Jornada):
    """O envio pela rota pública (o caminho do auditor, `t_05`): sem erro 500, nada gravado."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar_jornada()
        self.opener.headers["User-Agent"] = NAVEGADOR
        ligar_filiacao_obrigatoria(self.env)   # FL1: a 1910b, com a chave da unidade ligada
        for url, params in (("/adesao/api/identificar", {"cpf": CPF_TITULAR,
                                                          "convenio_id": self.coop.id}),
                            ("/adesao/api/celular", {"email": "titular.fw2@example.com"})):
            self.assertTrue(_resposta(self, url, **params)[1]["result"]["ok"], url)
        self.assertTrue(_resposta(self, "/adesao/api/codigo",
                                  codigo=self._codigo())[1]["result"]["ok"])

    def _linhas(self):
        return self.env["gz.clinica.adesao.dependente"].sudo().search_count([])

    def test_surrogate_na_filiacao_e_no_nome_sem_erro_500(self):
        antes = self._linhas()
        for dependente, mensagem in (
                (dict(_pessoa("Ana Souza Lima"), nome_mae="Maria %s Silva" % SURROGATE),
                 "Confira o nome da mãe de Ana Souza Lima."),
                (dict(_pessoa("Ana Souza Lima"), nome_pai="%sJoaquim Vieira" % SURROGATE),
                 "Confira o nome do pai de Ana Souza Lima."),
                (dict(_pessoa("x"), nome="Ana %s Souza Lima" % SURROGATE),
                 "Informe o nome completo do dependente.")):
            with self.subTest(dependente=ascii({k: dependente[k] for k in
                                                ("nome", "nome_mae", "nome_pai")})):
                status, corpo = _resposta(self, "/adesao/api/enviar", aceite=True,
                                          dependentes=[dependente])
                self.assertEqual(status, 200, corpo)
                self.assertNotIn("error", corpo, "erro do servidor (500)")
                self.assertNotIn("_nao_json", corpo, "página de erro do servidor (500)")
                self.assertFalse(corpo["result"]["ok"])
                self.assertEqual(corpo["result"]["erro"], mensagem)
        self.env.invalidate_all()
        self.assertEqual(self._linhas(), antes, "nada foi gravado")

    def test_dependentes_que_nao_e_lista_sem_erro_500(self):
        antes = self._linhas()
        for valor in (3, True, "Ana Souza Lima", {"nome": "Ana Souza Lima"}):
            with self.subTest(dependentes=valor):
                status, corpo = _resposta(self, "/adesao/api/enviar", aceite=True,
                                          dependentes=valor)
                self.assertEqual(status, 200, corpo)
                self.assertNotIn("error", corpo, "erro do servidor (500)")
                self.assertNotIn("_nao_json", corpo, "página de erro do servidor (500)")
                self.assertFalse(corpo["result"]["ok"])
                self.assertIn(LISTA_ILEGIVEL, corpo["result"]["erro"])
        self.env.invalidate_all()
        self.assertEqual(self._linhas(), antes)
        # A lista de verdade continua passando.
        status, corpo = _resposta(self, "/adesao/api/enviar", aceite=True,
                                  dependentes=[_pessoa("Ana Souza Lima")])
        self.assertTrue(corpo["result"]["ok"], corpo)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ff3")
class TestFF3AlteracaoPelaPagina(HttpCase, _Base):
    """A alteração do pedido (`/adesao/api/pedido/salvar`, `t_06`): o surrogate no nome dava 500
    — até a recusa que ecoa o nome caía."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.opener.headers["User-Agent"] = NAVEGADOR
        self.titular, self.vinculo = self._cenario(self.env)
        self.coop = self.vinculo.convenio_id
        ligar_filiacao_obrigatoria(self.env)   # FL1: a 1910b, com a chave da unidade ligada
        self.enviados = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source=None, **_kw:
                      self.enviados.append((fone, texto)) or {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)
        termo = patch(ENVIAR_TERMO, return_value=None)
        termo.start()
        self.addCleanup(termo.stop)

    def test_surrogate_no_nome_sem_erro_500(self):
        adesao = self.env["gz.clinica.adesao"].sudo().create({
            "titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
            "convenio_id": self.coop.id, "cpf": "52998224725", "estado": "identificada",
            "celular": "48999887766", "company_id": self.env.company.id})
        adesao._gz_incluir([_pessoa("Ana Souza Lima")])
        self.assertTrue(_resposta(self, "/adesao/api/identificar", cpf=CPF_TITULAR,
                                  convenio_id=self.coop.id)[1]["result"]["em_curso"])
        self.assertTrue(_resposta(self, "/adesao/api/pedido/codigo_enviar")[1]["result"]["ok"])
        info = _resposta(self, "/adesao/api/pedido/codigo",
                         codigo=_codigo_do_texto(self.enviados[-1][1]))[1]["result"]
        self.assertTrue(info["ok"], info)
        linha = info["pedidos"][0]
        for campo, mensagem in (("nome", "Informe o nome completo do dependente."),
                                ("nome_mae", "Confira o nome da mãe de Ana Souza Lima.")):
            with self.subTest(campo=campo):
                dependente = dict(_pessoa("Ana Souza Lima"), id=linha["id"])
                dependente[campo] = "Ana %s Souza Lima" % SURROGATE
                status, corpo = _resposta(self, "/adesao/api/pedido/salvar", aceite=True,
                                          dependentes=[dependente])
                self.assertEqual(status, 200, corpo)
                self.assertNotIn("error", corpo, "erro do servidor (500)")
                self.assertNotIn("_nao_json", corpo, "página de erro do servidor (500)")
                self.assertFalse(corpo["result"]["ok"])
                self.assertEqual(corpo["result"]["erro"], mensagem)
        self.env.invalidate_all()
        self.assertEqual(adesao.dependente_ids.mapped("nome"), ["Ana Souza Lima"],
                         "a linha não muda nas recusas")

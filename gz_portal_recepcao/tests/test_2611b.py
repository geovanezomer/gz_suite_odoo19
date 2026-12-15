# -*- coding: utf-8 -*-
"""2611b — onda A do conselho de 02/11 (2ª rodada), com as decisões do dono.

* a conferência da inclusão tem UM item (nomes e nascimentos); "CPF em outra família" e "pedido
  repetido" o servidor já barra; a coluna das fotos não aparece na inclusão;
* o CPF que é TITULAR de contrato ativo ganha, em "Resolver antes de aprovar", o caminho: o aviso
  com os dependentes dele, o atalho para "Exclusão ou cancelamento" e, depois, a inclusão;
* item 7 do MD: a requisição que começou antes da troca de unidade e terminou depois não desfaz a
  troca (nem recria a sessão velha, nem manda o cookie dela de volta).

Vermelhos contra `entrega-2611a`: o Aprovar pedia o `c2`; a página da inclusão tinha "Este pedido
não tem fotos"; o titular ativo não tinha caminho; a requisição atrasada devolvia a unidade velha."""
import time
from unittest.mock import patch


import odoo
from odoo.tests import HttpCase, tagged
from odoo.tests.common import HOST

from odoo.addons.gz_clinica_adesao.tests.test_conferencia import so_digitos
from odoo.addons.gz_clinica.tests.fabrica import cpf as _cpf

from .comum import AREA, CenarioRecepcao
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO


@tagged("post_install", "-at_install", "gz_up_2611b", "gz_portal_recepcao")
class Test2611bInclusao(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls._montar_recepcao()

    def setUp(self):
        super().setUp()
        self.recep1 = self.recep[self.u1.id]
        self.d1 = self.dados[self.u1.id]
        self.inc = self.d1["conferir"]
        self.inc.sudo().primeiro_envio_em = self.inc.enviada_em
        self._entrar(self.recep1)

    def _pagina(self, pedido):
        return AREA + "/pedido/%d" % pedido.id

    def test_inclusao_aprova_com_um_item(self):
        html = self.url_open(self._pagina(self.inc)).text
        self.assertIn("Conferi com atenção o nome, a idade e o CPF de cada dependente", html)
        self.assertNotIn('name="c2"', html)
        self.assertNotIn("CPF em outra família, pedido repetido", html)
        resposta = self._ato(self._pagina(self.inc) + "/aprovar", {"c1": "sim"},
                             self._pagina(self.inc))
        self.assertEqual(resposta.status_code, 303, self._erros(resposta.text))
        self.inc.invalidate_recordset()
        self.assertEqual(self.inc.estado, "concluida")

    def test_inclusao_sem_a_coluna_das_fotos(self):
        html = self.url_open(self._pagina(self.inc)).text
        self.assertNotIn("Este pedido não tem fotos", html)
        self.assertNotIn('class="gz-fotos"', html)
        cadastro = self.url_open(self._pagina(self.d1["conferir_cadastro"])).text
        self.assertIn('class="gz-fotos"', cadastro, "o cadastro continua com as fotos")

    def test_titular_ativo_recebe_o_caminho_do_cancelamento(self):
        coop = self.d1["coop"]
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        pessoa = self.env["res.partner"].create({
            "name": "Hugo Titular Prado", "is_paciente": True, "vat": _cpf("714348801"),
            "data_nascimento": "1990-01-01"})
        Vinculo.create({"paciente_id": pessoa.id, "convenio_id": coop.id,
                        "numero_identificacao": "UC-HUGO-1"})
        filha = self.env["res.partner"].create({"name": "Iris Prado", "is_paciente": True,
                                                "data_nascimento": NASCIMENTO_ADULTO})
        Vinculo.create({"paciente_id": filha.id, "convenio_id": coop.id,
                        "tipo_titularidade": "dependente", "titular_id": pessoa.id,
                        "numero_identificacao": "UC-HUGO-1"})
        linha = self.env["gz.clinica.adesao.dependente"].sudo().create({
            "adesao_id": self.inc.id, "nome": pessoa.name, "cpf": so_digitos(pessoa.vat),
            "data_nascimento": pessoa.data_nascimento, "sexo": "M", "parentesco": "conjuge",
            "situacao": "conferencia",
            "motivo": "Já existe um paciente com este CPF: a recepção confere."})
        html = self.url_open(self._pagina(self.inc)).text
        self.assertIn("já é titular do contrato da UC UC-HUGO-1", html)
        self.assertIn("Iris Prado", html)
        # OP (25/11): o caminho do cancelamento é o "Alterar dependentes ou editar contrato"
        self.assertIn('href="/recepcao/contratos/alterar"', html)
        self.assertNotIn("/usar_cadastro/%d" % linha.id, html)
        self.assertIn("/tirar/%d" % linha.id, html)


@tagged("post_install", "-at_install", "gz_up_2611b", "gz_portal_recepcao")
class Test2611bSessao(CenarioRecepcao, HttpCase):
    """Item 7 do MD: a corrida montada sem sorte. A requisição "atrasada" leu a sessão (unidade
    ALF) antes da troca para BRV; a troca roda inteira (e troca o `session_id`); a atrasada termina
    depois, com a marca de uso vencida (ela grava a sessão)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls._montar_recepcao()

    def _sid(self):
        return self.opener.cookies["session_id"]

    def test_requisicao_atrasada_nao_desfaz_a_troca_de_unidade(self):
        store = odoo.http.root.session_store
        self._entrar(self.recep_12)
        self._escolher(self.u1)
        velho = self._sid()
        atrasada = store.get(velho)
        self.assertEqual(atrasada["gz_rc"]["u"], self.u1.id)
        atrasada["gz_rc_ultimo"] = time.time() - 60       # a marca de uso vai ser regravada
        self._escolher(self.u2)
        novo = self._sid()
        self.assertNotEqual(novo, velho, "a troca de unidade troca a sessão")
        self.assertEqual(store.get(novo)["gz_rc"]["u"], self.u2.id)
        original = store.get
        servida = []

        def get(sid):
            if sid == velho and not servida:
                servida.append(sid)
                return atrasada               # o que a requisição atrasada leu ANTES da troca
            return original(sid)

        # a outra aba manda o cookie velho (a requisição saiu antes da troca)
        guardado = self.opener.cookies.copy()
        self.opener.cookies.set("session_id", velho, domain=HOST, path="/")
        try:
            with patch.object(store, "get", side_effect=get):
                resposta = self.url_open(AREA, allow_redirects=False)
        finally:
            self.opener.cookies = guardado
        self.assertEqual(resposta.status_code, 200, "a atrasada entrou como a recepcionista")
        self.assertTrue(servida, "a requisição atrasada não usou a sessão velha")
        voltou = "session_id=%s" % velho in resposta.headers.get("Set-Cookie", "")
        self.assertFalse(voltou, "a resposta atrasada mandou o cookie da sessão velha de volta")
        self.assertIsNone(original(velho).get("uid"), "a sessão velha foi recriada no disco")
        self.assertEqual(original(novo)["gz_rc"]["u"], self.u2.id, "a troca se desfez")

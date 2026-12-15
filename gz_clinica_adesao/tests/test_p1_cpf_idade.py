# -*- coding: utf-8 -*-
"""FP1/F7 (P1 da Gestão de Contratos, 22/10/2026): o CPF do DEPENDENTE por idade no site.

Decisão do dono (F7): na tela, o nascimento antes do CPF; a partir de 18 anos o CPF é
obrigatório; abaixo, opcional, com a dica discreta "Costuma estar na certidão de nascimento.". O
titular continua sempre com CPF. A idade é contada na data da UNIDADE do pedido (o fuso da
empresa), nunca na do servidor (UTC: perto da meia-noite já é o dia seguinte) nem na do aparelho.
Dois menores sem CPF não são "o mesmo CPF". A regra vale no servidor — no envio e na alteração
(`_gz_validar_dependentes_do_site`, a mesma) — e na tela (o tour).

Vermelhos (falham na `n67`, onde o CPF é obrigatório para todos e a data é a do servidor):
test_menor_sem_cpf_passa, test_dois_menores_sem_cpf_nao_sao_o_mesmo_cpf,
test_idade_pela_data_da_unidade, test_nascimento_no_futuro_pela_data_da_unidade,
test_alteracao_aceita_menor_sem_cpf, test_info_da_pagina_traz_a_data_da_unidade, o tour
(TestP1CpfIdadeTela) e test_titular_continua_com_cpf_obrigatorio (pelo ponto único do H2, que a
`n67` não tem). Guardas: o maior sem CPF, o CPF repetido e o CPF do titular continuam recusados.
"""
import odoo.tests

from odoo.exceptions import UserError
from odoo.tests import HttpCase, TransactionCase, tagged
from odoo.tests.common import freeze_time
from odoo.tools import mute_logger

from .test_adesao import _Base
from odoo.addons.gz_clinica.tests.fabrica import cpf_do_nome as cpf_de_teste
from .test_jornada import _Jornada, _pessoa
from .test_m2_funil_curto import SILENCIO, _M2Tour

FUSO = "America/Sao_Paulo"
#: 22h30 de 21/10/2026 em São Paulo = 01h30 de 22/10/2026 em UTC (o servidor)
NOITE_LOCAL = "2026-10-22 01:30:00"


def _dep(nome, nascimento, cpf=""):
    return {"nome": nome, "data_nascimento": nascimento, "parentesco": "filho", "sexo": "F",
            "cpf": cpf, "nome_mae": "Mãe de Teste Souza", "nome_pai": "Pai de Teste Souza"}


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fp1")
class TestP1CpfIdade(TransactionCase, _Base):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.titular, self.vinculo = self._cenario(self.env)
        self.unidade = self.vinculo.convenio_id.convenio_company_id
        self.unidade.partner_id.tz = FUSO
        self.pedido = self.env["gz.clinica.adesao"].sudo().create({
            "titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
            "convenio_id": self.vinculo.convenio_id.id, "company_id": self.unidade.id,
            "cpf": "52998224725", "tipo": "inclusao", "estado": "identificada"})

    def _validar(self, dependentes):
        # o servidor (e o usuário público) em UTC: a data do pedido é a da unidade
        return self.pedido.with_context(tz="UTC")._gz_validar_dependentes_do_site(dependentes)

    def test_menor_sem_cpf_passa(self):
        [(_d, vals)] = self._validar([_dep("Lia Souza Lima", "2016-05-10")])
        self.assertFalse(vals["cpf"])
        self.assertEqual(vals["nome"], "Lia Souza Lima")

    def test_maior_sem_cpf_continua_recusado(self):
        with self.assertRaisesRegex(UserError, "Informe o CPF de Rui Souza Lima"):
            self._validar([_dep("Rui Souza Lima", "1990-01-01")])
        with self.assertRaisesRegex(UserError, "CPF inválido"):
            self._validar([_dep("Lia Souza Lima", "2016-05-10", cpf="111.222.333-44")])

    def test_dois_menores_sem_cpf_nao_sao_o_mesmo_cpf(self):
        resultado = self._validar([_dep("Lia Souza Lima", "2016-05-10"),
                                   _dep("Davi Souza Lima", "2019-02-03")])
        self.assertEqual([v["nome"] for _d, v in resultado], ["Lia Souza Lima", "Davi Souza Lima"])

    def test_cpf_repetido_e_do_titular_continuam_recusados(self):
        cpf = cpf_de_teste("Lia Souza Lima")
        with self.assertRaisesRegex(UserError, "mesmo CPF aparece em dois dependentes"):
            self._validar([_dep("Lia Souza Lima", "2016-05-10", cpf),
                           _dep("Davi Souza Lima", "2019-02-03", cpf)])
        with self.assertRaisesRegex(UserError, "mesmo do titular"):
            self._validar([_dep("Lia Souza Lima", "2016-05-10", "529.982.247-25")])

    def test_idade_pela_data_da_unidade(self):
        """22h30 de 21/10 na unidade (01h30 de 22/10 em UTC): quem nasceu em 22/10/2008 ainda tem
        17 anos ali — CPF opcional; quem nasceu em 21/10/2008 já tem 18 — CPF obrigatório."""
        with freeze_time(NOITE_LOCAL):
            [(_d, vals)] = self._validar([_dep("Lia Souza Lima", "2008-10-22")])
            self.assertFalse(vals["cpf"])
            with self.assertRaisesRegex(UserError, "Informe o CPF de Rui Souza Lima"):
                self._validar([_dep("Rui Souza Lima", "2008-10-21")])

    def test_nascimento_no_futuro_pela_data_da_unidade(self):
        """Na unidade ainda é 21/10: nascido em 22/10 é data no futuro (o servidor já está em 22/10)."""
        with freeze_time(NOITE_LOCAL):
            with self.assertRaisesRegex(UserError, "Data de nascimento inválida"):
                self._validar([_dep("Lia Souza Lima", "2026-10-22", cpf_de_teste("Lia Souza Lima"))])

    def test_info_da_pagina_traz_a_data_da_unidade(self):
        with freeze_time(NOITE_LOCAL):
            info = self.pedido.with_context(tz="UTC")._gz_info_formulario()
        self.assertEqual(info["hoje"], "2026-10-21")
        self.assertEqual(info["idade_cpf"], 18)

    def test_titular_continua_com_cpf_obrigatorio(self):
        resultado = self.env["gz.clinica.adesao"]._gz_pedido_novo(
            "", self.vinculo.convenio_id, self.unidade)
        self.assertIn("CPF inválido", resultado["erro"])
        self.assertFalse(resultado["adesao"])


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fp1")
class TestP1CpfIdadeAlteracao(TransactionCase, _Jornada):
    """A alteração do pedido (o mesmo caminho do site) aceita o menor sem CPF e recusa o maior."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar_jornada()

    def test_alteracao_aceita_menor_sem_cpf(self):
        adesao = self._enviado(pessoas=[_pessoa("Ana Souza Lima")])
        linha = adesao.dependente_ids[:1]
        pagina = linha._gz_para_pagina()
        pagina.pop("foto", None)                 # sem foto nova: fica a que estava
        lista = [pagina, _dep("Davi Souza Lima", "2019-02-03")]
        resultado = adesao._gz_salvar_edicao(lista, aceite=True)
        self.assertTrue(resultado["mudou"], resultado)
        davi = adesao.dependente_ids.filtered(lambda l: l.nome == "Davi Souza Lima")
        self.assertTrue(davi)
        self.assertFalse(davi.cpf)
        with self.assertRaisesRegex(UserError, "Informe o CPF de Rui Souza Lima"):
            adesao._gz_salvar_edicao(lista + [_dep("Rui Souza Lima", "1990-01-01")], aceite=True)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fp1", "gz_up_fw2")
class TestP1CpfIdadeTela(_M2Tour, HttpCase):
    """O tour no celular: nascimento antes do CPF; maior → obrigatório; menor → "CPF (opcional)"
    com a dica; o menor sem CPF chega à T5 (o servidor aceitou)."""
    browser_size = "390x844"
    touch_enabled = True

    @odoo.tests.no_retry
    def test_cpf_do_dependente_por_idade_na_tela(self):
        with mute_logger(*SILENCIO):
            self.start_tour("/adesao", "gz_adesao_cpf_idade", timeout=240)
        adesao = self._adesao()
        self.assertEqual(adesao.tipo, "cadastro")
        # FW2: o e-mail do titular veio da T2 (celular e e-mail), pelos dois canais
        self.assertEqual(adesao.sudo().email_codigo, "carlos.dias@example.com")
        [linha] = adesao.dependente_ids
        self.assertEqual(linha.nome, "Lia Pereira Dias")
        self.assertFalse(linha.cpf)

# -*- coding: utf-8 -*-
"""Obra ARQ, F2 (15/12/2026): o que a FÁBRICA da família (`tests/fabrica.py`) garante.

São as promessas de que os testes da suíte dependem — e o ponto único onde a próxima regra da
família (o motor, F3) se ajusta. Vermelho na 19.0.85.13.0: `gz_clinica.tests.fabrica` não existia.

Rodar: --test-tags gz_f2_fabrica
"""
from datetime import date

from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_base.hoje import hoje as hoje_da_unidade

from ..models.contato import cpf_valido
from ..models.vinculo_titular_adulto import IDADE_ADULTO
from . import fabrica
from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_f2_fabrica", "gz_clinica")
class TestFabricaDaFamilia(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": False})
        cls.hoje = hoje_da_unidade(cls.env)

    def test_pessoa_nasce_adulta_pela_regra_da_producao(self):
        """A idade padrão passa da idade mínima de titular da PRODUÇÃO (importada, não copiada)."""
        self.assertGreater(fabrica.IDADE_ADULTA, IDADE_ADULTO)
        pessoa = fabrica.pessoa(self.env, "Adulta F2")
        self.assertEqual(pessoa.data_nascimento, fabrica.NASCIMENTO_ADULTO)
        self.assertTrue(pessoa.is_paciente)
        self.assertIsNone(self.env["gz.clinica.paciente.convenio"]._gz_exigir_titular_adulto(
            pessoa, self.env.company))
        self.assertFalse(fabrica.pessoa(self.env, "Sem data F2", idade=None).data_nascimento)
        self.assertEqual(fabrica.pessoa(self.env, "Criança F2", idade=8).data_nascimento,
                         date(date.today().year - 8, 1, 1))
        # o `_gz_paciente` da base dos testes é a fábrica
        self.assertEqual(self._gz_paciente("Pela base F2").data_nascimento,
                         fabrica.NASCIMENTO_ADULTO)

    def test_borda_da_idade_e_a_da_regra(self):
        """`nascimento_na_borda`: "fez 18 hoje" passa, "faz 18 amanhã" não — com a regra real."""
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        hoje = fabrica.nascimento_na_borda(self.hoje)
        amanha = fabrica.nascimento_na_borda(self.hoje, dias=1)
        self.assertIsNone(Vinculo._gz_exigir_titular_adulto(
            fabrica.pessoa(self.env, "Fez hoje F2", data_nascimento=hoje), self.env.company))
        with self.assertRaisesRegex(Exception, "tem %d anos" % (IDADE_ADULTO - 1)):
            Vinculo._gz_exigir_titular_adulto(
                fabrica.pessoa(self.env, "Faz amanhã F2", data_nascimento=amanha),
                self.env.company)

    def test_cpf_e_valido_para_a_producao_e_igual_as_copias_de_antes(self):
        for base in ("411222333", 741000001, 9, "000000001"):
            with self.subTest(base=base):
                self.assertTrue(cpf_valido(fabrica.cpf(base)))
                self.assertEqual(fabrica.cpf_digitos(base),
                                 "".join(c for c in fabrica.cpf(base) if c.isdigit()))
        self.assertEqual(fabrica.cpf("529982247"), "529.982.247-25")   # o CPF fixo dos testes
        self.assertEqual(fabrica.cpf_do_nome("Ana  Lima"), fabrica.cpf_do_nome("ana lima"))
        self.assertTrue(fabrica.cpf_do_nome("Ana Lima").startswith("9"))
        self.assertTrue(cpf_valido(fabrica.cpf_do_nome("Ana Lima")))

    def test_familia_pronta(self):
        fam = fabrica.familia(self.env, n_dependentes=2, plano={"trocas_max": 0},
                              dependente_idade=8)
        self.assertEqual(fam.vinculo.tipo_titularidade, "titular")
        self.assertTrue(fam.vinculo.ativo)
        self.assertEqual(len(fam.vinculos_dependentes), 2)
        self.assertEqual(set(fam.vinculos_dependentes.mapped("tipo_titularidade")), {"dependente"})
        self.assertEqual(fam.vinculos_dependentes.titular_id, fam.titular)
        self.assertEqual(set(fam.vinculos.mapped("numero_identificacao")),
                         {fam.vinculo.numero_identificacao})
        self.assertEqual(fam.plano.convenio_id, fam.convenio)
        self.assertEqual(fam.plano.trocas_max, 0)
        self.assertEqual(fam.vinculo.plano_id, fam.plano, "o plano vigente é o da família")
        self.assertEqual(fam.dependentes.mapped("data_nascimento"),
                         [date(date.today().year - 8, 1, 1)] * 2)

    def test_familia_da_unidade_e_sem_plano(self):
        unidade = self.env["res.company"].create({"name": "Unidade F2"})
        fam = fabrica.familia(self.env, n_dependentes=0, empresa=unidade, plano=False)
        self.assertEqual(fam.convenio.convenio_company_id, unidade)
        self.assertFalse(fam.plano)
        self.assertFalse(fam.vinculos_dependentes)

    def test_um_ponto_so_grava_o_vinculo(self):
        """Todo vínculo da fábrica passa por `fabrica.vinculo` (o ponto que a E1 troca pelo motor)."""
        gravados = []
        original = fabrica.vinculo

        def espiao(env, vals):
            gravados.append(vals.get("tipo_titularidade", "titular"))
            return original(env, vals)
        self.patch(fabrica, "vinculo", espiao)
        fabrica.familia(self.env, n_dependentes=1)
        self.assertEqual(gravados, ["titular", "dependente"])

    def test_incluir_pela_primitiva(self):
        fam = fabrica.familia(self.env, n_dependentes=0)
        novos = fabrica.incluir(fam.vinculo, [{"nome": "Bia Incluída F2", "sexo": "F",
                                               "data_nascimento": fabrica.nascimento(8)}],
                                ativo=False)
        self.assertEqual(len(novos), 1)
        self.assertFalse(novos.ativo, "aguardando aprovação")
        self.assertEqual(novos.titular_id, fam.titular)


@tagged("post_install", "-at_install", "gz_f2_fabrica", "gz_clinica")
class TestFabricaForaDaBase(TransactionCase):
    """A fábrica não depende da base dos testes (`GzClinicaTestCase`): serve a qualquer classe."""

    def test_funciona_num_transaction_case_comum(self):
        self.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": False})
        fam = fabrica.familia(self.env, n_dependentes=1)
        self.assertTrue(fam.vinculo.ativo and fam.vinculos_dependentes.ativo)

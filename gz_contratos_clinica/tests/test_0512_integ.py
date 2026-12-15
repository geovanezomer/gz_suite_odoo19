# -*- coding: utf-8 -*-
"""Obra 0512 (família e contrato), frente INTEGRAÇÃO — o termo depois da regra do dependente.

* Q48 (P0): a "idade máxima do dependente" saiu do plano (`gz_clinica`). O Anexo II e os dados do
  texto (`_gz_dados_extras`) liam `plano.idade_max_dependente`: com o núcleo novo, NENHUM termo era
  gerado (AttributeError). Agora a chave `plano.idade_maxima` não existe mais (nenhum modelo
  publicado a usa — conferido no banco da produção, 05/12) e o termo nasce. Vermelho contra o
  `gz_contratos_clinica` 19.0.2.31.0 sobre o núcleo 19.0.85.9.0: AttributeError ao gerar o PDF.
* Q49: a escolha de quem assina fica no `_gz_termo_assinante` (o balcão põe a marca do servidor);
  a constante de calendário da D4(a) saiu (`test_o2c_termos`).

Rodar: --test-tags gz_0512_integ
"""
from odoo.tests import tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_termos import _ligar_termos


@tagged("post_install", "-at_install", "gz_0512_integ", "gz_contratos_clinica")
class TestQ48TermoSemIdadeMaxima(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": False})
        cls.convenio = cls.env["res.partner"].create({
            "name": "Convênio Q48 Termo", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 30.0, "valor_dependente": 10.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano Q48", "convenio_id": cls.convenio.id, "vigencia_inicio": "2020-01-01",
            "dependentes_max": 4, "trocas_max": 2, "trocas_periodo_meses": 12})

    def test_o_termo_de_adesao_nasce_e_o_anexo_nao_fala_de_idade(self):
        titular = self._gz_paciente("Titular Q48 Termo", vat="529.982.247-25",
                                    email="q48@termo.test")
        vinculo = self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "Q48-UC"})
        termo = self.env["gz.contrato"].search([("vinculo_id", "=", vinculo.id),
                                                ("efeito", "=", "adesao")])
        self.assertEqual(len(termo), 1, "o termo de adesão nasce")
        self.assertNotIn("idade_maxima", termo._gz_dados()["plano"])
        anexo = str(termo._gz_anexo_condicoes_plano())
        self.assertIn("Limite de dependentes", anexo)
        self.assertNotIn("Idade", anexo)
        termo.sudo().action_gerar_documento()
        self.assertTrue(termo.pdf, "o PDF é gerado (antes: AttributeError da idade máxima)")

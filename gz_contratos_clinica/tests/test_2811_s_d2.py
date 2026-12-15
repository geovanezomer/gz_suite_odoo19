# -*- coding: utf-8 -*-
"""Obra 2811, frente D2 (segunda leva): o termo com taxa zero e a chave dormente D4(a).

* Taxas zero (dono, 28/11): taxa de adesão e de inclusão = 0 em todos os planos. O termo não pode
  dizer "Taxas: adesão R$ 0,00; inclusão de dependente R$ 0,00": a linha diz "sem taxa", e a frase
  que só existe para cobrar a taxa de inclusão some. Os três jeitos de escrever a taxa são os dos
  modelos publicados na produção (conferidos pelo MCP em 28/11) e os do modelo semeado.
* F4.3 (ENG-8): o ramo D4(a) deste módulo (o termo de exclusão assinado pelo próprio dependente)
  tem data de decisão; depois dela o teste de guarda fica vermelho.

Vermelho no código antigo (a0d3e60): o termo sai com "R$ 0,00", o texto auxiliar e a constante da
data não existem.
"""
import datetime

from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_termos import _ligar_termos

#: os trechos dos modelos publicados na produção (versões 1, 10 e 12 a 29, 28/11/2026)
PROD_ADESAO = ("<div><strong>* Taxas:</strong> adesão R$ {{ plano.taxa_adesao }}; inclusão de "
               "dependente R$ {{ plano.taxa_inclusao }}.</div>")
PROD_INCLUSAO_V1 = ("<div>a partir do próximo vencimento. Taxa por inclusão: R$ "
                    "{{ plano.taxa_inclusao }} por dependente.</div><div><br></div>")
PROD_INCLUSAO_V2 = ("<p>acrescenta R$ {{ plano.mensalidade_dependente }} à mensalidade. Taxa por "
                    "inclusão: R$ {{ plano.taxa_inclusao }} por dependente. Com esta inclusão, o "
                    "titular</p>")


@tagged("post_install", "-at_install", "gz_s_d2", "gz_contratos_clinica")
class TestS2811TaxaZeroNoTexto(TransactionCase):
    """O texto do modelo, antes de renderizar."""

    def _sem_taxa(self, html, adesao, inclusao):
        from odoo.addons.gz_contratos_clinica.models.contrato_clinica import texto_sem_taxa_zero
        return str(texto_sem_taxa_zero(html, adesao, inclusao))

    def test_as_duas_zero_a_linha_diz_sem_taxa(self):
        texto = self._sem_taxa(PROD_ADESAO, 0.0, 0.0)
        self.assertEqual(texto, "<div><strong>* Taxas:</strong> sem taxa de adesão nem de "
                                "inclusão de dependente.</div>")
        self.assertNotIn("R$", texto)

    def test_inclusao_zero_a_frase_da_taxa_some(self):
        self.assertEqual(self._sem_taxa(PROD_INCLUSAO_V1, 0.0, 0.0),
                         "<div>a partir do próximo vencimento. </div><div><br></div>")
        texto = self._sem_taxa(PROD_INCLUSAO_V2, 0.0, 0.0)
        self.assertEqual(texto, "<p>acrescenta R$ {{ plano.mensalidade_dependente }} à "
                                "mensalidade. Com esta inclusão, o titular</p>",
                         "o outro R$ (a mensalidade) fica")

    def test_so_uma_zero(self):
        self.assertEqual(self._sem_taxa(PROD_ADESAO, 0.0, 15.0),
                         "<div><strong>* Taxas:</strong> adesão sem taxa; inclusão de dependente "
                         "R$ {{ plano.taxa_inclusao }}.</div>")
        self.assertEqual(self._sem_taxa(PROD_ADESAO, 50.0, 0.0),
                         "<div><strong>* Taxas:</strong> adesão R$ {{ plano.taxa_adesao }}; "
                         "inclusão de dependente sem taxa.</div>")

    def test_com_taxa_o_texto_volta_igual(self):
        for html in (PROD_ADESAO, PROD_INCLUSAO_V1, PROD_INCLUSAO_V2):
            self.assertEqual(self._sem_taxa(html, 50.0, 15.0), html)


@tagged("post_install", "-at_install", "gz_s_d2", "gz_contratos_clinica")
class TestS2811TaxaZeroNoTermo(GzClinicaTestCase):
    """O termo de adesão de verdade (modelo semeado e anexo das condições do plano)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        _ligar_termos(cls.env)
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa D2 taxas", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 36.0})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano D2 taxas", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 10, "trocas_periodo_meses": 12,
            "dependentes_max": 5, "taxa_adesao": 0.0, "taxa_inclusao_dependente": 0.0})

    def _termo(self, cpf, nome):
        titular = self._gz_paciente(nome, vat=cpf, email="%s@d2.test" % cpf[:3])
        vinculo = self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-D2-%s" % cpf[:3]})
        termo = self.env["gz.contrato"].sudo().search([
            ("vinculo_id", "=", vinculo.id),
            ("tipo_id", "=", self.env.ref("gz_contratos_clinica.tipo_termo_adesao").id)])
        self.assertEqual(len(termo), 1)
        self.assertEqual(termo.vinculo_id.plano_id, self.plano)
        return termo

    def test_taxa_zero_sem_r_zero_no_termo_e_no_anexo(self):
        termo = self._termo("529.982.247-25", "Titular D2 Sem Taxa")
        corpo = str(termo._gz_renderizar(termo.versao_id.corpo))
        self.assertIn("sem taxa de adesão nem de inclusão de dependente", corpo)
        self.assertNotIn("R$ 0,00", corpo)
        anexo = str(termo._gz_anexo_condicoes_plano())
        self.assertIn("Taxa de adesão</td><td>sem taxa", anexo)
        self.assertIn("Taxa por inclusão</td><td>sem taxa", anexo)
        self.assertNotIn("R$ 0,00", anexo)

    def test_com_taxa_o_valor_aparece(self):
        self.plano.write({"taxa_adesao": 50.0, "taxa_inclusao_dependente": 15.0})
        termo = self._termo("111.444.777-35", "Titular D2 Com Taxa")
        corpo = str(termo._gz_renderizar(termo.versao_id.corpo))
        self.assertIn("adesão R$ 50,00; inclusão de dependente R$ 15,00", corpo)
        anexo = str(termo._gz_anexo_condicoes_plano())
        self.assertIn("Taxa de adesão</td><td>R$ 50,00", anexo)
        self.assertIn("Taxa por inclusão</td><td>R$ 15,00", anexo)


@tagged("post_install", "-at_install", "gz_s_d2", "gz_contratos_clinica")
class TestS2811ChaveDormenteD4a(TransactionCase):
    """F4.3 (ENG-8): data de decisão do ramo D4(a). Guarda de calendário, não de comportamento."""

    def test_d4a_tem_data_de_decisao(self):
        from odoo.addons.gz_contratos_clinica.models import termos
        self.assertEqual(termos.D4A_DECIDIR_ATE, datetime.date(2026, 12, 28))
        self.assertLessEqual(
            datetime.date.today(), termos.D4A_DECIDIR_ATE,
            "D4(a) (termo de exclusão assinado pelo próprio dependente, `_gz_termo_assinante`, "
            "chave `gz_saida_dependente_pelo_proprio`) passou de %s: decida: ligar ou remover o "
            "ramo" % termos.D4A_DECIDIR_ATE.strftime("%d/%m/%Y"))

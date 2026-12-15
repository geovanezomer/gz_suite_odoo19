# -*- coding: utf-8 -*-
"""FR4 (22/10/2026; F5 e A4 da Gestão de Contratos): o termo aditivo de TROCA DE UC.

O aditivo com o bloco `uc` sai para assinatura como os outros; assinado, o efeito do `gz_clinica`
passa a família para a UC nova. A UC nova que já é de OUTRA família é recusada AO CRIAR o pedido de
assinatura (`_gz_validar_efeito_aditivo`): o termo não chega ao celular do titular.

Vermelhos (falham na tag `r3`: a validação não conferia a UC e o efeito a ignorava): os dois.
"""
from odoo.tests import tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_termos import _ligar_termos


@tagged("post_install", "-at_install", "gz_up_fr4")
class TestFR4TrocaUCTermo(GzClinicaTestCase):
    """O cenário do FR3 (titular com a adesão assinada, UC "UC-ADIT")."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Contrato = cls.env["gz.contrato"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (troca de UC)", "is_company": True, "is_convenio": True,
            # onda 1 (P1): a chave da UC ("um titular por UC") só existe no convênio por UC
            "is_cooperativa": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano troca de UC", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 10, "permanencia_meses": 12,
            "trocas_periodo_meses": 12, "dependentes_max": 5})

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente("Titular Troca UC", vat="529.982.247-25",
                                         email="t@troca.test", street="Rua Velha, 10")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-ADIT"})
        self.Contrato._cron_gz_termos_enviar()
        self.adesao = self.Contrato.search([("vinculo_id", "=", self.v_tit.id)], limit=1)
        self.adesao.request_id.signatario_ids._gz_registrar_assinatura(aceite="T")

    def _troca(self, para="99887766"):
        resumo = [{"quem": "Titular", "rotulo": "UC (conta de luz)", "antes": "UC-ADIT",
                   "depois": para}]
        return self.v_tit._gz_termo_aditivo(
            {"titular": {}, "uc": {"de": "UC-ADIT", "para": para}, "rotulos": ["UC"]}, resumo,
            original=self.adesao)

    def test_troca_de_uc_sai_e_ao_assinar_muda_a_familia(self):
        aditivo = self._troca()
        self.Contrato._cron_gz_termos_enviar()
        self.assertEqual(aditivo.estado, "em_assinatura", aditivo.envio_erro)
        self.assertIn("99887766", str(aditivo.anexos_renderizados))
        aditivo.request_id.signatario_ids._gz_registrar_assinatura(aceite="T")
        self.assertEqual(aditivo.efeito_estado, "executado", aditivo.efeito_mensagem)
        self.v_tit.invalidate_recordset()
        self.assertEqual(self.v_tit.numero_identificacao, "99887766")

    def test_uc_de_outra_familia_nao_sai_para_assinatura(self):
        outro = self._gz_paciente("Outra Família UC")
        self.Vinculo.create({"paciente_id": outro.id, "convenio_id": self.convenio.id,
                             "numero_identificacao": "9988-7766"})
        aditivo = self._troca()
        self.Contrato._cron_gz_termos_enviar()
        self.assertNotEqual(aditivo.estado, "em_assinatura")
        self.assertIn("já tem um titular ativo", aditivo.envio_erro or "")

    def test_texto_cita_o_original_e_termina_com_demais_condicoes(self):
        """R4b (decisão do dono): o aditivo cita o termo anterior por número e data, diz o que muda
        (Anexo I; na troca de UC, a nova autorização de débito) e termina com "Demais condições do
        termo original mantidas."."""
        import re
        aditivo = self._troca()
        self.Contrato._cron_gz_termos_enviar()
        corpo = str(aditivo.corpo_renderizado)
        anexos = str(aditivo.anexos_renderizados)
        self.assertIn(self.adesao.name, corpo)
        data = (self.adesao.data_assinatura or self.adesao.create_date).strftime("%d/%m/%Y")
        self.assertIn(data, corpo)
        self.assertIn("autoriza o débito da mensalidade", anexos)
        self.assertIn("99887766", anexos)
        texto = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", corpo + " " + anexos)).strip()
        self.assertTrue(texto.endswith("Demais condições do termo original mantidas."), texto[-200:])

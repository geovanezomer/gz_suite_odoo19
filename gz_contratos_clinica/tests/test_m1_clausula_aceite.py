# -*- coding: utf-8 -*-
"""FM1 (21/10/2026, pacote 2110a): cláusula de aceite eletrônico nos termos de adesão e inclusão.

Decisão m, condição 5: com a assinatura pelo código do início do atendimento, o termo diz que "As
partes reconhecem a validade da assinatura eletrônica realizada por confirmação de código enviado
ao celular do signatário, nos termos do art. 10, §2º, da MP 2.200-2/2001." (texto padrão, a
validar pelo jurídico). O texto mora na versão do modelo do termo (configurável); versão publicada
não muda — a cláusula entra numa versão nova, publicada, com os mesmos anexos.

Vermelhos contra `k4`. Rodar: --test-tags gz_up_fm1
"""
import importlib.util
import pathlib

from odoo.tests import tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase
from odoo.addons.gz_contratos_clinica.tests.test_termos import _ligar_termos

CLAUSULA = ("As partes reconhecem a validade da assinatura eletrônica realizada por confirmação de "
            "código enviado ao celular do signatário, nos termos do art. 10, §2º, da MP "
            "2.200-2/2001.")
MIGRACAO = (pathlib.Path(__file__).parents[1] / "migrations" / "19.0.2.16.0"
            / "post-10-clausula-aceite.py")


def _migracao():
    spec = importlib.util.spec_from_file_location("gz_m1_clausula_aceite", MIGRACAO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@tagged("post_install", "-at_install", "gz_termos", "gz_up_fm1")
class TestClausulaAceiteEletronico(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        cls.Modelo = cls.env["gz.contrato.modelo"]
        cls.Versao = cls.env["gz.contrato.modelo.versao"]
        cls.icp = cls.env["ir.config_parameter"].sudo()
        # Os termos semeados já com a cláusula (a migração fez isso na base atualizada): os testes
        # abaixo partem dela, cada um com o seu modelo.
        cls.Modelo._gz_garantir_clausula_aceite()

    def _modelo(self, evento, corpo, rascunho=None):
        modelo = self.Modelo.create({
            "name": "Termo M1 %s" % evento,
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_%s" % evento).id})
        v1 = self.Versao.create({"modelo_id": modelo.id, "numero": 1, "corpo": corpo,
                                 "anexo_ids": [(0, 0, {"titulo": "Anexo I", "corpo": "<p>A</p>"})]})
        v1.action_publicar()
        if rascunho:
            self.Versao.create({"modelo_id": modelo.id, "numero": 2, "corpo": rascunho})
        self.icp.set_param("gz_termos.%s_modelo_id" % evento, str(modelo.id))
        return modelo, v1

    def test_termos_da_clinica_com_a_clausula(self):
        for evento in ("adesao", "inclusao"):
            modelo = self.env.ref("gz_contratos_clinica.modelo_termo_%s" % evento)
            modelo.invalidate_recordset(["versao_atual_id"])
            self.assertIn(CLAUSULA, str(modelo.versao_atual_id.corpo), evento)
        for evento in ("exclusao", "cancelamento"):
            modelo = self.env.ref("gz_contratos_clinica.modelo_termo_%s" % evento)
            self.assertNotIn("2.200-2", str(modelo.versao_atual_id.corpo), evento)
        self.assertFalse(self.Modelo._gz_garantir_clausula_aceite(), "idempotente")

    def test_versao_nova_publicada_antes_do_local_e_data(self):
        corpo = ("<h2>Termo</h2><p>Condições.</p>"
                 "<p>{{ empresa.cidade }}, {{ data_documento }}.</p>")
        modelo, v1 = self._modelo("adesao", corpo)
        novas = self.Modelo._gz_garantir_clausula_aceite()
        self.assertEqual(len(novas), 1)
        nova = novas
        self.assertEqual((nova.modelo_id, nova.numero, nova.estado), (modelo, 2, "publicada"))
        modelo.invalidate_recordset(["versao_atual_id"])
        self.assertEqual(modelo.versao_atual_id, nova)
        texto = str(nova.corpo)
        self.assertIn(CLAUSULA, texto)
        self.assertLess(texto.index("Condições"), texto.index("2.200-2"))
        self.assertLess(texto.index("2.200-2"), texto.index("data_documento"))
        self.assertEqual(nova.anexo_ids.mapped("titulo"), ["Anexo I"], "os mesmos anexos")
        self.assertNotIn("2.200-2", str(v1.corpo), "a versão publicada não muda")
        self.assertFalse(self.Modelo._gz_garantir_clausula_aceite(), "idempotente")

    def test_sem_paragrafo_de_data_vai_no_fim_e_o_rascunho_recebe(self):
        modelo, v1 = self._modelo("inclusao", "<p>Inclusão de dependente.</p>",
                                  rascunho="<p>Rascunho do cliente.</p>")
        rascunho = modelo.versao_ids.filtered(lambda v: v.estado == "rascunho")
        nova = self.Modelo._gz_garantir_clausula_aceite()
        self.assertEqual(nova.numero, 3)
        self.assertTrue(str(nova.corpo).rstrip().endswith("2.200-2/2001.</p>"))
        self.assertIn(CLAUSULA, str(rascunho.corpo), "publicado depois, o rascunho não a perde")
        self.assertEqual(rascunho.estado, "rascunho")

    def test_texto_do_cliente_que_ja_tem_a_clausula_nao_muda(self):
        modelo, v1 = self._modelo(
            "adesao", "<p>Valem as assinaturas da MP 2.200-2/2001, como as partes combinaram.</p>")
        self.assertFalse(self.Modelo._gz_garantir_clausula_aceite())
        modelo.invalidate_recordset(["versao_atual_id"])
        self.assertEqual(modelo.versao_atual_id, v1)

    def test_migracao_publica_a_versao_com_a_clausula(self):
        modelo, _v1 = self._modelo("inclusao", "<p>Texto.</p><p>{{ data_documento }}</p>")
        _migracao().migrate(self.env.cr, "19.0.2.15.0")
        modelo.invalidate_recordset(["versao_atual_id"])
        self.assertEqual(modelo.versao_atual_id.numero, 2)
        self.assertIn(CLAUSULA, str(modelo.versao_atual_id.corpo))
        _migracao().migrate(self.env.cr, None)          # instalação nova: nada a fazer

    def test_termos_gerados_trazem_a_clausula(self):
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        Contrato = self.env["gz.contrato"]
        convenio = self.env["res.partner"].create({
            "name": "Cooperativa (M1)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano M1", "convenio_id": convenio.id, "vigencia_inicio": "2020-01-01",
            "trocas_max": 10, "trocas_periodo_meses": 12, "dependentes_max": 5})
        titular = self._gz_paciente("Titular M1", vat="529.982.247-25", email="t.m1@example.com")
        v_tit = Vinculo.create({"paciente_id": titular.id, "convenio_id": convenio.id,
                                "numero_identificacao": "UC-M1"})
        Contrato._cron_gz_termos_enviar()
        Vinculo.create({"paciente_id": self._gz_paciente("Dep M1").id,
                        "convenio_id": convenio.id, "tipo_titularidade": "dependente",
                        "titular_id": titular.id, "numero_identificacao": "UC-M1"})
        for evento in ("adesao", "inclusao"):
            termo = Contrato.search([
                ("tipo_id", "=", self.env.ref("gz_contratos_clinica.tipo_termo_%s" % evento).id),
                ("vinculo_id", "=", v_tit.id)])
            self.assertEqual(len(termo), 1, evento)
            if not termo.corpo_renderizado:
                termo.action_gerar_documento()
            self.assertIn(CLAUSULA, str(termo.corpo_renderizado), evento)

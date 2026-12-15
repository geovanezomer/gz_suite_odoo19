# -*- coding: utf-8 -*-
"""O2C (onda 2 do ciclo do contrato): os termos de "Mudar de titular" (P2) e da saída do
dependente que vira titular (D4a), pelos caminhos de termo que já existem (`_gz_termo_novo` no
`create`/`write` do vínculo; `_gz_termo_criar`).

* Mudar de titular: o termo de INCLUSÃO nasce na família NOVA (contratante = o novo titular), e a
  janela S8 promete esse termo só quando ele vai nascer.
* Saída assinada pelo próprio dependente (obra 0512, Q49 — era a D4(a), com chave): com a marca do
  servidor o termo de EXCLUSÃO é do próprio dependente; sem ela, nenhum termo em nome dele.

Vermelhos no main 64d70ca (não havia `gz_mudar_titular` nem `gz_sair_para_ser_titular`).
Etiqueta `gz_o2c`."""
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_termos import _ligar_termos

CPF_MAE = "529.982.247-25"
CPF_PAI = "168.995.350-09"
CPF_FILHA = "111.444.777-35"


@tagged("post_install", "-at_install", "gz_o2c")
class TestO2cTermos(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": False})
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Contrato = cls.env["gz.contrato"]
        Partner = cls.env["res.partner"]
        cls.conv_a = Partner.create({"name": "Convênio A O2C Termo", "is_company": True,
                                     "is_convenio": True, "valor_mensalidade": 30.0})
        cls.conv_b = Partner.create({"name": "Convênio B O2C Termo", "is_company": True,
                                     "is_convenio": True, "valor_mensalidade": 40.0})
        for conv in (cls.conv_a, cls.conv_b):
            cls.env["gz.clinica.plano.comercial"].create({
                "name": "Plano %s" % conv.name, "convenio_id": conv.id,
                "vigencia_inicio": "2020-01-01", "trocas_max": 2, "trocas_periodo_meses": 12,
                "dependentes_max": 5, "taxa_inclusao_dependente": 15.0})
        cls.recepcao = new_test_user(cls.env, login="o2c_termo_recepcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor = new_test_user(cls.env, login="o2c_termo_gestor",
                                   groups="base.group_user,gz_clinica.group_gestor")

    def setUp(self):
        super().setUp()
        self.mae = self._gz_paciente("Mãe O2C Termo", vat=CPF_MAE, email="mae@o2c.test")
        self.pai = self._gz_paciente("Pai O2C Termo", vat=CPF_PAI, email="pai@o2c.test")
        self.v_mae = self.Vinculo.create({"paciente_id": self.mae.id,
                                          "convenio_id": self.conv_a.id,
                                          "numero_identificacao": "O2CT-A"})
        self.v_pai = self.Vinculo.create({"paciente_id": self.pai.id,
                                          "convenio_id": self.conv_b.id,
                                          "numero_identificacao": "O2CT-B"})
        # os termos de adesão saem da fila (senão o dependente novo entra no termo de adesão
        # ainda pendente — "família nova recebe um termo só", `_gz_termo_criar`)
        self.Contrato._cron_gz_termos_enviar()
        self.filha = self._gz_paciente(
            "Filha O2C Termo", vat=CPF_FILHA, email="filha@o2c.test",
            data_nascimento=self.hoje - relativedelta(years=22))
        self.v_filha = self.Vinculo.create({
            "paciente_id": self.filha.id, "convenio_id": self.conv_a.id,
            "tipo_titularidade": "dependente", "titular_id": self.mae.id,
            "numero_identificacao": "O2CT-A"})

    def _termos_de(self, vinculo, efeito):
        return self.Contrato.search([("dependente_vinculo_ids", "in", vinculo.ids),
                                     ("efeito", "=", efeito)])

    def test_mudar_de_titular_gera_o_termo_de_inclusao_na_familia_nova(self):
        previa = self.v_filha.with_user(self.recepcao).gz_mudar_titular_previa(self.v_pai)
        self.assertIn("Pai O2C Termo assina o termo de inclusão", previa["texto"])
        novo = self.v_filha.with_user(self.recepcao).gz_mudar_titular(self.v_pai)
        termo = self._termos_de(novo, "inclusao")
        self.assertEqual(len(termo), 1, "o termo de inclusão da família nova")
        self.assertEqual(termo.vinculo_id, self.v_pai)
        self.assertEqual(termo.parte_ids.filtered(lambda p: p.papel == "contratante").partner_id,
                         self.pai, "quem assina é o novo titular")

    def test_janela_promete_o_termo_mesmo_com_envio_desligado(self):
        """Q53 (correção 1 da obra 0512; antes: "não promete o termo desligado"): no "Mudar de
        titular" o termo da família nova nasce SEMPRE que há modelo — a prévia o promete e o ato
        o cria, com o envio automático de inclusão desligado."""
        self.env["ir.config_parameter"].sudo().set_param("gz_termos.inclusao_auto", "False")
        previa = self.v_filha.with_user(self.recepcao).gz_mudar_titular_previa(self.v_pai)
        self.assertIn("Pai O2C Termo assina o termo de inclusão", previa["texto"])
        novo = self.v_filha.with_user(self.recepcao).gz_mudar_titular(self.v_pai)
        termo = self._termos_de(novo, "inclusao")
        self.assertEqual(len(termo), 1)
        self.assertEqual(termo.parte_ids.filtered(lambda p: p.papel == "contratante").partner_id,
                         self.pai)

    def test_sem_modelo_nao_promete_nem_cria_termo(self):
        """Guarda: sem modelo de inclusão escolhido, nada é prometido nem criado."""
        self.env["ir.config_parameter"].sudo().set_param("gz_termos.inclusao_modelo_id", "0")
        previa = self.v_filha.gz_mudar_titular_previa(self.v_pai)
        self.assertNotIn("assina o termo", previa["texto"])

    def test_q49_com_a_marca_do_servidor_o_termo_de_saida_e_do_proprio_dependente(self):
        """Obra 0512 (Q49; era a D4(a), que dependia da chave da empresa): o termo de exclusão
        gerado com a marca do servidor `gz_saida_assina_dependente` (o balcão, "Sair do convênio
        (assinado por ele)") é assinado pelo próprio dependente — sem chave nenhuma."""
        self.assertNotIn("gz_saida_dependente_pelo_proprio", self.env["res.company"]._fields)
        termo = self.v_filha.sudo().with_context(
            gz_saida_assina_dependente=MARCA)._gz_termo_novo("exclusao", forcar=True)
        self.assertEqual(len(termo), 1)
        self.assertEqual(termo.parte_ids.filtered(lambda p: p.papel == "contratante").partner_id,
                         self.filha, "quem assina a saída é o próprio dependente")
        # assinado, o registro diz quem assinou de fato (não "o titular")
        self.Contrato._cron_gz_termos_enviar()
        self.assertEqual(termo.estado, "em_assinatura", termo.envio_erro)
        termo.request_id.signatario_ids._gz_registrar_assinatura(aceite="T")
        self.assertEqual(termo.estado, "assinado")
        notas = " ".join(str(b) for b in self.filha.sudo().message_ids.mapped("body"))
        self.assertIn("assinado pelo próprio dependente, Filha O2C Termo", notas)
        self.assertNotIn("%s assinado pelo titular" % termo.name, notas)

    def test_q49_marca_forjada_pelo_cliente_nao_troca_quem_assina(self):
        """A marca vinda do cliente (`True`, não a sentinela) não vale: o termo é do titular."""
        termo = self.v_filha.sudo().with_context(
            gz_saida_assina_dependente=True)._gz_termo_novo("exclusao", forcar=True)
        self.assertEqual(termo.parte_ids.filtered(lambda p: p.papel == "contratante").partner_id,
                         self.mae)

    def test_virar_titular_nada_em_nome_do_dependente(self):
        self.v_filha.with_user(self.recepcao).gz_sair_para_ser_titular()
        termos = self._termos_de(self.v_filha, "exclusao")
        self.assertFalse(termos.parte_ids.filtered(lambda p: p.partner_id == self.filha),
                         "o termo de exclusão (se houver) é do titular")

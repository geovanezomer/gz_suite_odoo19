# -*- coding: utf-8 -*-
"""FR4 (22/10/2026; F5 e A4 da Gestão de Contratos): a TROCA DE UC pelo termo aditivo.

O aditivo assinado com o bloco `uc` passa a família INTEIRA (titular, dependentes ativos e os que
aguardam aprovação) para a UC nova, de uma vez, SEM multa, sem readesão, sem evento de saída e
entrada e sem reiniciar a permanência nem o prazo de uso (A4). Recusa a UC de outra família ativa do
mesmo convênio e a troca cujo "de" já não é a UC do contrato. Por RPC, nada.

Vermelhos (falham na tag `r3`: o bloco `uc` era ignorado e `gz_uc_em_outra_familia` não existia):
todos menos `test_rpc_nao_troca_uc` (guarda).

Onda 1 (P1, 24/11/2026): os convênios do teste são cooperativas (a chave da UC só existe no
convênio por UC, como os cinco de produção) e, pela D11 do dono, a UC com titular em OUTRO convênio
deixou de ser recusada (só o alerta); a UC da linha só muda pelo caminho de sistema (S5).
"""
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase, marca_do_servidor


@tagged("post_install", "-at_install", "gz_up_fr4")
class TestFR4TrocaUC(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.convenio = cls.env["res.partner"].create({
            "name": "Convênio Troca UC (fr4)", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.outro_convenio = cls.env["res.partner"].create({
            "name": "Outro convênio (fr4)", "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 36.0})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família 12 meses (fr4)", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "proporcional", "multa_percentual": 100.0,
            "trocas_max": 20, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0})
        cls.recepcao = new_test_user(cls.env, login="fr4_recepcao_uc",
                                     groups="base.group_user,gz_clinica.group_recepcao")

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente("Marina Troca Lima", phone="48999990000")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "123.456-7",
            "data_adesao": self.hoje - relativedelta(months=3)})
        self.v_tit.gz_registrar_aceite("presencial", "termo de teste FR4")
        self.v_dep = self.Vinculo.create({
            "paciente_id": self._gz_paciente("Lia Troca Lima", data_nascimento="2016-05-10").id,
            "convenio_id": self.convenio.id, "tipo_titularidade": "dependente",
            "titular_id": self.titular.id, "numero_identificacao": "123.456-7"})

    def _troca(self, de="123.456-7", para="998877-6"):
        return {"uc": {"de": de, "para": para}, "rotulos": ["UC"]}

    def test_troca_a_familia_inteira_sem_multa_nem_permanencia_nova(self):
        uc_nova = self.env["gz.clinica.uc"].create({"numero": "998.877-6",
                                                     "cooperativa_id": self.convenio.id})
        antes = (self.v_tit.data_adesao, self.v_tit.data_inicio_contrato, self.v_tit.plano_id,
                 self.v_tit.gz_permanencia_ate, self.v_tit.aceite_estado,
                 self.v_tit.aceite_evidencia, self.v_dep.data_adesao)
        multa = self.v_tit.gz_calcular_multa()
        eventos = self.Evento.search_count([("titular_id", "=", self.titular.id)])
        self.assertTrue(self.v_tit.gz_aplicar_aditivo(self._troca(), evidencia="TADIT/0009"))
        (self.v_tit | self.v_dep).invalidate_recordset()
        for vinculo in self.v_tit | self.v_dep:
            self.assertEqual(vinculo.numero_identificacao, "998.877-6", "a UC da lista importada")
            self.assertEqual(vinculo.uc_id, uc_nova)
            self.assertTrue(vinculo.ativo)
        self.assertEqual((self.v_tit.data_adesao, self.v_tit.data_inicio_contrato,
                          self.v_tit.plano_id, self.v_tit.gz_permanencia_ate,
                          self.v_tit.aceite_estado, self.v_tit.aceite_evidencia,
                          self.v_dep.data_adesao), antes,
                         "A4: adesão, início, plano, permanência, prazo de uso e aceite iguais")
        self.assertEqual(self.v_tit.gz_calcular_multa(), multa, "sem multa nova")
        novos = self.Evento.search([("titular_id", "=", self.titular.id)], order="id")[eventos:]
        self.assertEqual(novos.mapped("tipo"), ["aditivo"],
                         "só o evento do aditivo: nada de cancelamento, multa, readesão, saída")
        self.assertIn("UC 123.456-7 → 998877-6", novos.motivo)
        self.assertIn("TADIT/0009", novos.motivo)
        notas = " ".join(self.titular.message_ids.mapped(lambda m: m.body or ""))
        self.assertIn("Aditivo ao contrato", notas)

    def test_uc_sem_cadastro_na_lista_fica_so_o_numero(self):
        antiga = self.env["gz.clinica.uc"].create({"numero": "123.456-7",
                                                   "cooperativa_id": self.convenio.id})
        # o cenário (a UC da lista já ligada): pelo caminho de sistema — a ficha não troca (S5)
        (self.v_tit | self.v_dep).sudo().with_context(
            gz_transferencia=marca_do_servidor()).write({"uc_id": antiga.id})
        self.v_tit.gz_aplicar_aditivo(self._troca(para="5544-3"))
        for vinculo in self.v_tit | self.v_dep:
            self.assertEqual(vinculo.numero_identificacao, "5544-3")
            self.assertFalse(vinculo.uc_id, "nunca fica apontando a UC antiga")

    def test_dependente_aguardando_aprovacao_tambem_muda(self):
        pendente = self.Vinculo.create({
            "paciente_id": self._gz_paciente("Davi Troca Lima", data_nascimento="2018-01-01").id,
            "convenio_id": self.convenio.id, "tipo_titularidade": "dependente",
            "titular_id": self.titular.id, "numero_identificacao": "123.456-7", "ativo": False})
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET aguardando_aprovacao = TRUE "
                            "WHERE id = %s", (pendente.id,))
        pendente.invalidate_recordset()
        self.v_tit.gz_aplicar_aditivo(self._troca())
        pendente.invalidate_recordset()
        self.assertEqual(pendente.numero_identificacao, "998877-6")
        self.assertFalse(pendente.ativo, "a troca não ativa ninguém")

    def test_uc_de_outra_familia_e_de_antes_recusadas(self):
        outro = self._gz_paciente("Outro Titular Troca")
        self.Vinculo.create({"paciente_id": outro.id, "convenio_id": self.convenio.id,
                             "numero_identificacao": "99887-76"})
        self.assertTrue(self.v_tit.gz_uc_em_outra_familia("998.877-6"),
                        "pelos dígitos, qualquer formato")
        with self.assertRaisesRegex(UserError, "já tem um titular ativo"):
            self.v_tit.gz_aplicar_aditivo(self._troca())
        # a UC da PRÓPRIA família não é "de outra"; a de outro convênio também não
        self.assertFalse(self.v_tit.gz_uc_em_outra_familia("123.456-7"))
        self.Vinculo.create({"paciente_id": self._gz_paciente("Terceiro Troca").id,
                             "convenio_id": self.outro_convenio.id,
                             "numero_identificacao": "5544-3"})
        self.assertFalse(self.v_tit.gz_uc_em_outra_familia("5544-3"))
        # D11 (onda 1; era R4-B1): em OUTRO convênio a UC não é recusada — só o alerta
        self.assertFalse(self.v_tit.gz_uc_em_outra_familia("5544-3", qualquer_convenio=True))
        # a UC do contrato mudou no meio do caminho (alguém trocou no Odoo)
        with self.assertRaisesRegex(UserError, "mudou desde que este aditivo"):
            self.v_tit.gz_aplicar_aditivo(self._troca(de="000.111-2", para="5544-4"))
        with self.assertRaisesRegex(UserError, "igual à de hoje"):
            self.v_tit.gz_aplicar_aditivo(self._troca(para="1234567"))
        with self.assertRaisesRegex(UserError, "de 4 a 20 números"):
            self.v_tit.gz_aplicar_aditivo(self._troca(para="12"))
        with self.assertRaisesRegex(UserError, "incompleto"):
            self.v_tit.gz_aplicar_aditivo({"uc": {"de": "123.456-7", "para": "5544-3",
                                                  "uc_id": 1}})
        self.v_tit.invalidate_recordset()
        self.assertEqual(self.v_tit.numero_identificacao, "123.456-7", "nada mudou")

    def test_rpc_nao_troca_uc(self):
        """Guarda: os métodos são privados (o `call_kw` recusa)."""
        from odoo.service.model import call_kw
        for metodo, args in (("gz_aplicar_aditivo", [self._troca()]),
                             ("gz_uc_em_outra_familia", ["998877-6"])):
            with self.assertRaises(AccessError):
                call_kw(self.Vinculo.with_user(self.recepcao), metodo, [self.v_tit.ids] + args, {})
        self.assertEqual(self.v_tit.numero_identificacao, "123.456-7")

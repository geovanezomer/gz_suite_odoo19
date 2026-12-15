# -*- coding: utf-8 -*-
"""Obra ARQ, F3 — E2 (regras transversais) e as regras da sabatina do dono (06/12/2026), dentro da
regra única do núcleo (o motor lê a mesma).

Vermelhos no código antigo (`obra0512a` + F2):
* D8/R1 — a multa às 23h30 da unidade com o usuário em UTC: o antigo usava o dia do USUÁRIO
  (`context_today`) e perdia o último mês;
* S1 — troca acima do limite: o antigo RECUSAVA ("vaga(s) de substituição"); agora entra a mais,
  com a taxa de inclusão;
* S2/S7/S2c/S10/S6/S2g — a multa própria do dependente (com a cláusula, S9): o antigo não tinha
  `_gz_tem_clausula_multa_dependente` (o `patch` cai) nem `gz_multa_por_pessoa`;
* S3 — as consultas marcadas de quem sai ficam sem convênio (particular): o antigo as deixava no
  convênio;
* a palavra é "troca" nas prévias (o antigo dizia "substituição").
"""
import datetime as dt

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.gz_base.tests.relogio import relogio

from . import fabrica
from .comum import GzClinicaTestCase


class _BaseSabatina(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.unidade = cls.env["res.company"].create({
            "name": "Unidade F3 Sabatina", "currency_id": cls.env.company.currency_id.id,
            "country_id": cls.env.company.country_id.id})
        cls.env.user.company_ids |= cls.unidade
        cls.env["account.chart.template"].try_loading(
            "generic_coa", company=cls.unidade, install_demo=False)
        cls.produto = cls.env["product.product"].create({
            "name": "Taxas do contrato (F3)", "type": "service", "list_price": 0.0})
        cls.convenio = fabrica.convenio(cls.env, "Convênio F3 Sabatina", 30.0, 15.0,
                                        convenio_company_id=cls.unidade.id)
        cls.plano = fabrica.plano(
            cls.env, cls.convenio, "Plano F3 Sabatina", permanencia_meses=6,
            multa_modelo="proporcional", multa_percentual=100.0, trocas_max=1,
            trocas_periodo_meses=12, taxa_inclusao_dependente=10.0, cobrar_taxas_em="recepcao",
            produto_taxa_id=cls.produto.id)
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]

    def _hoje(self):
        return self.unidade._gz_hoje()

    def _familia(self, meses=2, n=1):
        return fabrica.familia(self.env, n_dependentes=n, convenio=self.convenio,
                               plano=self.plano, nome="F3 S %s" % meses,
                               data_adesao=self._hoje() - relativedelta(months=meses))

    def _com_clausula(self):
        """S9: o dependente entrou por termo cuja versão tem a cláusula (o módulo dos termos
        responde; aqui, o despacho do núcleo diz que sim)."""
        self.patch(type(self.env["gz.clinica.paciente.convenio"]),
                   "_gz_tem_clausula_multa_dependente", lambda self: True)

    def _multas(self, vinculo):
        return self.Evento.search([("vinculo_id", "=", vinculo.id), ("tipo", "=", "multa")])


@tagged("post_install", "-at_install", "gz_f3", "gz_f3_sabatina")
class TestF3RegrasTransversais(_BaseSabatina):

    def test_d8_multa_no_dia_da_unidade_as_23h30(self):
        """R1: às 23h30 da unidade (02h30 UTC do dia seguinte), com o usuário em UTC, a multa é a
        do dia da UNIDADE — falta 1 mês para a permanência acabar."""
        amanha = self._hoje() + relativedelta(days=1)
        fam = fabrica.familia(self.env, n_dependentes=2, convenio=self.convenio,
                              plano=self.plano, nome="F3 D8",
                              data_adesao=amanha - relativedelta(months=6))
        fam.vinculo.gz_registrar_aceite("presencial", "termo de teste F3")
        tit = fam.vinculo.with_context(tz="UTC")
        with relogio(self._hoje(), dt.time(23, 30), env=self.env, empresa=self.unidade):
            self.assertEqual(tit.gz_calcular_multa(), (60.0, 1))

    def test_s1_troca_acima_do_limite_entra_com_a_taxa(self):
        """S1: o plano permite 1 troca; a família já usou. Quem entra no lugar de quem saiu NÃO é
        recusado: entra a mais (não gasta troca) e paga a taxa de inclusão."""
        fam = self._familia(n=2)
        fam.vinculos_dependentes[0].write({"ativo": False})
        primeira = fabrica.dependente(self.env, fam.vinculo, nome="Troca 1 F3")
        self.assertTrue(primeira.evento_ids.filtered(lambda e: e.tipo == "inclusao").eh_troca)
        fam.vinculos_dependentes[1].write({"ativo": False})
        previa = fam.vinculo.gz_previa_entrada(entram=1)
        self.assertEqual((previa["erro"], previa["trocas"], previa["a_mais"]), ("", 0, 1))
        segunda = fabrica.dependente(self.env, fam.vinculo, nome="Troca 2 F3")
        inclusao = segunda.evento_ids.filtered(lambda e: e.tipo == "inclusao")
        self.assertFalse(inclusao.eh_troca)
        self.assertEqual(inclusao.valor, 10.0)
        self.assertIn("inclusão a mais", inclusao.motivo)

    def test_palavra_e_troca(self):
        fam = self._familia(n=1)
        linhas = " ".join(fam.vinculos_dependentes.sudo()._gz_previa_saida()["linhas"])
        self.assertIn("Conta como troca", linhas)
        self.assertNotIn("substitui", linhas)

    def test_s3_consultas_de_quem_sai_ficam_particulares(self):
        fam = self._familia(n=1)
        dep = fam.vinculos_dependentes
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": dep.paciente_id.id, "profissional_id": self._gz_profissional().id,
            "data_hora": fields.Datetime.now() + relativedelta(days=5),
            "convenio_id": self.convenio.id})
        self.assertEqual(consulta.convenio_id, self.convenio)
        dep.write({"ativo": False})
        self.assertFalse(consulta.convenio_id)
        self.assertEqual(consulta.gz_saida_convenio_escolha, "particular")


@tagged("post_install", "-at_install", "gz_f3", "gz_f3_sabatina")
class TestF3MultaPorPessoa(_BaseSabatina):

    def test_sem_clausula_nada_muda(self):
        """S9: quem já estava dentro (sem a cláusula) sai sem multa própria — como hoje."""
        fam = self._familia(n=1)
        fam.vinculos_dependentes.write({"ativo": False})
        self.assertFalse(self._multas(fam.vinculos_dependentes))

    def test_s2_dependente_com_clausula_paga_os_meses_que_faltam(self):
        self._com_clausula()
        fam = self._familia(meses=2, n=1)
        dep = fam.vinculos_dependentes
        propria = dep._gz_multa_propria()
        self.assertEqual((propria["valor"], propria["meses"]), (60.0, 4))
        dep.write({"ativo": False})              # a saída não é travada (S2)
        multa = self._multas(dep)
        self.assertEqual(multa.valor, 60.0)
        self.assertEqual(multa.fatura_id.partner_id, fam.titular, "cobrança à parte, no titular")
        # S2g: a multa em aberto trava a inclusão seguinte
        with self.assertRaisesRegex(UserError, "cobrança da família em aberto"):
            fabrica.dependente(self.env, fam.vinculo, nome="Depois da multa F3")

    def test_s7_nos_sete_dias_da_entrada_dele_sem_multa(self):
        self._com_clausula()
        fam = self._familia(meses=2, n=0)
        novo = fabrica.dependente(self.env, fam.vinculo, nome="Recém-chegado F3")
        self.assertEqual(novo._gz_multa_propria()["porque"], "desistencia")
        novo.write({"ativo": False})
        self.assertFalse(self._multas(novo))

    def test_s2c_a_pedido_proprio_sem_multa(self):
        self._com_clausula()
        fam = self._familia(meses=2, n=1)
        fam.vinculos_dependentes.gz_sair_pelo_proprio()
        self.assertFalse(self._multas(fam.vinculos_dependentes))

    def test_s10_mudar_de_titular_herda_as_datas_sem_multa(self):
        self._com_clausula()
        fam = self._familia(meses=2, n=1)
        outra = fabrica.familia(self.env, n_dependentes=0, convenio=self.convenio,
                                plano=self.plano, nome="F3 S10 outra")
        dep = fam.vinculos_dependentes
        entrada = dep.data_adesao
        novo = dep.gz_mudar_titular(outra.vinculo)
        self.assertFalse(self._multas(dep))
        self.assertEqual(novo.gz_permanencia_desde, entrada)
        self.assertEqual(novo._gz_multa_propria()["meses"], 4)

    def test_s6_cancelamento_soma_por_pessoa(self):
        """S6: titular 30 + dependente sem cláusula 15, pelos 4 meses da família; o dependente com
        cláusula entrou há 5 meses (falta 1 mês dele): 15."""
        fam = self._familia(meses=2, n=1)
        fam.vinculo.gz_registrar_aceite("presencial", "termo de teste F3")
        com_clausula = fabrica.dependente(self.env, fam.vinculo, nome="Com cláusula F3",
                                          data_adesao=self._hoje() - relativedelta(months=5))
        tipo = type(self.env["gz.clinica.paciente.convenio"])
        self.patch(tipo, "_gz_tem_clausula_multa_dependente",
                   lambda v: v.id == com_clausula.id)
        pessoas = {p["vinculo_id"]: p["valor"] for p in fam.vinculo.gz_multa_por_pessoa()}
        self.assertEqual(pessoas, {fam.vinculo.id: 120.0,
                                   fam.vinculos_dependentes.id: 60.0, com_clausula.id: 15.0})
        self.assertEqual(fam.vinculo.gz_calcular_multa(), (195.0, 4))

    def test_s5_quem_volta_comeca_do_zero(self):
        self._com_clausula()
        fam = self._familia(meses=2, n=1)
        dep = fam.vinculos_dependentes
        dep.write({"ativo": False})
        self.env["account.move"].search([("partner_id", "=", fam.titular.id)]).button_cancel()
        dep.write({"ativo": True})
        self.assertEqual(dep.data_adesao, self._hoje())
        self.assertFalse(dep.gz_permanencia_desde)
        self.assertEqual(dep._gz_multa_propria()["porque"], "desistencia")

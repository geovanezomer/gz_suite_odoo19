# -*- coding: utf-8 -*-
"""Obra ARQ, F3 etapa 3b (C3) — a reauditoria (`REAUDITORIA_F3.md`) na ponte dos termos. Cada teste
falha no `d64637c`:

* REAUD-1: o termo de exclusão não dizia a multa (o dado `multa` era a multa da FAMÍLIA, e o texto
  não a imprimia) — agora o termo leva a multa de quem sai, pela regra única do motor: a prévia, o
  termo e o efeito dão o mesmo valor;
* Q-A (o ciclo inteiro da S9): sair com multa → termo → assinar → a fatura emitida → desfazer → a
  nota de crédito estorna (antes: "perdoada", e a fatura seguia cobrando).
"""
from dateutil.relativedelta import relativedelta

from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.models.familia_ator import Ator
from odoo.addons.gz_clinica.models.familia_frases import reais
from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica.tests import fabrica
from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from . import test_f3_e3_ponte as e3


class _BaseC3Termos(GzClinicaTestCase):
    """O cenário da C3 (sem testes): a unidade, o plano com o produto da taxa e os usuários. A 3c
    (`test_f3_c3c_termos`) usa o mesmo."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        e3._ligar_termos(cls.env)
        cls.unidade = cls.env["res.company"].create({
            "name": "Unidade F3 C3", "currency_id": cls.env.company.currency_id.id,
            "country_id": cls.env.company.country_id.id})
        cls.env.user.company_ids |= cls.unidade
        cls.env["account.chart.template"].try_loading("generic_coa", company=cls.unidade,
                                                      install_demo=False)
        produto = cls.env["product.product"].create({
            "name": "Taxas do contrato (C3)", "type": "service", "list_price": 0.0})
        cls.convenio = fabrica.convenio(cls.env, "Convênio F3 C3", 30.0, 15.0,
                                        convenio_company_id=cls.unidade.id)
        cls.plano = fabrica.plano(cls.env, cls.convenio, "Plano F3 C3", permanencia_meses=6,
                                  multa_modelo="proporcional", multa_percentual=100.0,
                                  trocas_max=3, trocas_periodo_meses=12,
                                  produto_taxa_id=produto.id)
        cls.Familia = cls.env["gz.clinica.familia"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.papel = e3._papel()
        empresas = {"company_id": cls.unidade.id, "company_ids": [(6, 0, cls.unidade.ids)]}
        cls.recepcao = new_test_user(cls.env, login="f3_c3_recepcao_t",
                                     groups="base.group_user,gz_clinica.group_recepcao",
                                     **empresas)
        cls.gestor = new_test_user(cls.env, login="f3_c3_gestor_t",
                                   groups="base.group_user,gz_clinica.group_gestor", **empresas)
        cls.n = 80

    _pedir = e3.TestF3E3PonteDosTermos._pedir
    _assinar = e3.TestF3E3PonteDosTermos._assinar

    def _familia_com_multa(self):
        """Um dependente que entrou com a cláusula (S9) há 2 meses: a multa própria é de 4 meses."""
        self.patch(type(self.env["gz.clinica.paciente.convenio"]),
                   "_gz_tem_clausula_multa_dependente", lambda self: True)
        type(self).n += 1
        fam = fabrica.familia(self.env, n_dependentes=0, convenio=self.convenio, plano=self.plano,
                              nome="F3 C3 %02d" % self.n)
        self.env["gz.contrato"].sudo().search([("vinculo_id", "=", fam.vinculo.id)]).write(
            {"envio_pendente": False})
        pessoa = fabrica.pessoa(self.env, "Sai com multa C3 %02d" % self.n,
                                vat=fabrica.cpf(915400000 + self.n))
        dep = fabrica.dependente(self.env, fam.vinculo, pessoa=pessoa)
        dep.sudo().with_context(gz_transferencia=MARCA).write(
            {"gz_permanencia_desde": self.unidade._gz_hoje() - relativedelta(months=2)})
        return fam, dep


@tagged("post_install", "-at_install", "gz_f3", "gz_f3_c3")
class TestF3C3Termos(_BaseC3Termos):

    # ── REAUD-1: a prévia, o termo e o efeito dão o mesmo valor ─────────────
    def test_reaud1_o_termo_de_exclusao_diz_a_multa_da_previa_e_do_efeito(self):
        _fam, dep = self._familia_com_multa()
        previa = self.Familia.with_user(self.recepcao).previa(
            "excluir", dep, Ator.interno(self.recepcao), {})
        valor = previa["multa"]["valor"]
        self.assertTrue(valor, "premissa: há multa própria")
        termo = self._pedir("excluir", dep).sudo()
        self.assertEqual(termo._gz_dados()["multa"]["valor"], reais(valor)[3:],
                         "o dado do termo é a multa de quem sai (não a da família)")
        termo.action_gerar_documento()
        self.assertIn(reais(valor), str(termo.corpo_renderizado),
                      "o titular assina o valor que vai ser cobrado")
        self._assinar(termo)
        multa = self.Evento.search([("vinculo_id", "=", dep.id), ("tipo", "=", "multa")])
        self.assertEqual(multa.valor, valor, "o efeito cobra o que o termo disse")

    def test_reaud1_o_termo_com_a_isencao_do_gestor_diz_que_e_isento(self):
        _fam, dep = self._familia_com_multa()
        dados = {"isentar": "Mudou de cidade (C3)"}
        familia, ator = self.Familia.with_user(self.gestor), Ator.interno(self.gestor)
        previa = familia.previa("excluir", dep, ator, dados)
        resultado = familia.efetivar("excluir", dep, ator, dados, versao=previa["versao"],
                                     chave=previa["chave"])
        self.assertTrue(resultado["ok"], resultado["recusa"])
        termo = self.env["gz.contrato"].sudo().browse(resultado["termo_ids"][:1])
        termo.action_gerar_documento()
        self.assertIn("Sem multa: isenção do gestor", str(termo.corpo_renderizado))

    # ── Q-A: o ciclo inteiro da S9 ──────────────────────────────────────
    def test_qa_ciclo_sair_com_multa_termo_assinar_desfazer_com_fatura_emitida(self):
        fam, dep = self._familia_com_multa()
        termo = self._pedir("excluir", dep)
        self._assinar(termo)
        self.assertFalse(dep.ativo)
        multa = self.Evento.search([("vinculo_id", "=", dep.id), ("tipo", "=", "multa")])
        fatura = multa.fatura_id.sudo()
        self.assertEqual((fatura.state, fatura.partner_id), ("draft", fam.titular),
                         "a multa vai à fatura em rascunho do titular (S2f)")
        fatura.action_post()                     # o financeiro emite
        self.assertEqual(fam.vinculo.gz_previa_entrada(entram=1)["codigo"], "cobranca_em_aberto",
                         "a multa emitida trava a inclusão (S2g)")
        previa = self.Familia.with_user(self.gestor).previa(
            "desfazer_saida", dep, Ator.interno(self.gestor), {})
        self.assertTrue(previa["pode"], previa["recusa"])
        resultado = self.Familia.with_user(self.gestor).efetivar(
            "desfazer_saida", dep, Ator.interno(self.gestor), {"motivo": "Engano (C3)"},
            versao=previa["versao"], chave=previa["chave"])
        self.assertTrue(resultado["ok"], resultado["recusa"])
        self.assertTrue(dep.ativo)
        fatura.invalidate_recordset()
        self.assertEqual(fatura.payment_state, "reversed", "a nota de crédito estorna a multa")
        self.assertTrue(self.env["account.move"].sudo().search(
            [("reversed_entry_id", "=", fatura.id), ("state", "=", "posted")]))
        self.assertFalse(self.Evento.search([("vinculo_id", "=", dep.id),
                                             ("tipo", "=", "multa_resolvida")]))
        self.assertNotEqual(fam.vinculo.gz_previa_entrada(entram=1)["codigo"],
                            "cobranca_em_aberto", "a saída desfeita não deixa multa travando")

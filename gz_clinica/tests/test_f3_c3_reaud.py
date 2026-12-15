# -*- coding: utf-8 -*-
"""Obra ARQ, F3 etapa 3b (C3) — a reauditoria (`REAUDITORIA_F3.md`) e as decisões do dono de 15/12,
no núcleo. Cada teste falha no `d64637c` (ou derruba o mutante, quando a guarda já existia):

* BUG-7: a multa própria de quem sai num plano sem o produto da taxa sumia em silêncio — a prévia
  recusa;
* REAUD-2: a "troca no mesmo pedido" isentava TODOS os que saíam — cada entrada isenta UMA saída,
  a de maior multa (`_gz_pares_da_troca`, um dono só);
* REAUD-3: o desfazer da saída com a fatura da multa EMITIDA gravava "perdoada" e a fatura seguia
  cobrando — agora a nota de crédito do Odoo estorna; com pagamento, o desfazer é recusado;
* REAUD-4: "Mudar de titular" lia a família de destino fora do escopo de quem pede;
* REAUD-5: "quem isenta" com um dono só (o motor);
* REAUD-6: as duas guardas da chave sem teste (a ação do ato gravado; o prefixo `termo:` para o
  sistema).
"""
from dateutil.relativedelta import relativedelta

from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from . import fabrica
from .test_f3_sabatina import _BaseSabatina
from ..models.familia_ator import Ator
from ..models.gz_marcas import MARCA


@tagged("post_install", "-at_install", "gz_f3", "gz_f3_c3")
class TestF3C3Reauditoria(_BaseSabatina):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.gestor_c3 = new_test_user(
            cls.env, login="f3_c3_gestor", company_id=cls.unidade.id,
            company_ids=[(6, 0, cls.unidade.ids)],
            groups="base.group_user,gz_clinica.group_gestor")
        cls.recepcao_c3 = new_test_user(
            cls.env, login="f3_c3_recepcao", company_id=cls.unidade.id,
            company_ids=[(6, 0, cls.unidade.ids)],
            groups="base.group_user,gz_clinica.group_recepcao")
        cls.Familia = cls.env["gz.clinica.familia"]

    def _previa(self, acao, vinculo, dados=None, usuario=None):
        usuario = usuario or self.recepcao_c3
        return self.Familia.with_user(usuario).previa(acao, vinculo, Ator.interno(usuario),
                                                      dados or {})

    def _desde(self, vinculo, meses):
        vinculo.sudo().with_context(gz_transferencia=MARCA).write(
            {"gz_permanencia_desde": self._hoje() - relativedelta(months=meses)})

    def _sair_com_multa_emitida(self):
        self._com_clausula()
        fam = self._familia(meses=2, n=1)
        dep = fam.vinculos_dependentes
        dep.write({"ativo": False})
        multa = self._multas(dep)
        self.assertTrue(multa.fatura_id, "premissa: a multa própria foi faturada")
        multa.fatura_id.action_post()
        self.assertEqual(multa.fatura_id.payment_state, "not_paid")
        return fam, dep, multa

    # ── BUG-7 ────────────────────────────────────────────────────────────
    def test_bug7_multa_sem_produto_da_taxa_recusa_na_previa(self):
        self._com_clausula()
        plano = fabrica.plano(self.env, self.convenio, "Plano C3 sem produto",
                              permanencia_meses=6, multa_modelo="proporcional",
                              multa_percentual=100.0)
        fam = fabrica.familia(self.env, n_dependentes=1, convenio=self.convenio, plano=plano,
                              nome="F3 C3 BUG7",
                              data_adesao=self._hoje() - relativedelta(months=2))
        dep = fam.vinculos_dependentes
        self.assertTrue(dep._gz_multa_propria_na_saida()["valor"], "premissa: há multa")
        previa = self._previa("excluir", dep)
        self.assertFalse(previa["pode"], "a multa que não tem como ser cobrada não some")
        self.assertEqual(previa["recusa"]["codigo"], "multa_sem_produto")
        self.assertIn("o plano não tem o produto da taxa: fale com o gestor",
                      previa["recusa"]["texto"])

    # ── REAUD-2 ──────────────────────────────────────────────────────────
    def test_reaud2_cada_entrada_isenta_uma_saida_a_de_maior_multa(self):
        self._com_clausula()
        fam = self._familia(meses=6, n=2)
        a, b = fam.vinculos_dependentes
        self._desde(a, 1)           # faltam 5 meses: a maior multa
        self._desde(b, 4)           # faltam 2 meses
        multa_a = a._gz_multa_propria_na_saida()["valor"]
        multa_b = b._gz_multa_propria_na_saida()["valor"]
        self.assertGreater(multa_a, multa_b)
        self.assertTrue(multa_b, "premissa: os dois têm multa")
        Vinc = self.env["gz.clinica.paciente.convenio"]
        self.assertEqual(Vinc._gz_pares_da_troca(a | b, 1), a, "a entrada isenta a maior multa")
        self.assertEqual(Vinc._gz_pares_da_troca(a | b, 2), a | b)
        self.assertFalse(Vinc._gz_pares_da_troca(a | b, 0))
        mudancas = {"excluir": {str(a.id): "pedido_titular", str(b.id): "pedido_titular"},
                    "incluir": [{"nome": "Entra na troca C3", "data_nascimento": "2015-01-01",
                                 "parentesco": "filho"}]}
        previa = fam.vinculo._gz_previa_alteracao(mudancas)
        self.assertFalse(previa["erro"], previa["erro"])
        self.assertEqual(previa["multa"], multa_b, "sai dois e entra um: um paga")
        motor = self._previa("alterar", fam.vinculo, {"mudancas": mudancas})
        self.assertTrue(motor["pode"], motor["recusa"])
        self.assertEqual(motor["multa"]["valor"], multa_b, "a prévia do motor dá o mesmo")

    def test_reaud2_troca_desfeita_cobra_a_multa_no_dia_da_saida(self):
        """A entrada que não aconteceu: quem saiu em par (sem multa) passa a dever a multa dele."""
        self._com_clausula()
        fam = self._familia(meses=2, n=1)
        dep = fam.vinculos_dependentes
        devida = dep._gz_multa_propria_na_saida()["valor"]
        dep.sudo().with_context(gz_troca_no_termo=MARCA).write({"ativo": False})
        self.assertFalse(self._multas(dep), "premissa: a saída em par não cobra")
        dep._gz_cobrar_multa_da_troca_desfeita("pedido recusado (C3)")
        self.assertEqual(self._multas(dep).valor, devida)
        self.assertTrue(self._multas(dep).fatura_id, "a multa vai à fatura do titular")
        dep._gz_cobrar_multa_da_troca_desfeita("de novo (C3)")
        self.assertEqual(len(self._multas(dep)), 1, "a multa da mesma saída sai uma vez só")

    # ── REAUD-3 ──────────────────────────────────────────────────────────
    def test_reaud3_desfazer_com_fatura_emitida_estorna_pela_nota_de_credito(self):
        fam, dep, multa = self._sair_com_multa_emitida()
        dep.with_user(self.gestor_c3).gz_desfazer_saida("Saída por engano (C3)")
        self.assertTrue(dep.ativo)
        fatura = multa.fatura_id
        fatura.invalidate_recordset()
        self.assertEqual(fatura.payment_state, "reversed", "a fatura emitida deixa de cobrar")
        nota = self.env["account.move"].search([("reversed_entry_id", "=", fatura.id)])
        self.assertEqual((nota.move_type, nota.state), ("out_refund", "posted"))
        self.assertEqual(nota.amount_total, fatura.amount_total)
        self.assertFalse(self.Evento.search([("vinculo_id", "=", dep.id),
                                             ("tipo", "=", "multa_resolvida")]),
                         "nada de \"perdoada\" com a fatura cobrando")
        anulada = self.Evento.search([("vinculo_id", "=", dep.id),
                                      ("tipo", "=", "exclusao_anulada")])
        self.assertIn(nota.name, anulada.motivo, "o histórico diz qual nota estornou")
        self.assertNotEqual(fam.vinculo.gz_previa_entrada(entram=1)["codigo"],
                            "cobranca_em_aberto")

    def test_reaud3_desfazer_com_multa_paga_recusa(self):
        _fam, dep, multa = self._sair_com_multa_emitida()
        fatura = multa.fatura_id
        self.env["account.payment.register"].with_company(fatura.company_id).with_context(
            active_model="account.move", active_ids=fatura.ids).create(
            {"amount": fatura.amount_total / 2})._create_payments()
        fatura.invalidate_recordset()
        self.assertIn(fatura.payment_state, ("partial", "in_payment"))
        with self.assertRaisesRegex(UserError, "já foi paga"):
            dep.with_user(self.gestor_c3).gz_desfazer_saida("Saída por engano (C3)")
        self.assertFalse(dep.ativo)
        self.assertEqual(self._previa("desfazer_saida", dep, usuario=self.gestor_c3)
                         ["recusa"]["codigo"], "regra")

    # ── REAUD-4 ──────────────────────────────────────────────────────────
    def test_reaud4_mudar_de_titular_nao_le_familia_de_outra_unidade(self):
        self._com_clausula()
        outra = self.env["res.company"].create({
            "name": "Unidade C3 B", "currency_id": self.env.company.currency_id.id,
            "country_id": self.env.company.country_id.id})
        self.env.user.company_ids |= outra
        self.env["account.chart.template"].try_loading("generic_coa", company=outra,
                                                       install_demo=False)
        convenio_b = fabrica.convenio(self.env, "Convênio C3 B", 30.0, 15.0,
                                      convenio_company_id=outra.id)
        plano_b = fabrica.plano(self.env, convenio_b, "Plano C3 B", permanencia_meses=6,
                                multa_modelo="proporcional", multa_percentual=100.0,
                                produto_taxa_id=self.produto.id)
        destino = fabrica.familia(self.env, n_dependentes=1, convenio=convenio_b, plano=plano_b,
                                  nome="F3 C3 Outra",
                                  data_adesao=self._hoje() - relativedelta(months=2))
        saiu = destino.vinculos_dependentes
        saiu.write({"ativo": False})
        origem = self._familia(meses=8, n=1)
        previa = self._previa("mudar_titular", origem.vinculos_dependentes,
                              {"novo_id": destino.vinculo.id})
        self.assertFalse(previa["pode"])
        self.assertEqual(previa["recusa"]["codigo"], "nao_encontrado",
                         "a família de outra unidade é \"não encontrado\"")
        for nome in (saiu.paciente_id.name, destino.titular.name):
            self.assertNotIn(nome, previa["recusa"]["texto"])
        resultado = self.Familia.with_user(self.recepcao_c3).efetivar(
            "mudar_titular", origem.vinculos_dependentes, Ator.interno(self.recepcao_c3),
            {"novo_id": destino.vinculo.id}, versao=previa["versao"] or "x" * 32,
            chave=previa["chave"])
        self.assertEqual(resultado["recusa"]["codigo"], "nao_encontrado")
        self.assertTrue(origem.vinculos_dependentes.ativo, "ninguém muda de família")

    # ── REAUD-5 ──────────────────────────────────────────────────────────
    def test_reaud5_quem_isenta_e_a_regra_do_motor(self):
        Vinc = self.env["gz.clinica.paciente.convenio"]
        self.assertTrue(Vinc.with_user(self.gestor_c3)._gz_pode_isentar())
        self.assertFalse(Vinc.with_user(self.recepcao_c3)._gz_pode_isentar())
        # um dono só: o vínculo pergunta ao motor (o mesmo do "Tirar do contrato")
        self.patch(type(self.Familia), "_gz_pode_isentar_multa", lambda self, ator: True)
        self.assertTrue(Vinc.with_user(self.recepcao_c3)._gz_pode_isentar())

    def test_reaud5_multa_resolvida_depois_tem_um_dono(self):
        Vinc = self.env["gz.clinica.paciente.convenio"]
        self.assertTrue(Vinc._gz_resolvida_depois({7: 30}, 7, 20))
        self.assertFalse(Vinc._gz_resolvida_depois({7: 30}, 7, 40))
        self.assertFalse(Vinc._gz_resolvida_depois({}, 7, 0))

    # ── REAUD-6 ──────────────────────────────────────────────────────────
    def test_reaud6_a_chave_de_outra_acao_no_mesmo_vinculo_e_recusada(self):
        """M5': a chave gravada para "excluir" não serve ao "desfazer_saida" do MESMO vínculo."""
        fam = self._familia(meses=8, n=1)
        dep = fam.vinculos_dependentes
        sistema = Ator.sistema(self.env, "teste")
        chave = "c3-reaud6-%d" % dep.id
        feito = self.Familia.efetivar("excluir", dep, sistema, {}, versao="sem_previa",
                                      chave=chave)
        self.assertTrue(feito["ok"], feito["recusa"])
        self.assertFalse(dep.ativo)
        outro = self.Familia.efetivar("desfazer_saida", dep, sistema, {"motivo": "engano"},
                                      versao="sem_previa", chave=chave)
        self.assertFalse(outro["ok"])
        self.assertFalse(outro["repetido"], "nunca o resultado do ato de outra ação")
        self.assertEqual(outro["recusa"]["codigo"], "chave_invalida")
        self.assertFalse(dep.ativo)

    def test_reaud6_o_sistema_nao_usa_o_prefixo_do_termo(self):
        """M11: nem o sistema manda a chave reservada do termo."""
        fam = self._familia(meses=8, n=1)
        dep = fam.vinculos_dependentes
        resultado = self.Familia.efetivar(
            "excluir", dep, Ator.sistema(self.env, "teste"), {}, versao="sem_previa",
            chave="termo:999:%d" % dep.id)
        self.assertFalse(resultado["ok"])
        self.assertEqual(resultado["recusa"]["codigo"], "chave_invalida")
        self.assertTrue(dep.ativo)

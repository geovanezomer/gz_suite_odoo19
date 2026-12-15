# -*- coding: utf-8 -*-
"""Obra ARQ, F3 etapa 3, C2 — os achados da revisão independente (`REVISAO_F3.md`) na ponte dos
termos. Cada teste falha no `0a16b03`:

* BUG-1: a chave do termo ("termo:<termo>:<vínculo>") era previsível e o canal podia mandá-la — o
  termo assinado virava "executado" sem tirar ninguém; e a chave de outro ato devolvia o resultado
  dele;
* BUG-4: o termo de inclusão em voo de uma família já encerrada virava "efeito falhou";
* BUG-5: o termo assinado autorizava qualquer ação do catálogo, não só a dele;
* Q-C: a isenção do gestor fica no termo e vale na assinatura, com o motivo no histórico;
* ENG-1: o termo velho não tira a pessoa que continua ativa em OUTRA família (a conferência da
  família do termo é exercida de verdade).
"""
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.models.familia_ator import Ator
from odoo.addons.gz_clinica.models.familia_motor import SEM_PREVIA
from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase
from odoo.addons.gz_clinica.tests import fabrica

from . import test_f3_e3_ponte as e3


@tagged("post_install", "-at_install", "gz_f3", "gz_f3_c2")
class TestF3C2Termos(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        e3._ligar_termos(cls.env)
        cls.convenio = fabrica.convenio(cls.env, "Convênio F3 C2", 30.0, 15.0)
        cls.plano = fabrica.plano(cls.env, cls.convenio, "Plano F3 C2", trocas_max=3,
                                  trocas_periodo_meses=12)
        cls.Familia = cls.env["gz.clinica.familia"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.papel = e3._papel()
        cls.recepcao = new_test_user(cls.env, login="f3_c2_recepcao_t",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor = new_test_user(cls.env, login="f3_c2_gestor_t",
                                   groups="base.group_user,gz_clinica.group_gestor")
        cls.n = 60

    _familia = e3.TestF3E3PonteDosTermos._familia
    _pedir = e3.TestF3E3PonteDosTermos._pedir
    _assinar = e3.TestF3E3PonteDosTermos._assinar
    _saida = e3.TestF3E3PonteDosTermos._saida

    # ── BUG-1 ──
    def test_bug1_a_chave_do_termo_nao_e_do_canal(self):
        fam, deps = self._familia(n=2)
        termo_b = self._pedir("excluir", deps[1])
        familia, ator = self.Familia.with_user(self.recepcao), Ator.interno(self.recepcao)
        previa = familia.previa("excluir", deps[0], ator, {})
        forjada = familia.efetivar("excluir", deps[0], ator, {}, versao=previa["versao"],
                                   chave="termo:%s:%s" % (termo_b.id, deps[1].id))
        self.assertFalse(forjada["ok"], "o canal não usa a chave reservada do termo")
        self.assertEqual(forjada["recusa"]["codigo"], "chave_invalida")
        self._assinar(termo_b)
        deps[1].invalidate_recordset()
        self.assertFalse(deps[1].ativo, "o termo assinado de B tira B")
        self.assertEqual(termo_b.efeito_estado, "executado")

    def test_bug1_a_chave_de_outro_ato_nao_devolve_o_resultado_dele(self):
        fam, deps = self._familia(n=2)
        familia, ator = self.Familia.with_user(self.recepcao), Ator.interno(self.recepcao)
        previa = familia.previa("excluir", deps[0], ator, {})
        feito = familia.efetivar("excluir", deps[0], ator, {}, versao=previa["versao"],
                                 chave=previa["chave"])
        self.assertTrue(feito["ok"], feito["recusa"])
        previa_b = familia.previa("excluir", deps[1], ator, {})
        outro = familia.efetivar("excluir", deps[1], ator, {}, versao=previa_b["versao"],
                                 chave=previa["chave"])
        self.assertFalse(outro["ok"])
        self.assertFalse(outro["repetido"], "nunca o resultado do ato de outra pessoa")
        self.assertEqual(outro["recusa"]["codigo"], "chave_invalida")

    # ── BUG-4 ──
    def test_bug4_inclusao_em_voo_de_familia_encerrada_so_registra(self):
        fam, _deps = self._familia(n=0)
        dep = fabrica.dependente(self.env, fam.vinculo, nome="Inclusão em voo C2")
        termo = self.env["gz.contrato"].search([("dependente_vinculo_ids", "in", dep.ids),
                                                ("efeito", "=", "inclusao")], limit=1)
        self.assertTrue(termo, "cenário: o termo de inclusão nasceu")
        # a família encerrada por um caminho que não cancela os termos abertos (o de antes)
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET ativo = false, "
                            "aguardando_aprovacao = false WHERE id = %s", (fam.vinculo.id,))
        fam.vinculo.invalidate_recordset()
        self._assinar(termo)
        self.assertEqual(termo.efeito_estado, "executado", termo.efeito_mensagem)

    # ── BUG-5 ──
    def test_bug5_o_termo_so_autoriza_a_acao_dele(self):
        fam, dep = self._familia()
        termo = self._pedir("excluir", dep)
        termo.sudo().with_context(gz_contrato_interno=True).write({"estado": "assinado"})
        previa = self.Familia.sudo().previa("cancelar", fam.vinculo, Ator.termo(termo), {})
        self.assertFalse(previa["pode"])
        self.assertEqual(previa["recusa"]["codigo"], "nao_encontrado")

    # ── Q-C ──
    def test_qc_a_isencao_do_gestor_vale_na_assinatura_com_o_motivo(self):
        self.patch(type(self.env["gz.clinica.paciente.convenio"]),
                   "_gz_tem_clausula_multa_dependente", lambda self: True)
        plano = fabrica.plano(self.env, self.convenio, "Plano F3 C2 multa", permanencia_meses=6,
                              multa_modelo="proporcional", multa_percentual=100.0)
        type(self).n += 1
        fam = fabrica.familia(self.env, n_dependentes=0, convenio=self.convenio, plano=plano,
                              nome="F3 C2 QC %02d" % self.n)
        dep = fabrica.dependente(self.env, fam.vinculo, nome="Isento C2")
        dep.sudo().with_context(gz_transferencia=MARCA).write(
            {"gz_permanencia_desde": fields.Date.today() - relativedelta(months=2)})
        self.assertTrue(dep._gz_multa_propria_na_saida()["valor"], "premissa: há multa própria")
        familia, ator = self.Familia.with_user(self.gestor), Ator.interno(self.gestor)
        dados = {"isentar": "Mudou de cidade (comprovante)"}
        previa = familia.previa("excluir", dep, ator, dados)
        self.assertTrue(previa["pode"], previa["recusa"])
        resultado = familia.efetivar("excluir", dep, ator, dados, versao=previa["versao"],
                                     chave=previa["chave"])
        self.assertTrue(resultado["ok"], resultado["recusa"])
        termo = self.env["gz.contrato"].browse(resultado["termo_ids"][:1])
        self.assertIn("Mudou de cidade", termo.gz_motor_isencao)
        self._assinar(termo)
        dep.invalidate_recordset()
        self.assertFalse(dep.ativo)
        self.assertFalse(self.Evento.search([("vinculo_id", "=", dep.id), ("tipo", "=", "multa")]),
                         "a multa própria isenta não é cobrada")
        self.assertIn("Multa própria isenta pelo gestor", self._saida(dep).motivo)

    # ── ENG-1 ──
    def test_eng1_o_termo_velho_nao_tira_quem_esta_ativo_em_outra_familia(self):
        """A conferência da família do termo exercida de verdade: o MESMO vínculo continua ativo,
        agora em outra família (o titular regravado por fora); o termo velho assinado não o tira
        (o efeito falha com a recusa, nada muda)."""
        fam, dep = self._familia()
        outra, _deps = self._familia(n=0)
        termo = self._pedir("excluir", dep)
        # o termo assinado e ainda sem efeito (o que o autoriza a agir)
        termo.sudo().with_context(gz_contrato_interno=True).write({"estado": "assinado"})
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET titular_id = %s "
                            "WHERE id = %s", (outra.titular.id, dep.id))
        dep.invalidate_recordset()
        resultado = self.Familia.sudo().efetivar(
            "excluir", dep, Ator.termo(termo.sudo()), {}, versao=SEM_PREVIA)
        self.assertFalse(resultado["ok"], "o termo não vale fora da família dele")
        self.assertEqual(resultado["recusa"]["codigo"], "nao_encontrado")
        dep.invalidate_recordset()
        self.assertTrue(dep.ativo)


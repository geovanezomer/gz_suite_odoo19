# -*- coding: utf-8 -*-
"""O1-C (onda 1 do plano do ciclo do contrato, 2011): a remessa atrasada não cancela o contrato novo
(C3/BUG-02) e "Desativar convênio" pede confirmação (S7).

1. `cancelado_ativo` só vale se a competência da linha é igual ou posterior ao mês em que começou o
   contrato ATUAL da família. Antes, a linha "cancelado" de um mês antigo achava o vínculo vivo (o
   da readesão) e o "Desativar" cancelava o contrato novo, com multa e cascata.
   Linha anterior: divergência informativa `cancelado_anterior`, sem botão; o servidor recusa.
2. O botão abre "O que vai acontecer" (multa, quem sai junto, competência × início do contrato);
   "Não" não grava; "Sim, prosseguir" executa o caminho de sempre.

Rodar: --test-tags gz_o1c
"""
from dateutil.relativedelta import relativedelta

from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from ..wizard.remessa_desativar_wizard import _reais
from .test_ff3_marcas_filiacao import _Familia
from .test_fi1_remessa_reabrir_evolucao import _cpf, _digitos

WIZARD = "gz.clinica.remessa.desativar.wizard"


@tagged("post_install", "-at_install", "gz_o1c")
class TestO1CRemessaDoContratoAtual(_Familia):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.convenio.is_cooperativa = True
        cls.n = 0
        cls.mes_atual = cls.hoje.strftime("%Y-%m")
        cls.mes_anterior = (cls.hoje - relativedelta(months=1)).strftime("%Y-%m")

    def _familia(self):
        """Titular (com aceite: a multa é cobrável; adesão há 3 meses) e dois dependentes na UC."""
        type(self).n += 1
        uc = "5001%04d" % self.n
        titular = self._pessoa("Titular O1C %02d" % self.n, vat=_cpf("2223334%02d" % self.n))
        v_tit = self.Vinculo.create({
            "paciente_id": titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": uc, "data_adesao": self.hoje - relativedelta(months=3)})
        v_tit.gz_registrar_aceite("presencial", "termo de teste O1C")
        deps = self.Vinculo.browse()
        for i, nome in enumerate(("Rosana", "Renato"), start=1):
            deps |= self.Vinculo.create({
                "paciente_id": self._pessoa(
                    "%s Dependente O1C %02d" % (nome, self.n), com_nomes=True,
                    vat=_cpf("44455%d6%02d" % (i, self.n))).id,
                "convenio_id": self.convenio.id, "tipo_titularidade": "dependente",
                "titular_id": titular.id, "numero_identificacao": uc})
        return uc, v_tit, deps

    def _readerir(self, v_tit):
        """O titular cancela e volta (readesão: contrato novo, início hoje). Depois da onda 1 (D6,
        tarefa B) a volta é LINHA NOVA — a linha antiga fica cancelada; devolve o vínculo novo."""
        v_tit.gz_cancelar_contrato("Mudou de cidade")
        novo = self.Vinculo.create({
            "paciente_id": v_tit.paciente_id.id, "convenio_id": self.convenio.id,
            "numero_identificacao": v_tit.numero_identificacao, "data_adesao": self.hoje})
        novo.gz_registrar_aceite("presencial", "termo de teste O1C (readesão)")
        self.assertFalse(v_tit.ativo)
        self.assertEqual(novo.data_inicio_contrato, self.hoje)
        return novo

    def _linha(self, uc, cpf, competencia, situacao="cancelado"):
        type(self).n += 1
        remessa = self.env["gz.clinica.convenio.remessa"].create(
            {"cooperativa_id": self.convenio.id, "competencia": "20%02d-10" % self.n})
        linha = self.env["gz.clinica.convenio.remessa.linha"].create({
            "remessa_id": remessa.id, "uc": uc, "cpf": cpf, "nome": "Nome da cooperativa",
            "competencia": competencia, "situacao": situacao})
        remessa.with_user(self.gestor).action_gz_conciliar()
        return linha

    def _eventos_de(self, v_tit):
        return self._eventos(v_tit).count("cancelamento"), self._eventos(v_tit).count("multa")

    # ── 1. C3/BUG-02: a competência × o contrato atual ───────────────────────────────────
    def test_linha_de_antes_da_readesao_nao_e_cancelado_ativo_e_desativar_recusa(self):
        """Falhava antes: a linha "cancelado" do mês anterior (o contrato velho) virava
        `cancelado_ativo` e o "Desativar" cancelava o contrato NOVO, com multa e cascata."""
        uc, v_tit, deps = self._familia()
        v_tit = self._readerir(v_tit)
        antes = self._eventos_de(v_tit)
        linha = self._linha(uc, _digitos(v_tit.paciente_id.vat), self.mes_anterior)
        self.assertEqual(linha.carteirinha_id, v_tit)
        self.assertNotEqual(linha.divergencia, "cancelado_ativo")
        self.assertEqual(linha.divergencia, "cancelado_anterior")
        with self.assertRaises(UserError) as erro:
            linha.with_user(self.gestor).action_gz_desativar_carteirinha()
        self.assertIn("anterior ao contrato atual", str(erro.exception))
        self.assertTrue(v_tit.ativo, "o contrato novo continua")
        self.assertEqual(self._eventos_de(v_tit), antes, "nem cancelamento nem multa novos")
        self.assertFalse(linha.resolvida)

    def test_a_janela_tambem_recusa_a_linha_anterior(self):
        uc, v_tit, deps = self._familia()
        v_tit = self._readerir(v_tit)
        linha = self._linha(uc, _digitos(v_tit.paciente_id.vat), self.mes_anterior)
        assistente = self.env[WIZARD].with_user(self.gestor).create({"linha_id": linha.id})
        self.assertTrue(assistente.anterior)
        self.assertIn("ANTERIOR ao contrato atual", assistente.competencia_texto)
        with self.assertRaises(UserError):
            assistente.action_sim()
        self.assertTrue(v_tit.ativo)

    def test_linha_da_competencia_atual_continua_cancelado_ativo(self):
        """Guarda: a linha do mês da readesão em diante é do contrato atual."""
        uc, v_tit, deps = self._familia()
        v_tit = self._readerir(v_tit)
        linha = self._linha(uc, _digitos(v_tit.paciente_id.vat), self.mes_atual)
        self.assertEqual(linha.divergencia, "cancelado_ativo")
        linha.with_user(self.gestor).action_gz_desativar_carteirinha()
        self.assertFalse(v_tit.ativo)

    def test_linha_de_competencia_posterior_e_cancelado_ativo(self):
        uc, v_tit, deps = self._familia()
        proximo = (self.hoje + relativedelta(months=1)).strftime("%Y-%m")
        linha = self._linha(uc, _digitos(v_tit.paciente_id.vat), proximo)
        self.assertEqual(linha.divergencia, "cancelado_ativo")

    def test_adesao_retroativa_nao_faz_toda_linha_virar_anterior(self):
        """O contrato começou há 3 meses (adesão lançada hoje com data passada): a linha de
        ontem é do contrato atual. O início é `data_inicio_contrato`, não o dia do lançamento."""
        uc, v_tit, deps = self._familia()
        linha = self._linha(uc, _digitos(v_tit.paciente_id.vat), self.mes_anterior)
        self.assertEqual(linha.divergencia, "cancelado_ativo")

    def test_competencia_em_mes_barra_ano_tambem_compara(self):
        uc, v_tit, deps = self._familia()
        v_tit = self._readerir(v_tit)
        anterior = (self.hoje - relativedelta(months=1)).strftime("%m/%Y")
        linha = self._linha(uc, _digitos(v_tit.paciente_id.vat), anterior)
        self.assertEqual(linha.divergencia, "cancelado_anterior")

    def test_linha_do_dependente_anterior_ao_contrato_tambem_recusa(self):
        uc, v_tit, deps = self._familia()
        v_tit = self._readerir(v_tit)
        deps[0].ativo = True
        linha = self._linha(uc, _digitos(deps[0].paciente_id.vat), self.mes_anterior)
        self.assertEqual(linha.carteirinha_id, deps[0])
        self.assertEqual(linha.divergencia, "cancelado_anterior")
        with self.assertRaises(UserError):
            linha.with_user(self.gestor).action_gz_desativar_carteirinha()
        self.assertTrue(deps[0].ativo)

    # ── 2. S7: a janela "O que vai acontecer" ────────────────────────────────────────────
    def test_o_botao_abre_a_janela_com_multa_dependentes_e_competencia(self):
        uc, v_tit, deps = self._familia()
        linha = self._linha(uc, _digitos(v_tit.paciente_id.vat), self.mes_atual)
        self.assertEqual(linha.divergencia, "cancelado_ativo")
        multa, meses = v_tit.gz_calcular_multa()
        self.assertGreater(multa, 0, "a premissa: a família está fora dos 7 dias, com permanência")
        acao = linha.with_user(self.gestor).action_gz_confirmar_desativacao()
        self.assertEqual((acao["res_model"], acao["target"]), (WIZARD, "new"))
        janela = self.env[WIZARD].with_user(self.gestor).browse(acao["res_id"])
        self.assertIn(v_tit.paciente_id.name, janela.acao_texto)
        self.assertIn("Cancela o contrato", janela.acao_texto)
        self.assertIn("multa de %s" % _reais(multa), janela.acao_texto)
        for dep in deps:
            self.assertIn(dep.paciente_id.name, janela.saem_texto)
        self.assertIn("Saem junto", janela.saem_texto)
        self.assertIn("Competência da linha: %s/%s" % (self.mes_atual[5:], self.mes_atual[:4]),
                      janela.competencia_texto)
        inicio = (self.hoje - relativedelta(months=3)).strftime("%m/%Y")
        self.assertIn("Contrato atual desde %s" % inicio, janela.competencia_texto)
        self.assertFalse(janela.anterior)
        # Abrir a janela não grava nada.
        self.assertTrue(v_tit.ativo)
        self.assertEqual(self._eventos_de(v_tit), (0, 0))
        self.assertFalse(linha.resolvida)

    def test_sem_multa_a_janela_diz_sem_multa(self):
        """Readesão de hoje: dentro dos 7 dias da adesão, sem multa."""
        uc, v_tit, deps = self._familia()
        v_tit = self._readerir(v_tit)
        linha = self._linha(uc, _digitos(v_tit.paciente_id.vat), self.mes_atual)
        self.assertEqual(v_tit.gz_calcular_multa()[0], 0.0)
        janela = self.env[WIZARD].browse(
            linha.with_user(self.gestor).action_gz_confirmar_desativacao()["res_id"])
        self.assertIn("sem multa", janela.acao_texto)
        self.assertNotIn("multa de", janela.acao_texto)

    def test_nao_nao_grava_nada(self):
        """"Não" é `special="cancel"` (fecha a janela): nada foi tocado ao abri-la, e o botão
        "Sim" é o único que chama a desativação."""
        uc, v_tit, deps = self._familia()
        linha = self._linha(uc, _digitos(v_tit.paciente_id.vat), self.mes_atual)
        eventos = self.Evento.search_count([])
        linha.with_user(self.gestor).action_gz_confirmar_desativacao()
        self.assertTrue(v_tit.ativo)
        self.assertTrue(all(deps.mapped("ativo")))
        self.assertFalse(linha.resolvida)
        self.assertEqual(self.Evento.search_count([]), eventos)
        botao_nao = self.env[WIZARD].get_views([(False, "form")])["views"]["form"]["arch"]
        self.assertIn('special="cancel"', botao_nao)

    def test_sim_cancela_como_hoje(self):
        uc, v_tit, deps = self._familia()
        linha = self._linha(uc, _digitos(v_tit.paciente_id.vat), self.mes_atual)
        janela = self.env[WIZARD].with_user(self.gestor).browse(
            linha.with_user(self.gestor).action_gz_confirmar_desativacao()["res_id"])
        resposta = janela.action_sim()
        self.assertEqual(resposta, {"type": "ir.actions.act_window_close"})
        self.assertFalse(v_tit.ativo)
        self.assertEqual(self._eventos_de(v_tit), (1, 1), "um cancelamento e uma multa")
        cancelamento = self.Evento.search([("vinculo_id", "=", v_tit.id),
                                           ("tipo", "=", "cancelamento")])
        self.assertIn("Cancelado pela cooperativa", cancelamento.motivo or "")
        for dep in deps:
            self.assertFalse(dep.ativo, "a cascata leva %s" % dep.paciente_id.name)
        self.assertTrue(linha.resolvida)

    def test_janela_do_dependente_diz_quem_sai_e_sim_tira_so_ele(self):
        uc, v_tit, deps = self._familia()
        rosana, renato = deps
        linha = self._linha(uc, _digitos(rosana.paciente_id.vat), self.mes_atual)
        self.assertEqual(linha.carteirinha_id, rosana)
        janela = self.env[WIZARD].with_user(self.gestor).browse(
            linha.with_user(self.gestor).action_gz_confirmar_desativacao()["res_id"])
        self.assertIn("Desativa só %s" % rosana.paciente_id.name, janela.acao_texto)
        self.assertIn(v_tit.paciente_id.name, janela.acao_texto)
        self.assertIn("continuam", janela.saem_texto)
        janela.action_sim()
        self.assertFalse(rosana.ativo)
        self.assertTrue(v_tit.ativo)
        self.assertTrue(renato.ativo)

    def test_papel_da_remessa_continua_o_mesmo(self):
        """A recepção só LÊ a remessa: nem abre a janela nem executa o "Sim"."""
        uc, v_tit, deps = self._familia()
        linha = self._linha(uc, _digitos(v_tit.paciente_id.vat), self.mes_atual)
        with self.assertRaises(AccessError):
            linha.with_user(self.recepcao).action_gz_confirmar_desativacao()
        with self.assertRaises(AccessError):
            self.env[WIZARD].with_user(self.recepcao).create({"linha_id": linha.id})
        self.assertTrue(v_tit.ativo)

    def test_linha_sem_cadastro_nao_abre_janela(self):
        uc, v_tit, deps = self._familia()
        linha = self._linha(uc, _digitos(_cpf("999888777")), self.mes_atual)
        self.assertFalse(linha.carteirinha_id)
        with self.assertRaises(UserError):
            linha.with_user(self.gestor).action_gz_confirmar_desativacao()

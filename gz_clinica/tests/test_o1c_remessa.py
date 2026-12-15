# -*- coding: utf-8 -*-
"""O1-C (onda 1 do plano do ciclo do contrato, 2011): a remessa atrasada não aponta o contrato novo
(C3/BUG-02).

1. `cancelado_ativo` só vale se a competência da linha é igual ou posterior ao mês em que começou o
   contrato ATUAL da família; a linha anterior é a divergência informativa `cancelado_anterior`.
2. Q51 (obra 0512, dono 05/12/2026): a conferência da remessa NÃO desativa ninguém — o "Desativar
   convênio" (botão, janela S7, ação) saiu; a divergência continua listada para a recepção resolver
   com o titular. Os testes da seção 2 falham no main 87edc77 (o botão e a ação existiam e a janela
   cancelava o contrato com multa e cascata).

Rodar: --test-tags gz_o1c
"""
from dateutil.relativedelta import relativedelta

from odoo.tests import tagged

from .test_ff3_marcas_filiacao import _Familia
from .test_fi1_remessa_reabrir_evolucao import _digitos
from .fabrica import cpf as _cpf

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
    def test_linha_de_antes_da_readesao_nao_e_cancelado_ativo(self):
        uc, v_tit, deps = self._familia()
        v_tit = self._readerir(v_tit)
        antes = self._eventos_de(v_tit)
        linha = self._linha(uc, _digitos(v_tit.paciente_id.vat), self.mes_anterior)
        self.assertEqual(linha.carteirinha_id, v_tit)
        self.assertEqual(linha.divergencia, "cancelado_anterior")
        self.assertTrue(v_tit.ativo, "o contrato novo continua")
        self.assertEqual(self._eventos_de(v_tit), antes, "nem cancelamento nem multa novos")
        self.assertFalse(linha.resolvida)

    def test_linha_da_competencia_atual_continua_cancelado_ativo(self):
        """Guarda: a linha do mês da readesão em diante é do contrato atual."""
        uc, v_tit, deps = self._familia()
        v_tit = self._readerir(v_tit)
        linha = self._linha(uc, _digitos(v_tit.paciente_id.vat), self.mes_atual)
        self.assertEqual(linha.divergencia, "cancelado_ativo")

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

    def test_linha_do_dependente_anterior_ao_contrato(self):
        uc, v_tit, deps = self._familia()
        v_tit = self._readerir(v_tit)
        deps[0].ativo = True
        linha = self._linha(uc, _digitos(deps[0].paciente_id.vat), self.mes_anterior)
        self.assertEqual(linha.carteirinha_id, deps[0])
        self.assertEqual(linha.divergencia, "cancelado_anterior")
        self.assertTrue(deps[0].ativo)

    # ── 2. Q51 (obra 0512): a conferência só aponta ───────────────────────────────────────
    def test_q51_cancelado_ativo_do_titular_fica_listado_e_ninguem_sai(self):
        """A cooperativa devolve CANCELADO para o titular da competência atual: a divergência é
        listada, e o titular, os dependentes e o histórico ficam como estavam."""
        uc, v_tit, deps = self._familia()
        eventos = self.Evento.search_count([])
        linha = self._linha(uc, _digitos(v_tit.paciente_id.vat), self.mes_atual)
        self.assertEqual(linha.divergencia, "cancelado_ativo")
        self.assertIn(linha, linha.remessa_id.linha_ids.filtered("divergencia"))
        self.assertTrue(v_tit.ativo)
        self.assertTrue(all(deps.mapped("ativo")))
        self.assertEqual(self._eventos_de(v_tit), (0, 0))
        self.assertEqual(self.Evento.search_count([]), eventos)
        self.assertFalse(linha.resolvida)

    def test_q51_o_caminho_de_desativar_nao_existe_mais(self):
        """Falha no main: a linha tinha `action_gz_desativar_carteirinha` e
        `action_gz_confirmar_desativacao`, o assistente existia e a lista tinha o botão."""
        Linha = self.env["gz.clinica.convenio.remessa.linha"]
        for metodo in ("action_gz_desativar_carteirinha", "action_gz_confirmar_desativacao"):
            self.assertFalse(hasattr(Linha, metodo), metodo)
        self.assertNotIn(WIZARD, self.env)
        arco = Linha.get_views([(False, "list")])["views"]["list"]["arch"]
        self.assertNotIn("action_gz_confirmar_desativacao", arco)
        self.assertNotIn('string="Desativar convênio"', arco)
        self.assertIn("resolvida", arco)

    def test_q51_dependente_cancelado_tambem_so_e_apontado(self):
        uc, v_tit, deps = self._familia()
        rosana = deps[0]
        linha = self._linha(uc, _digitos(rosana.paciente_id.vat), self.mes_atual)
        self.assertEqual(linha.carteirinha_id, rosana)
        self.assertEqual(linha.divergencia, "cancelado_ativo")
        self.assertTrue(rosana.ativo)
        self.assertFalse(rosana.evento_ids.filtered(lambda e: e.tipo == "exclusao"))

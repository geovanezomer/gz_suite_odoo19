# -*- coding: utf-8 -*-
"""Obra 0512, frente ADESÃO — o registro para o gestor:

* C1 · Q50: o motivo "Saída por engano" (`saida_engano`), com ajuda e exemplo, e o prazo de 1 dia
  útil SÓ nele (os outros seguem 2) — na tarefa, no texto ao associado (a mensagem do protocolo) e
  no resumo diário "sem resposta no prazo".
  Vermelho no 87edc77: "Escolha o motivo." (o motivo não existe), `_gz_responder_ate` sem
  `motivo`, `ASSUNTOS_PROTOCOLO` sem o assunto.
* C2 · avaliação de 05/12 (a): "Concluir transferência" no registro de falecimento do titular ou
  de separação abre o assistente do núcleo com o vínculo e o motivo preenchidos; só para quem
  transfere e com a família ativa.
  Vermelho no 87edc77: o campo `gz_pode_concluir_transferencia` e a ação não existem.
"""
from datetime import date

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase, marca_do_servidor

from .test_conferencia import _Cenario

GESTOR = "gz.clinica.registro.gestor"


@tagged("post_install", "-at_install", "gz_0512_adesao", "gz_clinica_adesao")
class TestO512RegistroGestor(GzClinicaTestCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar()
        cls.gestor = new_test_user(
            cls.env, login="gestor_0512_adesao", name="Gisele Gestora",
            groups="base.group_user,gz_clinica.group_gestor",
            company_id=cls.emp_a.id, company_ids=[(6, 0, cls.emp_a.ids)])
        cls.emp_a.gz_adesao_responsavel_ids = [(6, 0, cls.gestor.ids)]
        cls.emp_a.write({"gz_adesao_janela_inicio": 0.0, "gz_adesao_janela_fim": 24.0})
        cls.emp_a._gz_adesao_mensagens_garantir()

    def _registrar(self, motivo, frase="", **kw):
        kw.setdefault("vinculo", self.vinc_a)
        return self.env[GESTOR]._gz_registrar(self.emp_a, motivo, frase=frase,
                                              autor=self.recep_a, **kw)

    def _dependente(self, nome, anos=30):
        Vinculo = self.env["gz.clinica.paciente.convenio"].sudo().with_context(
            gz_termos_desligados=marca_do_servidor())
        return Vinculo._gz_incluir_dependentes(
            self.vinc_a, [{"nome": nome, "sexo": "F",
                           "data_nascimento": fields.Date.today() - relativedelta(years=anos)}],
            origem="autoatendimento", ativo=True)

    # ── C1 · Q50 ─────────────────────────────────────────────────────
    def test_c1_motivo_na_lista_com_ajuda_e_exemplo(self):
        motivos = {m["codigo"]: m for m in self.env[GESTOR]._gz_motivos()}
        engano = motivos["saida_engano"]
        self.assertEqual(engano["titulo"], "Saída por engano")
        self.assertTrue(engano["ajuda"] and engano["exemplo"].startswith("Ex.:"))
        self.assertTrue(engano["mensagem"], "o protocolo vai ao associado")
        self.assertEqual(engano["dias_uteis"], 1)
        self.assertEqual({m["dias_uteis"] for c, m in motivos.items() if c != "saida_engano"}, {2})
        self.assertIn(("saida_engano", "Saída por engano"),
                      self.env[GESTOR]._fields["motivo"].selection)

    def test_c1_frase_obrigatoria(self):
        # quem saiu já não está na família (`_gz_pessoas_da_familia`): a frase diz quem foi
        with self.assertRaisesRegex(UserError, "Escreva quem saiu por engano"):
            self._registrar("saida_engano", frase="  ")

    def test_c1_um_dia_util_na_tarefa_na_mensagem_e_no_resumo(self):
        # sexta-feira 13/11/2026, 09:00 em Brasília: 1 dia útil → segunda 16/11; 2 → terça 17/11
        with freeze_time("2026-11-13 12:00:00"):
            Registro = self.env[GESTOR]
            self.assertEqual(Registro._gz_responder_ate(self.emp_a, "saida_engano"),
                             date(2026, 11, 16))
            self.assertEqual(Registro._gz_responder_ate(self.emp_a), date(2026, 11, 17),
                             "sem motivo: o padrão de 2 dias úteis (o balcão chama assim)")
            janela = {m["codigo"]: m["data_resposta"]
                      for m in Registro._gz_motivos(empresa=self.emp_a)}
            self.assertEqual(janela["saida_engano"], "segunda-feira, 16/11")
            self.assertEqual(janela["cobranca"], "terça-feira, 17/11")
            engano = self._registrar("saida_engano", frase="Tiramos a Ana no lugar do Pedro.")
            cobranca = self._registrar("cobranca", frase="Veio em dobro.")
            self.assertEqual(engano.responder_ate, date(2026, 11, 16))
            self.assertEqual(cobranca.responder_ate, date(2026, 11, 17))
            # a tarefa
            self.assertEqual(engano.activity_ids.date_deadline, date(2026, 11, 16))
            self.assertIn("segunda-feira, 16/11", str(engano.activity_ids.note))
            # o texto ao associado: o protocolo sai, com o assunto e a data de 1 dia útil
            envio = self.env["gz.clinica.adesao.envio"].sudo().search([
                ("momento", "=", "protocolo_gestor"), ("partner_id", "=", self.titular_a.id)
            ]).filtered(lambda e: e.contexto.get("protocolo") == engano.name)
            self.assertEqual(len(envio), 1)
            self.assertEqual(envio.contexto.get("assunto"), "saida_engano")
            self.assertEqual(envio.contexto.get("resposta_ate"), "2026-11-16")
            texto = self.env["gz.clinica.adesao"]._gz_mensagem_texto_pessoa(
                "protocolo_gestor", self.titular_a, self.emp_a, envio.contexto)
            self.assertIn("segunda-feira, 16/11", texto)
            self.assertIn("saída do convênio feita por engano", texto)
            self.assertTrue(engano.mensagem_enfileirada)
        # o resumo diário: na terça 17/11 só a saída por engano está atrasada
        hoje = date(2026, 11, 17)
        vencidos = self.env[GESTOR].search(self.env[GESTOR]._gz_dominio_vencidos(self.emp_a, hoje))
        self.assertIn(engano, vencidos)
        self.assertNotIn(cobranca, vencidos)
        secao = self.env[GESTOR]._gz_resumo_secao_vencidos(self.emp_a, hoje, lambda _d: "1 dia")
        self.assertEqual([i["pedido"] for i in secao["itens"]], [engano.name])
        self.assertIn("resposta era até 16/11", secao["itens"][0]["detalhe"])
        self.assertEqual(engano._gz_situacao(hoje)["texto"], "Atrasado desde 17/11")
        self.assertEqual(cobranca._gz_situacao(hoje)["texto"], "Aberto · resposta até 17/11")

    # ── C2 · Concluir transferência ──────────────────────────────────
    def test_c2_falecimento_do_titular_abre_o_assistente(self):
        self._dependente("Joana Herdeira Lima")
        registro = self._registrar("falecimento", pessoa=self.titular_a,
                                   falecimento_data=self.emp_a._gz_hoje() - relativedelta(days=2))
        do_gestor = registro.with_user(self.gestor)
        self.assertTrue(do_gestor.gz_pode_concluir_transferencia)
        acao = do_gestor.action_gz_concluir_transferencia()
        self.assertEqual(acao["res_model"], "gz.clinica.contrato.transferir.wizard")
        contexto = acao["context"]
        self.assertEqual(contexto["default_vinculo_id"], self.vinc_a.id)
        self.assertEqual(contexto["default_motivo_tipo"], "obito")
        self.assertEqual(contexto["default_antigo_fica"], "sai")
        self.assertIn(registro.name, contexto["default_motivo"])
        # o assistente do núcleo aceita esse contexto (os nomes dos campos são os dele)
        assistente = self.env[acao["res_model"]].with_user(self.gestor).with_context(
            **contexto).new({})
        self.assertEqual(assistente.vinculo_id, self.vinc_a)
        self.assertEqual(assistente.motivo_tipo, "obito")
        self.assertTrue(assistente.gz_pode_transferir)

    def test_c2_separacao_preenche_o_novo_titular(self):
        dependente = self._dependente("Paula Separada Lima")
        registro = self._registrar("separacao", pessoa=dependente.paciente_id)
        acao = registro.with_user(self.gestor).action_gz_concluir_transferencia()
        self.assertEqual(acao["context"]["default_motivo_tipo"], "separacao")
        self.assertEqual(acao["context"]["default_novo_id"], dependente.id)
        self.assertNotIn("default_antigo_fica", acao["context"], "na separação o gestor decide")

    def test_c2_recepcao_nao_ve_nem_abre(self):
        self._dependente("Lia Dependente Lima")
        registro = self._registrar("falecimento", pessoa=self.titular_a,
                                   falecimento_data=self.emp_a._gz_hoje())
        da_recepcao = registro.with_user(self.recep_a)
        self.assertFalse(da_recepcao.gz_pode_concluir_transferencia)
        with self.assertRaises(AccessError):
            da_recepcao.action_gz_concluir_transferencia()

    def test_c2_sem_o_que_transferir_o_botao_some(self):
        # sem dependente ativo para assumir
        falecimento_sem_familia = self._registrar(
            "falecimento", pessoa=self.titular_a, falecimento_data=self.emp_a._gz_hoje())
        do_gestor = falecimento_sem_familia.with_user(self.gestor)
        self.assertFalse(do_gestor.gz_pode_concluir_transferencia, "ninguém para assumir")
        with self.assertRaisesRegex(UserError, "Não há transferência a concluir"):
            do_gestor.action_gz_concluir_transferencia()
        # faleceu um DEPENDENTE: não há titularidade a passar
        dep = self._dependente("Rui Falecido Lima")
        self._dependente("Outra Dependente Lima")
        do_dependente = self._registrar("falecimento", pessoa=dep.paciente_id,
                                        falecimento_data=self.emp_a._gz_hoje())
        self.assertFalse(do_dependente.with_user(self.gestor).gz_pode_concluir_transferencia)
        # outro motivo
        self.assertFalse(self._registrar("cobranca", frase="x").with_user(
            self.gestor).gz_pode_concluir_transferencia)
        # família que não está ativa (titular cancelado / já transferido)
        separacao = self._registrar("separacao", pessoa=dep.paciente_id)
        self.assertTrue(separacao.with_user(self.gestor).gz_pode_concluir_transferencia,
                        "premissa")
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET ativo = FALSE WHERE id = %s",
                            (self.vinc_a.id,))
        self.env.invalidate_all()
        self.assertFalse(separacao.with_user(self.gestor).gz_pode_concluir_transferencia)

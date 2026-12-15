# -*- coding: utf-8 -*-
"""Obra 2811 "simplificar sem perder", frente C — a parte do autoatendimento:

* F2.1 (ENG-3/ODO-1): a tarefa do registro `GES/` nasce no tipo "Gestão de contratos"
  (`TIPO_GESTOR`) e cai na caixa "Para o gestor"; o "Respondido em" continua lido das atividades
  arquivadas; a migração `post-20-gestor-caixa-tipo` passa as abertas do tipo antigo (idempotente);
* F2.2 (ENG-4/ENG-B2/F1.3): UMA regra de quem recebe — `_gz_adesao_responsaveis` é a regra do
  núcleo (`_gz_contato_responsaveis`), que aqui só aceita responsável ATIVO e INTERNO;
* F2.5 (condição da R2, parecer de operação): o registro vencido (prazo passado, tarefa aberta)
  entra no resumo diário que já existe, sem rotina nova.

Vermelho no código antigo (168f507): o tipo é "A fazer"; o inativo (lido sem o filtro de
arquivados) e o usuário de portal recebem a tarefa; o resumo não tem a seção "gestor"; a migração
não existe.
"""
import glob
import importlib.util
import os
from datetime import date, datetime

from freezegun import freeze_time

from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.models.gestor_caixa import TIPO_GESTOR
from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_conferencia import _Cenario

GESTOR = "gz.clinica.registro.gestor"


@tagged("post_install", "-at_install", "gz_s_c", "gz_clinica_adesao")
class TestS2811Adesao(GzClinicaTestCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar()
        cls.gestor = new_test_user(
            cls.env, login="gestor_s2811c", name="Gilda Gestora",
            groups="base.group_user,gz_clinica.group_gestor",
            company_id=cls.emp_a.id, company_ids=[(6, 0, cls.emp_a.ids)])
        cls.saiu = new_test_user(
            cls.env, login="saiu_s2811c", name="Saulo Saiu",
            groups="base.group_user,gz_clinica.group_gestor",
            company_id=cls.emp_a.id, company_ids=[(6, 0, cls.emp_a.ids)])
        cls.portal = new_test_user(
            cls.env, login="portal_s2811c", name="Paula Portal", groups="base.group_portal",
            company_id=cls.emp_a.id, company_ids=[(6, 0, cls.emp_a.ids)])
        cls.emp_a.gz_adesao_responsavel_ids = [(6, 0, (cls.gestor | cls.saiu | cls.portal).ids)]
        cls.saiu.active = False
        cls.emp_b.gz_adesao_responsavel_ids = [(5, 0, 0)]
        for empresa in (cls.emp_a, cls.emp_b):
            empresa.write({"gz_adesao_janela_inicio": 0.0, "gz_adesao_janela_fim": 24.0})
            empresa._gz_adesao_mensagens_garantir()

    def _registrar(self, env=None, **kw):
        kw.setdefault("vinculo", self.vinc_a)
        return (env or self.env)[GESTOR]._gz_registrar(
            self.emp_a, "cobranca", frase="Veio R$ 98 na conta.", autor=self.recep_a, **kw)

    # ── F2.1: a caixa do gestor ────────────────────────────────────────
    def test_ges_nasce_no_tipo_do_gestor_e_respondido_continua(self):
        tipo = self.env.ref(TIPO_GESTOR)
        with freeze_time("2026-11-13 12:00:00"):
            registro = self._registrar()
        self.assertEqual(registro.activity_ids.activity_type_id, tipo,
                         "a tarefa do GES/ cai na caixa 'Para o gestor'")
        atrasado = date(2026, 11, 18)
        self.assertEqual(registro._gz_situacao(atrasado)["texto"], "Atrasado desde 18/11")
        registro.activity_ids.with_user(self.gestor).action_feedback(feedback="Liguei.")
        self.assertFalse(registro.activity_ids, "feita: sai da caixa (arquivada)")
        situacao = registro._gz_situacao(atrasado)
        self.assertTrue(situacao["texto"].startswith("Respondido em "), situacao)
        self.assertEqual(situacao["tom"], "ok", "o 'Respondido' continua lido da arquivada")

    def test_migracao_passa_as_abertas_ao_tipo_do_gestor(self):
        caminhos = glob.glob(os.path.join(os.path.dirname(os.path.dirname(__file__)),
                                          "migrations", "*", "post-20-gestor-caixa-tipo.py"))
        self.assertEqual(len(caminhos), 1, "a migração existe (uma só)")
        spec = importlib.util.spec_from_file_location("gz_s2811c_migracao", caminhos[0])
        migracao = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migracao)
        registro = self._registrar()
        todo = self.env.ref("mail.mail_activity_data_todo")
        antiga = registro.activity_schedule("mail.mail_activity_data_todo", summary="Antiga",
                                            user_id=self.gestor.id)
        feita = registro.activity_schedule("mail.mail_activity_data_todo", summary="Feita",
                                           user_id=self.gestor.id)
        feita.action_archive()
        migracao.migrate(self.env.cr, "19.0.5.46.0")
        self.assertEqual(antiga.activity_type_id, self.env.ref(TIPO_GESTOR))
        self.assertEqual(feita.activity_type_id, todo, "a feita (histórico) não muda")
        migracao.migrate(self.env.cr, "19.0.5.46.0")      # idempotente: nada a fazer
        self.assertEqual(antiga.activity_type_id, self.env.ref(TIPO_GESTOR))

    # ── F2.2: uma regra de quem recebe ─────────────────────────────────
    def test_usuario_inativo_em_responsaveis_nao_recebe_tarefa(self):
        """ENG-B2/F1.3: o inativo (quem saiu da clínica) e o de portal ficam fora — também
        quando quem chama lê sem o filtro de arquivados."""
        for rotulo, env in (("padrão", self.env),
                            ("active_test=False", self.env(context=dict(
                                self.env.context, active_test=False)))):
            with self.subTest(rotulo):
                registro = self._registrar(env=env)
                self.assertEqual(registro.activity_ids.user_id, self.gestor)
                self.assertEqual(env["res.company"].browse(self.emp_a.id)
                                 ._gz_adesao_responsaveis(), self.gestor)
        self.assertFalse(self.env[GESTOR]._gz_vai_ao_administrador(self.emp_a))

    def test_uma_regra_so_de_quem_recebe(self):
        """`_gz_adesao_responsaveis` = `_gz_contato_responsaveis` (o núcleo), nas duas unidades;
        a tarefa do termo (`_gz_responsavel_atividade`) usa o mesmo filtro."""
        for empresa in (self.emp_a, self.emp_b):
            self.assertEqual(empresa._gz_adesao_responsaveis(),
                             empresa._gz_contato_responsaveis())
        self.assertEqual(self.emp_a._gz_adesao_responsaveis_validos(), self.gestor)
        # só o inativo na lista: não recebe; vai ao administrador (plano F2.2, dono 09/11)
        self.emp_b.gz_adesao_responsavel_ids = [(6, 0, self.saiu.ids)]
        self.assertEqual(self.emp_b._gz_adesao_responsaveis(), self.env.ref("base.user_admin"))
        self.assertFalse(self.emp_b._gz_adesao_responsaveis_validos())
        self.assertTrue(self.env[GESTOR]._gz_vai_ao_administrador(self.emp_b))

    def test_unidade_sem_responsavel_vai_ao_gestor_da_unidade(self):
        # Decisão do coordenador (28/11): sem responsável, a regra do núcleo — os gestores ativos
        # e internos da unidade; só sem nenhum, o administrador. Vermelho no b0be523 (ia direto ao
        # administrador mesmo com gestor na unidade).
        gabi = new_test_user(self.env, login="gestor_b_s2811c", name="Gabi Gestora B",
                             groups="base.group_user,gz_clinica.group_gestor",
                             company_id=self.emp_b.id, company_ids=[(6, 0, self.emp_b.ids)])
        registro = self.env[GESTOR]._gz_registrar(self.emp_b, "cobranca", frase="x",
                                                  autor=self.recep_a, vinculo=self.vinc_b)
        self.assertIn(gabi, registro.activity_ids.user_id)
        self.assertNotIn(self.env.ref("base.user_admin"), registro.activity_ids.user_id)
        self.assertFalse(self.env[GESTOR]._gz_vai_ao_administrador(self.emp_b))

    # ── F2.5: o registro vencido no resumo diário ──────────────────────
    def test_registro_vencido_entra_no_resumo_diario(self):
        Adesao = self.env["gz.clinica.adesao"]
        with freeze_time("2026-11-13 12:00:00"):            # resposta até terça, 17/11
            registro = self._registrar()

        def gestor(agora):
            dados = Adesao._gz_resumo_diario_dados(self.emp_a, agora)
            return dados, {s["chave"]: s for s in dados["secoes"]}.get("gestor")

        _dados, secao = gestor(datetime(2026, 11, 17, 12, 0))
        self.assertFalse(secao, "no dia do prazo ainda não venceu")
        dados, secao = gestor(datetime(2026, 11, 18, 12, 0))
        self.assertTrue(secao, "vencido com a tarefa aberta: entra no resumo")
        self.assertEqual([i["pedido"] for i in secao["itens"]], [registro.name])
        self.assertIn("17/11", secao["itens"][0]["detalhe"])
        self.assertEqual(secao["antigo"], "há 9 h", "atrasado desde 0 h de 18/11 em Brasília")
        self.assertNotIn("R$ 98", str(secao), "a frase da recepção nunca vai ao resumo")
        self.assertGreaterEqual(dados["total"], 1, "conta no total: o resumo sai")
        self.assertIn("Gestor sem resposta no prazo: 1", Adesao._gz_resumo_diario_texto(dados))
        # a outra unidade não vê
        self.assertNotIn("gestor", [s["chave"] for s in Adesao._gz_resumo_diario_dados(
            self.emp_b, datetime(2026, 11, 18, 12, 0))["secoes"]])
        registro.activity_ids.with_user(self.gestor).action_feedback(feedback="Liguei.")
        self.assertFalse(gestor(datetime(2026, 11, 18, 12, 0))[1], "respondido: sai do resumo")

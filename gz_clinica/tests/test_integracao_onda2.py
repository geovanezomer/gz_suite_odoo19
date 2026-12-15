# -*- coding: utf-8 -*-
"""Integrador da onda 2 do upgrade clínico (12/10/2026).

Rodar: --test-tags gz_up_int2

Cada classe fixa uma correção feita na integração das nove tarefas da
onda 2 (todas falham contra o código da tag `onda2-tarefas`):

* **remarcar apaga a confirmação em TODO canal** (A1 × A5): o portal
  limpava à mão; a recepção, o app, a extensão e o MCP remarcavam e a
  consulta seguia "Confirmada" para um horário que o paciente nunca
  confirmou. A regra mora em `gz_remarcar`;
* **"tratamento sem consulta futura" é uma regra só** (R2 × R3): os
  Contatos a fazer escondiam o tratamento de quem tinha QUALQUER consulta
  marcada, e o relatório de orçamentos ignorava a sessão desta manhã. As
  duas listas usam `plano.tratamento._gz_sql_consulta_do_tratamento`;
* **a faixa "Precisa de ação" abre a tela dos Contatos a fazer** no motivo
  (R1 × R2), não uma lista crua;
* **toda ação do `gz_clinica` com `search_default_*` aponta para um
  filtro que existe** (fila de atendimento e solicitações do portal
  abriam sem o filtro que prometiam).
"""
from datetime import datetime, time, timedelta

import pytz
from lxml import etree

from odoo import fields
from odoo.fields import Command
from odoo.tests import tagged
from odoo.tools.safe_eval import safe_eval

from .comum import GzClinicaTestCase

FUSO = "America/Sao_Paulo"


class _BaseInt2(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = FUSO
        cls.empresa.gz_validar_agenda_profissional = False
        cls.Consulta = cls.env["gz.clinica.consulta"]
        Tipo = cls.env["gz.clinica.tipo.consulta"]
        cls.servico_med = Tipo.create(
            {"name": "Consulta médica (INT2)", "tipo": "medica"})
        cls.servico_odo = Tipo.create(
            {"name": "Consulta odontológica (INT2)", "tipo": "odontologica"})
        Employee = cls.env["hr.employee"]
        cls.medico = Employee.create({
            "name": "Dr. Médico (INT2)", "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": cls.empresa.id,
            "gz_tipo_consulta_padrao_id": cls.servico_med.id})
        cls.dentista = Employee.create({
            "name": "Dra. Dentista (INT2)", "is_profissional_saude": True,
            "tipo_profissional": "dentista", "company_id": cls.empresa.id,
            "gz_tipo_consulta_padrao_id": cls.servico_odo.id})
        cls._seq = 0

    # ── tempo no fuso da FILIAL ───────────────────────────────────────
    @classmethod
    def _hoje(cls):
        return cls.empresa._gz_hoje()

    @classmethod
    def _utc(cls, dia, hora=10, minuto=0):
        local = pytz.timezone(FUSO).localize(
            datetime.combine(dia, time(hora, minuto)))
        return local.astimezone(pytz.UTC).replace(tzinfo=None)

    @classmethod
    def _consulta(cls, paciente, quando, profissional=None, deslocar=True,
                  **extra):
        """Cada consulta 40 min depois da anterior (`deslocar`): o mesmo
        profissional nunca colide."""
        profissional = profissional or cls.medico
        cls._seq += 1
        if deslocar:
            quando += timedelta(minutes=40 * (cls._seq % 12))
        vals = {
            "paciente_id": paciente.id,
            "profissional_id": profissional.id,
            "tipo_consulta_id": (cls.servico_odo
                                 if profissional == cls.dentista
                                 else cls.servico_med).id,
            "data_hora": quando,
            "company_id": cls.empresa.id,
        }
        vals.update(extra)
        return cls.Consulta.create(vals)


# ══════════════════════════════════════════════════════════════════════
# A1 × A5 — remarcar apaga a confirmação, em todo canal
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_int2")
class TestRemarcarApagaConfirmacao(_BaseInt2):

    def _confirmada(self):
        paciente = self._gz_paciente("Paciente confirmou (INT2)")
        consulta = self._consulta(
            paciente, self._utc(self._hoje() + timedelta(days=3), 9))
        consulta.gz_marcar_confirmacao("confirmada", "telefone")
        self.assertEqual(consulta.gz_confirmada, "confirmada")
        return consulta

    def _assert_sem_confirmacao(self, consulta):
        self.assertFalse(consulta.gz_confirmada,
                         "Confirmou o horário antigo; o novo pede resposta")
        self.assertFalse(consulta.gz_confirmada_canal)
        self.assertFalse(consulta.gz_confirmada_em)

    def test_recepcao_remarca_e_a_confirmacao_cai(self):
        consulta = self._confirmada()
        agendada = consulta.gz_remarcar(
            self._utc(self._hoje() + timedelta(days=5), 14))
        self.assertEqual(agendada, consulta)
        self.assertEqual(consulta.gz_remarcacoes, 1)
        self._assert_sem_confirmacao(consulta)

    def test_app_e_extensao_remarcam_e_a_confirmacao_cai(self):
        for hora, canal in enumerate(("app", "whatsapp", "assistente"), 13):
            consulta = self._confirmada()
            consulta.with_context(gz_canal=canal).gz_remarcar(
                self._utc(self._hoje() + timedelta(days=6), hora),
                motivo_tipo="clinica")
            self._assert_sem_confirmacao(consulta)

    def test_assistente_escolher_horario_remarca_e_a_confirmacao_cai(self):
        consulta = self._confirmada()
        self.env["gz.clinica.reagendar.wizard"].create({
            "consulta_id": consulta.id,
            "data_hora_nova": self._utc(self._hoje() + timedelta(days=7), 8),
        }).action_reagendar()
        self._assert_sem_confirmacao(consulta)

    def test_falta_remarcada_nasce_sem_confirmacao_e_a_falta_fica(self):
        paciente = self._gz_paciente("Paciente faltou (INT2)")
        falta = self._consulta(
            paciente, self._utc(self._hoje() - timedelta(days=2), 9),
            estado="falta", gz_confirmada="confirmada",
            gz_confirmada_canal="whatsapp")
        nova = falta.gz_remarcar(
            self._utc(self._hoje() + timedelta(days=4), 10))
        self.assertNotEqual(nova, falta)
        self._assert_sem_confirmacao(nova)
        self.assertEqual(falta.gz_confirmada, "confirmada",
                         "A falta é fato: a confirmação dela não muda")


# ══════════════════════════════════════════════════════════════════════
# R2 × R3 — "tratamento aprovado sem consulta futura": uma regra só
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_int2")
class TestTratamentoSemConsultaRegraUnica(_BaseInt2):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Plano = cls.env["gz.clinica.plano.tratamento"]
        cls.Pendente = cls.env["gz.clinica.contato.pendente"]

    def _plano(self, nome):
        paciente = self._gz_paciente(nome + " (INT2)")
        return self.Plano.create({
            "paciente_id": paciente.id,
            "company_id": self.empresa.id,
            "profissional_id": self.dentista.id,
            "estado": "aprovado",
            "linha_ids": [Command.create({
                "descricao": "Restauração (INT2)", "quantidade": 1,
                "valor_unitario": 150.0})],
        })

    def _nos_contatos(self, planos):
        self.Pendente.invalidate_model()
        return self.Plano.browse(self.Pendente.search([
            ("motivo", "=", "tratamento"),
            ("origem_model", "=", self.Plano._name),
            ("origem_id", "in", planos.ids),
        ]).mapped("origem_id"))

    def _no_relatorio(self, planos):
        """O filtro "Aprovados sem consulta futura" do REL-15."""
        planos.invalidate_recordset(["gz_tem_consulta_futura"])
        return self.Plano.search([
            ("id", "in", planos.ids),
            ("estado", "in", ("aprovado", "em_execucao")),
            ("percentual_concluido", "<", 100),
            ("gz_tem_consulta_futura", "=", False),
        ])

    def test_as_duas_listas_dao_o_mesmo_resultado(self):
        futuro = self._hoje() + timedelta(days=5)
        sem_nada = self._plano("Sem consulta")
        com_a_dentista = self._plano("Com a dentista")
        self._consulta(com_a_dentista.paciente_id, self._utc(futuro, 9),
                       profissional=self.dentista)
        com_outro = self._plano("Só consulta médica")
        self._consulta(com_outro.paciente_id, self._utc(futuro, 10))
        sessao = self._plano("Sessão com outro profissional")
        self._consulta(sessao.paciente_id, self._utc(futuro, 11),
                       tipo_visita="sessao")
        na_cadeira = self._plano("Na cadeira agora")
        self._consulta(na_cadeira.paciente_id, self._utc(self._hoje(), 0),
                       profissional=self.dentista, deslocar=False,
                       estado="em_atendimento")
        cancelada = self._plano("Consulta cancelada")
        self._consulta(cancelada.paciente_id, self._utc(futuro, 12),
                       profissional=self.dentista).gz_cancelar(
            "paciente_desmarcou")

        todos = (sem_nada | com_a_dentista | com_outro | sessao | na_cadeira
                 | cancelada)
        esperado = sem_nada | com_outro | cancelada
        self.assertEqual(self._no_relatorio(todos), esperado)
        self.assertEqual(self._nos_contatos(todos), esperado)

    def test_consulta_medica_nao_esconde_o_tratamento_parado(self):
        """O vermelho dos Contatos: a consulta com OUTRO profissional (que
        não é sessão) não serve ao tratamento dentário."""
        plano = self._plano("Tratamento parado com consulta médica")
        self._consulta(plano.paciente_id,
                       self._utc(self._hoje() + timedelta(days=3), 9))
        self.assertEqual(self._nos_contatos(plano), plano)
        self.assertFalse(plano.gz_tem_consulta_futura)

    def test_sessao_de_hoje_cedo_conta_no_relatorio(self):
        """O vermelho do relatório: a sessão desta manhã ainda aberta (o
        paciente na cadeira) é tratamento agendado — "de hoje em diante",
        o mesmo marco dos Contatos."""
        plano = self._plano("Sessão desta manhã")
        self._consulta(plano.paciente_id, self._utc(self._hoje(), 0),
                       profissional=self.dentista, deslocar=False,
                       estado="em_atendimento")
        self.assertTrue(plano.gz_tem_consulta_futura)
        self.assertFalse(self._no_relatorio(plano))
        self.assertFalse(self._nos_contatos(plano))


# ══════════════════════════════════════════════════════════════════════
# R1 × R2 — a faixa "Precisa de ação" abre a tela dos Contatos a fazer
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_int2")
class TestFaixaDeAcaoAbreOsContatos(_BaseInt2):

    def test_motivo_abre_a_acao_dos_contatos_filtrada(self):
        paciente = self._gz_paciente("Faltou anteontem (INT2)")
        self._consulta(paciente,
                       self._utc(self._hoje() - timedelta(days=2), 9),
                       estado="falta")
        Indicadores = self.env["gz.clinica.indicadores"]
        acoes = {item["codigo"]: item for item in Indicadores._gz_acoes(
            "recepcao", Indicadores._gz_periodo(), self.env.companies)}
        self.assertIn("contato_falta", acoes)
        acao = acoes["contato_falta"]["acao"]
        self.assertEqual(
            acao.get("id"), self.env.ref("gz_clinica.action_contatos_fazer").id,
            "A tela dos Contatos a fazer (com os botões), não uma lista crua")
        self.assertEqual(acao["context"].get("searchpanel_default_motivo"),
                         "falta")
        self.assertNotIn(("motivo", "=", "falta"),
                         [tuple(t) for t in acao["domain"]
                          if isinstance(t, (list, tuple))],
                         "O motivo vem pelo painel lateral: dá para trocar")


# ══════════════════════════════════════════════════════════════════════
# Ações do gz_clinica: `search_default_*` aponta para filtro que existe
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_int2")
class TestFiltroPadraoDasAcoesExiste(_BaseInt2):

    def test_search_default_aponta_para_filtro_da_busca(self):
        """Filtro padrão inexistente é ignorado em silêncio pelo cliente
        web: a tela abre com TUDO e ninguém percebe. Achados na integração:
        a fila de atendimento (`search_default_hoje`) e as solicitações do
        portal (`search_default_pendente`)."""
        dados = self.env["ir.model.data"].search([
            ("module", "=", "gz_clinica"),
            ("model", "=", "ir.actions.act_window")])
        avaliacao = {"uid": self.env.uid, "user": self.env.user,
                     "active_id": 1, "active_ids": [1], "context": {},
                     "context_today": fields.Date.today,
                     "allowed_company_ids": self.env.companies.ids}
        quebradas = []
        for dado in dados:
            acao = self.env["ir.actions.act_window"].browse(dado.res_id)
            if "search_default_" not in (acao.context or ""):
                continue
            contexto = safe_eval(acao.context, dict(avaliacao))
            arch = self.env[acao.res_model].get_views(
                [(acao.search_view_id.id or False, "search")]
            )["views"]["search"]["arch"]
            busca = etree.fromstring(arch)
            nomes = {no.get("name") for no in busca.iter("filter", "field")}
            for chave in contexto:
                if (chave.startswith("search_default_")
                        and chave[len("search_default_"):] not in nomes):
                    quebradas.append("%s: %s" % (dado.name, chave))
        self.assertFalse(quebradas)

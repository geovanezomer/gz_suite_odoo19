# -*- coding: utf-8 -*-
"""Correções pontuais (tarefa T11).

Rodar: --test-tags gz_up_t11

1. Savepoint nas integrações que "nunca derrubam nada"
------------------------------------------------------
`gz.clinica.acesso.log.gz_registrar`, `gz.clinica.api.auditoria.gz_registrar`
e `gz.clinica.api.idempotencia.gz_gravar` engolem a exceção de propósito:
auditoria e idempotência são acessórias, e o atendimento não pode cair por
causa delas. Mas `try/except` em volta de comando SQL, sem savepoint, só
engole o Python: o PostgreSQL marca a transação inteira como abortada, e o
comando seguinte do MESMO atendimento falha com "current transaction is
aborted". O log não derrubava a consulta na hora — derrubava logo depois,
e com um erro que aponta para o lugar errado.

Cada teste provoca uma falha real de banco dentro do `try` (chave
estrangeira, NOT NULL, UNIQUE) e prova que a transação continua usável e
que o que veio antes dela continua gravado.

2. "Meus atendimentos" mostra a agenda do dia (A18)
---------------------------------------------------
A ação escondia as consultas `agendada`: o profissional não via quem ainda
ia chegar. Agora mostra o dia inteiro, menos o que já terminou.

3. Chamar paciente declarado uma vez
------------------------------------
`view_consulta_chamar_paciente_list` e `action_chamar_paciente` estavam
declarados duas vezes em `meus_atendimentos_views.xml`; valia o segundo,
silenciosamente. Fica uma declaração, com o conteúdo que a equipe já usa.
"""
from datetime import datetime

from freezegun import freeze_time
from lxml import etree

from odoo import fields
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged
from odoo.tools import file_path, mute_logger
from odoo.tools.safe_eval import safe_eval

from .comum import contexto_do_cliente


FUSO = "America/Sao_Paulo"


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t11")
class TestSavepointNasIntegracoes(TransactionCase):
    """Vermelho 1: falha simulada dentro do `try` não envenena a
    transação."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Savepoint T11", "is_paciente": True})

    def _parceiro_inexistente(self):
        """Id que não existe em `res_partner`: o INSERT do log falha na
        chave estrangeira (falha do BANCO, não do Python)."""
        self.env.cr.execute(
            "SELECT COALESCE(MAX(id), 0) + 100000 FROM res_partner")
        return self.env["res.partner"].browse(self.env.cr.fetchone()[0])

    def _assert_transacao_utilizavel(self):
        # SQL direto, sem cache: numa transação abortada o PostgreSQL
        # recusa até um SELECT 1.
        self.env.cr.execute("SELECT 1")
        self.assertEqual(self.env.cr.fetchone()[0], 1)

    def test_log_de_prontuario_que_falha_no_banco_nao_envenena_a_transacao(self):
        Log = self.env["gz.clinica.acesso.log"]
        antes = self.env["res.partner"].create(
            {"name": "Gravado antes do log", "is_paciente": True})
        fantasma = self._parceiro_inexistente()
        with mute_logger("odoo.sql_db",
                         "odoo.addons.gz_clinica.models.gz_acesso_log"):
            self.assertFalse(Log.gz_registrar(fantasma))
        self._assert_transacao_utilizavel()
        # O que o mesmo atendimento gravou antes continua lá...
        self.assertTrue(antes.exists())
        # ...e o próximo registro grava normalmente.
        registro = Log.gz_registrar(self.paciente)
        self.assertTrue(registro)
        self.assertEqual(registro.paciente_id, self.paciente)

    def test_auditoria_da_api_que_falha_no_banco_nao_envenena_a_transacao(self):
        Auditoria = self.env["gz.clinica.api.auditoria"]
        antes = self.env["res.partner"].create(
            {"name": "Gravado antes da auditoria", "is_paciente": True})
        # `endpoint` é obrigatório: vazio, o INSERT falha no NOT NULL.
        with mute_logger("odoo.sql_db",
                         "odoo.addons.gz_clinica.models.api_sessao"):
            falhou = Auditoria.gz_registrar(
                self.paciente, False, False, "GET", 200)
        self.assertFalse(falhou)
        self._assert_transacao_utilizavel()
        self.assertTrue(antes.exists())
        gravado = Auditoria.gz_registrar(
            self.paciente, False, "/api/v1/perfil", "GET", 200)
        self.assertEqual(gravado.endpoint, "/api/v1/perfil")
        self.assertEqual(gravado.paciente_nome, self.paciente.name)

    def test_chave_de_idempotencia_repetida_nao_envenena_a_transacao(self):
        """A corrida que o `except` existe para tratar: duas requisições
        com a mesma chave, a segunda perde no UNIQUE."""
        Idem = self.env["gz.clinica.api.idempotencia"]
        endpoint = "/api/v1/agendar"
        gravou = Idem.gz_gravar(
            "chave-t11", self.paciente, endpoint, {"id": 1}, 200)
        with mute_logger("odoo.sql_db"):
            perdeu = Idem.gz_gravar(
                "chave-t11", self.paciente, endpoint, {"id": 2}, 200)
        self._assert_transacao_utilizavel()
        # A resposta que vale na repetição é a primeira.
        self.assertEqual(
            Idem.gz_buscar("chave-t11", self.paciente, endpoint),
            {"resposta": {"id": 1}, "status": 200})
        # Quem perde a corrida fica sabendo (para desfazer a própria
        # operação e devolver a memorizada).
        self.assertTrue(gravou)
        self.assertFalse(perdeu)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t11")
class TestMeusAtendimentosHoje(TransactionCase):
    """Vermelho 4: a ação "Meus atendimentos" mostra a agendada de hoje.

    O relógio fica parado numa quarta às 10h de Brasília (13h UTC): a
    consulta "de hoje" das 12h é futura (a trava de passado aceita) e cai
    dentro do dia do domínio, a qualquer hora em que a suíte rode.
    """

    AGORA_UTC = "2031-03-12 13:00:00"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        empresa = cls.env.company
        empresa.partner_id.tz = FUSO
        empresa.gz_validar_agenda_profissional = False
        Tipo = cls.env["gz.clinica.tipo.consulta"]
        cls.tipo_medica = Tipo.create({"name": "Consulta T11 A18",
                                       "tipo": "medica"})
        cls.tipo_odonto = Tipo.create({"name": "Avaliação T11 A18",
                                       "tipo": "odontologica"})
        cls.medico = cls._usuario("medico_a18", "group_medico")
        cls.dentista = cls._usuario("dentista_a18", "group_dentista")
        Emp = cls.env["hr.employee"]
        cls.prof_medico = Emp.create({
            "name": "Dr. Agenda do Dia", "is_profissional_saude": True,
            "tipo_profissional": "medico", "user_id": cls.medico.id})
        cls.prof_dentista = Emp.create({
            "name": "Dra. Agenda do Dia", "is_profissional_saude": True,
            "tipo_profissional": "dentista", "user_id": cls.dentista.id})
        cls.prof_colega = Emp.create({
            "name": "Dr. Colega do Dia", "is_profissional_saude": True,
            "tipo_profissional": "medico"})
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente A18", "is_paciente": True})
        cls.paciente_2 = cls.env["res.partner"].create(
            {"name": "Paciente A18 (2)", "is_paciente": True})

    @classmethod
    def _usuario(cls, login, grupo):
        return cls.env["res.users"].create({
            "name": login, "login": "t11_%s" % login, "tz": FUSO,
            "group_ids": [Command.set([
                cls.env.ref("base.group_user").id,
                cls.env.ref("gz_clinica.%s" % grupo).id])],
        })

    def _consulta(self, profissional, quando, tipo=None, paciente=None,
                  **extra):
        vals = {
            "paciente_id": (paciente or self.paciente).id,
            "profissional_id": profissional.id,
            "tipo_consulta_id": (tipo or self.tipo_medica).id,
            "data_hora": quando,
        }
        vals.update(extra)
        return self.Consulta.create(vals)

    def _da_acao(self, xmlid, usuario):
        """Os registros que a ação mostra ao usuário: o domínio avaliado
        como o cliente avalia (`uid`, `context_today()` no fuso dele) e a
        busca com as regras de acesso dele."""
        acao = self.env.ref(xmlid)
        hoje = fields.Date.context_today(
            self.env["res.partner"].with_user(usuario))
        dominio = safe_eval(acao.domain, contexto_do_cliente(
            usuario.tz, hoje, usuario.id))
        return self.Consulta.with_user(usuario).search(dominio)

    def test_meus_atendimentos_mostra_a_agendada_de_hoje(self):
        with freeze_time(self.AGORA_UTC):
            agendada = self._consulta(
                self.prof_medico, datetime(2031, 3, 12, 15))
            na_espera = self._consulta(
                self.prof_medico, datetime(2031, 3, 12, 16),
                paciente=self.paciente_2, estado="sala_espera")
            amanha = self._consulta(
                self.prof_medico, datetime(2031, 3, 13, 15))
            do_colega = self._consulta(
                self.prof_colega, datetime(2031, 3, 12, 15),
                paciente=self.paciente_2)
            self.assertEqual(agendada.estado, "agendada")
            vistas = self._da_acao(
                "gz_clinica.action_meus_atendimentos_medico", self.medico)
        self.assertIn(agendada, vistas,
                      "O profissional precisa ver quem ainda vai chegar.")
        self.assertIn(na_espera, vistas)
        self.assertNotIn(amanha, vistas)
        self.assertNotIn(do_colega, vistas)

    def test_espelho_odontologico_tambem_mostra_a_agendada_de_hoje(self):
        with freeze_time(self.AGORA_UTC):
            agendada = self._consulta(
                self.prof_dentista, datetime(2031, 3, 12, 15),
                tipo=self.tipo_odonto)
            vistas = self._da_acao(
                "gz_clinica.action_meus_atendimentos_odonto", self.dentista)
        self.assertIn(agendada, vistas)

    def test_o_que_ja_terminou_continua_fora(self):
        """Finalizada, cancelada e falta não são agenda do dia."""
        for xmlid in ("gz_clinica.action_meus_atendimentos_medico",
                      "gz_clinica.action_meus_atendimentos_odonto"):
            estados = self._estados_excluidos(xmlid)
            self.assertEqual(estados, {"finalizada", "cancelada", "falta"},
                             xmlid)

    def _estados_excluidos(self, xmlid):
        dominio = safe_eval(self.env.ref(xmlid).domain, contexto_do_cliente(
            FUSO, datetime(2031, 3, 12).date()))
        termos = [t for t in dominio
                  if isinstance(t, (list, tuple)) and t[0] == "estado"]
        self.assertEqual(len(termos), 1, xmlid)
        self.assertEqual(termos[0][1], "not in", xmlid)
        return set(termos[0][2])

    # ── Duplicatas de "Chamar paciente" ───────────────────────────────

    def test_cada_registro_declarado_uma_vez_no_arquivo(self):
        """Duas declarações do mesmo xmlid no mesmo arquivo: a segunda
        sobrescreve a primeira campo a campo, e quem lê a primeira
        acredita numa tela que não existe."""
        arvore = etree.parse(
            file_path("gz_clinica/views/meus_atendimentos_views.xml"))
        ids = [r.get("id") for r in arvore.iter("record")]
        repetidos = sorted({i for i in ids if ids.count(i) > 1})
        self.assertFalse(repetidos, "Declarados mais de uma vez: %s"
                         % ", ".join(repetidos))

    def test_chamar_paciente_mantem_o_que_a_equipe_ja_usa(self):
        """O conteúdo que valia (o da segunda declaração) e o endereço
        da primeira continuam: tirar a duplicata não muda a tela."""
        acao = self.env.ref("gz_clinica.action_chamar_paciente")
        lista = self.env.ref("gz_clinica.view_consulta_chamar_paciente_list")
        self.assertEqual(acao.path, "clinica-chamar-paciente")
        self.assertEqual(acao.view_id, lista)
        self.assertEqual(
            self._estados_excluidos("gz_clinica.action_chamar_paciente"),
            {"agendada", "sala_espera", "finalizada", "cancelada", "falta"})
        arco = etree.fromstring(lista.arch)
        self.assertEqual(
            [f.get("name") for f in arco.iter("field")][:2],
            ["data_hora", "paciente_id"])
        self.assertEqual(arco.find("button").get("string"),
                         "Chamar e Atender")

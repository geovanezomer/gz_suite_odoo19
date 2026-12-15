# -*- coding: utf-8 -*-
"""Feriados e recessos da clínica.

**O que isto resolve.** Fechar num dia exigia lançar ausência para cada
profissional, um por um. Bastava esquecer um para a agenda dele
continuar oferecendo vaga com a porta fechada.

`test_recesso_cobre_o_periodo_inteiro` é o caso que motivou: o recesso
de fim de ano, que não é um dia — são duas semanas.

E `test_data_fim_vazia_vale_so_um_dia` fixa a decisão de modelagem:
feriado é o recesso em que início e fim coincidem, e por isso não há
dois modelos.
"""
from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_fechamento")
class TestFechamento(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Fechamento = cls.env["gz.clinica.fechamento"]
        cls.Consulta = cls.env["gz.clinica.consulta"]
        # Fuso fixado (o "amanhã 14:00" UTC precisa cair no dia fechado no
        # relógio da filial) e grade semanal desligada: a recusa tem de vir
        # do fechamento, não da agenda do profissional.
        cls.env.company.partner_id.tz = "America/Sao_Paulo"
        cls.env.company.gz_validar_agenda_profissional = False
        cls.paciente = cls._gz_paciente("Paciente Feriado")
        cls.prof = cls._gz_profissional()

    def _fechar(self, inicio, fim=None, **extra):
        return self.Fechamento.create(dict({
            "name": "Fechamento de teste",
            "data_inicio": inicio,
            "data_fim": fim,
        }, **extra))

    # ── Um dia e período ─────────────────────────────────────────────

    def test_data_fim_vazia_vale_so_um_dia(self):
        """Feriado é o recesso em que início e fim coincidem — por isso
        não há dois modelos."""
        hoje = fields.Date.context_today(self.Fechamento)
        self._fechar(hoje)
        self.assertTrue(self.Fechamento.gz_fechado_em(hoje))
        self.assertFalse(
            self.Fechamento.gz_fechado_em(fields.Date.add(hoje, days=1)),
            "Sem data_fim, o dia seguinte NÃO pode estar fechado.")

    def test_recesso_cobre_o_periodo_inteiro(self):
        """**O caso que motivou isto**: o recesso de fim de ano.

        Não é um dia — são duas semanas, e cada uma delas precisa sair
        da agenda.
        """
        hoje = fields.Date.context_today(self.Fechamento)
        inicio = fields.Date.add(hoje, days=10)
        fim = fields.Date.add(hoje, days=24)
        self._fechar(inicio, fim, name="Recesso de fim de ano",
                     tipo="recesso")

        for dias in (10, 17, 24):
            alvo = fields.Date.add(hoje, days=dias)
            self.assertTrue(
                self.Fechamento.gz_fechado_em(alvo),
                "Dia %s do recesso deveria estar fechado." % alvo)

        self.assertFalse(
            self.Fechamento.gz_fechado_em(fields.Date.add(hoje, days=9)),
            "A véspera não está no recesso.")
        self.assertFalse(
            self.Fechamento.gz_fechado_em(fields.Date.add(hoje, days=25)),
            "O dia seguinte ao fim não está no recesso.")

    def test_conta_os_dias(self):
        """Ajuda a conferir o recesso de relance."""
        hoje = fields.Date.context_today(self.Fechamento)
        f = self._fechar(hoje, fields.Date.add(hoje, days=14))
        self.assertEqual(f.dias, 15, "De hoje a +14 são 15 dias.")

    def test_um_dia_conta_um(self):
        f = self._fechar(fields.Date.context_today(self.Fechamento))
        self.assertEqual(f.dias, 1)

    def test_fim_antes_do_inicio_e_recusado(self):
        hoje = fields.Date.context_today(self.Fechamento)
        with self.assertRaises(ValidationError) as ctx:
            self._fechar(hoje, fields.Date.subtract(hoje, days=1))
        self.assertIn("termina antes", str(ctx.exception))

    # ── Fechamento parcial ───────────────────────────────────────────

    def test_parcial_nao_fecha_a_clinica(self):
        """Plantão em que só uma especialidade atende."""
        hoje = fields.Date.context_today(self.Fechamento)
        self._fechar(hoje, profissional_ids=[(6, 0, [self.prof.id])])
        self.assertFalse(
            self.Fechamento.gz_fechado_em(hoje),
            "Sem profissional informado, só os fechamentos GERAIS contam.")
        self.assertTrue(
            self.Fechamento.gz_fechado_em(hoje, self.prof),
            "Para o profissional listado, está fechado.")

    def test_parcial_nao_afeta_quem_esta_de_fora(self):
        outro = self.env["hr.employee"].search(
            [("id", "!=", self.prof.id)], limit=1)
        if not outro:
            self.skipTest("Base com um profissional só.")
        hoje = fields.Date.context_today(self.Fechamento)
        self._fechar(hoje, profissional_ids=[(6, 0, [self.prof.id])])
        self.assertFalse(self.Fechamento.gz_fechado_em(hoje, outro))

    # ── Efeito na agenda ─────────────────────────────────────────────

    def test_agenda_nao_oferece_vaga_em_dia_fechado(self):
        """Some da grade em silêncio, como o passado."""
        hoje = fields.Date.context_today(self.Fechamento)
        amanha = fields.Date.add(hoje, days=1)
        self._fechar(amanha, name="Feriado de teste")
        vagas = self.Consulta.gz_horarios_disponiveis(
            self.prof.id, amanha.strftime("%Y-%m-%d"))
        self.assertFalse(
            vagas, "Dia fechado não pode oferecer horário.")

    def test_salvar_em_dia_fechado_e_recusado_com_motivo(self):
        """A grade esconde; o salvamento EXPLICA.

        A recepção agenda por outros caminhos — importação, API, edição
        direta. Sem a constraint, a consulta entraria num dia em que
        ninguém vai trabalhar.
        """
        hoje = fields.Date.context_today(self.Fechamento)
        amanha = fields.Date.add(hoje, days=1)
        self._fechar(amanha, name="Independência")
        with self.assertRaises(ValidationError) as ctx:
            self.Consulta.create({
                "paciente_id": self.paciente.id,
                "profissional_id": self.prof.id,
                "data_hora": "%s 14:00:00" % amanha,
            })
        self.assertIn("Independência", str(ctx.exception))

    def test_encaixe_consciente_e_permitido(self):
        """Plantão e urgência existem. Toda regra precisa de válvula —
        e a válvula fica registrada.

        A válvula é o CAMPO ("Permitir em dia fechado", no formulário). Este
        teste passava o contexto `gz_fechamento_ok` junto com o campo, e por
        isso nunca viu que a regra só lia o contexto — que a tela não envia
        (upgrade clínico, T1a)."""
        hoje = fields.Date.context_today(self.Fechamento)
        amanha = fields.Date.add(hoje, days=1)
        self._fechar(amanha, name="Feriado")
        consulta = self.Consulta.create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "data_hora": "%s 14:00:00" % amanha,
            "gz_fechamento_ok": True,
        })
        self.assertTrue(consulta.exists())
        self.assertTrue(any("dia fechado" in (m.body or "")
                            for m in consulta.message_ids),
                        "a autorização precisa ficar registrada no histórico")

    def test_consulta_cancelada_nao_e_barrada(self):
        """Cancelar uma consulta que caiu em dia que depois virou
        feriado não pode ser impedido pela constraint."""
        hoje = fields.Date.context_today(self.Fechamento)
        amanha = fields.Date.add(hoje, days=1)
        consulta = self.Consulta.create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "data_hora": "%s 14:00:00" % amanha,
        })
        self._fechar(amanha, name="Feriado decretado depois")
        consulta.write({"estado": "cancelada"})
        self.assertEqual(consulta.estado, "cancelada")

    # ── Consulta em lote ─────────────────────────────────────────────

    def test_dias_fechados_devolve_o_conjunto(self):
        """Para quem monta grade de vários dias: uma consulta em vez de
        uma por dia."""
        hoje = fields.Date.context_today(self.Fechamento)
        self._fechar(fields.Date.add(hoje, days=2),
                     fields.Date.add(hoje, days=4))
        dias = self.Fechamento.gz_dias_fechados(
            hoje, fields.Date.add(hoje, days=10))
        self.assertEqual(len(dias), 3)
        self.assertIn(fields.Date.add(hoje, days=3), dias)

    def test_inativo_nao_fecha(self):
        """Desmarcar desfaz sem apagar — o histórico continua
        explicando por que a agenda de um dia passado estava vazia."""
        hoje = fields.Date.context_today(self.Fechamento)
        f = self._fechar(hoje)
        f.active = False
        self.assertFalse(self.Fechamento.gz_fechado_em(hoje))

    def test_rotulo_mostra_o_periodo(self):
        """"Recesso" sozinho não distingue o de 2026 do de 2027."""
        hoje = fields.Date.context_today(self.Fechamento)
        f = self._fechar(hoje, fields.Date.add(hoje, days=10),
                         name="Recesso")
        rotulo = f.display_name
        self.assertIn("Recesso", rotulo)
        self.assertIn(hoje.strftime("%d/%m"), rotulo)

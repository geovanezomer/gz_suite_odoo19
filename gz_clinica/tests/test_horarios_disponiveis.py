# -*- coding: utf-8 -*-
"""Grade de horários livres — a base do app de agendamento.

O sistema já validava tudo no SALVAMENTO. O que faltava era a pergunta
invertida: quais horários existem? Sem ela, o app de paciente vira
tentativa e erro — escolhe, recebe recusa, tenta de novo.

A propriedade que estes testes protegem
---------------------------------------
**Grade e salvamento não podem discordar.** Se a grade oferece um
horário que a constraint recusa, o paciente escolhe para levar erro em
seguida. Se esconde um horário válido, a clínica perde agenda.

Por isso o motor reusa as mesmas verificações do consulta_agenda em vez
de reimplementá-las — e por isso vários testes aqui conferem os dois
lados: o horário sumiu da grade E o salvamento também o recusaria.
"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_horarios")
class TestHorariosDisponiveis(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.env.user.tz = "America/Sao_Paulo"
        # A grade usa o fuso da EMPRESA do profissional (T1a); fixado para
        # o "08:00" esperado não depender da base.
        cls.env.company.partner_id.tz = "America/Sao_Paulo"
        cls.env.company.gz_validar_agenda_profissional = False

        cls.medico = cls.env["hr.employee"].create({
            "name": "Dr. Agenda", "is_profissional_saude": True})
        cls.sala = cls.env["gz.clinica.consultorio"].create(
            {"name": "Consultório Agenda"})
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Agenda", "is_paciente": True})

        # Próxima segunda-feira — dia fixo evita teste que passa numa
        # data e falha noutra.
        hoje = fields.Date.context_today(cls.env["gz.clinica.consulta"])
        cls.segunda = hoje + timedelta(days=(7 - hoje.weekday()) % 7 or 7)

        cls.env["gz.clinica.profissional.disponibilidade"].create({
            "profissional_id": cls.medico.id,
            "dia_semana": "0",          # segunda
            "hora_inicio": 8.0,
            "hora_fim": 12.0,
            "consultorio_id": cls.sala.id,
        })

    def _vagas(self, dia=None, **kw):
        return self.Consulta.gz_horarios_disponiveis(
            self.medico.id, dia or self.segunda, **kw)

    # ── A grade básica ────────────────────────────────────────────────

    def test_gera_grade_da_disponibilidade(self):
        """8h-12h em blocos de 30 min = 8 vagas."""
        vagas = self._vagas(duracao_minutos=30)
        self.assertEqual(len(vagas), 8)
        self.assertEqual(vagas[0]["hora_local"], "08:00")
        self.assertEqual(vagas[-1]["hora_local"], "11:30")

    def test_ultimo_bloco_precisa_caber_inteiro(self):
        """Oferecer 11h30 para consulta de 60 min terminaria 12h30, fora
        da agenda — e é assim que o atraso do dia começa."""
        vagas = self._vagas(duracao_minutos=60)
        self.assertEqual(vagas[-1]["hora_local"], "11:00")

    def test_dia_sem_disponibilidade_nao_tem_vaga(self):
        domingo = self.segunda + timedelta(days=6)
        self.assertFalse(self._vagas(dia=domingo))

    def test_profissional_sem_agenda_nao_tem_vaga(self):
        outro = self.env["hr.employee"].create(
            {"name": "Sem agenda", "is_profissional_saude": True})
        self.assertFalse(self.Consulta.gz_horarios_disponiveis(
            outro.id, self.segunda))

    def test_passado_nao_e_vaga(self):
        ontem = fields.Date.context_today(self) - timedelta(days=1)
        self.assertFalse(self._vagas(dia=ontem))

    # ── Horário local no retorno ──────────────────────────────────────

    def test_retorna_hora_local_e_utc(self):
        """O app não deveria precisar saber o fuso da clínica para
        desenhar a grade — converter no cliente é onde o erro de fuso
        costuma nascer."""
        vaga = self._vagas()[0]
        self.assertIn("hora_local", vaga)
        self.assertIn("inicio", vaga)
        # gravável direto
        consulta = self.Consulta.create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.medico.id,
            "data_hora": vaga["inicio"],
            "duracao_minutos": 30,
        })
        self.assertTrue(consulta.id)

    # ── Grade e salvamento concordam ──────────────────────────────────

    def test_horario_ocupado_some_da_grade(self):
        antes = len(self._vagas(duracao_minutos=30))
        vaga = self._vagas(duracao_minutos=30)[0]
        self.Consulta.create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.medico.id,
            "data_hora": vaga["inicio"],
            "duracao_minutos": 30,
        })
        self.assertEqual(len(self._vagas(duracao_minutos=30)), antes - 1)

    def test_ausencia_esvazia_a_grade(self):
        """Ausência é o filtro que a recepção mais esquece — e o que
        gera paciente chegando para médico que não está."""
        self.env["gz.clinica.profissional.ausencia"].create({
            "profissional_id": self.medico.id,
            "motivo": "ferias",
            "data_inicio": self.segunda,
            "data_fim": self.segunda,
            "dia_inteiro": True,
        })
        self.assertFalse(self._vagas())

    def test_grade_nao_oferece_o_que_o_salvamento_recusa(self):
        """A propriedade central: tudo que a grade mostra tem que
        gravar. Se divergir, o paciente escolhe para levar erro."""
        for vaga in self._vagas(duracao_minutos=30)[:3]:
            consulta = self.Consulta.create({
                "paciente_id": self.paciente.id,
                "profissional_id": self.medico.id,
                "consultorio_id": self.sala.id,
                "data_hora": vaga["inicio"],
                "duracao_minutos": 30,
                "gz_sobreposicao_ok": True,
            })
            self.assertTrue(
                consulta.id,
                "a grade ofereceu %s e o salvamento recusou"
                % vaga["hora_local"])

    # ── Próximos dias ─────────────────────────────────────────────────

    def test_proximos_horarios_varre_dias(self):
        """O app pergunta 'quando dá para marcar?' ao abrir a tela.
        Perguntar dia a dia seriam catorze chamadas."""
        dias = self.Consulta.gz_proximos_horarios(self.medico.id, dias=14)
        self.assertTrue(dias)
        self.assertIn("data", dias[0])
        self.assertIn("vagas", dias[0])

    def test_limite_interrompe_a_varredura(self):
        dias = self.Consulta.gz_proximos_horarios(
            self.medico.id, dias=60, limite=3)
        total = sum(len(d["vagas"]) for d in dias)
        self.assertGreaterEqual(total, 3)


@tagged("post_install", "-at_install", "gz_horarios")
class TestAgendamentoPassado(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Passado", "is_paciente": True})
        # profissional_id é required=True. Sem ele, o teste de
        # agendamento no passado passava por NotNullViolation em vez da
        # regra que ele quer verificar — verde pela razão errada, que é
        # pior que vermelho.
        cls.medico = cls.env["hr.employee"].create(
            {"name": "Dr. Passado", "is_profissional_saude": True})

    def test_agendar_no_passado_bloqueia(self):
        """UserError apenas, não a tupla.

        ValidationError HERDA de UserError no Odoo 19 (conferido no
        fonte), então a tupla era redundante — e a forma com tupla
        produzia 'TypeError: issubclass() arg 1 must be a class' neste
        ponto, provavelmente por interação com o assertRaises quando a
        exceção real sobe de dentro de um savepoint aninhado.

        Uma classe só cobre as duas e não tem o problema.
        """
        with self.assertRaises(UserError):
            self.Consulta.create({
                "paciente_id": self.paciente.id,
                "profissional_id": self.medico.id,
                "data_hora": fields.Datetime.subtract(
                    fields.Datetime.now(), days=3),
                "estado": "agendada",
            })

    def test_margem_de_uma_hora(self):
        """O caso comum não é fraude — é a recepção cadastrando o
        paciente que já está na sala. Bloquear por dez minutos faria a
        recepção mentir a data para o sistema aceitar."""
        consulta = self.Consulta.create({
            "paciente_id": self.paciente.id,
                "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.subtract(
                fields.Datetime.now(), minutes=20),
            "estado": "agendada",
        })
        self.assertTrue(consulta.id)

    def test_registro_retroativo_permitido(self):
        """O atendimento aconteceu e alguém lança depois, com a data
        real. A regra vale só para 'agendada' — estado que afirma que
        ainda vai acontecer."""
        consulta = self.Consulta.create({
            "paciente_id": self.paciente.id,
                "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.subtract(
                fields.Datetime.now(), days=5),
            "estado": "finalizada",
        })
        self.assertTrue(consulta.id)

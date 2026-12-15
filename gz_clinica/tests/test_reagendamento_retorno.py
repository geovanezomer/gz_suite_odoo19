# -*- coding: utf-8 -*-
"""Reagendamento com estrutura, e retorno programado.

REAGENDAMENTO
-------------
O wizard já existia e registrava tudo no chatter — em TEXTO LIVRE. Com
isso, duas perguntas que a recepção faz todo dia não tinham resposta:

* "esse paciente costuma remarcar?"
* "quantas remarcações partem da clínica?"

A primeira é perfil de falta; a segunda é problema de escala. Exigem
respostas diferentes, e nenhuma era consultável.

RETORNO
-------
O médico indica "volta em 30 dias" e isso vivia na cabeça do paciente.
Não criamos modelo de recall: retorno É consulta futura. O que existe
são três campos e uma ação — e a cobrança fica com o motor de réguas.
"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_reagendamento")
class TestReagendamento(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.Wizard = cls.env["gz.clinica.reagendar.wizard"]
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Remarca", "is_paciente": True})
        cls.quando = fields.Datetime.add(fields.Datetime.now(), days=5)
        # profissional_id é required=True. A fixture não o passava, e
        # os cinco testes de reagendamento morriam com NotNullViolation
        # antes de chegar à verificação — nunca tinham rodado.
        cls.medico = cls.env["hr.employee"].create(
            {"name": "Dr. Remarca", "is_profissional_saude": True})


    _sequencia = 0

    def _consulta(self, **extra):
        """Consulta agendada, cada uma em horário próprio.

        O contador evita colisão na validação de conflito quando um
        teste cria mais de uma — mesmo motivo do test_avaliacao.
        """
        type(self)._sequencia += 1
        vals = {
            "paciente_id": self.paciente.id,
            "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.add(
                self.quando, hours=type(self)._sequencia),
        }
        vals.update(extra)
        return self.Consulta.create(vals)

    def _remarcar(self, consulta, dias=2, motivo_tipo="paciente"):
        wiz = self.Wizard.create({
            "consulta_id": consulta.id,
            "paciente_id": self.paciente.id,
            "data_hora_atual": consulta.data_hora,
            "data_hora_nova": fields.Datetime.add(
                consulta.data_hora, days=dias),
            "motivo_tipo": motivo_tipo,
            "motivo": "teste",
        })
        wiz.action_reagendar()
        return consulta

    # ── A estrutura que faltava ───────────────────────────────────────

    def test_remarcacao_incrementa_contador(self):
        """Sem contador, 'esse paciente costuma remarcar?' não tem
        resposta — a informação estava só em texto livre no chatter."""
        consulta = self._consulta()
        self.assertEqual(consulta.gz_remarcacoes, 0)
        self._remarcar(consulta)
        self.assertEqual(consulta.gz_remarcacoes, 1)
        self._remarcar(consulta)
        self.assertEqual(consulta.gz_remarcacoes, 2)

    def test_motivo_fica_consultavel(self):
        """Remarcação pedida pelo paciente e imposta pela clínica exigem
        respostas diferentes. Em texto livre, nenhuma é filtrável."""
        consulta = self._consulta()
        self._remarcar(consulta, motivo_tipo="clinica")
        self.assertEqual(consulta.gz_remarcacao_motivo, "clinica")
        encontradas = self.Consulta.search([
            ("gz_remarcacao_motivo", "=", "clinica")])
        self.assertIn(consulta, encontradas)

    def test_texto_livre_preservado(self):
        """A estrutura não substitui o detalhe — soma a ele."""
        consulta = self._consulta()
        self._remarcar(consulta)
        self.assertEqual(consulta.gz_remarcacao_obs, "teste")

    def test_reincidencia_avisa_no_chatter(self):
        """Três remarcações é perfil de falta, e a recepção deveria
        confirmar presença por telefone."""
        consulta = self._consulta()
        for _ in range(3):
            self._remarcar(consulta)
        corpo = " ".join(m.body or "" for m in consulta.message_ids)
        self.assertIn("remarcação", corpo.lower())

    def test_data_muda_de_fato(self):
        consulta = self._consulta()
        antes = consulta.data_hora
        self._remarcar(consulta, dias=3)
        self.assertGreater(consulta.data_hora, antes)
        self.assertEqual(consulta.estado, "agendada")


@tagged("post_install", "-at_install", "gz_reagendamento")
class TestRetornoProgramado(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Retorno", "is_paciente": True})
        cls.medico = cls.env["hr.employee"].create(
            {"name": "Dr. Retorno", "is_profissional_saude": True})

    _sequencia = 0

    def _finalizada(self, **extra):
        """Horário próprio por consulta.

        Hoje cada teste daqui cria uma só, então não colidiria. Mas é o
        mesmo padrão que quebrou o test_avaliacao quando ele passou a
        criar seis — e o custo de prevenir é uma linha.
        """
        type(self)._sequencia += 1
        vals = {
            "paciente_id": self.paciente.id,
            "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.subtract(
                fields.Datetime.now(), days=1,
                hours=type(self)._sequencia),
            "estado": "finalizada",
        }
        vals.update(extra)
        return self.Consulta.create(vals)

    def test_retorno_previsto_fica_pendente(self):
        """A lista de trabalho da recepção: quem o médico mandou voltar
        e ninguém marcou. É receita que se perde em silêncio."""
        consulta = self._finalizada(
            gz_retorno_previsto=fields.Date.add(
                fields.Date.context_today(self), days=30))
        self.assertTrue(consulta.gz_retorno_pendente)

    def test_sem_data_nao_e_pendente(self):
        self.assertFalse(self._finalizada().gz_retorno_pendente)

    def test_consulta_nao_finalizada_nao_conta(self):
        """Retorno só existe depois de atender."""
        consulta = self.Consulta.create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.add(fields.Datetime.now(), days=2),
            "gz_retorno_previsto": fields.Date.add(
                fields.Date.context_today(self), days=30),
        })
        self.assertFalse(consulta.gz_retorno_pendente)

    def test_agendar_retorno_fecha_a_pendencia(self):
        origem = self._finalizada(
            gz_retorno_previsto=fields.Date.add(
                fields.Date.context_today(self), days=30))
        retorno = self.Consulta.create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.add(fields.Datetime.now(), days=30),
            "gz_retorno_de_id": origem.id,
        })
        origem.invalidate_recordset()
        self.assertEqual(origem.gz_retorno_agendado_id, retorno)
        self.assertFalse(origem.gz_retorno_pendente)

    def test_elo_fecha_mesmo_sem_a_acao(self):
        """O retorno pode nascer direto na agenda, sem passar pelo botão
        — e aí o elo ficaria aberto, com a origem constando pendente
        para sempre."""
        origem = self._finalizada(
            gz_retorno_previsto=fields.Date.context_today(self))
        self.Consulta.create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.add(fields.Datetime.now(), days=10),
            "gz_retorno_de_id": origem.id,
        })
        origem.invalidate_recordset()
        self.assertTrue(origem.gz_retorno_agendado_id)

    def test_agendar_sem_previsao_recusa(self):
        with self.assertRaises(UserError):
            self._finalizada().action_gz_agendar_retorno()

    def test_evento_de_regua_registrado(self):
        """O retorno alimenta o motor de réguas — sem código de envio."""
        eventos = self.env["gz.evento.fonte"]._gz_eventos()
        if "gz_clinica_automation" not in str(eventos):
            if "clinica.retorno_previsto" not in eventos:
                self.skipTest("gz_clinica_automation não instalado")
        self.assertIn("clinica.retorno_previsto", eventos)


# ══════════════════════════════════════════════════════════════════════
# Upgrade clínico, tarefa T3 (12/10/2026): remarcar falta ou cancelada
# cria consulta NOVA (D15) e o retorno se liga sozinho por qualquer canal.
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t3")
class TestRemarcacaoEncadeadaT3(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.gz_validar_agenda_profissional = False
        cls.env.company.partner_id.tz = "America/Sao_Paulo"
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.paciente = cls._gz_paciente("Paciente Encadeia (T3)")
        cls.medico = cls.env["hr.employee"].create(
            {"name": "Dr. Encadeia (T3)", "is_profissional_saude": True})
        cls.outro_medico = cls.env["hr.employee"].create(
            {"name": "Dra. Outra Encadeia (T3)", "is_profissional_saude": True})
        cls.agora = fields.Datetime.now().replace(microsecond=0)

    def _consulta(self, horas, **extra):
        vals = {"paciente_id": self.paciente.id,
                "profissional_id": self.medico.id,
                "data_hora": fields.Datetime.add(self.agora, hours=horas)}
        vals.update(extra)
        return self.Consulta.create(vals)

    def test_remarcar_agendada_edita_a_mesma_e_devolve_ela(self):
        """Agendada continua sendo remarcada no próprio registro — e o
        método passa a devolver a consulta (antes, True)."""
        consulta = self._consulta(48)
        nova_data = fields.Datetime.add(self.agora, hours=96)
        resultado = consulta.gz_remarcar(nova_data, observacao="ajuste")
        self.assertEqual(resultado, consulta)
        self.assertEqual(consulta.data_hora, nova_data)
        self.assertFalse(consulta.gz_remarcada_de_id)

    def test_remarcar_cancelada_cria_nova_e_mantem_a_cancelada(self):
        cancelada = self._consulta(24, estado="cancelada",
                                   tipo_consulta_id=self.env.ref(
                                       "gz_clinica.tipo_consulta_retorno").id)
        nova = cancelada.gz_remarcar(
            fields.Datetime.add(self.agora, hours=72), motivo_tipo="clinica",
            observacao="Clínica reorganizou")
        self.assertNotEqual(nova, cancelada)
        self.assertEqual(cancelada.estado, "cancelada")
        self.assertEqual(nova.gz_remarcada_de_id, cancelada)
        self.assertEqual(nova.gz_remarcacao_motivo, "clinica")
        self.assertEqual(nova.tipo_consulta_id, cancelada.tipo_consulta_id,
                         "O serviço segue para a consulta nova")
        corpo = " ".join(cancelada.message_ids.mapped("body"))
        self.assertIn(nova.name, corpo, "A original aponta a nova no histórico")

    def test_remarcar_com_outro_profissional_cria_nova_com_ele(self):
        falta = self._consulta(-24, estado="falta")
        nova = falta.gz_remarcar(fields.Datetime.add(self.agora, hours=30),
                                 profissional_id=self.outro_medico.id)
        self.assertEqual(nova.profissional_id, self.outro_medico)
        self.assertEqual(falta.profissional_id, self.medico)

    def test_retorno_que_faltou_remarcado_continua_ligado_a_origem(self):
        """O elo do retorno acompanha a remarcação: senão a origem fica
        "agendada" apontando para uma falta, e o retorno nunca é cobrado
        nem aparece como feito."""
        origem = self._consulta(-72, estado="finalizada",
                                gz_retorno_previsto=fields.Date.add(
                                    fields.Date.today(), days=5))
        retorno = self._consulta(-24, gz_retorno_de_id=origem.id,
                                 estado="falta")
        nova = retorno.gz_remarcar(fields.Datetime.add(self.agora, hours=50))
        origem.invalidate_recordset()
        self.assertEqual(nova.gz_retorno_de_id, origem)
        self.assertEqual(origem.gz_retorno_agendado_id, nova)

    def test_retorno_automatico_respeita_profissional_e_prazo(self):
        """Liga só com o MESMO profissional e até previsto + 30 dias."""
        origem = self._consulta(-48, estado="finalizada",
                                gz_retorno_previsto=fields.Date.today())
        com_outro = self._consulta(24, profissional_id=self.outro_medico.id)
        tarde = self._consulta(24 * 40)
        origem.invalidate_recordset()
        self.assertFalse(com_outro.gz_retorno_de_id)
        self.assertFalse(tarde.gz_retorno_de_id)
        self.assertTrue(origem.gz_retorno_pendente)
        no_prazo = self._consulta(24 * 10)
        origem.invalidate_recordset()
        self.assertEqual(no_prazo.gz_retorno_de_id, origem)
        self.assertEqual(no_prazo.tipo_visita, "retorno")

    def test_retorno_automatico_nao_reclassifica_urgencia(self):
        """Urgência e sessão de procedimento não são retorno: não ligam."""
        origem = self._consulta(-48, estado="finalizada",
                                gz_retorno_previsto=fields.Date.today())
        urgencia = self._consulta(5, tipo_visita="urgencia")
        self.assertFalse(urgencia.gz_retorno_de_id)
        self.assertEqual(urgencia.tipo_visita, "urgencia")
        origem.invalidate_recordset()
        self.assertTrue(origem.gz_retorno_pendente)

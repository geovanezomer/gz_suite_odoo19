# -*- coding: utf-8 -*-
"""Classificação do agendamento: tipo, serviço, canal e remarcação (tarefa T3).

Os nove vermelhos declarados na decisão do upgrade clínico (§4.2, T3) estão
aqui, numerados `test_v1_...` a `test_v9_...`, na mesma ordem. Cada um falha
contra o código da onda 0:

1. "Agendar retorno" abre com tipo Retorno e às 08:00 do horário da filial
   (antes: tipo Consulta e 12:00 UTC, 9h em São Paulo). Desde a A5, pelo
   assistente "Escolher horário": a vaga das 08:00 é a da filial.
2. Consulta marcada pelo portal (usuário share) para quem tem retorno
   pendente com o mesmo profissional fecha o elo — antes só o botão fechava.
3. A especialidade do atendimento fica congelada quando o cadastro do
   profissional muda.
4. Canal: share = portal, contexto `gz_canal` = o canal dele, interno =
   recepção (antes: vazio).
5. `is_encaixe` e tipo "encaixe" são a mesma verdade, nos dois sentidos.
6. Teleatendimento não ocupa sala: a sala informada é limpa e não conflita.
7. A duração vem do serviço (antes: sempre 30).
8. Dentista com serviço padrão odontológico gera código "ODO" sem que o
   canal precise conhecer o id do serviço.
9. Remarcar uma falta cria consulta NOVA ligada à original, e a falta
   continua contando no limite do plano.

Rodar: --test-tags gz_up_t3
"""
from datetime import datetime, time, timedelta

import pytz

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from .comum import GzClinicaTestCase


class _BaseT3(GzClinicaTestCase):
    """Fixture comum: filial em São Paulo, agenda sem validação de grade."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        # Configuração fixada: a validação de grade e o fuso da filial
        # mudariam o motivo de uma recusa (armadilha da skill).
        cls.empresa.gz_validar_agenda_profissional = False
        cls.empresa.partner_id.tz = "America/Sao_Paulo"
        cls.Consulta = cls.env["gz.clinica.consulta"]
        Servico = cls.env["gz.clinica.tipo.consulta"]
        cls.servico_med = Servico.create({
            "name": "Consulta (T3)", "tipo": "medica", "duracao_padrao": 30})
        cls.servico_longo = Servico.create({
            "name": "Avaliação longa (T3)", "tipo": "medica",
            "duracao_padrao": 45})
        cls.servico_odonto = Servico.create({
            "name": "Avaliação odonto (T3)", "tipo": "odontologica",
            "duracao_padrao": 40})
        Especialidade = cls.env["gz.clinica.especialidade"]
        cls.esp_clinica = Especialidade.create({"name": "Clínica geral (T3)"})
        cls.esp_cardio = Especialidade.create({"name": "Cardiologia (T3)"})
        Empregado = cls.env["hr.employee"]
        cls.medico = Empregado.create({
            "name": "Dr. Classifica (T3)", "is_profissional_saude": True,
            "tipo_profissional": "medico",
            "especialidade_id": cls.esp_clinica.id})
        cls.outro_medico = Empregado.create({
            "name": "Dra. Outra (T3)", "is_profissional_saude": True,
            "tipo_profissional": "medico"})
        cls.dentista = Empregado.create({
            "name": "Dra. Odonto (T3)", "is_profissional_saude": True,
            "tipo_profissional": "dentista",
            "gz_tipo_consulta_padrao_id": cls.servico_odonto.id})
        cls.paciente = cls._gz_paciente("Paciente Classificação (T3)")
        cls.outro_paciente = cls._gz_paciente("Outro Paciente (T3)")
        cls.sala = cls.env["gz.clinica.consultorio"].create(
            {"name": "Sala 1 (T3)"})
        cls.sala_livre = cls.env["gz.clinica.consultorio"].create(
            {"name": "Sala 2 (T3)"})
        cls.portal = cls.env["res.users"].create({
            "name": "Portal (T3)", "login": "portal_t3_classificacao",
            "group_ids": [(6, 0, [cls.env.ref("base.group_portal").id])]})

    # ── tempo no fuso da FILIAL (nunca o do usuário) ──────────────────
    def _hoje_local(self):
        return datetime.now(self.empresa._gz_fuso()).date()

    def _utc(self, dia, hora=10, minuto=0):
        """UTC ingênuo de `dia` às `hora`:`minuto` locais da filial."""
        fuso = self.empresa._gz_fuso()
        local = fuso.localize(datetime.combine(dia, time(hora, minuto)))
        return local.astimezone(pytz.UTC).replace(tzinfo=None)

    def _quando(self, dias=3, hora=10, minuto=0):
        return self._utc(self._hoje_local() + timedelta(days=dias),
                         hora, minuto)

    def _vals(self, **extra):
        vals = {
            "paciente_id": self.paciente.id,
            "profissional_id": self.medico.id,
            "data_hora": self._quando(),
        }
        vals.update(extra)
        return vals

    def _pelo_portal(self, vals):
        """Como o controlador do portal: usuário share, com `sudo`."""
        return self.Consulta.with_user(self.portal).sudo().create(vals)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t3")
class TestTipoAgendamento(_BaseT3):

    # ── 1 ─────────────────────────────────────────────────────────────
    def test_v1_agendar_retorno_abre_com_tipo_retorno_as_8h_locais(self):
        """O botão abria o formulário às 12:00 UTC (9h em São Paulo) e com
        o tipo "Consulta": o retorno nascia classificado errado e num
        horário que ninguém escolheu.

        Desde a A5 o botão abre o assistente "Escolher horário" (contrato
        novo, integrador da onda 2): já com tipo Retorno e o profissional
        da consulta, e a vaga das 08:00 é a das 08:00 da FILIAL (11:00 UTC
        em São Paulo). O retorno nasce nela, tipado e ligado à origem."""
        previsto = self._hoje_local() + timedelta(days=30)
        self.env["gz.clinica.profissional.disponibilidade"].create({
            "profissional_id": self.medico.id,
            "dia_semana": str(previsto.weekday()),
            "hora_inicio": 8.0, "hora_fim": 11.0})
        origem = self.Consulta.create(self._vals(
            data_hora=self._quando(-2, 9), estado="finalizada",
            gz_retorno_previsto=previsto))
        acao = origem.action_gz_agendar_retorno()
        self.assertEqual(acao["res_model"], "gz.clinica.reagendar.wizard")
        assistente = Form(self.env[acao["res_model"]].with_context(
            **acao["context"])).save()
        self.assertEqual(assistente.tipo_visita, "retorno")
        self.assertEqual(assistente.profissional_id, self.medico)
        vaga = assistente.vaga_ids.filtered(
            lambda v: v.dia == previsto and v.hora_local == "08:00")
        self.assertEqual(len(vaga), 1, "A vaga das 08:00 locais existe")
        self.assertEqual(vaga.inicio, self._utc(previsto, 8),
                         "08:00 no fuso da filial (11:00 UTC em São Paulo)")
        vaga.escolhida = True
        assistente.action_reagendar()
        retorno = origem.gz_retorno_agendado_id
        self.assertEqual(retorno.tipo_visita, "retorno")
        self.assertEqual(retorno.data_hora, self._utc(previsto, 8))
        self.assertEqual(retorno.gz_retorno_de_id, origem)

    # ── 2 ─────────────────────────────────────────────────────────────
    def test_v2_portal_com_retorno_pendente_fecha_o_elo(self):
        """Retorno marcado pelo portal, pelo app ou pelo assistente ficava
        "pendente" para sempre: só o botão preenchia `gz_retorno_de_id`, e a
        lista de retornos a cobrar mostrava quem já tinha voltado."""
        origem = self.Consulta.create(self._vals(
            data_hora=self._quando(-5, 9), estado="finalizada",
            gz_retorno_previsto=self._hoje_local() + timedelta(days=20)))
        self.assertTrue(origem.gz_retorno_pendente)
        nova = self._pelo_portal(self._vals(data_hora=self._quando(15, 10)))
        origem.invalidate_recordset()
        self.assertEqual(nova.gz_retorno_de_id, origem)
        self.assertEqual(origem.gz_retorno_agendado_id, nova)
        self.assertFalse(origem.gz_retorno_pendente)
        self.assertEqual(nova.tipo_visita, "retorno")

    # ── 3 ─────────────────────────────────────────────────────────────
    def test_v3_especialidade_congelada_apos_trocar_a_do_profissional(self):
        """O relatório por especialidade tem de contar o que foi o
        atendimento, não o cadastro de hoje do profissional."""
        consulta = self.Consulta.create(self._vals())
        self.assertEqual(consulta.gz_especialidade_id, self.esp_clinica)
        self.medico.especialidade_id = self.esp_cardio
        consulta.invalidate_recordset()
        self.assertEqual(consulta.gz_especialidade_id, self.esp_clinica,
                         "O histórico não muda com o cadastro")
        nova = self.Consulta.create(self._vals(data_hora=self._quando(4)))
        self.assertEqual(nova.gz_especialidade_id, self.esp_cardio,
                         "A consulta nova já nasce com a especialidade atual")

    # ── 4 ─────────────────────────────────────────────────────────────
    def test_v4_canal_share_portal_contexto_assistente_interno_recepcao(self):
        """Sem o canal, o gestor não sabe se o portal e o assistente
        trazem paciente ou só ocupam a recepção."""
        interna = self.Consulta.create(self._vals(data_hora=self._quando(3, 8)))
        assistente = self.Consulta.with_context(gz_canal="assistente").create(
            self._vals(data_hora=self._quando(3, 9)))
        portal = self._pelo_portal(self._vals(data_hora=self._quando(3, 10)))
        self.assertEqual(interna.gz_canal, "recepcao")
        self.assertEqual(assistente.gz_canal, "assistente")
        self.assertEqual(portal.gz_canal, "portal")

    # ── 5 ─────────────────────────────────────────────────────────────
    def test_v5_encaixe_e_tipo_encaixe_nos_dois_sentidos(self):
        """Uma verdade só (D1c). As APIs da recepção e do MCP continuam
        mandando `is_encaixe=True` — e o tipo tem de acompanhar."""
        pelo_tipo = self.Consulta.create(self._vals(
            data_hora=self._quando(3, 8), tipo_visita="encaixe",
            encaixe_motivo="Dor aguda"))
        self.assertTrue(pelo_tipo.is_encaixe,
                        "Tipo encaixe marca o encaixe")
        pela_api = self.Consulta.create(self._vals(
            data_hora=self._quando(3, 9), tipo_visita="consulta",
            is_encaixe=True, encaixe_motivo="Pedido da extensão"))
        self.assertEqual(pela_api.tipo_visita, "encaixe",
                         "is_encaixe=True (APIs atuais) vira tipo encaixe")
        pela_api.write({"is_encaixe": False})
        self.assertEqual(pela_api.tipo_visita, "consulta",
                         "Desmarcar o encaixe devolve o tipo consulta")
        pelo_tipo.write({"tipo_visita": "retorno"})
        self.assertFalse(pelo_tipo.is_encaixe,
                         "Trocar o tipo desmarca o encaixe")

    # ── 6 ─────────────────────────────────────────────────────────────
    def test_v6_teleatendimento_nao_ocupa_sala(self):
        """Prova o comportamento, não a existência do campo: a sala
        informada some, e uma sala ocupada no mesmo horário não recusa o
        teleatendimento."""
        tele = self.Consulta.create(self._vals(
            data_hora=self._quando(3, 8), tipo_visita="teleatendimento",
            consultorio_id=self.sala_livre.id,
            gz_teleatendimento_link="https://sala.exemplo.com.br/t3"))
        self.assertFalse(tele.consultorio_id,
                         "Teleatendimento não reserva sala")
        # Sala ocupada por outro profissional no mesmo horário.
        self.Consulta.create({
            "paciente_id": self.outro_paciente.id,
            "profissional_id": self.outro_medico.id,
            "consultorio_id": self.sala.id,
            "data_hora": self._quando(3, 10),
        })
        tele_2 = self.Consulta.create(self._vals(
            data_hora=self._quando(3, 10), tipo_visita="teleatendimento",
            consultorio_id=self.sala.id))
        self.assertFalse(tele_2.consultorio_id)
        # Presencial que vira teleatendimento libera a sala.
        presencial = self.Consulta.create(self._vals(
            data_hora=self._quando(3, 14), consultorio_id=self.sala_livre.id))
        presencial.write({"tipo_visita": "teleatendimento"})
        self.assertFalse(presencial.consultorio_id)

    # ── 7 ─────────────────────────────────────────────────────────────
    def test_v7_duracao_vem_do_servico(self):
        """A grade oferecia a vaga pela duração do serviço e a consulta era
        gravada com 30 minutos: vaga de 45 vendida como 30 (A11)."""
        consulta = self.Consulta.create(self._vals(
            tipo_consulta_id=self.servico_longo.id))
        self.assertEqual(consulta.duracao_minutos, 45)
        self.assertEqual(consulta.data_hora_fim,
                         consulta.data_hora + timedelta(minutes=45))
        ajustada = self.Consulta.create(self._vals(
            data_hora=self._quando(5), tipo_consulta_id=self.servico_longo.id,
            duracao_minutos=50))
        self.assertEqual(ajustada.duracao_minutos, 50,
                         "Duração informada vence a do serviço")
        consulta.write({"tipo_consulta_id": self.servico_med.id})
        self.assertEqual(consulta.duracao_minutos, 30,
                         "Trocar o serviço traz a duração dele")

    # ── 8 ─────────────────────────────────────────────────────────────
    def test_v8_dentista_com_servico_padrao_odonto_gera_odo(self):
        """Portal, app e assistente não mandam serviço: caíam no primeiro
        por id ("Primeira Vez", médico) e a consulta do dentista saía
        "MED" (A10)."""
        consulta = self.Consulta.create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.dentista.id,
            "data_hora": self._quando(),
        })
        self.assertEqual(consulta.tipo_consulta_id, self.servico_odonto)
        self.assertTrue(consulta.name.startswith("ODO/"), consulta.name)
        self.assertEqual(consulta.duracao_minutos, 40)

    # ── 9 ─────────────────────────────────────────────────────────────
    def test_v9_remarcar_falta_cria_nova_e_a_falta_conta_no_limite(self):
        """Remarcar editava a própria falta: o limite de faltas e o
        no-show ficavam errados (A6, D15)."""
        convenio = self.env["res.partner"].create({
            "name": "Cooperativa (T3)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 36.0})
        self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano com limite de faltas (T3)",
            "convenio_id": convenio.id, "vigencia_inicio": "2020-01-01",
            "faltas_max": 1, "faltas_periodo_dias": 90})
        associado = self._gz_paciente(
            "Associado faltoso (T3)", vat="529.982.247-25")
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": associado.id, "convenio_id": convenio.id,
            "numero_identificacao": "UC-T3"})
        falta = self.Consulta.create({
            "paciente_id": associado.id, "profissional_id": self.medico.id,
            "data_hora": self._quando(-3, 10), "estado": "falta"})

        try:
            resultado = falta.gz_remarcar(
                self._quando(4, 10), motivo_tipo="paciente",
                observacao="Faltou e pediu outra data")
        except UserError as erro:
            # Na onda 0 a remarcação EDITAVA a falta, e a trava do
            # prontuário fechado (`gz_prontuario_imutavel`) recusava:
            # o botão "Reagendar" aparecia na falta e não funcionava.
            self.fail("Remarcar a falta foi recusado: %s" % erro)

        self.assertIsInstance(resultado, type(falta),
                              "gz_remarcar devolve a consulta agendada")
        self.assertNotEqual(resultado, falta, "Nasce uma consulta nova")
        self.assertEqual(resultado.gz_remarcada_de_id, falta)
        self.assertEqual(resultado.estado, "agendada")
        self.assertEqual(resultado.data_hora, self._quando(4, 10))
        self.assertEqual(resultado.gz_remarcacoes, 1)
        self.assertEqual(falta.estado, "falta", "A falta fica no histórico")
        desde = fields.Datetime.now() - timedelta(days=90)
        self.assertEqual(self.Consulta.search_count([
            ("paciente_id", "=", associado.id), ("estado", "=", "falta"),
            ("data_hora", ">=", desde)]), 1)
        with self.assertRaisesRegex(UserError, "suspenso"):
            self.Consulta.with_user(self.portal).sudo().create({
                "paciente_id": associado.id,
                "profissional_id": self.medico.id,
                "data_hora": self._quando(6, 10)})

    # ── complementares (não são vermelhos declarados) ────────────────
    def test_servico_do_contexto_vence_o_padrao_do_profissional(self):
        """`default_tipo_consulta_id` é escolha deliberada de quem abriu a
        tela: o padrão do profissional não pode atropelá-la."""
        consulta = self.Consulta.with_context(
            default_tipo_consulta_id=self.servico_longo.id).create({
                "paciente_id": self.paciente.id,
                "profissional_id": self.dentista.id,
                "data_hora": self._quando(),
            })
        self.assertEqual(consulta.tipo_consulta_id, self.servico_longo)

    def test_dentista_sem_servico_padrao_usa_um_odontologico(self):
        """Sem serviço padrão, o dentista recebe o primeiro serviço
        odontológico — e não o "Primeira Vez" médico."""
        dentista = self.env["hr.employee"].create({
            "name": "Dr. Sem Padrão (T3)", "is_profissional_saude": True,
            "tipo_profissional": "dentista"})
        consulta = self.Consulta.create({
            "paciente_id": self.paciente.id,
            "profissional_id": dentista.id,
            "data_hora": self._quando(),
        })
        self.assertEqual(consulta.tipo_consulta_id.tipo, "odontologica")
        self.assertTrue(consulta.name.startswith("ODO/"), consulta.name)

    def test_canal_invalido_no_contexto_e_ignorado(self):
        """Contexto com valor fora da lista não pode derrubar o create."""
        consulta = self.Consulta.with_context(gz_canal="pombo").create(
            self._vals())
        self.assertEqual(consulta.gz_canal, "recepcao")

    def test_onchange_profissional_traz_o_servico_padrao(self):
        """Na tela: escolher o dentista troca o serviço genérico pelo
        padrão dele, e a duração acompanha."""
        from odoo.tests import Form
        with Form(self.Consulta) as form:
            form.paciente_id = self.paciente
            form.profissional_id = self.dentista
            form.data_hora = self._quando()
            self.assertEqual(form.tipo_consulta_id, self.servico_odonto)
            self.assertEqual(form.duracao_minutos, 40)
            form.tipo_visita = "teleatendimento"
            self.assertFalse(form.consultorio_id)

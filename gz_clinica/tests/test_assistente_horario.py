# -*- coding: utf-8 -*-
"""Assistente "Escolher horário": remarcar e agendar retorno (tarefa A5).

Rodar: --test-tags gz_up_a5

O que mudou e por quê
---------------------
O assistente de remarcar (`gz.clinica.reagendar.wizard`) abria em "agora" e
pedia data e hora digitadas no escuro, mais uma "Origem" e um "Motivo" em
texto obrigatório (parecer_ux A13). A recepção chutava um horário, levava o
erro de conflito ou de agenda e tentava outro. O botão "Agendar retorno"
abria o formulário da consulta às 08:00 da data prevista, sem mostrar vaga
nenhuma (A12).

Agora o assistente lista as próximas vagas por dia, da MESMA fonte do portal
e do app (`gz_horarios_disponiveis`, hora local da filial do profissional),
e a recepcionista só escolhe. Campos: profissional, serviço, "Quem pediu" e
um detalhe opcional. Sem vaga, oferece o encaixe com motivo (a única
digitação de data que sobra). "Agendar retorno" abre o mesmo assistente,
com tipo retorno e o profissional da consulta. Depois de confirmar, abre a
consulta que `gz_remarcar` devolveu — a NOVA, quando a origem é falta ou
cancelada (D15).

Os `test_vermelho_N_*` são os vermelhos declarados (decisao_admin §4.3, A5,
e o pedido do coordenador). Os demais protegem o restante da entrega e o
contrato de quem já cria o assistente por código (MCP e extensão).

Fixture: o profissional é de uma filial em Manaus (UTC-4) e o usuário e o
contexto estão em UTC. Com tudo no mesmo fuso, um dia ou uma hora tirados
do fuso errado passariam despercebidos.
"""
from datetime import datetime, time, timedelta

import pytz

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged

FUSO_A = "America/Sao_Paulo"
FUSO_B = "America/Manaus"


def _utc(dia, hora, fuso=FUSO_B):
    """(dia, hora local decimal, fuso) → datetime UTC ingênuo."""
    horas = int(hora)
    minutos = int(round((hora - horas) * 60))
    local = pytz.timezone(fuso).localize(
        datetime.combine(dia, time(horas, minutos)))
    return local.astimezone(pytz.UTC).replace(tzinfo=None)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_a5")
class TestAssistenteHorario(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Navegador e usuário em UTC: a hora da vaga tem de vir da FILIAL.
        cls.env.user.tz = "UTC"
        cls.env = cls.env(context=dict(cls.env.context, tz="UTC"))
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.Wizard = cls.env["gz.clinica.reagendar.wizard"]

        cls.empresa_a = cls.env.company
        cls.empresa_b = cls.env["res.company"].create(
            {"name": "Unidade Manaus (A5)"})
        cls.empresa_a.partner_id.tz = FUSO_A
        cls.empresa_b.partner_id.tz = FUSO_B
        for empresa in cls.empresa_a | cls.empresa_b:
            # Agenda validada (o caso real): fora da faixa só com encaixe.
            empresa.gz_validar_agenda_profissional = True

        TipoConsulta = cls.env["gz.clinica.tipo.consulta"]
        cls.servico = TipoConsulta.create(
            {"name": "Consulta A5", "tipo": "medica", "duracao_padrao": 30})
        cls.servico_longo = TipoConsulta.create(
            {"name": "Avaliação longa A5", "tipo": "medica",
             "duracao_padrao": 60})
        cls.sala = cls.env["gz.clinica.consultorio"].create({
            "name": "Sala A5", "company_id": cls.empresa_b.id,
            "duracao_limpeza_minutos": 0})

        Employee = cls.env["hr.employee"].with_company(cls.empresa_b)
        cls.medico = Employee.create({
            "name": "Dra. Escolhe Horário (A5)",
            "is_profissional_saude": True, "tipo_profissional": "medico",
            "company_id": cls.empresa_b.id,
            "gz_tipo_consulta_padrao_id": cls.servico.id})
        cls.sem_agenda = Employee.create({
            "name": "Dr. Sem Agenda (A5)",
            "is_profissional_saude": True, "tipo_profissional": "medico",
            "company_id": cls.empresa_b.id,
            "gz_tipo_consulta_padrao_id": cls.servico.id})
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Escolhe (A5)", "is_paciente": True})
        cls.outro_paciente = cls.env["res.partner"].create(
            {"name": "Outro Paciente (A5)", "is_paciente": True})

        # Dias relativos ao "hoje" da filial do profissional; nada cai hoje
        # (a grade descarta o que já passou, e o teste ficaria do relógio).
        cls.hoje = cls.empresa_b._gz_hoje()
        cls.d1 = cls.hoje + timedelta(days=1)     # manhã 08–10
        cls.d3 = cls.hoje + timedelta(days=3)     # tarde 14–16
        Disp = cls.env["gz.clinica.profissional.disponibilidade"]
        for dia, ini, fim in ((cls.d1, 8.0, 10.0), (cls.d3, 14.0, 16.0)):
            Disp.create({
                "profissional_id": cls.medico.id,
                "dia_semana": str(dia.weekday()),
                "hora_inicio": ini, "hora_fim": fim,
                "consultorio_id": cls.sala.id})

        # Agenda que não é trivial: um horário ocupado por outra paciente e
        # meia tarde de ausência na segunda semana.
        cls._consulta_cls(cls.outro_paciente, _utc(cls.d1, 8.5))
        cls.env["gz.clinica.profissional.ausencia"].create({
            "profissional_id": cls.medico.id,
            "company_id": cls.empresa_b.id,
            "dia_inteiro": False,
            "data_inicio": cls.d3 + timedelta(days=7),
            "data_fim": cls.d3 + timedelta(days=7),
            "hora_inicio": 15.0, "hora_fim": 16.0})

    # ── Auxiliares ─────────────────────────────────────────────────────
    @classmethod
    def _consulta_cls(cls, paciente, quando, **extra):
        vals = {
            "paciente_id": paciente.id,
            "profissional_id": cls.medico.id,
            "tipo_consulta_id": cls.servico.id,
            "data_hora": quando,
        }
        vals.update(extra)
        return cls.Consulta.create(vals)

    def _consulta(self, quando, **extra):
        return self._consulta_cls(self.paciente, quando, **extra)

    def _form(self, consulta, da_tela=True, **contexto):
        """O assistente como a tela abre: pelo botão da consulta (o cliente
        web acrescenta `active_model`/`active_id` nos botões de ação)."""
        ctx = {"default_consulta_id": consulta.id}
        if da_tela:
            ctx.update(active_model="gz.clinica.consulta",
                       active_id=consulta.id)
        ctx.update(contexto)
        return Form(self.Wizard.with_context(**ctx))

    @staticmethod
    def _escolher(form, condicao=None):
        """Liga a chave "Escolher" da primeira vaga que atende `condicao`
        (como a recepcionista: um clique). Devolve os valores da vaga."""
        for indice, valores in enumerate(form.vaga_ids._records):
            if condicao is None or condicao(valores):
                with form.vaga_ids.edit(indice) as linha:
                    linha.escolhida = True
                return valores
        raise AssertionError("Nenhuma vaga atende à condição.")

    def _vagas_do_portal(self, profissional, dias, **kw):
        """O que o portal mostra: `portal_paciente.py`, rota
        `/my/consulta/<id>/reagendar`, chama `gz_horarios_disponiveis` com
        `sudo()`, dia a dia, na empresa do usuário do portal (aqui a A)."""
        Consulta = self.Consulta.with_company(self.empresa_a).sudo()
        return [
            (dia, vaga["hora_local"], vaga["inicio"])
            for dia in dias
            for vaga in Consulta.gz_horarios_disponiveis(
                profissional.id, dia, **kw)
        ]

    @staticmethod
    def _vagas_do_assistente(wizard):
        return [(v.dia, v.hora_local, fields.Datetime.to_string(v.inicio))
                for v in wizard.vaga_ids.sorted("inicio")]

    def _janela(self, inicio):
        return [inicio + timedelta(days=n) for n in range(14)]

    # ══════════════════════════════════════════════════════════════════
    # Vermelhos
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_1_vagas_iguais_as_do_portal(self):
        """Uma fonte de verdade: a recepção e o paciente veem as MESMAS
        vagas. Antes não havia lista nenhuma no assistente — só um campo de
        data e hora que abria em "agora"."""
        consulta = self._consulta(_utc(self.d1 + timedelta(days=7), 8.0))
        wizard = self._form(consulta).save()

        self.assertEqual(wizard.data_inicio, self.hoje,
                         "Começa no hoje da filial do profissional")
        obtido = self._vagas_do_assistente(wizard)
        esperado = self._vagas_do_portal(self.medico, self._janela(self.hoje))
        self.assertEqual(obtido, esperado)
        # E não por estarem as duas vazias ou no fuso errado: hora local de
        # Manaus, com o horário ocupado, a ausência e a própria consulta
        # fora da lista.
        por_dia = {}
        for dia, hora, _inicio in obtido:
            por_dia.setdefault(dia, []).append(hora)
        self.assertEqual(por_dia, {
            self.d1: ["08:00", "09:00", "09:30"],
            self.d3: ["14:00", "14:30", "15:00", "15:30"],
            self.d1 + timedelta(days=7): ["08:30", "09:00", "09:30"],
            self.d3 + timedelta(days=7): ["14:00", "14:30"],
        })
        self.assertTrue(wizard.tem_vagas)
        self.assertEqual(wizard.vaga_ids[:1].consultorio_id, self.sala)

    def test_vermelho_2_retorno_nasce_tipo_retorno_com_o_profissional(self):
        """"Agendar retorno" abria o formulário às 08:00 da data prevista,
        sem vaga. Agora abre o assistente já com tipo retorno, o mesmo
        profissional e a semana da data prevista — e o retorno nasce ligado
        à consulta de origem."""
        previsto = self.d1 + timedelta(days=7)
        origem = self._consulta(
            _utc(self.d1 - timedelta(days=7), 8.0), estado="finalizada",
            gz_retorno_previsto=previsto)

        acao = origem.action_gz_agendar_retorno()
        self.assertEqual(acao["res_model"], "gz.clinica.reagendar.wizard")
        self.assertEqual(acao.get("target"), "new")
        form = Form(self.Wizard.with_context(**acao["context"]))
        self.assertEqual(form.modo, "retorno")
        self.assertEqual(form.tipo_visita, "retorno")
        self.assertEqual(form.profissional_id, self.medico)
        semana = previsto - timedelta(days=previsto.weekday())
        self.assertEqual(fields.Date.to_date(form.data_inicio),
                         max(semana, self.hoje))

        vaga = self._escolher(
            form, lambda v: fields.Date.to_date(v["dia"]) >= previsto)
        resultado = form.save().action_reagendar()

        retorno = origem.gz_retorno_agendado_id
        self.assertTrue(retorno, "O elo do retorno fecha na origem")
        self.assertEqual(retorno.tipo_visita, "retorno")
        self.assertEqual(retorno.profissional_id, self.medico)
        self.assertEqual(retorno.gz_retorno_de_id, origem)
        self.assertEqual(retorno.data_hora,
                         fields.Datetime.to_datetime(vaga["inicio"]))
        self.assertEqual(retorno.consultorio_id, self.sala,
                         "A sala é a da faixa que a grade conferiu")
        self.assertFalse(origem.gz_retorno_pendente)
        self.assertEqual(
            (resultado["res_model"], resultado["res_id"]),
            ("gz.clinica.consulta", retorno.id),
            "Depois de confirmar, abre o retorno marcado")

    def test_vermelho_3_remarcar_falta_abre_a_consulta_nova(self):
        """Remarcar uma falta cria consulta NOVA (D15) — e o assistente tem
        de abrir ESSA, não a falta (que continua no histórico). "Quem pediu"
        é gravado e o detalhe é opcional (era texto obrigatório)."""
        falta = self._consulta(_utc(self.d1 - timedelta(days=7), 9.0),
                               estado="falta")
        form = self._form(falta)
        self.assertEqual(form.modo, "remarcar")
        vaga = self._escolher(form)
        form.motivo_tipo = "clinica"
        resultado = form.save().action_reagendar()

        nova = self.Consulta.search([("gz_remarcada_de_id", "=", falta.id)])
        self.assertEqual(len(nova), 1)
        self.assertEqual(
            (resultado["res_model"], resultado["res_id"]),
            ("gz.clinica.consulta", nova.id))
        self.assertEqual(falta.estado, "falta")
        self.assertEqual(nova.estado, "agendada")
        self.assertEqual(nova.data_hora,
                         fields.Datetime.to_datetime(vaga["inicio"]))
        self.assertEqual(nova.gz_remarcacao_motivo, "clinica")
        self.assertFalse(nova.gz_remarcacao_obs)

    # ══════════════════════════════════════════════════════════════════
    # Restante da entrega
    # ══════════════════════════════════════════════════════════════════
    def test_remarcar_agendada_pela_tela_volta_para_a_consulta(self):
        """Agendada é remarcada no próprio registro: aberto pela tela da
        consulta, o assistente só fecha (a tela recarrega); aberto de outro
        lugar, abre a consulta."""
        consulta = self._consulta(_utc(self.d1 + timedelta(days=7), 8.0))
        form = self._form(consulta)
        vaga = self._escolher(
            form, lambda v: fields.Date.to_date(v["dia"]) == self.d3)
        self.assertIn("14:00", form.horario_escolhido,
                      "Mostra o horário escolhido na hora da filial")
        form.motivo = "Pediu a tarde"
        resultado = form.save().action_reagendar()

        self.assertEqual(resultado, {"type": "ir.actions.act_window_close"})
        self.assertEqual(consulta.data_hora,
                         fields.Datetime.to_datetime(vaga["inicio"]))
        self.assertEqual(consulta.gz_remarcacoes, 1)
        self.assertEqual(consulta.gz_remarcacao_motivo, "paciente",
                         "Quem pediu: paciente é o padrão")
        self.assertEqual(consulta.gz_remarcacao_obs, "Pediu a tarde")

        form = self._form(consulta, da_tela=False)
        self._escolher(
            form, lambda v: fields.Date.to_date(v["dia"]) == self.d1)
        resultado = form.save().action_reagendar()
        self.assertEqual(
            (resultado["res_model"], resultado["res_id"]),
            ("gz.clinica.consulta", consulta.id))

    def test_sem_escolha_recusa_com_mensagem(self):
        """Sem vaga escolhida e sem encaixe não há o que gravar. Antes o
        campo vinha preenchido com "agora" e a recusa era de agenda."""
        consulta = self._consulta(_utc(self.d1 + timedelta(days=7), 8.0))
        wizard = self._form(consulta).save()
        with self.assertRaises(UserError) as ctx:
            wizard.action_reagendar()
        self.assertRegex(str(ctx.exception), "Escolha um horário")
        self.assertEqual(consulta.gz_remarcacoes, 0)

    def test_sem_vaga_oferece_encaixe_com_motivo(self):
        """Sem vaga, o assistente diz por quê e oferece o encaixe — a única
        data digitada que sobrou, sempre com motivo."""
        consulta = self._consulta(_utc(self.d1 + timedelta(days=7), 8.0))
        form = self._form(consulta)
        form.profissional_id = self.sem_agenda
        self.assertFalse(form.tem_vagas)
        self.assertEqual(len(form.vaga_ids), 0)
        self.assertRegex(form.sem_vaga_texto,
                         "Sem vaga para Dr. Sem Agenda .*não tem horário")

        quando = _utc(self.d1 + timedelta(days=1), 19.0)
        form.encaixe = True
        form.data_hora_nova = fields.Datetime.to_string(quando)
        form.encaixe_motivo = "Dor aguda"
        resultado = form.save().action_reagendar()

        self.assertEqual(resultado, {"type": "ir.actions.act_window_close"})
        self.assertEqual(consulta.profissional_id, self.sem_agenda)
        self.assertEqual(consulta.data_hora, quando)
        self.assertTrue(consulta.is_encaixe)
        self.assertEqual(consulta.tipo_visita, "encaixe")
        self.assertEqual(consulta.encaixe_motivo, "Dor aguda")

    def test_encaixe_sem_motivo_recusa(self):
        consulta = self._consulta(_utc(self.d1 + timedelta(days=7), 8.0))
        wizard = self.Wizard.create({
            "consulta_id": consulta.id, "encaixe": True,
            "data_hora_nova": _utc(self.d1 + timedelta(days=1), 19.0)})
        with self.assertRaises(UserError) as ctx:
            wizard.action_reagendar()
        self.assertRegex(str(ctx.exception), "motivo do encaixe")
        self.assertFalse(consulta.is_encaixe)

    def test_vagas_seguem_o_servico(self):
        """O serviço define a duração da vaga (a mesma cascata da grade) e
        vai para a consulta: vaga de 60 min não vira consulta de 30."""
        consulta = self._consulta(_utc(self.d1 + timedelta(days=7), 8.0))
        form = self._form(consulta)
        form.tipo_consulta_id = self.servico_longo
        vaga = self._escolher(form)
        wizard = form.save()
        self.assertTrue(wizard.vaga_ids)
        for linha in wizard.vaga_ids:
            self.assertEqual(linha.fim - linha.inicio, timedelta(minutes=60))
        self.assertEqual(
            self._vagas_do_assistente(wizard),
            self._vagas_do_portal(self.medico, self._janela(self.hoje),
                                  tipo_consulta_id=self.servico_longo.id))

        wizard.action_reagendar()
        self.assertEqual(consulta.tipo_consulta_id, self.servico_longo)
        self.assertEqual(consulta.duracao_minutos, 60)
        self.assertEqual(consulta.data_hora,
                         fields.Datetime.to_datetime(vaga["inicio"]))

    def test_contrato_de_quem_cria_por_codigo(self):
        """MCP (`mcp_agenda.py`) e extensão (`api.py`) criam o assistente com
        `data_hora_nova`, `motivo` e `manter_profissional` e chamam
        `action_reagendar`: o horário informado continua valendo."""
        consulta = self._consulta(_utc(self.d1 + timedelta(days=7), 8.0))
        nova_data = _utc(self.d3, 14.5)
        self.Wizard.create({
            "consulta_id": consulta.id, "data_hora_nova": nova_data,
            "motivo": "Pedido pelo WhatsApp", "manter_profissional": True,
        }).action_reagendar()
        self.assertEqual(consulta.data_hora, nova_data)
        self.assertEqual(consulta.profissional_id, self.medico)
        self.assertEqual(consulta.gz_remarcacao_obs, "Pedido pelo WhatsApp")

    def test_recepcao_usa_o_assistente(self):
        """Quem remarca no dia a dia é a recepção, com duas filiais (a
        lista de vagas é um modelo próprio, com ACL para os papéis que
        abrem o assistente — integrador da onda 2)."""
        recepcao = self.env["res.users"].create({
            "name": "Recepção A5", "login": "recepcao_a5", "tz": FUSO_A,
            "company_id": self.empresa_a.id,
            "company_ids": [Command.set(
                (self.empresa_a | self.empresa_b).ids)],
            "group_ids": [Command.set([
                self.env.ref("base.group_user").id,
                self.env.ref("gz_clinica.group_recepcao").id])],
        })
        consulta = self._consulta(_utc(self.d1 + timedelta(days=7), 8.0))
        form = Form(self.Wizard.with_user(recepcao).with_context(
            default_consulta_id=consulta.id,
            active_model="gz.clinica.consulta", active_id=consulta.id))
        vaga = self._escolher(form)
        form.save().action_reagendar()
        self.assertEqual(consulta.data_hora,
                         fields.Datetime.to_datetime(vaga["inicio"]))

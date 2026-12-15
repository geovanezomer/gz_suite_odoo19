# -*- coding: utf-8 -*-
"""Motor único da agenda: conflito, grade, fuso, empresa e capacidade (T1a).

Rodar: --test-tags gz_up_t1a

**A propriedade que este arquivo protege: as portas da agenda dizem a
mesma coisa.** Antes do upgrade havia quatro buscas de conflito, dois
geradores de vaga e três fusos (o do usuário, o da empresa ativa e o
informado pelo chamador). Cada uma errava num ponto diferente:

* a grade oferecia o horário colado na limpeza da sala, que o salvamento
  recusava;
* a grade da extensão e do MCP ignorava feriado, sala e limpeza;
* a hora da vaga dependia do fuso do navegador de quem perguntava;
* a ausência comparava a data UTC com a data local, e a consulta das 22h
  escapava;
* a consulta marcada pelo portal caía na empresa do usuário, não na do
  profissional;
* "Permitir em dia fechado" era um campo que a regra não lia.

Os testes `test_vermelho_N_*` são os vermelhos declarados da tarefa
(decisao_admin.md §4.2, T1a): falham na tag `onda0`. Os demais protegem o
contrato (§3.4) que as tarefas da onda 2 vão usar.

Duas empresas com fusos DIFERENTES (São Paulo e Manaus, uma hora de
diferença e sem horário de verão) onde o fuso importa: com uma empresa só,
fuso da empresa e fuso do usuário coincidem e o teste passa pela razão
errada.
"""
from contextlib import contextmanager
from datetime import datetime, time, timedelta

import pytz
from lxml import etree

from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged
from .comum import marca_do_servidor

FUSO_A = "America/Sao_Paulo"
FUSO_B = "America/Manaus"


def _utc(dia, hora, fuso):
    """(dia, hora local decimal, fuso) → datetime UTC ingênuo."""
    horas = int(hora)
    minutos = int(round((hora - horas) * 60))
    local = pytz.timezone(fuso).localize(
        datetime.combine(dia, time(horas, minutos)))
    return local.astimezone(pytz.UTC).replace(tzinfo=None)


class _BaseAgendaUnica(TransactionCase):
    """Fixture comum: empresa A (São Paulo) e B (Manaus), sala com 15 min
    de limpeza, um profissional em cada empresa e uma segunda-feira daqui a
    pelo menos uma semana (nada de "agora": colidiria com a trava de
    passado)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # O usuário E o contexto no fuso da empresa A (`env.tz` é cacheado
        # por ambiente: mudar só `user.tz` não basta). Assim o defeito de
        # fuso só aparece nos testes que o provocam de propósito (usuário
        # em UTC, empresa B), e os demais vermelhos falham pelo motivo
        # deles — não por o OdooBot estar sem fuso.
        cls.env.user.tz = FUSO_A
        cls.env = cls.env(context=dict(cls.env.context, tz=FUSO_A))
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.Disp = cls.env["gz.clinica.profissional.disponibilidade"]
        cls.Ausencia = cls.env["gz.clinica.profissional.ausencia"]
        cls.Fechamento = cls.env["gz.clinica.fechamento"]

        cls.empresa_a = cls.env.company
        cls.empresa_b = cls.env["res.company"].create(
            {"name": "Unidade B (T1a)"})
        cls.empresa_a.partner_id.tz = FUSO_A
        cls.empresa_b.partner_id.tz = FUSO_B
        for empresa in cls.empresa_a | cls.empresa_b:
            # Configuração fixada: a grade semanal só entra no teste que
            # trata dela; nos outros, a recusa viria pelo motivo errado.
            empresa.gz_validar_agenda_profissional = False

        cls.tipo = cls.env["gz.clinica.tipo.consulta"].create(
            {"name": "Consulta T1a", "tipo": "medica", "duracao_padrao": 30})
        cls.sala = cls.env["gz.clinica.consultorio"].create({
            "name": "Sala T1a (limpeza 15)", "duracao_limpeza_minutos": 15,
            "company_id": cls.empresa_a.id})
        cls.prof_a = cls.env["hr.employee"].create({
            "name": "Dra. Agenda A (T1a)", "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": cls.empresa_a.id})
        cls.prof_b = cls.env["hr.employee"].with_company(
            cls.empresa_b).create({
                "name": "Dr. Agenda B (T1a)", "is_profissional_saude": True,
                "tipo_profissional": "medico",
                "company_id": cls.empresa_b.id})
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Agenda T1a", "is_paciente": True})
        cls.paciente_2 = cls.env["res.partner"].create(
            {"name": "Segundo Paciente T1a", "is_paciente": True})

        hoje = datetime.now(pytz.timezone(FUSO_A)).date()
        cls.segunda = hoje + timedelta(days=7 + (7 - hoje.weekday()) % 7)

    # ── Auxiliares ─────────────────────────────────────────────────────
    @contextmanager
    def _recusa(self, padrao):
        """Recusa do salvamento, conferindo a MENSAGEM.

        Não é `assertRaisesRegex`: no Odoo 19 só o `assertRaises` abre
        savepoint (`odoo/tests/common.py`, `_assertRaises`). Sem ele, a
        linha que o `create` inseriu antes da constraint recusar fica na
        transação, e o resto do teste a enxerga como consulta marcada.
        """
        with self.assertRaises(ValidationError) as ctx:
            yield ctx
        self.assertRegex(str(ctx.exception), padrao)

    def _faixa(self, profissional, dia_semana="0", ini=8.0, fim=12.0,
               sala=None):
        return self.Disp.create({
            "profissional_id": profissional.id, "dia_semana": dia_semana,
            "hora_inicio": ini, "hora_fim": fim,
            "consultorio_id": sala.id if sala else False})

    def _consulta(self, profissional, quando, sala=None, **extra):
        vals = {
            "paciente_id": self.paciente.id,
            "profissional_id": profissional.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": quando,
            "duracao_minutos": 30,
        }
        if sala:
            vals["consultorio_id"] = sala.id
        vals.update(extra)
        return self.Consulta.create(vals)

    def _horas_grade(self, profissional, dia=None, **kw):
        return [v["hora_local"] for v in self.Consulta.gz_horarios_disponiveis(
            profissional.id, dia or self.segunda, **kw)]

    def _horas_livres(self, profissional, dia=None, duracao=30):
        return [s["label"] for s in profissional.gz_horarios_livres(
            dia or self.segunda, duracao)["slots"]]


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t1a")
class TestAgendaUnica(_BaseAgendaUnica):

    # ══════════════════════════════════════════════════════════════════
    # Vermelhos declarados (decisao_admin.md §4.2, T1a)
    # ══════════════════════════════════════════════════════════════════

    def test_vermelho_1_grade_respeita_a_limpeza_da_sala(self):
        """A grade não oferece o horário colado que o salvamento recusa.

        Sala com 15 min de limpeza, consulta das 8h às 8h30: o salvamento
        recusa 8h30 (a sala ainda está em limpeza) e a grade antiga
        oferecia — o paciente escolhia para levar erro em seguida.
        """
        self._faixa(self.prof_a, sala=self.sala)
        self._consulta(self.prof_a, _utc(self.segunda, 8.0, FUSO_A),
                       sala=self.sala)
        with self._recusa("já está ocupado"):
            self._consulta(self.prof_a, _utc(self.segunda, 8.5, FUSO_A),
                           sala=self.sala, paciente_id=self.paciente_2.id)
        horas = self._horas_grade(self.prof_a)
        self.assertNotIn("08:30", horas,
                         "a grade ofereceu o horário que o salvamento recusa")
        self.assertIn("09:00", horas,
                      "fora da janela de limpeza a sala está livre")

    def test_vermelho_2_horarios_livres_sem_feriado(self):
        """A grade da extensão e do MCP (`gz_horarios_livres`) respeita o
        feriado — e diz o motivo."""
        self._faixa(self.prof_a)
        self.Fechamento.create({
            "name": "Feriado T1a", "data_inicio": self.segunda,
            "company_id": self.empresa_a.id})
        resposta = self.prof_a.gz_horarios_livres(self.segunda, 30)
        self.assertEqual(resposta["slots"], [],
                         "feriado não pode oferecer horário")
        self.assertIn("Feriado T1a", resposta["motivo"])

    def test_vermelho_3_hora_local_nao_depende_do_usuario(self):
        """Quem pergunta com o navegador em UTC e quem pergunta em São
        Paulo recebem a MESMA grade — a do fuso da empresa do profissional
        (Manaus), não a de nenhum dos dois."""
        self._faixa(self.prof_b)
        usuarios = self.env["res.users"]
        for login, fuso in (("t1a_utc", "UTC"), ("t1a_sp", FUSO_A)):
            usuarios |= self.env["res.users"].create({
                "name": login, "login": login, "tz": fuso,
                "company_id": self.empresa_a.id,
                "company_ids": [Command.set(
                    (self.empresa_a | self.empresa_b).ids)],
                "group_ids": [Command.set(
                    [self.env.ref("base.group_user").id])]})
        grades = [
            # Como o portal e o app chamam: `sudo()` no ambiente do usuário,
            # com o fuso dele no contexto (é o que a requisição web leva).
            self.Consulta.with_user(u).with_context(tz=u.tz).sudo()
            .gz_horarios_disponiveis(self.prof_b.id, self.segunda)
            for u in usuarios]
        self.assertTrue(grades[0])
        self.assertEqual(grades[0], grades[1],
                         "a grade mudou conforme o fuso de quem perguntou")
        self.assertEqual(grades[0][0]["hora_local"], "08:00")
        self.assertEqual(
            grades[0][0]["inicio"],
            fields.Datetime.to_string(_utc(self.segunda, 8.0, FUSO_B)),
            "8h em Manaus são 12h UTC")

    def test_vermelho_4_ausencia_no_dia_local_bloqueia_as_22h(self):
        """22h de segunda em São Paulo é 1h de terça em UTC. A ausência de
        segunda tem de bloquear — antes, a data UTC (terça) escapava."""
        self.Ausencia.create({
            "profissional_id": self.prof_a.id, "motivo": "pontual",
            "dia_inteiro": True, "data_inicio": self.segunda,
            "data_fim": self.segunda})
        with self._recusa("está indisponível nesta data"):
            self._consulta(self.prof_a, _utc(self.segunda, 22.0, FUSO_A))

    def test_vermelho_5_portal_da_empresa_a_agenda_profissional_da_b(self):
        """O portal cria com `sudo()` e sem empresa: valia a empresa do
        USUÁRIO do portal (A). A consulta é do profissional (B)."""
        portal = self.env["res.users"].create({
            "name": "Portal T1a", "login": "portal_t1a",
            "company_id": self.empresa_a.id,
            "company_ids": [Command.set(self.empresa_a.ids)],
            "group_ids": [Command.set(
                [self.env.ref("base.group_portal").id])]})
        consulta = self.Consulta.with_user(portal).sudo().create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof_b.id,
            "data_hora": _utc(self.segunda, 9.0, FUSO_B),
        })
        self.assertEqual(consulta.company_id, self.empresa_b)

    def test_vermelho_6_fechamento_ok_gravado_sem_contexto(self):
        """"Permitir em dia fechado" marcado na tela basta — a regra lê o
        CAMPO. Antes só um contexto que a tela nunca enviava liberava."""
        self.Fechamento.create({
            "name": "Recesso T1a", "data_inicio": self.segunda,
            "company_id": self.empresa_a.id})
        with self._recusa("não atende em"):
            self._consulta(self.prof_a, _utc(self.segunda, 14.0, FUSO_A))
        consulta = self._consulta(
            self.prof_a, _utc(self.segunda, 14.0, FUSO_A),
            gz_fechamento_ok=True)
        self.assertTrue(consulta.exists())

    def test_vermelho_7_as_quatro_portas_concordam(self):
        """`_verificar_conflitos`, `_gz_conflitos_consultorio`, a grade e
        `gz_horarios_livres` dizem o mesmo que o salvamento.

        O salvamento é o oráculo: o que ele recusa, nenhuma porta oferece;
        o que ele aceita, todas oferecem. Dois casos que dividiam as
        portas: a limpeza da sala (8h30 depois da consulta das 8h) e a
        consulta FINALIZADA, que duas das quatro buscas antigas tratavam
        como horário livre.
        """
        self._faixa(self.prof_a, sala=self.sala)
        self._consulta(self.prof_a, _utc(self.segunda, 8.0, FUSO_A),
                       sala=self.sala)
        finalizada = self._consulta(
            self.prof_a, _utc(self.segunda, 10.0, FUSO_A),
            estado="finalizada")

        # 8h30 — a sala está em limpeza.
        with self._recusa("já está ocupado"):
            self._consulta(self.prof_a, _utc(self.segunda, 8.5, FUSO_A),
                           sala=self.sala, paciente_id=self.paciente_2.id)
        self.assertTrue(self.Consulta._gz_conflitos_consultorio(
            data_hora=_utc(self.segunda, 8.5, FUSO_A),
            consultorio_id=self.sala.id, duracao_minutos=30))

        # 10h — o profissional está com a consulta finalizada.
        with self._recusa("já tem consulta neste horário"):
            self._consulta(self.prof_a, _utc(self.segunda, 10.0, FUSO_A),
                           paciente_id=self.paciente_2.id)
        self.assertIn(finalizada, self.Consulta._verificar_conflitos(
            data_hora=_utc(self.segunda, 10.0, FUSO_A),
            profissional_id=self.prof_a.id, duracao_minutos=30))

        grade = self._horas_grade(self.prof_a)
        livres = self._horas_livres(self.prof_a)
        for hora in ("08:30", "10:00"):
            self.assertNotIn(hora, grade, "a grade ofereceu %s" % hora)
            self.assertNotIn(hora, livres,
                             "gz_horarios_livres ofereceu %s" % hora)
        self.assertEqual(grade, livres,
                         "as duas grades públicas divergem")
        # E o que todas oferecem, o salvamento aceita.
        self.assertIn("09:00", grade)
        self.assertTrue(self._consulta(
            self.prof_a, _utc(self.segunda, 9.0, FUSO_A), sala=self.sala,
            paciente_id=self.paciente_2.id).exists())

    def test_vermelho_8_capacidade_desconta_feriado_e_ausencia(self):
        """Faixa 8–12 de segunda a sexta, feriado na quarta e ausência na
        sexta: 3 dias × 240 minutos."""
        for dia_semana in "01234":
            self._faixa(self.prof_a, dia_semana)
        quarta = self.segunda + timedelta(days=2)
        sexta = self.segunda + timedelta(days=4)
        self.Fechamento.create({
            "name": "Feriado de quarta", "data_inicio": quarta,
            "company_id": self.empresa_a.id})
        self.Ausencia.create({
            "profissional_id": self.prof_a.id, "motivo": "ferias",
            "dia_inteiro": True, "data_inicio": sexta, "data_fim": sexta})
        self.assertEqual(
            self.Consulta.gz_capacidade_minutos(
                self.prof_a, self.segunda, sexta),
            {self.prof_a.id: 3 * 240})


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t1a")
class TestAgendaUnicaContrato(_BaseAgendaUnica):
    """O contrato de §3.4 que portal, app, extensão, MCP, painel e
    ocupação (onda 2) vão chamar. Assinatura e formato de retorno."""

    # ── _gz_conflitos ─────────────────────────────────────────────────
    def test_conflitos_estados_livres_sao_so_cancelada_e_falta(self):
        ini = _utc(self.segunda, 9.0, FUSO_A)
        fim = ini + timedelta(minutes=30)
        consulta = self._consulta(self.prof_a, ini)
        for estado, ocupa in (("agendada", True), ("finalizada", True),
                              ("cancelada", False), ("falta", False)):
            consulta.with_context(gz_recompute_interno=marca_do_servidor()).write(
                {"estado": estado})
            achou = self.Consulta._gz_conflitos(
                ini, fim, profissional_id=self.prof_a.id)
            self.assertEqual(bool(achou), ocupa, estado)

    def test_conflitos_sala_coletiva_e_encaixe(self):
        ini = _utc(self.segunda, 9.0, FUSO_A)
        fim = ini + timedelta(minutes=30)
        coletiva = self.env["gz.clinica.consultorio"].create({
            "name": "Curativo T1a", "permite_simultaneo": True,
            "company_id": self.empresa_a.id})
        self._consulta(self.prof_a, ini, sala=coletiva)
        self.assertFalse(self.Consulta._gz_conflitos(
            ini, fim, consultorio_id=coletiva.id))

        na_sala = self._consulta(self.prof_a, ini + timedelta(hours=2),
                                 sala=self.sala)
        ini2, fim2 = na_sala.data_hora, na_sala.data_hora_fim
        self.assertEqual(self.Consulta._gz_conflitos(
            ini2, fim2, consultorio_id=self.sala.id), na_sala)
        # O encaixe ignora o PRÓPRIO profissional na sala.
        self.assertFalse(self.Consulta._gz_conflitos(
            ini2, fim2, consultorio_id=self.sala.id,
            ignorar_profissional_id=self.prof_a.id))
        # E a própria consulta não conflita consigo.
        self.assertFalse(self.Consulta._gz_conflitos(
            ini2, fim2, consultorio_id=self.sala.id,
            excluir_ids=na_sala.ids))

    def test_conflitos_limite_e_ordem(self):
        sala_livre = self.env["gz.clinica.consultorio"].create({
            "name": "Sala sem limpeza T1a", "company_id": self.empresa_a.id})
        ini = _utc(self.segunda, 9.0, FUSO_A)
        primeira = self._consulta(self.prof_a, ini, sala=sala_livre)
        self._consulta(self.prof_b, ini + timedelta(minutes=10),
                       sala=sala_livre, gz_sobreposicao_ok=True,
                       company_id=self.empresa_a.id)
        todas = self.Consulta._gz_conflitos(
            ini, ini + timedelta(hours=1), consultorio_id=sala_livre.id)
        self.assertEqual(len(todas), 2)
        self.assertEqual(self.Consulta._gz_conflitos(
            ini, ini + timedelta(hours=1), consultorio_id=sala_livre.id,
            limite=1), primeira)

    # ── Grade e adaptador ─────────────────────────────────────────────
    def test_horarios_disponiveis_mantem_o_formato(self):
        self._faixa(self.prof_a, sala=self.sala)
        vaga = self.Consulta.gz_horarios_disponiveis(
            self.prof_a.id, self.segunda)[0]
        self.assertEqual(set(vaga), {"inicio", "fim", "hora_local",
                                     "consultorio_id"})
        self.assertEqual(vaga["consultorio_id"], self.sala.id)
        self.assertEqual(vaga["hora_local"], "08:00")

    def test_horarios_livres_mantem_o_contrato(self):
        """`{'slots': [{'data_hora': 'AAAA-MM-DDTHH:MM:SS', 'label'}],
        'motivo'}` — a extensão e o MCP leem estas chaves."""
        self._faixa(self.prof_a, ini=8.0, fim=9.0)
        resposta = self.prof_a.gz_horarios_livres(
            self.segunda, 30, tz_nome="Asia/Tokyo")   # tz_nome é ignorado
        self.assertEqual(resposta["motivo"], "")
        self.assertEqual([s["label"] for s in resposta["slots"]],
                         ["08:00", "08:30"])
        self.assertEqual(
            resposta["slots"][0]["data_hora"],
            _utc(self.segunda, 8.0, FUSO_A).strftime("%Y-%m-%dT%H:%M:%S"))

    def test_horarios_livres_explica_dia_sem_agenda(self):
        resposta = self.prof_a.gz_horarios_livres(self.segunda, 30)
        self.assertEqual(resposta["slots"], [])
        self.assertIn("não atende neste dia da semana", resposta["motivo"])

    def test_grade_usa_o_servico_padrao_do_profissional(self):
        """Sem serviço informado, a vaga tem a duração do serviço padrão do
        profissional — a mesma que a consulta criada pelo portal terá."""
        longo = self.env["gz.clinica.tipo.consulta"].create(
            {"name": "Consulta longa T1a", "tipo": "medica",
             "duracao_padrao": 60})
        self.prof_a.gz_tipo_consulta_padrao_id = longo
        self._faixa(self.prof_a, ini=8.0, fim=10.0)
        vagas = self.Consulta.gz_horarios_disponiveis(
            self.prof_a.id, self.segunda)
        self.assertEqual([v["hora_local"] for v in vagas],
                         ["08:00", "08:30", "09:00"])
        self.assertEqual(
            fields.Datetime.to_datetime(vagas[0]["fim"])
            - fields.Datetime.to_datetime(vagas[0]["inicio"]),
            timedelta(minutes=60))

    # ── Motivo sem vaga ───────────────────────────────────────────────
    def test_motivo_sem_vaga(self):
        Consulta = self.Consulta
        self.assertIn("não atende neste dia da semana",
                      Consulta._gz_motivo_sem_vaga(self.prof_a, self.segunda))
        self._faixa(self.prof_a)
        self.assertFalse(Consulta._gz_motivo_sem_vaga(
            self.prof_a, self.segunda))
        self.assertIn("já passou", Consulta._gz_motivo_sem_vaga(
            self.prof_a, self.segunda - timedelta(days=28)))
        terca = self.segunda + timedelta(days=1)
        self._faixa(self.prof_a, "1")
        self.Ausencia.create({
            "profissional_id": self.prof_a.id, "motivo": "congresso",
            "dia_inteiro": True, "data_inicio": terca, "data_fim": terca})
        self.assertIn("não atende nesta data",
                      Consulta._gz_motivo_sem_vaga(self.prof_a, terca))
        self.Fechamento.create({
            "name": "Fechado T1a", "data_inicio": self.segunda,
            "company_id": self.empresa_a.id})
        self.assertIn("Fechado T1a",
                      Consulta._gz_motivo_sem_vaga(self.prof_a, self.segunda))

    # ── Fuso ──────────────────────────────────────────────────────────
    def test_para_utc_usa_a_empresa_informada(self):
        self.assertEqual(
            self.Consulta._gz_para_utc(self.segunda, 8.0,
                                       company=self.empresa_b),
            _utc(self.segunda, 8.0, FUSO_B))
        self.assertEqual(
            self.Consulta._gz_para_utc(self.segunda, 8.0),
            _utc(self.segunda, 8.0, FUSO_A))

    def test_validacao_da_faixa_no_fuso_da_empresa(self):
        """Agenda validada na empresa B (Manaus): 8h local cabe na faixa
        8–12, mesmo com o usuário em UTC."""
        self.empresa_b.gz_validar_agenda_profissional = True
        self._faixa(self.prof_b)
        self.Consulta = self.Consulta.with_context(tz="UTC")
        consulta = self._consulta(self.prof_b,
                                  _utc(self.segunda, 8.0, FUSO_B))
        self.assertEqual(consulta.company_id, self.empresa_b)
        with self._recusa("não cabe"):
            self._consulta(self.prof_b, _utc(self.segunda, 11.75, FUSO_B),
                           paciente_id=self.paciente_2.id)

    def test_ausencia_do_dia_seguinte_nao_bloqueia_a_noite(self):
        """O outro lado do vermelho 4: a ausência de terça não bloqueia as
        22h de segunda (que em UTC já é terça)."""
        terca = self.segunda + timedelta(days=1)
        self.Ausencia.create({
            "profissional_id": self.prof_a.id, "motivo": "pontual",
            "dia_inteiro": True, "data_inicio": terca, "data_fim": terca})
        consulta = self._consulta(self.prof_a,
                                  _utc(self.segunda, 22.0, FUSO_A))
        self.assertTrue(consulta.exists())

    def test_ausencia_parcial_compara_hora_local(self):
        self.Ausencia.create({
            "profissional_id": self.prof_a.id, "motivo": "pontual",
            "dia_inteiro": False, "hora_inicio": 14.0, "hora_fim": 16.0,
            "data_inicio": self.segunda, "data_fim": self.segunda})
        conflita = self.Ausencia.conflita_com
        self.assertTrue(conflita(
            self.prof_a, _utc(self.segunda, 15.0, FUSO_A),
            _utc(self.segunda, 15.5, FUSO_A)))
        self.assertFalse(conflita(
            self.prof_a, _utc(self.segunda, 16.0, FUSO_A),
            _utc(self.segunda, 16.5, FUSO_A)))
        # A mesma faixa num dia fora da ausência não conflita.
        self.assertFalse(conflita(
            self.prof_a, _utc(self.segunda + timedelta(days=1), 15.0, FUSO_A),
            _utc(self.segunda + timedelta(days=1), 15.5, FUSO_A)))

    # ── Empresa da consulta ───────────────────────────────────────────
    def test_sem_empresa_vale_a_do_profissional(self):
        consulta = self._consulta(self.prof_b,
                                  _utc(self.segunda, 9.0, FUSO_B))
        self.assertEqual(consulta.company_id, self.empresa_b)

    def test_empresa_informada_e_respeitada(self):
        """Derivar é para quando NÃO vem: quem informa, manda (o
        `check_company` no profissional é pendência, §7.1-16e)."""
        consulta = self._consulta(self.prof_b,
                                  _utc(self.segunda, 9.0, FUSO_B),
                                  company_id=self.empresa_a.id)
        self.assertEqual(consulta.company_id, self.empresa_a)

    # ── Capacidade ────────────────────────────────────────────────────
    def test_capacidade_com_ausencia_parcial_e_dois_profissionais(self):
        self._faixa(self.prof_a)                        # seg 8–12
        self._faixa(self.prof_a, ini=13.0, fim=17.0)   # seg 13–17
        self._faixa(self.prof_b, "0", 8.0, 10.0)
        self.Ausencia.create({
            "profissional_id": self.prof_a.id, "motivo": "pontual",
            "dia_inteiro": False, "hora_inicio": 11.0, "hora_fim": 14.0,
            "data_inicio": self.segunda, "data_fim": self.segunda})
        capacidade = self.Consulta.gz_capacidade_minutos(
            (self.prof_a | self.prof_b).ids, self.segunda, self.segunda)
        # A: 480 − 60 (11–12) − 60 (13–14) = 360; B: 120.
        self.assertEqual(capacidade, {self.prof_a.id: 360,
                                      self.prof_b.id: 120})

    def test_capacidade_fechamento_parcial_so_para_quem_esta_nele(self):
        self._faixa(self.prof_a)
        outro = self.env["hr.employee"].create({
            "name": "Dr. Fora do Plantão T1a", "is_profissional_saude": True,
            "company_id": self.empresa_a.id})
        self._faixa(outro)
        self.Fechamento.create({
            "name": "Só a Dra. A", "data_inicio": self.segunda,
            "company_id": self.empresa_a.id,
            "profissional_ids": [Command.set(self.prof_a.ids)]})
        self.assertEqual(
            self.Consulta.gz_capacidade_minutos(
                self.prof_a | outro, self.segunda, self.segunda + timedelta(6)),
            {self.prof_a.id: 0, outro.id: 240})

    # ── Formulário (A15) e dia fechado ────────────────────────────────
    def test_sala_compartilhada_so_aparece_com_conflito(self):
        self._consulta(self.prof_a, _utc(self.segunda, 9.0, FUSO_A),
                       sala=self.sala)
        com = self.Consulta.new({
            "paciente_id": self.paciente_2.id, "profissional_id": self.prof_b.id,
            "consultorio_id": self.sala.id, "duracao_minutos": 30,
            "data_hora": _utc(self.segunda, 9.0, FUSO_A)})
        sem = self.Consulta.new({
            "paciente_id": self.paciente_2.id, "profissional_id": self.prof_b.id,
            "consultorio_id": self.sala.id, "duracao_minutos": 30,
            "data_hora": _utc(self.segunda, 11.0, FUSO_A)})
        self.assertTrue(com.gz_conflito_sala)
        self.assertFalse(sem.gz_conflito_sala)

        arch = etree.fromstring(self.Consulta.get_view(
            self.env.ref("gz_clinica.view_consulta_form").id,
            "form")["arch"])
        toggle = arch.xpath("//field[@name='gz_sobreposicao_ok']")
        self.assertTrue(toggle)
        self.assertIn("gz_conflito_sala", toggle[0].get("invisible") or "")
        self.assertTrue(arch.xpath("//field[@name='gz_fechamento_ok']"),
                        "'Permitir em dia fechado' não está no formulário")

    def test_dia_fechado_no_formulario(self):
        self.Fechamento.create({
            "name": "Natal T1a", "data_inicio": self.segunda,
            "company_id": self.empresa_a.id})
        nova = self.Consulta.new({
            "paciente_id": self.paciente.id, "profissional_id": self.prof_a.id,
            "company_id": self.empresa_a.id,
            "data_hora": _utc(self.segunda, 22.0, FUSO_A)})
        self.assertEqual(nova.gz_dia_fechado_motivo, "Natal T1a",
                         "22h locais ainda são o dia do feriado")
        nova.data_hora = _utc(self.segunda + timedelta(days=1), 9.0, FUSO_A)
        self.assertFalse(nova.gz_dia_fechado_motivo)

    # ── Índices e empresa da disponibilidade ─────────────────────────
    def test_indices_da_agenda(self):
        self.env.cr.execute(
            "SELECT indexname, indexdef FROM pg_indexes "
            "WHERE tablename = 'gz_clinica_consulta'")
        indices = dict(self.env.cr.fetchall())
        self.assertIn("(company_id, data_hora)",
                      indices.get("gz_clinica_consulta_company_data_hora_idx",
                                  ""))
        self.assertIn("(profissional_id, data_hora)",
                      indices.get(
                          "gz_clinica_consulta_profissional_data_hora_idx", ""))
        finalizadas = indices.get(
            "gz_clinica_consulta_paciente_finalizada_idx", "")
        self.assertIn("data_hora DESC", finalizadas)
        self.assertIn("finalizada", finalizadas)

    def test_disponibilidade_tem_a_empresa_do_profissional(self):
        faixa = self._faixa(self.prof_b)
        self.assertEqual(faixa.company_id, self.empresa_b)

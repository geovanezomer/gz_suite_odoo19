# -*- coding: utf-8 -*-
"""Agenda e ocupação: retrato diário por profissional × dia (tarefa R3,
REL-14, decisao_admin §3.3, §4.3 e §4.6).

Rodar: --test-tags gz_up_r3

O que estes testes travam
-------------------------
1. **O denominador é a agenda que existe** (vermelho 1): os minutos
   disponíveis do retrato são os de `gz_capacidade_minutos` (faixas −
   ausências − fechamentos, T1a) — a MESMA função do painel. Sem isso a
   ocupação conta feriado e férias como agenda vazia.
2. **Rodar a rotina duas vezes não duplica** (vermelho 2): um retrato por
   profissional e dia (`UniqueIndex`), atualizado no lugar.
3. **O retrato congela depois de 7 dias**: a janela é [hoje − 7, hoje + 30];
   o que ficou para trás não muda mais, nem que a agenda daquele dia mude.
4. **A tela mede com agregador** (vermelho 4, reescrito: a declaração do
   campo já tinha `aggregator="avg"` na onda 0, o que faltava era a TELA):
   pivô e gráfico da ação abrem sem "No aggregate function" e a ocupação
   entra como MÉDIA diária.
5. **Dia sem agenda não puxa a média para baixo**: a ocupação do dia sem
   minutos disponíveis fica vazia (NULL) e o `AVG` a ignora (D7).
6. Fuso da filial, multiempresa (2 empresas), papel (só gestor), teto e
   savepoint por item da rotina.
"""
from datetime import datetime, time, timedelta
from unittest.mock import patch

import pytz
from lxml import etree

from odoo import Command
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger
from odoo.tools.safe_eval import safe_eval

from .comum import contexto_do_cliente
from .test_relatorios_medidas import (
    _arch_do_grafico, _arch_do_pivo, _ler_arch, _specs_da_medida,
    nomes_da_busca)

FUSO_A = "America/Sao_Paulo"
FUSO_B = "America/Manaus"
GESTAO = ("gz_clinica.group_gestor", "base.group_system")
XMLID_CRON = "gz_clinica.cron_gz_ocupacao_retratar"
XMLID_ACAO = "gz_clinica.action_rel_ocupacao"


def _utc(dia, hora, fuso):
    """(dia, hora local decimal, fuso) → datetime UTC ingênuo."""
    horas = int(hora)
    minutos = int(round((hora - horas) * 60))
    local = pytz.timezone(fuso).localize(
        datetime.combine(dia, time(horas, minutos)))
    return local.astimezone(pytz.UTC).replace(tzinfo=None)


def falhas_das_medidas_da_acao(env, xmlid):
    """O que quebraria no pivô e no gráfico da ação, emulando o cliente.

    Mesma emulação do `test_relatorios_medidas` (T10), restrita às visões
    da ação: toda medida precisa de agregador, `id` não é medida, e cada
    combinação vai a `formatted_read_group` de verdade.
    """
    falhas = []
    acao = env.ref(xmlid, raise_if_not_found=False)
    if not acao:
        return ["%s não existe" % xmlid]
    # A ação é lida como sistema (o gestor não lê `ir.actions.act_window`
    # pelo ORM; o cliente a recebe por `/web/action/load`); o MODELO é
    # consultado como o usuário.
    acao = acao.sudo()
    Model = env[acao.res_model]
    campos = Model.fields_get(
        attributes=["type", "aggregator", "currency_field", "string"])
    visoes = {v.view_mode: v.view_id for v in acao.view_ids}
    for modo in ("pivot", "graph"):
        visao = visoes.get(modo)
        if not visao:
            falhas.append("%s: sem visão %s presa à ação" % (xmlid, modo))
            continue
        arch = _ler_arch(Model, visao)
        medidas, linhas, colunas = (_arch_do_pivo(arch) if modo == "pivot"
                                    else _arch_do_grafico(arch))
        if "id" in medidas:
            falhas.append("%s (%s): mede o id" % (xmlid, modo))
        specs = []
        for medida in medidas:
            parte, erro = _specs_da_medida(campos, medida,
                                           pivo=modo == "pivot")
            if erro:
                falhas.append("%s (%s): %s" % (xmlid, modo, erro))
                continue
            specs += parte
        for grupos in ([], linhas + colunas):
            try:
                with env.cr.savepoint():
                    Model.formatted_read_group([], grupos, specs or [
                        "__count"])
            except Exception as exc:  # noqa: BLE001 — é o que se procura
                falhas.append("%s (%s) %s × %s: %s" % (
                    xmlid, modo, grupos, specs, exc))
    return falhas


def falhas_das_buscas_da_acao(env, xmlid, hoje, fuso):
    """Todo filtro e agrupamento da busca da ação executa, avaliado como
    o cliente (com `context_today()` e `datetime` do navegador)."""
    falhas = []
    acao = env.ref(xmlid).sudo()
    Model = env[acao.res_model]
    visao = acao.search_view_id
    arch = etree.fromstring(Model.get_views(
        [(visao.id if visao else False, "search")])["views"]["search"]["arch"])
    contexto = contexto_do_cliente(fuso, hoje, env.uid)
    for no in arch.iter("filter"):
        if no.get("date"):
            if no.get("date") not in Model._fields:
                falhas.append("%s: filtro de data %r sem campo" % (
                    xmlid, no.get("name")))
            continue
        try:
            with env.cr.savepoint():
                if no.get("domain"):
                    Model.search_count(safe_eval(no.get("domain"), contexto))
                grupos = safe_eval(no.get("context") or "{}").get("group_by")
                if grupos:
                    Model.formatted_read_group(
                        [], [grupos] if isinstance(grupos, str)
                        else list(grupos), ["__count"])
        except Exception as exc:  # noqa: BLE001 — é o que se procura
            falhas.append("%s: filtro %r: %s" % (xmlid, no.get("name"), exc))
    return falhas


class _BaseOcupacao(TransactionCase):
    """Duas filiais com fusos diferentes (São Paulo e Manaus), grade de
    8h às 12h todos os dias para a Dra. A (240 min/dia), um profissional
    SEM grade e um na filial B. Dias relativos a "hoje" da filial A."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Ocupacao = cls.env["gz.clinica.ocupacao.dia"]
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.Disp = cls.env["gz.clinica.profissional.disponibilidade"]

        cls.empresa_a = cls.env.company
        cls.empresa_b = cls.env["res.company"].create(
            {"name": "Unidade B (R3)"})
        cls.empresa_a.partner_id.tz = FUSO_A
        cls.empresa_b.partner_id.tz = FUSO_B
        for empresa in cls.empresa_a | cls.empresa_b:
            # O assunto aqui é medir; a grade semanal não recusa nada.
            empresa.gz_validar_agenda_profissional = False
        cls.hoje = cls.empresa_a._gz_hoje()
        cls.hoje_b = cls.empresa_b._gz_hoje()

        cls.servico = cls.env["gz.clinica.tipo.consulta"].create({
            "name": "Consulta R3", "tipo": "medica", "duracao_padrao": 30})
        cls.prof_a = cls.env["hr.employee"].create({
            "name": "Dra. Ocupação A (R3)", "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": cls.empresa_a.id})
        cls.prof_sem_grade = cls.env["hr.employee"].create({
            "name": "Dr. Sem Grade (R3)", "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": cls.empresa_a.id})
        cls.prof_b = cls.env["hr.employee"].with_company(
            cls.empresa_b).create({
                "name": "Dr. Ocupação B (R3)", "is_profissional_saude": True,
                "tipo_profissional": "medico",
                "company_id": cls.empresa_b.id})
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Ocupação R3", "is_paciente": True})

        for dia_semana in "0123456":
            cls.Disp.create({
                "profissional_id": cls.prof_a.id, "dia_semana": dia_semana,
                "hora_inicio": 8.0, "hora_fim": 12.0})
            cls.Disp.create({
                "profissional_id": cls.prof_b.id, "dia_semana": dia_semana,
                "hora_inicio": 14.0, "hora_fim": 16.0})

        cls.d_passado = cls.hoje - timedelta(days=2)
        cls.d_futuro = cls.hoje + timedelta(days=3)
        cls.d_noite = cls.hoje + timedelta(days=4)
        cls.d_feriado = cls.hoje + timedelta(days=5)
        cls.d_ausencia = cls.hoje + timedelta(days=6)
        cls.d_congelado = cls.hoje - timedelta(days=10)
        cls.d_fora = cls.hoje - timedelta(days=8)

        cls.env["gz.clinica.fechamento"].create({
            "name": "Feriado (R3)", "data_inicio": cls.d_feriado,
            "company_id": cls.empresa_a.id})
        cls.env["gz.clinica.profissional.ausencia"].create({
            "profissional_id": cls.prof_a.id, "motivo": "pontual",
            "dia_inteiro": False, "hora_inicio": 10.0, "hora_fim": 12.0,
            "data_inicio": cls.d_ausencia, "data_fim": cls.d_ausencia})

        # Passado: finalizada + falta contam como agenda; cancelada não.
        cls.c_finalizada = cls._consulta(cls.prof_a, cls.d_passado, 8.0,
                                         estado="finalizada")
        cls.c_falta = cls._consulta(cls.prof_a, cls.d_passado, 9.0,
                                    estado="falta")
        cls.c_cancelada = cls._consulta(
            cls.prof_a, cls.d_passado, 10.0, estado="cancelada",
            gz_cancelamento_motivo="paciente_desmarcou",
            gz_cancelamento_quem="paciente")
        # Futuro: agendada + encaixe de 20 min.
        cls.c_agendada = cls._consulta(cls.prof_a, cls.d_futuro, 8.0)
        cls.c_encaixe = cls._consulta(
            cls.prof_a, cls.d_futuro, 9.0, tipo_visita="encaixe",
            duracao_minutos=20, encaixe_motivo="Dor (R3)")
        # 22h em São Paulo = 01h UTC do dia seguinte: conta no dia LOCAL.
        cls.c_noite = cls._consulta(cls.prof_a, cls.d_noite, 22.0)
        # Fora da janela e no dia congelado.
        cls._consulta(cls.prof_a, cls.d_fora, 8.0, estado="finalizada")
        cls._consulta(cls.prof_a, cls.d_congelado, 8.0, estado="finalizada")
        # Sem grade: agenda num dia sem minutos disponíveis.
        cls.c_sem_grade = cls._consulta(cls.prof_sem_grade, cls.d_futuro,
                                        15.0)
        cls.c_filial_b = cls._consulta(
            cls.prof_b, cls.hoje_b + timedelta(days=3), 14.0, fuso=FUSO_B)

        cls.gestor = cls._usuario("gestor", "group_gestor")
        cls.gestor_ab = cls._usuario(
            "gestorab", "group_gestor",
            empresas=cls.empresa_a | cls.empresa_b)
        cls.medico = cls._usuario("medico", "group_medico")

    # ── Auxiliares ────────────────────────────────────────────────────
    @classmethod
    def _consulta(cls, profissional, dia, hora, estado="agendada",
                  fuso=FUSO_A, **extra):
        empresa = profissional.company_id
        vals = {
            "paciente_id": cls.paciente.id,
            "profissional_id": profissional.id,
            "tipo_consulta_id": cls.servico.id,
            "data_hora": _utc(dia, hora, fuso),
            "duracao_minutos": 30,
            "company_id": empresa.id,
            "estado": estado,
        }
        vals.update(extra)
        return cls.Consulta.sudo().with_company(empresa).create(vals)

    @classmethod
    def _usuario(cls, login, *grupos, empresas=None):
        empresas = empresas or cls.empresa_a
        return cls.env["res.users"].create({
            "name": "R3 %s" % login,
            "login": "r3_ocup_%s" % login,
            "tz": FUSO_A,
            "company_id": empresas[:1].id,
            "company_ids": [Command.set(empresas.ids)],
            "group_ids": [Command.set([
                cls.env.ref("base.group_user").id,
                *[cls.env.ref("gz_clinica.%s" % g).id for g in grupos],
            ])],
        })

    def _rodar_rotina(self):
        """Roda a rotina pela AÇÃO do cron (o código gravado no XML), na
        transação do teste."""
        cron = self.env.ref(XMLID_CRON, raise_if_not_found=False)
        self.assertTrue(
            cron, "a rotina diária do retrato (data/ocupacao_cron.xml) "
                  "não existe")
        cron.ir_actions_server_id.run()

    def _retratos(self, *profissionais):
        profs = profissionais or (self.prof_a,)
        ids = [p.id for p in profs]
        return self.Ocupacao.sudo().search([("profissional_id", "in", ids)])

    def _retrato(self, profissional, dia):
        return self.Ocupacao.sudo().search([
            ("profissional_id", "=", profissional.id), ("data", "=", dia)])

    def _janela(self):
        dia = self.hoje - timedelta(days=7)
        while dia <= self.hoje + timedelta(days=30):
            yield dia
            dia += timedelta(days=1)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_r3")
class TestOcupacaoRetrato(_BaseOcupacao):

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 1 — o denominador é a agenda que existe
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_1_minutos_disponiveis_sao_os_da_agenda(self):
        """Minutos disponíveis do retrato = `gz_capacidade_minutos` do dia,
        em cada dia da janela: feriado e ausência descontados."""
        self._rodar_rotina()
        for dia in self._janela():
            esperado = self.Consulta.gz_capacidade_minutos(
                self.prof_a, dia, dia)[self.prof_a.id]
            retrato = self._retrato(self.prof_a, dia)
            if not esperado:
                self.assertFalse(retrato.minutos_disponiveis, dia)
                continue
            self.assertEqual(len(retrato), 1, "sem retrato em %s" % dia)
            self.assertEqual(retrato.minutos_disponiveis, esperado, dia)
        self.assertEqual(
            self._retrato(self.prof_a, self.d_futuro).minutos_disponiveis,
            240, "grade de 8h às 12h")
        self.assertEqual(
            self._retrato(self.prof_a, self.d_ausencia).minutos_disponiveis,
            120, "ausência das 10h às 12h sai da agenda")
        self.assertFalse(
            self._retrato(self.prof_a, self.d_feriado),
            "feriado sem consulta: não há agenda nem retrato")

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 2 — rodar duas vezes não duplica
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_2_rodar_a_rotina_duas_vezes_nao_duplica(self):
        self._rodar_rotina()
        primeira = self._retratos(self.prof_a, self.prof_sem_grade)
        self.assertTrue(primeira, "a rotina não gravou retrato nenhum")
        valores = {r.id: (r.minutos_disponiveis, r.minutos_agendados)
                   for r in primeira}

        self._rodar_rotina()
        segunda = self._retratos(self.prof_a, self.prof_sem_grade)
        self.assertEqual(segunda, primeira, "a segunda rodada duplicou")
        self.assertEqual(
            {r.id: (r.minutos_disponiveis, r.minutos_agendados)
             for r in segunda}, valores)
        chaves = [(r.profissional_id.id, r.data) for r in segunda]
        self.assertEqual(len(chaves), len(set(chaves)))

        # Mudou a agenda: o MESMO retrato é atualizado, sem criar outro.
        antes = self._retrato(self.prof_a, self.d_futuro)
        self.c_agendada.gz_cancelar("paciente_desmarcou")
        self._rodar_rotina()
        depois = self._retrato(self.prof_a, self.d_futuro)
        self.assertEqual(depois, antes)
        self.assertEqual(depois.minutos_agendados, 20, "sobrou o encaixe")

    # ══════════════════════════════════════════════════════════════════
    # Medidas do dia
    # ══════════════════════════════════════════════════════════════════
    def test_minutos_do_dia_saem_das_consultas(self):
        self._rodar_rotina()
        passado = self._retrato(self.prof_a, self.d_passado)
        # finalizada (30) + falta (30); a cancelada não ocupa agenda.
        self.assertEqual(passado.minutos_agendados, 60)
        self.assertEqual(passado.minutos_realizados, 30)
        self.assertEqual(passado.minutos_falta, 30)
        self.assertEqual(passado.encaixes, 0)
        self.assertAlmostEqual(passado.ocupacao_pct, 25.0)
        self.assertAlmostEqual(passado.horas_disponiveis, 4.0)
        self.assertAlmostEqual(passado.horas_agendadas, 1.0)
        self.assertAlmostEqual(passado.horas_realizadas, 0.5)
        self.assertAlmostEqual(passado.horas_falta, 0.5)

        futuro = self._retrato(self.prof_a, self.d_futuro)
        self.assertEqual(futuro.minutos_agendados, 50)
        self.assertEqual(futuro.minutos_realizados, 0)
        self.assertEqual(futuro.encaixes, 1)
        self.assertAlmostEqual(futuro.ocupacao_pct, 50 / 240 * 100, 2)
        self.assertEqual(futuro.company_id, self.empresa_a)
        self.assertEqual(futuro.dia_semana,
                         str(self.d_futuro.isoweekday()))

    def test_consulta_da_noite_conta_no_dia_local_da_filial(self):
        """22h em São Paulo é 01h UTC do dia seguinte."""
        self._rodar_rotina()
        self.assertEqual(
            self._retrato(self.prof_a, self.d_noite).minutos_agendados, 30)
        self.assertEqual(
            self._retrato(self.prof_a, self.d_noite + timedelta(days=1)
                          ).minutos_agendados, 0)

    def test_dia_sem_agenda_nao_entra_na_media(self):
        """Consulta num dia sem minutos disponíveis: o retrato existe (os
        minutos agendados contam), mas a ocupação fica vazia e a média
        diária a ignora — com 0 gravado, a média mentiria (D7)."""
        self._rodar_rotina()
        sem_grade = self._retrato(self.prof_sem_grade, self.d_futuro)
        self.assertEqual(sem_grade.minutos_disponiveis, 0)
        self.assertEqual(sem_grade.minutos_agendados, 30)
        self.env.cr.execute(
            "SELECT ocupacao_pct IS NULL FROM gz_clinica_ocupacao_dia "
            "WHERE id = %s", [sem_grade.id])
        self.assertTrue(self.env.cr.fetchone()[0],
                        "ocupação de dia sem agenda tem de ser vazia")
        com_grade = self._retrato(self.prof_a, self.d_futuro)
        [(media,)] = self.Ocupacao.sudo()._read_group(
            [("id", "in", (sem_grade | com_grade).ids)], [],
            ["ocupacao_pct:avg"])
        self.assertAlmostEqual(media, com_grade.ocupacao_pct, 2)

    def test_dia_que_perdeu_a_agenda_some_do_retrato(self):
        """Ausência de dia inteiro lançada depois do retrato: o dia não
        tem mais agenda nem consulta, e o retrato antigo sai."""
        self._rodar_rotina()
        dia = self.hoje + timedelta(days=10)
        self.assertTrue(self._retrato(self.prof_a, dia))
        self.env["gz.clinica.profissional.ausencia"].create({
            "profissional_id": self.prof_a.id, "motivo": "ferias",
            "dia_inteiro": True, "data_inicio": dia, "data_fim": dia})
        self._rodar_rotina()
        self.assertFalse(self._retrato(self.prof_a, dia))

    # ══════════════════════════════════════════════════════════════════
    # Janela e congelamento
    # ══════════════════════════════════════════════════════════════════
    def test_janela_de_hoje_menos_7_a_hoje_mais_30(self):
        self._rodar_rotina()
        dias = set(self._retratos().mapped("data"))
        self.assertIn(self.hoje - timedelta(days=7), dias)
        self.assertIn(self.hoje + timedelta(days=30), dias)
        self.assertNotIn(self.hoje + timedelta(days=31), dias)
        self.assertNotIn(self.d_fora, dias,
                         "dia de mais de 7 dias atrás não é retratado")

    def test_retrato_de_mais_de_7_dias_fica_congelado(self):
        congelado = self.Ocupacao.sudo().create({
            "company_id": self.empresa_a.id,
            "profissional_id": self.prof_a.id,
            "data": self.d_congelado,
            "minutos_disponiveis": 999, "minutos_agendados": 7,
        })
        self._rodar_rotina()
        congelado.invalidate_recordset()
        self.assertEqual(congelado.minutos_disponiveis, 999)
        self.assertEqual(congelado.minutos_agendados, 7)

    # ══════════════════════════════════════════════════════════════════
    # Rotina: teto, laço por empresa, savepoint por item
    # ══════════════════════════════════════════════════════════════════
    def test_rotina_diaria_com_teto(self):
        cron = self.env.ref(XMLID_CRON)
        self.assertTrue(cron.active)
        self.assertEqual((cron.interval_number, cron.interval_type),
                         (1, "days"))
        self.assertEqual(cron.model_id.model, "gz.clinica.ocupacao.dia")
        self.assertIn("limite=", cron.code)
        self.assertEqual(self.Ocupacao._cron_gz_ocupacao_retratar(limite=1),
                         1, "o teto conta profissionais por rodada")

    def test_retratar_por_empresa_usa_o_hoje_da_filial(self):
        feitos = self.Ocupacao._gz_retratar(self.prof_a | self.prof_b)
        self.assertEqual(feitos, 2)
        retrato_b = self._retrato(self.prof_b, self.hoje_b + timedelta(3))
        self.assertEqual(retrato_b.company_id, self.empresa_b)
        self.assertEqual(retrato_b.minutos_disponiveis, 120)
        self.assertEqual(retrato_b.minutos_agendados, 30)

    def test_um_profissional_com_erro_nao_derruba_os_outros(self):
        Model = type(self.Ocupacao)
        original = Model._gz_gravar_profissional

        def falha_na_dra_a(registro, profissional, *args, **kwargs):
            if profissional == self.prof_a:
                raise ValueError("falha simulada (R3)")
            return original(registro, profissional, *args, **kwargs)

        with patch.object(Model, "_gz_gravar_profissional", autospec=True,
                          side_effect=falha_na_dra_a), \
                mute_logger("odoo.addons.gz_clinica.models.ocupacao_dia"):
            feitos = self.Ocupacao._gz_retratar(
                self.prof_a | self.prof_sem_grade)
        self.assertEqual(feitos, 1)
        self.assertFalse(self._retratos(self.prof_a))
        self.assertTrue(self._retratos(self.prof_sem_grade))


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_r3")
class TestOcupacaoTela(_BaseOcupacao):
    """REL-14 no padrão de §4.6, acesso por empresa e por papel."""

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 4 — as medidas DA TELA agregam
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_4_medidas_da_tela_agregam(self):
        """Pivô e gráfico de "Agenda e ocupação", como o gestor abre: toda
        medida com agregador, nada de `id`, e a ocupação como MÉDIA.

        Retratos gravados à mão (não pela rotina): o assunto é a TELA."""
        for dias, agendados in ((0, 120), (1, 60)):
            self.Ocupacao.sudo().create({
                "company_id": self.empresa_a.id,
                "profissional_id": self.prof_a.id,
                "data": self.hoje + timedelta(days=dias),
                "minutos_disponiveis": 240, "minutos_agendados": agendados,
                "ocupacao_pct": agendados * 100.0 / 240})
        env = self.env(user=self.gestor)
        falhas = falhas_das_medidas_da_acao(env, XMLID_ACAO)
        self.assertFalse(falhas, "Medida que quebra a tela:\n  "
                         + "\n  ".join(falhas))
        acao = self.env.ref(XMLID_ACAO)
        pivo = {v.view_mode: v.view_id for v in acao.view_ids}["pivot"]
        medidas, linhas, colunas = _arch_do_pivo(
            _ler_arch(env["gz.clinica.ocupacao.dia"], pivo))
        self.assertEqual(medidas[0], "__count")
        for medida in ("horas_disponiveis", "horas_agendadas",
                       "horas_realizadas", "ocupacao_pct"):
            self.assertIn(medida, medidas)
        self.assertEqual((linhas, colunas), (["profissional_id"],
                                             ["data:week"]))
        campo = env["gz.clinica.ocupacao.dia"].fields_get(
            ["ocupacao_pct"], ["aggregator", "string"])["ocupacao_pct"]
        self.assertEqual(campo["aggregator"], "avg")
        self.assertEqual(campo["string"], "Ocupação média diária %")

    def test_filtros_e_agrupamentos_da_busca_executam(self):
        self._rodar_rotina()
        falhas = falhas_das_buscas_da_acao(
            self.env(user=self.gestor), XMLID_ACAO, self.hoje, FUSO_A)
        self.assertFalse(falhas, "\n  ".join(falhas))

    def test_proximos_30_dias_e_passado(self):
        self._rodar_rotina()
        acao = self.env.ref(XMLID_ACAO)
        arch = etree.fromstring(self.Ocupacao.get_views(
            [(acao.search_view_id.id, "search")])["views"]["search"]["arch"])
        contexto = contexto_do_cliente(FUSO_A, self.hoje)

        def dias(nome):
            [no] = arch.xpath("//filter[@name='%s']" % nome)
            return set(self.Ocupacao.sudo().search(
                safe_eval(no.get("domain"), contexto)
                + [("profissional_id", "=", self.prof_a.id)]).mapped("data"))

        proximos = dias("f_proximos_30")
        self.assertIn(self.hoje, proximos)
        self.assertIn(self.hoje + timedelta(days=30), proximos)
        self.assertNotIn(self.hoje - timedelta(days=1), proximos)
        passado = dias("f_passado")
        self.assertIn(self.hoje - timedelta(days=1), passado)
        self.assertNotIn(self.hoje, passado)

    def test_acao_no_padrao_de_tela(self):
        acao = self.env.ref(XMLID_ACAO)
        self.assertEqual(acao.res_model, "gz.clinica.ocupacao.dia")
        self.assertEqual(acao.path, "clinica-rel-ocupacao")
        self.assertEqual(acao.view_mode.split(",")[:3],
                         ["pivot", "graph", "list"])
        self.assertIn("gz_capacidade_minutos", acao.help or "")
        self.assertIn("média", acao.help or "")
        contexto = safe_eval(acao.context or "{}", {"uid": self.env.uid})
        nomes = nomes_da_busca(self.env, acao)
        self.assertIn("search_default_f_periodo", contexto)
        for chave in contexto:
            if chave.startswith("search_default_"):
                self.assertIn(chave[len("search_default_"):], nomes, chave)
        lista = {v.view_mode: v.view_id for v in acao.view_ids}["list"]
        arch = etree.fromstring(self.Ocupacao.get_views(
            [(lista.id, "list")])["views"]["list"]["arch"])
        self.assertEqual((arch.get("create"), arch.get("edit")), ("0", "0"))

    def test_menu_com_pai_e_grupos(self):
        menu = self.env.ref("gz_clinica.menu_rel_ocupacao")
        self.assertEqual(menu.parent_id,
                         self.env.ref("gz_clinica.menu_rel_sec_atendimento"))
        self.assertEqual(menu.action, self.env.ref(XMLID_ACAO))
        esperado = self.env["res.groups"]
        for grupo in GESTAO:
            esperado |= self.env.ref(grupo)
        self.assertEqual(menu.group_ids, esperado)

    def test_favoritos_compartilhados(self):
        favoritos = self.env["ir.filters"].search(
            [("action_id", "=", self.env.ref(XMLID_ACAO).id)])
        self.assertTrue(2 <= len(favoritos) <= 4, len(favoritos))
        for favorito in favoritos:
            self.assertFalse(favorito.user_ids, favorito.name)
            self.assertFalse(favorito.is_default, favorito.name)
            self.assertEqual(favorito.model_id, "gz.clinica.ocupacao.dia")

    # ── Acesso ────────────────────────────────────────────────────────
    def test_gestor_ve_so_as_empresas_marcadas(self):
        self._rodar_rotina()
        meus = self._retratos(self.prof_a, self.prof_b)
        de_a = meus.filtered(lambda r: r.company_id == self.empresa_a)
        de_b = meus - de_a
        self.assertTrue(de_a and de_b)
        visiveis = self.Ocupacao.with_user(self.gestor).search(
            [("id", "in", meus.ids)])
        self.assertEqual(visiveis, de_a)
        ambas = self.Ocupacao.with_user(self.gestor_ab).with_context(
            allowed_company_ids=(self.empresa_a | self.empresa_b).ids
        ).search([("id", "in", meus.ids)])
        self.assertEqual(ambas, meus)

    def test_medico_nao_le_o_retrato(self):
        with self.assertRaises(AccessError):
            self.Ocupacao.with_user(self.medico).search([])

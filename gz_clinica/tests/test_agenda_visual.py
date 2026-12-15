# -*- coding: utf-8 -*-
"""Agenda na tela: cor por tipo, hachurado, feriados e título (tarefa T1b).

O que a recepção via antes (onda 0):

* a ação "Agendar Consulta" abria com o filtro "Agendadas" — quem fazia
  check-in SUMIA da agenda e o horário parecia livre;
* cor por profissional, sem legenda, sem filtro lateral;
* consulta não confirmada e falta com a mesma cara de consulta normal;
* feriado da clínica (`gz.clinica.fechamento`) invisível no calendário;
* título "código — paciente — data": a data repete o que a grade já
  mostra e o tipo não aparece;
* `action_consulta_medico` declarada DUAS vezes no XML — a segunda
  vencia em silêncio e apontava para um filtro inexistente.

Vermelhos declarados (decisao_admin.md §4.2, T1b): `test_v1_*` a
`test_v4_*`. Os demais testes também falham na onda 0 (comportamento
novo) e estão listados no relatório da tarefa.

Rodar: --test-tags gz_up_t1b
"""
from datetime import datetime, time, timedelta

import pytz
from lxml import etree

from odoo.addons.gz_clinica.models.gz_selecoes import TIPOS_AGENDAMENTO
from odoo.tests import TransactionCase, tagged
from odoo.tools import file_path
from odoo.tools.safe_eval import safe_eval

FUSO = "America/Sao_Paulo"


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t1b")
class TestAgendaVisual(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        # Configuração fixada: o teste não depende da base em que roda.
        cls.empresa.partner_id.tz = FUSO
        cls.empresa.gz_validar_agenda_profissional = False
        cls.fuso = pytz.timezone(FUSO)
        cls.hoje = datetime.now(cls.fuso).date()
        # Longe das sementes (feriados e ausências em até ~6 dias úteis).
        cls.dia = cls.hoje + timedelta(days=40)

        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.Fechamento = cls.env["gz.clinica.fechamento"]
        cls.prof = cls.env["hr.employee"].create({
            "name": "Dra. Agenda Visual", "is_profissional_saude": True,
            "company_id": cls.empresa.id})
        cls.paciente = cls.env["res.partner"].create({
            "name": "Maria Agenda", "is_paciente": True})

        cls.empresa_b = cls.env["res.company"].create(
            {"name": "Unidade B (agenda visual)"})
        cls.empresa_b.partner_id.tz = FUSO

    # ── Auxiliares ───────────────────────────────────────────────────

    def _utc(self, dia, hora=0, minuto=0, segundo=0):
        """Hora LOCAL da filial → UTC ingênuo (o que o banco guarda)."""
        local = self.fuso.localize(
            datetime.combine(dia, time(hora, minuto, segundo)))
        return local.astimezone(pytz.UTC).replace(tzinfo=None)

    def _texto_utc(self, dia, hora=0, minuto=0, segundo=0):
        """O que o cliente manda ao `get_unusual_days`
        (`serializeDateTime` do intervalo local, em UTC)."""
        return self._utc(dia, hora, minuto, segundo).strftime(
            "%Y-%m-%d %H:%M:%S")

    def _dias_incomuns(self, *args, empresas=None):
        """`get_unusual_days` como o calendário chama: o cliente web
        SEMPRE manda `allowed_company_ids` (as filiais do seletor). Sem
        ele, `env.companies` seria todas as filiais do usuário."""
        empresas = empresas or self.empresa
        return self.Consulta.with_context(
            allowed_company_ids=empresas.ids).get_unusual_days(*args)

    def _consulta(self, hora, **vals):
        return self.Consulta.create(dict({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "data_hora": self._utc(self.dia, hora),
        }, **vals))

    def _estado(self, consulta, estado):
        """Põe a consulta no estado por SQL: é FIXTURE, não o fluxo em
        teste. Assim o teste não depende das transições da máquina de
        estados (T2), que pode endurecer o `write`."""
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE gz_clinica_consulta SET estado = %s WHERE id = %s",
            (estado, consulta.id))
        consulta.invalidate_recordset()

    def _fechar(self, dia, empresa=None, **extra):
        return self.Fechamento.create(dict({
            "name": "Feriado (agenda visual)",
            "data_inicio": dia,
            "company_id": (empresa or self.empresa).id,
        }, **extra))

    def _contexto_acao(self, xmlid):
        acao = self.env.ref(xmlid)
        return acao, safe_eval(acao.context or "{}", {"uid": self.env.uid})

    def _views_da_acao(self, xmlid):
        """O que o cliente recebe ao abrir a ação: `get_views` com as
        visões da ação e o contexto dela."""
        acao, contexto = self._contexto_acao(xmlid)
        visoes = [list(v) for v in acao.views]
        visoes.append([acao.search_view_id.id or False, "search"])
        return self.env[acao.res_model].with_context(**contexto).get_views(
            visoes, {"load_filters": False, "toolbar": False})

    def _arch(self, xmlid, tipo):
        res = self._views_da_acao(xmlid)
        return etree.fromstring(res["views"][tipo]["arch"]), res

    # ── Vermelho 1: feriado sombreado ────────────────────────────────

    def test_v1_unusual_days_devolve_o_feriado(self):
        """O calendário chama `get_unusual_days(inicio, fim)` com o
        intervalo LOCAL serializado em UTC e sombreia as datas True."""
        feriado = self.hoje + timedelta(days=60)
        self._fechar(feriado, name="Independência (teste)")
        inicio = feriado - timedelta(days=1)
        fim = feriado + timedelta(days=3)

        dias = self._dias_incomuns(
            self._texto_utc(inicio), self._texto_utc(fim, 23, 59, 59))

        self.assertIs(dias.get(feriado.isoformat()), True,
                      "O feriado da clínica tem de vir sombreado.")
        self.assertEqual(
            {d for d, fechado in dias.items() if fechado},
            {feriado.isoformat()},
            "Só o feriado é dia incomum: os demais dias abrem.")
        # Um dia por dia LOCAL do intervalo. O fim chega como
        # "D+4 02:59:59" UTC; sem o fuso da filial apareceria um dia a mais.
        esperado = [(inicio + timedelta(days=n)).isoformat()
                    for n in range((fim - inicio).days + 1)]
        self.assertEqual(sorted(dias), esperado)

    def test_unusual_days_recesso_parcial_e_sem_fim(self):
        """Recesso cobre o período; parcial (só alguns profissionais) não
        fecha a clínica; sem `date_to`, vale o dia de `date_from`."""
        base = self.hoje + timedelta(days=70)
        self._fechar(base, data_fim=base + timedelta(days=2),
                     tipo="recesso", name="Recesso (teste)")
        self._fechar(base + timedelta(days=4),
                     profissional_ids=[(6, 0, [self.prof.id])],
                     name="Parcial (teste)")

        dias = self._dias_incomuns(
            self._texto_utc(base), self._texto_utc(base + timedelta(days=5),
                                                   23, 59, 59))
        fechados = sorted(d for d, f in dias.items() if f)
        self.assertEqual(
            fechados,
            [(base + timedelta(days=n)).isoformat() for n in range(3)],
            "Recesso de 3 dias sombreado; o fechamento parcial não.")

        so_um = self._dias_incomuns(self._texto_utc(base, 12))
        self.assertEqual(so_um, {base.isoformat(): True})

    def test_unusual_days_multiempresa(self):
        """Duas filiais. O sombreado diz "ninguém atende": com as duas
        selecionadas, só o dia fechado nas DUAS; com uma, o dela."""
        dia_comum = self.hoje + timedelta(days=80)
        so_b = dia_comum + timedelta(days=1)
        self._fechar(dia_comum)
        self._fechar(dia_comum, empresa=self.empresa_b)
        self._fechar(so_b, empresa=self.empresa_b)
        args = (self._texto_utc(dia_comum),
                self._texto_utc(so_b, 23, 59, 59))

        def fechados(empresas):
            return {d for d, f in self._dias_incomuns(
                *args, empresas=empresas).items() if f}

        self.assertEqual(fechados(self.empresa),
                         {dia_comum.isoformat()},
                         "O fechamento da filial B não sombreia a A.")
        self.assertEqual(fechados(self.empresa_b),
                         {dia_comum.isoformat(), so_b.isoformat()})
        self.assertEqual(fechados(self.empresa | self.empresa_b),
                         {dia_comum.isoformat()},
                         "Com as duas filiais, só o dia em que as duas "
                         "fecham.")

    def test_unusual_days_pela_recepcao(self):
        """A recepção abre a agenda: o método roda com o usuário dela,
        sem acesso de escrita a fechamento."""
        feriado = self.hoje + timedelta(days=90)
        self._fechar(feriado)
        recepcao = self.env["res.users"].create({
            "name": "Recepção Agenda Visual",
            "login": "recepcao.agenda.visual",
            "company_id": self.empresa.id,
            "company_ids": [(6, 0, [self.empresa.id])],
            "group_ids": [(4, self.env.ref("base.group_user").id),
                          (4, self.env.ref("gz_clinica.group_recepcao").id)],
        })
        dias = self.Consulta.with_user(recepcao).with_context(
            allowed_company_ids=self.empresa.ids).get_unusual_days(
            self._texto_utc(feriado), self._texto_utc(feriado, 23, 59, 59))
        self.assertEqual(dias, {feriado.isoformat(): True})

    # ── Vermelho 2: hachurado e riscado ──────────────────────────────

    def test_v2_hachurado_e_riscado(self):
        """Não confirmada = hachurado; falta = riscado. A visão lê
        `is_hatched`/`is_striked` do registro (calendar_model.js)."""
        sem_resposta = self._consulta(8, gz_confirmada="aguardando")
        sem_selo = self._consulta(9)
        avisou = self._consulta(10, gz_confirmada="desmarcou")
        confirmada = self._consulta(11, gz_confirmada="confirmada")
        falta = self._consulta(12)
        self._estado(falta, "falta")
        chegou = self._consulta(13)
        self._estado(chegou, "sala_espera")
        todas = sem_resposta | sem_selo | avisou | confirmada | falta | chegou

        # Lidos como o calendário lê: search_read.
        lidos = {r["id"]: r for r in self.Consulta.search_read(
            [("id", "in", todas.ids)], ["is_hatched", "is_striked"])}
        hachuradas = {i for i, r in lidos.items() if r["is_hatched"]}
        riscadas = {i for i, r in lidos.items() if r["is_striked"]}

        self.assertEqual(hachuradas, set((sem_resposta | sem_selo | avisou).ids),
                         "Agendada sem 'Confirmada' = hachurada.")
        self.assertEqual(riscadas, {falta.id}, "Só a falta é riscada.")
        self.assertFalse(lidos[chegou.id]["is_hatched"],
                         "Quem fez check-in não fica hachurado.")

        # O valor acompanha a confirmação, sem gravar nada.
        sem_resposta.gz_confirmada = "confirmada"
        self.assertFalse(sem_resposta.is_hatched)

    def test_cor_fixa_por_tipo(self):
        """Cor estável por tipo de agendamento: inteiro (a visão
        transforma inteiro em cor fixa; seleção ou texto pegariam a ordem
        de chegada) e um tipo não divide cor com outro."""
        cores = {tipo: self.Consulta.new({"tipo_visita": tipo}).gz_cor_agenda
                 for tipo, _rotulo in TIPOS_AGENDAMENTO}
        for tipo, cor in cores.items():
            self.assertIsInstance(cor, int)
            self.assertTrue(cor > 0, "Tipo %s sem cor (0 = cinza)." % tipo)
        self.assertEqual(len(set(cores.values())), len(cores),
                         "Dois tipos com a mesma cor: %s" % cores)

        consulta = self._consulta(14, tipo_visita="retorno")
        self.assertEqual(consulta.gz_cor_agenda, cores["retorno"])
        self.assertFalse(
            self.Consulta._fields["gz_cor_agenda"].store,
            "gz_cor_agenda é calculado, não gravado.")

    # ── Título "Paciente · Tipo" ─────────────────────────────────────

    def test_titulo_paciente_tipo_so_com_contexto(self):
        """Na agenda, "Paciente · Tipo". Fora dela, o rótulo de sempre
        (com o código), que o resto do sistema usa."""
        consulta = self._consulta(15, tipo_visita="retorno")
        self.assertIn(consulta.name, consulta.display_name,
                      "Sem a chave, o rótulo global não muda.")

        na_agenda = consulta.with_context(gz_agenda_titulo=True)
        self.assertEqual(na_agenda.display_name, "Maria Agenda · Retorno")
        lido = self.Consulta.with_context(gz_agenda_titulo=True).search_read(
            [("id", "=", consulta.id)], ["display_name"])
        self.assertEqual(lido[0]["display_name"], "Maria Agenda · Retorno")

        # O cache por contexto não vaza para o rótulo global.
        self.assertIn(consulta.name, consulta.display_name)

        _acao, contexto = self._contexto_acao(
            "gz_clinica.action_agendar_consulta")
        self.assertTrue(contexto.get("gz_agenda_titulo"),
                        "A ação da agenda liga o título curto.")

    # ── Vermelho 3: a agenda não esconde quem fez check-in ───────────

    def test_v3_acao_da_agenda_sem_filtro_agendadas(self):
        acao, contexto = self._contexto_acao(
            "gz_clinica.action_agendar_consulta")
        self.assertNotIn(
            "search_default_filter_agendadas", contexto,
            "Com 'Agendadas' por padrão, quem faz check-in some da agenda "
            "e o horário parece livre.")
        self.assertTrue(contexto.get("search_default_filter_nao_canceladas"))
        self.assertEqual(acao.view_mode.split(",")[0], "calendar")

    def test_filtro_nao_canceladas_mantem_checkin_e_falta(self):
        """O filtro padrão da agenda: some só a cancelada. A falta fica
        (riscada) e quem chegou continua ocupando o horário."""
        arch, _res = self._arch("gz_clinica.action_agendar_consulta",
                                "search")
        filtro = arch.xpath("//filter[@name='filter_nao_canceladas']")
        self.assertTrue(filtro, "A busca da ação não tem o filtro novo.")
        dominio = safe_eval(filtro[0].get("domain"), {"uid": self.env.uid})

        agendada = self._consulta(8)
        chegou = self._consulta(9)
        self._estado(chegou, "sala_espera")
        falta = self._consulta(10)
        self._estado(falta, "falta")
        cancelada = self._consulta(11)
        self._estado(cancelada, "cancelada")
        todas = agendada | chegou | falta | cancelada

        vistas = self.Consulta.search(dominio + [("id", "in", todas.ids)])
        self.assertEqual(vistas, agendada | chegou | falta)

    # ── Vermelho 4: uma declaração só ────────────────────────────────

    def test_v4_action_consulta_medico_declarada_uma_vez(self):
        with open(file_path("gz_clinica/views/consulta_views.xml"),
                  "rb") as arquivo:
            xml = etree.parse(arquivo)
        declaracoes = xml.xpath("//record[@id='action_consulta_medico']")
        self.assertEqual(
            len(declaracoes), 1,
            "Duas declarações do mesmo xmlid: a segunda vence em silêncio.")
        _acao, contexto = self._contexto_acao(
            "gz_clinica.action_consulta_medico")
        self.assertNotIn("search_default_filter_hoje", contexto,
                         "filter_hoje não existe na busca da consulta.")
        self.assertEqual(contexto.get("default_tipo_profissional"), "medico")

    # ── A visão calendar que o cliente recebe ────────────────────────

    def test_visao_calendar_da_acao(self):
        """Valida o arch entregue por `get_views` da ação (já passou pela
        validação de visão do servidor) contra o que o calendário do
        Odoo 19 lê: calendar_arch_parser.js e calendar_model.js."""
        arch, res = self._arch("gz_clinica.action_agendar_consulta",
                               "calendar")
        campos_modelo = res["models"]["gz.clinica.consulta"]["fields"]

        self.assertEqual(arch.tag, "calendar")
        self.assertEqual(arch.get("color"), "gz_cor_agenda")
        self.assertEqual(arch.get("show_unusual_days"), "1")
        self.assertEqual(arch.get("scales"), "day,week,month")
        self.assertIn(arch.get("mode"), arch.get("scales").split(","))
        self.assertEqual(arch.get("quick_create"), "0")

        campos = {f.get("name"): f for f in arch.iter("field")}
        for nome in campos:
            self.assertIn(nome, campos_modelo,
                          "Campo %s do arch fora do modelo." % nome)
        # O modelo JS lê is_hatched/is_striked do registro: precisam ser
        # buscados (presentes no arch), mas não aparecem no balão.
        for nome in ("is_hatched", "is_striked"):
            self.assertIn(nome, campos)
            self.assertEqual(campos[nome].get("invisible"), "1")
        self.assertEqual(campos["tipo_visita"].get("filters"), "1",
                         "Legenda/filtro por tipo (herda a cor do evento).")
        self.assertEqual(campos["profissional_id"].get("filters"), "1")
        self.assertEqual(campos["profissional_id"].get("avatar_field"),
                         "avatar_128")
        self.assertIn("avatar_128",
                      self.env["hr.employee"]._fields,
                      "avatar_field aponta para campo do hr.employee.")
        self.assertEqual(campos["consultorio_id"].get("filters"), "1")
        # Balão: tipo, confirmação, profissional, sala e situação.
        for nome in ("gz_confirmada", "estado"):
            self.assertIn(nome, campos)

    def test_acoes_com_calendario_primeiro_usam_o_titulo(self):
        for xmlid in ("gz_clinica.action_agendar_consulta",
                      "gz_clinica.action_consulta_medico",
                      "gz_clinica.action_consulta_odonto"):
            acao, contexto = self._contexto_acao(xmlid)
            self.assertEqual(acao.view_mode.split(",")[0], "calendar", xmlid)
            self.assertTrue(contexto.get("gz_agenda_titulo"), xmlid)

# -*- coding: utf-8 -*-
"""Paciente ativo, em risco e inativo (tarefa T8; decisões D3, Q2 e D19).

Fato gravado, classificação calculada:

* as datas da primeira consulta e da última consulta médica e
  odontológica ficam no paciente, recalculadas pelas consultas
  finalizadas (sem rotina);
* a situação sai dessas datas e das janelas da EMPRESA ativa, na hora da
  leitura — e a busca (`search=`) traduz a situação num domínio de data,
  para a régua e as listas filtrarem "inativos" sem cron;
* o relatório "Situação dos pacientes" é uma visão SQL por paciente ×
  empresa × área, com as janelas de cada filial.

Vermelhos declarados (decisao_admin §4.2, T8):
  1. médico há 7 meses → em risco; há 13 → inativo;
  2. odonto há 4 meses → em risco; há 7 → inativo;
  3. mudar a janela na empresa muda a classificação;
  4. `search([('gz_situacao_paciente','=','inativo')])` devolve exatamente
     os esperados;
  5. finalizar uma consulta atualiza `gz_ultima_consulta_*`;
  6. o SQL separa empresa × área.

Datas sempre relativas a "hoje" NO FUSO DA EMPRESA (America/Sao_Paulo,
fixado no setUp), às 08h locais em diante — nunca perto da meia-noite.

Rodar: --test-tags gz_up_t8
"""
from datetime import datetime, time, timedelta
from unittest.mock import patch

import pytz
from dateutil.relativedelta import relativedelta
from lxml import etree

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .comum import GzClinicaTestCase

JANELAS_PADRAO = {
    "gz_paciente_risco_meses": 6, "gz_paciente_inativo_meses": 12,
    "gz_paciente_risco_meses_odonto": 3,
    "gz_paciente_inativo_meses_odonto": 6,
}


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t8")
class TestPacienteAtividade(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Employee = cls.env["hr.employee"]
        Tipo = cls.env["gz.clinica.tipo.consulta"]
        cls.empresa = cls.env.company
        cls.empresa_b = cls.env["res.company"].create(
            {"name": "Unidade B (T8)"})
        for empresa in cls.empresa | cls.empresa_b:
            empresa.partner_id.tz = "America/Sao_Paulo"
            empresa.gz_validar_agenda_profissional = False
            empresa.write(JANELAS_PADRAO)
        cls.tipo_med = Tipo.create(
            {"name": "Consulta médica (T8)", "tipo": "medica"})
        cls.tipo_odo = Tipo.create(
            {"name": "Consulta odontológica (T8)", "tipo": "odontologica"})
        cls.profissionais = {}
        for empresa in cls.empresa | cls.empresa_b:
            for odonto, tipo in ((False, "medico"), (True, "dentista")):
                cls.profissionais[empresa.id, odonto] = Employee.create({
                    "name": "%s %s (T8)" % (tipo, empresa.name),
                    "tipo_profissional": tipo,
                    "is_profissional_saude": True,
                    "company_id": empresa.id,
                })
        cls._seq = 0

    # ── auxiliares ────────────────────────────────────────────────────
    def _hoje_local(self, empresa=None):
        fuso = (empresa or self.empresa)._gz_fuso()
        return pytz.UTC.localize(fields.Datetime.now()).astimezone(
            fuso).date()

    def _ha(self, meses=0, dias=0, empresa=None):
        """UTC ingênuo de "hoje − meses − dias", às 08h locais da filial."""
        empresa = empresa or self.empresa
        fuso = empresa._gz_fuso()
        dia = self._hoje_local(empresa) - relativedelta(months=meses,
                                                        days=dias)
        return fuso.localize(datetime.combine(dia, time(8))).astimezone(
            pytz.UTC).replace(tzinfo=None)

    def _consulta(self, paciente, quando, odonto=False, empresa=None,
                  estado="finalizada"):
        """Consulta direto no estado pedido (a trava de imutabilidade age
        no `write`, não no `create`). Cada uma 40 min depois da anterior,
        no mesmo dia local: o mesmo profissional nunca colide."""
        empresa = empresa or self.empresa
        type(self)._seq += 1
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": paciente.id,
            "profissional_id": self.profissionais[empresa.id, odonto].id,
            "tipo_consulta_id": (self.tipo_odo if odonto
                                 else self.tipo_med).id,
            "data_hora": quando + timedelta(minutes=40 * (self._seq % 18)),
            "estado": estado,
            "company_id": empresa.id,
        })

    def _paciente(self, nome, **extra):
        return self._gz_paciente(nome + " (T8)", **extra)

    def _situacao(self, paciente, empresa=None):
        paciente.invalidate_recordset()
        return paciente.with_company(empresa or self.empresa) \
            .gz_situacao_paciente

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 1 e 2 — as janelas padrão (Q2)
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_1_medico_7_meses_em_risco_13_inativo(self):
        """Médico: em risco depois de 6 meses, inativo depois de 12."""
        risco = self._paciente("Médico 7 meses")
        self._consulta(risco, self._ha(meses=7))
        inativo = self._paciente("Médico 13 meses")
        self._consulta(inativo, self._ha(meses=13))
        ativo = self._paciente("Médico 5 meses")
        self._consulta(ativo, self._ha(meses=5))

        self.assertEqual(self._situacao(risco), "em_risco")
        self.assertEqual(risco.gz_situacao_medica, "em_risco")
        self.assertEqual(risco.gz_situacao_odonto, "nunca")
        self.assertEqual(self._situacao(inativo), "inativo")
        self.assertEqual(self._situacao(ativo), "ativo")

    def test_vermelho_2_odonto_4_meses_em_risco_7_inativo(self):
        """Odonto: em risco depois de 3 meses, inativo depois de 6 — a
        mesma consulta, se fosse médica, ainda seria ativa."""
        risco = self._paciente("Odonto 4 meses")
        self._consulta(risco, self._ha(meses=4), odonto=True)
        inativo = self._paciente("Odonto 7 meses")
        self._consulta(inativo, self._ha(meses=7), odonto=True)

        self.assertEqual(self._situacao(risco), "em_risco")
        self.assertEqual(risco.gz_situacao_odonto, "em_risco")
        self.assertEqual(risco.gz_situacao_medica, "nunca")
        self.assertEqual(self._situacao(inativo), "inativo")
        self.assertFalse(risco.gz_ultima_consulta_medica_em)

    def test_melhor_das_duas_areas(self):
        """Inativo na médica e ativo na odonto = ativo (o paciente ainda
        frequenta a clínica)."""
        paciente = self._paciente("Duas áreas")
        self._consulta(paciente, self._ha(meses=13))
        self._consulta(paciente, self._ha(meses=1), odonto=True)
        self.assertEqual(self._situacao(paciente), "ativo")
        self.assertEqual(paciente.gz_situacao_medica, "inativo")
        self.assertEqual(paciente.gz_situacao_odonto, "ativo")

    def test_so_consulta_finalizada_conta(self):
        """Cancelada, falta e agendada não são atendimento."""
        paciente = self._paciente("Sem atendimento")
        self._consulta(paciente, self._ha(meses=1), estado="cancelada")
        self._consulta(paciente, self._ha(meses=2), estado="falta")
        self._consulta(paciente, self._ha(dias=-5), estado="agendada")
        self.assertFalse(paciente.gz_primeira_consulta_em)
        self.assertFalse(paciente.gz_ultima_consulta_medica_em)
        self.assertEqual(self._situacao(paciente), "nunca")
        self.assertEqual(paciente.gz_situacao_medica, "nunca")

    def test_contato_que_nao_e_paciente_fica_sem_situacao(self):
        contato = self.env["res.partner"].create(
            {"name": "Fornecedor (T8)", "is_company": True})
        self.assertFalse(self._situacao(contato))

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 3 — as janelas são DA EMPRESA
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_3_janela_da_empresa_muda_a_classificacao(self):
        paciente = self._paciente("Janela da empresa")
        self._consulta(paciente, self._ha(meses=7))
        self.assertEqual(self._situacao(paciente), "em_risco")

        self.empresa.gz_paciente_risco_meses = 8
        self.assertEqual(self._situacao(paciente), "ativo")
        self.assertIn(paciente, self.env["res.partner"].search(
            [("gz_situacao_paciente", "=", "ativo")]))

        self.empresa.write({"gz_paciente_risco_meses": 3,
                            "gz_paciente_inativo_meses": 6})
        self.assertEqual(self._situacao(paciente), "inativo")
        self.assertIn(paciente, self.env["res.partner"].search(
            [("gz_situacao_paciente", "=", "inativo")]))

    def test_janelas_da_empresa_ativa(self):
        """A mesma pessoa, lida na filial B (janela maior), é ativa."""
        paciente = self._paciente("Empresa ativa")
        self._consulta(paciente, self._ha(meses=7))
        self.empresa_b.gz_paciente_risco_meses = 9
        self.assertEqual(self._situacao(paciente), "em_risco")
        self.assertEqual(self._situacao(paciente, self.empresa_b), "ativo")
        Partner = self.env["res.partner"].with_company(self.empresa_b)
        self.assertIn(paciente, Partner.search(
            [("gz_situacao_paciente", "=", "ativo")]))

    def test_constraint_risco_menor_que_inativo(self):
        """0 < risco < inativo, nas duas áreas. Cada recusa num savepoint:
        o valor recusado não fica no cache para a próxima tentativa."""
        sp = self.env.cr.savepoint
        msg = "maior que zero e menor que"
        with self.assertRaisesRegex(ValidationError, msg), sp():
            self.empresa.gz_paciente_risco_meses = 12
        with self.assertRaisesRegex(ValidationError, "odontológica"), sp():
            self.empresa.gz_paciente_risco_meses_odonto = 0
        with self.assertRaisesRegex(ValidationError, msg), sp():
            self.empresa.write({"gz_paciente_risco_meses": 7,
                                "gz_paciente_inativo_meses": 7})
        # O caminho da tela: as configurações gravam na empresa.
        with self.assertRaisesRegex(ValidationError, msg), sp():
            self.env["res.config.settings"].create({
                "gz_paciente_risco_meses_odonto": 6}).execute()
        self.empresa.write({"gz_paciente_risco_meses": 2,
                            "gz_paciente_inativo_meses": 3})
        self.assertEqual(self.empresa.gz_paciente_inativo_meses, 3)

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 4 — a busca devolve exatamente os esperados
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_4_busca_por_situacao_exata(self):
        p_inativo = self._paciente("Busca inativo médico")
        self._consulta(p_inativo, self._ha(meses=13))
        p_inativo_odo = self._paciente("Busca inativo odonto")
        self._consulta(p_inativo_odo, self._ha(meses=7), odonto=True)
        p_inativo_cancel = self._paciente("Busca inativo com cancelada")
        self._consulta(p_inativo_cancel, self._ha(meses=14))
        self._consulta(p_inativo_cancel, self._ha(meses=1),
                       estado="cancelada")
        p_risco = self._paciente("Busca em risco")
        self._consulta(p_risco, self._ha(meses=7))
        self._consulta(p_risco, self._ha(meses=8), odonto=True)
        p_ativo = self._paciente("Busca ativo")
        self._consulta(p_ativo, self._ha(meses=1))
        p_ativo_odo = self._paciente("Busca ativo pela odonto")
        self._consulta(p_ativo_odo, self._ha(meses=13))
        self._consulta(p_ativo_odo, self._ha(meses=2), odonto=True)
        p_nunca = self._paciente("Busca nunca atendido")
        todos = (p_inativo | p_inativo_odo | p_inativo_cancel | p_risco
                 | p_ativo | p_ativo_odo | p_nunca)
        Partner = self.env["res.partner"]

        def busca(*cond):
            return Partner.search([("id", "in", todos.ids), cond])

        self.assertEqual(busca("gz_situacao_paciente", "=", "inativo"),
                         p_inativo | p_inativo_odo | p_inativo_cancel)
        self.assertEqual(busca("gz_situacao_paciente", "=", "em_risco"),
                         p_risco)
        self.assertEqual(busca("gz_situacao_paciente", "=", "ativo"),
                         p_ativo | p_ativo_odo)
        self.assertEqual(busca("gz_situacao_paciente", "=", "nunca"),
                         p_nunca)
        self.assertEqual(
            busca("gz_situacao_paciente", "in", ["em_risco", "inativo"]),
            p_risco | p_inativo | p_inativo_odo | p_inativo_cancel)
        self.assertEqual(busca("gz_situacao_paciente", "!=", "inativo"),
                         p_risco | p_ativo | p_ativo_odo | p_nunca)
        # A busca e o cálculo dizem a mesma coisa, paciente a paciente.
        todos.invalidate_recordset()
        for paciente in todos:
            self.assertIn(paciente, busca(
                "gz_situacao_paciente", "=", paciente.gz_situacao_paciente))

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 5 — o fato gravado acompanha a consulta
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_5_finalizar_atualiza_ultima_consulta(self):
        paciente = self._paciente("Finaliza")
        antiga = self._consulta(paciente, self._ha(meses=10))
        self.assertEqual(paciente.gz_ultima_consulta_medica_em,
                         antiga.data_hora)
        self.assertEqual(paciente.gz_primeira_consulta_em, antiga.data_hora)

        medica = self._consulta(paciente, self._ha(dias=1),
                                estado="em_atendimento")
        self.assertEqual(paciente.gz_ultima_consulta_medica_em,
                         antiga.data_hora, "em atendimento ainda não conta")
        medica.action_finalizar_atendimento()
        self.assertEqual(medica.estado, "finalizada")
        self.assertEqual(paciente.gz_ultima_consulta_medica_em,
                         medica.data_hora)
        self.assertFalse(paciente.gz_ultima_consulta_odonto_em)

        odonto = self._consulta(paciente, self._ha(dias=1), odonto=True,
                                estado="em_atendimento")
        odonto.action_finalizar_atendimento()
        self.assertEqual(paciente.gz_ultima_consulta_odonto_em,
                         odonto.data_hora)
        self.assertEqual(paciente.gz_ultima_consulta_medica_em,
                         medica.data_hora)
        self.assertEqual(paciente.gz_primeira_consulta_em, antiga.data_hora)
        self.assertEqual(self._situacao(paciente), "ativo")

    def test_datas_valem_para_as_cinco_empresas(self):
        """Gravado com sudo: a consulta da filial B conta para quem só
        enxerga a A (o paciente é do grupo)."""
        paciente = self._paciente("Outra filial")
        consulta_b = self._consulta(paciente, self._ha(meses=2),
                                    empresa=self.empresa_b)
        paciente.invalidate_recordset()
        self.assertEqual(
            paciente.with_context(allowed_company_ids=self.empresa.ids)
            .gz_ultima_consulta_medica_em, consulta_b.data_hora)

    def test_compute_agrega_em_uma_consulta(self):
        """Desempenho: um `_read_group` para o lote de pacientes, nunca uma
        varredura das consultas por paciente."""
        Consulta = self.env["gz.clinica.consulta"]
        pacientes = [self._paciente("Lote %s" % n) for n in range(3)]
        original = type(Consulta)._read_group
        chamadas = []

        def contar(modelo, domain, groupby=(), aggregates=(), *args, **kw):
            if "data_hora:max" in aggregates:
                chamadas.append(groupby)
            return original(modelo, domain, groupby, aggregates, *args, **kw)

        with patch.object(type(Consulta), "_read_group", autospec=True,
                          side_effect=contar):
            Consulta.create([{
                "paciente_id": p.id,
                "profissional_id": self.profissionais[
                    self.empresa.id, False].id,
                "tipo_consulta_id": self.tipo_med.id,
                "data_hora": self._ha(meses=1) + timedelta(hours=n),
                "estado": "finalizada",
                "company_id": self.empresa.id,
            } for n, p in enumerate(pacientes)])
            self.env.flush_all()
        self.assertEqual(len(chamadas), 1, chamadas)
        for paciente in pacientes:
            self.assertTrue(paciente.gz_ultima_consulta_medica_em)

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 6 — o relatório SQL separa empresa × área
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_6_sql_separa_empresa_e_area(self):
        convenio = self.env["res.partner"].create({
            "name": "Coop (T8)", "is_company": True, "is_convenio": True})
        paciente = self._paciente("Relatório")
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": paciente.id, "convenio_id": convenio.id,
            "numero_identificacao": "T8-1", "ativo": True})
        med_a1 = self._consulta(paciente, self._ha(meses=9))
        med_a2 = self._consulta(paciente, self._ha(meses=7))
        odo_a = self._consulta(paciente, self._ha(meses=2), odonto=True)
        med_b = self._consulta(paciente, self._ha(meses=7),
                               empresa=self.empresa_b)
        self._consulta(paciente, self._ha(meses=1), estado="cancelada")
        # A filial B tolera mais: a mesma distância é "ativo" lá.
        self.empresa_b.gz_paciente_risco_meses = 8

        linhas = self.env["gz.clinica.relatorio.paciente"].search(
            [("paciente_id", "=", paciente.id)])
        por_chave = {(l.company_id, l.area): l for l in linhas}
        self.assertEqual(set(por_chave), {
            (self.empresa, "medica"), (self.empresa, "odonto"),
            (self.empresa_b, "medica")})

        a_med = por_chave[self.empresa, "medica"]
        self.assertEqual(a_med.id, min(med_a1.id, med_a2.id))
        self.assertEqual(a_med.qtd_atendimentos, 2)
        self.assertEqual(a_med.primeira_em, med_a1.data_hora)
        self.assertEqual(a_med.ultima_em, med_a2.data_hora)
        self.assertEqual(a_med.profissional_ultimo_id,
                         med_a2.profissional_id)
        self.assertEqual(a_med.situacao, "em_risco")
        self.assertEqual(
            a_med.dias_desde_ultima,
            (self._hoje_local() - med_a2._gz_data_local()).days)
        self.assertTrue(a_med.associado_ativo)
        self.assertEqual(a_med.convenio_id, convenio)

        a_odo = por_chave[self.empresa, "odonto"]
        self.assertEqual(a_odo.id, odo_a.id)
        self.assertEqual(a_odo.qtd_atendimentos, 1)
        self.assertEqual(a_odo.situacao, "ativo")
        self.assertEqual(a_odo.profissional_ultimo_id, odo_a.profissional_id)

        b_med = por_chave[self.empresa_b, "medica"]
        self.assertEqual(b_med.id, med_b.id)
        self.assertEqual(b_med.situacao, "ativo", "janela da filial B")

    def test_sql_inativo_e_particular(self):
        paciente = self._paciente("Relatório particular")
        self._consulta(paciente, self._ha(meses=4), odonto=True)
        self._consulta(paciente, self._ha(meses=13))
        linhas = self.env["gz.clinica.relatorio.paciente"].search(
            [("paciente_id", "=", paciente.id)])
        self.assertEqual(
            {l.area: l.situacao for l in linhas},
            {"medica": "inativo", "odonto": "em_risco"})
        self.assertFalse(any(linhas.mapped("associado_ativo")))
        self.assertFalse(linhas.convenio_id)
        grupos = dict(self.env["gz.clinica.relatorio.paciente"]._read_group(
            [("paciente_id", "=", paciente.id)], ["situacao"], ["__count"]))
        self.assertEqual(grupos, {"inativo": 1, "em_risco": 1})

    def test_relatorio_respeita_a_empresa_do_usuario(self):
        """Regra global de empresa: com só a filial A marcada, a linha da
        B some; marcando as duas, aparecem as duas."""
        grupos = [self.env.ref(x).id for x in (
            "base.group_user", "gz_clinica.group_recepcao")]
        recepcao = self.env["res.users"].create({
            "name": "Recepção (T8)", "login": "recepcao_t8",
            "group_ids": [(6, 0, grupos)],
            "company_id": self.empresa.id,
            "company_ids": [(6, 0, (self.empresa | self.empresa_b).ids)],
        })
        paciente = self._paciente("Relatório multiempresa")
        self._consulta(paciente, self._ha(meses=1))
        self._consulta(paciente, self._ha(meses=1), empresa=self.empresa_b)
        Rel = self.env["gz.clinica.relatorio.paciente"].with_user(recepcao)
        dominio = [("paciente_id", "=", paciente.id)]
        so_a = Rel.with_context(
            allowed_company_ids=self.empresa.ids).search(dominio)
        self.assertEqual(so_a.company_id, self.empresa)
        as_duas = Rel.with_context(
            allowed_company_ids=(self.empresa | self.empresa_b).ids
        ).search(dominio)
        self.assertEqual(as_duas.company_id, self.empresa | self.empresa_b)

    # ══════════════════════════════════════════════════════════════════
    # Telas: faixa-resumo (D19), relatório REL-08 e configuração
    # ══════════════════════════════════════════════════════════════════
    def test_proxima_consulta(self):
        paciente = self._paciente("Próxima")
        self._consulta(paciente, self._ha(meses=1))
        self._consulta(paciente, self._ha(dias=-3), estado="cancelada")
        proxima = self._consulta(paciente, self._ha(dias=-10),
                                 estado="agendada")
        self._consulta(paciente, self._ha(dias=-20), estado="agendada")
        paciente.invalidate_recordset()
        self.assertEqual(paciente.gz_proxima_consulta_em, proxima.data_hora)
        outro = self._paciente("Sem próxima")
        self.assertFalse(outro.gz_proxima_consulta_em)

    def test_faixa_resumo_no_formulario_sem_gravar(self):
        Partner = self.env["res.partner"]
        for nome in ("gz_situacao_paciente", "gz_situacao_medica",
                     "gz_situacao_odonto", "gz_proxima_consulta_em"):
            self.assertFalse(Partner._fields[nome].store, nome)
        for nome in ("gz_primeira_consulta_em",
                     "gz_ultima_consulta_medica_em",
                     "gz_ultima_consulta_odonto_em"):
            campo = Partner._fields[nome]
            self.assertTrue(campo.store and campo.compute and
                            campo.compute_sudo, nome)
        gestor = self.env["res.users"].create({
            "name": "Gestor (T8)", "login": "gestor_t8",
            "group_ids": [(6, 0, [self.env.ref(x).id for x in (
                "base.group_user", "gz_clinica.group_gestor")])]})
        arch = Partner.with_user(gestor).get_view(view_type="form")["arch"]
        self.assertIn('name="gz_faixa_paciente"', arch)
        for campo in ("gz_situacao_medica", "gz_situacao_odonto",
                      "tem_convenio_ativo", "gz_ultima_consulta_medica_em",
                      "gz_ultima_consulta_odonto_em",
                      "gz_proxima_consulta_em"):
            self.assertIn('name="%s"' % campo, arch)
        faixa = etree.fromstring(arch).xpath(
            "//div[@name='gz_faixa_paciente']")
        self.assertEqual(len(faixa), 1)
        self.assertFalse(faixa[0].xpath("ancestor::page"),
                         "D19: faixa-resumo, sem aba nova")

    def test_relatorio_rel08_menu_e_telas(self):
        acao = self.env.ref("gz_clinica.action_rel_pacientes")
        self.assertEqual(acao.res_model, "gz.clinica.relatorio.paciente")
        self.assertEqual(acao.view_mode, "pivot,graph,list")
        self.assertEqual(acao.path, "clinica-situacao-pacientes")
        self.assertIn("search_default_f_em_risco", acao.context)
        menu = self.env.ref("gz_clinica.menu_rel_pacientes")
        self.assertEqual(menu.parent_id,
                         self.env.ref("gz_clinica.menu_rel_sec_atendimento"))
        self.assertEqual(menu.group_ids, self.env.ref(
            "gz_clinica.group_gestor") | self.env.ref("base.group_system"))
        Rel = self.env["gz.clinica.relatorio.paciente"]
        pivot = Rel.get_view(view_type="pivot")["arch"]
        self.assertNotIn('name="id"', pivot)
        self.assertIn('display_quantity="1"', pivot)
        busca = Rel.get_view(view_type="search")["arch"]
        for filtro in ("f_ativos", "f_em_risco", "f_inativos",
                       "f_associado", "f_particular"):
            self.assertIn('name="%s"' % filtro, busca)

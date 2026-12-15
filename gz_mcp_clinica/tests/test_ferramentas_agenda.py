# -*- coding: utf-8 -*-
"""Ferramentas MCP da operação da clínica (26/09/2026)."""
import ast
import json
import os
import re
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta

import pytz

from odoo.exceptions import UserError
from odoo.modules.module import get_module_path
from odoo.tests import TransactionCase, tagged

CLINICOS = ("queixa", "soap", "subjetivo", "objetivo", "avaliacao", "plano",
            "cid", "evolucao", "alerta", "prescricao")
FUSO_A = "America/Sao_Paulo"
FUSO_B = "America/Manaus"       # UTC-4: uma hora atrás de São Paulo


def _utc(dia, hora, fuso):
    """(dia, hora local inteira, fuso) → datetime UTC ingênuo."""
    local = pytz.timezone(fuso).localize(datetime.combine(dia, time(hora)))
    return local.astimezone(pytz.UTC).replace(tzinfo=None)


@tagged("post_install", "-at_install", "gz_mcp_clinica_agenda")
class TestFerramentasAgenda(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.partner_id.tz = "America/Sao_Paulo"
        cls.env.user.tz = "America/Sao_Paulo"
        cls.Tool = cls.env["ai.tool"]
        cls.prof = cls.env["hr.employee"].create({
            "name": "Dra. Agenda MCP", "is_profissional_saude": True,
            "company_id": cls.env.company.id})
        # Próxima segunda-feira, daqui a pelo menos 7 dias.
        hoje = date.today()
        cls.dia = hoje + timedelta(days=7 + (7 - hoje.weekday()) % 7)
        cls.env["gz.clinica.profissional.disponibilidade"].create({
            "profissional_id": cls.prof.id, "dia_semana": "0",
            "hora_inicio": 8.0, "hora_fim": 10.0})
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Agenda MCP", "is_paciente": True})
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].search([], limit=1)

    def _livres(self):
        r = self.Tool._gz_agenda_horarios_livres(
            {"data": self.dia.isoformat(), "profissional_id": self.prof.id})
        return r["profissionais"][0]["horarios"]

    def _agendar(self, hora):
        return self.Tool._gz_agenda_agendar({
            "paciente_id": self.paciente.id, "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": "%s %s" % (self.dia.isoformat(), hora)})

    def test_ferramentas_registradas_e_consentimento(self):
        for nome, consentimento in (
                ("agenda_horarios_livres", False), ("agenda_consultar", False),
                ("fila_situacao", False), ("clinica_indicadores", False),
                ("convenio_situacao_paciente", False),
                ("agenda_agendar", True), ("agenda_remarcar", True),
                ("agenda_cancelar", True)):
            tool = self.Tool.search([("name", "=", nome)])
            self.assertEqual(len(tool), 1, nome)
            self.assertEqual(tool.requires_user_consent, consentimento, nome)

    def test_horarios_livres_no_fuso_da_clinica(self):
        horarios = self._livres()
        self.assertEqual(horarios[0], "%s 08:00" % self.dia.isoformat())
        self.assertEqual(len(horarios), 4)          # 08:00 a 09:30

    def test_agendar_ocupa_o_horario_e_resumo_sem_prontuario(self):
        r = self._agendar("08:30")
        self.assertTrue(r["sucesso"])
        self.assertTrue(r["consulta"]["data_hora"].endswith("08:30"))
        self.assertNotIn("%s 08:30" % self.dia.isoformat(), self._livres())
        for chave in r["consulta"]:
            self.assertFalse(any(p in chave for p in CLINICOS), chave)

    def test_remarcar_e_cancelar_pelos_assistentes(self):
        cid = self._agendar("08:00")["consulta"]["consulta_id"]
        r = self.Tool._gz_agenda_remarcar({
            "consulta_id": cid, "nova_data_hora": "%s 09:00" % self.dia.isoformat(),
            "motivo": "Paciente pediu outro horário"})
        self.assertTrue(r["consulta"]["data_hora"].endswith("09:00"))
        with self.assertRaises(UserError):
            self.Tool._gz_agenda_remarcar({
                "consulta_id": cid, "nova_data_hora": "%s 09:30" % self.dia.isoformat(),
                "motivo": ""})
        with self.assertRaises(UserError):
            self.Tool._gz_agenda_cancelar({"consulta_id": cid, "motivo": "qualquer"})
        r = self.Tool._gz_agenda_cancelar(
            {"consulta_id": cid, "motivo": "paciente_desmarcou"})
        self.assertEqual(self.env["gz.clinica.consulta"].browse(cid).estado,
                         "cancelada")

    def test_consultar_e_indicadores(self):
        self._agendar("09:00")
        r = self.Tool._gz_agenda_consultar(
            {"data_inicio": self.dia.isoformat(), "profissional_id": self.prof.id})
        self.assertEqual(r["total"], 1)
        ind = self.Tool._gz_clinica_indicadores(
            {"data_inicio": self.dia.isoformat(), "data_fim": self.dia.isoformat()})
        self.assertGreaterEqual(ind["agendamentos"], 1)
        self.assertIn("taxa_de_faltas", ind)

    def test_data_em_formato_errado_explica(self):
        with self.assertRaises(UserError):
            self.Tool._gz_agenda_agendar({
                "paciente_id": self.paciente.id, "profissional_id": self.prof.id,
                "tipo_consulta_id": self.tipo.id, "data_hora": "amanhã cedo"})

    def test_fila_e_convenio_sem_dado_clinico(self):
        fila = self.Tool._gz_fila_situacao({})
        for item in fila["fila"]:
            self.assertNotIn("alerta", " ".join(item))
        conv = self.Tool._gz_convenio_situacao_paciente(
            {"paciente_id": self.paciente.id})
        self.assertEqual(conv["paciente"], self.paciente.name)

    def test_novos_modelos_de_configuracao_semeados(self):
        self.env["ai.tool.access"]._gz_semear_clinica()
        Acesso = self.env["ai.tool.access"]
        self.assertTrue(Acesso.is_allowed("gz.clinica.exame.subcategoria", "create"))
        self.assertTrue(Acesso.is_allowed("gz.clinica.reajuste", "read"))
        self.assertFalse(Acesso.is_allowed("gz.clinica.reajuste", "update"))


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t1a")
class TestFerramentasAgendaMotorUnico(TransactionCase):
    """O MCP oferece a MESMA grade da recepção e do portal (T1a, 12/10/2026).

    A ferramenta chama `hr.employee.gz_horarios_livres`, que passou a ser
    adaptador do motor único: feriado, sala e limpeza valem também aqui —
    antes, o assistente oferecia horário com a clínica fechada.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.partner_id.tz = "America/Sao_Paulo"
        cls.env.company.gz_validar_agenda_profissional = False
        cls.Tool = cls.env["ai.tool"]
        cls.sala = cls.env["gz.clinica.consultorio"].create({
            "name": "Sala MCP T1a", "duracao_limpeza_minutos": 15,
            "company_id": cls.env.company.id})
        cls.prof = cls.env["hr.employee"].create({
            "name": "Dr. Motor Único MCP", "is_profissional_saude": True,
            "company_id": cls.env.company.id})
        hoje = date.today()
        cls.dia = hoje + timedelta(days=7 + (7 - hoje.weekday()) % 7)
        cls.env["gz.clinica.profissional.disponibilidade"].create({
            "profissional_id": cls.prof.id, "dia_semana": "0",
            "hora_inicio": 8.0, "hora_fim": 10.0,
            "consultorio_id": cls.sala.id})
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Motor MCP", "is_paciente": True})
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].create(
            {"name": "Serviço MCP T1a", "duracao_padrao": 30})

    def _livres(self):
        r = self.Tool._gz_agenda_horarios_livres(
            {"data": self.dia.isoformat(), "profissional_id": self.prof.id})
        return r["profissionais"][0]

    def test_feriado_nao_oferece_horario_e_explica(self):
        self.env["gz.clinica.fechamento"].create({
            "name": "Feriado MCP T1a", "data_inicio": self.dia,
            "company_id": self.env.company.id})
        prof = self._livres()
        self.assertEqual(prof["horarios"], [])
        self.assertIn("Feriado MCP T1a", prof["motivo"])

    def test_limpeza_da_sala_vale_no_assistente(self):
        self.Tool._gz_agenda_agendar({
            "paciente_id": self.paciente.id, "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id, "consultorio_id": self.sala.id,
            "data_hora": "%s 08:00" % self.dia.isoformat()})
        horarios = self._livres()["horarios"]
        self.assertNotIn("%s 08:30" % self.dia.isoformat(), horarios)
        self.assertIn("%s 09:00" % self.dia.isoformat(), horarios)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_a4")
class TestFerramentasAgendaEntradaA4(TransactionCase):
    """O assistente (MCP) como porta de entrada da agenda (A4, 12/10/2026).

    As ferramentas são adaptadores finos sobre as portas únicas do modelo:
    criação com o canal "assistente", `gz_cancelar` com os motivos da
    seleção do campo, `gz_remarcar` devolvendo a consulta agendada (a NOVA
    quando a origem é falta ou cancelada, D15) e o fuso da empresa do
    PROFISSIONAL — não o da empresa ativa da chamada, nem o do usuário.

    Fixture: empresa A (São Paulo, a ativa da chamada) e B (Manaus), um
    profissional em cada uma, e a chamada enxergando as duas.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.tz = FUSO_A
        cls.env = cls.env(context=dict(cls.env.context, tz=FUSO_A))
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.empresa_a = cls.env.company
        cls.empresa_b = cls.env["res.company"].create(
            {"name": "Filial Manaus (A4)"})
        cls.empresa_a.partner_id.tz = FUSO_A
        cls.empresa_b.partner_id.tz = FUSO_B
        for empresa in cls.empresa_a | cls.empresa_b:
            # A grade semanal só entra no teste do encaixe, que a liga.
            empresa.gz_validar_agenda_profissional = False
        cls.env.user.company_ids |= cls.empresa_b
        # Como o núcleo do gz_mcp entrega a chamada: empresa ativa A, e as
        # duas permitidas.
        cls.Tool = cls.env["ai.tool"].with_company(cls.empresa_a).with_context(
            allowed_company_ids=[cls.empresa_a.id, cls.empresa_b.id])
        cls.servico_60 = cls.env["gz.clinica.tipo.consulta"].create({
            "name": "Avaliação longa (A4)", "tipo": "medica",
            "duracao_padrao": 60})
        cls.servico_30 = cls.env["gz.clinica.tipo.consulta"].create({
            "name": "Consulta curta (A4)", "tipo": "medica",
            "duracao_padrao": 30})
        cls.prof_a = cls.env["hr.employee"].create({
            "name": "Dra. Assistente A (A4)", "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": cls.empresa_a.id,
            "gz_tipo_consulta_padrao_id": cls.servico_60.id})
        cls.prof_b = cls.env["hr.employee"].with_company(cls.empresa_b).create({
            "name": "Dr. Assistente B (A4)", "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": cls.empresa_b.id,
            "gz_tipo_consulta_padrao_id": cls.servico_30.id})
        for prof in cls.prof_a | cls.prof_b:
            cls.env["gz.clinica.profissional.disponibilidade"].create({
                "profissional_id": prof.id, "dia_semana": "0",
                "hora_inicio": 8.0, "hora_fim": 12.0})
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Assistente (A4)", "is_paciente": True})
        hoje = datetime.now(pytz.timezone(FUSO_A)).date()
        cls.segunda = hoje + timedelta(days=7 + (7 - hoje.weekday()) % 7)

    # ── Auxiliares ─────────────────────────────────────────────────────
    def _quando(self, hora):
        return "%s %02d:00" % (self.segunda.isoformat(), hora)

    def _agendar(self, prof, hora, **extra):
        """Agenda pelo assistente. Manda o serviço do profissional (como a
        v83 exigia), para cada teste falhar pelo motivo dele; `None` em
        `extra` tira a chave."""
        params = dict({"paciente_id": self.paciente.id,
                       "profissional_id": prof.id,
                       "tipo_consulta_id": prof.gz_tipo_consulta_padrao_id.id,
                       "data_hora": self._quando(hora)}, **extra)
        params = {k: v for k, v in params.items() if v is not None}
        resposta = self.Tool._gz_agenda_agendar(params)
        return resposta, self.Consulta.browse(
            resposta["consulta"]["consulta_id"])

    @contextmanager
    def _recusa(self, padrao):
        """Recusa conferindo a MENSAGEM. `assertRaises` e não
        `assertRaisesRegex`: no Odoo 19 só o primeiro abre savepoint."""
        with self.assertRaises(UserError) as ctx:
            yield ctx
        self.assertRegex(str(ctx.exception), padrao)

    def _schema(self, nome):
        tool = self.env["ai.tool"].search([("name", "=", nome)])
        self.assertEqual(len(tool), 1, nome)
        return json.loads(tool.input_schema)["properties"]

    # ── Vermelho 1: cancelar pela porta única, com canal "assistente" ──
    def test_cancelar_grava_motivo_quem_e_canal_assistente(self):
        _r, consulta = self._agendar(self.prof_a, 8)
        r = self.Tool._gz_agenda_cancelar({
            "consulta_id": consulta.id, "motivo": "profissional_ausente",
            "observacao": "Dra. em congresso"})
        self.assertTrue(r["sucesso"])
        self.assertEqual(consulta.estado, "cancelada")
        self.assertEqual(consulta.gz_cancelamento_motivo, "profissional_ausente")
        self.assertEqual(consulta.gz_cancelamento_quem, "profissional")
        self.assertEqual(consulta.gz_cancelamento_canal, "assistente")
        self.assertEqual(consulta.gz_cancelamento_obs, "Dra. em congresso")
        self.assertEqual(r["cancelamento"]["motivo"], "Profissional indisponível")
        # Código antigo continua valendo — e também chega como assistente.
        _r, outra = self._agendar(self.prof_a, 10)
        self.Tool._gz_agenda_cancelar(
            {"consulta_id": outra.id, "motivo": "paciente_desmarcou"})
        self.assertEqual(outra.gz_cancelamento_canal, "assistente")
        self.assertEqual(outra.gz_cancelamento_quem, "paciente")

    def test_cancelar_motivo_desconhecido_lista_os_da_selecao(self):
        _r, consulta = self._agendar(self.prof_a, 8)
        with self._recusa("paciente_resolveu"):
            self.Tool._gz_agenda_cancelar(
                {"consulta_id": consulta.id, "motivo": "qualquer"})
        self.assertEqual(consulta.estado, "agendada")

    def test_cancelar_outro_aceita_quem_pediu(self):
        _r, consulta = self._agendar(self.prof_a, 9)
        self.Tool._gz_agenda_cancelar({
            "consulta_id": consulta.id, "motivo": "outro", "quem": "paciente",
            "observacao": "Mudou de cidade"})
        self.assertEqual(consulta.gz_cancelamento_quem, "paciente")

    # ── Vermelho 2: schema com os valores das seleções ────────────────
    def test_schema_declara_os_valores_das_selecoes(self):
        campos = self.Consulta._fields
        agendar = self._schema("agenda_agendar")
        self.assertEqual(agendar["tipo_visita"].get("enum"),
                         campos["tipo_visita"].get_values(self.env))
        self.assertIn("teleatendimento", agendar["tipo_visita"]["enum"])
        cancelar = self._schema("agenda_cancelar")
        self.assertEqual(cancelar["motivo"].get("enum"),
                         campos["gz_cancelamento_motivo"].get_values(self.env))
        self.assertEqual(cancelar["quem"].get("enum"),
                         campos["gz_cancelamento_quem"].get_values(self.env))
        # O schema promete: o teleatendimento agenda (e sem sala).
        _r, tele = self._agendar(self.prof_a, 11, tipo_visita="teleatendimento")
        self.assertEqual(tele.tipo_visita, "teleatendimento")
        self.assertFalse(tele.consultorio_id)

    def test_tipo_de_agendamento_desconhecido_explica(self):
        with self._recusa("teleatendimento"):
            self._agendar(self.prof_a, 8, tipo_visita="domiciliar")

    # ── Vermelho 3: o gz_mcp_clinica não depende do módulo de termos ──
    def test_gz_mcp_clinica_instala_sem_gz_contratos_clinica(self):
        raiz = get_module_path("gz_mcp_clinica")
        with open(os.path.join(raiz, "__manifest__.py"), encoding="utf-8") as fh:
            manifesto = ast.literal_eval(fh.read())
        self.assertNotIn("gz_contratos_clinica", manifesto["depends"])
        # Nem por baixo: import Python ou referência XML ao módulo.
        padrao = re.compile(r"odoo\.addons\.gz_contratos_clinica\b"
                            r"|ref=[\"']gz_contratos_clinica\.")
        achados = []
        for pasta, _dirs, arquivos in os.walk(raiz):
            if "migrations" in pasta or "__pycache__" in pasta:
                continue
            for nome in arquivos:
                if nome.endswith((".py", ".xml")):
                    caminho = os.path.join(pasta, nome)
                    with open(caminho, encoding="utf-8") as fh:
                        if padrao.search(fh.read()):
                            achados.append(os.path.relpath(caminho, raiz))
        self.assertFalse(achados, achados)

    # ── Fuso e empresa do PROFISSIONAL ────────────────────────────────
    def test_fuso_e_empresa_do_profissional(self):
        """Chamada na empresa A (São Paulo), profissional da B (Manaus):
        8h é 8h em Manaus (12h UTC), e a consulta é da filial B."""
        livres = self.Tool._gz_agenda_horarios_livres(
            {"data": self.segunda.isoformat(), "profissional_id": self.prof_b.id})
        self.assertEqual(livres["profissionais"][0]["horarios"][0],
                         self._quando(8))
        r, consulta = self._agendar(self.prof_b, 8)
        self.assertEqual(consulta.company_id, self.empresa_b)
        self.assertEqual(consulta.data_hora, _utc(self.segunda, 8, FUSO_B))
        self.assertTrue(r["consulta"]["data_hora"].endswith("08:00"))
        r = self.Tool._gz_agenda_remarcar({
            "consulta_id": consulta.id, "nova_data_hora": self._quando(10),
            "motivo": "Paciente pediu mais tarde"})
        self.assertEqual(consulta.data_hora, _utc(self.segunda, 10, FUSO_B))
        self.assertTrue(r["antes"].endswith("08:00"))
        self.assertTrue(r["consulta"]["data_hora"].endswith("10:00"))
        lista = self.Tool._gz_agenda_consultar({
            "data_inicio": self.segunda.isoformat(),
            "profissional_id": self.prof_b.id})
        self.assertEqual([c["consulta_id"] for c in lista["consultas"]],
                         [consulta.id])

    # ── Canal "assistente" e duração do serviço ───────────────────────
    def test_agendar_canal_assistente_e_servico_do_profissional(self):
        """Sem serviço nem duração: vale o serviço padrão do profissional
        (60 min) — na grade e na consulta, que não podem divergir."""
        livres = self.Tool._gz_agenda_horarios_livres(
            {"data": self.segunda.isoformat(), "profissional_id": self.prof_a.id})
        self.assertEqual(livres["duracao_minutos"], 60)
        self.assertEqual(livres["profissionais"][0]["horarios"][-1],
                         "%s 11:00" % self.segunda.isoformat())
        r, consulta = self._agendar(self.prof_a, 8, tipo_consulta_id=None)
        self.assertEqual(consulta.gz_canal, "assistente")
        self.assertEqual(consulta.tipo_consulta_id, self.servico_60)
        self.assertEqual(consulta.duracao_minutos, 60)
        self.assertEqual(r["consulta"]["duracao_minutos"], 60)
        self.assertEqual(r["consulta"]["canal"], "Assistente (MCP)")
        # Serviço informado manda; duração informada manda sobre ele.
        _r, curta = self._agendar(self.prof_a, 10,
                                  tipo_consulta_id=self.servico_30.id)
        self.assertEqual(curta.duracao_minutos, 30)
        _r, longa = self._agendar(self.prof_a, 11,
                                  tipo_consulta_id=self.servico_30.id,
                                  duracao_minutos=45)
        self.assertEqual(longa.duracao_minutos, 45)

    # ── Remarcar devolve a consulta agendada ──────────────────────────
    def test_remarcar_cancelada_devolve_a_consulta_nova(self):
        _r, original = self._agendar(self.prof_a, 8)
        self.Tool._gz_agenda_cancelar(
            {"consulta_id": original.id, "motivo": "paciente_desmarcou"})
        r = self.Tool._gz_agenda_remarcar({
            "consulta_id": original.id, "nova_data_hora": self._quando(10),
            "motivo": "Paciente ligou pedindo nova data"})
        nova = self.Consulta.browse(r["consulta"]["consulta_id"])
        self.assertNotEqual(nova, original)
        self.assertEqual(nova.gz_remarcada_de_id, original)
        self.assertEqual(r["consulta"]["remarcada_de_id"], original.id)
        self.assertEqual(nova.estado, "agendada")
        self.assertEqual(nova.gz_canal, "assistente")
        self.assertEqual(nova.data_hora, _utc(self.segunda, 10, FUSO_A))
        self.assertTrue(r["antes"].endswith("08:00"))
        self.assertEqual(original.estado, "cancelada")   # continua contando

    def test_remarcar_falta_com_encaixe_nao_reescreve_a_original(self):
        """O encaixe é da consulta NOVA: a falta fica como foi marcada."""
        self.empresa_a.gz_validar_agenda_profissional = True
        _r, original = self._agendar(self.prof_a, 8)
        original.estado = "falta"
        r = self.Tool._gz_agenda_remarcar({
            "consulta_id": original.id, "nova_data_hora": self._quando(14),
            "motivo": "Só pode à tarde",
            "encaixe_motivo": "Paciente trabalha de manhã"})
        nova = self.Consulta.browse(r["consulta"]["consulta_id"])
        self.assertNotEqual(nova, original)
        self.assertTrue(nova.is_encaixe)
        self.assertEqual(nova.tipo_visita, "encaixe")
        self.assertEqual(nova.encaixe_motivo, "Paciente trabalha de manhã")
        self.assertEqual(original.tipo_visita, "consulta")
        self.assertFalse(original.is_encaixe)
        self.assertFalse(original.encaixe_motivo)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_f1")
class TestIndicadoresMcpIgualPainelF1(TransactionCase):
    """`clinica_indicadores` é adaptador de `gz_calcular` (F1, 13/10/2026).

    O MCP calculava a taxa de faltas sobre TODAS as consultas do período
    (canceladas e futuras no denominador) e chamava de "novos" o cadastro
    criado no período; o painel usa faltas ÷ (finalizadas + faltas) e
    "novo" = primeira consulta finalizada na rede. Mesma pergunta, dois
    números. Agora os dois saem de `gz.clinica.indicadores.gz_calcular`.

    Vermelho: `test_mcp_da_o_mesmo_numero_do_painel` (falha na onda 2:
    20,0% × 33,3% e o cadastro de todo paciente criado no período).

    Fixture (filiais A e B criadas aqui, no fuso de São Paulo; período =
    hoje − 20 a hoje + 20, local), na filial A:

    * Dra. A (usuária médica): 3 finalizadas (novo, antigo, antigo),
      1 falta, 2 canceladas e 2 agendadas no futuro;
    * Dr. A2 (sem usuário): 1 finalizada (novo 2) e 1 falta; e a primeira
      consulta do "antigo", 60 dias atrás (fora do período);
    * → 4 realizadas, 2 faltas, 10 agendamentos: faltas 2 ÷ 6 = 33,3%;
      novos = 2.

    Na filial B (Dr. B): 1 finalizada (novo B), 2 faltas e 1 cancelada →
    66,7%, 1 novo.
    """

    CHAVES_ANTIGAS = {"periodo", "filial", "agendamentos", "por_situacao",
                      "realizadas", "taxa_de_faltas", "por_profissional",
                      "pacientes_novos"}
    CODIGOS = ["atendimentos", "faltas_pct", "pacientes_novos"]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.tz = FUSO_A
        cls.Ind = cls.env["gz.clinica.indicadores"]
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.empresa_a = cls.env["res.company"].create({"name": "Filial A (F1)"})
        cls.empresa_b = cls.env["res.company"].create({"name": "Filial B (F1)"})
        empresas = cls.empresa_a | cls.empresa_b
        for empresa in empresas:
            empresa.partner_id.tz = FUSO_A
            # O assunto é medir, não a grade semanal do profissional.
            empresa.gz_validar_agenda_profissional = False
        cls.env.user.company_ids |= empresas
        # Serviço SEM procedimento: a finalização não lança linha sozinha.
        cls.servico = cls.env["gz.clinica.tipo.consulta"].create(
            {"name": "Consulta (F1)", "tipo": "medica"})
        cls.gestor = cls._usuario("f1_gestor", "group_gestor", empresas)
        cls.medico = cls._usuario("f1_medico", "group_medico", cls.empresa_a)
        cls.prof_a = cls._profissional("Dra. A (F1)", cls.empresa_a, cls.medico)
        cls.prof_a2 = cls._profissional("Dr. A2 (F1)", cls.empresa_a)
        cls.prof_b = cls._profissional("Dr. B (F1)", cls.empresa_b)
        Paciente = cls.env["res.partner"]
        cls.novo, cls.novo2, cls.antigo, cls.so_falta, cls.novo_b = (
            Paciente.create({"name": "Paciente %s (F1)" % nome,
                             "is_paciente": True})
            for nome in ("novo", "novo 2", "antigo", "só falta", "novo B"))

        cls.hoje = cls.empresa_a._gz_hoje()
        cls.inicio = cls.hoje - timedelta(days=20)
        cls.fim = cls.hoje + timedelta(days=20)
        h = cls.hoje
        # Filial A — Dra. A
        cls._consulta(cls.prof_a, h - timedelta(days=10), 9, paciente=cls.novo)
        cls._consulta(cls.prof_a, h - timedelta(days=9), 9, paciente=cls.antigo)
        cls._consulta(cls.prof_a, h - timedelta(days=8), 9, paciente=cls.antigo)
        cls._consulta(cls.prof_a, h - timedelta(days=5), 9, "falta",
                      paciente=cls.so_falta)
        for dias in (4, 3):
            cls._consulta(cls.prof_a, h - timedelta(days=dias), 10,
                          "cancelada", paciente=cls.antigo)
        for dias in (5, 6):
            cls._consulta(cls.prof_a, h + timedelta(days=dias), 10,
                          "agendada", paciente=cls.so_falta)
        # Filial A — Dr. A2 (e a primeira do "antigo", fora do período)
        cls._consulta(cls.prof_a2, h - timedelta(days=60), 9,
                      paciente=cls.antigo)
        cls._consulta(cls.prof_a2, h - timedelta(days=7), 11, paciente=cls.novo2)
        cls._consulta(cls.prof_a2, h - timedelta(days=6), 11, "falta",
                      paciente=cls.antigo)
        # Filial B
        cls._consulta(cls.prof_b, h - timedelta(days=10), 9, paciente=cls.novo_b)
        cls._consulta(cls.prof_b, h - timedelta(days=9), 9, "falta",
                      paciente=cls.novo_b)
        cls._consulta(cls.prof_b, h - timedelta(days=8), 9, "falta",
                      paciente=cls.so_falta)
        cls._consulta(cls.prof_b, h - timedelta(days=2), 9, "cancelada",
                      paciente=cls.so_falta)

    # ── Auxiliares ─────────────────────────────────────────────────────
    @classmethod
    def _usuario(cls, login, grupo, empresas):
        return cls.env["res.users"].create({
            "name": "F1 %s" % login, "login": login, "tz": FUSO_A,
            "company_id": empresas[:1].id,
            "company_ids": [(6, 0, empresas.ids)],
            "group_ids": [(6, 0, [cls.env.ref("base.group_user").id,
                                  cls.env.ref("gz_clinica.%s" % grupo).id])],
        })

    @classmethod
    def _profissional(cls, nome, empresa, usuario=None):
        return cls.env["hr.employee"].with_company(empresa).create({
            "name": nome, "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": empresa.id,
            "user_id": usuario.id if usuario else False})

    @classmethod
    def _consulta(cls, prof, dia, hora, estado="finalizada", paciente=None):
        vals = {"paciente_id": paciente.id, "profissional_id": prof.id,
                "tipo_consulta_id": cls.servico.id,
                "data_hora": _utc(dia, hora, FUSO_A), "duracao_minutos": 30,
                "company_id": prof.company_id.id, "estado": estado}
        if estado == "cancelada":
            vals.update(gz_cancelamento_motivo="paciente_desmarcou",
                        gz_cancelamento_quem="paciente")
        # `gz_recompute_interno`: consulta no passado é fixture, não
        # agendamento (a trava de passado vale para a recepção).
        return cls.Consulta.sudo().with_company(prof.company_id).with_context(
            gz_recompute_interno=True).create(vals)

    def _mcp(self, usuario, empresa, inicio=None, fim=None):
        """A ferramenta como o núcleo do gz_mcp a entrega: usuário do token,
        UMA empresa ativa e só ela permitida."""
        return self.env["ai.tool"].with_user(usuario).with_company(
            empresa).with_context(allowed_company_ids=empresa.ids
                                  )._gz_clinica_indicadores({
                "data_inicio": (inicio or self.inicio).isoformat(),
                "data_fim": (fim or self.fim).isoformat()})

    def _painel(self, usuario, empresa, inicio=None, fim=None):
        """`gz_calcular` no mesmo ambiente (usuário e empresa)."""
        return self.Ind.with_user(usuario).with_company(empresa).with_context(
            allowed_company_ids=empresa.ids).gz_calcular(
            self.CODIGOS, inicio or self.inicio, fim or self.fim,
            empresa.ids)

    @staticmethod
    def _numeros_mcp(resposta):
        return {"atendimentos": resposta["realizadas"],
                "faltas_pct": resposta["taxa_de_faltas"],
                "pacientes_novos": resposta["pacientes_novos"]}

    @staticmethod
    def _valores(calculo):
        return {codigo: r["valor"] for codigo, r in calculo.items()}

    # ── Vermelho: o mesmo número do painel, na mesma fixture ──────────
    def test_mcp_da_o_mesmo_numero_do_painel(self):
        painel = self._painel(self.gestor, self.empresa_a)
        # A fonte única dá o número certo (que o MCP antigo não dava:
        # 2 ÷ 10 = 20,0% e todo paciente cadastrado no período)...
        self.assertEqual(self._valores(painel), {
            "atendimentos": 4, "faltas_pct": 33.3, "pacientes_novos": 2})
        self.assertEqual(painel["faltas_pct"]["numerador"], 2)
        self.assertEqual(painel["faltas_pct"]["denominador"], 6)
        # ... e o MCP repete os três.
        mcp = self._mcp(self.gestor, self.empresa_a)
        self.assertEqual(self._numeros_mcp(mcp), self._valores(painel))
        # A distribuição por situação é do MESMO período e da mesma filial.
        self.assertEqual(mcp["agendamentos"], 10)
        self.assertEqual(mcp["filial"], self.empresa_a.name)
        rotulos = dict(self.Consulta._fields["estado"]._description_selection(
            self.env))
        self.assertEqual(mcp["por_situacao"], {
            rotulos["finalizada"]: 4, rotulos["falta"]: 2,
            rotulos["cancelada"]: 2, rotulos["agendada"]: 2})
        self.assertEqual(mcp["por_profissional"][self.prof_a2.name], {
            rotulos["finalizada"]: 1, rotulos["falta"]: 1})
        # Numerador e denominador vão junto, para o assistente explicar.
        self.assertEqual(mcp["indicadores"], painel)

    def test_mcp_e_painel_na_outra_filial(self):
        """A filial da chamada manda: B tem os números dela, não os de A."""
        painel = self._painel(self.gestor, self.empresa_b)
        self.assertEqual(self._valores(painel), {
            "atendimentos": 1, "faltas_pct": 66.7, "pacientes_novos": 1})
        mcp = self._mcp(self.gestor, self.empresa_b)
        self.assertEqual(self._numeros_mcp(mcp), self._valores(painel))
        self.assertEqual(mcp["agendamentos"], 4)
        self.assertEqual(mcp["filial"], self.empresa_b.name)
        self.assertNotIn(self.prof_a.name, mcp["por_profissional"])

    def test_pela_porta_do_mcp_com_company_id(self):
        """Pelo despacho real do gz_mcp (`_execute_builtin`): usuário do
        token em `mcp_user_id` e `company_id` no parâmetro."""
        ferramenta = self.env["ai.tool"].search(
            [("name", "=", "clinica_indicadores")]).with_context(
            mcp_user_id=self.gestor.id)
        params = {"data_inicio": self.inicio.isoformat(),
                  "data_fim": self.fim.isoformat()}
        for empresa, pedido in ((self.empresa_a, {}),
                                (self.empresa_b,
                                 {"company_id": self.empresa_b.id})):
            mcp = ferramenta._execute_builtin(dict(params, **pedido))
            self.assertEqual(mcp["filial"], empresa.name)
            self.assertEqual(self._numeros_mcp(mcp), self._valores(
                self._painel(self.gestor, empresa)))

    def test_sem_privilegio_medico_ve_so_o_dele(self):
        """O MCP roda como o usuário do token, sem elevação: a médica lê só
        as próprias consultas (regra de acesso) — e o número é o do painel
        com o mesmo usuário: 1 falta ÷ (3 + 1) = 25%, 1 novo."""
        painel = self._painel(self.medico, self.empresa_a)
        self.assertEqual(self._valores(painel), {
            "atendimentos": 3, "faltas_pct": 25.0, "pacientes_novos": 1})
        mcp = self._mcp(self.medico, self.empresa_a)
        self.assertEqual(self._numeros_mcp(mcp), self._valores(painel))
        self.assertEqual(mcp["agendamentos"], 8)
        self.assertEqual(list(mcp["por_profissional"]), [self.prof_a.name])

    def test_resposta_mantem_as_chaves_e_explica_a_formula(self):
        mcp = self._mcp(self.gestor, self.empresa_a)
        self.assertLessEqual(self.CHAVES_ANTIGAS, set(mcp))
        self.assertEqual(set(mcp["indicadores"]), set(self.CODIGOS))
        for chave in ("taxa_de_faltas", "realizadas", "pacientes_novos"):
            self.assertIn(chave, mcp["definicoes"])
        self.assertIn("finalizadas + faltas", mcp["definicoes"]["taxa_de_faltas"])
        for chave in mcp:
            self.assertFalse(any(p in chave for p in CLINICOS), chave)

    def test_periodo_sem_atendimento_nao_inventa_zero_por_cento(self):
        """Sem finalizada nem falta não há taxa (None, como no painel) —
        0% diria "ninguém faltou"."""
        dia = self.hoje - timedelta(days=400)
        mcp = self._mcp(self.gestor, self.empresa_b, dia, dia)
        self.assertIsNone(mcp["taxa_de_faltas"])
        self.assertEqual(mcp["realizadas"], 0)
        self.assertEqual(mcp["pacientes_novos"], 0)
        self.assertEqual(mcp["agendamentos"], 0)
        self.assertEqual(mcp["indicadores"]["faltas_pct"]["denominador"], 0)

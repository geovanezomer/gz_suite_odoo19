# -*- coding: utf-8 -*-
"""Integração da onda 1 do upgrade clínico (pedidos A5, A8, A12–A16).

Rodar: --test-tags gz_up_int1

Cada teste falha contra o código do commit `onda1-tarefas` (as 12 tarefas
juntas, antes do integrador):

* A5  — portal lia por RPC linhas de procedimento, exames, números da sorte
  e UCs de TODOS os pacientes da filial (só havia a regra de empresa);
* A8  — o semáforo do benefício julgava a data UTC (a consulta das 22h30
  locais caía no dia seguinte) e "o primeiro vínculo" do paciente, não a
  carteirinha que dá o preço;
* A12 — "agendados de hoje em diante" do paciente usava o "hoje" do usuário;
* A13 — "Agendar retorno" tinha a própria conversão local → UTC;
* A14 — o canal do cancelamento tinha cópia própria da regra do canal;
* A15 — as ações de "hoje" mandavam a meia-noite LOCAL como se fosse UTC;
* A16 — a grade e a consulta sem serviço escolhiam serviços diferentes
  para a duração da vaga.

Datas: relógio parado (`freeze_time`) onde o defeito depende da hora —
a suíte roda às 22h–01h de Brasília, quando o UTC já é o dia seguinte.
"""
from datetime import date, datetime, timedelta
from unittest.mock import patch

import pytz
from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import AccessError
from odoo.fields import Command
from odoo.tests import Form, TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval

from .comum import contexto_do_cliente

FUSO = "America/Sao_Paulo"


def _cpf(numero):
    """CPF válido a partir de 9 dígitos (fixture de família COM CPF)."""
    digitos = [int(c) for c in "%09d" % numero]
    for _volta in range(2):
        peso = len(digitos) + 1
        resto = sum(d * (peso - i) for i, d in enumerate(digitos)) % 11
        digitos.append(0 if resto < 2 else 11 - resto)
    texto = "".join(str(d) for d in digitos)
    return "%s.%s.%s-%s" % (texto[:3], texto[3:6], texto[6:9], texto[9:])


class _Base(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = FUSO
        cls.empresa.gz_validar_agenda_profissional = False
        # Serviço SEM procedimento: finalizar não lança linha sozinho (T4).
        cls.servico = cls.env["gz.clinica.tipo.consulta"].create(
            {"name": "Consulta INT1", "tipo": "medica"})
        cls.prof = cls.env["hr.employee"].create({
            "name": "Dra. Integração (INT1)", "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": cls.empresa.id})

    @classmethod
    def _consulta(cls, paciente, quando, estado="agendada", **extra):
        vals = {"paciente_id": paciente.id, "profissional_id": cls.prof.id,
                "tipo_consulta_id": cls.servico.id, "data_hora": quando,
                "estado": estado, "company_id": cls.empresa.id}
        vals.update(extra)
        return cls.Consulta.sudo().create(vals)


# ══════════════════════════════════════════════════════════════════════
# A5 — portal: só o próprio paciente e a família de que é titular
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_int1")
class TestPortalSoOProprio(_Base):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Partner = cls.env["res.partner"]
        Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.coop = Partner.create({
            "name": "Coop Portal (INT1)", "is_company": True,
            "is_convenio": True, "is_cooperativa": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.titular_a = Partner.create({
            "name": "Ana Titular (INT1)", "is_paciente": True, "data_nascimento": "1985-01-01",
            "vat": _cpf(741000001)})
        cls.filho_a = Partner.create({
            "name": "Artur Filho (INT1)", "is_paciente": True, "data_nascimento": "1985-01-01",
            "vat": _cpf(741000002)})
        cls.paciente_b = Partner.create({
            "name": "Bruno Outro (INT1)", "is_paciente": True, "data_nascimento": "1985-01-01",
            "vat": _cpf(741000003)})
        cls.uc_a = cls.env["gz.clinica.uc"].create(
            {"numero": "7.410.001-01", "cooperativa_id": cls.coop.id})
        cls.uc_b = cls.env["gz.clinica.uc"].create(
            {"numero": "7.410.003-03", "cooperativa_id": cls.coop.id})
        Vinculo.create({
            "paciente_id": cls.titular_a.id, "convenio_id": cls.coop.id,
            "numero_identificacao": "UC-INT1-A", "uc_id": cls.uc_a.id})
        Vinculo.create({
            "paciente_id": cls.filho_a.id, "convenio_id": cls.coop.id,
            "tipo_titularidade": "dependente",
            "titular_id": cls.titular_a.id,
            "numero_identificacao": "UC-INT1-A", "uc_id": cls.uc_a.id})
        Vinculo.create({
            "paciente_id": cls.paciente_b.id, "convenio_id": cls.coop.id,
            "numero_identificacao": "UC-INT1-B", "uc_id": cls.uc_b.id})

        portal = cls.env.ref("base.group_portal")
        cls.portal_a, cls.portal_filho, cls.portal_b = (
            cls.env["res.users"].create({
                "name": parceiro.name, "login": "int1_portal_%s" % login,
                "partner_id": parceiro.id,
                "company_id": cls.empresa.id,
                "company_ids": [Command.set(cls.empresa.ids)],
                "group_ids": [Command.set(portal.ids)]})
            for login, parceiro in (("a", cls.titular_a),
                                    ("filho", cls.filho_a),
                                    ("b", cls.paciente_b)))

        produto = cls.env["product.product"].create(
            {"name": "Eletro INT1", "type": "service", "list_price": 90.0})
        procedimento = cls.env["gz.clinica.procedimento"].create(
            {"name": "Eletro INT1", "tipo": "medico",
             "product_id": produto.id})
        Linha = cls.env["gz.clinica.consulta.procedimento"].sudo()
        cls.linhas, cls.exames, cls.numeros = {}, {}, {}
        sorteio = cls.env["gz.clinica.sorteio"].create({
            "name": "Sorteio INT1", "premio": "Prêmio",
            "data_sorteio": fields.Datetime.now() + timedelta(days=30)})
        for i, (chave, paciente) in enumerate((("a", cls.titular_a),
                                                ("filho", cls.filho_a),
                                                ("b", cls.paciente_b))):
            consulta = cls._consulta(
                paciente, datetime(2026, 3, 2, 12 + i), estado="finalizada")
            cls.linhas[chave] = Linha.create({
                "consulta_id": consulta.id,
                "procedimento_id": procedimento.id})
            exame = cls.env["gz.clinica.exame"].create({
                "paciente_id": paciente.id, "tipo_exame": "Exames",
                "item_ids": [Command.create({"descricao": "Hemograma"})]})
            cls.exames[chave] = exame.item_ids
            cls.numeros[chave] = cls.env["gz.clinica.sorteio.numero"].create({
                "sorteio_id": sorteio.id, "paciente_id": paciente.id,
                "numero": "74100%s" % i})

    def _visiveis(self, usuario, modelo, registros):
        return self.env[modelo].with_user(usuario).search(
            [("id", "in", registros.ids)])

    def _todos(self, dicionario):
        return dicionario["a"] | dicionario["filho"] | dicionario["b"]

    def test_portal_le_so_linhas_proprias_e_da_familia(self):
        modelo = "gz.clinica.consulta.procedimento"
        todas = self._todos(self.linhas)
        self.assertEqual(self._visiveis(self.portal_a, modelo, todas),
                         self.linhas["a"] | self.linhas["filho"])
        self.assertEqual(self._visiveis(self.portal_b, modelo, todas),
                         self.linhas["b"])
        # O dependente não vê a do titular (o portal mostra ao titular a
        # família; ao dependente, só o dele).
        self.assertEqual(self._visiveis(self.portal_filho, modelo, todas),
                         self.linhas["filho"])
        with self.assertRaises(AccessError):
            self.linhas["b"].with_user(self.portal_a).read(
                ["valor_particular"])

    def test_portal_le_so_exames_proprios_e_da_familia(self):
        modelo = "gz.clinica.exame.item"
        todos = self._todos(self.exames)
        self.assertEqual(self._visiveis(self.portal_a, modelo, todos),
                         self.exames["a"] | self.exames["filho"])
        self.assertEqual(self._visiveis(self.portal_b, modelo, todos),
                         self.exames["b"])
        with self.assertRaises(AccessError):
            self.exames["a"].with_user(self.portal_b).read(["descricao"])

    def test_portal_le_so_numeros_da_sorte_proprios_e_da_familia(self):
        modelo = "gz.clinica.sorteio.numero"
        todos = self._todos(self.numeros)
        self.assertEqual(self._visiveis(self.portal_a, modelo, todos),
                         self.numeros["a"] | self.numeros["filho"])
        self.assertEqual(self._visiveis(self.portal_b, modelo, todos),
                         self.numeros["b"])

    def test_portal_le_so_a_propria_uc(self):
        modelo = "gz.clinica.uc"
        todas = self.uc_a | self.uc_b
        self.assertEqual(self._visiveis(self.portal_a, modelo, todas),
                         self.uc_a)
        self.assertEqual(self._visiveis(self.portal_filho, modelo, todas),
                         self.uc_a)
        self.assertEqual(self._visiveis(self.portal_b, modelo, todas),
                         self.uc_b)
        with self.assertRaises(AccessError):
            self.uc_b.with_user(self.portal_a).read(["consumidor", "cpf"])

    def test_familia_desfeita_some_do_portal_sem_cache(self):
        """A regra lê o vínculo no SQL: desligar o dependente tira as
        linhas dele do titular na hora (um domínio com o campo calculado
        `gz_dependente_ids` ficaria preso no cache de regras)."""
        modelo = "gz.clinica.consulta.procedimento"
        todas = self._todos(self.linhas)
        self.assertIn(self.linhas["filho"],
                      self._visiveis(self.portal_a, modelo, todas))
        self.env["gz.clinica.paciente.convenio"].search(
            [("paciente_id", "=", self.filho_a.id)]).sudo().ativo = False
        self.env.flush_all()
        self.assertEqual(self._visiveis(self.portal_a, modelo, todas),
                         self.linhas["a"])


# ══════════════════════════════════════════════════════════════════════
# A8 — semáforo do benefício: data local e a carteirinha do preço
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_int1")
class TestSemaforoBeneficio(_Base):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Partner = cls.env["res.partner"]
        cls.conv_x = Partner.create({
            "name": "Convênio X (INT1)", "is_company": True,
            "is_convenio": True})
        cls.conv_y = Partner.create({
            "name": "Convênio Y (INT1)", "is_company": True,
            "is_convenio": True})

    def _vinculo(self, paciente, convenio, validade):
        return self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": paciente.id, "convenio_id": convenio.id,
            "numero_identificacao": "INT1-%s" % convenio.id,
            "data_validade": validade})

    @freeze_time("2026-05-01 01:00:00")
    def test_ultimo_dia_da_validade_as_22h30_locais_ainda_vale(self):
        """22h30 de 30/04 em Brasília = 01h30 de 01/05 em UTC. Pela data
        UTC, a carteirinha que vence em 30/04 já estava vencida."""
        paciente = self.env["res.partner"].create(
            {"name": "Paciente 22h30 (INT1)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        self._vinculo(paciente, self.conv_x, date(2026, 4, 30))
        consulta = self._consulta(paciente, datetime(2026, 5, 1, 1, 30))
        self.assertEqual(consulta._gz_data_local(), date(2026, 4, 30))
        self.assertEqual(consulta.gz_beneficio_situacao, "conferir",
                         consulta.gz_beneficio_motivo)
        self.assertIn("vence em 0 dia", consulta.gz_beneficio_motivo)

    def test_julga_a_carteirinha_da_consulta(self):
        """Dois vínculos: o semáforo julga a carteirinha da consulta (a que
        dá o preço), não o vínculo de validade mais longa."""
        paciente = self.env["res.partner"].create(
            {"name": "Paciente 2 carteirinhas (INT1)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        quando = fields.Datetime.now().replace(microsecond=0) \
            + timedelta(days=2)
        dia_local = pytz.UTC.localize(quando).astimezone(
            pytz.timezone(FUSO)).date()
        self._vinculo(paciente, self.conv_x, date(2030, 12, 31))
        carteirinha = self._vinculo(paciente, self.conv_y,
                                    dia_local + timedelta(days=10))
        consulta = self._consulta(paciente, quando,
                                  gz_carteirinha_id=carteirinha.id)
        self.assertEqual(consulta.gz_carteirinha_id, carteirinha)
        self.assertEqual(consulta.gz_beneficio_situacao, "conferir",
                         consulta.gz_beneficio_motivo)
        self.assertIn("10", consulta.gz_beneficio_motivo)
        # Mesma carteirinha que o preço usa.
        Copart = self.env["gz.clinica.convenio.coparticipacao"]
        self.assertEqual(
            Copart._gz_vinculo_para_preco(paciente, dia_local,
                                          vinculo=carteirinha),
            carteirinha)


# ══════════════════════════════════════════════════════════════════════
# A7 — lista de espera sem convênio não força "particular"
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_int1")
class TestListaEsperaConvenio(_Base):

    def test_espera_sem_convenio_deixa_o_convenio_do_paciente(self):
        """`convenio_id: False` explícito é "particular" (T4); a espera sem
        convênio não pode mandá-lo, senão o associado sai particular. Já
        verde em `onda1-tarefas` (a T3 aplicou): trava de regressão."""
        coop = self.env["res.partner"].create({
            "name": "Coop Espera (INT1)", "is_company": True,
            "is_convenio": True})
        paciente = self.env["res.partner"].create(
            {"name": "Associado na espera (INT1)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": paciente.id, "convenio_id": coop.id,
            "numero_identificacao": "ESP-INT1"})
        outro = self.env["res.partner"].create(
            {"name": "Desistente (INT1)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        vaga = self._consulta(outro, fields.Datetime.now() + timedelta(days=2))
        vaga.gz_cancelar("paciente_desmarcou")
        espera = self.env["gz.clinica.lista.espera"].create(
            {"paciente_id": paciente.id, "company_id": self.empresa.id})
        self.assertFalse(espera.convenio_id)
        espera.with_context(
            gz_vaga_consulta_id=vaga.id).action_agendar_nesta_vaga()
        self.assertEqual(espera.consulta_id.convenio_id, coop)
        self.assertTrue(espera.consulta_id.gz_carteirinha_id)


# ══════════════════════════════════════════════════════════════════════
# A10 — limite de dependentes conta a família pela primitiva única
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_int1")
class TestLimiteDependentesPelaPrimitiva(_Base):

    def test_vinculo_legado_titular_de_si_mesmo_nao_ocupa_vaga(self):
        """A família é a de `_gz_vinculos_familia` (vínculo ativo com
        `titular_id = X` e `paciente_id ≠ X`). O limite do plano contava à
        mão (`titular_id = X`) e incluía o vínculo legado em que a pessoa
        aponta a si mesma: a família de 2 vagas recusava o 2º filho."""
        coop = self.env["res.partner"].create({
            "name": "Coop Limite (INT1)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 36.0,
            "valor_dependente": 18.0})
        self.env["gz.clinica.plano.comercial"].create({
            "name": "Família até 2 (INT1)", "convenio_id": coop.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "dependentes_max": 2, "trocas_max": 1,
            "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 180})
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        pai = self.env["res.partner"].create({
            "name": "Pai Limite (INT1)", "is_paciente": True, "data_nascimento": "1985-01-01",
            "vat": _cpf(742000001)})
        Vinculo.create({"paciente_id": pai.id, "convenio_id": coop.id,
                        "numero_identificacao": "UC-LIM"})
        # O legado só existe no banco: o ORM recusa a pessoa duas vezes
        # no mesmo convênio. A constraint T5 o aceita (é dependente).
        self.env.flush_all()
        self.env.cr.execute("""
            INSERT INTO gz_clinica_paciente_convenio
                   (paciente_id, convenio_id, numero_identificacao, ativo,
                    tipo_titularidade, titular_id)
            VALUES (%s, %s, 'UC-LIM', TRUE, 'dependente', %s)
        """, (pai.id, coop.id, pai.id))
        self.env.invalidate_all()
        for i in (2, 3):
            filho = self.env["res.partner"].create({
                "name": "Filho %s Limite (INT1)" % i, "is_paciente": True, "data_nascimento": "1985-01-01",
                "vat": _cpf(742000000 + i)})
            Vinculo.create({
                "paciente_id": filho.id, "convenio_id": coop.id,
                "tipo_titularidade": "dependente", "titular_id": pai.id,
                "numero_identificacao": "UC-LIM"})
        self.assertEqual(len(Vinculo._gz_vinculos_familia(pai)), 2)


# ══════════════════════════════════════════════════════════════════════
# A12 — "hoje" dos agendamentos do paciente é o da filial
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_int1")
class TestAgendamentosDoPacienteHoje(_Base):

    @freeze_time("2026-03-10 02:00:00")
    def test_usuario_em_utc_ve_o_agendado_da_noite(self):
        """23h de 09/03 em Brasília (02h de 10/03 UTC): a consulta das
        23h30 locais é de HOJE para a filial. Com o "hoje" do usuário em
        UTC (10/03), o domínio começava em 10/03 e a perdia."""
        paciente = self.env["res.partner"].create(
            {"name": "Paciente da noite (INT1)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        noite = self._consulta(paciente, datetime(2026, 3, 10, 2, 30))
        dominio = paciente.with_context(tz="UTC")._gz_dominio_agendamentos()
        self.assertEqual(self.Consulta.search(dominio), noite)


# ══════════════════════════════════════════════════════════════════════
# A13, A14 — uma regra só (fuso → UTC; canal)
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_int1")
class TestFonteUnicaFusoECanal(_Base):

    def test_agendar_retorno_converte_pelo_motor_da_agenda(self):
        """A13: 08:00 da filial pela fonte única `_gz_para_utc`.

        Desde a A5 (contrato novo, integrador da onda 2), "Agendar retorno"
        abre o assistente "Escolher horário": a hora local de cada vaga
        vira UTC pelo motor da agenda, no fuso da FILIAL, e o retorno é
        gravado exatamente na vaga escolhida."""
        self.empresa.partner_id.tz = "America/Manaus"   # UTC-4
        self.env["gz.clinica.profissional.disponibilidade"].create({
            "profissional_id": self.prof.id, "dia_semana": "0",
            "hora_inicio": 8.0, "hora_fim": 10.0})
        paciente = self.env["res.partner"].create(
            {"name": "Paciente retorno (INT1)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        consulta = self._consulta(
            paciente, datetime(2026, 3, 2, 13), estado="finalizada",
            gz_retorno_previsto=date(2031, 4, 7))
        acao = consulta.action_gz_agendar_retorno()
        Classe = type(self.Consulta)
        original = Classe._gz_para_utc
        with patch.object(Classe, "_gz_para_utc", autospec=True,
                          side_effect=original) as conversao:
            assistente = Form(self.env[acao["res_model"]].with_context(
                **acao["context"])).save()
        self.assertIn((date(2031, 4, 7), 8.0),
                      [chamada.args[1:3] for chamada in conversao.call_args_list])
        vaga = assistente.vaga_ids.filtered(
            lambda v: v.dia == date(2031, 4, 7) and v.hora_local == "08:00")
        self.assertEqual(fields.Datetime.to_string(vaga.inicio),
                         "2031-04-07 12:00:00")
        vaga.escolhida = True
        assistente.action_reagendar()
        retorno = consulta.gz_retorno_agendado_id
        self.assertEqual(retorno.tipo_visita, "retorno")
        self.assertEqual(fields.Datetime.to_string(retorno.data_hora),
                         "2031-04-07 12:00:00")

    def test_canal_do_cancelamento_e_a_regra_do_agendamento(self):
        """A14: o canal deduzido no cancelamento vem de `_default_gz_canal`
        (uma porta nova acrescentada lá vale nos dois)."""
        paciente = self.env["res.partner"].create(
            {"name": "Paciente canal (INT1)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        consulta = self._consulta(
            paciente, fields.Datetime.now() + timedelta(days=3))
        Classe = type(self.Consulta)
        with patch.object(Classe, "_default_gz_canal", autospec=True,
                          return_value="app"):
            consulta.gz_cancelar("paciente_desmarcou")
        self.assertEqual(consulta.estado, "cancelada")
        self.assertEqual(consulta.gz_cancelamento_canal, "app")


# ══════════════════════════════════════════════════════════════════════
# A15 — ações de "hoje" em campo Datetime: meia-noite local → UTC
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_int1")
class TestAcoesDeHojeEmUtc(_Base):

    ACOES_DO_DIA = (
        "gz_clinica.action_meus_atendimentos_triagem",
        "gz_clinica.action_meus_atendimentos_medico",
        "gz_clinica.action_meus_atendimentos_odonto",
        "gz_clinica.action_chamar_paciente",
        "gz_clinica.action_fila_atendimento",
        "gz_clinica.action_triagem_dia",
        "gz_clinica.action_consultas_dia_consultorio",
    )

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.medico = cls.env["res.users"].create({
            "name": "Médico INT1", "login": "int1_medico", "tz": FUSO,
            "group_ids": [Command.set([
                cls.env.ref("base.group_user").id,
                cls.env.ref("gz_clinica.group_medico").id])]})
        cls.prof.user_id = cls.medico

    def _limites(self, xmlid, hoje):
        contexto = dict(contexto_do_cliente(FUSO, hoje), active_id=1)
        dominio = safe_eval(self.env.ref(xmlid).domain, contexto)
        return sorted(t[2] for t in dominio
                      if isinstance(t, (list, tuple)) and t[0] == "data_hora")

    def test_todas_as_acoes_do_dia_vao_da_meia_noite_local_em_utc(self):
        hoje = date(2031, 3, 12)
        for xmlid in self.ACOES_DO_DIA:
            limites = self._limites(xmlid, hoje)
            if not limites:
                continue
            self.assertEqual(limites[0], datetime(2031, 3, 12, 3, 0), xmlid)
            if len(limites) > 1:
                self.assertEqual(limites[1], datetime(2031, 3, 13, 2, 59, 59),
                                 xmlid)
        limites = self._limites("gz_clinica.action_paciente_agendamentos",
                                hoje)
        self.assertEqual(limites, [datetime(2031, 3, 12, 3, 0)])

    @freeze_time("2031-03-13 01:00:00")
    def test_meus_atendimentos_mostra_a_consulta_das_22h30(self):
        """22h de 12/03 em Brasília: a consulta das 22h30 locais (01h30 de
        13/03 em UTC) é de hoje. O domínio antigo terminava às 23h59 UTC
        de 12/03 e a escondia."""
        paciente = self.env["res.partner"].create(
            {"name": "Paciente 22h30 (INT1)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        noite = self._consulta(paciente, datetime(2031, 3, 13, 1, 30))
        acao = self.env.ref("gz_clinica.action_meus_atendimentos_medico")
        dominio = safe_eval(acao.domain, contexto_do_cliente(
            FUSO, date(2031, 3, 12), self.medico.id))
        self.assertIn(noite, self.Consulta.with_user(self.medico).search(
            dominio))


# ══════════════════════════════════════════════════════════════════════
# A16 — grade e consulta: o mesmo serviço padrão para a duração
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_int1")
class TestDuracaoGradeIgualConsulta(_Base):

    def test_profissional_sem_servico_padrao(self):
        """Sem serviço padrão na ficha, a consulta recebe o primeiro serviço
        da área (T3). A grade tem de fatiar com a duração DESSE serviço:
        antes fatiava com o passo de 30 e a consulta saía com 60."""
        prof = self.env["hr.employee"].create({
            "name": "Dr. Sem Padrão (INT1)", "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": self.empresa.id})
        self.assertFalse(prof.gz_tipo_consulta_padrao_id)
        servico = self.Consulta._gz_servico_padrao(prof)
        self.assertTrue(servico)
        servico.duracao_padrao = 60
        for dia_semana in "01234":
            self.env["gz.clinica.profissional.disponibilidade"].create({
                "profissional_id": prof.id, "dia_semana": dia_semana,
                "hora_inicio": 8.0, "hora_fim": 12.0})
        hoje = fields.Date.today()
        dia = next(
            hoje + timedelta(days=n) for n in range(14, 60)
            if (hoje + timedelta(days=n)).weekday() < 5
            and not self.Consulta._gz_motivo_sem_vaga(
                prof, hoje + timedelta(days=n)))
        vagas = self.Consulta.gz_horarios_disponiveis(prof.id, dia)
        self.assertTrue(vagas)
        inicio = fields.Datetime.to_datetime(vagas[0]["inicio"])
        fim = fields.Datetime.to_datetime(vagas[0]["fim"])
        self.assertEqual(fim - inicio, timedelta(minutes=60))
        paciente = self.env["res.partner"].create(
            {"name": "Paciente grade (INT1)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        consulta = self.Consulta.sudo().create({
            "paciente_id": paciente.id, "profissional_id": prof.id,
            "data_hora": inicio, "company_id": self.empresa.id})
        self.assertEqual(consulta.tipo_consulta_id, servico)
        self.assertEqual(consulta.duracao_minutos, 60)

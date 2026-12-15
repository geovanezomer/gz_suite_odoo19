# -*- coding: utf-8 -*-
"""APIs do aplicativo: canal, pedido de cancelamento, remarcação, fuso e
idempotência (upgrade clínico, tarefa A2).

Rodar: --test-tags gz_up_a2

O app consome DUAS superfícies — a REST `/api/v1/clinica` (`api_v1.py`) e a
jsonrpc `/api/clinica` (`app_api.py`). As duas passam pelos mesmos testes:
cada correção feita numa só deixaria a outra com o defeito, e é a outra que
o app antigo ainda chama.

Vermelhos (falham na tag `onda1`):

1. consulta criada pelo app sai com `gz_canal='app'`, convênio, serviço e
   duração do serviço padrão do profissional (REST e jsonrpc). Antes saía
   "portal" (o usuário público é share) e, na jsonrpc, com o PRIMEIRO serviço
   cadastrado — duração errada na agenda;
2. pedido de cancelamento grava `gz_confirmada_canal='app'` (REST e jsonrpc):
   antes gravava `gz_confirmada` direto, sem canal;
3. remarcar falta pelo app devolve o id da consulta NOVA (antes, o da falta);
4. `data_local` no fuso da filial do profissional, não no do usuário público;
5. corrida da idempotência: quem perde desfaz a própria operação e devolve a
   resposta da primeira (três variantes: a chave aparece logo; a chave ainda
   não é visível no retrato da transação e o Odoo repete a requisição; a
   chave foi usada noutro endpoint);
6. agendamento recusado pela regra não deixa consulta fantasma (o `except`
   devolvia 409 sem desfazer o INSERT);
7. só profissional de saúde é agendável pelo app.

Estruturais (já verdes na `onda1`): a empresa da consulta é a do
profissional (o `create` do modelo já resolvia; aqui fica explícita) e
remarcar uma agendada devolve a própria consulta.
"""
import json
from contextlib import contextmanager
from datetime import datetime, time, timedelta
from unittest.mock import patch

import pytz

from odoo import fields
from odoo.tests import HttpCase, tagged
from odoo.tools import mute_logger

FUSO_A = "America/Sao_Paulo"
FUSO_B = "America/Manaus"
CPF = "529.982.247-25"
CPF_DIGITOS = "52998224725"


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_a2")
class TestApiCanais(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.empresa_a = cls.env.company
        cls.empresa_b = cls.env["res.company"].create(
            {"name": "Filial B (A2)"})
        cls.empresa_a.partner_id.tz = FUSO_A
        cls.empresa_b.partner_id.tz = FUSO_B
        for empresa in cls.empresa_a | cls.empresa_b:
            # Configuração fixada: com a grade semanal ligada, a recusa
            # viria pelo motivo errado (armadilha da skill).
            empresa.gz_validar_agenda_profissional = False
        # Quem a API usa (com sudo) é o usuário PÚBLICO. Num fuso que não é
        # o de filial nenhuma, a hora "do usuário" fica visível.
        cls.env.ref("base.public_user").tz = "Asia/Tokyo"

        # Nome com "Zz": `_order = "name"`; o serviço do profissional não
        # pode ser, por acaso, o primeiro da lista.
        cls.servico = cls.env["gz.clinica.tipo.consulta"].create({
            "name": "Zz Avaliação longa (A2)", "tipo": "medica",
            "duracao_padrao": 45})
        cls.medico = cls.env["hr.employee"].with_company(
            cls.empresa_b).create({
                "name": "Dra. Aplicativo (A2)", "is_profissional_saude": True,
                "tipo_profissional": "medico",
                "company_id": cls.empresa_b.id,
                "gz_tipo_consulta_padrao_id": cls.servico.id})
        cls.nascimento = fields.Date.to_date("1985-03-15")
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Aplicativo (A2)", "is_paciente": True,
            "vat": CPF, "data_nascimento": cls.nascimento,
            # Sem telefone, `gz_solicitar_codigo` responde neutro e não
            # gera código (test_app_api_faturamento).
            "phone": "+55 48 99999-0002"})
        cls.convenio = cls.env["res.partner"].create({
            "name": "Convênio Aplicativo (A2)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 38.0})
        cls.carteirinha = cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": cls.paciente.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "UC-A2", "ativo": True})

    # ── tempo no fuso da FILIAL do profissional ─────────────────────────
    def _quando(self, dias, hora=10):
        """UTC ingênuo de hoje+`dias` às `hora`:00 locais da filial B."""
        fuso = self.empresa_b._gz_fuso()
        dia = datetime.now(fuso).date() + timedelta(days=dias)
        local = fuso.localize(datetime.combine(dia, time(hora, 0)))
        return local.astimezone(pytz.UTC).replace(tzinfo=None)

    def _consulta(self, dias, hora=10, **extra):
        vals = {"paciente_id": self.paciente.id,
                "profissional_id": self.medico.id,
                "data_hora": self._quando(dias, hora)}
        vals.update(extra)
        return self.Consulta.create(vals)

    def _do_paciente_em(self, quando):
        return self.Consulta.search([("paciente_id", "=", self.paciente.id),
                                     ("data_hora", "=", quando)])

    # ── chamadas ────────────────────────────────────────────────────────
    def _token(self):
        Acesso = self.env["gz.clinica.paciente.acesso"].sudo()
        Acesso.gz_solicitar_codigo(CPF_DIGITOS, self.nascimento)
        acesso = Acesso.search(
            [("paciente_id", "=", self.paciente.id)], limit=1)
        return Acesso.gz_validar_codigo(
            CPF_DIGITOS, self.nascimento, acesso.codigo)["token"]

    def _get(self, caminho, token):
        resposta = self.url_open(
            "/api/v1/clinica" + caminho,
            headers={"Authorization": "Bearer %s" % token})
        self.env.invalidate_all()
        return resposta

    def _post(self, caminho, dados, token, chave=None):
        cab = {"Content-Type": "application/json",
               "Authorization": "Bearer %s" % token}
        if chave:
            cab["Idempotency-Key"] = chave
        resposta = self.url_open("/api/v1/clinica" + caminho,
                                 data=json.dumps(dados), headers=cab)
        # A requisição gravou por outro ambiente: o cache do teste não sabe.
        self.env.invalidate_all()
        return resposta

    def _rpc(self, rota, **params):
        resposta = self.url_open(
            "/api/clinica" + rota,
            data=json.dumps({"jsonrpc": "2.0", "method": "call",
                             "params": params}),
            headers={"Content-Type": "application/json"})
        self.env.invalidate_all()
        corpo = resposta.json()
        self.assertNotIn("error", corpo,
                         "a rota jsonrpc estourou: %s" % corpo.get("error"))
        return corpo["result"]

    @contextmanager
    def _gz_buscar_cego(self, vezes):
        """Simula a corrida: as `vezes` primeiras chamadas de `gz_buscar` não
        enxergam a chave — como a requisição concorrente que leu o banco
        antes de a primeira gravar (ou cujo retrato REPEATABLE READ ainda
        não a mostra). Da seguinte em diante, a busca é a verdadeira.

        `odoo.sql_db` calado: a perda no UNIQUE da chave é registrada como
        "bad query" — é a corrida simulada, não defeito (como na T11)."""
        Classe = type(self.env["gz.clinica.api.idempotencia"])
        original = Classe.gz_buscar
        chamadas = []

        def buscar(registro, chave, paciente, endpoint):
            chamadas.append(endpoint)
            if len(chamadas) <= vezes:
                return None
            return original(registro, chave, paciente, endpoint)

        with patch.object(Classe, "gz_buscar", buscar), \
                mute_logger("odoo.sql_db"):
            yield chamadas

    # ── 1 ─────────────────────────────────────────────────────────────
    def _assert_criada_pelo_app(self, consulta, quando):
        self.assertEqual(consulta.paciente_id, self.paciente)
        self.assertEqual(consulta.data_hora, quando)
        self.assertEqual(
            consulta.gz_canal, "app",
            "A consulta marcada pelo app saía com o canal do usuário público "
            "(\"portal\"): o relatório por canal não enxergava o aplicativo.")
        self.assertEqual(consulta.convenio_id, self.convenio,
                         "Convênio automático do paciente (vínculo único).")
        self.assertEqual(consulta.gz_carteirinha_id, self.carteirinha)
        self.assertEqual(
            consulta.tipo_consulta_id, self.servico,
            "Sem serviço informado vale o serviço padrão do PROFISSIONAL, "
            "não o primeiro da tabela.")
        self.assertEqual(consulta.duracao_minutos, 45,
                         "Duração do serviço: a da grade que o app mostrou.")
        self.assertEqual(consulta.company_id, self.empresa_b,
                         "Empresa do profissional, não a do usuário público.")

    def test_v1_agendar_pela_rest_sai_com_canal_app_convenio_e_duracao(self):
        quando = self._quando(3, 9)
        r = self._post("/consultas",
                       {"profissional_id": self.medico.id,
                        "data_hora": fields.Datetime.to_string(quando)},
                       self._token())
        self.assertEqual(r.status_code, 201, r.text)
        self._assert_criada_pelo_app(
            self.Consulta.browse(r.json()["consulta"]["id"]), quando)

    def test_v1_agendar_pelo_jsonrpc_sai_com_canal_app_convenio_e_duracao(self):
        quando = self._quando(3, 14)
        r = self._rpc("/agendar", token=self._token(),
                      profissional_id=self.medico.id,
                      data_hora=fields.Datetime.to_string(quando))
        self.assertTrue(r.get("ok"), r)
        self._assert_criada_pelo_app(
            self.Consulta.browse(r["consulta"]["id"]), quando)

    # ── 2 ─────────────────────────────────────────────────────────────
    def _assert_pedido_de_cancelamento(self, consulta):
        self.assertEqual(consulta.gz_confirmada, "desmarcou")
        self.assertEqual(
            consulta.gz_confirmada_canal, "app",
            "O pedido gravava `gz_confirmada` direto, sem canal: a recepção "
            "não sabia por onde o paciente avisou.")
        self.assertTrue(consulta.gz_confirmada_em)
        self.assertEqual(consulta.estado, "agendada",
                         "É PEDIDO: quem cancela é a recepção.")

    def test_v2_pedido_de_cancelamento_pela_rest_grava_canal_app(self):
        consulta = self._consulta(4)
        r = self._post("/consultas/%s/cancelar" % consulta.id,
                       {"motivo": "Viagem"}, self._token())
        self.assertEqual(r.status_code, 202, r.text)
        self._assert_pedido_de_cancelamento(consulta)

    def test_v2_pedido_de_cancelamento_pelo_jsonrpc_grava_canal_app(self):
        consulta = self._consulta(4, 15)
        r = self._rpc("/cancelar", token=self._token(),
                      consulta_id=consulta.id, motivo="Viagem")
        self.assertTrue(r.get("ok"), r)
        self._assert_pedido_de_cancelamento(consulta)

    # ── 3 ─────────────────────────────────────────────────────────────
    def test_v3_remarcar_falta_pelo_app_devolve_a_consulta_nova(self):
        falta = self._consulta(-3, estado="falta")
        nova_data = self._quando(5, 11)
        r = self._post("/consultas/%s/reagendar" % falta.id,
                       {"data_hora": fields.Datetime.to_string(nova_data)},
                       self._token())
        self.assertEqual(r.status_code, 200, r.text)
        corpo = r.json()["consulta"]
        self.assertNotEqual(
            corpo["id"], falta.id,
            "A resposta trazia a FALTA: o app mostrava a consulta antiga "
            "como se tivesse sido remarcada.")
        nova = self.Consulta.browse(corpo["id"])
        self.assertEqual(nova.gz_remarcada_de_id, falta)
        self.assertEqual(nova.data_hora, nova_data)
        self.assertEqual(corpo["estado"], "agendada")
        self.assertEqual(nova.gz_canal, "app",
                         "A consulta que nasce da remarcação também é do app.")
        self.assertEqual(falta.estado, "falta", "A falta fica no histórico.")

    def test_remarcar_agendada_devolve_a_mesma_consulta(self):
        """Estrutural: a agendada é remarcada no próprio registro."""
        consulta = self._consulta(3, 16)
        nova_data = self._quando(6, 16)
        r = self._post("/consultas/%s/reagendar" % consulta.id,
                       {"data_hora": fields.Datetime.to_string(nova_data)},
                       self._token())
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["consulta"]["id"], consulta.id)
        self.assertEqual(consulta.data_hora, nova_data)

    # ── 4 ─────────────────────────────────────────────────────────────
    def test_v4_hora_local_no_fuso_da_filial_e_nao_no_do_usuario_publico(self):
        quando = self._quando(2, 10)
        consulta = self._consulta(2, 10)
        esperado = pytz.UTC.localize(quando).astimezone(
            self.empresa_b._gz_fuso()).strftime("%d/%m/%Y %H:%M")
        self.assertTrue(esperado.endswith("10:00"))
        token = self._token()

        rest = self._get("/consultas", token)
        self.assertEqual(rest.status_code, 200, rest.text)
        item = next(c for c in rest.json()["consultas"]
                    if c["id"] == consulta.id)
        self.assertEqual(
            item["data_local"], esperado,
            "REST: a hora saía no fuso do usuário público, não no da filial.")

        rpc = self._rpc("/consultas", token=token)
        item = next(c for c in rpc["consultas"] if c["id"] == consulta.id)
        self.assertEqual(item["data_local"], esperado,
                         "jsonrpc: mesma hora da REST, a da filial.")

    # ── 5 ─────────────────────────────────────────────────────────────
    def _agendar_com_chave(self, token, chave, quando):
        return self._post("/consultas",
                          {"profissional_id": self.medico.id,
                           "data_hora": fields.Datetime.to_string(quando)},
                          token, chave=chave)

    def test_v5_corrida_perdida_desfaz_a_operacao_e_devolve_a_primeira(self):
        """Duas requisições com a mesma chave: a segunda leu o banco antes
        de a primeira gravar, executou a operação e perdeu no UNIQUE da
        chave. Ela desfaz o que fez e responde o que a primeira respondeu.

        A segunda vem com outro horário só para o desfazer ser observável
        (o mesmo horário esbarraria no conflito de agenda)."""
        token = self._token()
        primeira = self._agendar_com_chave(token, "corrida-a2",
                                           self._quando(6, 9))
        self.assertEqual(primeira.status_code, 201, primeira.text)
        quando_2 = self._quando(6, 15)
        with self._gz_buscar_cego(vezes=1):
            segunda = self._agendar_com_chave(token, "corrida-a2", quando_2)
        self.assertEqual(segunda.status_code, 201, segunda.text)
        self.assertEqual(segunda.json(), primeira.json(),
                         "A repetição devolve a resposta da PRIMEIRA.")
        self.assertFalse(
            self._do_paciente_em(quando_2),
            "A consulta de quem perdeu a corrida ficou gravada: duas "
            "consultas para um toque só.")

    def test_v5_chave_ainda_invisivel_repete_a_requisicao(self):
        """REPEATABLE READ: a segunda perde no UNIQUE, mas o retrato da
        transação dela ainda não mostra a chave gravada pela primeira. A
        requisição é desfeita e repetida pelo Odoo (`ConcurrencyError` →
        `retrying`); na repetição a chave aparece logo na entrada."""
        token = self._token()
        primeira = self._agendar_com_chave(token, "corrida-a2-rr",
                                           self._quando(7, 9))
        self.assertEqual(primeira.status_code, 201, primeira.text)
        quando_2 = self._quando(7, 15)
        with self._gz_buscar_cego(vezes=2) as chamadas:
            segunda = self._agendar_com_chave(token, "corrida-a2-rr",
                                              quando_2)
        self.assertEqual(segunda.status_code, 201, segunda.text)
        self.assertEqual(segunda.json(), primeira.json())
        self.assertFalse(self._do_paciente_em(quando_2))
        self.assertEqual(len(chamadas), 3,
                         "entrada, depois da gravação perdida e a entrada da "
                         "repetição")

    def test_v5_chave_gravada_por_outro_endpoint_na_corrida_recusa(self):
        """A chave apareceu, mas de OUTRA operação: 422 e nada gravado."""
        token = self._token()
        primeira = self._agendar_com_chave(token, "corrida-a2-422",
                                           self._quando(8, 9))
        self.assertEqual(primeira.status_code, 201, primeira.text)
        consulta = self._consulta(8, 15)
        with self._gz_buscar_cego(vezes=1):
            r = self._post("/consultas/%s/cancelar" % consulta.id,
                           {"motivo": "teste"}, token, chave="corrida-a2-422")
        self.assertEqual(r.status_code, 422, r.text)
        self.assertEqual(r.json()["erro"], "chave_reutilizada")
        self.assertFalse(consulta.gz_confirmada,
                         "O pedido da requisição recusada ficou gravado.")

    # ── 6 ─────────────────────────────────────────────────────────────
    def test_v6_agendamento_recusado_nao_deixa_consulta_fantasma(self):
        """A trava de passado recusa DEPOIS do INSERT (constraint). O
        `except` devolvia "horário indisponível" e a transação seguia: a
        consulta ficava gravada sem o paciente saber."""
        token = self._token()
        passado = self._quando(-3, 10)
        r = self._post("/consultas",
                       {"profissional_id": self.medico.id,
                        "data_hora": fields.Datetime.to_string(passado)},
                       token)
        self.assertEqual(r.status_code, 409, r.text)
        self.assertEqual(r.json()["erro"], "horario_indisponivel")
        self.assertFalse(self._do_paciente_em(passado),
                         "REST: a consulta recusada ficou gravada.")

        passado_2 = self._quando(-3, 15)
        r = self._rpc("/agendar", token=token,
                      profissional_id=self.medico.id,
                      data_hora=fields.Datetime.to_string(passado_2))
        self.assertEqual(r.get("erro"), "horario_indisponivel", r)
        self.assertFalse(self._do_paciente_em(passado_2),
                         "jsonrpc: a consulta recusada ficou gravada.")

    # ── 7 ─────────────────────────────────────────────────────────────
    def test_v7_so_profissional_de_saude_e_agendavel(self):
        """`/profissionais` só lista profissional de saúde; o agendamento
        aceitava qualquer funcionário pelo id."""
        administrativo = self.env["hr.employee"].with_company(
            self.empresa_b).create({"name": "Administrativo (A2)",
                                    "company_id": self.empresa_b.id})
        token = self._token()
        quando = self._quando(9, 10)
        r = self._post("/consultas",
                       {"profissional_id": administrativo.id,
                        "data_hora": fields.Datetime.to_string(quando)},
                       token)
        self.assertEqual(r.status_code, 404, r.text)
        self.assertEqual(r.json()["erro"], "nao_encontrada")
        r = self._rpc("/agendar", token=token,
                      profissional_id=administrativo.id,
                      data_hora=fields.Datetime.to_string(quando))
        self.assertEqual(r.get("erro"), "nao_encontrada", r)
        self.assertFalse(self._do_paciente_em(quando))

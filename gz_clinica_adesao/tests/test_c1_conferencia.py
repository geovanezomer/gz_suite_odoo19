# -*- coding: utf-8 -*-
"""Onda c1, tarefa FC2 — a conferência (auditoria funcional de 17/10/2026, `decisao_c1.md`).

* A2: Aprovar ignorava quem estava em "Conferir na recepção" — concluía sem a pessoa, ou VAZIO e
  sem mensagem (S04, S22). Agora recusa dizendo quem e o que fazer; "Tirar do pedido" na linha;
  quem a recepção já ligou à família entra como incluído; o cadastro arquivado pelo pedido
  ENCERRADO do mesmo titular volta à família (a família que recomeça); a frase de quem ficou de
  fora para a mensagem "aprovado".
* A4 (decisão do dono): a secretária pode ter VÁRIAS unidades. Com TRÊS unidades — A e B marcadas
  nela, C fora — ela vê e aprova A e B e não alcança C: nem pela tela, nem por RPC, nem pelos
  assistentes, nem pelo download do termo; vínculos, contatos, Whats MKT e o gateway MCP continuam
  isolando. A trava "uma empresa só" virou coerência: o responsável de uma unidade que é da
  conferência tem a unidade nas Empresas permitidas, por qualquer lado da relação.
* M9: Recusar, Encerrar e Pedir documento também para o gestor e o admin (sem o papel Recepção).
* B1: aprovar e encerrar apagam o "aviso não entregue" e encerram as tarefas "Ligar".
* M8: o WhatsApp à equipe só no expediente do calendário da unidade (`_gz_adesao_fora_do_expediente`).

Os roteiros do auditor (`aud_func/s02_06.py` S04, `s15_17.py` S15, `s22.py` S22, `s13`/`s22` S16)
são a base. O WhatsApp é SEMPRE simulado; a fila é rodada à mão.
"""
import importlib.util
import pathlib
from datetime import datetime, timedelta
from unittest.mock import patch

from dateutil.relativedelta import relativedelta
from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase
from ..models.adesao import so_digitos
from .test_conferencia import PNG
from odoo.addons.gz_clinica.tests.fabrica import cpf as _cpf
from .test_isolamento import _CenarioIsolamento
from .test_varredura_conferencia import NEGADOS_MCP, NEGADOS_WL, PERMITIDOS, legiveis
from .fabrica import simular_termo_assinado
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO

ENVIAR_TERMO = ("odoo.addons.gz_contratos_clinica.models.termos.GzContratoTermo."
                "_gz_termo_enviar_agora")
MIGRACAO = (pathlib.Path(__file__).parents[1] / "migrations" / "19.0.5.10.0"
            / "post-30-c1-conferencia.py")


class _CenarioTres(_CenarioIsolamento):
    """As duas unidades da AD2G/AC5 (A e B, com pedido, titular, convênio e a secretária da A) e
    uma TERCEIRA (C), com o mesmo tanto — a que fica fora da secretária de A+B."""

    @classmethod
    def _montar_tres(cls):
        cls._montar_isolamento()
        hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.emp_c = cls.env["res.company"].create({"name": "Unidade C (conferência)",
                                                   "gz_adesao_whatsapp_recepcao": "(48) 3434-3333"})
        cls.emp_c.partner_id.tz = "America/Sao_Paulo"
        cls.coop_c, cls.titular_c, cls.vinc_c = cls._convenio(
            cls.emp_c, "C", "+55 48 99903-0033", _cpf("712340003"), hoje)
        cls.pedido_c = cls._pedido(cls.titular_c, cls.vinc_c, cls.emp_c, ["Caio Isolamento Lima"])
        cls.grupo = cls.env.ref("gz_clinica_adesao.group_conferencia")

    @classmethod
    def _cadastro(cls, titular, vinculo, empresa):
        """Pré-cadastro pendente, faltando a foto da conta (para "Pedir documento")."""
        return cls.env["gz.clinica.adesao"].sudo().create({
            "tipo": "cadastro", "titular_id": titular.id, "titular_vinculo_id": vinculo.id,
            "convenio_id": vinculo.convenio_id.id, "company_id": empresa.id,
            "cpf": so_digitos(titular.vat), "celular": so_digitos(titular.phone)[-11:],
            "t_nome": titular.name, "foto_documento": PNG, "foto_selfie": PNG,
            "estado": "pendente", "enviada_em": fields.Datetime.now()})

    def _secretaria_ab(self, login="fc2_secretaria_ab"):
        """A secretária que cobre as férias da outra (A4): A e B nas Empresas permitidas e
        responsável pelas duas. Até a c1 isto era recusado ("vale para UMA unidade")."""
        usuario = new_test_user(
            self.env, login=login, groups="gz_clinica_adesao.group_conferencia",
            company_id=self.emp_a.id, company_ids=[(6, 0, (self.emp_a | self.emp_b).ids)])
        (self.emp_a | self.emp_b).write({"gz_adesao_responsavel_ids": [(4, usuario.id)]})
        return usuario


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fc2")
class TestC1ConferenciaUnidades(GzClinicaTestCase, _CenarioTres):
    """A4: a secretária de várias unidades, com três unidades (A+B dela, C fora)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_tres()

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()

    def test_secretaria_de_duas_unidades_ve_e_aprova_as_duas_e_nao_a_terceira(self):
        sec = self._secretaria_ab()
        self.assertEqual(sec.company_ids, self.emp_a | self.emp_b)
        todos = self.pedido_a | self.pedido_b | self.pedido_c
        Pedido = self.env["gz.clinica.adesao"].with_user(sec)
        # Sem o seletor (link do aviso, rota): as Empresas permitidas dela.
        self.assertEqual(Pedido.search([("id", "in", todos.ids)]), self.pedido_a | self.pedido_b)
        # O seletor filtra dentro das permitidas; a C não entra nem forçada no contexto.
        self.assertEqual(Pedido.with_context(allowed_company_ids=self.emp_b.ids).search(
            [("id", "in", todos.ids)]), self.pedido_b)
        with self.assertRaises(AccessError):
            Pedido.with_context(allowed_company_ids=(self.emp_a | self.emp_c).ids).search(
                [("id", "in", todos.ids)])
        with self.assertRaises(AccessError):
            self.pedido_c.with_user(sec).read(["cpf", "celular"])
        # O link do aviso (tarefa, WhatsApp) de um pedido da B com só a A no seletor (S15): o erro
        # sugere a B, e o formulário do Odoo 19 a liga sozinho (`form_controller.js`,
        # `suggested_company`). O da C não sugere nada: ela não tem a C.
        so_a = {"allowed_company_ids": self.emp_a.ids}
        with self.assertRaises(AccessError) as erro:
            self.pedido_b.with_user(sec).with_context(**so_a).read(["name"])
        self.assertEqual(vars(erro.exception)["context"]["suggested_company"]["id"], self.emp_b.id)
        with self.assertRaises(AccessError) as erro:
            self.pedido_c.with_user(sec).with_context(**so_a).read(["name"])
        self.assertNotIn("context", vars(erro.exception))
        # Linhas e envios seguem a mesma regra.
        linhas = todos.dependente_ids
        self.assertEqual(self.env["gz.clinica.adesao.dependente"].with_user(sec).search(
            [("id", "in", linhas.ids)]), (self.pedido_a | self.pedido_b).dependente_ids)
        envios = self.env["gz.clinica.adesao.envio"]
        for pedido in todos:
            envios |= pedido._gz_avisar("em_aprovacao", chave="em_aprovacao:fc2")
        self.assertEqual(self.env["gz.clinica.adesao.envio"].with_user(sec).search(
            [("id", "in", envios.ids)]), envios.filtered(lambda e: e.company_id != self.emp_c))
        # Aprova a da A e a da B (a cobertura de férias, S15); a da C, não.
        for pedido in (self.pedido_a, self.pedido_b):
            with self.subTest(pedido=pedido.company_id.name):
                pedido.with_user(sec).with_context(
                    allowed_company_ids=pedido.company_id.ids).action_aprovar()
                self.assertEqual(pedido.estado, "concluida")
                self.assertTrue(pedido.vinculo_ids.ativo)
        como_ela = self.pedido_c.with_user(sec)
        for acao in (como_ela.action_aprovar, como_ela.action_cancelar,
                     lambda: como_ela.write({"estado": "concluida"})):
            with self.assertRaises(AccessError):
                acao()
        self.pedido_c.invalidate_recordset()
        self.assertEqual(self.pedido_c.estado, "pendente")
        self.assertFalse(self.pedido_c.vinculo_ids.ativo)

    def test_assistentes_nao_alcancam_a_terceira_unidade(self):
        sec = self._secretaria_ab()
        Recusar = self.env["gz.clinica.adesao.recusar"].with_user(sec)
        Pedir = self.env["gz.clinica.adesao.pedir.documento"].with_user(sec)
        cadastro_c = self._cadastro(self.titular_c, self.vinc_c, self.emp_c)
        for acao in ("recusar", "cancelar"):
            with self.subTest(acao=acao), self.assertRaises(AccessError):
                Recusar.create({"adesao_id": self.pedido_c.id, "acao": acao,
                                "motivo": "O documento não confere com o CPF."}).action_recusar()
        with self.assertRaises(AccessError):
            Pedir.create({"adesao_id": cadastro_c.id, "conta": True}).action_enviar()
        with self.assertRaises(AccessError):
            self.pedido_c.dependente_ids.with_user(sec).action_gz_tirar_do_pedido()
        (self.pedido_c | cadastro_c).invalidate_recordset()
        self.assertEqual(self.pedido_c.estado, "pendente")
        self.assertFalse(cadastro_c.documentos_pendentes)
        self.assertFalse((self.pedido_c | cadastro_c).envio_ids)
        # Guarda: na B (dela, por cobertura) os assistentes funcionam.
        cadastro_b = self._cadastro(self.titular_b, self.vinc_b, self.emp_b)
        Pedir.with_context(allowed_company_ids=self.emp_b.ids).create(
            {"adesao_id": cadastro_b.id, "conta": True}).action_enviar()
        self.assertTrue(cadastro_b.documentos_pendentes)
        Recusar.with_context(allowed_company_ids=self.emp_b.ids).create({
            "adesao_id": self.pedido_b.id, "acao": "cancelar",
            "motivo": "A família desistiu por telefone."}).action_recusar()
        self.assertEqual(self.pedido_b.estado, "cancelada")

    def test_vinculos_contatos_whats_mkt_e_mcp_continuam_isolando(self):
        sec = self._secretaria_ab()
        vinculos = (self.vinc_a | self.vinc_b | self.vinc_c
                    | (self.pedido_a | self.pedido_b | self.pedido_c).vinculo_ids)
        Vinculo = self.env["gz.clinica.paciente.convenio"].with_user(sec)
        self.assertEqual(Vinculo.search([("id", "in", vinculos.ids)]),
                         vinculos.filtered(lambda v: v.convenio_id != self.coop_c))
        for vinculo in (self.vinc_c, self.pedido_c.vinculo_ids):
            with self.subTest(vinculo=vinculo.id), self.assertRaises(AccessError):
                vinculo.with_user(sec).read(["numero_identificacao"])
        dela = (self.titular_a | self.titular_b | self.coop_a | self.coop_b
                | (self.pedido_a | self.pedido_b).dependente_ids.partner_id)
        fora = (self.titular_c | self.coop_c | self.pedido_c.dependente_ids.partner_id
                | self.emp_c.partner_id | self.estranho)
        Partner = self.env["res.partner"].with_user(sec).with_context(active_test=False)
        self.assertEqual(Partner.search([("id", "in", (dela | fora).ids)]), dela)
        for pessoa in fora:
            with self.subTest(pessoa=pessoa.name), self.assertRaises(AccessError):
                pessoa.with_user(sec).read(["vat"])
        # Whats MKT e gateway MCP: nada, como com uma unidade (regras de grupo que negam).
        lidos = set(legiveis(self.env, sec))
        self.assertEqual(sorted(lidos - set(PERMITIDOS)), [])
        self.assertFalse(lidos & set(NEGADOS_WL + NEGADOS_MCP))
        self.assertEqual(lidos, set(legiveis(self.env, self.sec_a)),
                         "duas unidades não abrem modelo nenhum a mais que uma")
        self.env["wl.lead"].sudo().create({"name": "Lead da C", "phone": "5548999013333"})
        self.assertFalse(self.env["wl.lead"].with_user(sec).search_count([]))
        with self.assertRaises(AccessError):
            self.env["wl.campaign"].with_user(sec).create({"name": "Campanha", "body": "Oi"})

    def test_coerencia_do_responsavel_por_todos_os_lados(self):
        """A trava "uma empresa só" (AD2G, AC1 achado 4) virou coerência, conferida pelos mesmos
        lados: o usuário (empresas, grupos), o grupo (usuários, hierarquia) e a empresa
        (responsáveis, usuários) — com a mensagem do caminho certo."""
        sec = self._secretaria_ab()
        so_a = self.sec_a                                   # conferência, só a A
        comum = new_test_user(self.env, login="fc2_comum_a", groups="base.group_user",
                              company_id=self.emp_a.id, company_ids=[(6, 0, self.emp_a.ids)])
        self.emp_c.gz_adesao_responsavel_ids = [(4, comum.id)]   # sem a conferência: como antes
        Grupo = self.env["res.groups"]
        caminhos = {
            "empresa: responsável sem a unidade": lambda: self.emp_c.write(
                {"gz_adesao_responsavel_ids": [(4, so_a.id)]}),
            "Definições: responsável sem a unidade": lambda: self.env["res.config.settings"]
            .with_company(self.emp_c).create({"gz_adesao_responsavel_ids": [(4, so_a.id)]}),
            "usuário: tira a unidade de que é responsável": lambda: sec.write(
                {"company_ids": [(3, self.emp_b.id)]}),
            "empresa: tira o responsável dos usuários": lambda: self.emp_b.write(
                {"user_ids": [(3, sec.id)]}),
            "usuário: ganha a conferência": lambda: comum.write(
                {"group_ids": [(4, self.grupo.id)]}),
            "grupo.write(user_ids)": lambda: self.grupo.write({"user_ids": [(4, comum.id)]}),
            "grupo.write(all_user_ids)": lambda: self.grupo.write(
                {"all_user_ids": [(4, comum.id)]}),
            "grupo novo que implica": lambda: Grupo.create({
                "name": "FC2 implica a conferência", "implied_ids": [(4, self.grupo.id)],
                "user_ids": [(4, comum.id)]}),
            "grupo passa a implicar": lambda: Grupo.create({
                "name": "FC2 equipe", "user_ids": [(4, comum.id)]}).write(
                {"implied_ids": [(4, self.grupo.id)]}),
        }
        for nome, caminho in caminhos.items():
            with self.subTest(caminho=nome):
                with self.assertRaisesRegex(ValidationError, "não tem .* em Empresas permitidas") \
                        as erro, self.env.cr.savepoint():
                    caminho()
                    self.env.flush_all()
                self.assertIn("Definições → Contratos → Autoatendimento do convênio",
                              str(erro.exception))
        self.env.invalidate_all()
        self.assertEqual(sec.company_ids, self.emp_a | self.emp_b)
        self.assertNotIn(so_a, self.emp_c.gz_adesao_responsavel_ids)
        self.assertNotIn(self.grupo, comum.all_group_ids)
        # O caminho certo: primeiro a unidade no usuário, depois responsável.
        so_a.write({"company_ids": [(4, self.emp_c.id)]})
        self.emp_c.write({"gz_adesao_responsavel_ids": [(4, so_a.id)]})
        self.assertIn(so_a, self.emp_c.gz_adesao_responsavel_ids)
        # Guardas: várias unidades na conferência (antes recusado), também pelo grupo e pela
        # empresa; o administrador com a conferência; a recepção responsável como sempre.
        tres = new_test_user(self.env, login="fc2_conf_tres", groups="base.group_user",
                             company_id=self.emp_a.id,
                             company_ids=[(6, 0, (self.emp_a | self.emp_b | self.emp_c).ids)])
        self.grupo.write({"user_ids": [(4, tres.id)]})
        self.assertIn(self.grupo, tres.all_group_ids)
        self.env["res.company"].create({"name": "Unidade D (FC2)", "user_ids": [(4, so_a.id)]})
        new_test_user(self.env, login="fc2_admin_duas", company_id=self.emp_a.id,
                      groups="base.group_system,gz_clinica_adesao.group_conferencia",
                      company_ids=[(6, 0, (self.emp_a | self.emp_b).ids)])
        self.emp_c.write({"gz_adesao_responsavel_ids": [(4, self.recep_a.id)]})


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fc2")
class TestC1ConferenciaUnidadesRpc(HttpCase, _CenarioTres):
    """A4 pelas portas de fora: `call_kw`/`call_button` como o cliente web e o download do termo,
    com a secretária de A+B e a unidade C fora."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        # Como em test_isolamento: o registro de RPC do gz_mcp abre cursor de escrita.
        cls.set_registry_readonly_mode(False)
        cls._montar_tres()
        cls.pedido_b2 = cls._pedido(cls.titular_b, cls.vinc_b, cls.emp_b, ["Bia Rpc Lima"],
                                    termo="assinado")
        cls.pedido_c2 = cls._pedido(cls.titular_c, cls.vinc_c, cls.emp_c, ["Cris Rpc Lima"],
                                    termo="assinado")
        cls.termo_vinc_b = cls._termo_adesao(cls.vinc_b, cls.emp_b)
        cls.termo_vinc_c = cls._termo_adesao(cls.vinc_c, cls.emp_c)

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()

    def _rpc(self, rota, modelo, metodo, args, kwargs=None):
        return self.make_jsonrpc_request("/web/dataset/%s/%s/%s" % (rota, modelo, metodo), {
            "model": modelo, "method": metodo, "args": args, "kwargs": kwargs or {}})

    def test_secretaria_de_duas_unidades_por_rpc(self):
        sec = self._secretaria_ab()
        self.env.flush_all()
        self.authenticate(sec.login, sec.login)
        ab = {"context": {"allowed_company_ids": (self.emp_a | self.emp_b).ids}}
        todos = (self.pedido_a | self.pedido_b | self.pedido_c | self.pedido_b2 | self.pedido_c2)
        achados = self._rpc("call_kw", "gz.clinica.adesao", "search_read",
                            [[("id", "in", todos.ids)]], dict(ab, fields=["name"]))
        self.assertEqual({r["id"] for r in achados},
                         set((self.pedido_a | self.pedido_b | self.pedido_b2).ids))
        abc = {"context": {"allowed_company_ids": (self.emp_a | self.emp_b | self.emp_c).ids}}
        chamadas = [
            ("call_kw", "gz.clinica.adesao", "web_read", [self.pedido_c.ids],
             dict(ab, specification={"name": {}, "cpf": {}})),
            ("call_kw", "gz.clinica.adesao", "search_read", [[("id", "in", todos.ids)]],
             dict(abc, fields=["name"])),
            ("call_button", "gz.clinica.adesao", "action_aprovar", [self.pedido_c.ids], ab),
            ("call_button", "gz.clinica.adesao.dependente", "action_gz_tirar_do_pedido",
             [self.pedido_c.dependente_ids.ids], ab),
        ]
        # O assistente nasce (transitório, só dela) e barra no botão, antes de qualquer `sudo`.
        for acao in ("recusar", "cancelar"):
            assistente = self._rpc("call_kw", "gz.clinica.adesao.recusar", "create", [{
                "adesao_id": self.pedido_c.id, "acao": acao,
                "motivo": "Encerrado por RPC, pela outra unidade."}], ab)
            chamadas.append(("call_button", "gz.clinica.adesao.recusar", "action_recusar",
                             [[assistente]], ab))
        for rota, modelo, metodo, args, kwargs in chamadas:
            with self.subTest(metodo=metodo, modelo=modelo):
                with self.assertRaises(JsonRpcException) as erro:
                    self._rpc(rota, modelo, metodo, args, kwargs)
                self.assertEqual(str(erro.exception), "odoo.exceptions.AccessError")
        # Guarda: a da B, dela por cobertura, aprova pelo botão.
        self._rpc("call_button", "gz.clinica.adesao", "action_aprovar", [self.pedido_b.ids],
                  {"context": {"allowed_company_ids": self.emp_b.ids}})
        self.env.invalidate_all()
        self.assertEqual(self.pedido_b.estado, "concluida")
        self.assertEqual(self.pedido_c.estado, "pendente")
        self.assertFalse(self.pedido_c.envio_ids)

    def test_download_do_termo_por_unidade(self):
        sec = self._secretaria_ab()
        self.env.flush_all()
        self.authenticate(sec.login, sec.login)
        termo_b, termo_c = self.pedido_b2.contrato_id, self.pedido_c2.contrato_id
        resposta = self.url_open("/gz/adesao/%d/termo/%d" % (self.pedido_b2.id, termo_b.id))
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.content, self.pdfs[termo_b.id])
        for url in ("/gz/adesao/%d/termo/%d" % (self.pedido_c2.id, termo_c.id),
                    "/gz/adesao/%d/termo/%d" % (self.pedido_b2.id, termo_c.id)):
            with self.subTest(url=url):
                self.assertEqual(self.url_open(url).status_code, 404)
        self.assertFalse(termo_c.request_id.log_ids.filtered(lambda l: l.acao == "baixado"))
        # O termo do vínculo (gz_contratos_clinica): o da C, não.
        self.assertEqual(self.url_open("/gz/termo/%d/pdf" % self.vinc_c.id).status_code, 403)
        self.assertEqual(self.url_open("/gz/termo/%d/pdf" % self.vinc_b.id).status_code, 200)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fc2")
class TestC1Aprovar(GzClinicaTestCase, _CenarioTres):
    """A2, B1 e M9."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_tres()

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()

    def _com_conferencia(self, nomes_ok=("Bruna Conferência Lima",)):
        """S04: um dependente que entra e o Davi, que já é dependente de OUTRA família (o CPF tem
        cadastro): a linha dele vai para "Conferir na recepção", sem vínculo."""
        hoje = fields.Date.context_today(self.env["res.partner"])
        outro = self.env["res.partner"].create({
            "name": "Otávio Outra Família", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("712348802"),
            "phone": "+55 48 99908-0802"})
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        Vinculo.create({"paciente_id": outro.id, "convenio_id": self.coop_a.id,
                        "numero_identificacao": "UC-FC2-OUTRA",
                        "data_adesao": hoje - relativedelta(months=3)})
        davi = self.env["res.partner"].create({
            "name": "Davi Outra Família", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("712348801")})
        Vinculo.create({"paciente_id": davi.id, "convenio_id": self.coop_a.id,
                        "tipo_titularidade": "dependente", "titular_id": outro.id,
                        "numero_identificacao": "UC-FC2-OUTRA"})
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, list(nomes_ok))
        self.env["gz.clinica.adesao.dependente"].sudo().create({
            "adesao_id": pedido.id, "nome": "Davi Conferência Lima", "cpf": so_digitos(davi.vat),
            "data_nascimento": fields.Date.today().replace(year=2014), "parentesco": "filho",
            "situacao": "conferencia",
            "motivo": "Já existe um paciente com este CPF: a recepção confere antes de ligar à "
                      "família."})
        return pedido, davi

    # ── A2 ──────────────────────────────────────────────────────────────────────
    def test_aprovar_recusa_com_alguem_em_conferir_na_recepcao(self):
        pedido, _davi = self._com_conferencia()
        with self.assertRaisesRegex(UserError, "Davi Conferência Lima") as erro:
            pedido.with_user(self.sec_a).action_aprovar()
        texto = str(erro.exception)
        self.assertIn("Tirar do pedido", texto)
        self.assertIn("a recepção liga o cadastro existente", texto)
        self.assertIn("encerre o pedido", texto)
        pedido.invalidate_recordset()
        self.assertEqual(pedido.estado, "pendente")
        self.assertTrue(pedido.vinculo_ids.aguardando_aprovacao, "a Bruna continua aguardando")
        self.assertFalse(pedido.vinculo_ids.ativo)
        self.assertFalse(pedido.envio_ids.filtered(lambda e: e.momento == "aprovado"))

    def test_tirar_do_pedido_e_aprovar_registra_quem_ficou_de_fora(self):
        pedido, davi = self._com_conferencia()
        # O botão está na linha da aba Dependentes, também no formulário só leitura dela.
        arch = pedido.with_user(self.sec_a).get_views([(False, "form")])["views"]["form"]["arch"]
        self.assertIn('name="action_gz_tirar_do_pedido"', arch)
        davi_linha = pedido.dependente_ids.filtered(lambda l: l.situacao == "conferencia")
        davi_linha.with_user(self.sec_a).action_gz_tirar_do_pedido()
        self.assertEqual(davi_linha.situacao, "removido")
        self.assertTrue(davi_linha.tirado_pela_equipe)
        self.assertIn("Tirado do pedido por %s" % self.sec_a.name, davi_linha.motivo)
        self.assertEqual(dict(davi_linha._fields["situacao"].selection)["removido"],
                         "Fora do pedido")
        self.assertTrue(pedido.message_ids.filtered(
            lambda m: "tirado do pedido por" in str(m.body or "")
            and m.author_id == self.sec_a.partner_id))
        pedido.with_user(self.sec_a).action_aprovar()
        self.assertEqual(pedido.estado, "concluida")
        self.assertTrue(pedido.vinculo_ids.ativo, "a Bruna entra")
        self.assertTrue(davi.active, "o cadastro do Davi (da outra família) não é tocado")
        nota = pedido.message_ids.filtered(lambda m: "aprovado por" in str(m.body or ""))
        self.assertIn("Ficou de fora (tirado do pedido): Davi Conferência Lima", str(nota.body))
        self.assertEqual(pedido._gz_frase_fora_do_pedido(),
                         "Davi ficou de fora deste pedido: a recepção explica e ajuda a resolver. ")
        self.assertTrue(pedido.envio_ids.filtered(lambda e: e.momento == "aprovado"))
        # Quem o associado removeu não é "de fora": ele sabe.
        outro = self._pedido(self.titular_a, self.vinc_a, self.emp_a,
                             ["Ana Conferência Lima", "Rui Conferência Lima"])
        outro.dependente_ids[1:].sudo()._gz_descartar("Removido pelo associado em hoje.")
        self.assertEqual(outro._gz_frase_fora_do_pedido(), "")
        # Só a linha a resolver sai por aqui; pedido encerrado, nada.
        with self.assertRaisesRegex(UserError, "Conferir na recepção"):
            outro.dependente_ids[:1].with_user(self.sec_a).action_gz_tirar_do_pedido()

    def test_sem_ninguem_para_incluir_nao_aprova_vazio(self):
        pedido, _davi = self._com_conferencia(nomes_ok=())
        pedido.dependente_ids.with_user(self.sec_a).action_gz_tirar_do_pedido()
        with self.assertRaisesRegex(UserError, "Ninguém deste pedido entra na família"):
            pedido.with_user(self.sec_a).action_aprovar()
        self.assertEqual(pedido.estado, "pendente")

    def test_quem_a_recepcao_ligou_a_familia_entra_como_incluido(self):
        pedido, davi = self._com_conferencia()
        # A recepção resolve no gz_clinica: o Davi muda para a família do titular A.
        self.env["gz.clinica.paciente.convenio"].search(
            [("paciente_id", "=", davi.id)]).write({"titular_id": self.titular_a.id})
        pedido.with_user(self.sec_a).action_aprovar()
        linha = pedido.dependente_ids.filtered(lambda l: l.nome == "Davi Conferência Lima")
        self.assertEqual(linha.situacao, "incluido")
        self.assertEqual(linha.partner_id, davi)
        self.assertEqual(linha.vinculo_id.titular_id, self.titular_a)
        nota = pedido.message_ids.filtered(lambda m: "aprovado por" in str(m.body or ""))
        self.assertIn("Já estava na família", str(nota.body))

    def test_familia_que_recomeca_reativa_o_cadastro_arquivado(self):
        """S22: encerrado (trocou de celular) e refeito com a mesma filha (com CPF)."""
        primeiro = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Gina Gama Filha"])
        gina, vinculo = primeiro.dependente_ids.partner_id, primeiro.vinculo_ids
        cpf = so_digitos(primeiro.dependente_ids.cpf)
        self.env["gz.clinica.adesao.recusar"].with_user(self.sec_a).create({
            "adesao_id": primeiro.id, "acao": "cancelar", "avisar": False,
            "motivo": "Trocou de celular, vai refazer pelo site."}).action_recusar()
        self.assertFalse(gina.active, "decisão 6: arquivada com o CPF")
        Indicacao = self.env["gz.clinica.indicacao"].sudo().with_context(active_test=False)
        self.assertEqual(Indicacao.search([("indicado_id", "=", gina.id)]).estado, "cancelada")
        # Integração (INTC1) com a A5 da FC1: um pedido aberto por CPF — o pedido do cenário da
        # mesma titular (`pedido_a`, aberto) terminou antes de ela recomeçar, como no S22.
        self.pedido_a.sudo().estado = "concluida"

        segundo = self._pedido(self.titular_a, self.vinc_a, self.emp_a, estado="identificada")
        with patch(ENVIAR_TERMO, return_value=None):
            segundo._gz_incluir([{
                "nome": "Gina Gama Filha", "cpf": cpf, "data_nascimento": "2010-10-10",
                "parentesco": "filho", "sexo": "F", "telefone": False, "email": False,
                "foto": False}])
        linha = segundo.dependente_ids
        self.assertEqual(linha.situacao, "aguardando", linha.motivo)
        self.assertEqual(linha.partner_id, gina, "o MESMO cadastro, nenhum novo")
        self.assertTrue(gina.active)
        self.assertEqual(linha.vinculo_id, vinculo)
        self.assertTrue(vinculo.aguardando_aprovacao)
        self.assertFalse(vinculo.ativo)
        self.assertIn(vinculo, segundo.vinculo_ids)
        self.assertEqual(Indicacao.search([("indicado_id", "=", gina.id)]).estado, "registrada")
        self.assertTrue(segundo.message_ids.filtered(lambda m: "desarquivado" in str(m.body or "")))
        self.assertEqual(self.env["res.partner"].with_context(active_test=False).search_count(
            [("name", "=", "Gina Gama Filha")]), 1)
        # A aprovação inclui (o termo, simulado como assinado).
        segundo.sudo().write({"estado": "pendente", "contrato_id": False,
                              "termo_ids": [(5, 0, 0)]})
        simular_termo_assinado(segundo)   # Q59: aprova com o termo assinado
        segundo.with_user(self.sec_a).action_aprovar()
        self.assertEqual(segundo.estado, "concluida")
        self.assertTrue(vinculo.ativo)
        self.assertEqual(linha.situacao, "incluido")

    def _cadastro_errado_cancelado(self):
        """29/10/2026 (AUT/2026/00247 → 00249), na ordem da produção: o titular digitado ERRADO
        (nome trocado, CPF do titular de verdade) entra com a filha; o pedido é encerrado (os dois
        arquivados); SÓ DEPOIS o titular certo se cadastra com o mesmo CPF. Devolve
        (filha, vínculo dela, CPF dela, titular certo, vínculo do titular certo)."""
        cpf_titular = _cpf("712345678")
        errado = self.env["res.partner"].create({
            "name": "Nome Trocado Errado", "is_paciente": False, "vat": cpf_titular,
            "data_nascimento": NASCIMENTO_ADULTO,
            "phone": "+55 48 99977-0099"})
        vinc_errado = self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": errado.id, "convenio_id": self.vinc_a.convenio_id.id,
            "numero_identificacao": "UC-ERRADO-1", "data_adesao": self.vinc_a.data_adesao,
            "ativo": False})                     # cadastro novo: nunca chegou a ser aprovado
        primeiro = self._pedido(errado, vinc_errado, self.emp_a, ["Rita Dependente Certa"])
        rita, vinculo = primeiro.dependente_ids.partner_id, primeiro.vinculo_ids
        cpf = so_digitos(primeiro.dependente_ids.cpf)
        primeiro.with_context(gz_motivo="Dados errados.", gz_avisar=False).action_cancelar()
        errado.active = False
        self.assertFalse(rita.active)
        certo = self.env["res.partner"].create({
            "name": "Titular Certo Mesmo Cpf", "is_paciente": False, "vat": cpf_titular,
            "data_nascimento": NASCIMENTO_ADULTO,
            "phone": "+55 48 99977-0099"})
        vinc_certo = self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": certo.id, "convenio_id": self.vinc_a.convenio_id.id,
            "numero_identificacao": "UC-CERTO-1", "data_adesao": self.vinc_a.data_adesao})
        return rita, vinculo, cpf, certo, vinc_certo

    def _incluir(self, pedido, cpf, nome="Rita Dependente Certa"):
        with patch(ENVIAR_TERMO, return_value=None):
            pedido._gz_incluir([{
                "nome": nome, "cpf": cpf, "data_nascimento": "2012-02-02", "parentesco": "filho",
                "sexo": "F", "telefone": False, "email": False, "foto": False}])

    def test_titular_errado_do_mesmo_cpf_reativa_o_dependente_no_titular_certo(self):
        rita, vinculo, cpf, certo, vinc_certo = self._cadastro_errado_cancelado()
        segundo = self._pedido(certo, vinc_certo, self.emp_a, estado="identificada")
        self._incluir(segundo, cpf)
        linha = segundo.dependente_ids
        self.assertEqual(linha.situacao, "aguardando", linha.motivo)
        self.assertEqual(linha.partner_id, rita, "o MESMO cadastro, nenhum novo")
        self.assertTrue(rita.active)
        self.assertEqual(vinculo.titular_id, certo, "passa para o titular CERTO")
        self.assertEqual(vinculo.numero_identificacao, "UC-CERTO-1", "com a UC dele")
        self.assertTrue(vinculo.aguardando_aprovacao)

    def test_pedido_ja_parado_na_conferencia_destrava_ao_aprovar(self):
        """O AUT/2026/00249: a linha caiu em "Conferir na recepção" antes da regra pelo CPF —
        Aprovar reavalia e inclui, sem ninguém mexer em dado."""
        rita, vinculo, cpf, certo, vinc_certo = self._cadastro_errado_cancelado()
        segundo = self._pedido(certo, vinc_certo, self.emp_a, estado="identificada")
        with patch.object(type(segundo), "_gz_titulares_pelo_cpf",
                          lambda pedido: pedido.sudo().titular_id):
            self._incluir(segundo, cpf, nome="Rita Dependente Certa Santos")
        linha = segundo.dependente_ids
        self.assertEqual(linha.situacao, "conferencia", "a regra antiga travava")
        segundo.sudo().write({"estado": "pendente", "contrato_id": False, "termo_ids": [(5, 0, 0)]})
        simular_termo_assinado(segundo)   # Q59: aprova com o termo assinado
        segundo.with_user(self.sec_a).action_aprovar()
        self.assertEqual(segundo.estado, "concluida")
        self.assertEqual(linha.situacao, "incluido")
        self.assertEqual(linha.partner_id, rita)
        self.assertEqual(rita.name, "Rita Dependente Certa Santos", "o nome certo, do pedido novo")
        self.assertTrue(vinculo.ativo)
        self.assertEqual(vinculo.titular_id, certo)

    def test_arquivado_por_pedido_de_outro_titular_continua_na_conferencia(self):
        """Guarda: só o pedido encerrado do MESMO titular devolve o cadastro."""
        primeiro = self._pedido(self.titular_b, self.vinc_b, self.emp_b, ["Hana Outra Familia"])
        cpf = so_digitos(primeiro.dependente_ids.cpf)
        primeiro.with_context(gz_motivo="Desistiu.", gz_avisar=False).action_cancelar()
        self.assertFalse(primeiro.dependente_ids.partner_id.active)
        self.pedido_a.sudo().estado = "concluida"    # A5 (FC1): um pedido aberto por CPF
        segundo = self._pedido(self.titular_a, self.vinc_a, self.emp_a, estado="identificada")
        with patch(ENVIAR_TERMO, return_value=None):
            segundo._gz_incluir([{
                "nome": "Hana Outra Familia", "cpf": cpf, "data_nascimento": "2012-02-02",
                "parentesco": "filho", "sexo": "F", "telefone": False, "email": False,
                "foto": False}])
        self.assertEqual(segundo.dependente_ids.situacao, "conferencia")
        self.assertFalse(primeiro.dependente_ids.partner_id.active)

    # ── B1 ──────────────────────────────────────────────────────────────────────
    def _com_aviso(self, nomes):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, nomes)
        pedido.sudo().aviso_falhou = True
        pedido.sudo().activity_schedule(
            "mail.mail_activity_data_todo", user_id=self.recep_a.id,
            summary="Ligar: WhatsApp não entregue — Recebido: número sem WhatsApp")
        return pedido

    def test_aprovar_e_encerrar_apagam_o_aviso_e_fecham_o_ligar(self):
        aprovar = self._com_aviso(["Ana Conferência Lima"])
        aprovar.with_user(self.sec_a).action_aprovar()
        self.assertFalse(aprovar.aviso_falhou)
        self.assertFalse(aprovar.activity_ids, "a tarefa Ligar se encerra")
        self.assertTrue(aprovar.message_ids.filtered(
            lambda m: "aviso de mensagem não entregue foi encerrado" in str(m.body or "")))
        encerrar = self._com_aviso(["Bia Conferência Lima"])
        self.env["gz.clinica.adesao.recusar"].with_user(self.sec_a).create({
            "adesao_id": encerrar.id, "acao": "cancelar",
            "motivo": "A família desistiu do pedido por telefone."}).action_recusar()
        self.assertFalse(encerrar.aviso_falhou)
        self.assertFalse(encerrar.activity_ids)
        nao_aviso = self.env["gz.clinica.adesao"].with_context(active_test=False).search(
            [("aviso_falhou", "=", True), ("id", "in", (aprovar | encerrar).ids)])
        self.assertFalse(nao_aviso, "o filtro Aviso não entregue não lista pedido terminado")

    def test_migracao_apaga_o_aviso_dos_terminados_e_so_lista_o_responsavel_incoerente(self):
        """`post-30-c1-conferencia.py`: B1 para os pedidos terminados ANTES desta versão (fica
        onde a mensagem do fim não chegou) e A4 só no log (empresa de usuário é permissão: do
        dono, na tela)."""
        concluido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Lia Migração Lima"])
        sem_fim = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Rui Migração Lima"])
        aberto = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Gil Migração Lima"])
        concluido.sudo().write({"estado": "concluida", "aviso_falhou": True})
        sem_fim.sudo().write({"estado": "cancelada", "aviso_falhou": True})
        sem_fim._gz_avisar("cancelado", contexto={"motivo": "A família desistiu."}).sudo().write(
            {"estado": "falhou"})
        aberto.sudo().aviso_falhou = True
        # A configuração antiga incoerente (S15): a secretária da A posta como responsável da B.
        self.env.flush_all()
        self.env.cr.execute("INSERT INTO gz_adesao_resp_company_rel (company_id, user_id) "
                            "VALUES (%s, %s)", (self.emp_b.id, self.sec_a.id))
        self.env.invalidate_all()
        migracao = importlib.util.spec_from_file_location("gz_adesao_fc2_post_30", MIGRACAO)
        modulo = importlib.util.module_from_spec(migracao)
        migracao.loader.exec_module(modulo)
        with self.assertLogs("odoo.addons.gz_clinica_adesao.migracao", "INFO") as logs:
            modulo.migrate(self.env.cr, "19.0.5.9.0")
        self.env.invalidate_all()
        self.assertFalse(concluido.aviso_falhou, "terminado: o aviso sai")
        self.assertTrue(sem_fim.aviso_falhou, "a mensagem do encerramento não chegou: fica")
        self.assertTrue(aberto.aviso_falhou, "pedido em andamento: não é da migração")
        self.assertTrue([linha for linha in logs.output if "WARNING" in linha
                         and self.sec_a.login in linha and self.emp_b.name in linha])
        self.assertEqual(self.sec_a.company_ids, self.emp_a, "nada de permissão pela migração")
        with self.assertLogs("odoo.addons.gz_clinica_adesao.migracao", "INFO") as logs:
            modulo.migrate(self.env.cr, "19.0.5.9.0")
        self.assertIn("apagado em 0 pedido(s)", "\n".join(logs.output), "idempotente")

    # ── M9 ──────────────────────────────────────────────────────────────────────
    def test_gestor_e_admin_sem_recepcao_recusam_encerram_e_pedem_documento(self):
        """S16: a unidade sem responsável manda tudo ao admin, e o dono sem o papel Recepção
        tomava AccessError ao criar o assistente."""
        usuarios = {
            "gestor": new_test_user(self.env, login="fc2_gestor_a",
                                    groups="base.group_user,gz_clinica.group_gestor",
                                    company_id=self.emp_a.id, company_ids=[(6, 0, self.emp_a.ids)]),
            "admin": new_test_user(self.env, login="fc2_admin_a",
                                   groups="base.group_user,base.group_system",
                                   company_id=self.emp_a.id, company_ids=[(6, 0, self.emp_a.ids)]),
        }
        for papel, usuario in usuarios.items():
            with self.subTest(papel=papel):
                self.assertFalse(usuario.has_group("gz_clinica.group_recepcao"))
                Recusar = self.env["gz.clinica.adesao.recusar"].with_user(usuario)
                for acao in ("recusar", "cancelar"):
                    pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a,
                                          ["%s %s Lima" % (papel.capitalize(), acao.capitalize())])
                    Recusar.with_context(active_id=pedido.id, default_acao=acao).create(
                        {"motivo": "O documento enviado não confere com o CPF."}).action_recusar()
                    self.assertEqual(pedido.estado, "cancelada")
                    self.assertTrue(pedido.envio_ids.filtered(
                        lambda e: e.momento == ("recusado" if acao == "recusar" else "cancelado")))
                cadastro = self._cadastro(self.titular_a, self.vinc_a, self.emp_a)
                self.env["gz.clinica.adesao.pedir.documento"].with_user(usuario).with_context(
                    active_id=cadastro.id).create({"observacao": "A conta veio cortada."}
                                                  ).action_enviar()
                self.assertTrue(cadastro.documentos_pendentes)
                # Guarda: a regra por empresa continua barrando a outra unidade.
                with self.assertRaises(AccessError):
                    Recusar.create({"adesao_id": self.pedido_c.id, "acao": "cancelar",
                                    "motivo": "Encerrado pela outra unidade."}).action_recusar()
        self.assertEqual(self.pedido_c.estado, "pendente")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fc2")
class TestC1WhatsappDaEquipe(GzClinicaTestCase):
    """M8: o WhatsApp à equipe no expediente do calendário da unidade, nunca no sábado."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        presencas = []
        for dia in "01234":
            presencas += [(0, 0, {"name": "Manhã %s" % dia, "dayofweek": dia, "hour_from": 8,
                                  "hour_to": 12, "day_period": "morning"}),
                          (0, 0, {"name": "Tarde %s" % dia, "dayofweek": dia, "hour_from": 13,
                                  "hour_to": 17, "day_period": "afternoon"})]
        # Calendário gravado em UTC de propósito: o expediente vale na hora da UNIDADE.
        cls.calendario = cls.env["resource.calendar"].create({
            "name": "Expediente FC2", "tz": "UTC", "attendance_ids": presencas})
        cls.unidade = cls.env["res.company"].create({
            "name": "Unidade Expediente (FC2)", "resource_calendar_id": cls.calendario.id,
            "gz_adesao_janela_inicio": 8.0, "gz_adesao_janela_fim": 20.0,
            "gz_adesao_horario_comercial": True})
        cls.unidade.partner_id.tz = "America/Sao_Paulo"

    @staticmethod
    def _utc(dia, hora, minuto=0):
        """dd/10/2026 hh:mm em São Paulo (UTC−3), em UTC sem fuso."""
        return datetime(2026, 10, dia, hora, minuto) + timedelta(hours=3)

    def test_whatsapp_da_equipe_no_expediente_da_unidade(self):
        unidade = self.unidade
        sabado = self._utc(17, 12)                     # sábado, 12h
        segunda = self._utc(19, 8)
        self.assertFalse(unidade._gz_adesao_fora_da_janela(sabado),
                         "ao associado, a janela de sempre (inalterada)")
        casos = {
            "sábado 12h → segunda 8h": (sabado, segunda),
            "segunda 10h → agora": (self._utc(19, 10), False),
            "segunda 12h30 (almoço) → 13h": (self._utc(19, 12, 30), self._utc(19, 13)),
            "segunda 17h30 → terça 8h": (self._utc(19, 17, 30), self._utc(20, 8)),
            "sexta 19h → segunda 8h": (self._utc(16, 19), segunda),
        }
        for nome, (agora, esperado) in casos.items():
            with self.subTest(caso=nome):
                self.assertEqual(unidade._gz_adesao_fora_do_expediente(agora), esperado)
        # Feriado cadastrado no calendário: segunda fora → terça.
        self.env["resource.calendar.leaves"].create({
            "name": "Feriado FC2", "calendar_id": self.calendario.id,
            "date_from": self._utc(19, 0), "date_to": self._utc(19, 23, 59)})
        self.assertEqual(unidade._gz_adesao_fora_do_expediente(sabado), self._utc(20, 8))
        # A janela também manda: começando às 9h, a segunda abre às 9h.
        unidade.gz_adesao_janela_inicio = 9.0
        self.assertEqual(unidade._gz_adesao_fora_do_expediente(self._utc(20, 8)), self._utc(20, 9))
        # "Contar só horário comercial" desligado ou sem calendário: só a janela, como antes.
        unidade.gz_adesao_horario_comercial = False
        self.assertFalse(unidade._gz_adesao_fora_do_expediente(sabado))
        unidade.write({"gz_adesao_horario_comercial": True, "resource_calendar_id": False})
        self.assertFalse(unidade._gz_adesao_fora_do_expediente(sabado))


# ── Integração (INTC1, A.4): o gancho da FC2 no ponto único da fila da FC3 (`mensagens.py`:
# `_fora_da_janela` e `frase_dependentes`). Etiqueta da integradora: o conjunto vermelho da FC2
# (sobre `c1_base`) continua o mesmo.
@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_intc1")
class TestC1IntegracaoMensagens(GzClinicaTestCase, _CenarioTres):
    """A2 (mensagem "aprovado" diz quem ficou de fora) e M8 (WhatsApp à equipe no expediente)
    pela fila de verdade — dependem do gancho em `mensagens.py`."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_tres()

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()

    def test_aprovado_diz_quem_ficou_de_fora(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Bruna Conferência Lima"])
        linha = self.env["gz.clinica.adesao.dependente"].sudo().create({
            "adesao_id": pedido.id, "nome": "Davi Conferência Lima", "cpf": "71234880100",
            "data_nascimento": "2014-01-01", "parentesco": "filho", "situacao": "conferencia",
            "motivo": "Já existe um paciente com este CPF."})
        linha.with_user(self.sec_a).action_gz_tirar_do_pedido()
        pedido.with_user(self.sec_a).action_aprovar()
        self.env["gz.clinica.adesao"]._cron_envios()
        [texto] = self._para(pedido)
        self.assertIn("Bruna já está no seu convênio", texto)
        self.assertIn("Davi ficou de fora deste pedido: a recepção explica e ajuda a resolver.",
                      texto)
        self.assertNotIn("CPF", texto, "nunca o motivo (pode citar o cadastro de outra família)")

    def test_whatsapp_da_equipe_no_sabado_fica_para_segunda(self):
        presencas = []
        for dia in "01234":
            presencas += [(0, 0, {"name": "Manhã %s" % dia, "dayofweek": dia, "hour_from": 8,
                                  "hour_to": 12, "day_period": "morning"}),
                          (0, 0, {"name": "Tarde %s" % dia, "dayofweek": dia, "hour_from": 13,
                                  "hour_to": 17, "day_period": "afternoon"})]
        self.emp_a.write({
            "resource_calendar_id": self.env["resource.calendar"].create(
                {"name": "Expediente FC2 integração", "tz": "UTC",
                 "attendance_ids": presencas}).id,
            "gz_adesao_janela_inicio": 8.0, "gz_adesao_janela_fim": 20.0,
            "gz_adesao_horario_comercial": True,
            "gz_adesao_responsavel_ids": [(6, 0, self.recep_a.ids)]})
        self.recep_a.partner_id.phone = "+55 48 99977-1234"
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Conferência Lima"])
        Pedido = self.env["gz.clinica.adesao"]
        with freeze_time("2026-10-17 15:00:00"):          # sábado, 12h em São Paulo
            [envio] = pedido._gz_avisar("resp_conferir", chave="resp_conferir:fc2",
                                        destinatario="responsavel")
            ao_associado = pedido._gz_avisar("em_aprovacao", chave="em_aprovacao:fc2")
            self.assertEqual(envio.proxima_em, datetime(2026, 10, 19, 11, 0), "segunda, 8h")
            Pedido._cron_envios()
            self.assertEqual(envio.estado, "pendente")
            self.assertFalse([f for f, _t, _k in self.enviados
                              if so_digitos(f).endswith("999771234")], "nada à equipe no sábado")
            self.assertEqual(ao_associado.estado, "enviado", "ao associado, nada muda")
        with freeze_time("2026-10-19 11:05:00"):          # segunda, 8h05
            Pedido._cron_envios()
            self.assertEqual(envio.estado, "enviado")

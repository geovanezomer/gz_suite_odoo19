# -*- coding: utf-8 -*-
"""A secretária FORA das telas do pedido (AC5, onda a4, 16/10/2026).

Achado 3 da auditoria independente de 16/10/2026 — pré-requisito do passo §6.2-1 (criar os usuários
das secretárias): a promessa da decisão D1 ("SÓ enxerga o autoatendimento da unidade dela") não valia
fora das superfícies do pedido. O auditor provou:

* o PORTAL lia UC, nome e "aguardando aprovação" dos vínculos da outra unidade (ACL do vínculo sem
  grupo, `gz_clinica/security/ir.model.access.csv:2`);
* a secretária da A lia os vínculos da B e o CPF (`vat`) dos dependentes da B — `res.partner` sem
  empresa é legível por todo interno (regra global do núcleo) e o vínculo não tinha regra;
* e, pelos 17 ACLs abertos a `base.group_user` do `gz_clinica`, os modelos clínicos (consentimento,
  pré-autorização, versão do prontuário, lista de espera, indicação...).

Sempre com DUAS unidades e a secretária com UMA empresa só (a A), como em `test_conferencia.py`. Quem
também tem um papel operacional (a recepção que confere) continua vendo como antes: as regras de
grupo se somam por OU (`ir_rule.py`, `_compute_domain`).
"""
import base64

from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import Form, HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase, marca_do_servidor
from odoo.addons.gz_clinica.tests.test_isolamento_acesso import (
    LIDOS_POR_TODO_INTERNO, modelos_do_gz_clinica)
from .test_conferencia import _Cenario
from odoo.addons.gz_clinica.tests.fabrica import cpf as _cpf
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO

PDF = b"%PDF-1.4\n% termo de adesao AC5\n%%EOF\n"


class _CenarioIsolamento(_Cenario):

    @classmethod
    def _montar_isolamento(cls):
        cls._montar()
        cls.pedido_a = cls._pedido(cls.titular_a, cls.vinc_a, cls.emp_a, ["Ana Isolamento Lima"])
        cls.pedido_b = cls._pedido(cls.titular_b, cls.vinc_b, cls.emp_b, ["Beto Isolamento Lima"])
        cls.estranho = cls.env["res.partner"].create({
            "name": "Paciente Sem Pedido AC5", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("712345551")})

    @classmethod
    def _termo_adesao(cls, vinculo, empresa):
        """O termo de adesão do vínculo (o que a rota `/gz/termo/<vínculo>/pdf` entrega)."""
        contrato = cls.env["gz.contrato"].with_context(
            gz_termos_desligados=marca_do_servidor(), tracking_disable=True).create({
                "tipo_id": cls.env.ref("gz_contratos_clinica.tipo_termo_adesao").id,
                "company_id": empresa.id, "vinculo_id": vinculo.id})
        contrato.with_context(gz_contrato_interno=True).write({
            "estado": "gerado", "pdf": base64.b64encode(PDF), "pdf_nome": "termo.pdf"})
        return contrato


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac5")
class TestIsolamentoConferencia(GzClinicaTestCase, _CenarioIsolamento):
    """Testes da tarefa AC5 (onda a4)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_isolamento()

    # ── Vínculos ────────────────────────────────────────────────────────────────
    def test_secretaria_nao_le_vinculo_de_outra_unidade(self):
        """O ataque do auditor (`leituras laterais`): `search_count` dos vínculos do pedido da B
        devolvia 1; o `read` do vínculo da B passava."""
        todos = (self.vinc_a | self.vinc_b | self.pedido_a.vinculo_ids | self.pedido_b.vinculo_ids)
        Vinculo = self.env["gz.clinica.paciente.convenio"].with_user(self.sec_a)
        self.assertEqual(Vinculo.search_count([("id", "in", self.pedido_b.vinculo_ids.ids)]), 0)
        self.assertEqual(Vinculo.search([("id", "in", todos.ids)]),
                         self.vinc_a | self.pedido_a.vinculo_ids)
        for vinculo in (self.vinc_b, self.pedido_b.vinculo_ids):
            with self.subTest(vinculo=vinculo.numero_identificacao), self.assertRaises(AccessError):
                vinculo.with_user(self.sec_a).read(["numero_identificacao", "aguardando_aprovacao"])

    def test_vinculo_de_convenio_valido_em_todas_as_unidades(self):
        """Convênio sem "Filial que atende" vale em todas: a secretária vê o vínculo de quem está
        num pedido da unidade dela — não o de todo mundo daquele convênio."""
        hoje = fields.Date.context_today(self.env["res.partner"])
        geral = self.env["res.partner"].create({
            "name": "Convênio Geral AC5", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 30.0, "valor_dependente": 15.0})
        self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano Geral AC5", "convenio_id": geral.id, "vigencia_inicio": "2020-01-01",
            "permanencia_meses": 12, "dependentes_max": 5, "trocas_max": 5,
            "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0})
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        pessoas = self.env["res.partner"].create([
            {"name": "Com Pedido Geral AC5", "is_paciente": True,
             "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("712345552"),
             "phone": "+55 48 99903-0003"},
            {"name": "Sem Pedido Geral AC5", "is_paciente": True,
             "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("712345553")}])
        com_pedido, sem_pedido = (Vinculo.create({
            "paciente_id": p.id, "convenio_id": geral.id, "numero_identificacao": "UC-GERAL-%d" % p.id,
            "data_adesao": hoje}) for p in pessoas)
        self._pedido(pessoas[0], com_pedido, self.emp_a)
        visiveis = Vinculo.with_user(self.sec_a).search([("id", "in", (com_pedido | sem_pedido).ids)])
        self.assertEqual(visiveis, com_pedido)

    def test_recepcao_que_tambem_confere_ve_como_antes(self):
        """Guarda do OU: a regra da conferência não restringe quem tem papel operacional."""
        dupla = new_test_user(
            self.env, login="ac5_recepcao_conferencia",
            groups="gz_clinica.group_recepcao,gz_clinica_adesao.group_conferencia",
            company_id=self.emp_a.id, company_ids=[(6, 0, self.emp_a.ids)])
        todos = self.vinc_a | self.vinc_b | self.pedido_b.vinculo_ids
        self.assertEqual(
            self.env["gz.clinica.paciente.convenio"].with_user(dupla).search(
                [("id", "in", todos.ids)]), todos)
        pessoas = self.titular_b | self.pedido_b.dependente_ids.partner_id | self.estranho
        self.assertEqual(len(pessoas.with_user(dupla).read(["vat"])), len(pessoas))

    def test_papel_de_fora_da_clinica_nao_abre_os_contatos(self):
        """Falha fechada: a "equipe" das regras é só a clínica e o admin. Criação de contatos (o
        que costuma vir no padrão de usuário novo) não devolve à secretária os contatos e vínculos
        das outras unidades."""
        com_contatos = new_test_user(
            self.env, login="ac5_conferencia_contatos",
            groups="base.group_partner_manager,gz_clinica_adesao.group_conferencia",
            company_id=self.emp_a.id, company_ids=[(6, 0, self.emp_a.ids)])
        Vinculo = self.env["gz.clinica.paciente.convenio"].with_user(com_contatos)
        self.assertFalse(Vinculo.search([("id", "in", self.vinc_b.ids)]))
        with self.assertRaises(AccessError):
            self.titular_b.with_user(com_contatos).read(["vat"])

    # ── Modelos clínicos do gz_clinica ──────────────────────────────────────────────
    def test_secretaria_nao_le_modelos_clinicos(self):
        """Varredura: para cada modelo do `gz_clinica`, ler é AccessError para a secretária, salvo
        a lista justificada (`gz_clinica/tests/test_isolamento_acesso.py`); o vínculo da lista é
        filtrado pela regra da unidade (teste acima)."""
        lidos = [nome for nome in modelos_do_gz_clinica(self.env)
                 if self.env[nome].with_user(self.sec_a).has_access("read")]
        self.assertEqual(sorted(set(lidos) - set(LIDOS_POR_TODO_INTERNO)), [])
        for nome in ("gz.clinica.consentimento", "gz.clinica.pre.autorizacao",
                     "gz.clinica.consulta.versao", "gz.clinica.lista.espera",
                     "gz.clinica.indicacao", "gz.clinica.solicitacao.cadastro"):
            with self.subTest(modelo=nome), self.assertRaises(AccessError):
                self.env[nome].with_user(self.sec_a).search([], limit=1)

    # ── Contatos ────────────────────────────────────────────────────────────────
    def test_secretaria_nao_le_cpf_de_outra_unidade(self):
        """O ataque do auditor: `read(["vat"])` dos dependentes da B devolvia o CPF."""
        outros = self.titular_b | self.pedido_b.dependente_ids.partner_id | self.estranho
        for pessoa in outros:
            with self.subTest(pessoa=pessoa.name), self.assertRaises(AccessError):
                pessoa.with_user(self.sec_a).read(["vat"])
        Partner = self.env["res.partner"].with_user(self.sec_a).with_context(active_test=False)
        for cpf in (self.titular_b.vat, self.estranho.vat):
            with self.subTest(cpf=cpf):
                self.assertFalse(Partner.search([("vat", "=", cpf)]))

    def test_secretaria_le_o_que_a_conferencia_precisa(self):
        """Guarda: a equipe interna, a unidade dela, o convênio da unidade e as pessoas dos pedidos
        e vínculos da unidade continuam legíveis — e só eles."""
        precisa = (self.titular_a | self.pedido_a.dependente_ids.partner_id | self.coop_a
                   | self.recep_a.partner_id | self.sec_a.partner_id | self.emp_a.partner_id
                   | self.env.ref("base.partner_root"))
        fora = (self.titular_b | self.pedido_b.dependente_ids.partner_id | self.estranho
                | self.coop_b | self.emp_b.partner_id)
        Partner = self.env["res.partner"].with_user(self.sec_a).with_context(active_test=False)
        self.assertEqual(Partner.search([("id", "in", (precisa | fora).ids)]), precisa)
        self.assertEqual(len(precisa.with_user(self.sec_a).read(["name", "vat", "phone"])),
                         len(precisa))
        # O pedido dela abre e o chatter funciona com a regra no lugar.
        self.env.invalidate_all()
        form = Form(self.pedido_a.with_user(self.sec_a))
        self.assertEqual(form.name, self.pedido_a.name)
        nota = self.pedido_a.with_user(self.sec_a).message_post(
            body="Conferido o documento (AC5).", message_type="comment",
            subtype_xmlid="mail.mt_note")
        self.assertEqual(nota.author_id, self.sec_a.partner_id)

    def test_quem_e_da_unidade(self):
        """O campo que a regra usa (só o admin o lê): os quatro caminhos, por unidade."""
        dependentes_b = self.pedido_b.dependente_ids.partner_id
        self.assertEqual(self.titular_a.gz_conferencia_empresa_ids, self.emp_a)
        self.assertEqual(dependentes_b.mapped("gz_conferencia_empresa_ids"), self.emp_b)
        self.assertEqual(self.emp_b.partner_id.gz_conferencia_empresa_ids, self.emp_b)
        self.assertFalse(self.estranho.gz_conferencia_empresa_ids)
        Partner = self.env["res.partner"].with_context(active_test=False)
        da_b = Partner.search([("gz_conferencia_empresa_ids", "in", self.emp_b.ids)])
        self.assertIn(self.titular_b, da_b)
        self.assertTrue(dependentes_b <= da_b)
        self.assertNotIn(self.titular_a, da_b)
        self.assertNotIn(self.estranho, da_b)
        self.assertIn(self.estranho, Partner.search(
            [("gz_conferencia_empresa_ids", "not in", self.emp_b.ids),
             ("id", "=", self.estranho.id)]))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac5")
class TestIsolamentoRpc(HttpCase, _CenarioIsolamento):
    """O mesmo, pelas portas de fora: RPC do portal e a rota do PDF do termo do vínculo."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        # RPC de leitura é rota "readonly" e o registro de RPC do gz_mcp abre cursor de escrita
        # dentro dela: o cursor de TESTE recusa e loga ERROR (ver gz_clinica/tests/
        # test_isolamento_acesso.py). Em produção o cursor novo é real.
        cls.set_registry_readonly_mode(False)
        cls._montar_isolamento()
        cls.portal = new_test_user(cls.env, login="ac5_portal_adesao", groups="base.group_portal")
        cls.termo_b = cls._termo_adesao(cls.vinc_b, cls.emp_b)

    def _rpc(self, modelo, metodo, args, kwargs=None):
        return self.make_jsonrpc_request("/web/dataset/call_kw/%s/%s" % (modelo, metodo), {
            "model": modelo, "method": metodo, "args": args, "kwargs": kwargs or {}})

    def test_portal_le_vinculo(self):
        """O ataque do auditor (`test_portal_le_vinculo`): o portal lia UC e "aguardando aprovação"
        dos vínculos da outra unidade."""
        self.authenticate(self.portal.login, self.portal.login)
        ids = (self.vinc_b | self.pedido_b.vinculo_ids).ids
        for metodo, args, kwargs in (
                ("search_read", [[("id", "in", ids)]], {"fields": ["numero_identificacao"]}),
                ("read", [ids, ["numero_identificacao", "aguardando_aprovacao", "paciente_id"]], {})):
            with self.subTest(metodo=metodo), self.assertRaises(JsonRpcException):
                self._rpc("gz.clinica.paciente.convenio", metodo, args, kwargs)
        with self.assertRaises(JsonRpcException):
            self._rpc("res.partner", "read",
                      [self.pedido_b.dependente_ids.partner_id.ids, ["vat", "name"]])

    def test_secretaria_le_vinculo_e_cpf_da_outra_unidade_por_rpc(self):
        self.authenticate(self.sec_a.login, self.sec_a.login)
        achados = self._rpc("gz.clinica.paciente.convenio", "search_read",
                            [[("id", "in", (self.vinc_b | self.pedido_b.vinculo_ids).ids)]],
                            {"fields": ["numero_identificacao"]})
        self.assertEqual(achados, [])
        with self.assertRaises(JsonRpcException):
            self._rpc("res.partner", "read", [self.pedido_b.dependente_ids.partner_id.ids, ["vat"]])

    def test_pdf_do_termo_do_vinculo_de_outra_unidade(self):
        """`/gz/termo/<vínculo>/pdf` (gz_contratos_clinica) confere só `check_access("read")` no
        vínculo: com o ACL sem grupo, portal e secretária da A baixavam o termo da B."""
        url = "/gz/termo/%d/pdf" % self.vinc_b.id
        for login in (self.portal.login, self.sec_a.login):
            with self.subTest(login=login):
                self.authenticate(login, login)
                resposta = self.url_open(url)
                self.assertNotEqual(resposta.content, PDF)
                self.assertEqual(resposta.status_code, 403)
        # Guarda: a recepção baixa como antes.
        self.authenticate(self.recep_a.login, self.recep_a.login)
        resposta = self.url_open(url)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.content, PDF)

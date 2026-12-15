# -*- coding: utf-8 -*-
"""FE3b (19/10/2026, entrega 1910a): a ponte da clínica confere o registro CRIADO (E3-1).

Os roteiros do auditor (`aud_e1x`, `e3x_06`, `e3x_07`) copiados, sem depender do módulo dele:

* (a) o E2-1 reaberto: quem só tem o grupo de assinatura, sem escrita no vínculo de um convênio da
  MFU, criava pelo RPC — com `default_res_model`, `default_res_id` e `default_gz_pela_origem` no
  contexto — um pedido "da origem" para ele; assinado pelo link, o aceite ficava "aceito";
* (b) a recepção só da FOR criava um convênio com `default_convenio_company_id` = ICA (ou com o seu
  `ir.default`), e os termos dele nasciam na ICA;
* (c) `default_envio_erro` gravava o motivo do termo não enviado.

Rodar: --test-tags gz_up_fe1
"""
import base64
from unittest.mock import patch

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from odoo.addons.gz_sign.tests.test_e1_selo_por_empresa import CasoCincoEmpresas, gz_pdf_teste
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO


@tagged("post_install", "-at_install", "gz_contratos_clinica", "gz_up_fe1")
class TestE3bPonteCriado(HttpCase, CasoCincoEmpresas):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        E = cls.empresas
        recep = ("base.group_user,gz_clinica.group_recepcao,gz_sign.group_gz_sign_user,"
                 "gz_contratos.group_gz_contrato_user")
        gestor = "base.group_user,gz_clinica.group_gestor,base.group_partner_manager"

        def usuario(login, grupos, empresas):
            return new_test_user(cls.env, login=login, groups=grupos, company_id=empresas[0].id,
                                 company_ids=[(6, 0, [e.id for e in empresas])])
        cls.sign_for = usuario("e3b_cl_sign_for", "base.group_user,gz_sign.group_gz_sign_user",
                               [E["FOR"]])
        cls.recep_for = usuario("e3b_cl_recep_for", recep, [E["FOR"]])
        cls.recep_mfu = usuario("e3b_cl_recep_mfu", recep, [E["MFU"]])
        cls.gestor = usuario("e3b_cl_gestor", gestor, [E["FOR"], E["MFU"]])
        cls.env["ir.config_parameter"].sudo().set_param("gz_termos.adesao_auto", "False")

    def setUp(self):
        super().setUp()
        Relatorio = type(self.env["ir.actions.report"])

        def falso(rel, report_ref, res_ids=None, data=None):
            return gz_pdf_teste("Termo impresso pela empresa %s" % rel.env.company.name), "pdf"
        trava = patch.object(Relatorio, "_render_qweb_pdf", falso)
        trava.start()
        self.addCleanup(trava.stop)

    def _rpc(self, model, method, args, kwargs=None):
        self.env.flush_all()
        try:
            return "ok", self.make_jsonrpc_request(
                "/web/dataset/call_kw/%s/%s" % (model, method),
                {"model": model, "method": method, "args": args, "kwargs": kwargs or {}})
        except JsonRpcException as erro:
            return "erro", str(erro)[:200]

    def _entrar(self, usuario):
        self.env.flush_all()
        self.authenticate(usuario.login, usuario.login)

    def _vinculo(self, unidade, sufixo, cpf):
        coop = self.env["res.partner"].create({
            "name": "Cooperativa %s" % sufixo, "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0,
            "convenio_company_id": unidade.id})
        self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano %s" % sufixo, "convenio_id": coop.id, "vigencia_inicio": "2020-01-01",
            "permanencia_meses": 12, "dependentes_max": 5, "trocas_max": 5,
            "trocas_periodo_meses": 12})
        titular = self.env["res.partner"].create({
            "name": "Titular %s" % sufixo, "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": cpf,
            "email": "titular.%s@example.com" % sufixo.lower(), "phone": "+55 48 99988-7766",
            "company_id": unidade.id})
        return self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": titular.id, "convenio_id": coop.id,
            "numero_identificacao": "UC-%s" % sufixo})

    def _pedido(self, empresa, contexto):
        return self._rpc("gz.sign.request", "create", [{
            "documento": base64.b64encode(gz_pdf_teste("ORIGEM PELO DEFAULT")).decode(),
            "documento_nome": "o.pdf", "assunto": "Default E3b", "company_id": empresa.id,
            "signatario_ids": [[0, 0, {"nome": "Eu Mesmo", "email": "eu.e3b@example.com"}]]}],
            {"context": contexto})

    def _assinar(self, pid):
        pedido = self.env["gz.sign.request"].sudo().browse(pid)
        pedido.action_enviar()
        pedido.signatario_ids._gz_registrar_assinatura(aceite="Eu Mesmo")
        self.env.invalidate_all()

    # ── (a) o E2-1 pelo contexto ────────────────────────────────────────
    def test_e3_1_a_aceite_pela_origem_do_contexto(self):
        E = self.empresas
        vinculo = self._vinculo(E["MFU"], "E3BA", "390.533.447-05")
        origem = {"default_res_model": vinculo._name, "default_res_id": vinculo.id}
        self._entrar(self.sign_for)
        estado, _erro = self._pedido(E["FOR"], dict(origem, default_gz_pela_origem=True))
        self.assertEqual(estado, "erro", "quem só assina criou um pedido \"da origem\" do vínculo da MFU")
        self.assertEqual(self._pedido(E["FOR"], origem)[0], "erro")
        # quem altera o vínculo (a recepção da MFU): a marca pelo contexto, não; a origem, sim, sem efeito
        self._entrar(self.recep_mfu)
        self.assertEqual(self._pedido(E["MFU"], dict(origem, default_gz_pela_origem=True))[0], "erro")
        estado, pid = self._pedido(E["MFU"], origem)
        self.assertEqual(estado, "ok", pid)
        self._assinar(pid)
        self.assertEqual((vinculo.aceite_estado, bool(vinculo.aceite_documento)), ("pendente", False),
                         "aceite registrado por um pedido com a origem do contexto")

    # ── (b) a "Filial que atende" pelo contexto e pelo ir.default ───────
    def test_e3_1_b_filial_do_convenio_criado(self):
        E = self.empresas
        convenio = {"name": "Coop default E3b", "is_company": True, "is_convenio": True,
                    "valor_mensalidade": 36.0, "valor_dependente": 18.0}
        self._entrar(self.recep_for)
        estado, _erro = self._rpc("res.partner", "create", [convenio], {"context": {
            "default_convenio_company_id": E["ICA"].id}})
        self.assertEqual(estado, "erro", "convênio \"da ICA\" criado pela recepção só da FOR")
        self.assertEqual(self._rpc("ir.default", "set", ["res.partner", "convenio_company_id",
                                                         E["ICA"].id], {"user_id": True})[0], "ok")
        estado, _erro = self._rpc("res.partner", "create", [convenio])
        self.assertEqual(estado, "erro", "filial pelo ir.default do próprio usuário")
        Parceiro = self.env["res.partner"].sudo()
        self.assertFalse(Parceiro.search([("name", "=", "Coop default E3b")]))
        # guarda: o gestor das duas unidades cria o convênio com a filial dele pelo contexto
        self._entrar(self.gestor)
        estado, novo = self._rpc("res.partner", "create", [convenio], {"context": {
            "default_convenio_company_id": E["MFU"].id}})
        self.assertEqual(estado, "ok", novo)
        self.assertEqual(Parceiro.browse(novo).convenio_company_id, E["MFU"])

    # ── (c) envio_erro pelo contexto ───────────────────────────────────
    def test_e3_1_c_envio_erro_pelo_default(self):
        E = self.empresas
        self._entrar(self.recep_mfu)
        estado, _erro = self._rpc("gz.contrato", "create", [{
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_adesao").id,
            "company_id": E["MFU"].id,
            "parte_ids": [[0, 0, {"papel": "contratante", "nome": "X E3b",
                                  "email": "x.e3b@example.com"}]]}],
            {"context": {"default_envio_erro": "INJETADO PELO DEFAULT"}})
        self.assertEqual(estado, "erro", "envio_erro gravado pelo default_ do contexto")
        self.assertFalse(self.env["gz.contrato"].sudo().search(
            [("envio_erro", "=", "INJETADO PELO DEFAULT")]))

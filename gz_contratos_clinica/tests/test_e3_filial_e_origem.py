# -*- coding: utf-8 -*-
"""FE3 (19/10/2026, entrega 1910a): a reauditoria da tag `e2` na ponte da clínica.

O roteiro do auditor de segurança (`auditoria_1610a_evidencias/e2/reproduzir/aud_e1x`) copiado,
sem depender do módulo dele:

* **E2-1 (c)** — um usuário só da FOR, só com o grupo de assinatura, criava pelo RPC um pedido
  avulso apontando para o vínculo de um convênio DA MFU; assinado pelo link, o aceite do vínculo
  ficava "aceito" por assinatura, com o documento forjado como prova (e a multa por saída
  antecipada passava a valer). O vínculo (`gz_clinica`) não tem `request_id`: o pedido dele é o que
  nasceu do fluxo dele (`gz.sign.servico`, marca `gz_pela_origem`).
* **E2-2** — a "Filial que atende" do convênio, que decide a empresa dos termos e do aceite (texto
  e selo), era gravável por uma recepcionista só da FOR: os termos seguintes do convênio da MFU
  nasciam na FOR. Agora só o Administrador da Clínica troca, só entre empresas dele, e a troca vai
  ao histórico do convênio.
* **E2-4** (parte da ponte) — `envio_erro` era gravável pela recepção; agora só o envio grava.

Rodar: --test-tags gz_up_fe1
"""
import base64
from unittest.mock import patch

from odoo.exceptions import AccessError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from odoo.addons.gz_sign.tests.test_e1_selo_por_empresa import CasoCincoEmpresas, gz_pdf_teste
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO


@tagged("post_install", "-at_install", "gz_contratos_clinica", "gz_up_fe1")
class TestE3FilialEOrigem(HttpCase, CasoCincoEmpresas):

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
        cls.sign_for = usuario("e3_cl_sign_for", "base.group_user,gz_sign.group_gz_sign_user",
                               [E["FOR"]])
        cls.interno = usuario("e3_cl_interno", "base.group_user", list(E.values()))
        cls.recep_for = usuario("e3_cl_recep_for", recep, [E["FOR"]])
        cls.recep_formfu = usuario("e3_cl_recep_formfu", recep, [E["FOR"], E["MFU"]])
        cls.recep_mfu = usuario("e3_cl_recep_mfu", recep, [E["MFU"]])
        cls.gestor_for = usuario("e3_cl_gestor_for", gestor, [E["FOR"]])
        cls.gestor = usuario("e3_cl_gestor", gestor, [E["FOR"], E["MFU"]])
        cls.env["ir.config_parameter"].sudo().set_param("gz_termos.adesao_auto", "False")

    def setUp(self):
        super().setUp()
        Relatorio = type(self.env["ir.actions.report"])

        def falso(rel, report_ref, res_ids=None, data=None):
            return gz_pdf_teste("Termo impresso pela empresa %s" % rel.env.company.name), "pdf"
        trava = patch.object(Relatorio, "_render_qweb_pdf", falso)
        trava.start()
        self.addCleanup(trava.stop)

    # ── apoio ──────────────────────────────────────────────────────────
    def _rpc(self, model, method, args, kwargs=None, botao=False):
        self.env.flush_all()
        rota = "/web/dataset/call_button" if botao else "/web/dataset/call_kw"
        try:
            return "ok", self.make_jsonrpc_request(
                "%s/%s/%s" % (rota, model, method),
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

    def _assinar(self, pid):
        pedido = self.env["gz.sign.request"].sudo().browse(pid)
        if pedido.state == "rascunho":
            pedido.action_enviar()
        for signatario in pedido.signatario_ids.filtered(lambda s: s.state != "assinado"):
            signatario._gz_registrar_assinatura(aceite=signatario.nome)
        self.env.invalidate_all()
        return pedido

    def _forjar(self, vinculo, empresa, kwargs=None):
        return self._rpc("gz.sign.request", "create", [{
            "documento": base64.b64encode(gz_pdf_teste("ORIGEM FORJADA")).decode(),
            "documento_nome": "f.pdf", "assunto": "Forjado", "company_id": empresa.id,
            "res_model": vinculo._name, "res_id": vinculo.id,
            "signatario_ids": [[0, 0, {"nome": "Eu Mesmo", "email": "eu.e3@example.com"}]]}],
            kwargs)

    # ── E2-1 (c) ────────────────────────────────────────────────────────
    def test_e2_1_c_pedido_forjado_nao_registra_o_aceite(self):
        E = self.empresas
        vinculo = self._vinculo(E["MFU"], "E3C", "390.533.447-05")
        self._entrar(self.sign_for)
        estado, _erro = self._forjar(vinculo, E["FOR"])
        self.assertEqual(estado, "erro", "usuário só da FOR apontou um pedido para o vínculo da MFU")
        # quem altera o vínculo (a recepção da MFU) cria o avulso — e ele não registra o aceite
        self._entrar(self.recep_mfu)
        estado, pid = self._forjar(vinculo, E["MFU"])
        self.assertEqual(estado, "ok", pid)
        self.assertEqual(self._assinar(pid).state, "assinado")
        self.assertEqual((vinculo.aceite_estado, bool(vinculo.aceite_documento)),
                         ("pendente", False), "aceite registrado com um documento forjado")
        # guarda: o aceite pelo botão do vínculo (o fluxo da origem) continua registrando
        estado, acao = self._rpc("gz.clinica.paciente.convenio", "action_gz_aceite_assinatura",
                                 [[vinculo.id]], botao=True)
        self.assertEqual(estado, "ok", acao)
        self._assinar(acao["res_id"])
        self.assertEqual((vinculo.aceite_estado, vinculo.aceite_metodo), ("aceito", "assinatura"))

    # ── E2-2 ────────────────────────────────────────────────────────────
    def test_e2_2_filial_que_atende_so_pelo_gestor(self):
        E = self.empresas
        vinculo = self._vinculo(E["MFU"], "E3F", "153.509.460-56")
        coop = vinculo.convenio_id
        trocar = [[coop.id], {"convenio_company_id": E["FOR"].id}]
        for usuario in (self.recep_for, self.recep_formfu, self.interno, self.sign_for,
                        self.gestor_for):
            with self.subTest(usuario=usuario.login):
                self._entrar(usuario)
                estado, _erro = self._rpc("res.partner", "write", trocar)
                self.env.invalidate_all()
                depois = coop.convenio_company_id
                coop.sudo().convenio_company_id = E["MFU"]       # cada caso parte da MFU
                self.assertEqual((estado, depois), ("erro", E["MFU"]),
                                 "a filial do convênio da MFU trocada por quem não pode")
        self.assertEqual(vinculo._gz_sign_empresa(), E["MFU"], "o aceite segue na empresa do convênio")
        with self.assertRaises(AccessError):
            self.env["res.partner"].with_user(self.recep_for).create({
                "name": "Cooperativa nova E3", "is_company": True, "is_convenio": True,
                "valor_mensalidade": 36.0, "valor_dependente": 18.0,
                "convenio_company_id": E["FOR"].id})
        # o gestor das duas troca, e a troca vai para o histórico do convênio
        self._entrar(self.gestor)
        self.assertEqual(self._rpc("res.partner", "write", trocar)[0], "ok")
        self.env.invalidate_all()
        self.assertEqual(coop.convenio_company_id, E["FOR"])
        notas = coop.message_ids.filtered(lambda m: "Filial que atende" in str(m.body or ""))
        self.assertEqual(len(notas), 1)
        self.assertIn("E1 MFU", str(notas.body))
        self.assertIn("E1 FOR", str(notas.body))
        self.assertIn(self.gestor.name, str(notas.body))
        # guarda: as outras gravações do convênio pela recepção seguem
        self._entrar(self.recep_formfu)
        self.assertEqual(self._rpc("res.partner", "write", [[coop.id], {"site": "x.example"}])[0],
                         "ok")

    # ── E2-4 (ponte): o motivo do termo não enviado é do envio ──────────
    def test_e2_4_envio_erro_so_pelo_envio(self):
        E = self.empresas
        contrato = self.env["gz.contrato"].create({
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_adesao").id,
            "company_id": E["MFU"].id,
            "parte_ids": [(0, 0, {"papel": "contratante", "nome": "Maria E3",
                                  "email": "maria.e3@example.com"})]})
        self._entrar(self.recep_mfu)
        estado, _erro = self._rpc("gz.contrato", "write", [[contrato.id], {
            "envio_erro": "Ligue para 48 99999-0000 e acesse https://falso.example/pagar"}])
        self.env.invalidate_all()
        self.assertEqual((estado, contrato.envio_erro), ("erro", False),
                         "a recepção gravou o motivo do termo não enviado")
        with self.assertRaises(AccessError):
            self.env["gz.contrato"].with_user(self.recep_mfu).create({
                "tipo_id": contrato.tipo_id.id, "company_id": E["MFU"].id,
                "envio_erro": "texto da recepção"})
        # guarda: o envio grava (sem modelo publicado, o termo não sai e o motivo fica)
        contrato.envio_pendente = True
        with patch.object(type(contrato), "action_gerar_documento", autospec=True,
                          side_effect=ValueError("sem modelo")):
            contrato._gz_termo_enviar_agora()
        self.assertEqual(contrato.envio_erro, "sem modelo")

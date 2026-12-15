# -*- coding: utf-8 -*-
"""FE2 (19/10/2026, entrega 1910a, E1-2): o aceite antigo do vínculo nasce na empresa DO CONVÊNIO.

O caso do auditor de segurança (`aud_e1x`, `t_03b`) copiado: o aceite por assinatura do vínculo
(`gz_clinica`, `action_gz_aceite_assinatura`, também pelo assistente), chamado por RPC por uma
recepcionista com a FOR ativa para um convênio da MFU, criava o pedido na FOR e selava o termo com
o e-CNPJ da FOR — a queixa do dono num caminho que ficou fora da 1910a. Agora o `gz_sign` pergunta
a empresa à origem (`_gz_sign_empresa`), e esta ponte responde com a "Filial que atende": pedido,
texto (cabeçalho) e selo da MFU — e quem não é da MFU não cria o pedido dela.

Rodar: --test-tags gz_up_fe1
"""
import base64
from unittest.mock import patch

from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from odoo.addons.gz_sign.tests.test_e1_selo_por_empresa import (
    CasoCincoEmpresas, gz_pdf_teste, gz_pyhanko_no_servidor)
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO


@tagged("post_install", "-at_install", "gz_contratos_clinica", "gz_up_fe1")
class TestE2AceiteEmpresa(HttpCase, CasoCincoEmpresas):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        E = cls.empresas
        recep = ("base.group_user,gz_clinica.group_recepcao,gz_sign.group_gz_sign_user,"
                 "gz_contratos.group_gz_contrato_user")
        cls.recep = new_test_user(cls.env, login="e2_recep_formfu", groups=recep,
                                  company_id=E["FOR"].id,
                                  company_ids=[(6, 0, [E["FOR"].id, E["MFU"].id])])
        cls.recep_for = new_test_user(cls.env, login="e2_recep_for", groups=recep,
                                      company_id=E["FOR"].id,
                                      company_ids=[(6, 0, [E["FOR"].id])])
        cls.env["ir.config_parameter"].sudo().set_param("gz_termos.adesao_auto", "False")

    def setUp(self):
        super().setUp()
        # Em teste o Odoo devolve HTML no lugar do PDF: o termo antigo vira um PDF de verdade que
        # diz com o cabeçalho de qual empresa foi impresso (a empresa ativa da impressão).
        Relatorio = type(self.env["ir.actions.report"])

        def falso(rel, report_ref, res_ids=None, data=None):
            return gz_pdf_teste("Termo antigo impresso pela empresa %s" % rel.env.company.name), "pdf"
        trava = patch.object(Relatorio, "_render_qweb_pdf", falso)
        trava.start()
        self.addCleanup(trava.stop)

    def _rpc(self, model, method, args, kwargs=None, botao=False):
        self.env.flush_all()
        rota = "/web/dataset/call_button" if botao else "/web/dataset/call_kw"
        try:
            return "ok", self.make_jsonrpc_request(
                "%s/%s/%s" % (rota, model, method),
                {"model": model, "method": method, "args": args, "kwargs": kwargs or {}})
        except JsonRpcException as erro:
            return "erro", str(erro)[:200]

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
            "email": "titular.%s@example.com" % sufixo.lower(), "phone": "+55 48 99988-7766"})
        return self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": titular.id, "convenio_id": coop.id,
            "numero_identificacao": "UC-%s" % sufixo})

    def _concluir(self, pedido):
        pedido = pedido.sudo()
        if pedido.state == "rascunho":
            pedido.action_enviar()
        for signatario in pedido.signatario_ids.filtered(lambda s: s.state != "assinado"):
            signatario._gz_registrar_assinatura(aceite=signatario.nome)
        self.env.invalidate_all()
        return pedido

    def _conferir_mfu(self, pedido, caminho):
        """Empresa e cabeçalho já; o selo fica para `_conferir_selos` (precisa do pyHanko)."""
        E = self.empresas
        self.assertEqual(pedido.company_id, E["MFU"], "%s: pedido na empresa do convênio" % caminho)
        self.assertIn(b"impresso pela empresa E1 MFU", base64.b64decode(pedido.documento),
                      "%s: o termo sai com o cabeçalho da MFU" % caminho)
        self._concluir(pedido)
        return pedido, caminho

    def _conferir_selos(self, selados):
        """O selo de cada pedido é o da MFU. A leitura do selo no PDF é do pyHanko: sem ele no
        servidor de teste, o teste PULA aqui, com o motivo — depois de provar todo o resto
        (empresa, cabeçalho, conclusão e a recusa a quem é só da FOR). F5.2, obra 2811: era a
        "falha de ambiente" `ModuleNotFoundError: pyhanko.pdf_utils`."""
        if not gz_pyhanko_no_servidor():
            self.skipTest("pyHanko não está instalado no servidor de teste: sem ele o selo não "
                          "roda e o certificado no PDF não pode ser conferido (o resto passou).")
        for pedido, caminho in selados:
            titulares = [t for _c, t, _ok in self._assinaturas_no_pdf(pedido)]
            self.assertNotIn(self.titulares["FOR"], titulares,
                             "%s: convênio da MFU selado com o certificado da FOR" % caminho)
            self.assertEqual(titulares, [self.titulares["MFU"]], caminho)

    def test_e1_2_aceite_antigo_na_empresa_do_convenio(self):
        E = self.empresas
        ativa_for = {"context": {"allowed_company_ids": [E["FOR"].id, E["MFU"].id]}}
        # 1) a recepcionista da FOR e da MFU, com a FOR ativa
        vinculo = self._vinculo(E["MFU"], "E2A", "390.533.447-05")
        self.authenticate(self.recep.login, self.recep.login)
        estado, acao = self._rpc("gz.clinica.paciente.convenio", "action_gz_aceite_assinatura",
                                 [[vinculo.id]], ativa_for, botao=True)
        self.assertEqual(estado, "ok", acao)
        selados = [self._conferir_mfu(
            self.env["gz.sign.request"].sudo().browse(acao["res_id"]), "aceite")]
        # 2) o mesmo pelo assistente
        vinculo = self._vinculo(E["MFU"], "E2B", "153.509.460-56")
        estado, wid = self._rpc("gz.clinica.aceite.wizard", "create",
                                [{"vinculo_id": vinculo.id, "metodo": "assinatura"}], ativa_for)
        self.assertEqual(estado, "ok", wid)
        wid = wid if isinstance(wid, int) else wid[0]
        estado, acao = self._rpc("gz.clinica.aceite.wizard", "action_confirmar", [[wid]],
                                 ativa_for, botao=True)
        self.assertEqual(estado, "ok", acao)
        selados.append(self._conferir_mfu(
            self.env["gz.sign.request"].sudo().browse(acao["res_id"]), "assistente"))
        # 3) quem é SÓ da FOR não cria o pedido (nem o selo) de um convênio da MFU
        vinculo = self._vinculo(E["MFU"], "E2C", "111.444.777-35")
        self.authenticate(self.recep_for.login, self.recep_for.login)
        estado, _erro = self._rpc("gz.clinica.paciente.convenio", "action_gz_aceite_assinatura",
                                  [[vinculo.id]], {"context": {"allowed_company_ids": [E["FOR"].id]}},
                                  botao=True)
        self.assertEqual(estado, "erro")
        self.assertFalse(self.env["gz.sign.request"].sudo().search([
            ("res_model", "=", "gz.clinica.paciente.convenio"), ("res_id", "=", vinculo.id)]))
        # 4) o selo da MFU nos dois primeiros (pula aqui, com o motivo, sem o pyHanko)
        self._conferir_selos(selados)

    def test_e1_2_gancho_da_empresa_do_vinculo(self):
        E = self.empresas
        vinculo = self._vinculo(E["IMB"], "E2D", "23456781350")
        self.assertEqual(vinculo._gz_sign_empresa(), E["IMB"])
        servico = self.env["gz.sign.servico"]
        self.assertEqual(servico.with_company(E["FOR"])._gz_empresa_da_origem(vinculo), E["IMB"],
                         "nunca a empresa ativa quando a origem diz qual é")
        sem_filial = self._vinculo(E["IMB"], "E2E", "23456782675")
        sem_filial.convenio_id.convenio_company_id = False
        sem_filial.paciente_id.company_id = E["ICA"]
        self.assertEqual(sem_filial._gz_sign_empresa(), E["ICA"], "sem filial: a do titular")

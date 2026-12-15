# -*- coding: utf-8 -*-
"""Tela "Assinatura registrada" do termo do convênio (06/10/2026; AD2W, 15/10/2026).

Desde a onda a2 do autoatendimento, a página de conclusão do gz_sign mostra, para termo de
ADESÃO ou de INCLUSÃO de um pedido do autoatendimento, a MESMA tela final do snippet
(`gz.clinica.adesao._gz_tela_final`), com a recepção da unidade do PEDIDO — e não mais um aviso
fixo no XML com o suporte da empresa do contrato. Qualquer outro documento segue com a tela
neutra do gz_sign.

Auditoria independente de 16/10/2026 (onda a4, AC1, achado 1): o ajudante da tela
(`gz_adesao_aviso_conclusao`) era público e fazia tudo em `sudo` — por `/web/dataset/call_kw`,
qualquer usuário portal ou a secretária de outra unidade recebia a tela do pedido (nº, nomes, final
do celular, documentos que faltam) e o bilhete que abre o envio de documentos nele.
`TestAvisoAssinaturaRpc` prova que ele não sai por RPC e que a página do gz_sign segue igual.

Rodar: --test-tags gz_adesao_aviso
"""
import base64
import json

from odoo import fields
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor

from ..models.adesao import so_digitos
from .test_conferencia import PNG, _Cenario
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

NAVEGADOR = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
                           "(KHTML, like Gecko) Chrome/129.0 Mobile Safari/537.36"}


@tagged("post_install", "-at_install", "gz_adesao_aviso", "gz_adesao_up", "gz_up_ad2w")
class TestAvisoAssinatura(TransactionCase):

    def _termo(self, efeito, codigo, empresa=None):
        empresa = empresa or self.empresa
        tipo = self.env["gz.contrato.tipo"].create(
            {"name": "Tipo %s" % codigo, "codigo": codigo, "efeito": efeito})
        modelo = self.env["gz.contrato.modelo"].create(
            {"name": "Modelo %s" % codigo, "tipo_id": tipo.id})
        versao = self.env["gz.contrato.modelo.versao"].create(
            {"modelo_id": modelo.id, "corpo": "<p>Termo</p>"})
        versao.action_publicar()
        tipo.modelo_id = modelo
        contrato = self.env["gz.contrato"].create({
            "tipo_id": tipo.id, "company_id": empresa.id,
            "parte_ids": [(0, 0, {"papel": "contratante", "nome": "Ana",
                                  "email": "ana@teste.com"})]})
        pedido = self.env["gz.sign.request"].create({
            "documento": base64.b64encode(b"%PDF-1.4 teste"),
            "documento_nome": "t.pdf", "assunto": "Termo",
            "company_id": empresa.id,
            "signatario_ids": [(0, 0, {"nome": "Ana",
                                        "email": "ana@teste.com"})]})
        contrato.sudo().request_id = pedido
        return contrato, pedido

    def _pedido_do_autoatendimento(self, contrato, empresa):
        """O pedido do autoatendimento dono do termo, noutra unidade (o termo antigo pode ter
        nascido na empresa do site: A3)."""
        convenio = self.env["res.partner"].create({
            "name": "Convênio Aviso", "is_company": True, "is_convenio": True,
            "convenio_company_id": empresa.id})
        titular = self.env["res.partner"].create({"name": "Ana Lima", "is_paciente": True,
                                                  "data_nascimento": NASCIMENTO_ADULTO})
        return self.env["gz.clinica.adesao"].sudo().create({
            "titular_id": titular.id, "convenio_id": convenio.id, "cpf": "52998224725",
            "tipo": "inclusao", "estado": "pendente", "celular": "48999881234",
            "company_id": empresa.id, "contrato_id": contrato.id,
            "termo_ids": [(4, contrato.id)]})

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.empresa = self.env["res.company"].create({
            "name": "Unidade Aviso", "gz_adesao_whatsapp_suporte": "(48) 99952-9503"})
        self.unidade_do_pedido = self.env["res.company"].create({
            "name": "Unidade do Pedido", "gz_adesao_whatsapp_recepcao": "(48) 98111-2233"})

    def test_termo_do_convenio_mostra_a_tela_do_pedido_com_a_unidade_do_pedido(self):
        contrato, pedido = self._termo("adesao", "TAV1")
        adesao = self._pedido_do_autoatendimento(contrato, self.unidade_do_pedido)
        tela = pedido.gz_adesao_aviso_conclusao()
        self.assertTrue(tela)
        self.assertEqual(tela["numero"], adesao.name)
        self.assertEqual(tela["recepcao"]["numero"], "(48) 98111-2233",
                         "a recepção da unidade do PEDIDO, não a da empresa do contrato")
        self.assertFalse(tela["recusado"])
        self.assertEqual(tela, dict(adesao._gz_tela_final(), recusado=False,
                                    link_documentos=tela["link_documentos"]))

    def test_recusa_diz_que_o_pedido_nao_segue(self):
        contrato, pedido = self._termo("inclusao", "TAV3")
        adesao = self._pedido_do_autoatendimento(contrato, self.unidade_do_pedido)
        pedido.write({"state": "recusado"})
        tela = pedido.gz_adesao_aviso_conclusao()
        self.assertTrue(tela["recusado"])
        self.assertEqual(tela["titulo"], "Recusa registrada")
        self.assertIn("pedido de inclusão nº %s não segue sem a assinatura" % adesao.name,
                      tela["texto"])
        self.assertIn("(48) 98111-2233", tela["texto"])

    def test_outros_documentos_seguem_com_a_tela_neutra(self):
        self.assertFalse(self._termo("exclusao", "TAV2")[1].gz_adesao_aviso_conclusao())
        avulso = self.env["gz.sign.request"].create({
            "documento": base64.b64encode(b"%PDF-1.4 teste"),
            "documento_nome": "t.pdf", "assunto": "Avulso",
            "signatario_ids": [(0, 0, {"nome": "Bia",
                                        "email": "bia@teste.com"})]})
        self.assertFalse(avulso.gz_adesao_aviso_conclusao())
        # Termo do convênio sem pedido do autoatendimento (gerado pela recepção): sem pedido
        # não há o que mostrar — a tela neutra do gz_sign.
        self.assertFalse(self._termo("adesao", "TAV4")[1].gz_adesao_aviso_conclusao())

    def test_tela_do_gz_sign_usa_a_tela_final(self):
        texto = self.env.ref("gz_sign.portal_concluido").get_combined_arch()
        self.assertIn("gz_clinica_adesao.tela_final", texto)
        self.assertNotIn("aguardar a confirmação do cadastro", texto, "o aviso fixo saiu")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac1")
class TestAvisoAssinaturaRpc(HttpCase, _Cenario):
    """Achado 1: a tela do pedido (e o bilhete de documentos) só sai pela página do gz_sign, para
    quem tem o link de assinatura — nunca por RPC, nem para o portal nem para a secretária de
    outra unidade."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar()
        cls.portal = new_test_user(cls.env, login="ac1_portal", groups="base.group_portal")

    def _cadastro_b(self):
        """Pré-cadastro da unidade B sem a conta de luz, com o termo de adesão a assinar: a tela
        dele leva o bilhete de "Enviar os documentos agora"."""
        vinculo = self.env["gz.clinica.paciente.convenio"].sudo().with_context(
            gz_transferencia=marca_do_servidor()).create({
                "paciente_id": self.titular_b.id, "convenio_id": self.coop_b.id,
                "tipo_titularidade": "titular", "numero_identificacao": "UC-AC1-B2",
                "ativo": False, "aguardando_aprovacao": True})
        termo = self._termo(vinculo, self.emp_b, self.env["gz.clinica.paciente.convenio"],
                            estado="em_assinatura")
        cadastro = self.env["gz.clinica.adesao"].sudo().create({
            "tipo": "cadastro", "titular_id": self.titular_b.id, "titular_vinculo_id": vinculo.id,
            "convenio_id": self.coop_b.id, "company_id": self.emp_b.id,
            "cpf": so_digitos(self.titular_b.vat), "celular": "48999020002",
            "t_nome": "Marina Conferência B Lima", "foto_documento": PNG, "foto_selfie": PNG,
            "estado": "aguardando_assinatura", "enviada_em": fields.Datetime.now(),
            "contrato_id": termo.id, "termo_ids": [(6, 0, termo.ids)]})
        self.assertTrue(cadastro._gz_tela_final().get("link_documentos"),
                        "cenário: a tela deste pedido leva o bilhete de documentos")
        return cadastro, termo.request_id

    def test_tela_do_pedido_nao_sai_por_rpc(self):
        inclusao = self._pedido(self.titular_b, self.vinc_b, self.emp_b, ["Beto Conferência Lima"],
                                termo="assinado")
        assinatura = inclusao.contrato_id.request_id
        assinatura.write({"signatario_ids": [(0, 0, {"nome": "Marina Conferência B Lima",
                                                     "email": "marina.ac1@example.com"})]})
        assinatura.signatario_ids.write({"state": "assinado"})
        token = assinatura.signatario_ids._gz_gerar_token()
        _cadastro, assinatura_cadastro = self._cadastro_b()
        self.env.flush_all()
        for login in (self.sec_a.login, self.portal.login):
            self.authenticate(login, login)
            for pedido in (assinatura, assinatura_cadastro):
                for rota in ("call_kw", "call_button"):
                    with self.subTest(login=login, pedido=pedido.id, rota=rota):
                        resposta = self.url_open(
                            "/web/dataset/%s/gz.sign.request/gz_adesao_aviso_conclusao" % rota,
                            data=json.dumps({"jsonrpc": "2.0", "method": "call", "params": {
                                "model": "gz.sign.request", "method": "gz_adesao_aviso_conclusao",
                                "args": [[pedido.id]], "kwargs": {}}}),
                            headers=dict(NAVEGADOR, **{"Content-Type": "application/json"}))
                        corpo = resposta.json()
                        self.assertNotIn("result", corpo, "a tela do pedido saiu por RPC")
                        self.assertIn("cannot be called remotely",
                                      corpo["error"]["data"]["message"])
                        self.assertNotIn("/adesao/documentos/", resposta.text,
                                         "nenhum bilhete de documentos sai")
                        self.assertNotIn(inclusao.name, resposta.text)
        # Guarda: quem tem o link de assinatura continua vendo a tela final do pedido.
        self.authenticate(None, None)
        pagina = self.url_open("/gz/sign/%s" % token, headers=NAVEGADOR)
        self.assertEqual(pagina.status_code, 200)
        self.assertIn(inclusao.name, pagina.text)
        self.assertIn("(48) 3434-2222", pagina.text, "a recepção da unidade do pedido")

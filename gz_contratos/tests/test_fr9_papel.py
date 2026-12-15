# -*- coding: utf-8 -*-
"""FR9 (24/10/2026): a assinatura em papel (offline) — o caminho interno do dono do estado do
contrato, `gz.contrato._gz_assinar_em_papel(documento, nome_arquivo)`.

* exige estado rascunho, gerado ou em assinatura (nunca um termo já assinado, recusado, cancelado);
* cancela o pedido aberto do gz_sign PELA ORIGEM (o link deixa de valer; o contrato não volta a
  "gerado");
* grava "assinado", a data da assinatura, `assinatura_meio = "papel"`, o documento do papel, quem
  anexou e quando; chatter; o efeito pelo caminho normal;
* os campos são do servidor (a tela, o RPC e o `default_*` não os gravam) e o método é privado.

Todos falham em `r7int` (o caminho e os campos não existiam)."""
import base64
import io

from PIL import Image

from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_sign.tests.test_e1_selo_por_empresa import gz_pdf_teste
from odoo.addons.gz_sign.tests.test_rpc_privado import RpcCaso

CPF = "529.982.247-25"


def _jpeg():
    saida = io.BytesIO()
    Image.new("RGB", (40, 30), (220, 220, 210)).save(saida, format="JPEG")
    return saida.getvalue()


@tagged("post_install", "-at_install", "gz_contratos", "gz_up_fr9")
class TestFR9AssinarEmPapel(RpcCaso):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tipo = cls.env["gz.contrato.tipo"].create(
            {"name": "Termo FR9", "codigo": "TF9", "empresa_assina": False})
        modelo = cls.env["gz.contrato.modelo"].create({"name": "Termo FR9", "tipo_id": cls.tipo.id})
        versao = cls.env["gz.contrato.modelo.versao"].create(
            {"modelo_id": modelo.id, "corpo": "<p>Termo de {{ contratante.nome }}.</p>"})
        versao.action_publicar()
        cls.tipo.modelo_id = modelo
        cls.usuario = new_test_user(
            cls.env, login="fr9_contratos_u",
            groups="base.group_user,gz_contratos.group_gz_contrato_user,gz_sign.group_gz_sign_user")

    def _contrato(self):
        return self.env["gz.contrato"].create({
            "tipo_id": self.tipo.id, "parte_ids": [(0, 0, {
                "papel": "contratante", "nome": "Paula Papel", "documento": CPF,
                "email": "paula.fr9@example.com"})]})

    def _em_assinatura(self):
        contrato = self._contrato()
        pedido = self.env["gz.sign.request"].create({
            "documento": base64.b64encode(gz_pdf_teste("termo fr9")), "documento_nome": "t.pdf",
            "res_model": "gz.contrato", "res_id": contrato.id, "state": "enviado"})
        contrato._gz_interno().write({"estado": "em_assinatura", "request_id": pedido.id,
                                      "pdf": base64.b64encode(gz_pdf_teste("termo fr9"))})
        return contrato, pedido

    def test_em_assinatura_vira_assinado_em_papel_e_o_link_cai(self):
        contrato, pedido = self._em_assinatura()
        foto = _jpeg()
        contrato.with_user(self.usuario).sudo()._gz_assinar_em_papel(foto, "Foto do termo.JPG")
        self.assertEqual(contrato.estado, "assinado")
        self.assertEqual(contrato.assinatura_meio, "papel")
        self.assertEqual(base64.b64decode(contrato.papel_documento), foto)
        self.assertEqual(contrato.papel_mimetype, "image/jpeg")
        self.assertEqual(contrato.papel_nome, "Foto_do_termo.jpg")
        self.assertEqual(contrato.papel_por_id, self.usuario)
        self.assertTrue(contrato.papel_em)
        self.assertEqual(contrato.data_assinatura, contrato.papel_em)
        # o pedido do gz_sign: cancelado pela origem (o contrato não volta a "gerado")
        self.assertEqual(pedido.state, "cancelado")
        self.assertEqual(pedido.motivo_cancelamento, "Assinado em papel (termo anexado)")
        self.assertEqual(contrato.request_id, pedido)
        self.assertTrue(any("Termo assinado em papel" in str(corpo or "")
                            for corpo in contrato.message_ids.mapped("body")))
        self.assertTrue(getattr(type(contrato)._gz_assinar_em_papel, "_api_private", False))
        # o documento que prova a assinatura é o papel — V5-PDF: o termo completo com a foto do
        # papel no lugar da folha de assinatura (o anexado fica guardado como veio, acima)
        final = contrato._gz_documento_final()
        self.assertEqual(final["meio"], "papel")
        self.assertEqual(final["mimetype"], "application/pdf")
        self.assertEqual(base64.b64decode(final["conteudo"]), base64.b64decode(contrato.papel_pdf))

    def test_rascunho_e_gerado_tambem_e_pdf_vale(self):
        for estado in ("rascunho", "gerado"):
            contrato = self._contrato()
            if estado == "gerado":
                contrato._gz_interno().write({"estado": "gerado"})
            pdf = gz_pdf_teste("papel escaneado")
            contrato.sudo()._gz_assinar_em_papel(pdf, "escaneado.pdf")
            self.assertEqual(contrato.estado, "assinado", estado)
            self.assertEqual(contrato.papel_mimetype, "application/pdf")
            self.assertEqual(contrato.papel_nome, "escaneado.pdf")

    def test_recusas(self):
        assinado, _pedido = self._em_assinatura()
        assinado.sudo()._gz_assinar_em_papel(_jpeg(), "a.jpg")
        documento = assinado.papel_documento
        with self.assertRaisesRegex(UserError, "já assinado|ainda não assinado"):
            assinado.sudo()._gz_assinar_em_papel(_jpeg(), "b.jpg")
        self.assertEqual(assinado.papel_documento, documento, "não troca o papel de um assinado")
        for estado in ("recusado", "cancelado"):
            contrato = self._contrato()
            contrato._gz_interno().write({"estado": estado})
            with self.assertRaises(UserError):
                contrato.sudo()._gz_assinar_em_papel(_jpeg(), "a.jpg")
            self.assertEqual(contrato.estado, estado)
        contrato = self._contrato()
        for bruto in (b"", b"texto qualquer, nao e foto", "nao sao bytes"):
            with self.assertRaises(UserError):
                contrato.sudo()._gz_assinar_em_papel(bruto, "a.jpg")
        self.assertEqual(contrato.estado, "rascunho")

    def test_cancelar_assinado_em_papel_nao_vale(self):
        contrato = self._contrato()
        contrato.sudo()._gz_assinar_em_papel(_jpeg(), "a.jpg")
        with self.assertRaises(UserError):
            contrato.action_cancelar()

    def test_campos_do_servidor(self):
        contrato = self._contrato().with_user(self.usuario)
        for campo, valor in (("assinatura_meio", "papel"), ("papel_documento", base64.b64encode(
                _jpeg())), ("papel_por_id", self.usuario.id), ("papel_em", "2026-10-24 10:00:00")):
            with self.assertRaises(UserError, msg=campo):
                contrato.write({campo: valor})
        with self.assertRaises(UserError):
            self.env["gz.contrato"].with_user(self.usuario).with_context(
                default_assinatura_meio="papel").create({"tipo_id": self.tipo.id})
        self.assertEqual(self._contrato()._gz_documento_final(), {})

    def test_caminho_privado_para_o_rpc(self):
        contrato = self._contrato()
        self._entrar(self.usuario)
        self._privado(self.usuario.login, "gz.contrato", "_gz_assinar_em_papel",
                      [contrato.ids, "", "a.jpg"])
        self.assertEqual(contrato.estado, "rascunho")

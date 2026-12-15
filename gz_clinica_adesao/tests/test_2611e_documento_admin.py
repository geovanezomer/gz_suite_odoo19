# -*- coding: utf-8 -*-
"""2611e (dono, 03/11/2026): no cadastro JÁ APROVADO, o administrador troca o tipo e os arquivos do
documento — a secretária marcou CNH e a pessoa mandou o RG; a foto ficou ruim ou venceu.

* pelo "Capturar" que já existe (a mesma validação do arquivo) e pelo tipo no formulário;
* sem termo novo, sem pedido de assinatura, sem mensagem ao associado; o pedido segue "Concluída";
* o arquivo anterior fica anexado à nota do histórico (decisão do dono: guardar), e a troca do tipo
  fica registrada de quê para quê;
* só o administrador: a recepção e o gestor seguem barrados no concluído; o cancelado, ninguém.

Vermelhos contra `19.0.5.32.0`: o "Capturar" recusava o concluído ("os documentos não mudam mais")
e o tipo gravado pelo administrador não deixava rastro."""
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_fk3_captura_balcao import _b64, _CenarioCaptura, _jpeg
from .test_fj2_documentos import _jpeg_com_exif, _pdf


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_2611e")
class Test2611eDocumentoAdmin(GzClinicaTestCase, _CenarioCaptura):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_captura()
        cls.admin_a = new_test_user(
            cls.env, login="2611e_admin", name="Ada Administradora",
            groups="base.group_user,base.group_system",
            company_id=cls.emp_a.id, company_ids=[(6, 0, (cls.emp_a | cls.emp_b).ids)])

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()
        self.pedido = self._cadastro(estado="concluida", tipo_documento="cnh",
                                     foto_documento=_b64(_jpeg((200, 10, 10))))

    def _capturar(self, usuario, pedido, campo, dado):
        return pedido.with_user(usuario).with_context(
            allowed_company_ids=pedido.company_id.ids).gz_capturar_foto(campo=campo, dado=dado)

    def _contagens(self):
        return (self.env["gz.contrato"].sudo().search_count([]),
                self.env["gz.sign.request"].sudo().search_count([]),
                self.env["gz.clinica.adesao.envio"].sudo().search_count(
                    [("adesao_id", "=", self.pedido.id)]))

    def _notas(self, frase):
        self.pedido.invalidate_recordset(["message_ids"])
        return self.pedido.message_ids.filtered(lambda m: frase in (m.body or ""))

    def test_admin_troca_a_foto_sem_termo_nem_mensagem_e_guarda_a_anterior(self):
        antes = self._contagens()
        anterior = self.pedido.sudo().foto_documento
        self._capturar(self.admin_a, self.pedido, "foto_documento", _b64(_jpeg((10, 200, 10))))
        self.pedido.invalidate_recordset()
        self.assertNotEqual(self.pedido.sudo().foto_documento, anterior)
        self.assertEqual(self.pedido.estado, "concluida")
        self.assertFalse(self.pedido.documentos_pendentes)
        self.assertEqual(self._contagens(), antes, "nenhum termo, assinatura ou mensagem")
        self.assertFalse(self.enviados, "nada saiu para o WhatsApp")
        nota = self._notas("substituído(a) por Ada Administradora depois da aprovação")
        self.assertEqual(len(nota), 1)
        self.assertEqual(len(nota.attachment_ids), 1, "a anterior fica no histórico")
        self.assertEqual(nota.attachment_ids.datas, anterior)
        self.assertTrue(nota.attachment_ids.name.startswith("foto_documento_anterior_"))
        # o arquivo novo passa pela mesma validação: PDF na selfie, não
        with self.assertRaises(UserError):
            self._capturar(self.admin_a, self.pedido, "foto_selfie", _b64(_pdf()))
        # e a foto sai sem os metadados (a mesma limpeza da página)
        self._capturar(self.admin_a, self.pedido, "foto_conta", _b64(_jpeg_com_exif()))
        self.assertEqual(self._contagens(), antes)

    def test_admin_corrige_o_tipo_e_o_verso_aparece(self):
        antes = self._contagens()
        formulario = self.pedido.with_user(self.admin_a).with_context(
            allowed_company_ids=self.emp_a.ids)
        self.assertTrue(formulario.gz_admin_documentos)
        formulario.write({"tipo_documento": "rg"})
        self.assertEqual(self.pedido.tipo_documento, "rg")
        nota = self._notas("Tipo do documento corrigido de CNH para RG por Ada Administradora")
        self.assertEqual(len(nota), 1)
        self.assertIn("Falta o verso do RG", nota.body)
        # com RG, o verso se captura no concluído
        self._capturar(self.admin_a, self.pedido, "foto_documento_verso", _b64(_jpeg()))
        self.assertTrue(self.pedido.sudo().foto_documento_verso)
        self.assertEqual(self.pedido.estado, "concluida")
        self.assertEqual(self._contagens(), antes)
        with self.assertRaises(UserError):
            formulario.write({"tipo_documento": "passaporte"})

    def test_so_o_administrador_e_nunca_no_cancelado(self):
        for usuario in (self.recep_a, self.gestor_a):
            with self.subTest(usuario=usuario.login):
                self.assertFalse(self.pedido.with_user(usuario).gz_admin_documentos)
                with self.assertRaises(UserError):
                    self._capturar(usuario, self.pedido, "foto_documento", _b64(_jpeg()))
                with self.assertRaises(AccessError):
                    self.pedido.with_user(usuario).with_context(
                        allowed_company_ids=self.emp_a.ids).write({"tipo_documento": "rg"})
        self.assertEqual(self.pedido.tipo_documento, "cnh")
        cancelado = self._cadastro(estado="cancelada")
        self.assertFalse(cancelado.with_user(self.admin_a).gz_admin_documentos)
        with self.assertRaises(UserError):
            self._capturar(self.admin_a, cancelado, "foto_documento", _b64(_jpeg()))
        # antes da aprovação, o administrador segue o fluxo de sempre (sem nota de "substituído")
        aberto = self._cadastro(estado="pendente")
        self._capturar(self.admin_a, aberto, "foto_selfie", _b64(_jpeg()))
        self.assertFalse(aberto.message_ids.filtered(
            lambda m: "depois da aprovação" in (m.body or "")))

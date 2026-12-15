# -*- coding: utf-8 -*-
"""A segurança das rotas e dos dados do R3 (FR3): a porta única nas rotas novas (o portal sem o
grupo recebe o MESMO 404 neutro), os métodos novos privados (`call_kw` recusa), os campos do
servidor (vigência, aditivo, correção) que nem a equipe interna grava à mão, e o registro das
correções que a recepcionista não lê pelo RPC.

Vermelhos contra `r2`: as rotas não existem, os métodos e os campos também."""
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from .comum import AREA
from .comum_r3 import _R3

#: os métodos novos (o Python chama, o RPC não)
PRIVADOS = (("gz.recepcao.acao", "_gz_corrigir"), ("gz.recepcao.acao", "_gz_devolver"),
            ("gz.recepcao.acao", "_gz_corrigir_form"), ("gz.recepcao.acao", "_gz_corrigir_previa"),
            ("gz.recepcao.editar", "_gz_salvar"), ("gz.recepcao.editar", "_gz_form"),
            ("gz.recepcao.editar", "_gz_montar"), ("gz.recepcao.editar", "_gz_previa"),
            ("gz.clinica.paciente.convenio", "gz_aplicar_aditivo"),
            ("gz.clinica.paciente.convenio", "_gz_termo_aditivo"),
            ("gz.clinica.adesao", "_gz_salvar_edicao"),
            ("gz.clinica.adesao", "_gz_rc_correcao_para_assinar"))


@tagged("post_install", "-at_install", "gz_up_fr3", "gz_portal_recepcao")
class TestR3Seguranca(_R3, HttpCase):

    def _call_kw(self, modelo, metodo, args=(), kwargs=None):
        return self.make_jsonrpc_request("/web/dataset/call_kw", {
            "model": modelo, "method": metodo, "args": list(args), "kwargs": kwargs or {}})

    def test_rotas_novas_atras_da_porta(self):
        pedido = self._cadastro_assinado()
        sem_grupo = new_test_user(self.env, login="rc_r3_sem_grupo", groups="base.group_portal",
                                  company_id=self.unidade.id,
                                  company_ids=[(6, 0, self.unidade.ids)])
        self._como(sem_grupo)
        for caminho in ("/pedido/%d/corrigir" % pedido.id, "/pedido/%d/devolver" % pedido.id,
                        "/editar/%d" % pedido.titular_vinculo_id.id):
            with self.subTest(caminho=caminho):
                resposta = self.url_open(AREA + caminho)
                self.assertEqual(resposta.status_code, 404)
                self.assertIn("Página não disponível", resposta.text)
                self.assertNotIn(pedido.name, resposta.text)

    def test_metodos_novos_nao_saem_pelo_rpc(self):
        pedido = self._cadastro_assinado()
        for modelo, metodo in PRIVADOS:
            with self.subTest(metodo=metodo), self.assertRaises(JsonRpcException):
                self._call_kw(modelo, metodo, [[pedido.id]])
        for modelo, metodo, args in (
                ("gz.recepcao.correcao", "search_read", [[]]),
                ("gz.contrato", "write", [pedido.termo_ids.ids, {"gz_rc_vigencia": "substituido"}]),
                ("gz.clinica.adesao", "write", [[pedido.id], {"gz_rc_aditivo": True}])):
            with self.subTest(modelo=modelo, metodo=metodo), self.assertRaises(JsonRpcException):
                self._call_kw(modelo, metodo, args)

    def test_campos_do_servidor_nem_a_equipe_interna_grava(self):
        pedido = self._cadastro_assinado()
        interno = new_test_user(self.env, login="rc_r3_interno",
                                groups="base.group_user,gz_clinica.group_recepcao",
                                company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        termo = pedido.termo_ids[:1].with_user(interno)
        for vals in ({"gz_rc_vigencia": "substituido"}, {"gz_rc_substituto_id": termo.id},
                     {"gz_aditivo_dados": {"titular": {"name": "Forjado"}}},
                     {"gz_aditivo_original_id": termo.id}):
            with self.subTest(campo=list(vals)[0]), self.assertRaises(UserError):
                termo.write(vals)
        for vals in ({"gz_rc_aditivo": True}, {"gz_rc_mesma_pessoa": False},
                     {"gz_rc_devolvido_em": "2026-10-01 10:00:00"}):
            with self.subTest(campo=list(vals)[0]), self.assertRaises(AccessError):
                pedido.with_user(interno).write(vals)
        # o efeito do aditivo é só do papel da recepção/administração, e só pelo Python
        with self.assertRaises(AccessError):
            self.env["gz.recepcao.correcao"].with_user(self.recep).search([])

    def test_registro_da_correcao_e_imutavel(self):
        pedido = self._cadastro_assinado()
        self._corrigir(pedido, nome="Carlos Pereira Dias Junior")
        correcao = pedido.gz_rc_correcao_ids[:1]
        self.assertTrue(correcao, "a correção ficou registrada")
        with self.assertRaises(UserError):
            correcao.write({"motivo": "outra coisa"})
        with self.assertRaises(UserError):
            correcao.unlink()

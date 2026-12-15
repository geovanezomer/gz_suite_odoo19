# -*- coding: utf-8 -*-
"""A segurança do R4 (FR4): a rota nova atrás da porta (o portal sem o grupo e a recepcionista de
outra unidade recebem o MESMO 404 neutro), os métodos novos privados (`call_kw` recusa), os campos
do servidor que nem a equipe interna grava, e o **R3-B1** (auditoria de segurança do r3): o gestor
apagava o pedido corrigido e o registro da correção ia junto (`cascade`; medido: 0 de 1 correção
sobrou). Agora o pedido com correção ou termo assinado recusa o `unlink` ("arquive em vez de
apagar"), o vínculo do registro é `restrict`, e a limpeza LGPD do sistema deixa esses de fora.

Vermelhos contra `r3`: todos (na `r3` a rota, os métodos e os campos não existem; o pedido se
apagava com a correção)."""
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException
from odoo.tools import mute_logger

from .comum import AREA
from .comum_r4 import _R4

PRIVADOS = (("gz.recepcao.desistencia", "_gz_registrar"), ("gz.recepcao.desistencia", "_gz_previa"),
            ("gz.recepcao.desistencia", "_gz_achar"), ("gz.recepcao.desistencia", "_gz_criar"),
            ("gz.recepcao.relatorio.semanal", "_gz_enviar"),
            ("gz.recepcao.relatorio.semanal", "_cron_enviar"),
            ("gz.recepcao.editar", "_gz_ler_uc"), ("gz.recepcao.editar", "_gz_bloqueio_exclusao"),
            ("gz.clinica.adesao", "_gz_rc_termo_exclusao"),
            ("gz.clinica.paciente.convenio", "gz_uc_em_outra_familia"),
            ("gz.clinica.paciente.convenio", "_gz_aditivo_trocar_uc"),
            ("gz.contrato", "_gz_rc_avisar_cooperativa"),
            # R4c: o lembrete manual da cooperativa
            ("gz.contrato", "_gz_rc_lembrar_cooperativa"),
            ("gz.recepcao.acao", "_gz_avisei_cooperativa"),
            ("gz.recepcao.consulta", "_gz_lembretes_cooperativa"))


@tagged("post_install", "-at_install", "gz_up_fr4", "gz_portal_recepcao")
class TestR4Seguranca(_R4, HttpCase):

    def _call_kw(self, modelo, metodo, args=(), kwargs=None):
        return self.make_jsonrpc_request("/web/dataset/call_kw", {
            "model": modelo, "method": metodo, "args": list(args), "kwargs": kwargs or {}})

    def test_rota_nova_atras_da_porta(self):
        # a parte positiva: a recepcionista DA ÁREA abre a página (na `r3` ela não existe)
        self.assertEqual(self.url_open(AREA + "/cancelamento").status_code, 200)
        sem_grupo = new_test_user(self.env, login="rc_r4_sem_grupo", groups="base.group_portal",
                                  company_id=self.unidade.id,
                                  company_ids=[(6, 0, self.unidade.ids)])
        self._como(sem_grupo)
        for metodo in ("get", "post"):
            with self.subTest(metodo=metodo):
                resposta = self.url_open(AREA + "/cancelamento", data={"cpf": "1"}
                                         if metodo == "post" else None)
                self.assertIn(resposta.status_code, (400, 404))
                self.assertNotIn("Registrar o pedido de cancelamento", resposta.text)

    def test_metodos_novos_nao_saem_pelo_rpc(self):
        # os métodos existem (o Python chama); o RPC é que recusa
        for modelo, metodo in PRIVADOS:
            self.assertTrue(hasattr(self.env[modelo], metodo), "%s.%s" % (modelo, metodo))
        self._como(self.gestor)
        for modelo, metodo in PRIVADOS:
            with self.subTest(metodo=metodo), self.assertRaises(JsonRpcException):
                self._call_kw(modelo, metodo, [[1]])

    def test_campos_do_servidor(self):
        pedido = self._contrato_aprovado()
        for usuario in (self.gestor,):
            with self.subTest(usuario=usuario.login):
                with self.assertRaises(AccessError):
                    pedido.with_user(usuario).write({"gz_rc_exclusao": True})
                termo = pedido._gz_termos_todos()[:1]
                with self.assertRaises(UserError):
                    termo.with_user(usuario).write({"gz_rc_exclusao_motivo": "forjado"})
        with self.assertRaises(AccessError):
            self.env["gz.recepcao.desistencia"].with_user(self.recep).search([])

    def test_r3_b1_gestor_nao_apaga_o_pedido_com_correcao(self):
        pedido = self._contrato_aprovado()
        correcao = self.env["gz.recepcao.correcao"].sudo().create({
            "pedido_id": pedido.id, "empresa_id": self.unidade.id, "usuario_id": self.recep.id,
            "usuario_nome": self.recep.name, "origem": "recepcao", "mudancas": []})
        with self.assertRaisesRegex(UserError, "Arquive em vez de apagar"):
            pedido.with_user(self.gestor).unlink()
        self.assertTrue(pedido.exists() and correcao.exists(), "o registro da correção fica")
        self.assertEqual(self.env["gz.recepcao.correcao"]._fields["pedido_id"].ondelete,
                         "restrict")

    def test_r3_b1_termo_assinado_tambem_e_a_limpeza_deixa_de_fora(self):
        pedido = self._contrato_aprovado()
        self.assertFalse(pedido.gz_rc_correcao_ids)
        with self.assertRaisesRegex(UserError, "Arquive em vez de apagar"):
            pedido.with_user(self.gestor).unlink()
        # a limpeza do sistema (sudo): o pedido-prova fica, o resto segue
        sem_nada = self.env["gz.clinica.adesao"].sudo().create({
            "company_id": self.unidade.id, "convenio_id": self.coop.id, "cpf": "52998224725"})
        with mute_logger("odoo.addons.gz_portal_recepcao.models.editar_r4"):
            (pedido | sem_nada).sudo().unlink()
        self.assertTrue(pedido.exists())
        self.assertFalse(sem_nada.exists())

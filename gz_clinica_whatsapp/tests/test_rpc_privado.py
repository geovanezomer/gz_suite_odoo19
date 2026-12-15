# -*- coding: utf-8 -*-
"""RPC do "Enviar teste agora" da régua de WhatsApp (INTA4, 16/10/2026; `pedidos_inta4.md` A.5).

`gz.clinica.whatsapp.rule.action_send_test` é botão do formulário da regra, que a recepção LÊ (ACL
1,0,0,0) e só o gestor altera. No Odoo 19 o `call_kw`/`call_button` não confere nada além do nome:
a recepção (ou quem lê a regra) disparava WhatsApp ao número de teste por RPC. Agora o botão exige a
escrita da regra antes de montar e mandar a mensagem.
"""
from unittest.mock import patch

from odoo.tests import HttpCase, new_test_user, tagged

PROVEDOR = "odoo.addons.whatsapp_mkt.models.wl_provider.get_provider"


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_inta4")
class TestEnviarTesteRpc(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.recepcao = new_test_user(cls.env, login="inta4_recepcao_wa",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor = new_test_user(cls.env, login="inta4_gestor_wa",
                                   groups="base.group_user,gz_clinica.group_gestor")
        cls.regra = cls.env["gz.clinica.whatsapp.rule"].create({
            "name": "Regra INTA4", "active": False, "company_id": cls.env.company.id,
            "trigger_mode": "evento", "trigger_estado": "agendada", "requires_opt_in": False,
            "body": "Teste {paciente}"})
        cls.env["ir.config_parameter"].sudo().set_param("wl.test_phone", "5548999990001")

    def _apertar(self, usuario):
        self.env.flush_all()
        self.authenticate(usuario.login, usuario.login)
        resposta = self.opener.post(
            "%s/web/dataset/call_button/gz.clinica.whatsapp.rule/action_send_test" % self.base_url(),
            json={"id": 0, "jsonrpc": "2.0", "method": "call", "params": {
                "model": "gz.clinica.whatsapp.rule", "method": "action_send_test",
                "args": [self.regra.ids], "kwargs": {}}})
        resposta.raise_for_status()
        dados = resposta.json()
        return dados.get("result"), (dados.get("error") or {}).get("data")

    def test_so_quem_altera_a_regra_manda_o_teste(self):
        with patch(PROVEDOR) as provedor:
            resultado, erro = self._apertar(self.recepcao)
            self.assertTrue(erro, "a recepção mandou o teste por RPC: %r" % (resultado,))
            self.assertEqual(erro["name"], "odoo.exceptions.AccessError", erro.get("message"))
            provedor.return_value.send_text.assert_not_called()
            provedor.return_value.send_interactive_buttons.assert_not_called()
            # Guarda: o gestor continua mandando.
            resultado, erro = self._apertar(self.gestor)
            self.assertFalse(erro and erro["name"] == "odoo.exceptions.AccessError",
                             erro and erro.get("message"))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac8")
class TestRodarAgoraRpc(HttpCase):
    """AC8 (onda a5, reauditoria 16/10/2026): "Rodar despacho agora" e "Rodar enfileiramento agora"
    das Configurações rodam os crons do WhatsApp Clínico em `sudo`. A ACL de `res.config.settings` é
    só do administrador, mas o `call_button` do Odoo 19 não confere ACL nem ids: o portal e qualquer
    interno disparavam os lembretes da clínica por RPC (com um id qualquer). Agora o botão confere a
    escrita das Configurações antes do `sudo`, como os do Whats MKT (`_wl_conferir_gestor`).

    Vermelho (falha em `entrega-1610a`): test_rodar_agora_so_do_administrador. Guarda:
    test_administrador_roda_pela_tela."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.portal = new_test_user(cls.env, login="ac8_wa_portal", groups="base.group_portal")
        cls.interno = new_test_user(cls.env, login="ac8_wa_interno", groups="base.group_user")
        cls.recepcao = new_test_user(cls.env, login="ac8_wa_recepcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.admin = new_test_user(cls.env, login="ac8_wa_admin",
                                  groups="base.group_user,base.group_system")
        cls.atacantes = [cls.portal, cls.interno, cls.recepcao]
        if cls.env.ref("gz_clinica_adesao.group_conferencia", raise_if_not_found=False):
            cls.atacantes.append(new_test_user(
                cls.env, login="ac8_wa_secretaria",
                groups="base.group_user,gz_clinica_adesao.group_conferencia"))
        cls.config = cls.env["res.config.settings"].create({})

    def _apertar(self, usuario, metodo, ids):
        self.env.flush_all()
        self.authenticate(usuario.login, usuario.login)
        resposta = self.opener.post(
            "%s/web/dataset/call_button/res.config.settings/%s" % (self.base_url(), metodo),
            json={"id": 0, "jsonrpc": "2.0", "method": "call", "params": {
                "model": "res.config.settings", "method": metodo, "args": [ids],
                "kwargs": {}}})
        resposta.raise_for_status()
        dados = resposta.json()
        return dados.get("result"), (dados.get("error") or {}).get("data")

    def _crons(self):
        Msg = type(self.env["gz.clinica.whatsapp.message"])
        return (patch.object(Msg, "_cron_dispatch", autospec=True, return_value=None),
                patch.object(Msg, "_cron_enqueue", autospec=True, return_value=None))

    def test_rodar_agora_so_do_administrador(self):
        despacho, enfileiramento = self._crons()
        with despacho as rodou_despacho, enfileiramento as rodou_enfileiramento:
            for usuario in self.atacantes:
                for metodo in ("action_run_dispatch_now", "action_run_enqueue_now"):
                    # o id da tela do administrador, e um id qualquer
                    for ids in (self.config.ids, [self.config.id + 100000]):
                        resultado, erro = self._apertar(usuario, metodo, ids)
                        self.assertTrue(erro, "%s rodou %s por RPC: %r"
                                        % (usuario.login, metodo, resultado))
                        self.assertEqual(erro["name"], "odoo.exceptions.AccessError",
                                         erro.get("message"))
            self.assertEqual((rodou_despacho.call_count, rodou_enfileiramento.call_count), (0, 0))

    def test_administrador_roda_pela_tela(self):
        despacho, enfileiramento = self._crons()
        with despacho as rodou_despacho, enfileiramento as rodou_enfileiramento:
            tela = self.env["res.config.settings"].with_user(self.admin).create({})
            for metodo in ("action_run_dispatch_now", "action_run_enqueue_now"):
                resultado, erro = self._apertar(self.admin, metodo, tela.ids)
                self.assertFalse(erro, erro and erro.get("message"))
                self.assertEqual(resultado["params"]["type"], "success")
            self.assertEqual((rodou_despacho.call_count, rodou_enfileiramento.call_count), (1, 1))

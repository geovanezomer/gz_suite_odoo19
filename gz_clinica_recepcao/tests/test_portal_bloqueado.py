# -*- coding: utf-8 -*-
"""FP1 (gancho H9 do P1 da Gestão de Contratos, 22/10/2026): a API da extensão é só da equipe
interna.

As 17 rotas `/recepcao/api/*` são `auth="user"` — qualquer usuário logado, o PORTAL também (o
paciente em `/my` e, com a Gestão de Contratos, a recepcionista de usuário portal). Nenhuma
conferia o grupo (FR0 §8, R2): a ACL barrava parte das leituras, não as rotas que trabalham em
`sudo` (o envio de WhatsApp, por exemplo). Agora a primeira coisa de cada rota é "usuário interno",
senão `{"ok": False, "code": "forbidden"}`; o usuário interno segue igual.

Vermelhos (falham na `n67`): test_portal_recebe_recusa_em_todas_as_rotas,
test_toda_rota_tem_a_guarda. Guarda: test_interno_continua_igual.
"""
import json

from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.gz_clinica_recepcao.controllers.api import RecepcaoApiController


def _rotas():
    """{caminho: nome do método} de toda rota do controller da API."""
    rotas = {}
    for nome in dir(RecepcaoApiController):
        metodo = getattr(RecepcaoApiController, nome, None)
        roteamento = getattr(metodo, "original_routing", None)
        if roteamento:
            for caminho in roteamento.get("routes") or []:
                rotas[caminho] = nome
    return rotas


@tagged("post_install", "-at_install", "gz_recepcao_api", "gz_adesao_up", "gz_up_fp1")
class TestRecepcaoApiSoInterno(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.portal = new_test_user(cls.env, login="fp1_portal_extensao",
                                   groups="base.group_portal")
        cls.interno = new_test_user(cls.env, login="fp1_interno_extensao",
                                    groups="base.group_user,gz_clinica.group_recepcao")
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Extensão (FP1)", "is_paciente": True, "phone": "+5548999990001"})

    def _chamar(self, usuario, caminho, params=None):
        self.authenticate(usuario.login, usuario.login)
        resposta = self.url_open(caminho, data=json.dumps({
            "jsonrpc": "2.0", "method": "call", "params": params or {}}),
            headers={"Content-Type": "application/json"})
        self.assertEqual(resposta.status_code, 200, caminho)
        return resposta.json().get("result")

    def test_toda_rota_tem_a_guarda(self):
        rotas = _rotas()
        self.assertGreaterEqual(len(rotas), 17)
        sem = sorted(caminho for caminho, nome in rotas.items()
                     if not getattr(getattr(RecepcaoApiController, nome).original_endpoint,
                                    "_gz_so_interno", False))
        self.assertFalse(sem, "rota da API sem a guarda da equipe interna: %s" % sem)

    def test_portal_recebe_recusa_em_todas_as_rotas(self):
        atividades = self.env["mail.activity"].sudo().search_count([])
        falhas = []
        for caminho in sorted(_rotas()):
            resultado = self._chamar(self.portal, caminho, {
                "partner_id": self.paciente.id, "phone": "+5548999990001", "query": "Paciente",
                "summary": "FP1", "template_id": 1})
            if not isinstance(resultado, dict) or resultado.get("ok") is not False \
                    or resultado.get("code") != "forbidden":
                falhas.append("%s → %r" % (caminho, resultado))
        self.assertFalse(falhas, "rotas abertas ao portal:\n  " + "\n  ".join(falhas))
        self.assertEqual(self.env["mail.activity"].sudo().search_count([]), atividades,
                         "nenhuma tarefa nasceu pelo portal")

    def test_interno_continua_igual(self):
        resultado = self._chamar(self.interno, "/recepcao/api/version")
        self.assertTrue(resultado["ok"], resultado)
        self.assertEqual(resultado["data"]["user_id"], self.interno.id)
        resultado = self._chamar(self.interno, "/recepcao/api/lookup_partner",
                                 {"phone": "+5548999990001"})
        self.assertTrue(resultado["ok"], resultado)
        self.assertEqual(resultado["data"]["partner"]["id"], self.paciente.id)

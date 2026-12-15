# -*- coding: utf-8 -*-
"""RPC do Whats MKT: quem grava consentimento e o que se chama de fora (AC6, onda a4).

Achado 7 da auditoria 16/10/2026: `wl.consent` tinha ACL 1,1,1,0 para `base.group_user` e
`set_state` era público. Qualquer usuário interno — a secretária do autoatendimento, que não é do
Whats MKT — marcava por RPC o opt-out do celular de um titular de OUTRA unidade, e o gancho
`_wl_apos_opt_out` (gz_clinica_adesao) escrevia no pedido dela (`optout_em`, atividade).

No Odoo 19 o `call_kw` (`odoo/service/model.py`) só barra método privado (`_nome` ou
`@api.private`) e NÃO confere acesso aos ids. Regra da onda (decisao_a4 §0-2): método que não é
botão nem chamado por JS → `@api.private`; botão que usa `sudo` → conferência de acesso antes.

Vermelhos (falham em `entrega-1610a`): test_interno_nao_marca_optout_por_rpc,
test_interno_nao_grava_consentimento_direto, test_metodos_internos_sao_privados,
test_limitador_nao_aceita_rpc, test_configuracao_so_do_administrador,
test_grupo_mensagem_e_busca_nao_aceitam_rpc. Os demais são guardas (passam antes e depois): os
botões continuam públicos e funcionando, o webhook em `sudo` continua marcando opt-out e chamando
o gancho, e onde o `super()` do Odoo já conferia o acesso nada sai antes dele.
"""
from unittest.mock import MagicMock, patch

from odoo.exceptions import AccessError
from odoo.service.model import get_public_method
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from odoo.addons.whatsapp_mkt.controllers.wl_webhook import WlWebhookController

PROVEDOR = "odoo.addons.whatsapp_mkt.models.wl_provider.get_provider"
PROVEDOR_CONFIG = "odoo.addons.whatsapp_mkt.models.wl_config.get_provider"
PROVEDOR_CAMPANHA = "odoo.addons.whatsapp_mkt.models.wl_campaign.get_provider"
PROVEDOR_CANAL = "odoo.addons.whatsapp_mkt.models.wl_discuss_channel.get_provider"

#: Métodos que nenhuma tela nem JS chama: só código Python (webhook em sudo, campanha, lembretes
#: da clínica, cobrança, o assistente de busca de grupos). Por RPC: "Private methods".
PRIVADOS = [
    ("wl.consent", "set_state"),
    ("wl.consent", "filter_allowed_phones"),
    ("wl.link.tracking", "wrap_message_urls"),
    ("wl.link.tracking", "register_click"),
    ("wl.rate.limiter", "max_per_hour"),
    ("wl.rate.limiter", "sent_last_hour"),
    ("wl.rate.limiter", "remaining_budget"),
    ("wl.rate.limiter", "lote_em_andamento"),
    ("wl.rate.limiter", "consume_budget"),
    ("wl.rate.limiter", "release_budget"),
    ("wl.rate.limiter", "record_sent"),
    ("wl.group", "action_send_message_to_group"),
    ("wl.group", "action_fetch_and_sync_groups"),
]

#: Botões das telas (e o `message_post` do Discuss): continuam chamáveis — a conferência fica
#: dentro deles, antes do `sudo`.
BOTOES = [
    ("wl.campaign", "action_send_test"),
    ("wl.group", "action_refresh_invite_link"),
    ("wl.group", "action_sync_members"),
    ("wl.group", "action_open"),
    ("wl.group", "action_close"),
    ("res.config.settings", "execute"),
    ("res.config.settings", "action_test_connection"),
    ("res.config.settings", "action_create_evolution_instance"),
    ("res.config.settings", "action_connect_whatsapp"),
    ("res.config.settings", "action_disconnect_whatsapp"),
    ("discuss.channel", "message_post"),
    ("sale.order", "action_confirm"),
]


def _resposta(status=500, dados=None):
    """Resposta HTTP falsa da Evolution (sem corpo: o código não chama `.json()`)."""
    resposta = MagicMock(status_code=status, content=b"", text="falso")
    resposta.json.return_value = dados or {}
    return resposta


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac6")
class TestRpcPrivado(HttpCase):
    """Testes da tarefa AC6: `wl.consent` só do gestor, e a varredura de RPC do Whats MKT."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        env = cls.env
        cls.emp_a = env["res.company"].create({"name": "Unidade A AC6"})
        cls.emp_b = env["res.company"].create({"name": "Unidade B AC6"})
        # "Interno sem grupo do Whats MKT": a secretária do autoatendimento é isto.
        cls.interno = new_test_user(env, login="ac6_interno", groups="base.group_user",
                                    company_id=cls.emp_a.id,
                                    company_ids=[(6, 0, cls.emp_a.ids)])
        cls.portal = new_test_user(env, login="ac6_portal", groups="base.group_portal")
        # O gestor do Whats MKT é quem tem o ACL completo e o menu de Configurações.
        cls.gestor = new_test_user(env, login="ac6_gestor",
                                   groups="base.group_user,base.group_system",
                                   company_id=cls.emp_a.id,
                                   company_ids=[(6, 0, (cls.emp_a | cls.emp_b).ids)])
        cls.titular_b = env["res.partner"].create({
            "name": "Titular da Unidade B", "company_id": cls.emp_b.id,
            "phone": "(48) 99977-6601"})
        cls.ICP = env["ir.config_parameter"].sudo()
        for chave, valor in (("wl.evolution_url", "http://evolution.invalido"),
                             ("wl.evolution_key", "chave-secreta"),
                             ("wl.evolution_instance", "instancia"),
                             ("wl.test_phone", "5548999990000"),
                             ("wl.test_mode", "False"),
                             ("wl.max_per_hour", "200")):
            cls.ICP.set_param(chave, valor)
        Grupo = env["wl.group"]
        cls.grupo_a = Grupo.create({"name": "Grupo A AC6", "company_id": cls.emp_a.id,
                                    "whatsapp_group_id": "120363000000000001@g.us"})
        cls.grupo_b = Grupo.create({"name": "Grupo B AC6", "company_id": cls.emp_b.id,
                                    "whatsapp_group_id": "120363000000000002@g.us"})
        Campanha = env["wl.campaign"]
        cls.campanha_a = Campanha.create({"name": "Campanha A AC6", "company_id": cls.emp_a.id,
                                          "body": "Olá da A"})
        cls.campanha_b = Campanha.create({"name": "Campanha B AC6", "company_id": cls.emp_b.id,
                                          "body": "Olá da B"})
        cls.config = env["res.config.settings"].create({})

    # ── apoio ──────────────────────────────────────────────────────────────────
    def _rpc(self, login, model, method, args=None, kwargs=None, botao=False):
        """Chama como o navegador (ou um script) chamaria. ("ok", resultado) ou ("erro", nome)."""
        self.env.flush_all()
        self.authenticate(login, login)
        rota = "/web/dataset/call_button" if botao else "/web/dataset/call_kw"
        try:
            resultado = self.make_jsonrpc_request("%s/%s/%s" % (rota, model, method), {
                "model": model, "method": method, "args": args or [],
                "kwargs": kwargs or {}})
        except JsonRpcException as erro:
            resultado = ("erro", str(erro))
        else:
            resultado = ("ok", resultado)
        self.env.invalidate_all()
        return resultado

    def _consentimento(self, fone):
        return self.env["wl.consent"].sudo().search([("phone", "=", fone)])

    def _gancho(self):
        return patch.object(type(self.env["wl.consent"]), "_wl_apos_opt_out",
                            MagicMock(return_value=None), create=True)

    # ── achado 7: consentimento ────────────────────────────────────────────────
    def test_interno_nao_marca_optout_por_rpc(self):
        """A secretária (interna, sem grupo do Whats MKT) não põe opt-out no número de um titular
        da outra unidade; o gancho do autoatendimento não roda. Portal também não."""
        with self._gancho() as gancho:
            situacao = {login: self._rpc(login, "wl.consent", "set_state",
                                         [self.titular_b.phone, "opted_out"],
                                         {"source": "ataque"})[0]
                        for login in (self.interno.login, self.portal.login)}
            situacao["gancho"] = gancho.call_count
        situacao["opt-out gravado"] = bool(self._consentimento("5548999776601"))
        self.assertEqual(situacao, {self.interno.login: "erro", self.portal.login: "erro",
                                    "gancho": 0, "opt-out gravado": False})

    def test_interno_nao_grava_consentimento_direto(self):
        """Nem pelo `create`/`write` genéricos (a lista "Consentimentos" é editável)."""
        existente = self.env["wl.consent"].sudo().create({
            "phone": "5548999776603", "state": "opted_in", "source": "Formulário do site"})
        status_c, _ = self._rpc(self.interno.login, "wl.consent", "create",
                                [{"phone": "5548999776601", "state": "opted_out"}])
        status_w, _ = self._rpc(self.interno.login, "wl.consent", "write",
                                [existente.ids, {"state": "opted_out"}])
        self.assertEqual((status_c, status_w), ("erro", "erro"))
        self.assertFalse(self._consentimento("5548999776601"))
        self.assertEqual(existente.state, "opted_in")
        # A leitura continua: os lembretes da clínica e a cobrança consultam o opt-out com o
        # usuário de quem clica (`is_blocked`, `get_state`). Pelo ORM e não por RPC: leitura por
        # RPC abre cursor só-leitura, e o registro de chamadas do gz_mcp falha nele em teste.
        Consent = self.env["wl.consent"].with_user(self.interno)
        self.assertEqual(Consent.search_read([("id", "=", existente.id)], ["state"]),
                         [{"id": existente.id, "state": "opted_in"}])
        self.assertFalse(Consent.is_blocked("5548999776603"))

    def test_gestor_grava_consentimento_pela_tela(self):
        """Guarda: o gestor (Configurações) cadastra e corrige consentimento na tela."""
        status_c, novo_id = self._rpc(self.gestor.login, "wl.consent", "create",
                                      [{"phone": "5548999776602", "state": "opted_out",
                                        "source": "Cadastro manual"}])
        self.assertEqual(status_c, "ok")
        status_w, _ = self._rpc(self.gestor.login, "wl.consent", "write",
                                [[novo_id], {"state": "opted_in"}])
        self.assertEqual(status_w, "ok")
        self.assertEqual(self._consentimento("5548999776602").state, "opted_in")

    def test_webhook_em_sudo_continua_marcando_e_avisando(self):
        """Guarda: a palavra-chave recebida pelo webhook (rota pública, `sudo`) marca o opt-out e
        chama o gancho uma vez."""
        publico = self.env(user=self.env.ref("base.public_user"))
        with self._gancho() as gancho, patch(PROVEDOR, return_value=MagicMock()):
            WlWebhookController()._register_opt_out(publico, "5548999776601")
        gancho.assert_called_once_with("5548999776601", "Palavra-chave no WhatsApp")
        self.assertEqual(self._consentimento("5548999776601").state, "opted_out")

    # ── varredura ──────────────────────────────────────────────────────────────
    def test_metodos_internos_sao_privados(self):
        """Nenhum dos métodos internos é chamável por RPC (call_kw, call_button, /json/2)."""
        publicos = []
        for modelo, metodo in PRIVADOS:
            try:
                get_public_method(self.env[modelo], metodo)
            except AccessError:
                continue
            publicos.append("%s.%s" % (modelo, metodo))
        self.assertEqual(publicos, [], "métodos internos ainda chamáveis por RPC")

    def test_botoes_continuam_publicos(self):
        """Guarda: os botões das telas continuam chamáveis (a conferência fica dentro deles)."""
        for modelo, metodo in BOTOES:
            self.assertTrue(get_public_method(self.env[modelo], metodo), "%s.%s" % (modelo, metodo))

    def test_limitador_nao_aceita_rpc(self):
        """O teto por hora é do número: por RPC ninguém o esgota (consume/record) nem o fura
        (release com contagem negativa na janela), nem lê a configuração."""
        Log = self.env["wl.send.log"].sudo()
        antes = Log.search_count([])
        chamadas = (("consume_budget", {"count": 500, "source": "ataque", "esperar": False}),
                    ("record_sent", {"count": 500, "source": "ataque"}),
                    ("release_budget", {"count": 500, "source": "ataque"}),
                    ("max_per_hour", {}))
        resultados = {}
        for login in (self.portal.login, self.interno.login):
            for metodo, kwargs in chamadas:
                resultados[(login, metodo)] = self._rpc(
                    login, "wl.rate.limiter", metodo, [], kwargs)[0]
        self.assertEqual(set(resultados.values()), {"erro"}, resultados)
        self.assertEqual(Log.search_count([]), antes)

    def test_configuracao_so_do_administrador(self):
        """Os botões da configuração usam a chave da Evolution (em sudo): só o administrador.
        Antes, qualquer interno ou portal desconectava o WhatsApp da clínica por RPC."""
        Settings = self.env["res.config.settings"]
        modelo_api = getattr(type(Settings).get_values, "_api_model", False)
        args_valores = [] if modelo_api else [[]]
        ids = [self.config.id]
        provedor = MagicMock()
        provedor.check_connection.return_value = (True, "ok")
        with patch("requests.delete", return_value=_resposta()) as apagar, \
                patch("requests.post", return_value=_resposta()) as postar, \
                patch("requests.get", return_value=_resposta()) as buscar, \
                patch(PROVEDOR_CONFIG, return_value=provedor):
            for login in (self.portal.login, self.interno.login):
                for metodo in ("action_disconnect_whatsapp", "action_create_evolution_instance",
                               "action_connect_whatsapp", "action_test_connection"):
                    status, _ = self._rpc(login, "res.config.settings", metodo, [ids], botao=True)
                    self.assertEqual(status, "erro", (login, metodo))
                status, _ = self._rpc(login, "res.config.settings", "get_values", args_valores)
                self.assertEqual(status, "erro", (login, "get_values"))
                status, _ = self._rpc(login, "res.config.settings", "set_values", [ids])
                self.assertEqual(status, "erro", (login, "set_values"))
            apagar.assert_not_called()
            postar.assert_not_called()
            buscar.assert_not_called()
            provedor.check_connection.assert_not_called()

            # o administrador continua usando a tela
            gestor_cfg = Settings.with_user(self.gestor).create({})
            status, _ = self._rpc(self.gestor.login, "res.config.settings",
                                  "action_disconnect_whatsapp", [gestor_cfg.ids], botao=True)
            self.assertEqual(status, "ok")
            self.assertEqual(apagar.call_count, 1)
        self.assertIn("wl_require_opt_in", Settings.with_user(self.gestor).get_values())

    def test_grupo_mensagem_e_busca_nao_aceitam_rpc(self):
        """`action_send_message_to_group` (texto livre, sem modo teste nem teto) e a busca de
        grupos não são botões: por RPC, nada sai e nada se cria. O assistente "Buscar Grupos"
        continua funcionando para o interno (chamada Python)."""
        provedor = MagicMock()
        provedor.fetch_groups.return_value = [
            {"id": "120363000000000099@g.us", "name": "Grupo Invasor", "participant_count": 3}]
        with patch(PROVEDOR, return_value=provedor):
            status_m, _ = self._rpc(self.interno.login, "wl.group",
                                    "action_send_message_to_group",
                                    [self.grupo_a.ids, "texto livre"])
            status_f, _ = self._rpc(self.interno.login, "wl.group",
                                    "action_fetch_and_sync_groups", [])
            self.assertEqual((status_m, status_f), ("erro", "erro"))
            provedor.send_text.assert_not_called()
            Grupo = self.env["wl.group"].sudo()
            self.assertFalse(Grupo.search([("whatsapp_group_id", "=",
                                            "120363000000000099@g.us")]))

            assistente = self.env["wl.group.fetch.wizard"].with_user(self.interno).with_company(
                self.emp_a).default_get(["line_ids"])
            self.assertEqual(len(assistente["line_ids"]), 1)
            self.assertTrue(Grupo.search([("whatsapp_group_id", "=",
                                           "120363000000000099@g.us")]))

    def test_botoes_do_grupo_conferem_acesso(self):
        """Guarda: link de convite, sincronização, abrir e fechar não chamam a Evolution para grupo
        que o usuário não acessa (portal; interno da A no grupo da B); no da própria, funcionam."""
        with patch("requests.get", return_value=_resposta(200, {"inviteCode": "ABC123"})) as buscar, \
                patch("requests.post", return_value=_resposta(200)) as postar:
            for login, grupo in ((self.portal.login, self.grupo_a),
                                 (self.interno.login, self.grupo_b)):
                for metodo in ("action_refresh_invite_link", "action_sync_members",
                               "action_open", "action_close"):
                    status, _ = self._rpc(login, "wl.group", metodo, [grupo.ids], botao=True)
                    self.assertEqual(status, "erro", (login, grupo.name, metodo))
            buscar.assert_not_called()
            postar.assert_not_called()
            self.assertFalse(self.grupo_b.invite_link)

            status, _ = self._rpc(self.interno.login, "wl.group", "action_refresh_invite_link",
                                  [self.grupo_a.ids], botao=True)
            self.assertEqual(status, "ok")
            self.assertEqual(self.grupo_a.invite_link, "https://chat.whatsapp.com/ABC123")

    def test_envio_de_teste_da_campanha_confere_acesso(self):
        """Guarda: "Enviar Teste" só para campanha que o usuário acessa (lê o número de teste em
        sudo); na própria campanha, o interno continua testando."""
        provedor = MagicMock()
        with patch(PROVEDOR_CAMPANHA, return_value=provedor):
            for login, campanha in ((self.portal.login, self.campanha_a),
                                    (self.interno.login, self.campanha_b)):
                status, _ = self._rpc(login, "wl.campaign", "action_send_test", [campanha.ids],
                                      botao=True)
                self.assertEqual(status, "erro", (login, campanha.name))
            provedor.send_text.assert_not_called()
            status, _ = self._rpc(self.interno.login, "wl.campaign", "action_send_test",
                                  [self.campanha_a.ids], botao=True)
            self.assertEqual(status, "ok")
            provedor.send_text.assert_called_once_with("5548999990000", "Olá da A")

    def test_canal_espelho_confere_acesso_antes_de_repassar(self):
        """Guarda: o `message_post` do Discuss só repassa ao grupo do WhatsApp depois de o Odoo
        aceitar a mensagem no canal — quem não pode postar no canal não fala no grupo."""
        Canal = self.env["discuss.channel"]
        aberto = Canal.create({"name": "WA — Grupo A AC6", "channel_type": "channel"})
        restrito = Canal.create({"name": "WA — Grupo B AC6", "channel_type": "channel",
                                 "group_public_id": self.env.ref("base.group_system").id})
        self.grupo_a.discuss_channel_id = aberto
        self.grupo_b.discuss_channel_id = restrito
        provedor = MagicMock()
        mensagem = {"body": "olá grupo", "message_type": "comment"}
        with patch(PROVEDOR_CANAL, return_value=provedor):
            for login, canal in ((self.portal.login, aberto), (self.interno.login, restrito)):
                status, _ = self._rpc(login, "discuss.channel", "message_post", [canal.ids],
                                      mensagem)
                self.assertEqual(status, "erro", (login, canal.name))
            provedor.send_text.assert_not_called()
            status, _ = self._rpc(self.interno.login, "discuss.channel", "message_post",
                                  [aberto.ids], mensagem)
            self.assertEqual(status, "ok")
            provedor.send_text.assert_called_once_with("120363000000000001@g.us", "olá grupo")

    def test_confirmar_pedido_confere_acesso(self):
        """Guarda: confirmar pedido de venda inscreve o cliente nas sequências (em sudo) só depois
        de o Odoo aceitar a confirmação — portal e interno sem vendas não confirmam."""
        cliente = self.env["res.partner"].create({"name": "Cliente AC6"})
        pedido = self.env["sale.order"].create({"partner_id": cliente.id,
                                                "company_id": self.emp_a.id})
        Sequencia = type(self.env["wl.sequence"])
        with patch.object(Sequencia, "_auto_enroll_partner", MagicMock()) as inscrever:
            for login in (self.portal.login, self.interno.login):
                status, _ = self._rpc(login, "sale.order", "action_confirm", [pedido.ids],
                                      botao=True)
                self.assertEqual(status, "erro", login)
            inscrever.assert_not_called()
        self.assertEqual(pedido.state, "draft")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_inta4")
class TestRpcResidualInta4(HttpCase):
    """INTA4 (16/10/2026; `pedidos_inta4.md` A.5 e A.6): o resto da varredura de RPC do Whats MKT.

    * o funil de grupos (`wl.group.pool`): `get_or_create_active_group`, `action_join` e
      `action_adopt_existing_group` não são botão nem JS (o funil público chama em Python, em
      `sudo`) — por RPC, qualquer interno criava grupo REAL no WhatsApp;
    * a checagem de opt-out (`wl.consent.get_state`/`is_blocked`) lê em `sudo` (não pode depender de
      quem envia) e, por isso, é privada."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.interno = new_test_user(cls.env, login="inta4_wl_interno", groups="base.group_user")
        cls.funil = cls.env["wl.group.pool"].create({"name": "Funil INTA4"})

    def test_funil_e_consentimento_sao_privados(self):
        falhas = []
        for modelo, metodo in (("wl.group.pool", "get_or_create_active_group"),
                               ("wl.group.pool", "action_join"),
                               ("wl.group.pool", "action_adopt_existing_group"),
                               ("wl.consent", "get_state"), ("wl.consent", "is_blocked")):
            try:
                get_public_method(self.env[modelo], metodo)
            except AccessError:
                continue
            falhas.append("%s.%s" % (modelo, metodo))
        self.assertFalse(falhas, "chamáveis por RPC: %s" % ", ".join(falhas))

    def test_interno_nao_cria_grupo_por_rpc(self):
        provedor = MagicMock()
        provedor.create_group.return_value = {"id": "120363000000000000@g.us"}
        self.env.flush_all()
        self.authenticate(self.interno.login, self.interno.login)
        with patch("odoo.addons.whatsapp_mkt.models.wl_group_pool.get_provider",
                   return_value=provedor):
            resposta = self.opener.post(
                "%s/web/dataset/call_kw/wl.group.pool/get_or_create_active_group" % self.base_url(),
                json={"id": 0, "jsonrpc": "2.0", "method": "call", "params": {
                    "model": "wl.group.pool", "method": "get_or_create_active_group",
                    "args": [self.funil.ids], "kwargs": {"trigger_phone": "5548999990000"}}})
        erro = (resposta.json().get("error") or {}).get("data") or {}
        self.assertIn("cannot be called remotely", erro.get("message", ""),
                      "o funil respondeu por RPC: %r" % (resposta.json(),))
        provedor.create_group.assert_not_called()
        self.funil.invalidate_recordset()
        self.assertFalse(self.funil.pool_group_ids)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac8")
class TestOptoutParaQuemNaoVe(TransactionCase):
    """AC8 (onda a5; reauditoria 16/10/2026, R3): `filter_allowed_phones` lê o consentimento em `sudo`,
    como `get_state`/`is_blocked` (INTA4). Antes buscava com o usuário de quem dispara: para quem uma
    regra esconde o `wl.consent` (a da conferência no `gz_clinica_adesao`, por exemplo), todo número
    virava "unknown" — com "exigir opt-in" desligado o opt-out deixava de filtrar; ligado, o opt-in
    registrado era ignorado.

    Vermelhos (falham em `entrega-1610a`): test_optout_filtra_mesmo_sem_ver_o_consentimento,
    test_optin_vale_mesmo_sem_ver_o_consentimento."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        env = cls.env
        # Uma regra de grupo que esconde todo consentimento — o mesmo efeito da regra da conferência.
        cls.grupo = env["res.groups"].create({"name": "AC8 — não vê consentimento"})
        env["ir.rule"].create({
            "name": "AC8: nenhum consentimento", "model_id": env.ref("whatsapp_mkt.model_wl_consent").id,
            "groups": [(4, cls.grupo.id)], "domain_force": "[(0, '=', 1)]",
            "perm_read": True, "perm_write": True, "perm_create": True, "perm_unlink": True})
        cls.usuario = new_test_user(env, login="ac8_wl_sem_consent", groups="base.group_user")
        cls.usuario.write({"group_ids": [(4, cls.grupo.id)]})
        Lead = env["wl.lead"]
        cls.saiu = Lead.normalize_phone("5548999881101")
        cls.entrou = Lead.normalize_phone("5548999881102")
        cls.nunca = Lead.normalize_phone("5548999881103")
        Consent = env["wl.consent"].sudo()
        Consent.set_state(cls.saiu, "opted_out", source="AC8")
        Consent.set_state(cls.entrou, "opted_in", source="AC8")
        cls.ICP = env["ir.config_parameter"].sudo()
        cls.Consent = env["wl.consent"].with_user(cls.usuario)

    def _filtrar(self):
        # A premissa do teste: este usuário não enxerga nenhum consentimento.
        self.assertEqual(self.Consent.search_count([]), 0)
        return self.Consent.filter_allowed_phones([self.saiu, self.entrou, self.nunca])

    def test_optout_filtra_mesmo_sem_ver_o_consentimento(self):
        self.ICP.set_param("wl.require_opt_in", "False")
        self.assertEqual(self._filtrar(), {self.entrou, self.nunca})

    def test_optin_vale_mesmo_sem_ver_o_consentimento(self):
        self.ICP.set_param("wl.require_opt_in", "True")
        self.assertEqual(self._filtrar(), {self.entrou})

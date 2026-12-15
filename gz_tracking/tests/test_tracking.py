# -*- coding: utf-8 -*-
"""GZ Rastreamento — núcleo. O envio real é SEMPRE simulado."""
import json
from unittest.mock import MagicMock, patch

from odoo.tests import HttpCase, TransactionCase, tagged

from ..models import normalizacao as norm
from ..models.atribuicao import _resumo

ALVO_POST = "odoo.addons.gz_tracking.models.gz_tracking_event.requests.post"


def _resposta(ok=True, texto='{"events_received": 1}', status=200):
    r = MagicMock()
    r.ok, r.text, r.status_code = ok, texto, status
    return r


@tagged("post_install", "-at_install", "gz_tracking")
class TestNormalizacao(TransactionCase):

    def test_formatos_do_meta(self):
        self.assertEqual(norm.telefone("(48) 99988-7766"), "5548999887766")
        self.assertEqual(norm.telefone("+55 48 3434-1111"), "554834341111")
        self.assertEqual(norm.texto("João da Silva"), "joaodasilva")
        self.assertEqual(norm.uf("SC"), "sc")
        self.assertEqual(norm.email("  Ana@Exemplo.COM "), "ana@exemplo.com")
        self.assertIsNone(norm.email("sem-arroba"))

    def test_hash_so_onde_o_meta_exige(self):
        d = norm.dados_cliente_meta({"email": "a@b.com", "ip": "1.2.3.4", "fbc": "fb.1.2.x"})
        self.assertEqual(d["em"], [norm.sha256("a@b.com")])
        self.assertEqual(d["client_ip_address"], "1.2.3.4")   # sem hash
        self.assertEqual(d["fbc"], "fb.1.2.x")                 # sem hash

    def test_resumo_da_origem(self):
        self.assertIn("google / cpc / promo", _resumo({"s": "google", "m": "cpc", "c": "promo", "ts": 0}))
        self.assertIn("anúncio Meta", _resumo({"fb": "abc", "ts": 0}))


@tagged("post_install", "-at_install", "gz_tracking")
class TestEmissaoEFila(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site = cls.env["website"].create({"name": "Site Rastreamento Teste"})
        cls.site.sudo().write({
            "gz_trk_ativo": True, "gz_trk_meta_pixel_id": "123456789012",
            "gz_trk_meta_token": "TOKEN", "cookies_bar": True,
            "gz_trk_exigir_consentimento": True})
        cls.Trk = cls.env["gz.tracking"]
        cls.Fila = cls.env["gz.tracking.event"]

    def _emitir(self, consentimento=True, **kw):
        return self.Trk._gz_emitir(
            "Purchase", website=self.site, navegador=False,
            contexto={"ip": "1.2.3.4", "ua": "Mozilla/5.0", "consentimento": consentimento},
            dados={"email": "cliente@exemplo.com", "telefone": "48999887766"},
            custom={"value": 99.9, "currency": "BRL"}, **kw)

    def test_emite_com_id_e_dados_criptografados(self):
        event_id = self._emitir(chave="S00001")
        self.assertEqual(event_id, "Purchase.S00001")
        ev = self.Fila.search([("event_id", "=", event_id)])
        self.assertEqual(len(ev), 1)
        user = ev.payload["user_data"]
        self.assertEqual(user["em"], [norm.sha256("cliente@exemplo.com")])
        self.assertEqual(user["ph"], [norm.sha256("5548999887766")])
        self.assertNotIn("cliente@exemplo.com", json.dumps(ev.payload))

    def test_mesma_compra_nao_duplica(self):
        self._emitir(chave="S00002")
        self._emitir(chave="S00002")
        self.assertEqual(self.Fila.search_count([("event_id", "=", "Purchase.S00002")]), 1)

    def test_sem_consentimento_nada_vai_ao_meta(self):
        self._emitir(consentimento=False, chave="S00003")
        self.assertFalse(self.Fila.search([("event_id", "=", "Purchase.S00003")]))

    def test_consentimento_nao_exigido_envia(self):
        self.site.gz_trk_exigir_consentimento = False
        self._emitir(consentimento=False, chave="S00004")
        self.assertTrue(self.Fila.search([("event_id", "=", "Purchase.S00004")]))

    def test_site_desligado_nao_emite(self):
        self.site.gz_trk_ativo = False
        self.assertIsNone(self._emitir(chave="S00005"))

    def test_bot_e_ignorado(self):
        r = self.Trk._gz_emitir("PageView", website=self.site, navegador=False,
                                contexto={"ua": "Googlebot/2.1", "consentimento": True})
        self.assertIsNone(r)

    def test_envio_com_sucesso(self):
        self._emitir(chave="S00006")
        with patch(ALVO_POST, return_value=_resposta()) as post:
            self.Fila._cron_enviar()
        ev = self.Fila.search([("event_id", "=", "Purchase.S00006")])
        self.assertEqual(ev.estado, "enviado")
        corpo = post.call_args.kwargs["json"]
        self.assertEqual(corpo["access_token"], "TOKEN")
        self.assertIn("123456789012", post.call_args.args[0])

    def test_erro_agenda_nova_tentativa_e_depois_descarta(self):
        self._emitir(chave="S00007")
        ev = self.Fila.search([("event_id", "=", "Purchase.S00007")])
        with patch(ALVO_POST, return_value=_resposta(False, '{"error": {"message": "x"}}', 400)):
            self.Fila._cron_enviar()
        self.assertEqual(ev.estado, "erro")
        self.assertTrue(ev.proxima_tentativa)
        ev.tentativas = 4
        ev.proxima_tentativa = False
        with patch(ALVO_POST, return_value=_resposta(False, "falha", 500)):
            self.Fila._cron_enviar()
        self.assertEqual(ev.estado, "descartado")

    def test_falha_de_rede_nao_quebra(self):
        self._emitir(chave="S00008")
        with patch(ALVO_POST, side_effect=OSError("sem rede")):
            self.Fila._cron_enviar()
        self.assertEqual(self.Fila.search([("event_id", "=", "Purchase.S00008")]).estado, "erro")

    def test_codigo_de_teste_vai_junto(self):
        self.site.gz_trk_meta_test_code = "TEST123"
        self._emitir(chave="S00009")
        with patch(ALVO_POST, return_value=_resposta()) as post:
            self.Fila._cron_enviar()
        self.assertEqual(post.call_args.kwargs["json"]["test_event_code"], "TEST123")

    def test_pagina_nunca_leva_o_token(self):
        config = self.site._gz_trk_config_pagina()
        self.assertNotIn("TOKEN", json.dumps(config))
        self.assertTrue(config["capi"])

    def test_json_na_pagina_nao_fecha_o_script(self):
        saida = str(self.site._gz_trk_json({"x": "</script><script>alert(1)</script>"}))
        self.assertNotIn("</script>", saida)

    def test_avisos(self):
        self.site.cookies_bar = False
        self.assertTrue(any("barra de cookies" in a for a in self.site._gz_trk_avisos()))
        self.site.gz_trk_meta_pixel_id = "abc"
        self.assertTrue(any("Pixel" in a for a in self.site._gz_trk_avisos()))

    def test_limpeza(self):
        self._emitir(chave="S00010")
        ev = self.Fila.search([("event_id", "=", "Purchase.S00010")])
        self.env.cr.execute("UPDATE gz_tracking_event SET create_date = now() - interval '61 days' "
                            "WHERE id = %s", (ev.id,))
        self.Fila._cron_limpar()
        self.assertFalse(ev.exists())


@tagged("post_install", "-at_install", "gz_tracking")
class TestEntradaDoNavegador(HttpCase):

    def setUp(self):
        super().setUp()
        self.site = self.env["website"].get_current_website()
        self.site.sudo().write({
            "gz_trk_ativo": True, "gz_trk_meta_pixel_id": "123456789012",
            "gz_trk_meta_token": "TOKEN", "gz_trk_exigir_consentimento": False})

    def _post(self, corpo):
        return self.url_open("/gz_tracking/e", data=json.dumps(corpo),
                             headers={"Content-Type": "application/json"})

    def test_evento_valido_entra_na_fila(self):
        r = self._post({"n": "Contact", "id": "Contact.abc123def", "p": {"content_name": "WhatsApp"}})
        self.assertEqual(r.status_code, 204)
        ev = self.env["gz.tracking.event"].search([("event_id", "=", "Contact.abc123def")])
        self.assertEqual(ev.payload["custom_data"], {"content_name": "WhatsApp"})

    def test_nome_ou_parametro_estranho_e_recusado(self):
        self._post({"n": "<script>", "id": "Xx.abc123def"})
        self._post({"n": "Lead", "id": "Lead.abc123zzz", "p": {"senha": "x", "value": 10}})
        self.assertFalse(self.env["gz.tracking.event"].search([("event_id", "=", "Xx.abc123def")]))
        ev = self.env["gz.tracking.event"].search([("event_id", "=", "Lead.abc123zzz")])
        self.assertEqual(ev.payload.get("custom_data"), {"value": 10})

    def test_pagina_traz_o_script_sem_o_token(self):
        self.site.gz_trk_gtm_id = "GTM-ABC1234"
        html = self.url_open("/").text
        self.assertIn("gz_trk_head", html)
        self.assertIn("GTM-ABC1234", html)
        self.assertNotIn("TOKEN", html)


@tagged("post_install", "-at_install", "gz_tracking")
class TestAuditoria(TransactionCase):
    """Auditoria de 27/09/2026."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.site = cls.env["website"].create({"name": "Site Auditoria"})
        cls.site.sudo().write({"gz_trk_ativo": True, "gz_trk_meta_pixel_id": "123456789012",
                               "gz_trk_meta_token": "TOKEN", "gz_trk_exigir_consentimento": False})
        cls.Fila = cls.env["gz.tracking.event"]

    def _evento(self, n):
        return self.env["gz.tracking"]._gz_emitir(
            "Lead", website=self.site, navegador=False, chave="aud%s" % n,
            contexto={"ua": "Mozilla/5.0"}, custom={"value": n})

    def test_evento_invalido_nao_derruba_o_lote(self):
        for n in range(3):
            self._evento(n)

        def meta(url, json=None, timeout=None):
            eventos = json["data"]
            if len(eventos) > 1:
                return _resposta(False, '{"error": {"message": "invalido"}}', 400)
            if eventos[0]["custom_data"]["value"] == 1:
                return _resposta(False, '{"error": {"message": "invalido"}}', 400)
            return _resposta()
        with patch(ALVO_POST, side_effect=meta):
            self.Fila._cron_enviar()
        estados = {e.event_id: e.estado for e in self.Fila.search([("event_id", "like", "Lead.aud%")])}
        self.assertEqual(estados["Lead.aud0"], "enviado")
        self.assertEqual(estados["Lead.aud2"], "enviado")
        self.assertEqual(estados["Lead.aud1"], "erro")

    def test_visita_nao_aciona_o_envio_na_hora(self):
        with patch.object(type(self.Fila), "_gz_acionar") as acionar:
            self.env["gz.tracking"]._gz_emitir("PageView", website=self.site, navegador=False,
                                               contexto={"ua": "Mozilla/5.0"})
            self.assertFalse(acionar.called)
            self._evento(9)
            self.assertTrue(acionar.called)


@tagged("post_install", "-at_install", "gz_tracking", "gz_adesao_up", "gz_up_ad1t")
class TestCaminhosPrivados(HttpCase):
    """A18 (conselho do autoatendimento, 15/10/2026): página com token no
    endereço — assinatura, documentos do pedido, retomada, termos da
    recepção — não carrega Pixel, GTM nem Clarity. O Pixel e o GA4 mandam o
    endereço inteiro ao Meta e ao Google, e o Clarity grava a tela: o token
    iria junto. Navegador "de verdade" no User-Agent: o `gz_sign` dá página
    neutra a robôs, e o teste precisa da página real."""

    NAVEGADOR = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 "
                               "(KHTML, like Gecko) Chrome/129.0 Mobile Safari/537.36"}

    def setUp(self):
        super().setUp()
        self.site = self.env["website"].get_current_website()
        self.site.sudo().write({
            "gz_trk_ativo": True, "gz_trk_meta_pixel_id": "123456789012",
            "gz_trk_gtm_id": "GTM-ABC1234", "gz_trk_clarity_id": "abcd1234ef",
            "gz_trk_exigir_consentimento": False, "gz_trk_ignorar_internos": False})
        # Idioma do site no endereço (/pt_BR/...): o caminho privado continua privado.
        self.idioma = self.site.default_lang_id.url_code

    def _rastreado(self, caminho):
        html = self.url_open(caminho, headers=self.NAVEGADOR).text
        return "gz_trk_head" in html or "GTM-ABC1234" in html

    def test_caminho_privado_sem_rastreador(self):
        self.assertTrue(self._rastreado("/"), "controle: a página inicial carrega o rastreador")
        for caminho in ("/adesao/documentos/1/x", "/gz/sign/x", "/gz/verificar/ABC123",
                        "/%s/adesao/documentos/1/x" % self.idioma):
            self.assertFalse(self._rastreado(caminho), caminho)
        if self.env["ir.module.module"]._get("gz_clinica_adesao").state == "installed":
            self.assertTrue(self._rastreado("/adesao"), "/adesao não tem token: continua medida")

    def test_lista_vem_do_parametro_com_padrao(self):
        Trk = self.env["gz.tracking"]
        Param = self.env["ir.config_parameter"].sudo()
        self.assertIn("/gz/sign/", Trk._gz_caminhos_privados())
        for privado in ("/my", "/my/orders/7", "/adesao/r/3/abc", "/gz/verificar",
                        "/gz/termos/abc", "/%s/gz/sign/x" % self.idioma):
            self.assertTrue(Trk._gz_caminho_privado(privado), privado)
        for publico in ("/", "/adesao", "/mystuff", "/gz/signo", "/shop/my/x", "", None):
            self.assertFalse(Trk._gz_caminho_privado(publico), publico)
        Param.set_param("gz_tracking.caminhos_privados", " /loja-fechada/ , area ")
        self.assertEqual(Trk._gz_caminhos_privados(), ("/loja-fechada/", "/area"))
        self.assertFalse(Trk._gz_caminho_privado("/gz/sign/x"), "o parâmetro substitui o padrão")
        Param.set_param("gz_tracking.caminhos_privados", " , ")
        self.assertIn("/gz/sign/", Trk._gz_caminhos_privados(), "lista vazia: vale o padrão")


@tagged("post_install", "-at_install", "gz_tracking")
class TestEntradaForjada(HttpCase):

    def setUp(self):
        super().setUp()
        self.site = self.env["website"].get_current_website()
        self.site.sudo().write({"gz_trk_ativo": True, "gz_trk_meta_pixel_id": "123456789012",
                                "gz_trk_meta_token": "TOKEN", "gz_trk_exigir_consentimento": False})

    def test_compra_forjada_e_outro_dominio_sao_recusados(self):
        self.url_open("/gz_tracking/e", data=json.dumps(
            {"n": "Purchase", "id": "Purchase.forjada1", "p": {"value": 99999}}),
            headers={"Content-Type": "application/json"})
        self.url_open("/gz_tracking/e", data=json.dumps(
            {"n": "Lead", "id": "Lead.outrodominio1"}),
            headers={"Content-Type": "application/json", "Origin": "https://malicioso.com"})
        Fila = self.env["gz.tracking.event"]
        self.assertFalse(Fila.search([("event_id", "=", "Purchase.forjada1")]))
        self.assertFalse(Fila.search([("event_id", "=", "Lead.outrodominio1")]))


@tagged("post_install", "-at_install", "gz_tracking", "gz_adesao_up", "gz_up_inta1")
class TestCacheDePagina(HttpCase):
    """A18b (conselho do autoatendimento, 15/10/2026): o cache de página do site
    (`website.page._get_response`) guarda o HTML de um visitante anônimo e o serve a todos.
    O cabeçalho do rastreamento leva o que é só daquela visita — os eventos da sessão (com
    e-mail e telefone para o GTM) e a correspondência avançada do Pixel. A página inicial (`/`)
    é uma `website.page` servida por esse cache."""

    NAVEGADOR = TestCaminhosPrivados.NAVEGADOR
    ROBO = {"User-Agent": "Mozilla/5.0 (compatible; Googlebot/2.1; +http://www.google.com/bot.html)"}

    def setUp(self):
        super().setUp()
        self.site = self.env["website"].get_current_website()
        self.site.sudo().write({
            "gz_trk_ativo": True, "gz_trk_meta_pixel_id": "123456789012",
            "gz_trk_gtm_id": "GTM-ABC1234", "gz_trk_exigir_consentimento": False,
            "gz_trk_ignorar_internos": False, "gz_trk_meta_correspondencia": False})
        self.assertTrue(self.env["website.page"].search_count([("url", "=", "/")]),
                        "controle: a página inicial é uma website.page (a que o cache guarda)")
        # Cada teste começa com o cache vazio (outro teste pode ter visitado "/").
        self.env.registry.clear_cache("templates")

    def _visita(self, sessao=None, cabecalhos=None):
        """Visita anônima NOVA (outra sessão, outro navegador) à página inicial."""
        self.authenticate(None, None, session_extra=sessao)
        return self.url_open("/", headers=cabecalhos or self.NAVEGADOR).text

    def test_eventos_de_uma_sessao_nao_vao_para_outra(self):
        evento = {"name": "Lead", "id": "Lead.sessaoA00001", "meta": {}, "server": True,
                  "ga4": {}, "user": {"email": "ana.sessao.a@exemplo.com"}}
        primeira = self._visita({"gz_trk_eventos": [evento]})
        self.assertIn("Lead.sessaoA00001", primeira, "controle: a sessão A recebe o evento dela")
        segunda = self._visita()
        self.assertIn("gz_trk_head", segunda, "controle: a sessão B também é medida")
        self.assertNotIn("Lead.sessaoA00001", segunda,
                         "a sessão B recebeu, pelo cache da página, o evento da sessão A")
        self.assertNotIn("ana.sessao.a@exemplo.com", segunda)

    def test_correspondencia_avancada_nao_vai_para_outro_visitante(self):
        self.site.sudo().gz_trk_meta_correspondencia = True
        dados = {"email": "bia.visitante@exemplo.com", "telefone": "48999887766",
                 "external_id": "p424242"}
        with patch.object(type(self.env["gz.tracking"]), "_gz_dados_visitante",
                          return_value=dados):
            primeira = self._visita()
        self.assertIn("bia.visitante@exemplo.com", primeira, "controle: a correspondência dela")
        segunda = self._visita()
        self.assertNotIn("bia.visitante@exemplo.com", segunda,
                         "o visitante seguinte recebeu, pelo cache, os dados do anterior")
        self.assertNotIn("p424242", segunda)

    def test_visita_de_robo_nao_congela_a_pagina_sem_rastreador(self):
        robo = self._visita(cabecalhos=self.ROBO)
        self.assertNotIn("gz_trk_head", robo, "controle: robô não é medido")
        pessoa = self._visita()
        self.assertIn("gz_trk_head", pessoa,
                      "a página do robô (sem rastreador) ficou no cache e foi servida à pessoa")

    def test_robo_nao_recebe_do_cache_a_pagina_com_rastreador(self):
        self.assertIn("gz_trk_head", self._visita(), "controle: a pessoa é medida")
        self.assertNotIn("gz_trk_head", self._visita(cabecalhos=self.ROBO),
                         "o robô recebeu do cache a página da pessoa, com o rastreador")

    def test_visitante_conhecido_recebe_os_dados_dele_e_nao_a_pagina_do_cache(self):
        """Correspondência avançada ligada: o primeiro visitante (desconhecido) deixa a página
        no cache; o seguinte, que o site já conhece, tem de receber os DADOS DELE."""
        self.site.sudo().gz_trk_meta_correspondencia = True
        self.assertNotIn("cris.conhecida@exemplo.com", self._visita())
        dados = {"email": "cris.conhecida@exemplo.com", "external_id": "p515151"}
        with patch.object(type(self.env["gz.tracking"]), "_gz_dados_visitante",
                          return_value=dados):
            conhecida = self._visita()
        self.assertIn("cris.conhecida@exemplo.com", conhecida,
                      "a visitante conhecida recebeu do cache a página sem os dados dela")
        self.assertIn("p515151", conhecida)

    def test_pagina_sem_dado_de_visitante_continua_no_cache(self):
        """Guarda: a correção não desliga o cache das páginas comuns."""
        self._visita()
        with patch.object(type(self.env["gz.tracking"]), "_gz_config_pagina",
                          autospec=True) as montar:
            self.assertIn("gz_trk_head", self._visita())
        self.assertFalse(montar.called, "a segunda visita deveria vir do cache")

    def test_troca_de_senha_e_cadastro_sao_privados(self):
        """A2: o convite e a redefinição de senha levam o token no endereço (?token=...)."""
        Trk = self.env["gz.tracking"]
        for privado in ("/web/reset_password", "/web/signup",
                        "/%s/web/signup" % self.site.default_lang_id.url_code):
            self.assertTrue(Trk._gz_caminho_privado(privado), privado)
        for publico in ("/web/login", "/web/signupx", "/web/reset_passwordx"):
            self.assertFalse(Trk._gz_caminho_privado(publico), publico)
        Param = self.env["ir.config_parameter"].sudo()
        Param.set_param("auth_signup.reset_password", "True")
        Param.set_param("auth_signup.invitation_scope", "b2c")
        self.authenticate(None, None)
        self.assertIn("gz_trk_head", self.url_open("/web/login", headers=self.NAVEGADOR).text,
                      "controle: a tela de entrada do site é medida")
        for caminho in ("/web/reset_password", "/web/signup"):
            resposta = self.url_open(caminho, headers=self.NAVEGADOR)
            self.assertEqual(resposta.status_code, 200, caminho)
            self.assertNotIn("gz_trk_head", resposta.text, caminho)

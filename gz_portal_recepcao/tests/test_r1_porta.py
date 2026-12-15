# -*- coding: utf-8 -*-
"""A porta única da Gestão de Contratos (R1): quem não é da área, ou não é DESTA unidade, recebe o
MESMO 404 neutro em toda rota; nenhuma rota da área existe sem a porta; cabeçalhos privados e layout
sem rastreador.

Vermelhos (o módulo é novo: contra a tag `n67` nenhum destes passa — as rotas não existem e a
varredura não acha a porta)."""
import re

from odoo.tests import HttpCase, tagged

from .comum import AREA, CenarioRecepcao

#: as rotas do módulo que NÃO são da área: o portal do Odoo, fechado para o grupo (login.py)
ROTAS_DO_PORTAL = {"/my", "/my/home", "/my/account", "/my/deactivate_account"}
ID_FORJADOS = ("0", "999999999", "99999999999", "%D9%A1%D9%A2", "12.0", "-1", "abc")


@tagged("post_install", "-at_install", "gz_up_fr1", "gz_portal_recepcao")
class TestR1Porta(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_recepcao()

    def _corpo_neutro(self, resposta):
        self.assertEqual(resposta.status_code, 404, resposta.text[:300])
        self.assertIn("Página não disponível", resposta.text)
        return resposta.content

    # ── quem não é da área ─────────────────────────────────────────────
    def test_portal_sem_o_grupo_recebe_404_em_toda_rota(self):
        pedido = self.dados[self.u1.id]["conferir_cadastro"]
        self._entrar(self.portal_sem_grupo)
        corpos = set()
        for caminho in (AREA, AREA + "/unidade", AREA + "/pedido/%d" % pedido.id,
                        AREA + "/pedido/%d/foto/foto_conta" % pedido.id,
                        AREA + "/pedido/%d/historico" % pedido.id):
            with self.subTest(caminho=caminho):
                corpos.add(self._corpo_neutro(self._get(caminho)))
        self.assertEqual(len(corpos), 1, "a recusa tem de ser a MESMA página")
        self.assertFalse(self.env["gz.recepcao.log"].search_count(
            [("usuario_id", "=", self.portal_sem_grupo.id), ("ato", "=", "viu_foto")]))

    def test_interno_nao_entra_na_area(self):
        self._entrar(self.interno)
        self._corpo_neutro(self._get(AREA))

    def test_sem_login_vai_ao_login(self):
        self.authenticate(None, None)
        resposta = self._get(AREA)
        self.assertIn(resposta.status_code, (302, 303))
        self.assertIn("/web/login", resposta.headers["Location"])

    # ── outra unidade, id forjado: o mesmo 404 ─────────────────────────
    def test_pedido_de_outra_unidade_e_inexistente_sao_o_mesmo_404(self):
        de_u2 = self.dados[self.u2.id]["conferir_cadastro"]
        proprio = self.dados[self.u1.id]["conferir_cadastro"]
        self._entrar(self.recep[self.u1.id])
        self.assertEqual(self._get(AREA + "/pedido/%d" % proprio.id).status_code, 200)
        corpos = set()
        caminhos = [AREA + "/pedido/%d" % de_u2.id,
                    AREA + "/pedido/%d/foto/foto_conta" % de_u2.id,
                    AREA + "/pedido/%d/historico" % de_u2.id,
                    AREA + "/pedido/%d/foto/dependente_ids" % proprio.id,
                    AREA + "/pedido/%d/foto/foto_selfie" % proprio.id]   # sem selfie
        caminhos += [AREA + "/pedido/%s" % forjado for forjado in ID_FORJADOS]
        for caminho in caminhos:
            with self.subTest(caminho=caminho):
                corpos.add(self._corpo_neutro(self._get(caminho)))
        self.assertEqual(len(corpos), 1)
        self.assertFalse(self.env["gz.recepcao.log"].search_count(
            [("pedido_id", "=", de_u2.id)]), "nada da outra unidade foi lido")

    def test_pedido_sem_unidade_nao_e_de_ninguem(self):
        pedido = self.dados[self.u1.id]["conferir"]
        pedido.sudo().company_id = False
        self._entrar(self.recep[self.u1.id])
        self._corpo_neutro(self._get(AREA + "/pedido/%d" % pedido.id))
        self.assertNotIn(pedido.name, self._get(AREA).text)

    def test_recepcao_de_duas_unidades_so_ve_a_escolhida(self):
        de_u1 = self.dados[self.u1.id]["conferir_cadastro"]
        de_u2 = self.dados[self.u2.id]["conferir_cadastro"]
        self._entrar(self.recep_12)
        resposta = self._get(AREA)
        self.assertEqual(resposta.status_code, 303)
        self.assertTrue(resposta.headers["Location"].endswith(AREA + "/unidade"))
        self.assertEqual(self._escolher(self.u2).status_code, 303)
        self.assertEqual(self._get(AREA + "/pedido/%d" % de_u2.id).status_code, 200)
        self._corpo_neutro(self._get(AREA + "/pedido/%d" % de_u1.id))
        lista = self._get(AREA + "?aba=conferir").text  # obra 0811 (D-V1): a fila, não o Meu dia
        self.assertIn(de_u2.name, lista)
        self.assertNotIn(de_u1.name, lista)

    def test_unidade_forjada_nunca_amplia(self):
        self._entrar(self.recep_12)
        for forjada in (str(self.u3.id), "abc", "", "%d,%d" % (self.u1.id, self.u3.id)):
            with self.subTest(unidade=forjada):
                resposta = self._post(AREA + "/unidade", {"unidade": forjada},
                                      pagina=AREA + "/unidade")
                self._corpo_neutro(resposta)
        # Continua sem unidade escolhida (vai para a escolha), nunca na U3.
        self.assertTrue(self._get(AREA).headers["Location"].endswith(AREA + "/unidade"))

    def test_tirar_a_unidade_ou_o_grupo_vale_na_proxima_requisicao(self):
        recep = self.recep[self.u1.id]
        pedido = self.dados[self.u1.id]["conferir_cadastro"]
        self._entrar(recep)
        self.assertEqual(self._get(AREA + "/pedido/%d" % pedido.id).status_code, 200)
        self.u1.gz_rc_ligada = False                                     # a chave da unidade
        resposta = self._get(AREA)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("ainda não está ligada", resposta.text)
        self.assertNotIn(pedido.name, resposta.text)
        ficha = self._get(AREA + "/pedido/%d" % pedido.id)
        self.assertIn("ainda não está ligada", ficha.text)
        self.assertNotIn(pedido.t_nome, ficha.text)
        self.assertEqual(self.env["gz.recepcao.log"].search_count(
            [("pedido_id", "=", pedido.id), ("ato", "=", "abriu_pedido")]), 1,
            "com a unidade desligada, nada do pedido foi lido")
        self.u1.gz_rc_ligada = True
        self.assertEqual(self._get(AREA + "/pedido/%d" % pedido.id).status_code, 200)
        recep.sudo().write({"group_ids": [(3, self.env.ref("gz_portal_recepcao."
                                                          "group_recepcao_contratos").id)]})
        self._corpo_neutro(self._get(AREA + "/pedido/%d" % pedido.id))

    # ── nenhuma rota sem a porta ───────────────────────────────────────
    def test_varredura_toda_rota_da_area_passa_pela_porta(self):
        mapa = self.env["ir.http"].routing_map()
        da_area, do_modulo = [], []
        for regra in mapa.iter_rules():
            endpoint = regra.endpoint
            modulo = getattr(endpoint, "__module__", "") or ""
            caminho = regra.rule
            if caminho == AREA or caminho.startswith(AREA + "/"):
                da_area.append((caminho, endpoint))
            if modulo.startswith("odoo.addons.gz_portal_recepcao."):
                do_modulo.append((caminho, endpoint))
        self.assertGreaterEqual(len(da_area), 7, [c for c, _e in da_area])
        for caminho, endpoint in da_area:
            with self.subTest(rota=caminho):
                self.assertTrue(getattr(endpoint, "gz_porta", False),
                                "rota da área sem a porta: %s" % caminho)
                self.assertEqual(endpoint.routing.get("auth"), "user")
                self.assertFalse(endpoint.routing.get("website"))
        for caminho, endpoint in do_modulo:
            with self.subTest(rota_do_modulo=caminho):
                self.assertFalse(caminho.startswith("/recepcao/api"),
                                 "/recepcao/api é da extensão Chrome")
                self.assertTrue(getattr(endpoint, "gz_porta", False) or caminho in ROTAS_DO_PORTAL,
                                "rota do módulo fora da porta e fora da lista: %s" % caminho)

    # ── cabeçalhos e layout ────────────────────────────────────────────
    def test_cabecalhos_privados_em_toda_resposta(self):
        pedido = self.dados[self.u1.id]["conferir_cadastro"]
        self._entrar(self.recep_12)
        respostas = {"303": self._get(AREA), "200": self._get(AREA + "/unidade"),
                     "404": self._get(AREA + "/pedido/999999999")}
        self._escolher(self.u1)
        respostas["foto"] = self._get(AREA + "/pedido/%d/foto/foto_conta" % pedido.id)
        for nome, resposta in respostas.items():
            with self.subTest(resposta=nome):
                self.assertIn("no-store", resposta.headers.get("Cache-Control", ""))
                self.assertEqual(resposta.headers.get("Referrer-Policy"), "no-referrer")
                self.assertIn("noindex", resposta.headers.get("X-Robots-Tag", ""))
                self.assertEqual(resposta.headers.get("X-Content-Type-Options"), "nosniff")
                self.assertIn("frame-ancestors 'none'",
                              resposta.headers.get("Content-Security-Policy", ""))
        self.assertNotIn("ETag", respostas["foto"].headers)

    def test_layout_proprio_sem_rastreador(self):
        self._entrar(self.recep[self.u1.id])
        html = self._get(AREA).text
        for proibido in ("clarity", "googletagmanager", "gtag(", "fbq(", "connect.facebook",
                         "fonts.googleapis", "/web/assets/"):
            with self.subTest(proibido=proibido):
                self.assertNotIn(proibido, html.lower())
        scripts = re.findall(r"<script[^>]*src=\"([^\"]+)\"", html)
        self.assertTrue(scripts)
        self.assertTrue(all(src.startswith("/gz_portal_recepcao/static/") for src in scripts),
                        scripts)
        self.assertNotIn("<script>", html, "nenhum script embutido (CSP só do próprio site)")

    def test_sair_so_por_post_com_token(self):
        self._entrar(self.recep[self.u1.id])
        self.assertEqual(self._get(AREA + "/sair").status_code, 405)
        sem_token = self.url_open(AREA + "/sair", data={"x": "1"}, allow_redirects=False)
        self.assertEqual(sem_token.status_code, 400)
        self.assertEqual(self._get(AREA).status_code, 200, "continua logada")
        saiu = self._post(AREA + "/sair", {})
        self.assertEqual(saiu.status_code, 303)
        self.assertIn("/web/login", self._get(AREA).headers.get("Location", ""))
        self.assertTrue(self.env["gz.recepcao.log"].search_count(
            [("usuario_id", "=", self.recep[self.u1.id].id), ("ato", "=", "saiu")]))

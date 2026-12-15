# -*- coding: utf-8 -*-
"""Aba "Contratos parados" com link de várias unidades (PAR2, entrega 1710b).

Pedido do dono (17/10/2026): um link com várias unidades (a secretária que cobre a outra; o
Comercial com todas) e o seletor de unidade na página. Os parados seguem a regra POR CONJUNTO:
lista, contador, reenvio e WhatsApp de uma das unidades do link — e a mensagem e o rodapé são da
unidade DO PEDIDO.

Junto, os achados da auditoria da par1 que pesam mais com cinco unidades num link: P2 (a recusa
das rotas novas conta no teto da hora), P3 (a aba filtra e conta no banco, sem o teto silencioso
de 2000 candidatos) e o texto padrão do WhatsApp neutro (inclusão não é "cadastro").

Cada teste falha em `entrega-1710a`. O acesso é pela ROTA (HttpCase), com TRÊS unidades: duas no
link e uma fora. O WhatsApp é sempre simulado.
"""
import importlib.util
import os
import re
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from odoo import Command, fields
from odoo.modules.module import get_module_path
from odoo.tests import HttpCase, tagged

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor

from .test_adesao import ENVIO, _Base

NAVEGADOR = ("Mozilla/5.0 (Linux; Android 14; SM-A146M) AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/126.0 Mobile Safari/537.36")
CPFS = {"A": "529.982.247-25", "B": "111.444.777-35", "C": "390.533.447-05"}
CELS = {"A": "48999887766", "B": "48988776655", "C": "48977665544"}
TEXTO_ANTIGO = ("Olá {nome}, aqui é da {unidade}. Estou aqui para ajudar você a concluir o seu "
                "cadastro.")
TEXTO_NOVO = ("Olá {nome}, aqui é da {unidade}. Estou aqui para ajudar você a concluir o seu "
              "pedido.")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_par2")
class TestParadosMultiunidade(HttpCase, _Base):
    """Testes da tarefa PAR2 (autoatendimento instalado)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        env = cls.env
        cls.cen = {}
        for chave in ("A", "B", "C"):
            titular, vinculo = cls._cenario(env, cpf=CPFS[chave], sufixo=" P2%s" % chave)
            unidade = vinculo.convenio_id.convenio_company_id
            unidade.partner_id.tz = "America/Sao_Paulo"
            unidade.write({"gz_adesao_nome_unidade": "Convsul Unidade %s" % chave,
                           "gz_adesao_whatsapp_recepcao": "48 9911%s-2222" % "ABC".index(chave)})
            cls.cen[chave] = (titular, vinculo, unidade)
        cls.emp = {chave: valor[2] for chave, valor in cls.cen.items()}
        agora = fields.Datetime.now()
        cls.p = {}
        for chave, dias in (("A", 1), ("B", 2), ("C", 3)):
            cls.p[chave] = cls._pedido(chave, estado="aguardando_assinatura",
                                       identificada_em=agora - timedelta(days=dias))
            # O termo ainda a assinar (sem ele, a fila não manda o "assinar": não vale mais).
            termo = env["gz.contrato"].create({
                "tipo_id": env.ref("gz_contratos_clinica.tipo_termo_inclusao").id,
                "company_id": cls.emp[chave].id, "vinculo_id": cls.cen[chave][1].id})
            termo.with_context(gz_contrato_interno=True).write({"estado": "em_assinatura"})
            cls.p[chave].contrato_id = termo
        cls.p["B2"] = cls._pedido("B", estado="identificada", tipo="cadastro",
                                  titular_id=False, titular_vinculo_id=False,
                                  t_nome="Beto Cadastro Novo",
                                  identificada_em=agora - timedelta(days=4))

    @classmethod
    def _pedido(cls, chave, **vals):
        titular, vinculo, unidade = cls.cen[chave]
        dados = {"titular_id": titular.id, "titular_vinculo_id": vinculo.id,
                 "convenio_id": vinculo.convenio_id.id, "company_id": unidade.id,
                 "cpf": re.sub(r"\D", "", CPFS[chave]), "tipo": "inclusao",
                 "celular": CELS[chave]}
        dados.update(vals)
        return cls.env["gz.clinica.adesao"].sudo().create(dados)

    def setUp(self):
        super().setUp()
        self.opener.headers["User-Agent"] = NAVEGADOR
        self.enviados = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source="generic", **kw:
                      self.enviados.append({"fone": fone, "texto": texto, "fonte": source})
                      or {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)

    # ── auxiliares ──────────────────────────────────────────────────────
    def _link(self, chaves, nome="Comercial — várias", como_antes=False):
        """Cria, gera e entra. `como_antes`: pelo `company_id` de uma unidade (o caminho da
        19.0.5.9.0) — o vermelho do teste é então o comportamento, não o campo novo."""
        empresas = self.env["res.company"].browse([self.emp[c].id for c in chaves])
        vals = {"company_id": empresas.id} if como_antes else {
            "company_ids": [Command.set(empresas.ids)]}
        link = self.env["gz.termo.link"].create(dict(vals, name=nome))
        url = (link.action_gerar().get("context") or {}).get("default_url") or ""
        resposta = self.url_open("/gz/termos/%s" % url.rsplit("/gz/termos/", 1)[1],
                                 allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        return link

    def _parados(self, **params):
        return self.url_open("/gz/termos/painel", params=dict(params, aba="parados"),
                             allow_redirects=False)

    @staticmethod
    def _ids(html):
        return {int(n) for n in re.findall(r'/gz/termos/painel/whatsapp/(\d+)"', html)}

    @staticmethod
    def _contador(html):
        achado = re.search(r'Contratos parados\s*<span class="gz-contador">\s*(\d+)\s*</span>',
                           html)
        return int(achado.group(1)) if achado else None

    def _csrf(self, html):
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def _neutro(self):
        resposta = self.url_open("/gz/termos/%s" % ("z" * 43), allow_redirects=False)
        self.assertEqual(resposta.status_code, 404)
        return resposta.content

    def _logs(self, **filtro):
        return self.env["gz.termo.link.log"].sudo().search(
            [(chave, "=", valor) for chave, valor in filtro.items()])

    def _envios(self, pedido):
        return self.env["gz.clinica.adesao.envio"].sudo().search(
            [("adesao_id", "=", pedido.id), ("chave", "like", "%:pagina:%")])

    # ── link de duas unidades ───────────────────────────────────────────
    def test_duas_unidades_lista_conta_e_o_seletor_filtra(self):
        self._link("AB")
        de_ab = {self.p["A"].id, self.p["B"].id, self.p["B2"].id}
        html = self._parados().text
        self.assertEqual(self._ids(html), de_ab, "parados das duas unidades do link, só delas")
        self.assertNotIn(self.p["C"].name, html)
        self.assertEqual(self._contador(html), 3)
        self.assertIn('<th scope="col">Unidade</th>', html)
        for chave in ("A", "B2"):
            linha = html.split('/gz/termos/painel/whatsapp/%s"' % self.p[chave].id)[0]
            linha = linha.rsplit("<tr", 1)[1]
            self.assertIn('data-rotulo="Unidade">Convsul Unidade %s<' % chave[0], linha,
                          "a coluna mostra o nome público da unidade do pedido")
        # O seletor: lista e os DOIS contadores (aba ativa e aba ao lado).
        so_b = self._parados(unidade=str(self.emp["B"].id)).text
        self.assertEqual(self._ids(so_b), {self.p["B"].id, self.p["B2"].id})
        self.assertEqual(self._contador(so_b), 2)
        assinados = self.url_open("/gz/termos/painel", params={"unidade": str(self.emp["A"].id)},
                                  allow_redirects=False).text
        self.assertEqual(self._contador(assinados), 1, "o contador segue a unidade escolhida")
        # A unidade passa para o formulário do reenvio (como a busca e o período).
        self.assertRegex(so_b, r'name="unidade" value="%s"' % self.emp["B"].id)
        # Valor forjado (a C, que não é do link) é ignorado: as duas do link, nunca a C.
        forjado = self._parados(unidade=str(self.emp["C"].id)).text
        self.assertEqual(self._ids(forjado), de_ab)
        self.assertEqual(self._contador(forjado), 3)

    def test_whatsapp_e_reenvio_com_a_unidade_do_pedido(self):
        self.emp["B"].gz_adesao_whatsapp_parados_texto = "Oi {nome}! Aqui é a {unidade}."
        link = self._link("AB")
        resposta = self.url_open("/gz/termos/painel/whatsapp/%s" % self.p["B"].id,
                                 allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        texto = parse_qs(urlsplit(resposta.headers["Location"]).query)["text"][0]
        self.assertEqual(texto, "Oi Marina! Aqui é a Convsul Unidade B.",
                         "o texto e o nome são da unidade DO PEDIDO, não da primeira do link")
        self.assertEqual(self._logs(link_id=link.id, acao="whatsapp").company_id, self.emp["B"])
        csrf = self._csrf(self._parados().text)
        reenvio = self.url_open("/gz/termos/painel/reenviar/%s" % self.p["B"].id, data={
            "csrf_token": csrf, "periodo": "30", "unidade": str(self.emp["B"].id)},
            allow_redirects=False)
        self.assertEqual(reenvio.status_code, 200)
        self.assertIn("Link reenviado", reenvio.text)
        self.assertRegex(reenvio.text, r'<option value="%s"[^>]*selected' % self.emp["B"].id,
                         "depois do reenvio, a página volta com a mesma unidade no seletor")
        envio = self._envios(self.p["B"])
        self.assertEqual(envio.company_id, self.emp["B"])
        self.assertEqual(self._logs(link_id=link.id, acao="reenviou").company_id, self.emp["B"])
        self.env["gz.clinica.adesao"]._cron_envios()
        saida = [e for e in self.enviados if (e["fonte"] or "").startswith("gz_clinica_adesao_fila")]
        self.assertEqual(len(saida), 1)
        self.assertIn("recepção Convsul Unidade B, WhatsApp (48) 99111-2222", saida[0]["texto"],
                      "o rodapé é o da unidade do pedido")

    def test_pedido_de_unidade_fora_do_link_404(self):
        link = self._link("AB")
        neutro = self._neutro()
        csrf = self._csrf(self._parados().text)
        for resposta in (
                self.url_open("/gz/termos/painel/whatsapp/%s" % self.p["C"].id,
                              allow_redirects=False),
                self.url_open("/gz/termos/painel/reenviar/%s" % self.p["C"].id,
                              data={"csrf_token": csrf}, allow_redirects=False)):
            self.assertEqual(resposta.status_code, 404)
            self.assertEqual(resposta.content, neutro)
            self.assertNotIn("Location", resposta.headers)
        self.assertFalse(self._envios(self.p["C"]))
        self.assertFalse(self._logs(link_id=link.id, acao="whatsapp"))
        self.assertEqual(len(self._logs(link_id=link.id, acao="negado")), 2)
        # O link de uma unidade só continua vendo só a dele.
        self._link("A", "Ana — só A")
        self.assertEqual(self._ids(self._parados().text), {self.p["A"].id})
        self.assertEqual(self.url_open("/gz/termos/painel/whatsapp/%s" % self.p["B"].id,
                                       allow_redirects=False).status_code, 404)

    # ── P2: a recusa das rotas novas conta no teto da hora ──────────────
    def test_recusa_das_rotas_novas_conta_no_teto(self):
        link = self._link("A", "Ana — só A", como_antes=True)
        csrf = self._csrf(self._parados().text)
        self.env["gz.termo.link.log"].sudo().create([{
            "acao": "negado", "link_id": link.id, "company_id": self.emp["A"].id}
            for _i in range(60)])
        for resposta in (
                self.url_open("/gz/termos/painel/whatsapp/%s" % self.p["C"].id,
                              allow_redirects=False),
                self.url_open("/gz/termos/painel/reenviar/%s" % self.p["C"].id,
                              data={"csrf_token": csrf}, allow_redirects=False),
                self.url_open("/gz/termos/painel/whatsapp/%s" % self.p["A"].id,
                              allow_redirects=False)):
            self.assertEqual(resposta.status_code, 429,
                             "60 recusas na hora: varrer ids para de ser de graça")
        self.assertEqual(len(self._logs(link_id=link.id, acao="negado")), 60)
        self.assertFalse(self._logs(link_id=link.id, acao="whatsapp"))

    # ── P3: a aba filtra e conta no banco ───────────────────────────────
    def test_aba_filtra_no_banco_sem_teto_silencioso(self):
        agora = fields.Datetime.now()
        mais = self.env["gz.clinica.adesao"]
        for horas in (5, 6, 7):
            mais |= self._pedido("A", estado="aguardando_assinatura",
                                 identificada_em=agora - timedelta(hours=horas))
        # Mais novos que os parados, e NÃO parados (na conferência com tudo assinado): com o
        # teto antigo de candidatos (os mais novos primeiro), eles ocupavam as vagas e os
        # parados sumiam da lista e do total sem aviso.
        for _i in range(3):
            self._pedido("A", estado="pendente", identificada_em=agora)
        self._link("A", "Ana — só A", como_antes=True)
        with patch("odoo.addons.gz_clinica_adesao.models.pagina_parados.PARADOS_LIMITE", 2,
                   create=True):
            html = self._parados().text
        esperados = set((mais | self.p["A"]).ids)
        self.assertEqual(self._ids(html), esperados)
        self.assertEqual(self._contador(html), 4)

    def test_dominio_dos_parados_e_o_mesmo_criterio_da_situacao(self):
        Adesao = self.env["gz.clinica.adesao"].sudo()
        termo = self.env["gz.contrato"].create({
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_inclusao").id,
            "company_id": self.emp["A"].id, "vinculo_id": self.cen["A"][1].id})
        assinado = self.env["gz.contrato"].create({
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_inclusao").id,
            "company_id": self.emp["A"].id, "vinculo_id": self.cen["A"][1].id})
        cancelado = self.env["gz.contrato"].create({
            "tipo_id": self.env.ref("gz_contratos_clinica.tipo_termo_inclusao").id,
            "company_id": self.emp["A"].id, "vinculo_id": self.cen["A"][1].id})
        termo.with_context(gz_contrato_interno=True).write({"estado": "em_assinatura"})
        assinado.with_context(gz_contrato_interno=True).write({"estado": "assinado"})
        cancelado.with_context(gz_contrato_interno=True).write({"estado": "cancelado"})
        casos = Adesao
        for vals in ({"estado": "identificada"}, {"estado": "identificando", "celular": False},
                     {"estado": "aguardando_assinatura"}, {"estado": "pendente"},
                     {"estado": "pendente", "termo_alerta": "recusado"},
                     {"estado": "pendente", "termo_alerta": "vencido"},
                     {"estado": "pendente", "contrato_id": termo.id},
                     {"estado": "pendente", "contrato_id": assinado.id},
                     {"estado": "pendente", "contrato_id": cancelado.id},
                     {"estado": "pendente", "termo_ids": [Command.set([termo.id])]},
                     {"estado": "pendente", "contrato_id": assinado.id,
                      "termo_ids": [Command.set([assinado.id, cancelado.id])]},
                     {"estado": "concluida"}, {"estado": "cancelada"},
                     {"estado": "concluida", "termo_alerta": "recusado"}):
            casos |= self._pedido("A", **vals)
        no_banco = Adesao.search(Adesao._gz_parado_dominio() + [("id", "in", casos.ids)])
        em_python = casos.filtered(lambda p: p._gz_parado_situacao())
        self.assertEqual(no_banco, em_python)
        self.assertEqual(len(em_python), 6, "premissa: 6 dos 14 casos são parados")

    # ── texto padrão do WhatsApp, neutro ────────────────────────────────
    def test_texto_padrao_do_whatsapp_neutro_e_migracao(self):
        nova = self.env["res.company"].create({"name": "Unidade nova PAR2"})
        self.assertEqual(nova.gz_adesao_whatsapp_parados_texto, TEXTO_NOVO)
        self._link("B", "Bia — só B", como_antes=True)
        self.emp["B"].gz_adesao_whatsapp_parados_texto = False
        for chave, nome in (("B", "Marina"), ("B2", "Beto")):
            resposta = self.url_open("/gz/termos/painel/whatsapp/%s" % self.p[chave].id,
                                     allow_redirects=False)
            texto = parse_qs(urlsplit(resposta.headers["Location"]).query)["text"][0]
            self.assertEqual(texto, "Olá %s, aqui é da Convsul Unidade B. Estou aqui para "
                                    "ajudar você a concluir o seu pedido." % nome,
                             "inclusão e cadastro novo: o mesmo texto, sem 'cadastro'")
        # A migração troca só o padrão antigo; o texto editado e o vazio ficam.
        self.emp["A"].gz_adesao_whatsapp_parados_texto = "  %s  " % TEXTO_ANTIGO
        self.emp["B"].gz_adesao_whatsapp_parados_texto = "Oi {nome}, é a {unidade}: cadastro."
        self.emp["C"].gz_adesao_whatsapp_parados_texto = False
        caminho = os.path.join(get_module_path("gz_clinica_adesao"), "migrations",
                               "19.0.5.10.0", "post-10-whatsapp-parados.py")
        self.assertTrue(os.path.exists(caminho), "a migração existe na pasta da versão")
        especificacao = importlib.util.spec_from_file_location("gz_mig_par2_whats", caminho)
        modulo = importlib.util.module_from_spec(especificacao)
        especificacao.loader.exec_module(modulo)
        self.env.flush_all()
        modulo.migrate(self.env.cr, "19.0.5.9.0")
        self.env.invalidate_all()
        self.assertEqual(self.emp["A"].gz_adesao_whatsapp_parados_texto, TEXTO_NOVO)
        self.assertEqual(self.emp["B"].gz_adesao_whatsapp_parados_texto,
                         "Oi {nome}, é a {unidade}: cadastro.")
        self.assertFalse(self.emp["C"].gz_adesao_whatsapp_parados_texto)

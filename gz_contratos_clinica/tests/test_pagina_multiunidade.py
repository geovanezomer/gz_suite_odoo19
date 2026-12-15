# -*- coding: utf-8 -*-
"""Página dos termos: link com várias unidades e o seletor "Unidade" (PAR2, entrega 1710b).

Pedido do dono (17/10/2026): dar acesso a mais de uma empresa por link (a secretária que cobre a
outra; o Comercial com todas, para a visão 360) e, na página, um seletor de unidade.

A regra de sempre vale POR CONJUNTO: o que comparava com "a unidade do link" passa a ser
"unidade ∈ unidades do link" — lista, download, registro e regras de acesso. O seletor só aceita
unidade do link: valor forjado é ignorado, nunca amplia. Com uma unidade, a página é a de antes.

Cada teste falha em `entrega-1710a` (o link não tinha `company_ids`, a página não tinha seletor
nem coluna, a recusa não contava no teto, não havia a migração). O acesso é exercido pela ROTA
(HttpCase) com TRÊS unidades: duas no link e uma fora dele. Passa sem o autoatendimento (a aba dos
parados é testada em `gz_clinica_adesao/tests/test_parados_multiunidade.py`).
"""
import base64
import hashlib
import importlib.util
import os
import re
import secrets
from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.modules.module import get_module_path
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

NAVEGADOR = ("Mozilla/5.0 (Linux; Android 14; SM-A146M) AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/126.0 Mobile Safari/537.36")


class _Cenario:
    """Três unidades (A, B, C), um convênio de cada, um "válido em todas" e termos assinados."""

    @classmethod
    def _montar(cls, env):
        cls.pdfs = {}
        Empresa = env["res.company"]
        cls.emp_a = Empresa.create({"name": "Convsul Unidade A (PAR2)", "city": "Morro da Fumaça"})
        cls.emp_b = Empresa.create({"name": "Convsul Unidade B (PAR2)", "city": "Forquilhinha"})
        cls.emp_c = Empresa.create({"name": "Convsul Unidade C (PAR2)", "city": "Içara"})
        (cls.emp_a | cls.emp_b | cls.emp_c).partner_id.write({"tz": "America/Sao_Paulo"})
        Parceiro = env["res.partner"]

        def convenio(nome, empresa=None):
            return Parceiro.create({"name": nome, "is_company": True, "is_convenio": True,
                                    "convenio_company_id": empresa.id if empresa else False})

        conv_a = convenio("Cooperativa A (PAR2)", cls.emp_a)
        conv_b = convenio("Cooperativa B (PAR2)", cls.emp_b)
        conv_c = convenio("Cooperativa C (PAR2)", cls.emp_c)
        conv_todas = convenio("Convênio em todas (PAR2)")

        def vinculo(nome, conv, uc):
            paciente = Parceiro.create({"name": nome, "is_paciente": True,
                                        "data_nascimento": NASCIMENTO_ADULTO})
            return env["gz.clinica.paciente.convenio"].create({
                "paciente_id": paciente.id, "convenio_id": conv.id, "numero_identificacao": uc})

        agora = fields.Datetime.now()
        v_a = vinculo("Alice Unidade A", conv_a, "UC-PAR2-A")
        v_b = vinculo("Bruno Unidade B", conv_b, "UC-PAR2-B")
        v_c = vinculo("Clara Unidade C", conv_c, "UC-PAR2-C")
        v_t = vinculo("Tadeu Em Todas", conv_todas, "UC-PAR2-T")
        cls.t_a = cls._termo(env, v_a, cls.emp_a, agora - timedelta(days=1))
        # Nasceu na B (empresa do site, A3), mas o convênio é da A: é da A.
        cls.t_a_nasceu_b = cls._termo(env, v_a, cls.emp_b, agora - timedelta(days=2), "inclusao")
        cls.t_b = cls._termo(env, v_b, cls.emp_b, agora - timedelta(days=3))
        cls.t_c = cls._termo(env, v_c, cls.emp_c, agora - timedelta(days=4))
        # "Válido em todas": vale a empresa do termo.
        cls.t_todas_a = cls._termo(env, v_t, cls.emp_a, agora - timedelta(days=5))
        cls.t_todas_c = cls._termo(env, v_t, cls.emp_c, agora - timedelta(days=6))

    @classmethod
    def _termo(cls, env, vinculo, empresa, quando, evento="adesao"):
        contrato = env["gz.contrato"].create({
            "tipo_id": env.ref("gz_contratos_clinica.tipo_termo_%s" % evento).id,
            "company_id": empresa.id, "vinculo_id": vinculo.id})
        final = b"%PDF-1.4\n% PAR2 " + secrets.token_hex(12).encode() + b"\n%%EOF\n"
        pedido = env["gz.sign.request"].create({
            "documento": base64.b64encode(b"%PDF-1.4 original"), "documento_nome": "termo.pdf",
            "company_id": empresa.id, "res_model": "gz.contrato", "res_id": contrato.id,
            "state": "assinado", "documento_assinado": base64.b64encode(final),
            "documento_assinado_nome": "assinado_%s.pdf" % contrato.id,
            "documento_assinado_hash": hashlib.sha256(final).hexdigest(),
            "codigo_verificacao": secrets.token_urlsafe(9)})
        contrato.with_context(gz_contrato_interno=True).write({
            "estado": "assinado", "request_id": pedido.id, "data_assinatura": quando,
            "efeito_estado": "executado"})
        cls.pdfs[contrato.id] = final
        return contrato


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_par2")
class TestPaginaMultiunidade(HttpCase, _Cenario):
    """Testes da tarefa PAR2 (lado da página, `gz_contratos_clinica`)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        cls._montar(cls.env)
        cls.da_a = cls.t_a | cls.t_a_nasceu_b | cls.t_todas_a
        cls.da_b = cls.t_b
        cls.da_c = cls.t_c | cls.t_todas_c

    def setUp(self):
        super().setUp()
        self.opener.headers["User-Agent"] = NAVEGADOR

    # ── auxiliares ──────────────────────────────────────────────────────
    def _link(self, empresas, nome="Ana — recepção", como_antes=False):
        """Cria, gera e entra. `como_antes`: pelo `company_id` de uma unidade (o caminho da
        19.0.2.9.0) — o vermelho do teste é então o comportamento, não o campo novo."""
        vals = {"company_id": empresas.id} if como_antes else {
            "company_ids": [Command.set(empresas.ids)]}
        link = self.env["gz.termo.link"].create(dict(vals, name=nome))
        url = (link.action_gerar().get("context") or {}).get("default_url") or ""
        token = url.rsplit("/gz/termos/", 1)[1]
        resposta = self.url_open("/gz/termos/%s" % token, allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        return link

    def _painel(self, **params):
        return self.url_open("/gz/termos/painel", params=params or None, allow_redirects=False)

    def _pdf(self, contrato):
        return self.url_open("/gz/termos/painel/pdf/%s" % contrato.id, allow_redirects=False)

    @staticmethod
    def _ids(html):
        return {int(n) for n in re.findall(r'/gz/termos/painel/pdf/(\d+)"', html)}

    def _neutro(self):
        resposta = self.url_open("/gz/termos/%s" % secrets.token_urlsafe(32), allow_redirects=False)
        self.assertEqual(resposta.status_code, 404)
        return resposta.content

    def _logs(self, **filtro):
        return self.env["gz.termo.link.log"].sudo().search(
            [(chave, "=", valor) for chave, valor in filtro.items()])

    def _rotulo(self, empresa):
        return self.env["gz.termo.link"]._gz_rotulo_unidade(empresa)

    @staticmethod
    def _opcoes(html):
        """As opções do seletor "Unidade" (valor → texto)."""
        seletor = re.search(r'<select id="gz-unidade" name="unidade"[^>]*>(.*?)</select>', html,
                            re.S)
        if not seletor:
            return None
        return {valor: texto.strip() for valor, texto in re.findall(
            r'<option value="(\d*)"[^>]*>([^<]*)</option>', seletor.group(1))}

    # ── link de duas unidades ───────────────────────────────────────────
    def test_link_de_duas_unidades_ve_as_duas_e_o_seletor_filtra(self):
        link = self._link(self.emp_a | self.emp_b, "Comercial — A e B")
        html = self._painel().text
        self.assertEqual(self._ids(html), set((self.da_a | self.da_b).ids),
                         "as duas unidades do link, e só elas")
        self.assertNotIn("Clara Unidade C", html)
        opcoes = self._opcoes(html)
        self.assertEqual(opcoes, {"": "Todas as unidades",
                                  str(self.emp_a.id): self._rotulo(self.emp_a),
                                  str(self.emp_b.id): self._rotulo(self.emp_b)},
                         "o seletor: todas + cada unidade DO LINK (a C não aparece)")
        self.assertRegex(html, r'<option value=""[^>]*selected', "padrão: todas as unidades")
        self.assertIn("<h1>Termos assinados</h1>", html)
        self.assertRegex(html, r'class="gz-sub">\s*2\s*unidades<')
        # Coluna "Unidade" com o rótulo da unidade de cada termo.
        self.assertIn('<th scope="col">Unidade</th>', html)
        for termo, empresa in ((self.t_a, self.emp_a), (self.t_a_nasceu_b, self.emp_a),
                               (self.t_b, self.emp_b)):
            linha = html.split('/gz/termos/painel/pdf/%s"' % termo.id)[0].rsplit("<tr", 1)[1]
            self.assertIn('data-rotulo="Unidade">%s<' % self._rotulo(empresa), linha,
                          "a unidade do termo é a do convênio (%s)" % termo.name)
        # O seletor filtra (GET e POST, como os outros filtros).
        so_a = self._painel(unidade=str(self.emp_a.id)).text
        self.assertEqual(self._ids(so_a), set(self.da_a.ids))
        self.assertRegex(so_a, r'<option value="%s"[^>]*selected' % self.emp_a.id)
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)
        so_b = self.url_open("/gz/termos/painel", data={
            "csrf_token": csrf, "unidade": str(self.emp_b.id), "periodo": "30"},
            allow_redirects=False)
        self.assertEqual(self._ids(so_b.text), set(self.da_b.ids))
        # A busca com o seletor: a unidade escolhida vai para o registro.
        self.url_open("/gz/termos/painel", data={
            "csrf_token": csrf, "unidade": str(self.emp_b.id), "q": "Bruno"},
            allow_redirects=False)
        self.assertEqual(self._logs(link_id=link.id, acao="buscou").company_id, self.emp_b)

    def test_link_de_uma_unidade_fica_como_hoje(self):
        self._link(self.emp_a, "Ana — recepção A")
        html = self._painel().text
        self.assertEqual(self._ids(html), set(self.da_a.ids))
        self.assertIsNone(self._opcoes(html), "uma unidade: sem seletor")
        self.assertNotIn('name="unidade"', html)
        self.assertNotIn('<th scope="col">Unidade</th>', html, "uma unidade: sem a coluna")
        self.assertIn("<h1>%s</h1>" % self.emp_a.name, html, "o cabeçalho de sempre")
        self.assertIn("Termos assinados · Morro da Fumaça", html)
        # E o parâmetro do seletor não muda nada (nem para outra unidade).
        for valor in (str(self.emp_b.id), str(self.emp_a.id)):
            self.assertEqual(self._ids(self._painel(unidade=valor).text), set(self.da_a.ids))

    def test_valor_forjado_no_seletor_nao_amplia(self):
        link = self._link(self.emp_a | self.emp_b, "Comercial — A e B")
        todas = set((self.da_a | self.da_b).ids)
        for valor in (str(self.emp_c.id), "abc", "-1", "%s OR 1=1" % self.emp_c.id, "0",
                      str(10 ** 12), "%s,%s" % (self.emp_a.id, self.emp_c.id), " "):
            with self.subTest(valor=valor):
                html = self._painel(unidade=valor).text
                self.assertEqual(self._ids(html), todas,
                                 "valor que não é unidade do link é ignorado: as do link")
                self.assertNotIn("Clara Unidade C", html)
                self.assertRegex(html, r'<option value=""[^>]*selected')
        # No modelo, a unidade de fora não vira "todas": vira nenhuma.
        Contrato = self.env["gz.contrato"].sudo()
        self.assertFalse(Contrato.search(link._gz_dominio_termos(unidade=self.emp_c)))
        self.assertEqual(Contrato.search(link._gz_dominio_termos(unidade=self.emp_a | self.emp_c)),
                         self.da_a)
        self.assertEqual(Contrato.search(link._gz_dominio_termos()), self.da_a | self.da_b)

    def test_pdf_de_unidade_fora_do_link_404(self):
        link = self._link(self.emp_a | self.emp_b, "Comercial — A e B")
        neutro = self._neutro()
        for termo in self.da_c:
            resposta = self._pdf(termo)
            self.assertEqual(resposta.status_code, 404)
            self.assertEqual(resposta.content, neutro, "fora do conjunto = termo inexistente")
        self.assertFalse(self._logs(link_id=link.id, acao="baixou"))
        # As duas do link baixam — inclusive com o seletor numa só (o link dá as duas).
        self._painel(unidade=str(self.emp_a.id))
        for termo, empresa in ((self.t_b, self.emp_b), (self.t_a_nasceu_b, self.emp_a)):
            resposta = self._pdf(termo)
            self.assertEqual(resposta.status_code, 200)
            self.assertEqual(resposta.content, self.pdfs[termo.id])
            log = self._logs(link_id=link.id, acao="baixou", contrato_id=termo.id)
            self.assertEqual(log.company_id, empresa, "o registro leva a unidade do termo")

    # ── tela do gestor: unidades, regra e registro por conjunto ─────────
    def test_regras_e_registro_por_conjunto(self):
        gestor = new_test_user(
            self.env, login="gestor_termos_par2", groups="base.group_system",
            company_id=self.emp_a.id,
            company_ids=[Command.set((self.emp_a | self.emp_b | self.emp_c).ids)])
        so_a = self._link(self.emp_a, "Ana — só A")
        a_b = self._link(self.emp_a | self.emp_b, "Comercial — A e B")
        self.assertFalse(self._logs(link_id=a_b.id, acao="abriu").company_id,
                         "ato do link inteiro de várias unidades: sem empresa (o link diz quais)")
        self.assertEqual(self._logs(link_id=so_a.id, acao="abriu").company_id, self.emp_a)
        Link = self.env["gz.termo.link"].with_user(gestor)
        Log = self.env["gz.termo.link.log"].with_user(gestor)
        nossos = [("id", "in", (so_a | a_b).ids)]
        dos_links = [("link_id", "in", (so_a | a_b).ids)]
        com_a = Link.with_context(allowed_company_ids=[self.emp_a.id])
        self.assertEqual(com_a.search(nossos), so_a,
                         "só a A marcada: o link de A e B não aparece (dá os termos da B)")
        self.assertEqual(Log.with_context(allowed_company_ids=[self.emp_a.id]).search(
            dos_links).link_id, so_a)
        com_ab = Link.with_context(allowed_company_ids=[self.emp_a.id, self.emp_b.id])
        self.assertEqual(com_ab.search(nossos), so_a | a_b)
        self.assertEqual(Log.with_context(allowed_company_ids=[self.emp_a.id, self.emp_b.id])
                         .search(dos_links).link_id, so_a | a_b)
        com_bc = Link.with_context(allowed_company_ids=[self.emp_b.id, self.emp_c.id])
        self.assertFalse(com_bc.search(nossos))

    def test_incluir_e_tirar_unidade_no_link_com_endereco(self):
        """Decisão do dono (coordenador, 17/10): "caso uma falte a outra pode cobrir" — incluir
        unidade num link já entregue vale, sem trocar o endereço, e fica no histórico."""
        gestor = new_test_user(
            self.env, login="gestor_inclui_par2", groups="base.group_system",
            company_id=self.emp_a.id,
            company_ids=[Command.set((self.emp_a | self.emp_b | self.emp_c).ids)])
        link = self._link(self.emp_a, "Ana — recepção A")
        impressao = link.sudo().token_hash
        self.assertEqual(self._ids(self._painel().text), set(self.da_a.ids))
        # Incluir a B (o gestor com A e B marcadas): mesmo endereço, a página já mostra a B.
        com_ab = link.with_user(gestor).with_context(
            allowed_company_ids=[self.emp_a.id, self.emp_b.id])
        com_ab.write({"company_ids": [Command.link(self.emp_b.id)]})
        link.invalidate_recordset()
        self.assertEqual(link.company_ids, self.emp_a | self.emp_b)
        self.assertEqual(link.sudo().token_hash, impressao, "o endereço não muda")
        self.assertTrue(link._gz_valido())
        html = self._painel().text
        self.assertEqual(self._ids(html), set((self.da_a | self.da_b).ids),
                         "a sessão aberta passa a ver a unidade incluída na próxima requisição")
        self.assertIsNotNone(self._opcoes(html), "com duas unidades, o seletor aparece")
        self.assertEqual(self._pdf(self.t_b).status_code, 200)
        notas = link.message_ids.mapped("body")
        self.assertTrue(any(gestor.name in (nota or "") and "incluiu %s" % self.emp_b.name
                            in (nota or "") for nota in notas), notas)
        # Quem não tem a unidade marcada não a inclui (não amplia por cima da regra de empresa).
        so_a = link.with_user(gestor).with_context(allowed_company_ids=[self.emp_a.id])
        with self.assertRaises(AccessError):
            so_a.write({"company_ids": [Command.link(self.emp_c.id)]})
        com_ab_c = link.with_user(gestor).with_context(
            allowed_company_ids=[self.emp_a.id, self.emp_b.id])
        with self.assertRaises(AccessError):
            com_ab_c.write({"company_ids": [Command.link(self.emp_c.id)]})
        link.invalidate_recordset()
        self.assertEqual(link.company_ids, self.emp_a | self.emp_b)
        # Tirar a B: vale na hora, até com a página aberta; também no histórico.
        com_ab.write({"company_ids": [Command.unlink(self.emp_b.id)]})
        html = self._painel().text
        self.assertEqual(self._ids(html), set(self.da_a.ids))
        self.assertIsNone(self._opcoes(html), "ficou com uma: a página volta a ser a de antes")
        self.assertEqual(self._pdf(self.t_b).status_code, 404)
        self.assertEqual(link.sudo().token_hash, impressao)
        notas = link.message_ids.mapped("body")
        self.assertTrue(any("tirou %s" % self.emp_b.name in (nota or "") for nota in notas),
                        notas)
        # E nunca vazio.
        with self.assertRaises(ValidationError):
            link.company_ids = [Command.clear()]
        link.invalidate_recordset()
        self.assertEqual(link.company_ids, self.emp_a)

    def test_company_id_continua_como_leitura_e_atalho(self):
        Link = self.env["gz.termo.link"]
        antigo = Link.create({"name": "Como antes", "company_id": self.emp_b.id})
        self.assertEqual(antigo.company_ids, self.emp_b, "criar com company_id = uma unidade")
        self.assertEqual(antigo.company_id, self.emp_b)
        varias = Link.create({"name": "Várias",
                              "company_ids": [Command.set((self.emp_a | self.emp_b).ids)]})
        self.assertFalse(varias.company_id, "com várias, company_id fica vazio")
        self.assertEqual(Link.search([("company_id", "=", self.emp_b.id),
                                      ("id", "in", (antigo | varias).ids)]), antigo | varias)
        sem = Link.create({"name": "Padrão"})
        self.assertEqual(sem.company_ids, self.env.company, "padrão: a empresa ativa")
        self.assertFalse(Link._fields["company_id"].store, "company_id não tem coluna")

    # ── achado P2 da auditoria da par1: a recusa conta no teto ──────────
    def test_recusa_conta_no_teto_e_o_registro_para_de_crescer(self):
        link = self._link(self.emp_a, "Ana — só A", como_antes=True)
        neutro = self._neutro()
        resposta = self._pdf(self.t_c)
        self.assertEqual((resposta.status_code, resposta.content), (404, neutro))
        self.assertEqual(len(self._logs(link_id=link.id, acao="negado")), 1)
        self.env["gz.termo.link.log"].sudo().create([{
            "acao": "negado", "link_id": link.id, "company_id": self.emp_a.id}
            for _i in range(59)])
        Log = self.env["gz.termo.link.log"].sudo()
        antes = Log.search_count([("link_id", "=", link.id)])
        for _vez in range(14):
            resposta = self._pdf(self.t_c)
            self.assertEqual(resposta.status_code, 429, "60 recusas na hora: o 61º é 429")
        self.assertEqual(self._pdf(self.t_a).status_code, 429, "e o teto vale para tudo")
        self.assertEqual(len(self._logs(link_id=link.id, acao="negado")), 60,
                         "acima do teto, a recusa não é mais gravada")
        self.assertEqual(Log.search_count([("link_id", "=", link.id)]) - antes, 10,
                         "só os 10 primeiros 'Acima do limite' da hora vão para o registro")
        self.assertFalse(self._logs(link_id=link.id, acao="baixou"))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_par2")
class TestMigracaoLinksUnidades(TransactionCase, _Cenario):
    """A migração 19.0.2.10.0: cada link existente fica com a unidade que tinha."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        cls._montar(cls.env)

    def _migracao(self):
        caminho = os.path.join(get_module_path("gz_contratos_clinica"), "migrations",
                               "19.0.2.10.0", "post-10-links-unidades.py")
        self.assertTrue(os.path.exists(caminho), "a migração existe na pasta da versão")
        especificacao = importlib.util.spec_from_file_location("gz_mig_par2", caminho)
        modulo = importlib.util.module_from_spec(especificacao)
        especificacao.loader.exec_module(modulo)
        return modulo

    def test_migracao_preserva_a_unidade(self):
        Link = self.env["gz.termo.link"]
        links = Link.create([{"name": "Ana — A", "company_ids": [Command.set(self.emp_a.ids)]},
                             {"name": "Bia — B", "company_ids": [Command.set(self.emp_b.ids)]}])
        links[1].action_gerar()
        token_b = links[1].sudo().token_hash
        self.env.flush_all()
        cr = self.env.cr
        # O banco como a 19.0.2.9.0 deixou: a unidade na coluna, nada na tabela nova.
        cr.execute("ALTER TABLE gz_termo_link ADD COLUMN company_id integer")
        for link, empresa in zip(links, (self.emp_a, self.emp_b)):
            cr.execute("UPDATE gz_termo_link SET company_id = %s WHERE id = %s",
                       (empresa.id, link.id))
        cr.execute("DELETE FROM gz_termo_link_company_rel WHERE link_id IN %s",
                   (tuple(links.ids),))
        self.env.invalidate_all()
        self._migracao().migrate(cr, "19.0.2.9.0")
        self.env.invalidate_all()
        self.assertEqual(links[0].company_ids, self.emp_a)
        self.assertEqual(links[1].company_ids, self.emp_b)
        self.assertEqual(links[1].sudo().token_hash, token_b, "o endereço não muda")
        cr.execute("""SELECT 1 FROM information_schema.columns
                       WHERE table_name = 'gz_termo_link' AND column_name = 'company_id'""")
        self.assertFalse(cr.fetchone(), "a coluna antiga sai (um lugar só diz a unidade)")
        # Idempotente: de novo, sem a coluna, não faz nada nem falha.
        self._migracao().migrate(cr, "19.0.2.9.0")
        self.assertEqual(links[1].company_ids, self.emp_b)

# -*- coding: utf-8 -*-
"""Página de termos assinados por token: hash, mostrado uma vez, 90 dias, rotação, revogação,
sessão revalidada, só a unidade do link, PDF registrado, 429, cabeçalhos privados, sem CPF
(decisao_admin §2.3, §2.7, §2.10, §3 "Pág."). Dona: AD1P (onda a1).

Os PDFs desta página trazem CPF, nascimento e UC da família inteira, inclusive de menores
(`contrato_clinica.py`): o link é credencial de dado pessoal completo. Por isso cada teste aqui
cobra uma proteção e falharia sem ela — e o acesso é exercido pela ROTA (HttpCase), com DUAS
unidades, porque é a rota que a secretária e quem achou o link usam.

Fixtures: duas empresas novas (A e B), convênio de cada uma (`convenio_company_id`) e um
"válido em todas"; termos assinados montados direto (sem gerar PDF real), com o PDF final e o
SHA-256 dele — os mesmos campos que o `gz_sign` grava ao concluir.
"""
import base64
import hashlib
import re
import secrets
from datetime import datetime, timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.gz_base.models.gz_token import gz_hash_token
from odoo.addons.gz_clinica.tests.comum import marca_do_servidor
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

NAVEGADOR = ("Mozilla/5.0 (Linux; Android 14; SM-A146M) AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/126.0 Mobile Safari/537.36")
ROBO_WHATSAPP = "WhatsApp/2.24.12.78 A"

CPF_MARIA = "529.982.247-25"
CPF_PEDRO = "111.444.777-35"
CPF_JOAO = "390.533.447-05"
CPF_CARLA = "714.602.380-01"

CABECALHOS = {
    "Cache-Control": "no-store",
    "Pragma": "no-cache",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
}


def _formas_do_cpf(cpf):
    digitos = re.sub(r"\D", "", cpf)
    return [cpf, digitos, "***.%s.%s-**" % (digitos[3:6], digitos[6:9])]


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ad1p")
class TestTermosPublico(HttpCase):
    """Testes da tarefa AD1P."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        # Sem termos automáticos: os termos desta suíte são montados à mão, já assinados.
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        env = cls.env
        cls.pdfs = {}
        cls.emp_a = env["res.company"].create({"name": "Convsul Unidade A (termos)"})
        cls.emp_b = env["res.company"].create({"name": "Convsul Unidade B (termos)"})
        (cls.emp_a | cls.emp_b).partner_id.write({"tz": "America/Sao_Paulo"})
        cls.gestor = new_test_user(
            env, login="gestor_termos_ad1p", groups="base.group_system",
            company_id=cls.emp_a.id, company_ids=[(6, 0, (cls.emp_a | cls.emp_b).ids)])

        Parceiro = env["res.partner"]
        cls.conv_a = Parceiro.create({
            "name": "Cooperativa A (termos)", "is_company": True, "is_convenio": True,
            "convenio_company_id": cls.emp_a.id})
        cls.conv_b = Parceiro.create({
            "name": "Cooperativa B (termos)", "is_company": True, "is_convenio": True,
            "convenio_company_id": cls.emp_b.id})
        cls.conv_todas = Parceiro.create({
            "name": "Convênio válido em todas (termos)", "is_company": True,
            "is_convenio": True})

        def paciente(nome, cpf):
            return Parceiro.create({"name": nome, "is_paciente": True,
                                    "data_nascimento": NASCIMENTO_ADULTO, "vat": cpf})

        cls.maria = paciente("Maria Souza Termos", CPF_MARIA)
        cls.pedro = paciente("Pedro Souza Termos", CPF_PEDRO)
        cls.ana = paciente("Ana Souza Termos", False)
        cls.joao = paciente("João Lima Termos", CPF_JOAO)
        cls.carla = paciente("Carla Dias Termos", CPF_CARLA)

        Vinculo = env["gz.clinica.paciente.convenio"]
        cls.v_maria = Vinculo.create({
            "paciente_id": cls.maria.id, "convenio_id": cls.conv_a.id,
            "numero_identificacao": "UC-AD1P-A"})
        cls.v_pedro, cls.v_ana = Vinculo.create([{
            "paciente_id": p.id, "convenio_id": cls.conv_a.id,
            "tipo_titularidade": "dependente", "titular_id": cls.maria.id,
            "numero_identificacao": "UC-AD1P-A"} for p in (cls.pedro, cls.ana)])
        cls.v_joao = Vinculo.create({
            "paciente_id": cls.joao.id, "convenio_id": cls.conv_b.id,
            "numero_identificacao": "UC-AD1P-B"})
        cls.v_carla = Vinculo.create({
            "paciente_id": cls.carla.id, "convenio_id": cls.conv_todas.id,
            "numero_identificacao": "UC-AD1P-T"})

        agora = fields.Datetime.now()
        # Adesão da Maria (unidade A), já aprovada (efeito executado).
        cls.t_ades_a = cls._termo("adesao", cls.v_maria, cls.emp_a, quando=agora - timedelta(days=2),
                                  efeito="executado")
        # Inclusão da Maria NASCIDA NA EMPRESA ERRADA (A3: empresa do site = B), convênio da A.
        cls.t_incl_a = cls._termo("inclusao", cls.v_maria, cls.emp_b, deps=cls.v_pedro | cls.v_ana,
                                  quando=agora - timedelta(days=1))
        # Adesão do João (unidade B).
        cls.t_ades_b = cls._termo("adesao", cls.v_joao, cls.emp_b, quando=agora - timedelta(days=3))
        # Carla: convênio "válido em todas" — vale a empresa do termo (A).
        cls.t_ades_t = cls._termo("adesao", cls.v_carla, cls.emp_a, quando=agora - timedelta(days=4))

    @classmethod
    def _termo(cls, evento, vinculo, empresa, deps=None, quando=None, estado="assinado",
               efeito="pendente", com_hash=True, tipo=None):
        """Termo assinado como o `gz_sign` deixa: pedido concluído, PDF final e SHA-256 dele."""
        env = cls.env
        tipo = tipo or env.ref("gz_contratos_clinica.tipo_termo_%s" % evento)
        contrato = env["gz.contrato"].create({
            "tipo_id": tipo.id, "company_id": empresa.id, "vinculo_id": vinculo.id,
            "dependente_vinculo_ids": [(6, 0, deps.ids)] if deps else False})
        final = b"%PDF-1.4\n% termo assinado " + secrets.token_hex(16).encode() + b"\n%%EOF\n"
        pedido = env["gz.sign.request"].create({
            "documento": base64.b64encode(b"%PDF-1.4 original"), "documento_nome": "termo.pdf",
            "company_id": empresa.id, "res_model": "gz.contrato", "res_id": contrato.id,
            "state": "assinado" if estado == "assinado" else "enviado",
            "documento_assinado": base64.b64encode(final) if com_hash else False,
            "documento_assinado_nome": "assinado_%s.pdf" % contrato.id,
            "documento_assinado_hash": hashlib.sha256(final).hexdigest() if com_hash else False,
            "codigo_verificacao": secrets.token_urlsafe(9)})
        contrato.with_context(gz_contrato_interno=True).write({
            "estado": estado, "request_id": pedido.id,
            "data_assinatura": quando or fields.Datetime.now(),
            "efeito_estado": efeito})
        cls.pdfs[contrato.id] = final
        return contrato

    def setUp(self):
        super().setUp()
        # O `requests` se anuncia como "python-requests/x": a página o trataria como robô.
        self.opener.headers["User-Agent"] = NAVEGADOR

    # ── auxiliares ──────────────────────────────────────────────────────
    def _link(self, empresa, nome="Ana — recepção", usuario=None):
        link = self.env["gz.termo.link"].create({"name": nome, "company_id": empresa.id})
        return link, self._gerar(link, usuario)

    def _gerar(self, link, usuario=None):
        acao = (link.with_user(usuario) if usuario else link).action_gerar()
        url = self._url_da_acao(acao)
        self.assertIn("/gz/termos/", url)
        return url.rsplit("/gz/termos/", 1)[1]

    def _url_da_acao(self, acao):
        self.assertEqual(acao.get("res_model"), "gz.termo.link.mostrar")
        url = (acao.get("context") or {}).get("default_url")
        if not url and acao.get("res_id"):
            url = self.env["gz.termo.link.mostrar"].browse(acao["res_id"]).url
        return url or ""

    def _entrar(self, token):
        resposta = self.url_open("/gz/termos/%s" % token, allow_redirects=False)
        self.assertEqual(resposta.status_code, 303, "token válido troca por sessão e redireciona")
        self.assertTrue(resposta.headers["Location"].endswith("/gz/termos/painel"))
        return resposta

    def _painel(self, **params):
        return self.url_open("/gz/termos/painel", params=params or None, allow_redirects=False)

    def _pdf(self, contrato_id):
        return self.url_open("/gz/termos/painel/pdf/%s" % contrato_id, allow_redirects=False)

    @staticmethod
    def _ids(html):
        """Termos LISTADOS (pelo link de download de cada linha) — o número do termo também pode
        aparecer em texto de exemplo, e a sequência muda com a ordem das suítes."""
        return {int(numero) for numero in re.findall(r'/gz/termos/painel/pdf/(\d+)"', html)}

    def _logs(self, **filtro):
        dominio = [(chave, "=", valor) for chave, valor in filtro.items()]
        return self.env["gz.termo.link.log"].sudo().search(dominio)

    def _neutro(self):
        """Corpo da resposta de um token que nunca existiu (a referência do "404 indistinto")."""
        resposta = self.url_open("/gz/termos/%s" % secrets.token_urlsafe(32), allow_redirects=False)
        self.assertEqual(resposta.status_code, 404)
        return resposta.content

    # ── vermelhos de decisao_admin §3 "Pág." ────────────────────────────
    def test_token_valido_lista_so_da_unidade(self):
        link_a, token_a = self._link(self.emp_a, "Ana — recepção A")
        self._entrar(token_a)
        log = self._logs(link_id=link_a.id, acao="abriu")
        self.assertEqual(len(log), 1, "a entrada pelo token fica registrada")
        self.assertEqual(log.company_id, self.emp_a)
        self.assertEqual(log.ip, "127.0.0.1")
        pagina = self._painel()
        self.assertEqual(pagina.status_code, 200)
        html = pagina.text
        listados = self._ids(html)
        for termo in (self.t_ades_a, self.t_incl_a, self.t_ades_t):
            self.assertIn(termo.id, listados)
            self.assertIn(termo.name, html)
        self.assertNotIn(self.t_ades_b.id, listados, "termo de outra unidade não aparece")
        self.assertNotIn(self.joao.name, html)
        # Colunas da decisão 7: titular, dependentes, situação, hash abreviado, verificar, baixar.
        self.assertIn(self.maria.name, html)
        self.assertIn(self.pedro.name, html)
        self.assertIn(self.ana.name, html)
        self.assertIn("Aprovado", html)
        self.assertIn("Em conferência", html)
        hash_a = self.t_ades_a.request_id.documento_assinado_hash
        self.assertIn(hash_a[:8], html)
        self.assertIn("/gz/verificar/%s" % self.t_ades_a.request_id.codigo_verificacao, html)
        self.assertIn("/gz/termos/painel/pdf/%s" % self.t_ades_a.id, html)
        self.assertIn("Este link é pessoal de Ana — recepção A", html)
        self.assertNotIn(token_a, html, "o token não volta na página")
        # A outra unidade, pelo link dela, só vê o dela.
        link_b, token_b = self._link(self.emp_b, "Bia — recepção B")
        self._entrar(token_b)
        html_b = self._painel().text
        self.assertIn(self.t_ades_b.id, self._ids(html_b))
        for termo in (self.t_ades_a, self.t_incl_a, self.t_ades_t):
            self.assertNotIn(termo.id, self._ids(html_b))
        self.assertNotIn(self.maria.name, html_b)

    def test_token_invalido_revogado_vencido_404_neutro(self):
        neutro = self._neutro()
        self.assertEqual(len(self._logs(acao="negado", ip="127.0.0.1")), 1,
                         "token inexistente registra a recusa (sem o token)")
        revogado, token_rev = self._link(self.emp_a, "Revogado")
        revogado.action_revogar()
        vencido, token_venc = self._link(self.emp_a, "Vencido")
        vencido.expira_em = fields.Datetime.now() - timedelta(minutes=1)
        for token, link in ((token_rev, revogado), (token_venc, vencido)):
            resposta = self.url_open("/gz/termos/%s" % token, allow_redirects=False)
            self.assertEqual(resposta.status_code, 404)
            self.assertEqual(resposta.content, neutro,
                             "revogado/vencido respondem EXATAMENTE como token inexistente")
            self.assertEqual(len(self._logs(acao="negado", link_id=link.id)), 1)
            self.assertNotIn(link.name, resposta.text)
        for termo in (self.t_ades_a, self.t_incl_a):
            self.assertNotIn(termo.name, neutro.decode())
        # Sem sessão válida, nem o painel nem o PDF devolvem dado.
        self.assertEqual(self._painel().status_code, 404)
        self.assertEqual(self._pdf(self.t_ades_a.id).status_code, 404)
        gravados = self.env["gz.termo.link.log"].sudo().search([("acao", "=", "negado")])
        self.assertFalse(any(token_rev in (g.user_agent or "") for g in gravados))

    def test_rotacionar_mata_o_antigo(self):
        link, antigo = self._link(self.emp_a)
        self._entrar(antigo)
        self.assertEqual(self._painel().status_code, 200)
        novo = self._gerar(link)
        self.assertNotEqual(novo, antigo)
        self.assertEqual(self._painel().status_code, 404,
                         "a sessão aberta com o endereço antigo cai na hora")
        self.assertEqual(self.url_open("/gz/termos/%s" % antigo,
                                       allow_redirects=False).status_code, 404)
        self.assertFalse(self.env["gz.termo.link"]._gz_por_token(antigo))
        self.assertEqual(self.env["gz.termo.link"]._gz_por_token(novo), link)
        self._entrar(novo)
        self.assertEqual(self._painel().status_code, 200)

    def test_sessao_revalida_a_cada_requisicao(self):
        link, token = self._link(self.emp_a)
        self._entrar(token)
        self.assertEqual(self._painel().status_code, 200)
        self.assertEqual(self._pdf(self.t_ades_a.id).status_code, 200)
        link.action_revogar()
        self.assertFalse(link.active)
        self.assertTrue(link.revogado_em)
        self.assertEqual(self._painel().status_code, 404, "revogado cai inclusive com a página aberta")
        self.assertEqual(self._pdf(self.t_ades_a.id).status_code, 404)
        outro, token2 = self._link(self.emp_a, "Outro")
        self._entrar(token2)
        self.assertEqual(self._painel().status_code, 200)
        outro.expira_em = fields.Datetime.now() - timedelta(seconds=5)
        self.assertEqual(self._painel().status_code, 404, "vencido cai no meio da sessão")
        self.assertEqual(self._pdf(self.t_ades_a.id).status_code, 404)
        # "Sair" limpa a sessão.
        terceiro, token3 = self._link(self.emp_a, "Terceiro")
        self._entrar(token3)
        self.url_open("/gz/termos/sair", allow_redirects=False)
        self.assertEqual(self._painel().status_code, 404)

    def test_pdf_de_outra_unidade_404(self):
        link, token = self._link(self.emp_a)
        self._entrar(token)
        inexistente = self._pdf(2147483000)
        self.assertEqual(inexistente.status_code, 404)
        pendente = self._termo("adesao", self.v_maria, self.emp_a, estado="em_assinatura")
        for alvo in (self.t_ades_b, pendente):
            resposta = self._pdf(alvo.id)
            self.assertEqual(resposta.status_code, 404)
            self.assertEqual(resposta.content, inexistente.content,
                             "termo fora do link responde igual a termo inexistente")
        self.assertFalse(self._logs(acao="baixou", link_id=link.id))
        self.assertFalse(self.env["gz.sign.log"].sudo().search([
            ("request_id", "=", self.t_ades_b.request_id.id), ("acao", "=", "baixado")]))
        # E pelo link da B, o termo da A também não sai.
        link_b, token_b = self._link(self.emp_b, "B")
        self._entrar(token_b)
        self.assertEqual(self._pdf(self.t_ades_a.id).status_code, 404)

    def test_pdf_bytes_exatos_e_registrado(self):
        link, token = self._link(self.emp_a, "Ana — recepção A")
        self._entrar(token)
        resposta = self._pdf(self.t_ades_a.id)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.headers["Content-Type"], "application/pdf")
        self.assertIn("attachment", resposta.headers["Content-Disposition"])
        self.assertEqual(hashlib.sha256(resposta.content).hexdigest(),
                         self.t_ades_a.request_id.documento_assinado_hash,
                         "o download é o PDF final, byte a byte (o hash exibido confere)")
        log = self._logs(acao="baixou", link_id=link.id)
        self.assertEqual(len(log), 1)
        self.assertEqual(log.contrato_id, self.t_ades_a)
        self.assertEqual(log.company_id, self.emp_a)
        trilha = self.env["gz.sign.log"].sudo().search([
            ("request_id", "=", self.t_ades_a.request_id.id), ("acao", "=", "baixado")])
        self.assertEqual(len(trilha), 1, "o download entra também na trilha do documento")
        self.assertIn("Página da recepção — link Ana — recepção A", trilha.notas)
        self.assertEqual(trilha.ip, "127.0.0.1")

    def test_cabecalhos_privados(self):
        link, token = self._link(self.emp_a)
        entrada = self._entrar(token)
        painel = self._painel()
        pdf = self._pdf(self.t_ades_a.id)
        recusa = self.url_open("/gz/termos/%s" % secrets.token_urlsafe(32), allow_redirects=False)
        for nome, resposta in (("entrada", entrada), ("painel", painel), ("pdf", pdf),
                               ("recusa", recusa)):
            for cabecalho, esperado in CABECALHOS.items():
                with self.subTest(resposta=nome, cabecalho=cabecalho):
                    self.assertIn(esperado, resposta.headers.get(cabecalho, ""))
        html = painel.text
        self.assertIn('<html lang="pt-BR"', html)
        self.assertRegex(html, r'<meta name="robots" content="noindex,\s?nofollow"')
        self.assertNotRegex(html, r'(src|href)="(https?:)?//', "nenhum recurso externo")
        self.assertNotIn("/web/assets", html, "layout próprio, sem bundles do site")
        self.assertNotIn("gz_trk", html)

    def test_busca_cpf_completo_exata(self):
        link, token = self._link(self.emp_a)
        self._entrar(token)
        for consulta in (CPF_MARIA, re.sub(r"\D", "", CPF_MARIA)):
            achados = self._ids(self._painel(q=consulta).text)
            self.assertIn(self.t_ades_a.id, achados)
            self.assertIn(self.t_incl_a.id, achados)
            self.assertNotIn(self.t_ades_t.id, achados)
        # O dependente, pelo CPF dele, acha o termo em que aparece.
        achados = self._ids(self._painel(q=CPF_PEDRO).text)
        self.assertIn(self.t_incl_a.id, achados)
        self.assertNotIn(self.t_ades_a.id, achados)
        # CPF incompleto não "pesca": nenhum resultado.
        for parcial in ("529.982.247", "529982247", "52998224725"[:10], "982.247-25"):
            self.assertFalse(self._ids(self._painel(q=parcial).text), parcial)
        # CPF de quem é de outra unidade: nada, nem pelo link da A.
        self.assertFalse(self._ids(self._painel(q=CPF_JOAO).text))
        # Nome (3+ letras) e referência continuam.
        self.assertEqual(self._ids(self._painel(q="carla dias").text), {self.t_ades_t.id})
        self.assertIn(self.t_incl_a.id, self._ids(self._painel(q=self.t_incl_a.name).text))
        self.assertEqual(len(self._logs(acao="buscou", link_id=link.id)), 10)
        self.assertFalse(self.env["gz.termo.link.log"].sudo().search(
            [("user_agent", "ilike", "529")]), "o texto buscado nunca é gravado")

    def test_cpf_nunca_no_html(self):
        link, token = self._link(self.emp_a)
        self._entrar(token)
        paginas = [self._painel(), self._painel(q=CPF_MARIA), self._painel(q=CPF_PEDRO),
                   self._painel(q="714.602.380-01"), self._painel(q="000.000.000-00")]
        # A busca da própria página é POST (o CPF não vai para o endereço nem para o log de acesso).
        csrf = re.search(r'name="csrf_token" value="([^"]+)"', paginas[0].text)
        self.assertTrue(csrf, "o formulário de busca é POST com CSRF")
        post = self.url_open("/gz/termos/painel", data={
            "csrf_token": csrf.group(1), "q": CPF_MARIA, "periodo": "30"}, allow_redirects=False)
        self.assertEqual(post.status_code, 200)
        self.assertIn(self.t_ades_a.id, self._ids(post.text))
        paginas.append(post)
        for pagina in paginas:
            for cpf in (CPF_MARIA, CPF_PEDRO, CPF_CARLA, CPF_JOAO):
                for forma in _formas_do_cpf(cpf):
                    self.assertNotIn(forma, pagina.text, "CPF (ou pedaço dele) na tela")
        self.assertIn("CPF informado", paginas[-2].text)

    def test_limite_por_ip_429(self):
        link, token = self._link(self.emp_a)
        Log = self.env["gz.termo.link.log"].sudo()
        Log.create([{"acao": "negado", "ip": "127.0.0.1"} for _i in range(9)])
        Log.create([{"acao": "negado", "ip": "10.9.9.9"} for _i in range(20)])
        self._entrar(token)  # 9 recusas do IP: ainda entra
        Log.create({"acao": "negado", "ip": "127.0.0.1"})
        antes = Log.search_count([])
        Link = type(self.env["gz.termo.link"])
        with patch.object(Link, "_gz_por_token", side_effect=AssertionError(
                "com 10 recusas em 15 min o token nem é consultado")):
            for token_qualquer in (token, secrets.token_urlsafe(32)):
                resposta = self.url_open("/gz/termos/%s" % token_qualquer, allow_redirects=False)
                self.assertEqual(resposta.status_code, 429)
                self.assertNotIn(link.name, resposta.text)
        self.assertEqual(Log.search_count([]), antes, "429 não grava (a tabela não cresce)")
        # Recusas antigas (mais de 15 min) não contam.
        self.env.cr.execute(
            "UPDATE gz_termo_link_log SET create_date = now() at time zone 'utc' - interval '16 minutes'"
            " WHERE ip = '127.0.0.1'")
        self.env.invalidate_all()
        self.assertEqual(self.url_open("/gz/termos/%s" % token,
                                       allow_redirects=False).status_code, 303)

    def test_teto_de_downloads_429(self):
        link, token = self._link(self.emp_a, usuario=self.gestor)
        self.assertEqual(link.gerado_por, self.gestor)
        Log = self.env["gz.termo.link.log"].sudo()
        Log.create([{"acao": "baixou", "link_id": link.id, "company_id": self.emp_a.id,
                     "contrato_id": self.t_ades_a.id} for _i in range(59)])
        self._entrar(token)
        self.assertEqual(self._pdf(self.t_ades_a.id).status_code, 200, "o 60º da hora sai")
        resposta = self._pdf(self.t_incl_a.id)
        self.assertEqual(resposta.status_code, 429, "o 61º na hora é recusado")
        self.assertNotEqual(resposta.headers.get("Content-Type"), "application/pdf")
        self.assertEqual(len(self._logs(acao="limite", link_id=link.id)), 1)
        self.assertFalse(self._logs(acao="baixou", contrato_id=self.t_incl_a.id))
        atividades = self.env["mail.activity"].sudo().search([
            ("res_model", "=", "gz.termo.link"), ("res_id", "=", link.id)])
        self.assertEqual(len(atividades), 1, "quem gerou o link é avisado")
        self.assertEqual(atividades.user_id, self.gestor)
        self.assertEqual(self._pdf(self.t_incl_a.id).status_code, 429)
        self.assertEqual(len(self._logs(acao="limite", link_id=link.id)), 2)
        self.assertEqual(len(self.env["mail.activity"].sudo().search([
            ("res_model", "=", "gz.termo.link"), ("res_id", "=", link.id)])), 1,
            "uma atividade por dia, não uma por tentativa")

    def test_token_so_em_hash_mostrado_uma_vez(self):
        link = self.env["gz.termo.link"].create({"name": "Ana", "company_id": self.emp_a.id})
        self.assertFalse(link.expira_em - fields.Datetime.now() > timedelta(days=90, minutes=1))
        self.assertTrue(link.expira_em - fields.Datetime.now() > timedelta(days=89))
        acao = link.with_user(self.gestor).action_gerar()
        self.assertEqual(acao.get("target"), "new", "a URL aparece num assistente, uma vez")
        url = self._url_da_acao(acao)
        token = url.rsplit("/gz/termos/", 1)[1]
        self.assertGreaterEqual(len(token), 43, "token_urlsafe(32): 256 bits")
        self.assertTrue(url.startswith(link.get_base_url()))
        self.assertEqual(link.token_hash, gz_hash_token(token))
        self.assertEqual(link.token_dica, token[-4:])
        self.assertEqual(link.gerado_por, self.gestor)
        self.assertTrue(link.gerado_em)
        self.assertEqual(self.env["gz.termo.link"]._gz_por_token(token), link)
        self.assertTrue(link._gz_valido())
        self.assertEqual(link._gz_url(token), url)
        # O claro não fica em lugar nenhum: nem no link, nem no assistente.
        for tabela in ("gz_termo_link", "gz_termo_link_mostrar"):
            self.env.flush_all()
            self.env.cr.execute("SELECT * FROM %s" % tabela)  # noqa: S608 — nome fixo
            for linha in self.env.cr.fetchall():
                self.assertFalse(any(token in str(valor) for valor in linha),
                                 "token em claro gravado em %s" % tabela)
        mostrar = self.env["gz.termo.link.mostrar"].create({"link_id": link.id, "url": url})
        mostrar.action_copiei()
        self.assertFalse(mostrar.exists(), "Copiei apaga o assistente")
        # Só o administrador lê a impressão do token.
        self.assertTrue(self.env["gz.termo.link"]._fields["token_hash"].groups)
        # Gerar de novo troca o endereço (o antigo para na hora).
        novo = self._gerar(link)
        self.assertNotEqual(novo, token)
        self.assertFalse(self.env["gz.termo.link"]._gz_por_token(token))
        self.assertFalse(self.env["gz.termo.link"]._gz_por_token(""))
        self.assertFalse(self.env["gz.termo.link"]._gz_por_token(None))

    def test_robo_recebe_pagina_neutra_sem_log(self):
        link, token = self._link(self.emp_a)
        neutro = self._neutro()
        Log = self.env["gz.termo.link.log"].sudo()
        antes = Log.search_count([])
        for agente in (ROBO_WHATSAPP, "facebookexternalhit/1.1", ""):
            resposta = self.url_open("/gz/termos/%s" % token, allow_redirects=False,
                                     headers={"User-Agent": agente})
            self.assertNotEqual(resposta.status_code, 303, "robô não ganha sessão")
            self.assertEqual(resposta.content, neutro, "robô vê a página neutra")
            self.assertNotIn(self.t_ades_a.name, resposta.text)
        cabeca = self.url_open("/gz/termos/%s" % token, method="HEAD", allow_redirects=False)
        self.assertNotEqual(cabeca.status_code, 303)
        self.assertEqual(Log.search_count([]), antes, "robô não entra no registro de acesso")
        self.assertEqual(self._painel().status_code, 404, "nenhuma sessão foi aberta")
        self.assertFalse(link.ultimo_acesso_em)

    def test_termo_com_empresa_errada_segue_a_unidade_do_convenio(self):
        self.assertEqual(self.t_incl_a.company_id, self.emp_b, "fixture: nasceu na empresa do site")
        link_a, token_a = self._link(self.emp_a, "A")
        link_b, token_b = self._link(self.emp_b, "B")
        dominio_a = link_a._gz_dominio_termos()
        dominio_b = link_b._gz_dominio_termos()
        Contrato = self.env["gz.contrato"].sudo()
        self.assertIn(self.t_incl_a, Contrato.search(dominio_a))
        self.assertNotIn(self.t_incl_a, Contrato.search(dominio_b))
        self.assertIn(self.t_ades_t, Contrato.search(dominio_a), "válido em todas: a empresa do termo")
        self.assertNotIn(self.t_ades_t, Contrato.search(dominio_b))
        self._entrar(token_b)
        self.assertNotIn(self.t_incl_a.id, self._ids(self._painel().text))
        self.assertEqual(self._pdf(self.t_incl_a.id).status_code, 404,
                         "a B não baixa o termo do convênio da A, mesmo nascido na B")
        self._entrar(token_a)
        self.assertIn(self.t_incl_a.id, self._ids(self._painel().text))
        resposta = self._pdf(self.t_incl_a.id)
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.content, self.pdfs[self.t_incl_a.id])

    def test_so_os_quatro_tipos_e_so_assinados(self):
        tipo_rh = self.env["gz.contrato.tipo"].create({
            "name": "Contrato de trabalho (AD1P)", "codigo": "TRHAD"})
        self.assertEqual(tipo_rh.efeito, "nenhum")
        fora = (self._termo("adesao", self.v_maria, self.emp_a, tipo=tipo_rh)
                | self._termo("inclusao", self.v_maria, self.emp_a, estado="em_assinatura")
                | self._termo("adesao", self.v_maria, self.emp_a, estado="recusado")
                | self._termo("exclusao", self.v_maria, self.emp_a, com_hash=False))
        dentro = (self._termo("exclusao", self.v_maria, self.emp_a, deps=self.v_ana)
                  | self._termo("cancelamento", self.v_maria, self.emp_a))
        link, token = self._link(self.emp_a)
        achados = self.env["gz.contrato"].sudo().search(link._gz_dominio_termos())
        self.assertFalse(achados & fora, "RH, não assinado, recusado ou sem PDF final ficam fora")
        self.assertEqual(achados & dentro, dentro, "exclusão e cancelamento também entram")
        self.assertEqual(achados, dentro | self.t_ades_a | self.t_incl_a | self.t_ades_t)
        self._entrar(token)
        html = self._painel().text
        for termo in fora:
            self.assertNotIn("/gz/termos/painel/pdf/%s\"" % termo.id, html)
            self.assertEqual(self._pdf(termo.id).status_code, 404)
        self.assertFalse(self._ids(html) & set(fora.ids))
        for termo in dentro:
            self.assertIn(termo.id, self._ids(html))
        for chave, selo in (("adesao", "Adesão"), ("inclusao", "Inclusão"),
                            ("exclusao", "Exclusão"), ("cancelamento", "Cancelamento")):
            self.assertIn('gz-selo-%s">%s<' % (chave, selo), html, "selo do tipo na linha")

    # ── guarda (não vermelho: a trava vem da fundação) ──────────────────
    def test_log_imutavel_ate_para_admin(self):
        log = self.env["gz.termo.link.log"].sudo().create({"acao": "abriu", "ip": "127.0.0.1"})
        for env in (self.env, self.env(user=self.gestor)):
            registro = log.with_env(env)
            with self.assertRaisesRegex(UserError, "não pode ser alterado"):
                registro.write({"ip": "10.0.0.1"})
            with self.assertRaisesRegex(UserError, "não pode ser excluído"):
                registro.unlink()
        self.assertTrue(log.exists())
        self.assertEqual(log.ip, "127.0.0.1")

    # ── extras desta tarefa (vermelhos também) ──────────────────────────
    def test_prorrogar_mantem_o_endereco_e_tem_teto(self):
        link, token = self._link(self.emp_a)
        agora = fields.Datetime.now()
        link.expira_em = agora + timedelta(days=10)
        link.action_prorrogar()
        self.assertGreater(link.expira_em, agora + timedelta(days=99))
        self.assertLess(link.expira_em, agora + timedelta(days=101))
        self.assertEqual(self.env["gz.termo.link"]._gz_por_token(token), link,
                         "prorrogar não troca o endereço")
        for _vez in range(5):
            link.action_prorrogar()
        self.assertLessEqual(link.expira_em, fields.Datetime.now() + timedelta(days=365))
        with self.assertRaises(ValidationError):
            link.expira_em = fields.Datetime.now() + timedelta(days=400)
        # Vencido prorroga e volta a abrir com o mesmo endereço.
        link.expira_em = agora - timedelta(days=1)
        self.assertFalse(self.env["gz.termo.link"]._gz_por_token(token))
        link.action_prorrogar()
        self.assertEqual(self.env["gz.termo.link"]._gz_por_token(token), link)
        # Revogado não prorroga nem volta pelo "desarquivar": só com endereço novo.
        link.action_revogar()
        with self.assertRaises(UserError):
            link.action_prorrogar()
        with self.assertRaises(UserError):
            link.active = True
        novo = self._gerar(link)
        self.assertTrue(link.active)
        self.assertEqual(self.env["gz.termo.link"]._gz_por_token(novo), link)
        self.assertFalse(self.env["gz.termo.link"]._gz_por_token(token))

    def test_expurgo_respeita_a_retencao(self):
        Log = self.env["gz.termo.link.log"].sudo()
        velhos = Log.create([{"acao": "abriu", "ip": "1.1.1.1"}, {"acao": "negado", "ip": "1.1.1.2"},
                             {"acao": "baixou", "ip": "1.1.1.3"}])
        ficam = Log.create([{"acao": "buscou", "ip": "2.2.2.1"}, {"acao": "limite", "ip": "2.2.2.2"},
                            {"acao": "baixou", "ip": "2.2.2.3"}])
        idades = {velhos[0]: 400, velhos[1]: 31, velhos[2]: 370,
                  ficam[0]: 300, ficam[1]: 29, ficam[2]: 2}
        for log, dias in idades.items():
            self.env.cr.execute(
                "UPDATE gz_termo_link_log SET create_date = now() at time zone 'utc' - %s * interval '1 day'"
                " WHERE id = %s", (dias, log.id))
        self.env.invalidate_all()
        # Nem a válvula do expurgo apaga o que ainda está no prazo, e nada se reescreve.
        with self.assertRaises(UserError):
            ficam[2].with_context(gz_expurgo_retencao=marca_do_servidor()).unlink()
        with self.assertRaises(UserError):
            ficam[2].with_context(gz_expurgo_retencao=marca_do_servidor()).write({"ip": "9.9.9.9"})
        Log._cron_expurgo()
        self.assertFalse(velhos.exists())
        self.assertEqual(ficam.exists(), ficam)
        cron = self.env.ref("gz_contratos_clinica.cron_gz_termo_link_expurgo")
        self.assertEqual(cron.code.strip(), "model._cron_expurgo()")
        self.assertEqual((cron.interval_number, cron.interval_type), (1, "days"))

    def test_periodo_padrao_30_dias_e_livre(self):
        antigo = self._termo("adesao", self.v_maria, self.emp_a,
                             quando=fields.Datetime.now() - timedelta(days=40))
        link, token = self._link(self.emp_a)
        self._entrar(token)
        self.assertNotIn(antigo.id, self._ids(self._painel().text), "padrão: 30 dias")
        self.assertNotIn(antigo.id, self._ids(self._painel(periodo="7").text))
        self.assertIn(self.t_ades_a.id, self._ids(self._painel(periodo="7").text))
        hoje = datetime.now(self.emp_a._gz_fuso()).date()
        livre = self._painel(periodo="livre", de=str(hoje - timedelta(days=45)), ate=str(hoje))
        self.assertIn(antigo.id, self._ids(livre.text))
        self.assertIn(self.t_ades_a.id, self._ids(livre.text))
        vazio = self._painel(periodo="livre", de="2001-01-01", ate="2001-01-31")
        self.assertEqual(vazio.status_code, 200)
        self.assertIn("Nenhum termo assinado neste período.", vazio.text)
        nada = self._painel(q="Zzyzx Inexistente")
        self.assertIn("Nada encontrado para", nada.text)
        self.assertIn("Zzyzx Inexistente", nada.text)
        # Janela acima de 366 dias é encurtada (não vira varredura da base inteira).
        enorme = self._painel(periodo="livre", de="2000-01-01", ate=str(hoje))
        self.assertEqual(enorme.status_code, 200)
        self.assertIn(self.t_ades_a.id, self._ids(enorme.text))

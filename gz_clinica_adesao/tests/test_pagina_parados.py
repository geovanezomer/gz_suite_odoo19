# -*- coding: utf-8 -*-
"""Aba "Contratos parados" na página dos termos da unidade (PAR1, entrega 1710a).

Pedido do dono (17/10/2026): ao lado dos contratos assinados, uma aba com quem começou e não
assinou — numa linha, como os assinados, com "Reenviar link" e o botão do WhatsApp do cliente.

Cada teste cobra uma regra e falha em `entrega-1610a` (a aba, as rotas e o campo da mensagem não
existiam). O acesso é exercido pela ROTA (HttpCase), com DUAS unidades: é a rota que a secretária
— e quem achou o link — usa. O WhatsApp é sempre simulado.
"""
import re
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlsplit

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import HttpCase, tagged

from odoo.addons.gz_contratos_clinica.controllers import termos_publico
from odoo.addons.gz_clinica.tests.comum import marca_do_servidor, contato_de_teste

from .test_adesao import ENVIO, _Base
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

NAVEGADOR = ("Mozilla/5.0 (Linux; Android 14; SM-A146M) AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/126.0 Mobile Safari/537.36")
ROBO_WHATSAPP = "WhatsApp/2.24.12.78 A"
CPF_A = "529.982.247-25"
CPF_B = "111.444.777-35"
CPF_NOVO = "390.533.447-05"
CEL_A = "48999887766"
CEL_NOVO = "48988776655"
CEL_B = "48977665544"
RODAPE_A = ("\n\n—\nNão responda: este é um canal apenas de comunicação do processo.\n"
            "Documentos e dúvidas: recepção Convsul Unidade Parados, WhatsApp (48) 99111-2222.")
CABECALHOS = {
    "Cache-Control": "no-store",
    "X-Robots-Tag": "noindex",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
}


class _AuxParados:
    """Montagem e auxiliares comuns às classes desta página (PAR1 e onda c1). Quem herda define
    `titular`, `vinculo` e `unidade` no `setUpClass`."""

    @classmethod
    def _pedido(cls, company=None, **vals):
        dados = {"titular_id": cls.titular.id, "titular_vinculo_id": cls.vinculo.id,
                 "convenio_id": cls.vinculo.convenio_id.id,
                 "company_id": (company or cls.unidade).id, "cpf": re.sub(r"\D", "", CPF_A),
                 "tipo": "inclusao", "celular": CEL_A}
        dados.update(vals)
        return cls.env["gz.clinica.adesao"].sudo().create(dados)

    @classmethod
    def _dependentes(cls, pedido, nomes):
        cls.env["gz.clinica.adesao.dependente"].sudo().create([{
            "adesao_id": pedido.id, "nome": nome, "data_nascimento": "2016-03-03",
            "parentesco": "filho", "situacao": "aguardando"} for nome in nomes])

    @classmethod
    def _termo(cls, pedido):
        """Termo de inclusão ainda sem assinatura (o que faz "Falta assinar" valer na fila)."""
        contrato = cls.env["gz.contrato"].create({
            "tipo_id": cls.env.ref("gz_contratos_clinica.tipo_termo_inclusao").id,
            "company_id": pedido.company_id.id, "vinculo_id": pedido.titular_vinculo_id.id})
        contrato.with_context(gz_contrato_interno=True).write({"estado": "em_assinatura"})
        pedido.sudo().contrato_id = contrato
        return contrato

    # ── auxiliares ──────────────────────────────────────────────────────
    def _link(self, empresa, nome):
        link = self.env["gz.termo.link"].create({"name": nome, "company_id": empresa.id})
        url = (link.action_gerar().get("context") or {}).get("default_url") or ""
        return link, url.rsplit("/gz/termos/", 1)[1]

    def _entrar(self, token):
        resposta = self.url_open("/gz/termos/%s" % token, allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        return resposta

    def _parados(self, **params):
        params = dict(params, aba="parados")
        return self.url_open("/gz/termos/painel", params=params, allow_redirects=False)

    @staticmethod
    def _ids(html):
        """Pedidos LISTADOS (pelo botão do WhatsApp de cada linha)."""
        return {int(n) for n in re.findall(r'/gz/termos/painel/whatsapp/(\d+)"', html)}

    @staticmethod
    def _linha(html, pedido):
        """A linha (`<tr>`) do pedido na tabela, pelo nº (os botões podem estar desabilitados)."""
        corpo = html.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
        linhas = [parte.split("</tr>", 1)[0] for parte in corpo.split("<tr")[1:]
                  if pedido.name in parte]
        assert len(linhas) == 1, "o pedido %s aparece %s vez(es)" % (pedido.name, len(linhas))
        return linhas[0]

    def _csrf(self, html):
        achado = re.search(r'name="csrf_token" value="([^"]+)"', html)
        self.assertTrue(achado, "o formulário é POST com CSRF")
        return achado.group(1)

    def _reenviar(self, pedido, csrf=None, periodo="30"):
        csrf = csrf or self._csrf(self._parados().text)
        return self.url_open("/gz/termos/painel/reenviar/%s" % pedido.id,
                             data={"csrf_token": csrf, "periodo": periodo},
                             allow_redirects=False)

    def _envios(self, pedido):
        return self.env["gz.clinica.adesao.envio"].sudo().search(
            [("adesao_id", "=", pedido.id), ("chave", "like", "%:pagina:%")])

    def _logs(self, **filtro):
        return self.env["gz.termo.link.log"].sudo().search(
            [(chave, "=", valor) for chave, valor in filtro.items()])

    def _neutro(self):
        resposta = self.url_open("/gz/termos/%s" % ("x" * 43), allow_redirects=False)
        self.assertEqual(resposta.status_code, 404)
        return resposta.content


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_par1")
class TestPaginaParados(HttpCase, _AuxParados, _Base):
    """Testes da tarefa PAR1 (autoatendimento instalado)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        env = cls.env
        cls.titular, cls.vinculo = cls._cenario(env, cpf=CPF_A, sufixo=" PA")
        cls.unidade = cls.vinculo.convenio_id.convenio_company_id
        cls.unidade.partner_id.tz = "America/Sao_Paulo"
        cls.unidade.write({"gz_adesao_nome_unidade": "Convsul Unidade Parados",
                           "gz_adesao_whatsapp_recepcao": "48 99111-2222"})
        cls.titular_b, cls.vinculo_b = cls._cenario(env, cpf=CPF_B, sufixo=" PB")
        cls.unidade_b = cls.vinculo_b.convenio_id.convenio_company_id
        contato_de_teste(cls.titular_b, phone="+55 48 97766-5544")

        agora = fields.Datetime.now()
        cls.p_preenchendo = cls._pedido(
            tipo="cadastro", estado="identificada", titular_id=False, titular_vinculo_id=False,
            t_nome="Carlos Pereira Novo", cpf=re.sub(r"\D", "", CPF_NOVO), celular=CEL_NOVO,
            identificada_em=agora - timedelta(days=2))
        cls.p_falta = cls._pedido(estado="aguardando_assinatura",
                                  identificada_em=agora - timedelta(days=1),
                                  primeiro_envio_em=agora - timedelta(hours=20))
        cls._dependentes(cls.p_falta, ["Ana Souza Lima", "Bruno Souza Lima", "Caio Souza Lima",
                                       "Duda Souza Lima", "Eva Souza Lima"])
        cls.termo_falta = cls._termo(cls.p_falta)
        cls.p_recusado = cls._pedido(estado="pendente", termo_alerta="recusado",
                                     identificada_em=agora - timedelta(days=3))
        cls.p_vencido = cls._pedido(estado="pendente", termo_alerta="vencido",
                                    identificada_em=agora - timedelta(days=4))
        cls.p_sem_celular = cls._pedido(estado="aguardando_assinatura", celular=False,
                                        identificada_em=agora - timedelta(days=5))
        cls._termo(cls.p_sem_celular)
        # Fora da aba: já assinou (na conferência), aprovado, encerrado, ainda sem código.
        cls.p_conferencia = cls._pedido(estado="pendente", assinada_em=agora,
                                        identificada_em=agora - timedelta(days=1))
        cls.p_concluida = cls._pedido(estado="concluida", identificada_em=agora - timedelta(days=1))
        cls.p_cancelada = cls._pedido(estado="cancelada", identificada_em=agora - timedelta(days=1))
        cls.p_codigo = cls._pedido(estado="identificando", celular=False)
        # Da OUTRA unidade, parado.
        cls.p_outra = cls._pedido(estado="aguardando_assinatura", company=cls.unidade_b,
                                  titular_id=cls.titular_b.id,
                                  titular_vinculo_id=cls.vinculo_b.id,
                                  convenio_id=cls.vinculo_b.convenio_id.id,
                                  cpf=re.sub(r"\D", "", CPF_B), celular=CEL_B,
                                  identificada_em=agora - timedelta(days=1))
        cls.fora = cls.p_conferencia | cls.p_concluida | cls.p_cancelada | cls.p_codigo \
            | cls.p_outra
        cls.dentro = cls.p_preenchendo | cls.p_falta | cls.p_recusado | cls.p_vencido \
            | cls.p_sem_celular

    def setUp(self):
        super().setUp()
        self.opener.headers["User-Agent"] = NAVEGADOR
        self.enviados = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source="generic", **kw:
                      self.enviados.append({"fone": fone, "texto": texto, "fonte": source,
                                            "finalidade": kw.get("finalidade")})
                      or {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)
        self.link, token = self._link(self.unidade, "Ana — recepção Parados")
        self._entrar(token)

    # ── abas e colunas ──────────────────────────────────────────────────
    def test_abas_colunas_e_quem_aparece(self):
        painel = self.url_open("/gz/termos/painel", allow_redirects=False)
        self.assertEqual(painel.status_code, 200)
        self.assertIn("Contratos assinados", painel.text)
        self.assertRegex(painel.text, r"Contratos parados\s*<span[^>]*>\s*5\s*</span>",
                         "a aba nova mostra quantos estão parados")
        self.assertFalse(self._ids(painel.text), "a aba padrão continua a dos assinados")
        html = self._parados().text
        for coluna in ("Data de entrada", "Titular", "Dependente(s)", "Última movimentação",
                       "Situação", "Reenviar link", "WhatsApp"):
            self.assertIn(">%s<" % coluna, html)
        self.assertEqual(self._ids(html), set(self.dentro.ids),
                         "parados da unidade: preenchendo, falta assinar, recusado, vencido")
        for pedido in self.fora:
            self.assertNotIn(pedido.name, html)
        # FD1 (1710d): a "Situação" é o estágio do CRM e, embaixo, só o detalhe que acrescenta —
        # "Preenchendo" e "Falta assinar" repetiriam o estágio (o selo do estágio é testado em
        # test_d1_parados_crm.py).
        for rotulo in ("Termo recusado", "Termo vencido"):
            self.assertIn(rotulo, html)
        self.assertIn("Carlos Pereira Novo", html, "cadastro novo: o nome digitado")
        # Dependentes como na aba dos termos: até 3 + "e mais N".
        self.assertIn("Ana Souza Lima", html)
        self.assertIn("Caio Souza Lima", html)
        self.assertNotIn("Duda Souza Lima", html)
        self.assertIn("e mais 2", html)
        # Hora local da unidade (São Paulo, UTC-3) na data de entrada.
        entrada = self.p_falta.identificada_em - timedelta(hours=3)
        self.assertIn(entrada.strftime("%d/%m/%Y %H:%M"), html)

    def test_sem_cpf_telefone_email_uc_no_html(self):
        csrf = self._csrf(self._parados().text)
        paginas = [self._parados(), self.url_open("/gz/termos/painel", data={
            "csrf_token": csrf, "aba": "parados", "q": CPF_A, "periodo": "30"},
            allow_redirects=False)]
        self.assertTrue(self._ids(paginas[1].text), "a busca por CPF acha o pedido")
        for pagina in paginas:
            html = pagina.text
            for cpf in (CPF_A, CPF_NOVO):
                digitos = re.sub(r"\D", "", cpf)
                for forma in (cpf, digitos, digitos[3:9]):
                    self.assertNotIn(forma, html, "CPF na tela")
            for fone in (CEL_A, CEL_NOVO, "99988-7766", "98877-6655", "99988 7766",
                         "98877 6655"):
                self.assertNotIn(fone, html, "telefone na tela")
            self.assertNotIn("wa.me", html, "o número nunca vai no HTML")
            self.assertNotIn("UC-AUTO", html)
            self.assertNotIn("@", html.split("<body", 1)[1].split("<script", 1)[0],
                             "nenhum e-mail na tela")

    def test_busca_e_periodo_pela_data_de_entrada(self):
        csrf = self._csrf(self._parados().text)

        def buscar(**dados):
            dados = dict(dados, csrf_token=csrf, aba="parados")
            return self._ids(self.url_open("/gz/termos/painel", data=dados,
                                           allow_redirects=False).text)

        self.assertEqual(buscar(q=self.p_recusado.name, periodo="30"), {self.p_recusado.id})
        self.assertEqual(buscar(q="Carlos Pereira", periodo="30"), {self.p_preenchendo.id})
        self.assertEqual(buscar(q=CPF_NOVO, periodo="30"), {self.p_preenchendo.id})
        self.assertFalse(buscar(q=CPF_NOVO[:-2], periodo="30"), "CPF pela metade não acha")
        self.assertIn(self.p_falta.id, buscar(q="Bruno Souza", periodo="30"),
                      "pelo nome do dependente")
        antigo = self._pedido(estado="aguardando_assinatura",
                              identificada_em=fields.Datetime.now() - timedelta(days=40))
        # Onda c1 (FC4, achado M2): na aba dos parados o padrão é "Todos" — o parado antigo é o
        # que mais precisa aparecer; o período virou filtro opcional, pela data de entrada.
        self.assertIn(antigo.id, buscar())
        self.assertIn(antigo.id, buscar(periodo="todos"))
        self.assertNotIn(antigo.id, buscar(periodo="30"))
        hoje = fields.Date.today()
        self.assertIn(antigo.id, buscar(periodo="livre",
                                        de=fields.Date.to_string(hoje - timedelta(days=60)),
                                        ate=fields.Date.to_string(hoje)))

    # ── unidade e 404 ──────────────────────────────────────────────────
    def test_pedido_de_outra_unidade_e_sem_sessao_404_identico(self):
        neutro = self._neutro()
        resposta = self.url_open("/gz/termos/painel/whatsapp/%s" % self.p_outra.id,
                                 allow_redirects=False)
        self.assertEqual(resposta.status_code, 404)
        self.assertEqual(resposta.content, neutro)
        for pedido in (self.p_outra, self.p_conferencia, self.p_concluida):
            resposta = self._reenviar(pedido)
            self.assertEqual(resposta.status_code, 404)
            self.assertEqual(resposta.content, neutro)
            self.assertFalse(self._envios(pedido), "nada vai para a fila")
        self.assertFalse(self._logs(acao="whatsapp", res_id=self.p_outra.id))
        # Sem sessão: as rotas novas também não respondem.
        self.url_open("/gz/termos/sair")
        resposta = self.url_open("/gz/termos/painel/whatsapp/%s" % self.p_falta.id,
                                 allow_redirects=False)
        self.assertEqual(resposta.status_code, 404)
        self.assertEqual(resposta.content, neutro)

    # ── reenviar ───────────────────────────────────────────────────────
    def test_reenvio_pela_fila_com_rodape_trava_de_12h_e_registro(self):
        resposta = self._reenviar(self.p_falta)
        self.assertEqual(resposta.status_code, 200)
        for cabecalho, esperado in CABECALHOS.items():
            self.assertIn(esperado, resposta.headers.get(cabecalho, ""))
        self.assertIn("Link reenviado", resposta.text)
        envio = self._envios(self.p_falta)
        self.assertEqual(len(envio), 1)
        self.assertEqual((envio.momento, envio.destinatario, envio.company_id),
                         ("assinar", "solicitante", self.unidade))
        self.assertFalse(self.enviados, "nada sai dentro da requisição: quem envia é a fila")
        self.env["gz.clinica.adesao"]._cron_envios()
        saida = [e for e in self.enviados if (e["fonte"] or "").startswith("gz_clinica_adesao_fila")]
        self.assertEqual(len(saida), 1)
        self.assertEqual(saida[0]["finalidade"], "processo")
        self.assertTrue(saida[0]["texto"].endswith(RODAPE_A), saida[0]["texto"])
        self.assertIn("/adesao/r/%s/" % self.p_falta.id, saida[0]["texto"], "o link pessoal")
        log = self._logs(acao="reenviou", link_id=self.link.id)
        self.assertEqual(len(log), 1, "registro imutável do reenvio")
        self.assertEqual((log.res_model, log.res_id), ("gz.clinica.adesao", self.p_falta.id))
        notas = self.p_falta.message_ids.mapped("body")
        self.assertTrue(any("Link reenviado pela página de termos (link de Ana — recepção "
                            "Parados)" in (nota or "") for nota in notas), notas)
        # Segundo clique: a trava de 12 h, com mensagem clara e sem nada novo na fila.
        de_novo = self._reenviar(self.p_falta)
        self.assertEqual(de_novo.status_code, 200)
        self.assertIn("12 horas", de_novo.text)
        self.assertEqual(len(self._envios(self.p_falta)), 1)
        self.assertEqual(len(self._logs(acao="reenviou", link_id=self.link.id)), 1)
        self.assertRegex(self._parados().text, r"disabled[^>]*>\s*Reenviar link",
                         "dentro das 12 h o botão fica desabilitado")
        # Passadas 12 h, libera.
        self.p_falta.sudo().parado_reenvio_em = fields.Datetime.now() - timedelta(hours=13)
        self.assertEqual(self._reenviar(self.p_falta).status_code, 200)
        self.assertEqual(len(self._envios(self.p_falta)), 2)

    def test_reenvio_manda_o_link_certo_para_a_etapa(self):
        esperados = {self.p_preenchendo: "retomada_cadastro", self.p_recusado: "termo_recusado",
                     self.p_vencido: "termo_vencido", self.p_falta: "assinar"}
        csrf = self._csrf(self._parados().text)
        for pedido, momento in esperados.items():
            with self.subTest(pedido=pedido.name):
                self.assertEqual(self._reenviar(pedido, csrf).status_code, 200)
                self.assertEqual(self._envios(pedido).mapped("momento"), [momento])
        texto = self._envios(self.p_recusado)._gz_texto()
        self.assertIn("peça um termo novo", texto)
        self.assertTrue(texto.endswith(RODAPE_A))

    def test_reenvio_sem_celular_confirmado_desabilitado(self):
        # Onda c1 (FC4, achado M3): sem celular confirmado, o reenvio vai para o MESMO destino da
        # fila (o celular do cadastro do titular, como o convite) — só fica desabilitado quando
        # não há número nem no pedido nem no cadastro.
        sem_fone = self.env["res.partner"].create({
            "name": "Silvio Sem Fone PA", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": "861.613.810-28"})
        pedido = self._pedido(estado="aguardando_assinatura", celular=False,
                              titular_id=sem_fone.id, cpf="86161381028",
                              identificada_em=fields.Datetime.now() - timedelta(days=6))
        self._termo(pedido)
        html = self._parados().text
        self.assertIn('action="/gz/termos/painel/reenviar/%s"' % self.p_sem_celular.id, html,
                      "sem celular confirmado, mas com o celular do cadastro: reenvia")
        linha = self._linha(html, pedido)
        self.assertNotIn("/gz/termos/painel/reenviar/%s" % pedido.id, linha)
        self.assertIn("disabled", linha)
        self.assertIn("Sem celular no pedido nem no cadastro", linha)
        resposta = self._reenviar(pedido)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Sem celular no pedido nem no cadastro", resposta.text)
        self.assertFalse(self._envios(pedido))
        self.assertFalse(self._logs(acao="reenviou", res_id=pedido.id))

    def test_reenvio_exige_csrf_e_robo_nao_tem_efeito(self):
        sem_csrf = self.url_open("/gz/termos/painel/reenviar/%s" % self.p_falta.id,
                                 data={"periodo": "30"}, allow_redirects=False)
        self.assertGreaterEqual(sem_csrf.status_code, 400)
        csrf = self._csrf(self._parados().text)
        self.opener.headers["User-Agent"] = ROBO_WHATSAPP
        robo = self._reenviar(self.p_falta, csrf)
        self.assertEqual(robo.status_code, 404)
        robo_wa = self.url_open("/gz/termos/painel/whatsapp/%s" % self.p_falta.id,
                                allow_redirects=False)
        self.assertEqual(robo_wa.status_code, 404)
        self.assertFalse(self._envios(self.p_falta))
        self.assertFalse(self._logs(acao="reenviou"))
        self.assertFalse(self._logs(acao="whatsapp"))

    def test_reenvio_conta_no_limite_da_hora_429(self):
        self.env["gz.termo.link.log"].sudo().create([{
            "acao": "baixou", "link_id": self.link.id, "company_id": self.unidade.id}
            for _i in range(60)])
        resposta = self._reenviar(self.p_falta)
        self.assertEqual(resposta.status_code, 429)
        self.assertFalse(self._envios(self.p_falta))
        self.assertEqual(len(self._logs(acao="limite", link_id=self.link.id)), 1)

    # ── WhatsApp ───────────────────────────────────────────────────────
    def test_whatsapp_registra_e_redireciona_com_a_mensagem_da_unidade(self):
        self.unidade.gz_adesao_whatsapp_parados_texto = "Oi {nome}! Aqui é a {unidade}."
        resposta = self.url_open("/gz/termos/painel/whatsapp/%s" % self.p_falta.id,
                                 allow_redirects=False)
        self.assertEqual(resposta.status_code, 303)
        for cabecalho, esperado in CABECALHOS.items():
            self.assertIn(esperado, resposta.headers.get(cabecalho, ""))
        destino = urlsplit(resposta.headers["Location"])
        self.assertEqual((destino.scheme, destino.netloc, destino.path),
                         ("https", "wa.me", "/55%s" % CEL_A))
        self.assertEqual(parse_qs(destino.query)["text"],
                         ["Oi Marina! Aqui é a Convsul Unidade Parados."])
        log = self._logs(acao="whatsapp", link_id=self.link.id)
        self.assertEqual(len(log), 1, "o clique fica registrado")
        self.assertEqual((log.res_model, log.res_id), ("gz.clinica.adesao", self.p_falta.id))
        # Padrão: o texto do dono, com o 1º nome e o nome público da unidade (neutro desde a
        # PAR2: "concluir o seu pedido" serve ao cadastro novo e à inclusão).
        self.unidade.gz_adesao_whatsapp_parados_texto = False
        padrao = self.url_open("/gz/termos/painel/whatsapp/%s" % self.p_preenchendo.id,
                               allow_redirects=False)
        self.assertEqual(unquote(parse_qs(urlsplit(padrao.headers["Location"]).query)["text"][0]),
                         "Olá Carlos, aqui é da Convsul Unidade Parados. Estou aqui para ajudar "
                         "você a concluir o seu pedido.")

    def test_optout_mostra_selo_e_o_botao_continua(self):
        self.env["wl.consent"].sudo().set_state(CEL_A, "opted_out", source="teste PAR1")
        html = self._parados().text
        linha = html.split("/gz/termos/painel/whatsapp/%s\"" % self.p_falta.id)[1]
        linha = linha.split("</tr>", 1)[0]
        self.assertIn("Pediu para sair do WhatsApp", linha)
        outra = html.split("/gz/termos/painel/whatsapp/%s\"" % self.p_preenchendo.id)[1]
        self.assertNotIn("Pediu para sair do WhatsApp", outra.split("</tr>", 1)[0])
        self.assertEqual(self.url_open("/gz/termos/painel/whatsapp/%s" % self.p_falta.id,
                                       allow_redirects=False).status_code, 303,
                         "o WhatsApp é contato humano: continua")

    def test_texto_do_whatsapp_valida_variaveis_e_aparece_nas_definicoes(self):
        with self.assertRaises(ValidationError):
            self.unidade.gz_adesao_whatsapp_parados_texto = "Olá {nome}, CPF {cpf}"
        self.unidade.gz_adesao_whatsapp_parados_texto = "Olá {nome} — {unidade}"
        nova = self.env["res.company"].create({"name": "Unidade nova PAR1"})
        self.assertIn("{nome}", nova.gz_adesao_whatsapp_parados_texto)
        vista = self.env.ref("gz_clinica_adesao.res_config_settings_view_form_gz_adesao")
        self.assertIn("gz_adesao_whatsapp_parados_texto", vista.arch_db)


GRANDE = "9999999999999999999999999"


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fc4")
class TestC1Parados(HttpCase, _AuxParados, _Base):
    """Onda c1 (auditoria funcional 17/10/2026) — FC4, a aba dos parados.

    M2: padrão "Todos", do mais antigo para o mais novo; o período virou filtro opcional (S11:
    os parados de 40, 65 e 95 dias sumiam no padrão de 30 dias). M3: o pedido do convite (sem
    celular confirmado) reenvia pelo MESMO destino da fila — o celular do cadastro (S20). B5:
    telefone fixo → "ligue" (os dois botões). B8: nada de consulta por linha. Q2: `?p=` enorme vai
    para a última página. Cada teste falha em `c1_base`."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                       tracking_disable=True))
        cls.titular, cls.vinculo = cls._cenario(cls.env, cpf="714.602.380-01", sufixo=" FC4")
        cls.unidade = cls.vinculo.convenio_id.convenio_company_id
        cls.unidade.partner_id.tz = "America/Sao_Paulo"
        cls.unidade.write({"gz_adesao_nome_unidade": "Convsul Unidade FC4",
                           "gz_adesao_whatsapp_recepcao": "48 99111-2222"})
        agora = fields.Datetime.now()
        cls.por_dias = {}
        for dias in (2, 95, 40, 1, 65):
            pedido = cls._pedido(estado="aguardando_assinatura", cpf="71460238001",
                                 identificada_em=agora - timedelta(days=dias))
            cls._termo(pedido)
            cls.por_dias[dias] = pedido

    @classmethod
    def _titular(cls, nome, cpf, fone):
        parceiro = cls.env["res.partner"].create({"name": nome, "is_paciente": True,
                                                  "data_nascimento": NASCIMENTO_ADULTO, "vat": cpf,
                                                  "phone": fone})
        vinculo = cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": parceiro.id, "convenio_id": cls.vinculo.convenio_id.id,
            "numero_identificacao": "UC-FC4-%s" % parceiro.id,
            "data_adesao": fields.Date.today() - timedelta(days=90)})
        return parceiro, vinculo

    def _pelo_convite(self, nome, cpf, fone):
        """O caminho que o funil recomenda para dependentes: o convite pela ficha (S20)."""
        _parceiro, vinculo = self._titular(nome, cpf, fone)
        convite, _url = self.env["gz.clinica.adesao.convite"]._gz_criar(vinculo, origem="ficha")
        pedido, _token = self.env["gz.clinica.adesao"]._gz_abrir_por_convite(convite)
        self.assertEqual(pedido.convite_id, convite)
        self.assertFalse(pedido.celular, "premissa: o convite não grava celular")
        return pedido

    def setUp(self):
        super().setUp()
        self.opener.headers["User-Agent"] = NAVEGADOR
        self.enviados = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source="generic", **kw:
                      self.enviados.append({"fone": fone, "texto": texto, "fonte": source})
                      or {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)
        self.link, token = self._link(self.unidade, "Ana — recepção FC4")
        self._entrar(token)

    @staticmethod
    def _periodo_marcado(html):
        """O período marcado nos chips (o `value` do rádio `periodo` com `checked`)."""
        marcados = [re.search(r'value="([^"]*)"', tag).group(1)
                    for tag in re.findall(r'<input[^>]*name="periodo"[^>]*>', html)
                    if "checked" in tag]
        return marcados[0] if len(marcados) == 1 else marcados

    @staticmethod
    def _ordem(html):
        return [int(n) for n in re.findall(r'/gz/termos/painel/whatsapp/(\d+)"', html)]

    def _post(self, **dados):
        csrf = self._csrf(self.url_open("/gz/termos/painel", allow_redirects=False).text)
        return self.url_open("/gz/termos/painel", data=dict(dados, csrf_token=csrf),
                             allow_redirects=False)

    # ── M2 ──────────────────────────────────────────────────────────────
    def test_padrao_todos_do_mais_antigo_e_o_periodo_e_filtro(self):
        todos = [self.por_dias[dias].id for dias in (95, 65, 40, 2, 1)]
        recentes = [self.por_dias[2].id, self.por_dias[1].id]
        html = self._parados().text
        self.assertEqual(self._ordem(html), todos, "todos os parados, do mais antigo")
        self.assertEqual(self._periodo_marcado(html), "todos")
        self.assertIn("do mais antigo para o mais novo", html)
        # O contador da aba (na dos assinados) conta todos os parados, não só os de 30 dias.
        assinados = self.url_open("/gz/termos/painel", allow_redirects=False).text
        self.assertRegex(assinados, r"Contratos parados\s*<span[^>]*>\s*5\s*</span>")
        self.assertEqual(self._periodo_marcado(assinados), "30",
                         "a aba dos assinados continua nos 30 dias")
        # Trocar de aba: o padrão de uma ("30 dias") vira o padrão da outra ("Todos").
        trocou = self._post(aba="parados", aba_atual="assinados", periodo="30").text
        self.assertEqual(self._ordem(trocou), todos)
        # O período é filtro: escolhido na aba, vale (pela data de entrada), na mesma ordem.
        self.assertEqual(self._ordem(self._post(aba_atual="parados", periodo="30").text),
                         recentes)
        self.assertEqual(self._ordem(self._post(aba="parados", aba_atual="assinados",
                                                periodo="7").text), recentes,
                         "um período escolhido passa de uma aba para a outra, como a busca")
        # E de volta: "Todos" não existe nos assinados (vira os 30 dias de sempre).
        volta = self._post(aba="assinados", aba_atual="parados", periodo="todos")
        self.assertEqual(volta.status_code, 200)
        self.assertEqual(self._periodo_marcado(volta.text), "30")

    # ── M3 ──────────────────────────────────────────────────────────────
    def test_pedido_do_convite_reenvia_pelo_destino_da_fila(self):
        pedido = self._pelo_convite("Tereza Convite FC4", "325.710.890-72", "+55 48 99777-1122")
        pedido.sudo().write({"estado": "aguardando_assinatura",
                             "primeiro_envio_em": fields.Datetime.now()})
        self._termo(pedido)
        linha = self._linha(self._parados().text, pedido)
        self.assertIn('action="/gz/termos/painel/reenviar/%s"' % pedido.id, linha,
                      "o convite chega no celular do cadastro: o reenvio também")
        resposta = self._reenviar(pedido, periodo="todos")
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("Link reenviado", resposta.text)
        envio = self._envios(pedido)
        self.assertEqual(envio.mapped("momento"), ["assinar"])
        self.env["gz.clinica.adesao"]._cron_envios()
        saida = [e for e in self.enviados
                 if (e["fonte"] or "").startswith("gz_clinica_adesao_fila")]
        self.assertEqual(len(saida), 1)
        self.assertEqual(re.sub(r"\D", "", saida[0]["fone"])[-11:], "48997771122",
                         "o MESMO destino das outras mensagens do pedido (`_gz_destino_whatsapp`)")
        self.assertIn("/adesao/r/%s/" % pedido.id, saida[0]["texto"])

    # ── B5 ──────────────────────────────────────────────────────────────
    def test_telefone_fixo_vira_ligue(self):
        fixo = self._pelo_convite("Fausto Fixo FC4", "638.205.170-57", "(48) 3434-5566")
        linha = self._linha(self._parados().text, fixo)
        self.assertNotIn("/gz/termos/painel/whatsapp/%s" % fixo.id, linha,
                         "telefone fixo não tem WhatsApp: o botão não abre conversa")
        self.assertNotIn("/gz/termos/painel/reenviar/%s" % fixo.id, linha,
                         "nem o reenvio, que iria para o fixo e falharia")
        self.assertIn("Telefone fixo", linha)
        self.assertIn("ligue para a família", linha)
        self.assertEqual(self.url_open("/gz/termos/painel/whatsapp/%s" % fixo.id,
                                       allow_redirects=False).status_code, 404)
        # Celular sem o nono dígito (12 dígitos, o local começa por 9): continua valendo.
        antigo = self._pelo_convite("Gilda Celular Antigo FC4", "452.901.630-77",
                                    "(48) 9988-7766")
        self.assertIn("/gz/termos/painel/whatsapp/%s" % antigo.id,
                      self._linha(self._parados().text, antigo))

    # ── B8 ──────────────────────────────────────────────────────────────
    def test_aba_sem_consulta_por_linha(self):
        Empresa = type(self.env["res.company"])
        original = Empresa._gz_adesao_mensagem
        chamadas = []

        def contar(empresa, momento):
            chamadas.append((empresa.id, momento))
            return original(empresa, momento)

        hoje = fields.Date.today()
        with patch.object(Empresa, "_gz_adesao_mensagem", contar):
            html = self._parados(periodo="livre", de=fields.Date.to_string(hoje - timedelta(
                days=120)), ate=fields.Date.to_string(hoje)).text
        self.assertEqual(len(self._ordem(html)), 5, "premissa: as 5 linhas na página")
        self.assertTrue(chamadas)
        self.assertEqual(len(chamadas), len(set(chamadas)),
                         "a mensagem da unidade: uma leitura por unidade e momento, não por linha")

        def consultas(por_pagina):
            self.env.invalidate_all()
            antes = self.env.cr.sql_log_count
            self.link._gz_parados_pagina(por_pagina=por_pagina)
            return self.env.cr.sql_log_count - antes

        consultas(5)
        self.assertLessEqual(consultas(5) - consultas(2), 1,
                             "5 linhas custam (quase) o mesmo que 2: sem consulta por linha")

    # ── Q2 ──────────────────────────────────────────────────────────────
    def test_pagina_enorme_na_aba_dos_parados_vai_para_a_ultima(self):
        with patch.object(termos_publico, "POR_PAGINA", 2):
            for pagina in (GRANDE, "99999999999", "3"):
                with self.subTest(p=pagina):
                    resposta = self._parados(p=pagina)
                    self.assertEqual(resposta.status_code, 200)
                    self.assertEqual(self._ordem(resposta.text), [self.por_dias[1].id],
                                     "a última página: o mais novo")
                    self.assertIn("Mostrando 5–5 de 5", resposta.text)
            self.assertEqual(self._ordem(self._parados(p="2").text),
                             [self.por_dias[40].id, self.por_dias[2].id])

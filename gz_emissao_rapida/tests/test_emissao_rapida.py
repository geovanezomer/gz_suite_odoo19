# -*- coding: utf-8 -*-
"""Testes da tela pública de emissão rápida.

A tela é acessada sem login, por link revogável. Todo o controle de
acesso é o token mais a conferência de vínculo entre registro e link —
não há sessão para apoiar. Isso torna as rotas o ponto mais exposto do
portfólio depois dos gateways de bot do ``odoo_mcp_manager``.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_emissao_rapida --stop-after-init

Convenção: testes ``EXPECTATIVA`` fixam o comportamento correto e falham
contra o código atual. Ver
``gz_importacao_mcp_notas/doc/auditoria-fase3.md``.
"""
import re

from odoo.tests.common import HttpCase
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestEmissaoRapida(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.company = cls.env.company

        cls.link = cls.env['gz.emissao.link'].create({
            'name': 'Balcão Teste',
            'company_id': cls.company.id,
        })
        cls.outro_link = cls.env['gz.emissao.link'].create({
            'name': 'Balcão Filial Teste',
            'company_id': cls.company.id,
        })

    # ── 1. Token ──────────────────────────────────────────────────────

    def test_token_valido_abre_o_formulario(self):
        r = self.url_open('/emitir/%s' % self.link.token)
        self.assertEqual(r.status_code, 200)

    def test_token_invalido_devolve_404(self):
        """404 e não 403: negar acesso confirmaria que a rota existe."""
        r = self.url_open('/emitir/token-que-nao-existe')
        self.assertEqual(r.status_code, 404)

    def test_link_desativado_devolve_404(self):
        self.link.active = False
        r = self.url_open('/emitir/%s' % self.link.token)
        self.assertEqual(r.status_code, 404)
        self.link.active = True

    def test_regenerar_token_invalida_o_anterior(self):
        antigo = self.link.token
        self.link.action_regenerar_token()
        self.assertNotEqual(self.link.token, antigo)
        r = self.url_open('/emitir/%s' % antigo)
        self.assertEqual(r.status_code, 404)

    def test_tokens_sao_unicos(self):
        self.assertNotEqual(self.link.token, self.outro_link.token)

    # ── 2. Vínculo entre registro e link ──────────────────────────────

    def test_registro_de_outro_link_nao_e_exibido(self):
        """Trocar o número na URL não pode mostrar atendimento alheio."""
        registro = self.env['gz.emissao.registro'].create({
            'link_id': self.outro_link.id,
            'company_id': self.company.id,
            'valor': 100.0,
            'forma_pagamento': 'dinheiro',
        })
        r = self.url_open('/emitir/%s?r=%s' % (self.link.token, registro.id))
        # A página abre normalmente, mas sem o painel do registro alheio —
        # o controller confere candidato.link_id == link antes de passar
        # 'registro' ao template.
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('Nº do recibo', r.text)

    def test_status_de_registro_alheio_devolve_vazio(self):
        registro = self.env['gz.emissao.registro'].create({
            'link_id': self.outro_link.id,
            'company_id': self.company.id,
            'valor': 100.0,
            'forma_pagamento': 'dinheiro',
        })
        resultado = self.opener.post(
            self.base_url() + '/emitir/%s/status/%s' % (
                self.link.token, registro.id),
            json={'jsonrpc': '2.0', 'method': 'call', 'id': 1,
                  'params': {}},
        ).json()
        self.assertFalse(resultado.get('result'))

    def test_baixar_de_registro_alheio_devolve_404(self):
        registro = self.env['gz.emissao.registro'].create({
            'link_id': self.outro_link.id,
            'company_id': self.company.id,
            'valor': 100.0,
            'forma_pagamento': 'dinheiro',
        })
        r = self.url_open('/emitir/%s/baixar/%s/pdf' % (
            self.link.token, registro.id))
        self.assertEqual(r.status_code, 404)


    def _gz_postar(self, url, data):
        """POST com token CSRF, como um navegador faria.

        A rota /emitir/<token>/enviar tem csrf=True — proteção correta
        para formulário público. O ``url_open`` posta sem token e recebe
        400, e o teste falhava antes de exercitar a validação que ele
        verifica.

        Buscar o token na própria página é o que o navegador faz, e testa
        o fluxo real em vez de contornar a proteção.
        """
        pagina = self.url_open(url.rsplit('/', 1)[0])
        achado = re.search(
            r'name="csrf_token"\s+value="([^"]+)"', pagina.text)
        if achado:
            data = dict(data, csrf_token=achado.group(1))
        return self.url_open(url, data=data)
    # ── 3. Teto de valor ──────────────────────────────────────────────

    def test_valor_zero_e_recusado(self):
        r = self._gz_postar('/emitir/%s/enviar' % self.link.token, {
            'documento': '52998224725', 'nome': 'Cliente Balcão',
            'descricao': 'Serviço', 'valor': '0', 'forma': 'dinheiro',
        })
        self.assertEqual(r.status_code, 200)
        self.assertIn('maior que zero', r.text)

    def test_valor_ambiguo_e_recusado_com_a_pergunta(self):
        """A3: "1.500" virava R$ 1,50 na nota. Agora volta ao formulário perguntando."""
        antes = self.env['gz.emissao.registro'].search_count([])
        r = self._gz_postar('/emitir/%s/enviar' % self.link.token, {
            'documento': '52998224725', 'nome': 'Cliente Balcão',
            'descricao': 'Serviço', 'valor': '1.500', 'forma': 'dinheiro',
        })
        self.assertEqual(r.status_code, 200)
        self.assertIn('1.500,00', r.text)
        self.assertNotIn('/emitir/%s?r=' % self.link.token, r.url)
        self.assertEqual(self.env['gz.emissao.registro'].search_count([]), antes)

    def test_valor_ambiguo_na_divisao_tambem_e_recusado(self):
        """Na divisão, linha com valor ilegível era ignorada em silêncio (e a primeira forma
        levava tudo). Ambíguo ali também volta perguntando."""
        r = self._gz_postar('/emitir/%s/enviar' % self.link.token, {
            'documento': '52998224725', 'nome': 'Cliente Balcão',
            'descricao': 'Serviço', 'valor': '2.000,00', 'forma': 'dinheiro',
            'valor_2': '1.500', 'forma_2': 'pix',
        })
        self.assertEqual(r.status_code, 200)
        self.assertIn('1.500,00', r.text)
        self.assertNotIn('/emitir/%s?r=' % self.link.token, r.url)

    def test_valor_acima_do_teto_e_recusado_no_servidor(self):
        """Checagem no navegador é contornável; a que vale é esta."""
        self.company.gz_emissao_valor_maximo = 500.0
        r = self._gz_postar('/emitir/%s/enviar' % self.link.token, {
            'documento': '52998224725', 'nome': 'Cliente Balcão',
            'descricao': 'Serviço', 'valor': '5000', 'forma': 'dinheiro',
        })
        self.assertEqual(r.status_code, 200)
        self.assertNotIn('/emitir/%s?r=' % self.link.token, r.url)

    def test_recusa_preserva_o_que_foi_digitado(self):
        """No balcão, perder os dados significa refazer com o cliente esperando."""
        r = self._gz_postar('/emitir/%s/enviar' % self.link.token, {
            'documento': '52998224725', 'nome': 'Fulano Preservado',
            'descricao': 'Serviço', 'valor': '0', 'forma': 'dinheiro',
        })
        self.assertIn('Fulano Preservado', r.text)

    # ══════════════════════════════════════════════════════════════════
    # Correções da auditoria 06/08/2026 — E1 e E2
    # ══════════════════════════════════════════════════════════════════

    def test_download_entrega_o_arquivo_ao_operador(self):
        """O download redireciona para /web/content, que o público não lê.

        Os anexos fiscais são criados sem ``public=True`` e com
        ``res_model='account.move'``. A tela é pública por desenho — não há
        login. Resultado: o operador clica em "Baixar PDF" e recebe erro de
        acesso, e a verificação de token feita logo acima nunca é
        exercitada.

        O correto é servir os bytes do próprio controller, que já validou
        token e vínculo. Marcar os anexos como públicos seria a saída
        errada: entregaria os documentos a quem adivinhasse um id e
        descartaria a proteção que o módulo construiu.
        """
        move = self.env['account.move'].create({
            'move_type': 'out_invoice',
            'partner_id': self.env['res.partner'].create(
                {'name': 'Cliente Download'}).id,
            'company_id': self.company.id,
            'invoice_line_ids': [(0, 0, {
                'name': 'Serviço', 'quantity': 1, 'price_unit': 100.0,
                'tax_ids': [(5, 0, 0)],
            })],
        })
        anexo = self.env['ir.attachment'].create({
            'name': 'NFSe_teste.pdf',
            'raw': b'%PDF-1.4 conteudo de teste',
            'mimetype': 'application/pdf',
            'res_model': 'account.move',
            'res_id': move.id,
        })
        move.l10n_br_fiscal_pdf_id = anexo.id
        registro = self.env['gz.emissao.registro'].create({
            'link_id': self.link.id,
            'company_id': self.company.id,
            'valor': 100.0,
            'move_id': move.id,
        })

        r = self.url_open('/emitir/%s/baixar/%s/pdf' % (
            self.link.token, registro.id), allow_redirects=True)
        self.assertEqual(
            r.status_code, 200,
            'O operador autenticado pelo token deve receber o arquivo.')
        self.assertIn(b'%PDF', r.content[:64])

    def test_busca_encontra_parceiro_por_documento_formatado(self):
        """``buscar_parceiro`` varre até 5.000 contatos em Python.

        Acima disso, quem ficar fora do limite não é encontrado e o cliente
        existente é cadastrado de novo — duplicidade criada pelo código que
        existe para evitá-la. A comparação precisa acontecer no banco, com
        coluna normalizada indexada.

        O teste usa um documento cuja formatação difere da gravada, que é o
        caso real: o cadastro tem pontuação, o operador digita só números.
        """
        alvo = self.env['res.partner'].create({
            'name': 'Cliente Formatado',
            'vat': '529.982.247-25',
            'email': 'formatado@teste.com',
        })
        self.assertTrue(alvo)

        # Envelope JSON-RPC completo.
        #
        # A rota migrou de type="json" para type="jsonrpc" na limpeza de
        # warnings do Odoo 19. O alias legado aceitava só {"params": ...};
        # o jsonrpc exige jsonrpc, method e id. Sem eles a resposta não
        # traz "result", e o teste lia None — o que parecia parceiro não
        # encontrado.
        resposta = self.opener.post(
            self.base_url() + '/emitir/%s/buscar' % self.link.token,
            json={
                'jsonrpc': '2.0',
                'method': 'call',
                'id': 1,
                'params': {'documento': '52998224725'},
            },
        ).json()
        resultado = resposta.get('result') or {}
        self.assertNotIn(
            'error', resposta,
            'A rota devolveu erro: %s' % resposta.get('error'))

        self.assertTrue(
            resultado.get('encontrado'),
            'O parceiro existe e deve ser encontrado pelo documento sem '
            'formatação.')
        self.assertEqual(resultado.get('nome'), 'Cliente Formatado')

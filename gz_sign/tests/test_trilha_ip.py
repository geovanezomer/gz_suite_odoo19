# -*- coding: utf-8 -*-
"""IP não forjável e documento não servido fora do prazo.

**A1 — o IP.** `_gz_ip` lia o PRIMEIRO elemento de `X-Forwarded-For`. O
nginx apenas ANEXA o IP real ao fim da cadeia, então quem assina podia
mandar `X-Forwarded-For: 1.2.3.4` e ter esse valor gravado na trilha.

Num log cujo propósito inteiro é valor probatório, isso é pior que não
registrar nada: o sistema passa a AFIRMAR algo falso. E a justificativa
original — "senão viria 127.0.0.1" — não se sustenta: com `proxy_mode`,
que é como o VPS roda, o `remote_addr` já é o IP do cliente.

**M3 — o download.** `/gz/sign/<token>/documento` não chamava
`_gz_link_valido()`. Termo de consentimento e contrato de trabalho
continuavam baixáveis depois de o pedido ser cancelado.
"""
# Odoo 19: o servidor web do HttpCase usa a MESMA transação do teste — o
# commit (padrão antigo, anterior ao Odoo 16) é proibido e desnecessário, e
# a limpeza manual também: tudo é desfeito ao fim do teste (26/09/2026).
from odoo.tests import HttpCase, tagged

#: FN2: o agente padrão do `requests` é robô de prévia (página neutra, sem PDF).
NAVEGADOR = {"User-Agent": "Mozilla/5.0 (Linux; Android 14) Chrome/129.0 Mobile"}


@tagged("post_install", "-at_install", "gz_sign_trilha")
class TestTrilhaIp(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.pedido = cls.env["gz.sign.request"].create({
            "documento": b"JVBERi0xLjQK",   # PDF mínimo em base64
            "documento_nome": "termo.pdf",
            "assunto": "Termo (teste)",
            "signatario_ids": [(0, 0, {
                "nome": "Maria Teste",
                "email": "maria@example.com",
            })],
        })
        cls.signatario = cls.pedido.signatario_ids[0]

    def _enviar(self):
        """Envia e devolve o token EM CLARO — que só existe uma vez."""
        self.pedido.action_enviar()
        # `action_enviar` gera o token dentro dele; para o teste, geramos
        # um novo e ficamos com o claro. É o único caminho: o banco
        # guarda apenas o hash, por desenho.
        return self.signatario._gz_gerar_token()

    # ══════════════════════════════════════════════════════════════════
    def test_x_forwarded_for_nao_define_o_ip_da_trilha(self):
        """A regressão exata. Falha contra o código antigo.

        O cliente manda um IP inventado; a trilha não pode aceitá-lo.
        """
        token = self._enviar()

        self.url_open(
            "/gz/sign/%s" % token,
            headers={"X-Forwarded-For": "1.2.3.4", "User-Agent": "Mozilla/5.0 (Linux; Android 14) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0 Mobile Safari/537.36"},
        )
        self.env.invalidate_all()
        registros = self.env["gz.sign.log"].search([
            ("request_id", "=", self.pedido.id),
            ("acao", "=", "visualizado"),
        ])
        self.assertTrue(registros, "A abertura deveria ter virado registro.")
        for registro in registros:
            self.assertNotEqual(
                registro.ip, "1.2.3.4",
                "A trilha gravou o IP que o próprio signatário informou. "
                "O nginx ANEXA o real ao fim da cadeia; ler o primeiro "
                "elemento entrega o campo a quem assina.")

    def test_documento_cancelado_nao_e_servido(self):
        """M3 — a guarda que faltava na rota de download."""
        token = self._enviar()
        self.pedido.state = "cancelado"

        resposta = self.url_open("/gz/sign/%s/documento" % token, headers=NAVEGADOR)
        self.assertEqual(
            resposta.status_code, 404,
            "Pedido cancelado não pode continuar servindo o documento.")

    def test_quem_ja_assinou_ainda_baixa(self):
        """O contraponto: a guarda não pode tirar da pessoa o próprio ato.

        `_gz_link_valido` recusa quem já assinou — corretamente, para
        impedir segunda assinatura. Aplicá-lo cru ao download negaria o
        documento a quem tem mais direito a ele.
        """
        token = self._enviar()
        self.signatario.sudo().state = "assinado"

        resposta = self.url_open("/gz/sign/%s/documento" % token, headers=NAVEGADOR)
        self.assertEqual(resposta.status_code, 200)

    def test_token_inexistente_devolve_404(self):
        """Não 403: dizer "token inválido" confirmaria que a rota existe."""
        resposta = self.url_open("/gz/sign/naoexiste/documento", headers=NAVEGADOR)
        self.assertEqual(resposta.status_code, 404)

    # ------------------------------------------------------------------
    def _limpar(self):
        self.env["gz.sign.log"].sudo().search([
            ("request_id", "=", self.pedido.id)]).unlink()
        self.pedido.sudo().unlink()

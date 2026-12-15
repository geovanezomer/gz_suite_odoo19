# -*- coding: utf-8 -*-
"""Pacote 0811n (avaliação da suíte de 11/11/2026), grupo A — emissão rápida.

- FIN-6 / UIX-02: o duplo toque em "Receber e emitir nota" não cobra nem emite duas vezes — o
  formulário leva uma chave por envio; a mesma chave devolve o MESMO atendimento.
- ENG-04 / FIN-11: a retentativa automática conta as tentativas, para no teto (5) e começa pelas
  menos tentadas — 50 rejeições permanentes antigas não ocupam a fila para sempre.
- UIX-07: dinheiro em formato pt-BR ("R$ 1.500,00", não "R$ 1500.00").
- UIX-04/05/02: rótulos ligados aos campos, alvos de 44 px e o botão que desliga ao enviar.
"""
import re
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tools.misc import file_open

from .common import GzEmissaoCommon, GzEmissaoHttpCommon

from odoo.addons.gz_emissao_rapida.models.gz_emissao_registro import GzEmissaoRegistro


@tagged("post_install", "-at_install", "gz_emissao_0811n")
class TestChaveDeEnvio(GzEmissaoCommon):

    def test_mesma_chave_devolve_o_mesmo_atendimento(self):
        """FIN-6: cada POST criava registro, fatura, pagamento e nota. O segundo toque com a
        MESMA chave devolve o atendimento do primeiro, sem lançar nada de novo."""
        primeiro = self._atendimento(80.0, dados_extra={"chave": "a1b2c3d4e5f6"})
        faturas = self.env["account.move"].search_count([("move_type", "=", "out_invoice")])
        pagamentos = self.env["account.payment"].search_count([])
        segundo = self._atendimento(80.0, dados_extra={"chave": "a1b2c3d4e5f6"})
        self.assertEqual(segundo, primeiro)
        self.assertEqual(self.env["account.move"].search_count([("move_type", "=", "out_invoice")]),
                         faturas, "nenhuma fatura nova")
        self.assertEqual(self.env["account.payment"].search_count([]), pagamentos,
                         "nenhum recebimento novo")

    def test_chave_de_outro_envio_cria_outro_atendimento(self):
        primeiro = self._atendimento(80.0, dados_extra={"chave": "envio-1"})
        segundo = self._atendimento(80.0, dados_extra={"chave": "envio-2"})
        self.assertNotEqual(segundo, primeiro)
        self.assertNotEqual(self._atendimento(80.0), self._atendimento(80.0),
                            "sem chave (MCP, script): como antes")

    def test_mesma_chave_em_outro_canal_nao_se_mistura(self):
        primeiro = self._atendimento(80.0, dados_extra={"chave": "igual"})
        outro = self._atendimento(80.0, dados_extra={"chave": "igual"}, link=self.outro_link)
        self.assertNotEqual(outro, primeiro)


@tagged("post_install", "-at_install", "gz_emissao_0811n")
class TestRetentativa(GzEmissaoCommon):

    def _pendente(self, tentativas=0):
        registro = self._atendimento(50.0, tipo="recibo")
        # vira uma nota que falhou na emissão, há uma hora
        registro.sudo().write({"tipo": "nota", "situacao": "erro", "mensagem_erro": "CPF inválido",
                               "tentativas": tentativas})
        self.env.cr.execute("UPDATE gz_emissao_registro SET create_date = %s WHERE id = %s",
                            (fields.Datetime.now() - timedelta(hours=1), registro.id))
        registro.invalidate_recordset(["create_date"])
        return registro

    def _rodar(self, limite=50):
        tentados = []

        def falha(registro, move):
            tentados.append(registro.id)
            raise UserError("Rejeitada pela prefeitura: CPF inválido")

        with patch.object(GzEmissaoRegistro, "_emitir_nota", falha), \
                patch.object(self.env.cr, "commit", lambda: None):
            self.env["gz.emissao.registro"].gz_cron_reprocessar_pendentes(limite=limite)
        return tentados

    def test_para_no_teto_de_tentativas(self):
        """ENG-04: o erro permanente era tentado a cada 30 min, para sempre (e cada tentativa
        anexava mais um JSON na fatura). Agora conta e para em 5, dizendo o que fazer."""
        registro = self._pendente()
        for _vez in range(7):
            self._rodar()
        self.assertEqual(registro.tentativas, GzEmissaoRegistro.TETO_TENTATIVAS)
        self.assertEqual(registro.situacao, "erro")
        self.assertIn("Reemitir", registro.mensagem_erro)

    def test_comeca_pelas_menos_tentadas(self):
        """FIN-11: `order="id", limit=50` — as mais antigas, com erro permanente, ocupavam a fila e a
        de hoje não entrava. A de hoje (nenhuma tentativa) passa na frente."""
        antigas = [self._pendente(tentativas=3) for _i in range(3)]
        nova = self._pendente()
        self.assertEqual(self._rodar(limite=1), [nova.id])
        self.assertTrue(all(a.tentativas == 3 for a in antigas))


@tagged("post_install", "-at_install", "gz_emissao_0811n")
class TestDinheiroEmReais(GzEmissaoCommon):

    def test_resumo_das_formas_e_nome_em_reais(self):
        """UIX-07: o recibo de pagamento dividido dizia "Dinheiro R$ 1000.00 + Cartão R$ 500.00"."""
        registro = self._atendimento(1500.0, formas=[{"forma": "dinheiro", "valor": 1000.0},
                                                     {"forma": "cartao", "valor": 500.0}])
        self.assertEqual(registro.formas_resumo, "Dinheiro R$ 1.000,00 + Cartão R$ 500,00")
        self.assertIn("R$ 1.500,00", registro.display_name)


@tagged("post_install", "-at_install", "gz_emissao_0811n")
class TestTelaPublica(GzEmissaoHttpCommon):

    def _formulario(self):
        resposta = self.url_open("/emitir/%s" % self.link.token, timeout=30)
        self.assertEqual(resposta.status_code, 200)
        return resposta.text

    @staticmethod
    def _campo(html, nome):
        achado = re.search(r'<input[^>]*name="%s"[^>]*>' % nome, html)
        return achado and re.search(r'value="([^"]*)"', achado.group(0)).group(1)

    def test_formulario_traz_uma_chave_por_envio(self):
        """FIN-6: cada formulário aberto leva a sua chave (campo oculto)."""
        uma, outra = self._campo(self._formulario(), "chave"), self._campo(self._formulario(), "chave")
        self.assertTrue(uma and outra)
        self.assertNotEqual(uma, outra)

    def test_dois_envios_com_a_mesma_chave_geram_um_atendimento(self):
        """FIN-6 pela rota: o segundo POST (duplo toque, F5 no resultado) devolve o mesmo."""
        html = self._formulario()
        dados = {"csrf_token": self._campo(html, "csrf_token"), "chave": self._campo(html, "chave"),
                 "tipo": "recibo", "nome": "Paciente Duplo Toque", "descricao": "Consulta",
                 "valor": "80,00", "forma": "dinheiro"}
        url = "/emitir/%s/enviar" % self.link.token
        r1 = self.url_open(url, data=dados, timeout=30, allow_redirects=False)
        r2 = self.url_open(url, data=dados, timeout=30, allow_redirects=False)
        self.assertEqual(r1.status_code, 303, r1.text[:300])
        self.assertEqual(r2.headers.get("Location"), r1.headers.get("Location"))
        self.assertEqual(self.env["gz.emissao.registro"].search_count(
            [("link_id", "=", self.link.id), ("descricao", "=", "Consulta")]), 1)

    def test_teto_em_reais(self):
        """UIX-07: "Limite deste canal: R$ 1500.00"."""
        self.company.gz_emissao_valor_maximo = 1500.0
        html = self._formulario()
        self.assertIn("R$ 1.500,00", html)
        self.assertNotIn("1500.00", html)

    def test_dia_em_reais(self):
        """UIX-07: o fechamento do turno ("Total: R$ 2350.50") é conferido contra a gaveta."""
        self._atendimento(2350.5, tipo="recibo")
        resposta = self.url_open("/emitir/%s/dia" % self.link.token, timeout=30)
        self.assertIn("2.350,50", resposta.text)
        self.assertNotIn("2350.50", resposta.text)

    def test_rotulos_ligados_aos_campos(self):
        """UIX-04: tocar no rótulo foca o campo (alvo maior no celular; leitor de tela lê o nome)."""
        html = self._formulario()
        rotulos = re.findall(r"<label\b(?![^>]*class=\"gz-(?:tipo|forma|check)\")[^>]*>", html)
        self.assertTrue(rotulos)
        for rotulo in rotulos:
            alvo = re.search(r'\sfor="([^"]+)"', rotulo)
            self.assertTrue(alvo, rotulo)
            self.assertIn('id="%s"' % alvo.group(1), html)


@tagged("post_install", "-at_install", "gz_emissao_0811n")
class TestGuardasEstaticas(GzEmissaoCommon):

    def test_botao_desliga_e_mostra_emitindo(self):
        """UIX-02: no `submit`, o botão desliga e diz "Emitindo…" — o segundo toque não sai."""
        js = file_open("gz_emissao_rapida/static/src/js/emissao.js").read()
        self.assertIn('addEventListener("submit"', js)
        self.assertIn("Emitindo…", js)

    def test_visual_por_variaveis_e_alvos(self):
        """Visual único (teal/Montserrat por variáveis) e alvos de 44 px (UIX-05)."""
        css = file_open("gz_emissao_rapida/static/src/css/emissao.css").read()
        # UX-7 (pacote B3): o valor do token vem da fonte única do gz_base, que o layout carrega
        tokens = file_open("gz_base/static/src/css/tokens_convsul.css").read()
        self.assertIn("--cv-acao: #1b6f78", tokens)
        self.assertNotIn("--cv-acao:", css, "o token não se repete aqui")
        layout = file_open("gz_emissao_rapida/views/gz_emissao_templates.xml").read()
        self.assertIn('href="/gz_base/static/src/css/tokens_convsul.css"', layout)
        self.assertIn('font-family: "Montserrat"', css)
        self.assertNotIn("#2563eb", css, "o azul antigo virou --cv-acao")
        self.assertIn("min-height: var(--gz-alvo)", css)

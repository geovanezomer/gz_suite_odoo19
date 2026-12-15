# -*- coding: utf-8 -*-
"""O valor como o balcão digita (auditoria de 28/09/2026)."""
from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_emissao_rapida.controllers.emissao_rapida import EmissaoRapida


@tagged("post_install", "-at_install")
class TestValorDigitado(TransactionCase):

    def test_formatos(self):
        ler = EmissaoRapida._valor_do_post
        self.assertEqual(ler("1.500,00"), 1500.0, "ponto de milhar")
        self.assertEqual(ler("150,00"), 150.0)
        self.assertEqual(ler("150.00"), 150.0)
        self.assertEqual(ler("R$ 1.234,56"), 1234.56)
        self.assertEqual(ler(""), 0.0)

    def test_um_ponto_com_tres_casas_e_ambiguo(self):
        """A3 (levantamento de 11/11): "1.500" sem vírgula é R$ 1.500,00 para quem digita
        e era lido R$ 1,50 aqui — enquanto o aviso de teto da tela lia 1500. O formato
        ambíguo é recusado com a pergunta, nunca adivinhado."""
        ler = EmissaoRapida._ler_valor
        valor, erro = ler("1.500")
        self.assertEqual(valor, 0.0)
        self.assertIn("1.500,00", erro)
        self.assertIn("1,50", erro)
        self.assertEqual(EmissaoRapida._valor_do_post("1.500"), 0.0,
                         "nunca 1,50 em silêncio")
        self.assertTrue(ler("12,345")[1], "mais de 2 casas depois da vírgula também")

    def test_tabela_de_casos(self):
        """A mesma tabela vale no JS (`gzEmissaoReais.centavos`, conferido à parte)."""
        ler = EmissaoRapida._ler_valor
        casos = {"1500": 1500.0, "1.500,00": 1500.0, "1,5": 1.5, "1.5": 1.5,
                 "10.50": 10.5, "1.500.000": 1500000.0, "R$ 1.234,56": 1234.56,
                 "150,00": 150.0, "": 0.0}
        for texto, esperado in casos.items():
            with self.subTest(texto=texto):
                self.assertEqual(ler(texto), (esperado, ""))

    def test_js_tem_um_leitor_so(self):
        """O teto e o pagamento dividido liam o valor cada um do seu jeito ("1.500" = 1500
        num e 1,50 no outro). Os dois passam pelo mesmo leitor."""
        from odoo.tools.misc import file_open
        with file_open("gz_emissao_rapida/static/src/js/emissao.js") as arquivo:
            js = arquivo.read()
        self.assertNotIn('.replace(",", ".")', js, "nenhuma conversão fora do leitor")
        self.assertNotIn("function centavos(", js)
        self.assertIn("gzEmissaoReais.centavos(campoValor.value", js)
        self.assertIn("gzEmissaoReais.centavos(total", js)

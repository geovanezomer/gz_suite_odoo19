# -*- coding: utf-8 -*-
"""O recibo como documento.

Existe porque o defeito que originou este arquivo passou despercebido
por meses: o botão "Imprimir recibo" chamava ``window.print()`` sobre a
tela de atendimento, e o CSS de impressão escondia o cabeçalho. Saía uma
folha com cinco linhas soltas no alto — sem logo, sem razão social, sem
CNPJ, sem valor por extenso, sem assinatura.

Nenhum teste falhou, porque nenhum teste olhava o papel. Os daqui olham:
conferem que o documento tem as partes que fazem dele um recibo, que o
vínculo registro→link protege a rota, e que a hora impressa é a hora do
relógio da parede — não a do UTC.

Rodar com:
    odoo -d gzcon --test-enable --test-tags gz_emissao_recibo \\
         -u gz_emissao_rapida --stop-after-init
"""
import pytz

from odoo.tests import HttpCase, TransactionCase, tagged

from odoo.addons.gz_emissao_rapida.models.gz_valor_extenso import (
    valor_por_extenso,
)


@tagged("post_install", "-at_install", "gz_emissao_recibo")
class TestValorPorExtenso(TransactionCase):
    """A parte do recibo que não se adultera com uma canetada."""

    def test_casos_de_referencia(self):
        casos = [
            (1, "um real"),
            (2, "dois reais"),
            (0.01, "um centavo"),
            (0.50, "cinquenta centavos"),
            (100, "cem reais"),
            (101, "cento e um reais"),
            (1000, "mil reais"),
            (1500, "mil e quinhentos reais"),
            (1234.56,
             "mil, duzentos e trinta e quatro reais e "
             "cinquenta e seis centavos"),
            (1000000, "um milhão de reais"),
            (1500000, "um milhão e quinhentos mil reais"),
        ]
        for valor, esperado in casos:
            with self.subTest(valor=valor):
                self.assertEqual(valor_por_extenso(valor), esperado)

    def test_arredondamento_de_centavos(self):
        """0.1 + 0.2 em float dá 0.30000000000000004.

        Truncar em vez de arredondar escreveria "vinte e nove centavos"
        num recibo de trinta — divergência entre o algarismo e o extenso
        no mesmo documento, que é exatamente o que ele existe para
        impedir.
        """
        self.assertEqual(valor_por_extenso(0.1 + 0.2), "trinta centavos")

    def test_entrada_invalida_nao_levanta(self):
        """No QWeb, exceção derruba o documento inteiro.

        Zero entra nesta lista de propósito. Ausência e zero são coisas
        diferentes no código, mas produzem a mesma resposta no papel:
        nenhuma delas rende um extenso honesto. "Recebi a importância de
        R$ 0,00 (zero reais)" parece quitação de nada.
        """
        for entrada in (None, "", "abc", -5, 0, 0.004):
            with self.subTest(entrada=entrada):
                self.assertEqual(valor_por_extenso(entrada), "")


@tagged("post_install", "-at_install", "gz_emissao_recibo")
class TestReciboDocumento(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.company = cls.env.company
        cls.link = cls.env["gz.emissao.link"].create({
            "name": "Balcão do Recibo",
            "company_id": cls.company.id,
        })
        cls.outro_link = cls.env["gz.emissao.link"].create({
            "name": "Outro Balcão",
            "company_id": cls.company.id,
        })
        cls.parceiro = cls.env["res.partner"].create({
            "name": "Tomador de Teste",
            "vat": "034.019.969-59",
        })
        cls.registro = cls.env["gz.emissao.registro"].create({
            "link_id": cls.link.id,
            "company_id": cls.company.id,
            "partner_id": cls.parceiro.id,
            "tipo": "recibo",
            "numero_recibo": "RC/2026/0007",
            "descricao": "Serviços Clínicos",
            "valor": 1234.56,
            "forma_pagamento": "dinheiro",
            "situacao": "recibo",
        })

    # ── Conteúdo ──────────────────────────────────────────────────────

    def test_documento_traz_as_partes_de_um_recibo(self):
        """Sem estas, é uma tabela — não um comprovante."""
        r = self.url_open("/emitir/%s/recibo/%s" % (
            self.link.token, self.registro.id), timeout=30)
        self.assertEqual(r.status_code, 200)
        corpo = r.text

        self.assertIn(self.company.name, corpo)
        self.assertIn("RECIBO", corpo)
        self.assertIn("RC/2026/0007", corpo)
        self.assertIn("1.234,56", corpo)
        self.assertIn("Recebemos de", corpo)
        self.assertIn("Tomador de Teste", corpo)
        self.assertIn("Serviços Clínicos", corpo)
        # O extenso, que é o que dá ao papel a função de prova.
        self.assertIn("mil, duzentos e trinta e quatro reais", corpo)
        # O logo, pela rota pública do próprio Odoo.
        self.assertIn("/logo.png?company=%s" % self.company.id, corpo)

    def test_valor_formatado_no_padrao_brasileiro(self):
        """Milhar com ponto, decimal com vírgula.

        A rota é pública e não tem usuário logado — o idioma que o QWeb
        resolveria é o do sistema, e o widget de moeda sairia no formato
        americano num documento em português.
        """
        dados = self.registro.gz_recibo_dados()
        self.assertEqual(dados["valor_formatado"], "1.234,56")

    def test_hora_impressa_e_a_do_fuso_da_empresa(self):
        """O create_date é UTC.

        Este é o defeito original: o recibo impresso às 14h53 saía com
        17h22 no corpo. Três horas num comprovante de pagamento é a
        diferença entre bater e não bater com o extrato do cartão.
        """
        fuso = pytz.timezone(
            self.company.partner_id.tz or "America/Sao_Paulo")
        esperado = pytz.utc.localize(
            self.registro.create_date).astimezone(fuso).strftime(
                "%d/%m/%Y às %H:%M")
        self.assertEqual(self.registro.data_local, esperado)

        # A comparação com o UTC cru só vale quando o fuso tem
        # deslocamento — num ambiente configurado em UTC os dois textos
        # coincidem legitimamente, e a asserção acusaria erro que não há.
        deslocamento = pytz.utc.localize(
            self.registro.create_date).astimezone(fuso).utcoffset()
        if deslocamento.total_seconds():
            self.assertNotEqual(
                self.registro.data_local,
                self.registro.create_date.strftime("%d/%m/%Y às %H:%M"),
                "data_local repetiu o UTC — a conversão de fuso não ocorreu",
            )

    def test_comprovante_de_nota_nao_se_chama_recibo(self):
        """Operação COM nota fiscal gera comprovante, não recibo.

        Chamar os dois de recibo sugeriria que o papel do balcão
        substitui a NFS-e. Não substitui, e o documento precisa dizer
        isso.
        """
        registro = self.env["gz.emissao.registro"].create({
            "link_id": self.link.id,
            "company_id": self.company.id,
            "partner_id": self.parceiro.id,
            "tipo": "nota",
            "valor": 50.0,
            "forma_pagamento": "pix",
        })
        dados = registro.gz_recibo_dados()
        self.assertEqual(dados["titulo"], "COMPROVANTE DE PAGAMENTO")
        self.assertFalse(dados["eh_recibo"])

    # ── Portão ────────────────────────────────────────────────────────

    def test_recibo_de_outro_link_devolve_404(self):
        """O recibo traz nome e CPF do cliente.

        Sem a conferência de vínculo, trocar o número na URL entregaria
        o dado pessoal do atendimento de outro operador.
        """
        alheio = self.env["gz.emissao.registro"].create({
            "link_id": self.outro_link.id,
            "company_id": self.company.id,
            "partner_id": self.parceiro.id,
            "tipo": "recibo",
            "valor": 10.0,
            "forma_pagamento": "dinheiro",
        })
        for caminho in ("/emitir/%s/recibo/%s",
                        "/emitir/%s/recibo/%s/pdf"):
            with self.subTest(caminho=caminho):
                r = self.url_open(
                    caminho % (self.link.token, alheio.id), timeout=30)
                self.assertEqual(r.status_code, 404)

    def test_token_invalido_devolve_404(self):
        r = self.url_open("/emitir/token-inexistente/recibo/%s"
                          % self.registro.id, timeout=30)
        self.assertEqual(r.status_code, 404)

    def test_registro_inexistente_devolve_404(self):
        r = self.url_open("/emitir/%s/recibo/999999999" % self.link.token,
                          timeout=30)
        self.assertEqual(r.status_code, 404)

    # ── PDF ───────────────────────────────────────────────────────────

    def test_pdf_sai_como_pdf_ou_cai_para_a_pagina(self):
        """O balcão não pode parar por falta de wkhtmltopdf.

        Se o binário existe, vem PDF. Se não existe, a rota redireciona
        para a versão em página em vez de estourar 500 com o cliente
        esperando de pé. Os dois desfechos são aceitáveis; erro, não.
        """
        r = self.url_open("/emitir/%s/recibo/%s/pdf" % (
            self.link.token, self.registro.id), timeout=60)
        self.assertEqual(r.status_code, 200)
        tipo = r.headers.get("Content-Type", "")
        self.assertTrue(
            tipo.startswith("application/pdf") or tipo.startswith("text/html"),
            "resposta inesperada do recibo em PDF: %s" % tipo)

    def test_relatorio_esta_registrado(self):
        relatorio = self.env.ref(
            "gz_emissao_rapida.action_report_recibo", raise_if_not_found=False)
        self.assertTrue(relatorio, "relatório do recibo não registrado")
        self.assertEqual(relatorio.model, "gz.emissao.registro")

    def test_botao_do_balcao_aponta_para_o_documento(self):
        """A tela não pode voltar a imprimir a si mesma."""
        r = self.url_open("/emitir/%s?r=%s" % (
            self.link.token, self.registro.id), timeout=30)
        self.assertEqual(r.status_code, 200)
        self.assertIn("/recibo/%s?imprimir=1" % self.registro.id, r.text)
        self.assertNotIn("window.print()", r.text)

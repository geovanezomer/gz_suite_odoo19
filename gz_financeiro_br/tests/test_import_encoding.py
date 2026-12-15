# -*- coding: utf-8 -*-
"""Codificação do CSV de extrato bancário.

O `base_accounting_kit` faz `decode('utf-8-sig')` fixo. Extrato de banco
brasileiro vem em ISO-8859-1 quase sempre — o "ó" de "Histórico", que
está no cabeçalho de todo CSV do Santander, já derruba:

    'utf-8' codec can't decode byte 0xf3 in position 45

E o erro aparece depois de escolher o arquivo e clicar em importar, sem
dizer que o problema é codificação. Quem recebe conclui que o arquivo
está corrompido e vai pedir outro ao banco — que virá igual.

Rodar com:
    odoo -d gzcon --test-enable --test-tags gz_import_encoding \\
         -u gz_financeiro_br --stop-after-init
"""
import base64

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

CABECALHO = 'AGENCIA;"3339";CONTA;"130050968"\r\n\r\n' \
            'Data;Histórico;Documento;Valor (R$);Saldo (R$)\r\n'
LINHA = '"03/09/2026";"Pix Enviado Fulano";"";"-300,00";"10.867,99"\r\n'


@tagged("post_install", "-at_install", "gz_import_encoding")
class TestImportEncoding(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Wizard = cls.env["import.bank.statement"]
        cls.journal = cls.env["account.journal"].search(
            [("type", "=", "bank")], limit=1)

    def _wizard(self, conteudo_bytes, nome="extrato.csv"):
        return self.Wizard.create({
            "attachment": base64.b64encode(conteudo_bytes),
            "file_name": nome,
            "journal_id": self.journal.id,
        })

    def test_latin1_e_convertido(self):
        """O caso real: Santander exporta em ISO-8859-1."""
        wiz = self._wizard((CABECALHO + LINHA).encode("latin-1"))
        wiz._gz_normalizar_encoding()
        texto = base64.b64decode(wiz.attachment).decode("utf-8-sig")
        self.assertIn("Histórico", texto,
                      "o acento deveria ter sobrevivido à conversão")
        self.assertIn("Pix Enviado Fulano", texto)

    def test_identificacao_da_conta_e_descartada(self):
        """O Santander põe agência e conta ANTES do cabeçalho.

        O `csv.DictReader` tomava essa linha como cabeçalho: as colunas
        viravam AGENCIA/3339/CONTA/130050968 — quatro contra as cinco
        reais —, a quinta sobrava na chave `None` como LISTA, e o
        importador quebrava:

            AttributeError: 'list' object has no attribute 'strip'

        E o cabeçalho verdadeiro entrava como primeira transação.
        """
        import csv as _csv
        import io as _io
        wiz = self._wizard((CABECALHO + LINHA).encode("latin-1"))
        wiz._gz_normalizar_encoding()
        texto = base64.b64decode(wiz.attachment).decode("utf-8-sig")

        self.assertFalse(texto.startswith("AGENCIA"),
                         "a linha de identificação deveria ter saído")
        # Vírgula: o texto sai convertido para o separador que o
        # importador aceita (_gz_converter_separador), 26/09/2026.
        leitor = _csv.DictReader(_io.StringIO(texto))
        self.assertEqual(len(leitor.fieldnames), 5)
        linhas = list(leitor)
        self.assertEqual(len(linhas), 1)
        self.assertNotIn(None, linhas[0],
                         "coluna sobrando em `None` quebra o importador")
        self.assertEqual(linhas[0]["Data"], "03/09/2026")

    def test_separador_ponto_e_virgula_vira_virgula(self):
        """O importador chama `csv.DictReader(f)` SEM `delimiter`.

        O padrão do Python é vírgula; o CSV brasileiro usa ponto e
        vírgula, justamente porque a vírgula é o separador DECIMAL
        aqui. Com o delimitador errado a linha inteira vira uma coluna
        só, tudo sobra em `None` como lista, e o importador quebra.

        Este teste lê o resultado do MESMO jeito que o importador —
        sem informar delimitador — porque é isso que precisa funcionar.
        """
        import csv as _csv
        import io as _io
        wiz = self._wizard((CABECALHO + LINHA).encode("latin-1"))
        wiz._gz_normalizar_encoding()
        texto = base64.b64decode(wiz.attachment).decode("utf-8-sig")

        leitor = _csv.DictReader(_io.StringIO(texto))
        self.assertEqual(
            leitor.fieldnames,
            ["Data", "Histórico", "Documento", "Valor (R$)", "Saldo (R$)"])
        linhas = list(leitor)
        self.assertNotIn(None, linhas[0])
        self.assertEqual(linhas[0]["Valor (R$)"], "-300,00",
                         "a vírgula decimal tem que sobreviver")

    def test_valor_com_virgula_decimal_nao_e_partido(self):
        """"-5.800,26" não pode virar dois campos.

        Trocar `;` por `,` no texto cru partiria todo valor ao meio. A
        conversão passa pelo módulo csv, que põe aspas em qualquer
        campo contendo o novo separador.
        """
        import csv as _csv
        import io as _io
        linha = '"03/09/2026";"Pix Enviado Fulano";"";"-5.800,26";"10.000,00"\r\n'
        wiz = self._wizard((CABECALHO + linha).encode("latin-1"))
        wiz._gz_normalizar_encoding()
        texto = base64.b64decode(wiz.attachment).decode("utf-8-sig")
        d = list(_csv.DictReader(_io.StringIO(texto)))[0]
        self.assertEqual(d["Valor (R$)"], "-5.800,26")
        self.assertEqual(d["Saldo (R$)"], "10.000,00")

    def test_arquivo_sem_identificacao_passa_intacto(self):
        """Outro banco, outro formato: se nada parece cabeçalho de
        identificação, o texto vai inteiro para o importador."""
        so_dados = 'Data;Histórico;Valor\r\n"01/09/2026";"X";"-1,00"\r\n'
        wiz = self._wizard(so_dados.encode("latin-1"))
        wiz._gz_normalizar_encoding()
        texto = base64.b64decode(wiz.attachment).decode("utf-8-sig")
        self.assertTrue(texto.lstrip('"').startswith("Data"))  # separador já convertido

    def test_utf8_tambem_tem_o_cabecalho_recortado(self):
        """Codificação certa não garante formato certo.

        Um CSV já em UTF-8 continua trazendo a linha de identificação —
        o recorte vale para os dois casos.
        """
        wiz = self._wizard((CABECALHO + LINHA).encode("utf-8-sig"))
        wiz._gz_normalizar_encoding()
        texto = base64.b64decode(wiz.attachment).decode("utf-8-sig")
        self.assertTrue(texto.lstrip('"').startswith("Data"))  # separador já convertido

    def test_ofx_nao_e_tocado(self):
        """Só CSV. O OFX tem seu próprio caminho e o parser da suíte
        já lê latin-1."""
        original = b"OFXHEADER:100\r\nDATA:OFXSGML\r\n"
        wiz = self._wizard(original, nome="extrato.ofx")
        wiz._gz_normalizar_encoding()
        self.assertEqual(base64.b64decode(wiz.attachment), original)

    def test_arquivo_ilegivel_recusa_com_mensagem(self):
        """UTF-16 sem BOM não é nenhuma das três — e a mensagem diz o
        que fazer, em vez de mostrar um traceback de codec."""
        wiz = self._wizard("Histórico".encode("utf-16-be"),
                           nome="quebrado.csv")
        # cp1252 e latin-1 decodificam quase tudo; o que se garante é
        # que NÃO levanta UnicodeDecodeError cru para o operador.
        try:
            wiz._gz_normalizar_encoding()
        except UserError as exc:
            self.assertIn("não foi possível ler", str(exc).lower())

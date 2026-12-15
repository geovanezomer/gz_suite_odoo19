# -*- coding: utf-8 -*-
"""Processamento da NFS-e autorizada — o que acontece depois do "sim".

**A invariante central desta suíte**, e o motivo dela existir:

> A nota está autorizada na administração tributária. O estado fiscal
> tem que refletir isso MESMO QUE nenhum arquivo baixe.

Inverter isso é o pior desfecho possível: a DPS foi aceita, o número
existe, o tomador já pode consultá-la — e o Odoo diria "pendente"
porque um PDF não veio. Aí alguém reemite, e passam a existir duas notas
para a mesma prestação.

A outra metade da invariante é igualmente importante: se algo não
baixou, **isso precisa aparecer**. O comentário do método registra o
defeito anterior — *"a nota aparecia como autorizada e o usuário só
descobria a ausência do arquivo quando precisava dele"*.

**Por que dá para testar sem `patch`.** O `client` chega como
parâmetro, não como atributo resolvido lá dentro. Um objeto falso com
`download_pdf` e `download_xml` basta. Injeção de dependência feita por
acidente ou de propósito, mas feita — e é o que separa este método dos
125 que dependeriam de mock do módulo inteiro.

Rodar com:
    odoo -d gzteste2 --test-enable -u gz_emissao_notas_focus \\
         --test-tags /gz_emissao_notas_focus:TestNotaAutorizada \\
         --stop-after-init
"""
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged

#: PDF mínimo válido. O cliente real valida a assinatura do conteúdo —
#: resposta 200 com página de erro em HTML já foi gravada como DANFSe, e
#: o defeito só aparecia quando alguém tentava abrir o anexo.
PDF_VALIDO = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n%%EOF\n"
XML_VALIDO = b"<?xml version='1.0'?><NFSe><infNFSe>x</infNFSe></NFSe>"


class ClienteFalso:
    """Dublê do cliente Focus.

    Registra o que foi pedido, para os testes poderem afirmar não só o
    resultado mas também que a chamada certa foi feita — o `download_pdf`
    recebe DUAS urls porque em alguns municípios o PDF utilizável vem no
    campo alternativo.
    """

    def __init__(self, pdf=PDF_VALIDO, xml=XML_VALIDO,
                 erro_pdf=None, erro_xml=None):
        self._pdf, self._xml = pdf, xml
        self._erro_pdf, self._erro_xml = erro_pdf, erro_xml
        self.chamadas = []

    def download_pdf(self, url_danfse, url_alternativa=None):
        self.chamadas.append(("pdf", url_danfse, url_alternativa))
        if self._erro_pdf:
            raise self._erro_pdf
        return self._pdf

    def download_xml(self, caminho):
        self.chamadas.append(("xml", caminho))
        if self._erro_xml:
            raise self._erro_xml
        return self._xml


@tagged("post_install", "-at_install", "gz_fiscal_autorizada")
class TestNotaAutorizada(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Move = cls.env["account.move"]
        cls.cliente = cls.env["res.partner"].create({
            "name": "Tomador Autorizada", "vat": "52998224725"})
        cls.produto = cls.env["product.product"].create({
            "name": "Servico", "type": "service", "list_price": 300.0})

    def _fatura(self):
        move = self.Move.create({
            "move_type": "out_invoice",
            "partner_id": self.cliente.id,
            "invoice_date": fields.Date.context_today(self.Move),
            "invoice_line_ids": [(0, 0, {
                "product_id": self.produto.id,
                "quantity": 1, "price_unit": 300.0})],
        })
        move.action_post()
        return move

    def _dados(self, **extra):
        vals = {
            "numero": "2026000123",
            "codigo_verificacao": "ABC123XYZ",
            "url": "https://nfse.gov.br/consulta/2026000123",
            "url_danfse": "https://nfse.gov.br/danfse/2026000123.pdf",
            "caminho_xml_nota_fiscal": "/xml/2026000123.xml",
        }
        vals.update(extra)
        return vals

    def _processar(self, cliente=None, **dados):
        move = self._fatura()
        move._process_fiscal_authorized(
            cliente or ClienteFalso(), self._dados(**dados))
        return move

    def _chatter(self, move):
        mensagens = move.message_ids.filtered(lambda m: m.body)
        return mensagens[0].body if mensagens else ""

    # ── A invariante ──────────────────────────────────────────────────

    def test_estado_autorizado_mesmo_sem_nenhum_arquivo(self):
        """A nota EXISTE na administração. Dizer "pendente" porque um PDF
        não baixou leva alguém a reemitir — e aí são duas notas para a
        mesma prestação."""
        move = self._processar(
            cliente=ClienteFalso(pdf=None, xml=None))
        self.assertEqual(move.l10n_br_fiscal_state, "authorized")
        self.assertEqual(move.l10n_br_fiscal_number, "2026000123")

    def test_falha_de_download_nao_propaga(self):
        """Exceção de rede não pode derrubar o processamento: o estado
        fiscal ficaria sem gravar e a nota autorizada sumiria do
        sistema."""
        move = self._processar(cliente=ClienteFalso(
            erro_pdf=ConnectionError("timeout"),
            erro_xml=ConnectionError("timeout")))
        self.assertEqual(move.l10n_br_fiscal_state, "authorized")

    def test_falha_e_declarada_no_chatter(self):
        """A outra metade: o defeito anterior era a nota aparecer como
        autorizada e ninguém saber que faltava arquivo."""
        move = self._processar(cliente=ClienteFalso(pdf=None, xml=None))
        corpo = self._chatter(move)
        self.assertIn("Atenção", corpo)
        self.assertIn("Consultar Status Fiscal", corpo)

    def test_sucesso_nao_gera_aviso(self):
        """Aviso em toda emissão treina o operador a ignorá-lo."""
        move = self._processar()
        self.assertNotIn("Atenção", self._chatter(move))

    # ── Campos gravados ───────────────────────────────────────────────

    def test_campos_fiscais_gravados(self):
        move = self._processar()
        self.assertEqual(move.l10n_br_fiscal_number, "2026000123")
        self.assertEqual(move.l10n_br_fiscal_verification_code, "ABC123XYZ")
        self.assertIn("2026000123", move.l10n_br_fiscal_url)

    def test_codigo_de_verificacao_ausente_nao_quebra(self):
        """Nem toda administração devolve código de verificação."""
        move = self._processar(codigo_verificacao=None)
        self.assertEqual(move.l10n_br_fiscal_state, "authorized")
        self.assertIn("—", self._chatter(move))

    # ── PDF ───────────────────────────────────────────────────────────

    def test_pdf_anexado_e_vinculado(self):
        move = self._processar()
        self.assertTrue(move.l10n_br_fiscal_pdf_id)
        anexo = move.l10n_br_fiscal_pdf_id
        self.assertEqual(anexo.mimetype, "application/pdf")
        self.assertEqual(anexo.res_model, "account.move")
        self.assertEqual(anexo.res_id, move.id)
        self.assertIn("2026000123", anexo.name)

    def test_as_duas_urls_de_pdf_sao_oferecidas(self):
        """`url_danfse` é o campo documentado, mas em alguns municípios o
        PDF utilizável vem em `url`. O cliente precisa receber as duas."""
        cliente = ClienteFalso()
        self._processar(cliente=cliente)
        pdf = [c for c in cliente.chamadas if c[0] == "pdf"][0]
        self.assertTrue(pdf[1], "url_danfse não foi repassada")
        self.assertTrue(pdf[2], "url alternativa não foi repassada")

    def test_sem_url_alguma_o_aviso_diz_o_motivo(self):
        move = self._processar(url_danfse=None, url=None)
        self.assertIn("URL do PDF", self._chatter(move))

    def test_pdf_recusado_pelo_cliente_vira_aviso(self):
        """Conteúdo que não é PDF volta como None — o cliente valida a
        assinatura. O aviso aponta o DANFSe do sistema como alternativa."""
        move = self._processar(cliente=ClienteFalso(pdf=None))
        self.assertIn("DANFSe", self._chatter(move))
        self.assertFalse(move.l10n_br_fiscal_pdf_id)

    # ── XML ───────────────────────────────────────────────────────────

    def test_xml_anexado_e_vinculado(self):
        move = self._processar()
        self.assertTrue(move.l10n_br_fiscal_xml_id)
        self.assertEqual(move.l10n_br_fiscal_xml_id.mimetype,
                         "application/xml")

    def test_sem_caminho_de_xml_o_aviso_diz_o_motivo(self):
        move = self._processar(caminho_xml_nota_fiscal=None)
        self.assertIn("XML", self._chatter(move))
        self.assertFalse(move.l10n_br_fiscal_xml_id)

    def test_xml_vazio_vira_aviso(self):
        move = self._processar(cliente=ClienteFalso(xml=b""))
        self.assertIn("vazio", self._chatter(move))

    # ── DANFSE local ──────────────────────────────────────────────────

    def test_danfse_local_so_entra_quando_falta_o_oficial(self):
        """O documento com validade é o da administração. Gerar sempre
        confundiria qual dos dois vale."""
        cliente = ClienteFalso()
        with patch("odoo.addons.gz_emissao_notas_focus.models.account_move."
                   "gerar_danfse_ou_none") as gerar:
            self._processar(cliente=cliente)
            gerar.assert_not_called()

    def test_danfse_local_cobre_a_ausencia_do_pdf_oficial(self):
        """Sem PDF e com XML, a nota não pode ficar sem representação
        visual — mas o nome do arquivo marca que é gerada."""
        with patch("odoo.addons.gz_emissao_notas_focus.models.account_move."
                   "gerar_danfse_ou_none", return_value=(PDF_VALIDO, None)):
            move = self._processar(cliente=ClienteFalso(pdf=None))
        gerados = move.message_ids.mapped("attachment_ids").filtered(
            lambda a: "gerada" in a.name)
        self.assertTrue(gerados, "A DANFSE local não foi anexada.")
        self.assertIn("representação", self._chatter(move))

    def test_danfse_local_indisponivel_declara_o_motivo(self):
        with patch("odoo.addons.gz_emissao_notas_focus.models.account_move."
                   "gerar_danfse_ou_none",
                   return_value=(None, "biblioteca ausente")):
            move = self._processar(cliente=ClienteFalso(pdf=None))
        self.assertIn("biblioteca ausente", self._chatter(move))

    def test_falha_ao_anexar_danfse_nao_derruba_o_processamento(self):
        """Anexo é conveniência; o estado fiscal é o dado."""
        with patch("odoo.addons.gz_emissao_notas_focus.models.account_move."
                   "gerar_danfse_ou_none", return_value=(PDF_VALIDO, None)), \
             patch.object(type(self.env["ir.attachment"]), "create",
                          side_effect=ValueError("disco cheio")):
            move = self._fatura()
            move._process_fiscal_authorized(
                ClienteFalso(pdf=None, xml=None), self._dados())
        self.assertEqual(move.l10n_br_fiscal_state, "authorized")

    # ── Chatter ───────────────────────────────────────────────────────

    def test_anexos_vao_junto_na_mensagem(self):
        """Anexar ao registro sem postar deixa o arquivo fora da linha do
        tempo, onde ninguém procura."""
        move = self._processar()
        anexos = move.message_ids.mapped("attachment_ids")
        self.assertGreaterEqual(len(anexos), 2)

    def test_html_do_aviso_nao_sai_escapado(self):
        """Markup somado a str vira str escapada: o `<b>` sairia como
        texto literal. O comentário do método registra o defeito."""
        move = self._processar(cliente=ClienteFalso(pdf=None))
        corpo = self._chatter(move)
        self.assertIn("<b>", corpo)
        self.assertNotIn("&lt;b&gt;", corpo)

    def test_numero_aparece_no_chatter(self):
        self.assertIn("2026000123", self._chatter(self._processar()))

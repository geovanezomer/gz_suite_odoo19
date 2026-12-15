# -*- coding: utf-8 -*-
"""A nota é MESMO desta empresa?

Numa base com cinco CNPJs, lançar a nota da Içara na Forquilhinha
entra no balancete errado, aproveita crédito indevido numa e deixa de
aproveitar na outra — e só aparece na conferência do contador, com o
pagamento já feito.

Havia uma verificação que AVISAVA (`_gz_papel_incerto`) e deixava
seguir. Aviso que não bloqueia é aviso que se ignora na décima nota do
dia.
"""
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_destinatario")
class TestDestinatarioCnpj(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Nota = cls.env["gz.nfe.recebida"]
        cls.company = cls.env.company

    def _nota(self, destinatario_cnpj, company=None):
        return self.Nota.create({
            "chave": "3526" + "0" * 40,
            "company_id": (company or self.company).id,
            "emitente_cnpj": "80727977000144",
            "emitente_nome": "Fornecedor Teste",
            "destinatario_cnpj": destinatario_cnpj,
            "valor_total": 265.0,
            "tipo_documento": "nfse",
        })

    def test_cnpj_igual_passa(self):
        if not self.company.vat:
            self.skipTest("empresa sem CNPJ")
        nota = self._nota(self.company.vat)
        nota._gz_conferir_destinatario()  # não levanta

    def test_cnpj_com_mascara_tambem_passa(self):
        """A Focus devolve com e sem máscara, conforme o endpoint."""
        if not self.company.vat:
            self.skipTest("empresa sem CNPJ")
        digitos = "".join(c for c in self.company.vat if c.isdigit())
        if len(digitos) != 14:
            self.skipTest("CNPJ fora do formato")
        mascarado = "%s.%s.%s/%s-%s" % (
            digitos[:2], digitos[2:5], digitos[5:8],
            digitos[8:12], digitos[12:])
        nota = self._nota(mascarado)
        nota._gz_conferir_destinatario()

    def test_cnpj_de_outra_empresa_bloqueia(self):
        """**A trava que impede o erro caro.**"""
        outra = self.env["res.company"].sudo().search([
            ("id", "!=", self.company.id), ("vat", "!=", False)], limit=1)
        if not outra or not self.company.vat:
            self.skipTest("precisa de duas empresas com CNPJ")
        nota = self._nota(outra.vat)
        with self.assertRaises(UserError) as ctx:
            nota._gz_conferir_destinatario()
        # A mensagem precisa DIZER de quem é, senão o operador procura.
        self.assertIn(outra.name, str(ctx.exception))

    def test_cnpj_desconhecido_bloqueia(self):
        if not self.company.vat:
            self.skipTest("empresa sem CNPJ")
        nota = self._nota("11222333000181")
        with self.assertRaises(UserError):
            nota._gz_conferir_destinatario()

    def test_sem_cnpj_na_nota_nao_bloqueia(self):
        """Falta de dado NOSSO não pode impedir o lançamento.

        O XML de alguns municípios omite o CNPJ do tomador. Bloquear
        aí seria punir o operador por uma lacuna da origem.
        """
        nota = self._nota("")
        nota._gz_conferir_destinatario()

    def test_lancar_chama_a_conferencia(self):
        """A trava precisa estar no CAMINHO, não só disponível."""
        outra = self.env["res.company"].sudo().search([
            ("id", "!=", self.company.id), ("vat", "!=", False)], limit=1)
        if not outra or not self.company.vat:
            self.skipTest("precisa de duas empresas com CNPJ")
        nota = self._nota(outra.vat)
        with self.assertRaises(UserError) as ctx:
            nota.action_lancar()
        self.assertIn("não pertence à empresa", str(ctx.exception))


@tagged("post_install", "-at_install", "gz_titularidade")
class TestTitularidadeUnificada(TransactionCase):
    """A regra vive num lugar só — wizard e nota chamam o mesmo mixin.

    Antes havia duas implementações: a do wizard conferia o LADO da
    operação, a da nota só o destinatário. Duas cópias da mesma regra
    divergem na manutenção — alguém corrige uma e o buraco reabre na
    outra.
    """

    def setUp(self):
        super().setUp()
        self.mixin = self.env["gz.titularidade.mixin"]
        self.company = self.env.company

    def test_nota_emitida_pela_empresa_nao_entra_como_pagar(self):
        """**O caso que a versão parcial não pegava.**

        Nota emitida PELA empresa sendo lançada como conta a pagar: sem
        esta checagem o código inverteria a contraparte em silêncio e
        criaria lançamento com o parceiro trocado.
        """
        if not self.company.vat:
            self.skipTest("empresa sem CNPJ")
        with self.assertRaises(UserError) as ctx:
            self.mixin._gz_validar_titularidade(
                empresa=self.company,
                doc_emit=self.company.vat,     # a empresa EMITIU
                doc_dest="11222333000181",
                entrada=True,                   # mas é conta a pagar
            )
        self.assertIn("EMITIDA", str(ctx.exception))

    def test_nota_contra_a_empresa_nao_entra_como_venda(self):
        if not self.company.vat:
            self.skipTest("empresa sem CNPJ")
        with self.assertRaises(UserError) as ctx:
            self.mixin._gz_validar_titularidade(
                empresa=self.company,
                doc_emit="11222333000181",
                doc_dest=self.company.vat,      # a empresa RECEBEU
                entrada=False,                  # mas é fatura de venda
            )
        self.assertIn("CONTRA", str(ctx.exception))

    def test_entrada_correta_passa(self):
        if not self.company.vat:
            self.skipTest("empresa sem CNPJ")
        avisos = self.mixin._gz_validar_titularidade(
            empresa=self.company,
            doc_emit="11222333000181",
            doc_dest=self.company.vat,
            entrada=True,
        )
        self.assertEqual(avisos, [])

    def test_sem_documento_algum_avisa_e_nao_bloqueia(self):
        """Alguns municípios omitem o CNPJ do tomador na NFS-e."""
        avisos = self.mixin._gz_validar_titularidade(
            empresa=self.company, doc_emit="", doc_dest="", entrada=True)
        self.assertTrue(avisos, "deveria avisar")

    def test_mascara_nao_causa_falso_bloqueio(self):
        """A Focus devolve com e sem máscara, conforme o endpoint."""
        if not self.company.vat:
            self.skipTest("empresa sem CNPJ")
        d = "".join(c for c in self.company.vat if c.isdigit())
        if len(d) != 14:
            self.skipTest("CNPJ fora do formato")
        mascarado = "%s.%s.%s/%s-%s" % (
            d[:2], d[2:5], d[5:8], d[8:12], d[12:])
        avisos = self.mixin._gz_validar_titularidade(
            empresa=self.company, doc_emit="11222333000181",
            doc_dest=mascarado, entrada=True)
        self.assertEqual(avisos, [])

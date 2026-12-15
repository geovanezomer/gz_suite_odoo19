# -*- coding: utf-8 -*-
"""A esteira: fornecedor cadastrado e fatura em rascunho.

Duas regras que precisam ficar fixas:

  * a DATA DE CORTE é absoluta — nota anterior não vira fatura, nem
    que tudo o mais esteja certo. É o que protege quem assume o
    financeiro de herdar período que não é seu;
  * enriquecer NÃO sobrescreve — quem digitou à mão pode ter tido
    motivo, e a divergência vai para o chatter em vez de ser resolvida
    pelo sistema.

Rodar com:
    odoo -d gzcon --test-enable --test-tags gz_esteira \\
         -u gz_mcp --stop-after-init
"""
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_esteira")
class TestEsteira(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.Nota = cls.env["gz.nfe.recebida"]

    def _nota(self, numero, cnpj="16912866000109", data="2026-09-01",
              nome="FORNECEDOR TESTE LTDA"):
        chave = ("42" + "2609" + cnpj + "55" + "001" + numero.zfill(9)
                 + "1" + "00000001" + "0")
        return self.Nota.sudo().create({
            "chave": chave, "numero": numero,
            "emitente_cnpj": cnpj, "emitente_nome": nome,
            "data_emissao": data, "valor_total": 100.0,
            "company_id": self.company.id, "tipo_documento": "nfe",
        })

    # ── A data de corte ───────────────────────────────────────────────

    def test_ligar_sem_data_e_recusado(self):
        """Ligado sem data lançaria a base inteira — inclusive períodos
        que outra pessoa já fechou."""
        if "gz_nfe_lancar_auto" not in self.company._fields:
            self.skipTest("gz_emissao_notas_focus não instalado")
        with self.assertRaises(ValidationError):
            self.company.sudo().write({
                "gz_nfe_lancar_auto": True,
                "gz_nfe_lancar_auto_desde": False,
            })

    def test_empresa_desligada_nao_lanca_nada(self):
        """O cron é inócuo até alguém ligar o interruptor."""
        if "gz_nfe_lancar_auto" not in self.company._fields:
            self.skipTest("gz_emissao_notas_focus não instalado")
        self.company.sudo().gz_nfe_lancar_auto = False
        nota = self._nota("777001")
        self.Nota._cron_lancar_rascunho()
        nota.invalidate_recordset()
        self.assertFalse(nota.move_id)

    # ── Cadastro de fornecedor ────────────────────────────────────────

    def test_parceiro_criado_com_dados_do_xml(self):
        """Nota de emitente novo: cria com o que o XML traz."""
        Partner = self.env["res.partner"].sudo()
        doc = "11222333000181"
        existente = self.Nota._gz_achar_parceiro(Partner, doc)
        if existente:
            existente.unlink()
        nota = self._nota("777002", cnpj=doc, nome="NOVO FORNECEDOR SA")
        p = self.Nota._gz_criar_do_xml(Partner, nota, doc)
        self.assertEqual(p.name, "NOVO FORNECEDOR SA")
        self.assertTrue(p.is_company, "14 dígitos é empresa")
        self.assertEqual(p.supplier_rank, 1)
        self.assertFalse(p.company_id,
                         "fornecedor é compartilhado pelas cinco empresas")

    def test_cpf_de_11_digitos_nao_e_empresa(self):
        Partner = self.env["res.partner"].sudo()
        nota = self._nota("777003", cnpj="12345678909",
                          nome="PRESTADOR PESSOA FISICA")
        p = self.Nota._gz_criar_do_xml(Partner, nota, "12345678909")
        self.assertFalse(p.is_company)

    def test_reconsulta_respeita_a_janela(self):
        """A consulta ao CNPJ tem limite de requisições. Cadastro
        completo não muda de mês para mês."""
        Partner = self.env["res.partner"].sudo()
        p = Partner.create({"name": "Teste Janela", "vat": "11222333000181"})
        campo = "gz_cnpj_consultado_em"
        if campo not in p._fields:
            self.skipTest("gz_addons não instalado")
        self.assertTrue(self.Nota._gz_precisa_consultar(p, 180),
                        "nunca consultado deve consultar")
        p[campo] = "2026-09-01"
        self.assertFalse(self.Nota._gz_precisa_consultar(p, 180),
                         "consultado hoje não deve reconsultar")

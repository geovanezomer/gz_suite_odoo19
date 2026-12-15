# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Cadastro de pessoa física: abas enxutas e documento coerente.

O defeito que originou estes testes não era de comportamento errado —
era de comportamento AUSENTE. A ocultação de abas apontava para nomes
de página inexistentes, o xpath não casava, e nada acontecia. Sem erro,
sem log, sem teste que reclamasse.

Por isso test_nomes_configurados_existem é o mais importante daqui: ele
falha se algum nome da configuração deixar de existir no formulário,
que é a única forma de a regressão voltar sem aviso.
"""
import re
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged

from ..models.res_partner_form import (PAGINAS_OCULTAS_SEMPRE,
                                       PAGINAS_SO_EMPRESA)


@tagged("post_install", "-at_install", "gz_cadastro_pf")
class TestCadastroPF(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Partner = cls.env["res.partner"]
        cls.cpf = cls.env.ref("l10n_br.cpf", raise_if_not_found=False)
        cls.cnpj = cls.env.ref("l10n_br.cnpj", raise_if_not_found=False)

    def _paginas(self):
        """Mapa {nome: expressão invisible} do formulário renderizado."""
        from lxml import etree
        arch = etree.fromstring(self.Partner.get_view(view_type="form")["arch"])
        return {p.get("name"): (p.get("invisible") or "")
                for p in arch.xpath("//page") if p.get("name")}

    # ── Abas ──────────────────────────────────────────────────────────

    # Páginas que dependem de módulo OPCIONAL. Numa base sem eles a
    # ausência é esperada, não configuração obsoleta — o teste passaria
    # a reprovar um ambiente correto, que é ruído.
    PAGINAS_OPCIONAIS = {
        "geo_location": "base_geolocalize",
        "customer_statement_page": "base_accounting_kit",
        "supplier_statement": "base_accounting_kit",
    }

    def test_nomes_configurados_existem(self):
        """Rede contra a falha silenciosa que originou este arquivo.

        Se um módulo renomear uma página, este teste aponta o nome
        obsoleto antes de a aba reaparecer na tela sem ninguém notar.

        Páginas de módulo opcional só são cobradas quando o módulo está
        instalado: numa base sem base_geolocalize, 'geo_location' não
        existir é o comportamento certo.
        """
        presentes = set(self._paginas())
        configuradas = set(PAGINAS_OCULTAS_SEMPRE) | set(PAGINAS_SO_EMPRESA)
        instalados = set(self.env["ir.module.module"].search([
            ("state", "=", "installed")]).mapped("name"))
        ausentes = {
            p for p in configuradas - presentes
            if self.PAGINAS_OPCIONAIS.get(p, "base") in instalados
        }
        self.assertFalse(
            ausentes,
            "Páginas configuradas que não existem no formulário: %s. "
            "Atualize res_partner_form.py." % ", ".join(sorted(ausentes)))

    def test_abas_de_empresa_condicionadas(self):
        paginas = self._paginas()
        for nome in PAGINAS_SO_EMPRESA:
            self.assertIn("is_company", paginas.get(nome, ""),
                          f"'{nome}' deveria depender de is_company")

    def test_atribuicao_de_parceiro_sempre_oculta(self):
        """geo_location sai para PF e para PJ — não é 'só empresa'."""
        if "geo_location" not in self._paginas():
            self.skipTest("base_geolocalize não instalado")
        invisible = self._paginas().get("geo_location", "")
        self.assertIn("True", invisible)
        self.assertNotIn("is_company", invisible)

    def test_invisible_original_preservado(self):
        """A página accounting já nasce com invisible próprio; a nossa
        condição soma, não substitui."""
        invisible = self._paginas().get("accounting", "")
        self.assertIn("parent_id", invisible,
                      "a condição nativa da aba Faturamento foi apagada")

    # ── Tipo de identificação ─────────────────────────────────────────

    def test_individuo_recebe_cpf(self):
        if not self.cpf:
            self.skipTest("l10n_br não instalado")
        p = self.Partner.new({"name": "Fulano", "company_type": "person"})
        p._gz_onchange_company_type_identificacao()
        self.assertEqual(p.l10n_latam_identification_type_id, self.cpf)

    def test_empresa_recebe_cnpj(self):
        if not self.cnpj:
            self.skipTest("l10n_br não instalado")
        p = self.Partner.new({"name": "Acme", "company_type": "company"})
        p._gz_onchange_company_type_identificacao()
        self.assertEqual(p.l10n_latam_identification_type_id, self.cnpj)

    def test_create_sem_formulario(self):
        """Importação e API não passam por onchange."""
        if not self.cpf:
            self.skipTest("l10n_br não instalado")
        p = self.Partner.create({"name": "Beltrano", "company_type": "person"})
        self.assertEqual(p.l10n_latam_identification_type_id, self.cpf)

    def test_tipo_fora_do_par_e_respeitado(self):
        """Passaporte não vira CPF só porque o contato é indivíduo."""
        outro = self.env["l10n_latam.identification.type"].search(
            [("id", "not in", list(self.Partner._gz_tipos_substituiveis()))],
            limit=1)
        if not outro:
            self.skipTest("sem outro tipo de identificação na base")
        p = self.Partner.new({
            "name": "Estrangeiro", "company_type": "person",
            "l10n_latam_identification_type_id": outro.id})
        p._gz_onchange_company_type_identificacao()
        self.assertEqual(p.l10n_latam_identification_type_id, outro)

    def test_tipo_generico_e_substituido(self):
        """O bug que a suíte pegou: o campo nasce com o tipo genérico do
        l10n_latam_base, e a guarda antiga o tratava como escolha do
        usuário — deixando o contato Indivíduo sem CPF, em silêncio."""
        generico = self.env.ref("l10n_latam_base.it_vat",
                                raise_if_not_found=False)
        if not (generico and self.cpf):
            self.skipTest("l10n_latam_base/l10n_br não instalados")
        p = self.Partner.new({
            "name": "Genérico", "company_type": "person",
            "l10n_latam_identification_type_id": generico.id})
        p._gz_onchange_company_type_identificacao()
        self.assertEqual(p.l10n_latam_identification_type_id, self.cpf)

    def test_documento_corrige_o_tipo(self):
        """14 dígitos num contato 'indivíduo' ainda assim é CNPJ."""
        if not (self.cpf and self.cnpj):
            self.skipTest("l10n_br não instalado")
        p = self.Partner.new({"name": "X", "company_type": "person"})
        p._gz_onchange_company_type_identificacao()
        p.vat = "11444777000161"
        p._gz_onchange_vat_identificacao()
        self.assertEqual(p.l10n_latam_identification_type_id, self.cnpj)
        # e o rádio NÃO é alterado — decisão explícita
        self.assertEqual(p.company_type, "person")

    # ── Validação e CEP ───────────────────────────────────────────────

    def test_cpf_invalido_avisa_sem_bloquear(self):
        p = self.Partner.new({
            "name": "Y", "company_type": "person", "vat": "111.111.111-11"})
        aviso = p._gz_onchange_vat_aviso_cpf()
        self.assertTrue(aviso and "warning" in aviso)
        # e continua salvável
        self.Partner.create({"name": "Y", "vat": "11111111111",
                             "company_type": "person"})

    def test_cpf_valido_nao_avisa(self):
        p = self.Partner.new({
            "name": "Z", "company_type": "person", "vat": "529.982.247-25"})
        self.assertFalse(p._gz_onchange_vat_aviso_cpf())

    def test_cep_invalido_devolve_vazio(self):
        """CEP malformado não vira consulta nem chute."""
        self.assertEqual(self.Partner._gz_lookup_cep_estrito("123"), {})
        self.assertEqual(self.Partner._gz_lookup_cep_estrito(""), {})
        self.assertEqual(self.Partner._gz_lookup_cep_estrito("abcdefgh"), {})

    def test_cep_valido_devolve_a_cidade_certa(self):
        """A diferença para o _gz_lookup_cep do checkout é a ausência de
        fallback: o resultado tem de ser a cidade DA FAIXA, nunca a
        cidade-padrão do módulo de eventos.

        A primeira versão deste teste usava '99999-999' supondo que não
        existisse — e existe. A suíte pegou a suposição errada; o
        contrato de verdade é este: o que sai é o que a tabela afirma.
        """
        faixa = self.env["l10n_br.zip.range"].sudo().search(
            [("city_id", "!=", False)], limit=1)
        if not faixa:
            self.skipTest("l10n_br.zip.range vazia")
        vals = self.Partner._gz_lookup_cep_estrito(faixa.start)
        self.assertEqual(vals.get("city_id"), faixa.city_id.id)
        self.assertEqual(vals.get("state_id"), faixa.city_id.state_id.id)

    def test_cep_fora_de_qualquer_faixa_devolve_vazio(self):
        """Sem correspondência, dicionário vazio — nada de inventar."""
        Faixa = self.env["l10n_br.zip.range"].sudo()
        with patch.object(type(Faixa), "search",
                          lambda self, *a, **k: Faixa.browse()):
            self.assertEqual(
                self.Partner._gz_lookup_cep_estrito("12345-678"), {})

    def test_cep_nao_sobrescreve_cidade_preenchida(self):
        faixa = self.env["l10n_br.zip.range"].sudo().search(
            [("city_id", "!=", False)], limit=1)
        if not faixa:
            self.skipTest("l10n_br.zip.range vazia")
        outra = self.env["res.city"].search(
            [("id", "!=", faixa.city_id.id)], limit=1)
        if not outra:
            self.skipTest("apenas uma cidade na base")
        p = self.Partner.new({"name": "W", "city_id": outra.id})
        p.zip = re.sub(r"\D", "", faixa.start)[:8]
        p._gz_onchange_zip_endereco()
        self.assertEqual(p.city_id, outra)

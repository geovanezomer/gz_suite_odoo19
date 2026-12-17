# -*- coding: utf-8 -*-
"""IBS e CBS no payload da NFS-e.

**O que decide o valor é a classificação, não a alíquota.** As alíquotas
de teste de 2026 são 0,1% e 0,9%, mas cada `cClassTrib` carrega uma
redução vinda do dispositivo da LC 214/2025:

* `000001` — tributação integral → 0,1000% e 0,9000%
* `200029` — serviços de saúde humana → **60% de redução** → 0,0400% e
  0,3600%

Usar `000001` numa clínica informa imposto **2,5 vezes maior** que o
devido. E o erro não gera rejeição: a nota é autorizada com o número
errado, e quem descobre é o cliente ao tentar se creditar.

É por isso que a maior parte destes testes é sobre a cascata de
classificação, não sobre aritmética.

Os nomes dos campos vieram da documentação da Focus, não de suposição —
`ibs_cbs_classificacao_tributaria`, `cbs_aliquota`, `ibs_uf_valor` e os
demais estão no payload de exemplo publicado por eles.
"""
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_ibs_cbs")
class TestIbsCbs(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Move = cls.env["account.move"]
        cls.Classe = cls.env["gz.classificacao.tributaria"]
        cls.company = cls.env.company
        cls.company.write({
            "vat": "11222333000181",
            "l10n_br_city_ibge_code": "4211900",
            "l10n_br_tax_regime": "simples",
            "gz_enviar_ibs_cbs": True,
        })
        cls.integral = cls.Classe.search([("codigo", "=", "000001")], limit=1)
        cls.saude = cls.Classe.search([("codigo", "=", "200029")], limit=1)
        cls.produto = cls.env["product.product"].create({
            "name": "Consulta", "type": "service", "list_price": 1000.0})
        # Cidade com IBGE é OBRIGATÓRIA no cadastro do tomador — o
        # `_gz_ibge_do_parceiro` recusa a emissão sem ela, e está certo:
        # o código do município é campo obrigatório da DPS nacional.
        #
        # A primeira versão destes testes criava o parceiro sem cidade e
        # sete casos morriam no payload. Não era bug do módulo: era o
        # módulo fazendo exatamente o que deve.
        cls.cidade = cls._cidade_com_ibge()
        cls.cliente = cls.env["res.partner"].create({
            "name": "Paciente PJ", "vat": "11444777000161",
            "city_id": cls.cidade.id if cls.cidade else False,
            "city": cls.cidade.name if cls.cidade else "Morro da Fumaça",
            "state_id": cls.cidade.state_id.id if cls.cidade else False,
        })

    @classmethod
    def _cidade_com_ibge(cls):
        """Primeira cidade da base que tenha código IBGE."""
        City = cls.env.get("res.city")
        if City is None:
            return None
        return City.search([("ibge_code", "!=", False)], limit=1)

    def _fatura(self, **extra):
        vals = {
            "move_type": "out_invoice",
            "partner_id": self.cliente.id,
            "invoice_date": fields.Date.context_today(self.Move),
            "l10n_br_service_code": "0101",
            "invoice_line_ids": [(0, 0, {
                "product_id": self.produto.id,
                "quantity": 1, "price_unit": 1000.0})],
        }
        vals.update(extra)
        return self.Move.create(vals)

    # ── A tabela ──────────────────────────────────────────────────────

    def test_tabela_foi_carregada(self):
        self.assertGreater(self.Classe.search_count([]), 100)

    def test_saude_humana_tem_reducao_de_sessenta(self):
        """A classificação da clínica. Se isto mudar, o imposto muda."""
        if not self.saude:
            self.skipTest("Tabela sem o código 200029.")
        self.assertAlmostEqual(self.saude.reducao, 60.0, places=2)

    def test_integral_nao_tem_reducao(self):
        self.assertAlmostEqual(self.integral.reducao, 0.0, places=2)

    # ── Aritmética ────────────────────────────────────────────────────

    def test_aliquotas_de_2026_sem_reducao(self):
        ibs_uf, ibs_mun, cbs = self.integral.gz_aliquotas("2026-06-15")
        self.assertAlmostEqual(ibs_uf, 0.1, places=4)
        self.assertAlmostEqual(ibs_mun, 0.0, places=4)
        self.assertAlmostEqual(cbs, 0.9, places=4)

    def test_reducao_de_sessenta_baixa_as_duas(self):
        if not self.saude:
            self.skipTest("Tabela sem o código 200029.")
        ibs_uf, _mun, cbs = self.saude.gz_aliquotas("2026-06-15")
        self.assertAlmostEqual(ibs_uf, 0.04, places=4)
        self.assertAlmostEqual(cbs, 0.36, places=4)

    def test_calculo_sobre_mil_reais(self):
        """Números conferíveis à mão: 1.000 × 0,9% = 9,00."""
        r = self.integral.gz_calcular(1000.0, data="2026-06-15")
        self.assertEqual(r["cbs_valor"], "9.00")
        self.assertEqual(r["ibs_uf_valor"], "1.00")
        self.assertEqual(r["ibs_cbs_base_calculo"], 1000.0)

    def test_calculo_com_reducao_de_saude(self):
        """1.000 × 0,36% = 3,60. Contra 9,00 da integral — a diferença
        de 2,5 vezes que justifica a cascata de classificação."""
        if not self.saude:
            self.skipTest("Tabela sem o código 200029.")
        r = self.saude.gz_calcular(1000.0, data="2026-06-15")
        self.assertEqual(r["cbs_valor"], "3.60")
        self.assertEqual(r["ibs_uf_valor"], "0.40")

    def test_ibs_municipal_e_zero_em_2026(self):
        """Em 2026 a alíquota de teste é integralmente estadual. Os dois
        campos existem desde já porque em 2027 ela se reparte."""
        r = self.integral.gz_calcular(1000.0, data="2026-06-15")
        self.assertEqual(r["ibs_mun_valor"], "0.00")
        self.assertEqual(r["ibs_valor_total"], r["ibs_uf_valor"])

    # ── Vigência: as alíquotas não estão no código ────────────────────

    def test_aliquota_vem_da_tabela_nao_do_codigo(self):
        """A primeira versão tinha `ALIQUOTA_IBS_2026 = 0.1` no topo do
        arquivo. A reforma brasileira muda a cada rodada de
        regulamentação, e alterar alíquota não pode exigir deploy."""
        Vig = self.env["gz.aliquota.ibscbs"]
        vigencia = Vig.gz_vigente("2026-06-15")
        self.assertTrue(vigencia, "Vigência de 2026 não foi carregada.")
        self.assertAlmostEqual(vigencia.cbs, 0.9, places=4)

    def test_alterar_a_vigencia_muda_o_calculo(self):
        """Sem tocar em código. É o ponto da tabela."""
        Vig = self.env["gz.aliquota.ibscbs"]
        vigencia = Vig.gz_vigente("2026-06-15")
        original = vigencia.cbs
        vigencia.cbs = 1.5
        r = self.integral.gz_calcular(1000.0, data="2026-06-15")
        self.assertEqual(r["cbs_valor"], "15.00")
        vigencia.cbs = original

    def test_alicota_e_do_periodo_da_nota_nao_de_hoje(self):
        """Nota de competência antiga usa a alíquota daquela época.

        Constante no código usaria sempre a atual, e o erro só apareceria
        quando alguém conferisse uma nota velha.
        """
        Vig = self.env["gz.aliquota.ibscbs"]
        Vig.create({
            "nome": "Teste vigência anterior",
            "data_inicio": "2025-01-01", "data_fim": "2025-12-31",
            "ibs_uf": 5.0, "ibs_mun": 0.0, "cbs": 10.0,
        })
        antiga = self.integral.gz_calcular(1000.0, data="2025-06-15")
        atual = self.integral.gz_calcular(1000.0, data="2026-06-15")
        self.assertEqual(antiga["cbs_valor"], "100.00")
        self.assertEqual(atual["cbs_valor"], "9.00")

    def test_sem_vigencia_devolve_vazio_em_vez_de_zero(self):
        """Zero seria lido como 'imposto zero'. Vazio é 'não sei'."""
        r = self.integral.gz_calcular(1000.0, data="2019-06-15")
        self.assertEqual(r, {})

    def test_vigencia_de_2027_vem_desativada(self):
        """A CBS de 2027 ainda não foi fixada em lei. Emitir com zero
        informaria imposto que não corresponde à realidade."""
        Vig = self.env["gz.aliquota.ibscbs"].with_context(active_test=False)
        v2027 = Vig.search([("data_inicio", "=", "2027-01-01")], limit=1)
        if not v2027:
            self.skipTest("Vigência de 2027 não carregada.")
        self.assertFalse(v2027.active)
        self.assertAlmostEqual(v2027.ibs_uf, 0.05, places=4)
        self.assertAlmostEqual(v2027.ibs_mun, 0.05, places=4)

    def test_periodo_invertido_e_recusado(self):
        with self.assertRaises(UserError):
            self.env["gz.aliquota.ibscbs"].create({
                "nome": "Invertida",
                "data_inicio": "2026-12-31", "data_fim": "2026-01-01",
                "cbs": 0.9})

    def test_payload_usa_a_competencia_da_nota(self):
        self._exige_cidade()
        self.company.gz_classificacao_tributaria_id = self.integral.id
        self.env["gz.aliquota.ibscbs"].create({
            "nome": "Teste 2025", "data_inicio": "2025-01-01",
            "data_fim": "2025-12-31", "ibs_uf": 2.0, "cbs": 8.0})
        fatura = self._fatura(invoice_date="2025-06-15")
        # RT27 E3: o valor não vai no payload (a Sefin calcula); a previsão usa a competência.
        self.assertNotIn("cbs_valor", fatura._prepare_nfse_payload())
        self.assertEqual(fatura._gz_ibs_cbs_previsto()["cbs_valor"], "80.00")

    # ── Contrato com a Focus ──────────────────────────────────────────

    #: Nomes do payload de exemplo publicado pela Focus. Congelar o
    #: conjunto protege contra alguém renomear na refatoração.
    CAMPOS_FOCUS = {
        "ibs_cbs_situacao_tributaria", "ibs_cbs_classificacao_tributaria",
        "ibs_cbs_base_calculo", "cbs_aliquota", "cbs_valor",
        "ibs_uf_aliquota", "ibs_uf_valor", "ibs_mun_aliquota",
        "ibs_mun_valor", "ibs_valor_total",
    }

    def test_payload_traz_os_dez_campos(self):
        faltam = self.CAMPOS_FOCUS - set(self.integral.gz_calcular(100.0, data="2026-06-15"))
        self.assertFalse(faltam, "Campo(s) ausente(s): %s" % sorted(faltam))

    def _exige_cidade(self):
        if not self.cidade:
            self.skipTest(
                "Base sem res.city com código IBGE — o payload não pode "
                "ser montado, e não é defeito do módulo.")

    def test_bloco_entra_no_payload_da_nota(self):
        self._exige_cidade()
        self.company.gz_classificacao_tributaria_id = self.integral.id
        fatura = self._fatura()
        payload = fatura._prepare_nfse_payload()
        self.assertEqual(
            payload["ibs_cbs_classificacao_tributaria"], "000001")
        self.assertEqual(payload["ibs_cbs_situacao_tributaria"], "000")
        # RT27 E3 (FOCUS-2): só CST e cClassTrib vão; o valor é previsão.
        self.assertNotIn("cbs_valor", payload)
        self.assertEqual(fatura._gz_ibs_cbs_previsto()["cbs_valor"], "9.00")

    # ── A cascata ─────────────────────────────────────────────────────

    def test_classificacao_da_nota_vence_a_da_empresa(self):
        """Fatura → perfil → empresa. Do específico ao geral."""
        self._exige_cidade()
        if not self.saude:
            self.skipTest("Tabela sem o código 200029.")
        self.company.gz_classificacao_tributaria_id = self.integral.id
        fatura = self._fatura(
            gz_classificacao_tributaria_id=self.saude.id)
        payload = fatura._prepare_nfse_payload()
        self.assertEqual(
            payload["ibs_cbs_classificacao_tributaria"], "200029")
        self.assertEqual(fatura._gz_ibs_cbs_previsto()["cbs_valor"], "3.60")

    def test_sem_classificacao_nao_derruba_a_emissao(self):
        """A nota é válida sem IBS/CBS até 2027 no Simples. Travar o
        faturamento por cadastro faltando faria o operador desligar a
        funcionalidade inteira."""
        self._exige_cidade()
        self.company.gz_classificacao_tributaria_id = False
        payload = self._fatura()._prepare_nfse_payload()
        self.assertNotIn("ibs_cbs_classificacao_tributaria", payload)
        self.assertIn("valor_servico", payload)

    def test_empresa_pode_desligar_o_envio(self):
        """Facultativo no Simples até 01/01/2027 — e a prefeitura pode
        estar rejeitando as notas com os campos novos."""
        self._exige_cidade()
        self.company.gz_classificacao_tributaria_id = self.integral.id
        self.company.gz_enviar_ibs_cbs = False
        payload = self._fatura()._prepare_nfse_payload()
        self.assertNotIn("cbs_valor", payload)

    def test_padrao_sem_configuracao_recusa_explicando(self):
        """Escolher por conta seria pior que recusar: cada código tem
        redução própria."""
        self.company.gz_classificacao_tributaria_id = False
        with self.assertRaises(UserError) as ctx:
            self.Classe.gz_padrao(self.company)
        self.assertIn("200029", str(ctx.exception))

    # ── Base de cálculo ───────────────────────────────────────────────

    def test_base_ignora_linhas_de_secao(self):
        self._exige_cidade()
        self.company.gz_classificacao_tributaria_id = self.integral.id
        fatura = self._fatura()
        fatura.write({"invoice_line_ids": [(0, 0, {
            "display_type": "line_section", "name": "Seção"})]})
        self.assertIn("ibs_cbs_classificacao_tributaria", fatura._prepare_nfse_payload())
        self.assertEqual(fatura._gz_ibs_cbs_previsto()["ibs_cbs_base_calculo"], 1000.0)

    def test_base_zero_nao_quebra(self):
        self._exige_cidade()
        self.company.gz_classificacao_tributaria_id = self.integral.id
        fatura = self._fatura()
        fatura.invoice_line_ids[0].price_unit = 0.0
        self.assertIn("ibs_cbs_classificacao_tributaria", fatura._prepare_nfse_payload())
        self.assertEqual(fatura._gz_ibs_cbs_previsto()["cbs_valor"], "0.00")

# -*- coding: utf-8 -*-
"""Payload da NFS-e nacional (DPS) — o conteúdo do que é transmitido.

**Por que esta suíte existe.** A máquina de estados fiscal já estava
coberta (``test_integridade_fiscal``) e a validação de conteúdo do
provedor também (``test_focus_client``). O que não tinha nada era o
``_prepare_nfse_payload``: 193 linhas, 21 ramos condicionais, montando
as 27 chaves que vão para a Receita.

Cada ramo é uma nota rejeitada pela administração ou — pior — aceita e
errada. E os comentários do próprio método registram três defeitos que
chegaram à emissão real:

* o município do tomador caindo para o do prestador, que *"só não
  aparece quando prestador e tomador são da mesma cidade"*;
* ``tipo_retencao_iss`` tratado como opcional quando é obrigatório
  sempre;
* ``regime_apuracao`` faltando para optante ME/EPP.

Os três teriam sido pegos aqui, e nenhum deles precisa de rede: o
método é função pura — recordset entra, dict sai. Sem mock, sem
provedor simulado.

**Estes testes fixam o comportamento atual**, deliberadamente, para dar
rede à quebra do método em blocos menores que vem em seguida. Se algum
falhar depois de um refactor, é regressão, não expectativa desatualizada.

Rodar com:
    odoo -d gzteste2 --test-enable -u gz_emissao_notas_focus \\
         --test-tags /gz_emissao_notas_focus:TestPayloadNfse --stop-after-init
"""
from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_fiscal_payload")
class TestPayloadNfse(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Estes testes são do REGIME e do payload; a obrigatoriedade do
        # IBS/CBS (02/10/2026) tem os testes dela. Data adiada SÓ aqui, para
        # a FOR passada a Presumido/Real não ser barrada por falta de IBS/CBS.
        cls.env["ir.config_parameter"].sudo().set_param(
            "gz_fiscal.ibs_cbs_desde_regime_normal", "2099-01-01")
        cls.Move = cls.env["account.move"]
        cls.company = cls.env.company
        cls.sc = cls.env.ref("base.state_br_sc", raise_if_not_found=False)
        cls.sp = cls.env.ref("base.state_br_sp", raise_if_not_found=False)

        # As cidades são REAPROVEITADAS da base quando já existem, e os
        # códigos IBGE saem delas — nunca de constante no teste.
        #
        # A primeira versão fixava "4211900" para o prestador e criava a
        # cidade com esse código. Mas a base já tinha o município real
        # carregado pelo l10n_br com outro código, e a resolução por
        # nome achava o de verdade: `4211207 != 4211900`. O teste estava
        # afirmando um número mágico em vez da relação que interessa —
        # que o payload use o IBGE da cidade DO TOMADOR.
        cls.cidade_prestador = cls._cidade("Morro da Fumaca", cls.sc)
        cls.cidade_outra = cls._cidade("Sao Paulo", cls.sp)

        cls.company.write({
            "vat": "11222333000181",
            "l10n_br_city_ibge_code": cls.cidade_prestador.ibge_code or "4211900",
            "l10n_br_tax_regime": "simples",
            "l10n_br_regime_apuracao_sn": "1",
            "l10n_br_inscricao_municipal": "123456",
            "l10n_br_fiscal_send_inscricao_municipal": False,
        })

        cls.produto = cls.env["product.product"].create({
            "name": "Consultoria", "type": "service", "list_price": 500.0})

    #: Códigos usados só quando a base não tem o município carregado.
    #: Numa base com l10n_br instalado, o registro real prevalece.
    _IBGE_FALLBACK = {"Morro da Fumaca": "4211900", "Sao Paulo": "3550308"}

    @classmethod
    def _cidade(cls, nome, estado):
        """Município real da base, ou criado se não houver.

        Busca por nome normalizado + UF, a mesma via que
        `_gz_ibge_do_parceiro` usa — assim o teste enxerga o mesmo
        registro que o código sob teste vai encontrar.
        """
        if not estado:
            return cls.env["res.city"]
        City = cls.env["res.city"]
        alvo = City._gz_normalizar(nome)
        for cidade in City.search([("state_id", "=", estado.id)]):
            if cidade.ibge_code and City._gz_normalizar(cidade.name) == alvo:
                return cidade
        return City.create({
            "name": nome,
            "ibge_code": cls._IBGE_FALLBACK[nome],
            "state_id": estado.id,
            "country_id": estado.country_id.id,
        })

    def _tomador(self, **extra):
        vals = {
            "name": "Tomador PJ Teste",
            "vat": "11444777000161",
            "street": "Rua das Flores",
            "zip": "88700000",
            "city": "Morro da Fumaca",
            "state_id": self.sc.id if self.sc else False,
            "city_id": self.cidade_prestador.id or False,
        }
        vals.update(extra)
        return self.env["res.partner"].create(vals)

    def _fatura(self, partner=None, **extra):
        vals = {
            "move_type": "out_invoice",
            "partner_id": (partner or self._tomador()).id,
            "invoice_date": fields.Date.context_today(self.Move),
            "l10n_br_service_code": "0101",
            "invoice_line_ids": [(0, 0, {
                "product_id": self.produto.id,
                "quantity": 1, "price_unit": 500.0})],
        }
        vals.update(extra)
        return self.Move.create(vals)

    def _payload(self, **kw):
        return self._fatura(**kw)._prepare_nfse_payload()

    # ── Contrato: as chaves obrigatórias do schema nacional ───────────

    #: Sem qualquer uma destas a administração recusa a DPS. Congelar a
    #: lista protege contra alguém quebrar o método em blocos e deixar
    #: um campo para trás em silêncio — o modo de falha mais provável
    #: num refactor.
    CHAVES_OBRIGATORIAS = {
        "data_emissao", "data_competencia",
        "codigo_municipio_emissora", "cnpj_prestador",
        "codigo_opcao_simples_nacional",
        "razao_social_tomador", "codigo_municipio_tomador",
        "codigo_municipio_prestacao", "codigo_tributacao_nacional_iss",
        "descricao_servico", "valor_servico", "tributacao_iss",
        "tipo_retencao_iss",
        "percentual_total_tributos_federais",
        "percentual_total_tributos_estaduais",
        "percentual_total_tributos_municipais",
    }

    def test_payload_traz_todas_as_chaves_obrigatorias(self):
        faltando = self.CHAVES_OBRIGATORIAS - set(self._payload())
        self.assertFalse(
            faltando,
            "Chave(s) obrigatória(s) do schema nacional ausente(s): %s"
            % sorted(faltando))

    def test_prestador_vem_da_empresa(self):
        payload = self._payload()
        esperado = int(self.company.l10n_br_city_ibge_code)
        self.assertEqual(payload["cnpj_prestador"], "11222333000181")
        self.assertEqual(payload["codigo_municipio_emissora"], esperado)
        self.assertEqual(payload["codigo_municipio_prestacao"], esperado)

    def test_documentos_vao_sem_pontuacao(self):
        tomador = self._tomador(vat="11.444.777/0001-61")
        payload = self._payload(partner=tomador)
        self.assertEqual(payload["cnpj_tomador"], "11444777000161")

    # ── Município do tomador: o defeito que chegou à produção ─────────

    def test_municipio_do_tomador_e_do_tomador(self):
        """A regressão mais cara do módulo.

        O fallback para o município do prestador enviava o CEP do
        cliente com o IBGE da cidade da empresa. A administração recusa
        com "o CEP não pertence ao município do endereço do tomador" —
        corretamente. E o erro só aparecia quando o cliente era de fora,
        então funcionava em todo teste local.
        """
        de_fora = self._tomador(
            name="Tomador de Sao Paulo",
            city="Sao Paulo",
            state_id=self.sp.id if self.sp else False,
            city_id=self.cidade_outra.id or False,
            zip="01310100")
        payload = self._payload(partner=de_fora)
        self.assertEqual(payload["codigo_municipio_tomador"],
                         int(self.cidade_outra.ibge_code))
        self.assertNotEqual(
            payload["codigo_municipio_tomador"],
            payload["codigo_municipio_emissora"],
            "Caiu de volta no município do prestador.")

    def test_sem_como_resolver_o_ibge_levanta_em_vez_de_chutar(self):
        """Chutar o município produz rejeição que não aponta a causa."""
        sem_cidade = self._tomador(
            city=False, city_id=False, zip=False, state_id=False)
        with self.assertRaises(UserError) as ctx:
            self._payload(partner=sem_cidade)
        self.assertIn("IBGE", str(ctx.exception))

    def test_ibge_resolvido_por_nome_quando_falta_vinculo(self):
        """Cadastro importado costuma ter cidade em texto, sem vínculo."""
        if not self.sc:
            self.skipTest("Base sem estados brasileiros carregados.")
        por_nome = self._tomador(
            city_id=False, city=self.cidade_prestador.name.upper(),
            state_id=self.sc.id)
        payload = self._payload(partner=por_nome)
        self.assertEqual(payload["codigo_municipio_tomador"],
                         int(self.cidade_prestador.ibge_code))

    def test_ibge_resolvido_pela_faixa_de_cep(self):
        """BUG-07 (avaliação de 11/11/2026): a faixa de CEP do l10n_br tem os campos `start`/`end`
        (Odoo 19); o código lia `start_zip`/`end_zip`, que não existem, e a busca pelo CEP nunca
        achava. Vermelho contra 7bd4b8a."""
        if "l10n_br_zip_range_ids" not in self.env["res.city"]._fields:
            self.skipTest("l10n_br sem faixa de CEP.")
        Faixa = self.env["l10n_br.zip.range"]
        # a base pode já trazer as faixas do l10n_br (início é único): usa uma que exista, ou cria
        faixa = Faixa.search([("city_id.ibge_code", "!=", False)], limit=1) or Faixa.create({
            "city_id": self.cidade_outra.id, "start": "01310-000", "end": "01310-999"})
        cep = faixa.start
        pelo_cep = self._tomador(city=False, city_id=False, state_id=False, zip=cep)
        payload = self._payload(partner=pelo_cep)
        self.assertEqual(payload["codigo_municipio_tomador"], int(faixa.city_id.ibge_code))

    # ── Regime tributário ─────────────────────────────────────────────

    def test_mei_manda_codigo_2(self):
        self.company.l10n_br_tax_regime = "mei"
        self.assertEqual(
            self._payload()["codigo_opcao_simples_nacional"], "2")

    def test_simples_manda_codigo_3(self):
        self.company.l10n_br_tax_regime = "simples"
        self.assertEqual(
            self._payload()["codigo_opcao_simples_nacional"], "3")

    def test_presumido_e_real_mandam_codigo_1(self):
        for regime in ("presumido", "real"):
            self.company.l10n_br_tax_regime = regime
            self.assertEqual(
                self._payload()["codigo_opcao_simples_nacional"], "1",
                "Regime %s deveria mandar 1 (não optante)." % regime)

    def test_optante_me_epp_exige_regime_de_apuracao(self):
        """A administração recusa com "É obrigatório o preenchimento do
        campo de regime de apuração dos tributos do SN" se faltar."""
        self.company.write({
            "l10n_br_tax_regime": "simples",
            "l10n_br_regime_apuracao_sn": "2"})
        payload = self._payload()
        self.assertEqual(payload["regime_tributario_simples_nacional"], "2")

    def test_nao_optante_nao_manda_regime_de_apuracao(self):
        self.company.l10n_br_tax_regime = "presumido"
        self.assertNotIn(
            "regime_tributario_simples_nacional", self._payload())

    # ── Regime especial de tributação ─────────────────────────────────

    def test_apuracao_pelo_simples_forca_regime_especial_zero(self):
        """Regra explícita da administração: optante do SN que apura
        pelo próprio SN DEVE mandar "Nenhum". Qualquer outro é recusado."""
        self.company.write({
            "l10n_br_tax_regime": "simples",
            "l10n_br_regime_apuracao_sn": "1",
            "l10n_br_regime_especial": "3"})
        self.assertEqual(self._payload()["regime_especial_tributacao"], "0")

    def test_fora_do_simples_envia_o_regime_cadastrado(self):
        self.company.write({
            "l10n_br_tax_regime": "presumido",
            "l10n_br_regime_especial": "3"})
        self.assertEqual(self._payload()["regime_especial_tributacao"], "3")

    def test_sem_regime_cadastrado_vai_zero(self):
        """regEspTrib é OBRIGATÓRIO na DPS nacional (02/10/2026): omiti-lo
        fora do Simples rendeu o 422 da GPR. Sem regime especial: 0 — Nenhum.
        (A regra antiga — omitir — vinha do padrão municipal.)"""
        self.company.write({
            "l10n_br_tax_regime": "presumido",
            "l10n_br_regime_especial": False})
        self.assertEqual(self._payload()["regime_especial_tributacao"], "0")

    # ── Retenção de ISS ───────────────────────────────────────────────

    def test_retencao_e_sempre_enviada_mesmo_sem_reter(self):
        """``TpRetIssqn`` é obrigatório no schema — não é campo que só
        aparece quando há retenção. Omitir rejeita a DPS."""
        payload = self._payload(l10n_br_iss_retained=False)
        self.assertEqual(payload["tipo_retencao_iss"], 1)

    def test_iss_retido_manda_2(self):
        payload = self._payload(l10n_br_iss_retained=True)
        self.assertEqual(payload["tipo_retencao_iss"], 2)

    # ── Tomador PF x PJ ───────────────────────────────────────────────

    def test_pessoa_fisica_manda_cpf(self):
        pf = self._tomador(name="Tomador PF", vat="52998224725")
        payload = self._payload(partner=pf)
        self.assertEqual(payload["cpf_tomador"], "52998224725")
        self.assertNotIn("cnpj_tomador", payload)

    def test_pessoa_juridica_manda_cnpj(self):
        payload = self._payload()
        self.assertIn("cnpj_tomador", payload)
        self.assertNotIn("cpf_tomador", payload)

    # ── Endereço: as cascatas de fallback ─────────────────────────────

    def test_sem_numero_no_cadastro_usa_street2(self):
        com_street2 = self._tomador(street2="Sala 12")
        self.assertEqual(self._payload(partner=com_street2)["numero_tomador"],
                         "Sala 12")

    def test_sem_numero_e_sem_street2_manda_sn(self):
        sem_nada = self._tomador(street2=False)
        self.assertEqual(self._payload(partner=sem_nada)["numero_tomador"],
                         "S/N")

    def test_bairro_cai_para_cidade_e_depois_para_centro(self):
        com_cidade = self._tomador()
        self.assertTrue(self._payload(partner=com_cidade)["bairro_tomador"])
        sem_cidade_texto = self._tomador(city=False)
        # Sem city_id resolvido o IBGE falharia; aqui o vínculo existe.
        self.assertEqual(
            self._payload(partner=sem_cidade_texto)["bairro_tomador"],
            "Centro")

    def test_complemento_nao_duplica_o_numero(self):
        """Quando street2 virou o número, mandá-lo também como
        complemento repetiria a mesma informação em dois campos."""
        com_street2 = self._tomador(street2="Sala 12")
        payload = self._payload(partner=com_street2)
        self.assertEqual(payload["numero_tomador"], "Sala 12")
        self.assertNotIn("complemento_tomador", payload)

    def test_cep_vai_sem_pontuacao(self):
        com_cep = self._tomador(zip="88.700-000")
        self.assertEqual(self._payload(partner=com_cep)["cep_tomador"],
                         "88700000")

    # ── Inscrição municipal ───────────────────────────────────────────

    def test_inscricao_municipal_omitida_por_padrao(self):
        """Alguns municípios rejeitam se enviada e não cadastrada no CNC."""
        self.company.l10n_br_fiscal_send_inscricao_municipal = False
        self.assertNotIn("inscricao_municipal_prestador", self._payload())

    def test_inscricao_municipal_enviada_quando_configurada(self):
        self.company.l10n_br_fiscal_send_inscricao_municipal = True
        self.assertEqual(
            self._payload()["inscricao_municipal_prestador"], "123456")

    # ── Valor e discriminação ─────────────────────────────────────────

    def test_valor_soma_apenas_linhas_de_produto(self):
        fatura = self._fatura()
        fatura.write({"invoice_line_ids": [(0, 0, {
            "display_type": "line_section", "name": "Seção"})]})
        self.assertEqual(fatura._prepare_nfse_payload()["valor_servico"],
                         500.0)

    def test_descricao_explicita_tem_precedencia(self):
        payload = self._payload(
            l10n_br_service_description="Consultoria contábil mensal")
        self.assertEqual(payload["descricao_servico"],
                         "Consultoria contábil mensal")

    def test_sem_descricao_monta_das_linhas(self):
        payload = self._payload(l10n_br_service_description=False)
        self.assertIn("Consultoria", payload["descricao_servico"])
        self.assertIn("500", payload["descricao_servico"])

    # ── Tributos: o grupo que não pode ficar vazio ────────────────────

    def test_grupo_de_tributos_nunca_vai_vazio(self):
        """O schema exige ao menos um filho em <trib>. Sem nenhum, a
        validação rejeita com "Missing child element(s)" mesmo quando a
        operação não tem tributo federal algum."""
        payload = self._payload()
        for chave in ("percentual_total_tributos_federais",
                      "percentual_total_tributos_estaduais",
                      "percentual_total_tributos_municipais"):
            self.assertIn(chave, payload)
            self.assertRegex(payload[chave], r"^\d+\.\d{2}$",
                             "Percentual tem que ir como string com 2 casas.")

    def test_sem_impostos_os_percentuais_sao_zero(self):
        self.assertEqual(
            self._payload()["percentual_total_tributos_federais"], "0.00")

    def test_base_zero_nao_divide_por_zero(self):
        """Fatura de valor zero é rara, mas a divisão existe no código."""
        fatura = self._fatura()
        fatura.invoice_line_ids[0].price_unit = 0.0
        payload = fatura._prepare_nfse_payload()
        self.assertEqual(
            payload["percentual_total_tributos_federais"], "0.00")

    # ── Validações de última linha ────────────────────────────────────

    def test_empresa_sem_cnpj_e_recusada(self):
        self.company.vat = False
        with self.assertRaises(UserError) as ctx:
            self._payload()
        self.assertIn("CNPJ", str(ctx.exception))

    def test_tomador_sem_documento_e_recusado(self):
        sem_vat = self._tomador(vat=False)
        with self.assertRaises(UserError) as ctx:
            self._payload(partner=sem_vat)
        self.assertIn("CPF/CNPJ", str(ctx.exception))

    def test_sem_codigo_de_servico_e_recusado(self):
        with self.assertRaises(UserError) as ctx:
            self._payload(l10n_br_service_code=False)
        self.assertIn("LC 116", str(ctx.exception))


@tagged("post_install", "-at_install", "gz_fiscal_payload")
class TestPreValidacao(TransactionCase):
    """A lista de pendências devolvida de uma vez.

    As mesmas validações existem no payload como ``UserError``, mas lá
    disparam uma por vez: quem emitia corrigia o CNPJ, tentava,
    descobria que faltava o código de serviço, tentava de novo. Esta
    função transforma tentativa-e-erro em conferência — e por isso
    precisa devolver TODAS, não parar na primeira.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Move = cls.env["account.move"]
        cls.company = cls.env.company

    def test_pendencias_vem_todas_juntas(self):
        self.company.write({"vat": False, "l10n_br_city_ibge_code": False})
        parceiro = self.env["res.partner"].create({"name": "Sem documento"})
        fatura = self.Move.create({
            "move_type": "out_invoice",
            "partner_id": parceiro.id,
            "invoice_date": fields.Date.context_today(self.Move),
        })
        pendencias = fatura._gz_validar_pre_emissao()
        self.assertGreaterEqual(
            len(pendencias), 4,
            "Parar na primeira pendência recria o tentativa-e-erro que "
            "esta função existe para eliminar.")
        texto = " | ".join(pendencias)
        for esperado in ("CNPJ", "IBGE", "CPF/CNPJ", "LC 116"):
            self.assertIn(esperado, texto)

    def test_nao_levanta_excecao(self):
        """Levantar aqui devolveria uma pendência por vez — o oposto."""
        fatura = self.Move.create({
            "move_type": "out_invoice",
            "partner_id": self.env["res.partner"].create(
                {"name": "X"}).id,
        })
        self.assertIsInstance(fatura._gz_validar_pre_emissao(), list)

# -*- coding: utf-8 -*-
"""Pacote 0811p, grupo A3 (12/11/2026): correções do núcleo do contrato trazidas do 20.

* CLI-1 (= FIX-8): a fatura da taxa e da multa nasce na "Filial que atende" do convênio, não na
  empresa ativa de quem clica. Contra o código antigo: a multa conferida com outra unidade ativa
  caía na empresa ativa.
* CLI-5 (= FIX-14, Q7): a desistência em 7 dias vale em TODO caminho do backend (desligar o titular
  na lista, "Cancelar contrato", a prévia do assistente). Contra o código antigo: dentro dos 7 dias
  o backend cobrava a multa.

Rodar: --test-tags gz_a3_1211
"""
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.tests import tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_a3_1211")
class TestCli1FaturaNaUnidade(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.empresa_ativa = cls.env.company
        cls.unidade = cls.env["res.company"].create({
            "name": "Unidade do convênio (CLI-1)",
            "currency_id": cls.empresa_ativa.currency_id.id,
            "country_id": cls.empresa_ativa.country_id.id})
        cls.env.user.company_ids |= cls.unidade
        cls.env["account.chart.template"].try_loading(
            "generic_coa", company=cls.unidade, install_demo=False)
        cls.produto = cls.env["product.product"].create({
            "name": "Taxas do contrato (CLI-1)", "type": "service", "list_price": 0.0})
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (CLI-1)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0,
            "convenio_company_id": cls.unidade.id})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família 12 meses (CLI-1)", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "fixa", "multa_valor_fixo": 150.0,
            "cobrar_taxas_em": "recepcao", "produto_taxa_id": cls.produto.id,
            "taxa_inclusao_dependente": 20.0})

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente("Titular CLI-1", vat="529.982.247-25")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-CLI1",
            "data_adesao": self.hoje - relativedelta(months=3)})
        self.v_tit.gz_registrar_aceite("presencial", "termo de teste")

    def test_multa_nasce_na_filial_do_convenio(self):
        self.assertNotEqual(self.env.company, self.unidade)
        self.v_tit.with_company(self.empresa_ativa).gz_cancelar_contrato("Mudou de cidade")
        multa = self.v_tit.evento_ids.filtered(lambda e: e.tipo == "multa")
        self.assertEqual(len(multa), 1)
        self.assertTrue(multa.fatura_id)
        self.assertEqual(multa.fatura_id.company_id, self.unidade,
                         "A multa é receita da unidade do convênio, não da empresa ativa")
        self.assertEqual(multa.fatura_id.journal_id.company_id, self.unidade)

    def test_taxa_de_inclusao_nasce_na_filial_do_convenio(self):
        dep = self._gz_paciente("Dependente CLI-1", vat="111.444.777-35")
        v_dep = self.Vinculo.with_company(self.empresa_ativa).create({
            "paciente_id": dep.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": "UC-CLI1"})
        inclusao = v_dep.evento_ids.filtered(lambda e: e.tipo == "inclusao")
        fatura = self.env["account.move"].search([
            ("partner_id", "=", self.titular.id), ("move_type", "=", "out_invoice")])
        self.assertEqual(len(inclusao), 1)
        self.assertEqual(len(fatura), 1)
        self.assertEqual(fatura.company_id, self.unidade)

    def test_convenio_sem_filial_fica_na_empresa_ativa(self):
        self.convenio.convenio_company_id = False
        self.v_tit.gz_cancelar_contrato("Mudou de cidade")
        multa = self.v_tit.evento_ids.filtered(lambda e: e.tipo == "multa")
        self.assertEqual(multa.fatura_id.company_id, self.env.company)


@tagged("post_install", "-at_install", "gz_a3_1211")
class TestCli5DesistenciaEmTodoCaminho(GzClinicaTestCase):
    """Q7 (dono, 12/11 07:51): dentro dos 7 dias, nenhum caminho do backend cobra a multa."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (CLI-5)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família 12 meses (CLI-5)", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "fixa", "multa_valor_fixo": 150.0})

    def _titular(self, dias_atras):
        pessoa = self._gz_paciente("Titular CLI-5 %s" % dias_atras)
        vinculo = self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-CLI5-%s" % dias_atras,
            "data_adesao": self.hoje - relativedelta(days=dias_atras)})
        vinculo.gz_registrar_aceite("presencial", "termo de teste")
        return vinculo

    def _multas(self, vinculo):
        return vinculo.evento_ids.filtered(lambda e: e.tipo == "multa")

    def test_dentro_dos_7_dias_o_calculo_da_zero(self):
        self.assertEqual(self._titular(3).gz_calcular_multa(), (0.0, 0))
        # o 7º dia ainda é dentro (conta do dia seguinte à adesão)
        self.assertEqual(self._titular(7).gz_calcular_multa(), (0.0, 0))

    def test_fora_dos_7_dias_a_multa_continua(self):
        self.assertEqual(self._titular(8).gz_calcular_multa()[0], 150.0)

    def test_desligar_na_lista_dentro_dos_7_dias_sem_multa(self):
        vinculo = self._titular(3)
        vinculo.write({"ativo": False})
        self.assertFalse(self._multas(vinculo))
        cancelamento = vinculo.evento_ids.filtered(lambda e: e.tipo == "cancelamento")
        self.assertIn("7 dias", cancelamento.motivo)

    def test_cancelar_contrato_dentro_dos_7_dias_sem_multa(self):
        vinculo = self._titular(2)
        self.assertEqual(vinculo.gz_cancelar_contrato("Desistiu"), 0.0)
        self.assertFalse(self._multas(vinculo))

    def test_assistente_mostra_zero_dentro_dos_7_dias(self):
        vinculo = self._titular(1)
        wiz = self.env["gz.clinica.contrato.cancelar.wizard"].create({
            "vinculo_id": vinculo.id, "motivo": "Desistiu"})
        self.assertEqual(wiz.multa, 0.0)
        wiz.action_confirmar()
        self.assertFalse(self._multas(vinculo))

    def test_a_data_do_pedido_e_que_conta(self):
        """O assistente com a data do pedido (dentro) cancela sem multa, mesmo conferido depois."""
        vinculo = self._titular(10)
        self.assertEqual(vinculo.gz_calcular_multa(self.hoje - relativedelta(days=4)), (0.0, 0))
        self.assertEqual(vinculo.gz_calcular_multa()[0], 150.0)


@tagged("post_install", "-at_install", "gz_a3_1211")
class TestCli2SaidaPorIdade(GzClinicaTestCase):
    """CLI-2: a saída por idade é UMA saída no painel e não gasta a troca da família. Contra o
    código antigo: o painel somava `exclusao` + `saida_idade` (2 saídas para 1 pessoa) e a próxima
    inclusão da família virava "troca" (com o limite esgotado, era recusada)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (CLI-2)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família (CLI-2)", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 0, "trocas_periodo_meses": 12,
            "idade_max_dependente": 18, "acao_idade": "saida"})

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente("Titular CLI-2")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-CLI2"})
        self.filho = self._gz_paciente("Filho CLI-2")
        self.v_filho = self._dep(self.filho)
        # fez 19 anos: a rotina diária o tira
        self.filho.data_nascimento = self.hoje - relativedelta(years=19)

    def _dep(self, pessoa):
        return self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": "UC-CLI2"})

    def _saldo(self):
        return self.env["gz.clinica.indicadores"].gz_calcular(
            ["associados_saldo"], self.hoje - relativedelta(days=1),
            self.hoje + relativedelta(days=1), self.env.company.ids)["associados_saldo"]["valor"]

    def test_saida_por_idade_conta_uma_saida_no_painel(self):
        antes = self._saldo()
        self.Vinculo._cron_gz_idade_dependentes()
        self.assertFalse(self.v_filho.ativo)
        self.assertEqual(self._saldo(), antes - 1, "Uma pessoa saiu: uma saída")
        # o relatório de Exclusão da Gestão de Contratos lê `exclusao`: continua lá
        exclusao = self.Evento.search([("vinculo_id", "=", self.v_filho.id),
                                       ("tipo", "=", "exclusao")])
        self.assertEqual(len(exclusao), 1)
        self.assertTrue(exclusao.gz_sem_troca)

    def test_saida_por_idade_nao_gasta_a_troca(self):
        self.Vinculo._cron_gz_idade_dependentes()
        nova = self._dep(self._gz_paciente("Nova CLI-2"))
        inclusao = nova.evento_ids.filtered(lambda e: e.tipo == "inclusao")
        self.assertFalse(inclusao.eh_troca, "A família não escolheu trocar ninguém")
        previa = self.v_tit.gz_previa_entrada(entram=1)
        self.assertFalse(previa["erro"])

    def test_saida_por_escolha_continua_sendo_troca(self):
        self.v_filho.write({"ativo": False})
        with self.assertRaisesRegex(Exception, "substitui"):
            self._dep(self._gz_paciente("Outra CLI-2"))

    def test_marca_do_cliente_nao_poupa_a_troca(self):
        """`gz_sem_troca` vindo do contexto de uma RPC (o cliente) não vale: só a do servidor."""
        self.v_filho.with_context(gz_sem_troca=True).write({"ativo": False})
        exclusao = self.Evento.search([("vinculo_id", "=", self.v_filho.id),
                                       ("tipo", "=", "exclusao")])
        self.assertFalse(exclusao.gz_sem_troca)


@tagged("post_install", "-at_install", "gz_a3_1211")
class TestCli4RetornoPorProcedimento(GzClinicaTestCase):
    """CLI-4: "Retorno em (meses)" no procedimento; ao finalizar, o retorno previsto se preenche
    sozinho (o menor prazo; o que o profissional escreveu vale). Contra o código antigo: o campo não
    existia e a data dependia de alguém digitar."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.paciente = cls._gz_paciente("Paciente CLI-4")
        cls.medico = cls.env["hr.employee"].create(
            {"name": "Dra. CLI-4", "is_profissional_saude": True})
        Proc = cls.env["gz.clinica.procedimento"]

        def proc(nome, meses=0):
            produto = cls.env["product.product"].create(
                {"name": nome, "type": "service", "list_price": 0.0})
            return Proc.create({"name": nome, "tipo": "odontologico",
                                "product_id": produto.id, "gz_retorno_meses": meses})
        cls.limpeza = proc("Profilaxia CLI-4", 6)
        cls.revisao = proc("Revisão anual CLI-4", 12)
        cls.sem = proc("Sem retorno CLI-4")

    def _em_atendimento(self, *procedimentos, **extra):
        consulta = self.Consulta.create(dict({
            "paciente_id": self.paciente.id, "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.subtract(fields.Datetime.now(), hours=1),
            "estado": "em_atendimento"}, **extra))
        for proc in procedimentos:
            self.env["gz.clinica.consulta.procedimento"].create({
                "consulta_id": consulta.id, "procedimento_id": proc.id})
        return consulta

    def test_finalizar_preenche_o_retorno_pelo_menor_prazo(self):
        consulta = self._em_atendimento(self.revisao, self.limpeza)
        consulta.write({"estado": "finalizada"})
        dia = consulta._gz_data_local()
        self.assertEqual(consulta.gz_retorno_previsto, dia + relativedelta(months=6))
        self.assertEqual(consulta.gz_retorno_motivo, "Profilaxia CLI-4")
        self.assertTrue(consulta.gz_retorno_pendente)

    def test_o_que_o_profissional_escreveu_vale(self):
        data = fields.Date.today() + relativedelta(days=20)
        consulta = self._em_atendimento(self.limpeza, gz_retorno_previsto=data)
        consulta.write({"estado": "finalizada"})
        self.assertEqual(consulta.gz_retorno_previsto, data)

    def test_sem_prazo_no_procedimento_nada_muda(self):
        consulta = self._em_atendimento(self.sem)
        consulta.write({"estado": "finalizada"})
        self.assertFalse(consulta.gz_retorno_previsto)

    def test_prazo_fora_do_razoavel_e_recusado(self):
        with self.assertRaisesRegex(Exception, "entre 0 e 120"):
            self.sem.gz_retorno_meses = 240


@tagged("post_install", "-at_install", "gz_a3_1211")
class TestCli8IdadeNaEntrada(GzClinicaTestCase):
    """CLI-8 (Q6): a idade máxima do dependente é conferida na ENTRADA — AVISO que a recepção
    confirma, nunca trava; sem data de nascimento, nada se exige; vale para filho/enteado, e
    "Outro" pede a confirmação. Contra o código antigo: não havia aviso (o método não existia) e
    a rotina diária tirava qualquer parentesco."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (CLI-8)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.plano = cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família (CLI-8)", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "idade_max_dependente": 21, "acao_idade": "saida"})
        cls.nasc_25 = cls.hoje - relativedelta(years=25)

    def _aviso(self, parentesco, nascimento=None, plano=None):
        return self.Vinculo._gz_aviso_idade_dependente(
            plano or self.plano, nascimento if nascimento is not None else self.nasc_25,
            parentesco, "Ana")

    def test_filho_e_enteado_acima_da_idade_avisam(self):
        for parentesco in ("filho", "enteado"):
            aviso = self._aviso(parentesco)
            self.assertIn("25 anos", aviso)
            self.assertIn("21 anos", aviso)
            self.assertIn("dia seguinte", aviso)        # acao_idade = saida

    def test_outro_pede_confirmacao_do_parentesco(self):
        aviso = self._aviso("outro")
        self.assertIn("filho", aviso)
        self.assertIn("enteado", aviso)

    def test_conjuge_nao_avisa(self):
        self.assertEqual(self._aviso("conjuge"), "")

    def test_sem_nascimento_ou_sem_limite_nada(self):
        self.assertEqual(self._aviso("filho", nascimento=False), "")
        sem_limite = self.plano.copy({"name": "Sem limite (CLI-8)", "idade_max_dependente": 0})
        self.assertEqual(self._aviso("filho", plano=sem_limite), "")
        self.assertEqual(self._aviso("filho", nascimento=self.hoje - relativedelta(years=20)), "")

    def test_a_entrada_nao_trava(self):
        """Aviso, não trava: a inclusão acima da idade continua possível no backend."""
        titular = self._gz_paciente("Titular CLI-8")
        self.Vinculo.create({"paciente_id": titular.id, "convenio_id": self.convenio.id,
                             "numero_identificacao": "UC-CLI8"})
        ana = self._gz_paciente("Ana CLI-8", data_nascimento=self.nasc_25)
        dep = self.Vinculo.create({
            "paciente_id": ana.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": titular.id,
            "numero_identificacao": "UC-CLI8"})
        self.assertTrue(dep.ativo)

    def test_rotina_so_tira_quem_a_regra_alcanca(self):
        """Parentesco conhecido fora de filho/enteado/"Outro" (cônjuge): a rotina não tira; sem
        parentesco conhecido (o cadastro direto no Odoo): como antes, tira; "Outro": só avisa."""
        self.assertTrue(self.Vinculo._gz_idade_vale_para(False))
        self.assertTrue(self.Vinculo._gz_idade_vale_para("filho"))
        self.assertTrue(self.Vinculo._gz_idade_vale_para("outro"))
        self.assertFalse(self.Vinculo._gz_idade_vale_para("conjuge"))

    def test_outro_na_rotina_so_avisa(self):
        titular = self._gz_paciente("Titular CLI-8 b")
        self.Vinculo.create({"paciente_id": titular.id, "convenio_id": self.convenio.id,
                             "numero_identificacao": "UC-CLI8b"})
        bia = self._gz_paciente("Bia CLI-8")
        dep = self.Vinculo.create({
            "paciente_id": bia.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": titular.id,
            "numero_identificacao": "UC-CLI8b"})
        bia.data_nascimento = self.nasc_25
        dep._gz_aplicar_idade(self.plano, so_aviso=True)
        self.assertTrue(dep.ativo, "\"Outro\": a recepção confirma; a rotina não tira")
        self.assertTrue(dep.evento_ids.filtered(lambda e: e.tipo == "aviso_idade"))


@tagged("post_install", "-at_install", "gz_a3_1211")
class TestQ9LimitesJuridicosComoAviso(GzClinicaTestCase):
    """Q9 (dono, 12/11 07:51): multa e permanência acima do texto-padrão (12 meses, 20% das
    mensalidades que faltam) são AVISO no plano, não trava. Contra o código antigo: nenhum aviso."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (Q9)", "is_company": True, "is_convenio": True})

    def test_acima_dos_limites_grava_e_avisa(self):
        plano = self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano longo (Q9)", "convenio_id": self.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 24,
            "multa_modelo": "proporcional", "multa_percentual": 100.0})
        self.assertIn("12 meses", plano.gz_aviso_juridico)
        self.assertIn("20%", plano.gz_aviso_juridico)

    def test_dentro_dos_limites_sem_aviso(self):
        plano = self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano padrão (Q9)", "convenio_id": self.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "proporcional", "multa_percentual": 10.0})
        self.assertFalse(plano.gz_aviso_juridico)

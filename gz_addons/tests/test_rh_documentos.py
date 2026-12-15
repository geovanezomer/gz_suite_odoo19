# -*- coding: utf-8 -*-
"""Admissão brasileira: vínculo, documentos e obrigatoriedades.

A suíte insiste nos casos onde a regra é condicional — reservista por
gênero, exame só para CLT, CPF exigido para ativar mas não para salvar.
São justamente os que passam despercebidos em teste manual, porque
exigem montar o cenário exato para aparecer.
"""
from datetime import date, timedelta

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_rh")
class TestRhDocumentos(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Employee = cls.env["hr.employee"]
        cls.Anexo = cls.env["ir.attachment"]
        cls.clt = cls.env.ref("gz_addons.contract_type_clt")
        cls.pj = cls.env.ref("gz_addons.contract_type_pj")
        cls.CPF_VALIDO = "529.982.247-25"

    def _func(self, nome="Funcionário Teste", **extra):
        vals = {"name": nome, "gz_cpf": self.CPF_VALIDO}
        vals.update(extra)
        return self.Employee.create(vals)

    def _tipo_identificacao(self):
        """O tipo "documento de identificação", garantidamente ativo.

        Os testes referenciavam gz_addons.tipo_doc_rh_identificacao
        direto. Isso quebrou na primeira base com uso real: alguém
        DESATIVOU o tipo no gzcon — operação legítima, se a clínica
        decidiu não exigir mais RG/CNH.

        O teste verifica o MECANISMO de pendência, não a política de
        quais documentos a clínica exige. Reativar no escopo do teste
        mantém as duas coisas separadas: a base decide o que exigir, o
        teste verifica se a exigência funciona.

        active volta ao original no rollback do teste.
        """
        # env.ref e NÃO self._tipo_identificacao(): a substituição em
        # massa que criou este helper trocou também a chamada aqui
        # dentro, e ele passou a invocar a si mesmo —
        # RecursionError em seis testes que antes passavam.
        tipo = self.env.ref("gz_addons.tipo_doc_rh_identificacao")
        # active E obrigatorio: a pendência só aparece se as duas
        # estiverem ligadas. No gzcon o tipo estava desativado, e
        # reativar sozinho não bastava — `obrigatorio` não tem default
        # no modelo, então pode estar falso em base com uso real.
        #
        # Garantir os dois no escopo do teste mantém a separação: a base
        # decide o que exigir, o teste verifica se a exigência funciona.
        tipo.write({"active": True, "obrigatorio": True,
                    "aplica_a_funcionario": True})
        return tipo

    # ── Admissão x efetivação ─────────────────────────────────────────

    def test_cadastro_nasce_sem_documento(self):
        """A ficha existe antes do documento chegar.

        A pessoa é contratada e vai enviando os papéis. Bloquear no
        cadastro obrigaria o RH a guardar a ficha numa gaveta até o
        último documento — e aí o sistema não sabe que falta algo,
        perdendo justamente o acompanhamento que ele existe para dar.
        """
        emp = self._func(contract_type_id=self.clt.id)
        self.assertTrue(emp.id)
        self.assertTrue(emp.gz_documentos_faltando)

    def test_ativar_exige_documentos(self):
        """Ao começar a trabalhar de fato, tem de estar tudo entregue.

        O CPF já era verificado ao ativar; os documentos não eram
        verificados em momento nenhum. Quem ignorasse o alerta de
        pendências ativava o funcionário com documentação incompleta, e
        ninguém revisitava depois.
        """
        self._tipo_identificacao()
        emp = self._func(contract_type_id=self.clt.id)
        emp.active = False
        with self.assertRaises(UserError):
            emp.action_gz_ativar()

    def test_ativar_passa_com_tudo_entregue(self):
        emp = self._func(contract_type_id=self.clt.id)
        for tipo in emp._gz_tipos_exigidos():
            self._anexar(emp, tipo)
        emp.invalidate_recordset()
        emp.active = False
        emp.action_gz_ativar()
        self.assertTrue(emp.active)

    def test_arquivar_segue_livre(self):
        """Arquivar não é efetivar: não há o que exigir."""
        emp = self._func(contract_type_id=self.clt.id)
        emp.active = False
        self.assertFalse(emp.active)

    # ── Vínculo ───────────────────────────────────────────────────────

    def test_vinculo_derivado_do_tipo_de_contrato(self):
        """CLT/PJ não é campo novo: sai do contract_type_id nativo."""
        emp = self._func(contract_type_id=self.clt.id)
        self.assertEqual(emp.gz_vinculo, "clt")
        emp.contract_type_id = self.pj
        self.assertEqual(emp.gz_vinculo, "pj")

    def test_tipos_brasileiros_vem_primeiro(self):
        """Permanent/Temporary e cia. poluiriam o seletor.

        A primeira versão deste teste esperava active=False. Mas
        hr.contract.type NÃO TEM campo active — só name, code, sequence
        e country_id — e a instalação em base limpa derrubou com
        "Invalid field 'active'". O teste descrevia uma implementação
        que não podia existir.

        O que funciona: sequence empurra os genéricos para o fim, e o
        country_id amarra CLT e PJ ao Brasil.
        """
        clt = self.env.ref("gz_addons.contract_type_clt")
        self.assertEqual(clt.country_id.code, "BR")
        for xmlid in ("hr.contract_type_permanent",
                      "hr.contract_type_temporary"):
            tipo = self.env.ref(xmlid, raise_if_not_found=False)
            if tipo:
                self.assertGreater(
                    tipo.sequence, clt.sequence,
                    "%s aparece antes dos tipos brasileiros" % xmlid)

    def test_pay_category_intocado(self):
        """O structure_type_id continua livre para um módulo de folha —
        é o motivo de não o termos usado para CLT/PJ."""
        emp = self._func(contract_type_id=self.clt.id)
        self.assertNotIn(
            "CLT", (emp.structure_type_id.name or ""),
            "CLT vazou para o campo de estrutura salarial")

    # ── CPF ───────────────────────────────────────────────────────────

    def test_cpf_invalido_bloqueia(self):
        """Erro de digitação não entra na base."""
        with self.assertRaises(ValidationError):
            self._func(gz_cpf="111.111.111-11")

    def test_cpf_ausente_permite_salvar(self):
        """A ficha nasce antes do documento chegar."""
        emp = self.Employee.create({"name": "Sem CPF", "active": False})
        self.assertTrue(emp.id)

    def test_cpf_exigido_na_acao_de_ativar(self):
        """A exigência vive na AÇÃO, não em constraint.

        Constraint sobre 'active' disparava em toda criação — active=True
        é o padrão do hr.employee —, o que tornava impossível cadastrar
        funcionário sem CPF e derrubou quatro testes do gz_clinica que só
        criavam um profissional de passagem.
        """
        emp = self.Employee.create({"name": "Sem CPF 2", "active": False})
        with self.assertRaises(UserError):
            emp.action_gz_ativar()

        # Anexa os documentos antes de ativar.
        #
        # Este teste verificava apenas o CPF, e a verificação de
        # documentos — acrescentada depois — passou a barrar antes dele
        # chegar ao fim. Sem vínculo definido, _gz_tipos_exigidos NÃO
        # devolve vazio: o domínio deixa de filtrar por CLT/PJ e traz
        # todos os tipos de funcionário.
        #
        # Entregar os documentos mantém o teste verificando o que ele se
        # propõe (a exigência de CPF) sem contornar a regra nova.
        emp.gz_cpf = self.CPF_VALIDO
        for tipo in emp._gz_tipos_exigidos():
            self._anexar(emp, tipo)
        emp.invalidate_recordset()
        emp.action_gz_ativar()
        self.assertTrue(emp.active)

    def test_criar_ativo_sem_cpf_nao_bloqueia(self):
        """O caso que a constraint quebrava: outro módulo criando
        funcionário de passagem, sem saber de RH."""
        emp = self.Employee.create({"name": "De Passagem"})
        self.assertTrue(emp.id)
        self.assertTrue(emp.active)

    # ── Data de admissão ──────────────────────────────────────────────

    def test_admissao_digitada_prevalece(self):
        """readonly=False: quem digita manda, e o compute não desfaz."""
        emp = self._func()
        emp.gz_data_admissao = date(2020, 3, 15)
        emp.invalidate_recordset(["gz_data_admissao"])
        self.assertEqual(emp.gz_data_admissao, date(2020, 3, 15))

    # ── Exigência por vínculo ─────────────────────────────────────────

    def test_exame_admissional_so_para_clt(self):
        """ASO é obrigação celetista; PJ não tem."""
        aso = self.env.ref("gz_addons.tipo_doc_rh_exame_admissional")
        celetista = self._func("CLT", contract_type_id=self.clt.id)
        pejota = self._func("PJ", contract_type_id=self.pj.id)
        self.assertIn(aso, celetista._gz_tipos_exigidos())
        self.assertNotIn(aso, pejota._gz_tipos_exigidos())

    def test_contrato_social_so_para_pj(self):
        cnpj = self.env.ref("gz_addons.tipo_doc_rh_contrato_social")
        celetista = self._func("CLT2", contract_type_id=self.clt.id)
        pejota = self._func("PJ2", contract_type_id=self.pj.id)
        self.assertNotIn(cnpj, celetista._gz_tipos_exigidos())
        self.assertIn(cnpj, pejota._gz_tipos_exigidos())

    def test_reservista_so_com_genero_masculino(self):
        """A regra mais delicada: gênero EM BRANCO não gera cobrança.

        Dado sensível ausente não pode virar pendência — a alternativa
        seria cobrar de todos ou forçar o preenchimento do campo.
        """
        reservista = self.env.ref("gz_addons.tipo_doc_rh_reservista")
        homem = self._func("Homem", contract_type_id=self.clt.id, sex="male")
        mulher = self._func("Mulher", contract_type_id=self.clt.id,
                            sex="female")
        sem_info = self._func("Sem info", contract_type_id=self.clt.id)

        self.assertIn(reservista, homem._gz_tipos_exigidos())
        self.assertNotIn(reservista, mulher._gz_tipos_exigidos())
        self.assertNotIn(reservista, sem_info._gz_tipos_exigidos(),
                         "gênero em branco não pode gerar cobrança")

    # ── Documentos ────────────────────────────────────────────────────

    def _anexar(self, emp, tipo, **extra):
        vals = {
            "name": tipo.name,
            "type": "binary",
            "datas": b"dGVzdGU=",
            "res_model": "hr.employee",
            "res_id": emp.id,
            "gz_tipo_documento_id": tipo.id,
        }
        vals.update(extra)
        return self.Anexo.create(vals)

    def test_anexo_em_funcionario_aceito_pelo_motor(self):
        """A constraint do gz_addons exigia res.partner; hr.employee
        entrou pela lista extensível."""
        tipo = self._tipo_identificacao()
        emp = self._func()
        anexo = self._anexar(emp, tipo)
        self.assertTrue(anexo.gz_documento_rh,
                        "anexo tipificado em funcionário deve ser doc de RH")

    def test_pendencia_some_ao_anexar(self):
        tipo = self._tipo_identificacao()
        emp = self._func(contract_type_id=self.clt.id)
        self.assertIn(tipo.name, emp.gz_documentos_faltando or "")
        self._anexar(emp, tipo)
        emp.invalidate_recordset()
        self.assertNotIn(tipo.name, emp.gz_documentos_faltando or "")

    def test_documento_de_rh_nao_vaza_para_contatos(self):
        """A tela Documentos do gz_addons é de contatos; documento de
        funcionário tem outro público e outra sensibilidade."""
        tipo = self._tipo_identificacao()
        emp = self._func()
        anexo = self._anexar(emp, tipo)
        de_contato = self.Anexo.search([("res_model", "=", "res.partner")])
        self.assertNotIn(anexo, de_contato)

    def test_filtro_de_pendencia_funciona(self):
        """Campo computado sem store precisa de search — sem ele o
        filtro da busca levantaria erro ao ser clicado."""
        emp = self._func(contract_type_id=self.clt.id)
        com_pendencia = self.Employee.search(
            [("gz_documentos_faltando", "!=", False)])
        self.assertIn(emp, com_pendencia)

    def test_cron_de_vencimento_nao_duplica(self):
        tipo = self.env.ref("gz_addons.tipo_doc_rh_comprovante_endereco")
        emp = self._func()
        self._anexar(emp, tipo,
                     gz_data_emissao=date.today() - timedelta(days=200))
        self.Employee._cron_gz_avisar_documentos_rh()
        self.Employee._cron_gz_avisar_documentos_rh()
        atividades = self.env["mail.activity"].search([
            ("res_model", "=", "hr.employee"), ("res_id", "=", emp.id)])
        self.assertLessEqual(len(atividades), 1,
                             "o cron diário empilharia uma atividade por dia")

    # ── Views ─────────────────────────────────────────────────────────

    def test_blocos_europeus_ocultos(self):
        from lxml import etree
        arch = etree.fromstring(self.Employee.get_view(view_type="form")["arch"])
        cidadania = arch.xpath("//group[@name='citizenship']")
        self.assertTrue(cidadania, "a âncora nativa sumiu")
        self.assertEqual(cidadania[0].get("invisible"), "1")
        # campos preservados no banco, apenas ocultos
        self.assertTrue(self.Employee._fields.get("ssnid"))

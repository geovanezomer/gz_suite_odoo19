# -*- coding: utf-8 -*-
"""Correção 1 da obra 0512 (revisão independente de 05/12/2026).

1. REV-1/Q51: a divergência "cancelado pela cooperativa e ainda ativo" chega à RECEPÇÃO da unidade
   da família — a lista (regra por unidade: a recepção de uma unidade não vê a de outra), a ação
   "Resolvida" (só ela; a ACL continua de leitura) e UMA tarefa por divergência para a recepção da
   unidade, na ficha do titular. Ninguém é desativado.
   No código antigo (HEAD 11d2e42) falham: a recepção de A lia a linha de B (sem regra), não
   havia `action_gz_marcar_resolvida` nem tarefa nenhuma.

2. REV-Q57 (recomendação da revisão): o filtro "Titular sem data de nascimento" na busca de Pacientes (a lista que a recepção
   usa), para completar o cadastro. Vermelho no HEAD: o filtro não existia.

Rodar: --test-tags gz_0512_corr1
"""
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged
from odoo.tools.safe_eval import safe_eval

from .test_ff3_marcas_filiacao import _Familia
from .test_fi1_remessa_reabrir_evolucao import _cpf, _digitos


@tagged("post_install", "-at_install", "gz_0512_corr1")
class TestRemessaChegaARecepcao(_Familia):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Empresa = cls.env["res.company"]
        cls.unidade_a = Empresa.create({"name": "Unidade A (corr1)"})
        cls.unidade_b = Empresa.create({"name": "Unidade B (corr1)"})
        cls.coop_a, cls.coop_b = (cls.env["res.partner"].create({
            "name": "Cooperativa %s (corr1)" % nome, "is_company": True, "is_convenio": True,
            "is_cooperativa": True, "valor_mensalidade": 36.0, "valor_dependente": 18.0,
            "convenio_company_id": unidade.id})
            for nome, unidade in (("A", cls.unidade_a), ("B", cls.unidade_b)))

        def recepcao(login, unidade):
            return new_test_user(cls.env, login=login, company_id=unidade.id,
                                 company_ids=[(6, 0, unidade.ids)],
                                 groups="base.group_user,gz_clinica.group_recepcao")
        cls.recep_a = recepcao("corr1_recep_a", cls.unidade_a)
        cls.recep_b = recepcao("corr1_recep_b", cls.unidade_b)
        cls.gestor.write({"company_ids": [(4, cls.unidade_a.id), (4, cls.unidade_b.id)]})
        cls.Linha = cls.env["gz.clinica.convenio.remessa.linha"]
        cls.n = 0

    def _familia(self, coop):
        type(self).n += 1
        uc = "7001%04d" % self.n
        titular = self._pessoa("Titular Corr1 %02d" % self.n, vat=_cpf("3334445%02d" % self.n))
        v_tit = self.Vinculo.create({
            "paciente_id": titular.id, "convenio_id": coop.id, "numero_identificacao": uc,
            "data_adesao": self.hoje})
        return uc, v_tit

    def _remessa(self, coop, uc, v_tit, competencia=None):
        type(self).n += 1
        remessa = self.env["gz.clinica.convenio.remessa"].create({
            "cooperativa_id": coop.id, "competencia": "20%02d-11" % self.n})
        linha = self.Linha.create({
            "remessa_id": remessa.id, "uc": uc, "cpf": _digitos(v_tit.paciente_id.vat),
            "nome": "Nome da cooperativa", "situacao": "cancelado",
            "competencia": competencia or self.hoje.strftime("%Y-%m")})
        remessa.with_user(self.gestor).action_gz_conciliar()
        self.assertEqual(linha.divergencia, "cancelado_ativo")
        return remessa, linha

    def _tarefas(self, v_tit, usuario=None):
        dominio = [("res_model", "=", "res.partner"), ("res_id", "=", v_tit.paciente_id.id),
                   ("summary", "ilike", "cancelado(a) pela cooperativa")]
        if usuario:
            dominio.append(("user_id", "=", usuario.id))
        return self.env["mail.activity"].sudo().search(dominio)

    def test_recepcao_da_unidade_ve_e_resolve_a_sua_e_nao_a_da_outra(self):
        uc_a, v_a = self._familia(self.coop_a)
        uc_b, v_b = self._familia(self.coop_b)
        _remessa_a, linha_a = self._remessa(self.coop_a, uc_a, v_a)
        _remessa_b, linha_b = self._remessa(self.coop_b, uc_b, v_b)
        self.assertIn(self.unidade_a, linha_a.unidade_ids)
        self.assertNotIn(self.unidade_a, linha_b.unidade_ids)

        # a lista da recepção de A: a sua, nunca a de B
        vistas = self.Linha.with_user(self.recep_a).search([("divergencia", "!=", False)])
        self.assertIn(linha_a, vistas)
        self.assertNotIn(linha_b, vistas)
        with self.assertRaises(AccessError):
            linha_b.with_user(self.recep_a).read(["nome"])

        # escrita genérica continua proibida (nem "resolvida", nem outro campo)
        with self.assertRaises(AccessError):
            linha_a.with_user(self.recep_a).write({"resolvida": True})
        with self.assertRaises(AccessError):
            linha_a.with_user(self.recep_a).write({"nome": "outro"})

        # a ação "Resolvida": a de B é recusada; a de A passa e conclui a tarefa
        with self.assertRaises(AccessError):
            linha_b.with_user(self.recep_a).action_gz_marcar_resolvida()
        self.assertFalse(linha_b.resolvida)
        self.assertEqual(len(self._tarefas(v_a, self.recep_a)), 1)
        linha_a.with_user(self.recep_a).action_gz_marcar_resolvida()
        self.assertTrue(linha_a.resolvida)
        self.assertFalse(self._tarefas(v_a), "a tarefa da divergência resolvida é concluída")

        # ninguém foi desativado
        self.assertTrue(v_a.ativo)
        self.assertTrue(v_b.ativo)

    def test_tarefa_unica_para_a_recepcao_da_unidade(self):
        uc_a, v_a = self._familia(self.coop_a)
        remessa, linha = self._remessa(self.coop_a, uc_a, v_a)
        tarefas = self._tarefas(v_a)
        self.assertEqual(tarefas.user_id, self.recep_a, "só a recepção da unidade da família")
        self.assertEqual(len(tarefas), 1)
        self.assertFalse(self._tarefas(v_a, self.recep_b))
        # a conferência rodada de novo e a planilha reimportada não duplicam a tarefa
        remessa.with_user(self.gestor).action_gz_conciliar()
        competencia = linha.competencia
        linha.unlink()
        self.Linha.create({
            "remessa_id": remessa.id, "uc": uc_a, "cpf": _digitos(v_a.paciente_id.vat),
            "nome": "Nome da cooperativa", "situacao": "cancelado", "competencia": competencia})
        remessa.with_user(self.gestor).action_gz_conciliar()
        self.assertEqual(len(self._tarefas(v_a)), 1, "uma tarefa por divergência")
        self.assertTrue(v_a.ativo)

    def test_sem_recepcao_na_unidade_a_tarefa_vai_ao_gestor(self):
        """A unidade sem recepção interna: a regra do gestor (`_gz_contato_responsaveis`)."""
        unidade_c = self.env["res.company"].create({"name": "Unidade C (corr1)"})
        self.assertEqual(unidade_c._gz_recepcao_responsaveis(),
                         unidade_c._gz_contato_responsaveis())
        self.assertEqual(self.unidade_a._gz_recepcao_responsaveis(), self.recep_a)


@tagged("post_install", "-at_install", "gz_0512_corr1")
class TestFiltroTitularSemNascimento(_Familia):

    def test_q57_filtro_acha_o_titular_ativo_sem_nascimento(self):
        arch = self.env.ref("gz_clinica.view_paciente_search").arch_db
        from lxml import etree
        filtro = etree.fromstring(arch).xpath("//filter[@name='titular_sem_nascimento']")
        self.assertTrue(filtro, "o filtro está na busca de Pacientes")
        dominio = safe_eval(filtro[0].get("domain"))
        # o titular legado: o cadastro perdeu a data depois de ser titular (a válvula Q57)
        self.titular.write({"data_nascimento": False})
        com_data = self._gz_paciente("Titular com data (corr1)", vat="111.444.777-35")
        self.Vinculo.create({"paciente_id": com_data.id, "convenio_id": self.convenio.id,
                             "numero_identificacao": "UC-CORR1-Q57"})
        dependente = self.Vinculo.create(self._linha(paciente_id=self._pessoa(
            "Dependente sem data (corr1)", com_nomes=True, data_nascimento=False).id))
        achados = self.env["res.partner"].search(dominio)
        self.assertIn(self.titular, achados)
        self.assertNotIn(com_data, achados)
        self.assertNotIn(dependente.paciente_id, achados, "só titular")
        self.v_tit.gz_cancelar_contrato("teste da correção 1")
        self.assertNotIn(self.titular, self.env["res.partner"].search(dominio), "só ativo")


@tagged("post_install", "-at_install", "gz_0512_corr1")
class TestSaidaBarradaEmTodoCanal(_Familia):
    """Q60 (correção 1 da obra 0512, D12/CAN-6): a multa ou a permanência do PRÓPRIO vínculo do
    dependente (o ex-titular que ficou como dependente) barra a saída em TODO canal do núcleo, com
    o MESMO texto (`_gz_recusa_saida`). Vermelho no código antigo: o "Tirar do contrato" do backend
    só avisava e tirava; a saída pelo próprio, o virar titular e o mudar de titular não barravam."""

    def setUp(self):
        super().setUp()
        self.dep = self._dep("Ex Titular Corr1 Barrado")
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET data_inicio_contrato = "
                            "CURRENT_DATE WHERE id = %s", (self.dep.id,))
        self.dep.invalidate_recordset()
        self.assertTrue(self.dep._gz_bloqueio_exclusao(), "cenário: permanência própria")
        self.recusa = self.dep._gz_recusa_saida()
        self.assertIn("Procure o gestor da unidade", self.recusa)

    def test_q60_mesmo_texto_em_toda_saida(self):
        self.assertEqual(self.dep.gz_previa_confirmacao("saida")["erro"], self.recusa)
        self.assertEqual(self.v_tit._gz_previa_alteracao(
            {"excluir": {self.dep.id: "outro"}})["erro"], self.recusa)
        novo_titular = self.Vinculo.create({
            "paciente_id": self._pessoa("Outro Titular Corr1").id,
            "convenio_id": self.convenio.id, "numero_identificacao": "UC-CORR1-Q60"})
        self.assertEqual(self.dep.gz_mudar_titular_previa(novo_titular)["erro"], self.recusa)
        Q = self.dep.with_user(self.recepcao)
        for acao in (lambda: Q.gz_tirar_dependente("teste"), lambda: Q.gz_sair_pelo_proprio(),
                     lambda: Q.gz_sair_para_ser_titular(),
                     lambda: Q.gz_mudar_titular(novo_titular)):
            with self.assertRaises(UserError) as recusa:
                acao()
            self.assertEqual(recusa.exception.args[0], self.recusa)
        self.assertTrue(self.dep.ativo, "ninguém saiu")

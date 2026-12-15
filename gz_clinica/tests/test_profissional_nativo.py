# -*- coding: utf-8 -*-
"""Profissional de saúde é um funcionário com marcador.

Mesmo desenho do paciente, que é um contato com marcador: o registro
vive no modelo nativo, o menu é um atalho com filtro, e o que a Clínica
acrescenta são campos e uma aba — nunca um cadastro paralelo.

O defeito que originou estes testes: o campo is_profissional_saude
morava DENTRO da aba "Dados Clínicos", que por sua vez só aparece com o
campo ligado. O interruptor estava trancado dentro da porta que abre —
um funcionário cadastrado pelo RH não tinha como virar profissional de
saúde pela interface. Só entrando pelo menu da Clínica, que injeta o
default no contexto, e por isso ninguém notava.
"""
from lxml import etree

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_profissional")
class TestProfissionalNativo(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Employee = cls.env["hr.employee"]

    def _arch_form(self, **ctx):
        return etree.fromstring(
            self.Employee.with_context(**ctx).get_view(view_type="form")["arch"])

    # ── O marcador ────────────────────────────────────────────────────

    def test_marcador_visivel_sem_contexto_da_clinica(self):
        """O caso que estava quebrado: abrir um funcionário comum, pelo
        RH, e conseguir marcá-lo como profissional de saúde."""
        arch = self._arch_form()
        campos = arch.xpath("//field[@name='is_profissional_saude']")
        self.assertTrue(campos, "o marcador não existe no formulário")
        for campo in campos:
            self.assertNotIn(
                "is_profissional_saude", campo.get("invisible") or "",
                "o marcador não pode depender de si mesmo para aparecer")

    def test_marcador_fora_da_aba_que_ele_controla(self):
        """A regressão a evitar: alguém devolver o campo para dentro da
        aba condicionada a ele."""
        arch = self._arch_form()
        dentro = arch.xpath(
            "//page[@name='dados_clinicos_profissional']"
            "//field[@name='is_profissional_saude']")
        self.assertFalse(
            dentro, "o marcador voltou para dentro da aba que ele abre")

    def test_aba_clinica_condicionada_ao_marcador(self):
        arch = self._arch_form()
        paginas = arch.xpath("//page[@name='dados_clinicos_profissional']")
        self.assertTrue(paginas)
        self.assertIn("is_profissional_saude",
                      paginas[0].get("invisible") or "")

    def test_funcionario_comum_vira_profissional(self):
        """Ponta a ponta: sem contexto nenhum, o marcador liga."""
        emp = self.Employee.create({"name": "Funcionário RH"})
        self.assertFalse(emp.is_profissional_saude)
        emp.is_profissional_saude = True
        self.assertTrue(emp.is_profissional_saude)

    def test_marcar_nao_concede_acesso(self):
        """Ligar o marcador é livre porque não dá permissão nenhuma —
        quem mexe em grupos é perfil_acesso, restrito a base.group_system.
        Se isso mudar, este teste tem de mudar junto."""
        emp = self.Employee.create({"name": "Sem Perfil"})
        emp.is_profissional_saude = True
        self.assertFalse(emp.perfil_acesso)

    # ── A ação reaproveita o nativo ───────────────────────────────────

    def test_acao_nao_amarra_views_proprias(self):
        """Sem act_window.view, o Odoo resolve as views nativas do hr e
        aplica nossas heranças por cima — kanban com foto, busca por
        departamento e agrupamentos do RH continuam valendo."""
        acao = self.env.ref("gz_clinica.action_profissional")
        self.assertEqual(acao.res_model, "hr.employee")
        self.assertIn("kanban", acao.view_mode)
        amarracoes = self.env["ir.actions.act_window.view"].search(
            [("act_window_id", "=", acao.id)])
        self.assertFalse(
            amarracoes, "a ação voltou a declarar views próprias")

    def test_acao_filtra_por_marcador(self):
        acao = self.env.ref("gz_clinica.action_profissional")
        self.assertIn("is_profissional_saude", acao.domain)

    def test_lista_nativa_recebe_colunas_opcionais(self):
        """As colunas clínicas somam à lista do RH, sem substituí-la."""
        # A lista NATIVA do RH, pelo id: a base pode ter outra lista como
        # padrão (módulo de terceiros com prioridade maior) — 26/09/2026.
        arch = etree.fromstring(self.Employee.get_view(
            view_id=self.env.ref("hr.view_employee_tree").id,
            view_type="list")["arch"])
        campo = arch.xpath("//field[@name='is_profissional_saude']")
        self.assertTrue(campo, "a coluna não foi herdada na lista nativa")
        self.assertEqual(campo[0].get("optional"), "hide")
        # e as colunas nativas continuam lá
        self.assertTrue(arch.xpath("//field[@name='department_id']"))

    def test_busca_nativa_tem_o_filtro(self):
        """A mesma pergunta passa a ser possível de dentro do RH."""
        arch = etree.fromstring(
            self.Employee.get_view(view_type="search")["arch"])
        self.assertTrue(
            arch.xpath("//filter[@name='filter_profissional_saude']"))
        self.assertTrue(
            arch.xpath("//filter[@name='group_tipo_profissional']"))

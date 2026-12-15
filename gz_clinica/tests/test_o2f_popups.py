# -*- coding: utf-8 -*-
"""O2F (onda 2 do ciclo do contrato, 24/11/2026): os popups S1, S4, S9 e a tarefa do falecimento
(D9).

Pedido do dono: "inativar o dependente corta o vínculo [...] mostrar um popup 'Inativar um
dependente vai gerar tais e tais situações, deseja prosseguir? Sim/Não'".

* S1 — "Ativo" só leitura na lista; "Tirar do contrato" abre a janela com o texto do servidor
  (substituição, mensalidade, consultas, como voltar: taxa e quarentena); "Não" não grava; "Sim"
  exclui pelo caminho de sempre (evento de exclusão com o motivo).
* S4 — "Incluir de novo": a janela com taxa e substituição, ou a recusa da quarentena; "Sim" pelo
  caminho de sempre.
* S3 — o titular encerrado mostra a frase "Para voltar, faça um 'Contrato novo'".
* S9 — "Confirmar falecimento" abre antes a janela (mensagens, contrato novo, família).
* D9 — confirmar o falecimento de um titular ativo abre "Transferir ou cancelar sem multa" aos
  gestores das unidades da família; o cancelamento por falecimento é sem multa.

Todos os `test_*` (menos os marcados "guarda") falham no main 64d70ca. Etiqueta `gz_o2f`.
Rodar: --test-tags gz_o2f
"""
from datetime import timedelta

from dateutil.relativedelta import relativedelta
from lxml import etree

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase
from .test_portal_agendar import _cpf

RESUMO_D9 = "Transferir ou cancelar sem multa"


@tagged("post_install", "-at_install", "gz_o2f")
class TestO2fPopups(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.unidade = cls.env.company
        cls.unidade_b = cls.env["res.company"].create({"name": "Unidade B (o2f)"})
        for empresa in cls.unidade | cls.unidade_b:
            empresa.gz_validar_agenda_profissional = False
        cls.recepcao = new_test_user(
            cls.env, login="o2f_recepcao", groups="base.group_user,gz_clinica.group_recepcao",
            company_id=cls.unidade.id, company_ids=[cls.unidade.id, cls.unidade_b.id])
        cls.gestor = new_test_user(
            cls.env, login="o2f_gestor",
            groups="base.group_user,gz_clinica.group_gestor,base.group_partner_manager",
            company_id=cls.unidade.id, company_ids=[cls.unidade.id])
        cls.gestor_b = new_test_user(
            cls.env, login="o2f_gestor_b",
            groups="base.group_user,gz_clinica.group_gestor,base.group_partner_manager",
            company_id=cls.unidade_b.id, company_ids=[cls.unidade_b.id])
        cls.n = 0

    # ── fixtures (família COM CPF) ─────────────────────────────────────────
    def _convenio(self, quarentena=60, **plano):
        type(self).n += 1
        convenio = self.env["res.partner"].create({
            "name": "Cooperativa o2f %02d" % self.n, "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        self.env["gz.clinica.plano.comercial"].create(dict({
            "name": "Família o2f %02d" % self.n, "convenio_id": convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "proporcional", "multa_percentual": 100.0,
            "trocas_max": 2, "trocas_periodo_meses": 12,
            "quarentena_reinclusao_dias": quarentena,
            "taxa_inclusao_dependente": 25.0}, **plano))
        return convenio

    def _pessoa(self, nome):
        type(self).n += 1
        return self._gz_paciente("%s o2f %02d" % (nome, self.n), vat=_cpf(732600000 + self.n),
                                 phone="4898888%04d" % self.n,
                                 gz_nome_mae="Mãe Popup Souza", gz_nome_pai="Pai Popup Souza")

    def _familia(self, convenio, deps=1):
        titular = self.Vinculo.create({
            "paciente_id": self._pessoa("Titular").id, "convenio_id": convenio.id,
            "numero_identificacao": "UC-O2F-%02d" % self.n,
            "data_adesao": self.hoje - relativedelta(months=3)})
        titular.gz_registrar_aceite("presencial", "termo de teste (o2f)")
        dependentes = self.Vinculo
        for i in range(deps):
            dependentes |= self.Vinculo.create({
                "paciente_id": self._pessoa("Dep%s" % i).id, "convenio_id": convenio.id,
                "numero_identificacao": titular.numero_identificacao,
                "tipo_titularidade": "dependente", "titular_id": titular.paciente_id.id})
        return titular, dependentes

    def _janela(self, acao_do_botao, usuario=None):
        """Abre a janela como o botão: a ação devolvida e o assistente criado com o contexto."""
        acao = acao_do_botao
        Wizard = self.env[acao["res_model"]].with_user(usuario or self.recepcao).with_context(
            **acao["context"])
        return Wizard.create({})

    def _consulta(self, pessoa, dias=3, empresa=None):
        return self.env["gz.clinica.consulta"].sudo().create({
            "paciente_id": pessoa.id, "profissional_id": self._gz_profissional().id,
            "data_hora": fields.Datetime.now() + timedelta(days=dias), "duracao_minutos": 30,
            "company_id": (empresa or self.unidade).id})

    def _confirmar_falecimento(self, pessoa):
        pessoa._gz_registrar_falecimento(
            self.unidade._gz_hoje() - timedelta(days=1), self.gestor, self.unidade)
        pessoa._gz_confirmar_falecimento(self.gestor)
        self.assertTrue(pessoa.falecido, "cenário")

    # ── S1: a lista ─────────────────────────────────────────────────────────
    def test_s1_ativo_so_leitura_e_botoes_na_lista(self):
        arch = self.env["res.partner"].get_view(
            self.env.ref("base.view_partner_form").id, "form")["arch"]
        lista = etree.fromstring(arch).xpath("//field[@name='convenio_ids']/list")[0]
        ativo = lista.xpath("./field[@name='ativo']")[0]
        # integração O2A+O2F: `readonly="id"` = só leitura em toda linha existente (a nova é livre)
        self.assertIn(ativo.get("readonly"), ("id", "1", "True"),
                      "o interruptor 'Ativo' não pode mais desligar o vínculo calado")
        for botao in ("action_gz_tirar_do_contrato", "action_gz_incluir_de_novo",
                      "action_gz_cancelar_por_obito"):
            self.assertTrue(lista.xpath("./button[@name='%s']" % botao), botao)
        self.assertTrue(lista.xpath("./field[@name='gz_acao_dica']"), "a frase do S3")

    # ── S1: a janela ────────────────────────────────────────────────────────
    def test_s1_janela_mostra_substituicao_taxa_quarentena_e_consultas(self):
        titular, dep = self._familia(self._convenio(quarentena=60))
        self._consulta(dep.paciente_id)
        janela = self._janela(dep.with_user(self.recepcao).action_gz_tirar_do_contrato())
        texto = janela.texto
        self.assertFalse(janela.erro)
        # Q57 (correção 1 da obra 0512): a saída é pelo termo, assinado pelo titular
        self.assertIn("Gera agora o termo de exclusão de %s para %s assinar" % (
            dep.paciente_id.name, titular.paciente_id.name), texto)
        self.assertIn("só sai do contrato quando o termo estiver assinado", texto)
        self.assertIn("Conta como substituição", texto)
        self.assertIn("0 de 2 usadas nos últimos 12 meses", texto)
        self.assertIn("Mensalidade da família: R$ 54,00 → R$ 36,00", texto)
        self.assertIn("1 consulta(s) marcada(s)", texto)
        self.assertIn("taxa de inclusão de R$ 25,00", texto)
        self.assertIn("quarentena de 60 dias", texto)
        self.assertIn("Desfazer saída", texto)

    def test_s1_e_s4_sem_quarentena_nao_falam_em_quarentena(self):
        """Decisão do dono (24/11 19:09): quarentena zero nos planos — o texto não a menciona."""
        _titular, dep = self._familia(self._convenio(quarentena=0))
        saida = self._janela(dep.with_user(self.recepcao).action_gz_tirar_do_contrato())
        self.assertIn("Para voltar depois: inclusão com taxa de inclusão de R$ 25,00", saida.texto)
        self.assertIn("conta como substituição", saida.texto)
        self.assertNotIn("quarentena", saida.texto.lower())
        # Q57 (correção 1 da obra 0512): o "Sim" gera o termo; a saída é o efeito dele
        dep.with_user(self.recepcao).with_context(gz_motivo="teste").write({"ativo": False})  # Q57: a saída (o efeito do termo)
        volta = self._janela(dep.with_user(self.recepcao).action_gz_incluir_de_novo())
        self.assertFalse(volta.erro)
        self.assertNotIn("quarentena", volta.texto.lower())

    def test_s1_nao_nao_grava(self):
        _titular, dep = self._familia(self._convenio())
        antes = self.Evento.search_count([("vinculo_id", "=", dep.id)])
        janela = self._janela(dep.with_user(self.recepcao).action_gz_tirar_do_contrato())
        self.assertTrue(janela.texto)
        # "Não" = fechar a janela (special="cancel"): nada é chamado no servidor
        self.assertTrue(dep.ativo)
        self.assertEqual(self.Evento.search_count([("vinculo_id", "=", dep.id)]), antes)

    def test_s1_sim_gera_o_termo_e_ninguem_sai_antes_da_assinatura(self):
        """Q57 (correção 1 da obra 0512; antes: "o Sim exclui pelo caminho de sempre"): o "Sim"
        pede a saída pelo termo de exclusão — o dependente só sai quando o titular assinar."""
        _titular, dep = self._familia(self._convenio())
        janela = self._janela(dep.with_user(self.recepcao).action_gz_tirar_do_contrato())
        janela.motivo = "Mudou de cidade (o2f)"
        acao = janela.action_sim()
        self.assertTrue(dep.ativo, "nada muda antes da assinatura")
        self.assertFalse(self.Evento.search([("vinculo_id", "=", dep.id),
                                             ("tipo", "=", "exclusao")]))
        self.assertEqual(acao.get("res_model"), "gz.contrato", "abre o termo gerado")

    def test_s1_titular_nao_sai_por_tirar(self):
        titular, _dep = self._familia(self._convenio())
        janela = self._janela(titular.with_user(self.recepcao).action_gz_tirar_do_contrato())
        self.assertIn("Cancelar contrato", janela.erro)
        with self.assertRaises(UserError):
            janela.action_sim()
        self.assertTrue(titular.ativo)

    # ── S4: incluir de novo ─────────────────────────────────────────────────
    def test_s4_janela_e_sim_incluem_de_novo(self):
        titular, dep = self._familia(self._convenio(quarentena=0))
        dep.with_user(self.recepcao).with_context(gz_motivo="teste").write({"ativo": False})  # Q57: a saída (o efeito do termo)
        janela = self._janela(dep.with_user(self.recepcao).action_gz_incluir_de_novo())
        self.assertFalse(janela.erro)
        self.assertIn("%s volta ao contrato de %s" % (dep.paciente_id.name,
                                                      titular.paciente_id.name), janela.texto)
        self.assertIn("taxa de inclusão de R$ 25,00", janela.texto)
        self.assertIn("Conta como substituição", janela.texto)
        self.assertIn("1 de 2 usadas", janela.texto)
        janela.action_sim()
        self.assertTrue(dep.ativo)
        volta = self.Evento.search([("vinculo_id", "=", dep.id), ("tipo", "=", "inclusao")],
                                   order="id desc", limit=1)
        self.assertTrue(volta.eh_troca, "a volta no lugar de quem saiu é substituição")

    def test_s4_quarentena_recusa_na_janela_e_no_modelo(self):
        _titular, dep = self._familia(self._convenio(quarentena=60))
        dep.with_user(self.recepcao).with_context(gz_motivo="teste").write({"ativo": False})  # Q57: a saída (o efeito do termo)
        janela = self._janela(dep.with_user(self.recepcao).action_gz_incluir_de_novo())
        self.assertIn("quarentena", janela.erro)
        self.assertFalse(janela.texto)
        with self.assertRaises(UserError) as recusa:     # com o savepoint: desfaz a gravação
            janela.action_sim()
        self.assertIn("só pode voltar", str(recusa.exception))
        dep.invalidate_recordset()
        self.assertFalse(dep.ativo)

    # ── S3: titular encerrado ───────────────────────────────────────────────
    def test_s3_titular_encerrado_mostra_contrato_novo(self):
        titular, _dep = self._familia(self._convenio())
        titular.gz_cancelar_contrato("teste o2f")
        titular.invalidate_recordset()
        self.assertIn("Para voltar, faça um 'Contrato novo'", titular.gz_acao_dica)

    # ── S9: a janela antes de confirmar o falecimento ───────────────────────
    def test_s9_janela_do_falecimento_do_titular(self):
        titular, _deps = self._familia(self._convenio(), deps=2)
        pessoa = titular.paciente_id
        pessoa._gz_registrar_falecimento(
            self.unidade._gz_hoje() - timedelta(days=1), self.gestor, self.unidade)
        acao = pessoa.with_user(self.gestor).action_gz_confirmar_falecimento_previa()
        janela = self._janela(acao, usuario=self.gestor)
        self.assertIn("param em toda a rede", janela.texto)
        self.assertIn("Nenhum contrato novo para", janela.texto)
        self.assertIn("família de 2 dependente(s)", janela.texto)
        self.assertIn(RESUMO_D9, janela.texto)
        self.assertFalse(pessoa.falecido, "abrir a janela não confirma")
        janela.action_sim()
        self.assertTrue(pessoa.falecido)

    def test_s9_janela_so_do_gestor(self):
        titular, _deps = self._familia(self._convenio())
        with self.assertRaises(AccessError):
            titular.paciente_id.with_user(self.recepcao).action_gz_confirmar_falecimento_previa()

    # ── D9: a tarefa aos gestores e o cancelamento sem multa ────────────────
    def test_d9_confirmar_titular_abre_tarefa_nas_unidades_da_familia(self):
        titular, deps = self._familia(self._convenio())
        # a família é atendida também na unidade B (consulta do dependente)
        self._consulta(deps.paciente_id, empresa=self.unidade_b)
        pessoa = titular.paciente_id
        self._confirmar_falecimento(pessoa)
        tarefas = pessoa.sudo().activity_ids.filtered(lambda a: a.summary == RESUMO_D9)
        self.assertIn(self.gestor, tarefas.user_id, "gestor da unidade")
        self.assertIn(self.gestor_b, tarefas.user_id, "gestor da outra unidade da família")
        self.assertEqual(len(tarefas), len(tarefas.user_id), "uma por gestor")
        # confirmar de novo (já confirmado) não repete
        pessoa._gz_confirmar_falecimento(self.gestor)
        self.assertEqual(len(pessoa.sudo().activity_ids.filtered(
            lambda a: a.summary == RESUMO_D9)), len(tarefas))

    def test_d9_registrar_e_confirmar_tambem_abre_tarefa(self):
        titular, _deps = self._familia(self._convenio())
        pessoa = titular.paciente_id
        pessoa._gz_registrar_e_confirmar_falecimento(
            self.unidade._gz_hoje() - timedelta(days=1), self.gestor, self.unidade)
        self.assertTrue(pessoa.sudo().activity_ids.filtered(lambda a: a.summary == RESUMO_D9))

    def test_d9_guarda_dependente_nao_abre_tarefa(self):
        """Guarda (verde no main também): só o TITULAR ativo gera a tarefa."""
        _titular, deps = self._familia(self._convenio())
        pessoa = deps.paciente_id
        self._confirmar_falecimento(pessoa)
        self.assertFalse(pessoa.sudo().activity_ids.filtered(lambda a: a.summary == RESUMO_D9))

    def test_d9_cancelar_por_obito_sem_multa(self):
        titular, deps = self._familia(self._convenio())
        self.assertTrue(titular.gz_calcular_multa()[0], "premissa: há multa no cancelamento comum")
        with self.assertRaisesRegex(UserError, "não está confirmado"):
            titular.with_user(self.recepcao).gz_cancelar_por_obito()
        self._confirmar_falecimento(titular.paciente_id)
        titular.invalidate_recordset()
        janela = self._janela(titular.with_user(self.recepcao).action_gz_cancelar_por_obito())
        self.assertFalse(janela.erro)
        self.assertIn("SEM multa", janela.texto)
        self.assertIn("Saem junto", janela.texto)
        janela.action_sim()
        self.assertFalse(titular.ativo)
        self.assertFalse(deps.ativo, "a família sai junto")
        self.assertFalse(self.Evento.search_count([("vinculo_id", "=", titular.id),
                                                   ("tipo", "=", "multa")]))
        cancelamento = self.Evento.search([("vinculo_id", "=", titular.id),
                                           ("tipo", "=", "cancelamento")])
        self.assertIn("Falecimento do titular", cancelamento.motivo)

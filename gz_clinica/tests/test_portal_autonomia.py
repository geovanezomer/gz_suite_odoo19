# -*- coding: utf-8 -*-
"""Autonomia do paciente no portal.

O objetivo é reduzir chamada à recepção — mas autonomia sem limite cria
problema pior que a ligação que evita.

**Três propriedades que estes testes fixam:**

`test_nome_e_cpf_nunca_mudam` — identificam o paciente no prontuário.
Atestados e receitas já emitidos ficariam com o nome antigo. A LGPD
garante retificação, não edição silenciosa.

`test_filtro_e_por_permissao_nao_por_bloqueio` — a lista é de campos
PERMITIDOS. Campo novo no `res.partner` entra proibido por padrão;
bloquear o que se lembra deixaria passar tudo que fosse acrescentado
depois, e é assim que portal vira porta dos fundos.

`test_saida_estorna_os_pontos` — sem isso o programa de indicação
teria brecha óbvia: cadastra, ganha ponto, sai, repete (O2E: o estorno
vem na saída; o portal só pede).

**Tarefa A1 (onda 2).** A confirmação do portal passa para o selo único
(`gz_confirmada`, por `gz_marcar_confirmacao('confirmada', 'portal')`) e
`gz_confirmada_paciente` sai do modelo, com a migração post-50 levando os
valores antes de a coluna cair. A remarcação pelo portal só aceita horário
da grade única e passa por `gz_remarcar`.
"""
import importlib.util
from datetime import timedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tools.misc import file_path

from .comum import GzClinicaTestCase
from .test_portal_agendar import _cpf


@tagged("post_install", "-at_install", "gz_portal_autonomia")
class TestDadosDoPaciente(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.write({
            "gz_portal_permite_editar_contato": True,
            "gz_portal_permite_foto": True,
        })
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Autonomia", "is_paciente": True, "data_nascimento": "1985-01-01",
            "phone": "48999990000",
            "company_id": cls.env.company.id})


    def test_contato_nao_muda_pelo_portal(self):
        """Obra 0811 (Q11), o inverso do antigo `test_contato_e_livre`: celular e e-mail recebem
        os códigos e o "Esqueci a senha" — só mudam na recepção, pelo "Atualizar contato"."""
        self.paciente.gz_portal_atualizar({"phone": "48988887777",
                                           "email": "outro@example.com"})
        self.assertEqual((self.paciente.phone, self.paciente.email), ("48999990000", False))

    def test_endereco_e_livre(self):
        """Se errar, o prejudicado é ele — e corrigir é trivial."""
        self.paciente.gz_portal_atualizar({"street": "Rua Nova, 1"})
        self.assertEqual(self.paciente.street, "Rua Nova, 1")

    def test_nome_e_cpf_nunca_mudam(self):
        """**A propriedade central.**

        Identificam o paciente no prontuário. Atestado emitido ontem
        ficaria com o nome antigo, e o histórico deixaria de casar.
        """
        original = self.paciente.name
        self.paciente.gz_portal_atualizar({
            "name": "Nome Trocado", "vat": "00000000000"})
        self.assertEqual(
            self.paciente.name, original,
            "O nome não pode ser alterado pelo portal.")

    def test_filtro_e_por_permissao_nao_por_bloqueio(self):
        """Campo novo entra PROIBIDO por padrão.

        Bloquear o que se lembra deixaria passar tudo que fosse
        acrescentado depois — e é assim que portal vira porta dos
        fundos.
        """
        aplicados = self.paciente.gz_portal_atualizar({
            "street": "Rua das Acácias, 2",
            "credit_limit": 999999,      # campo real, não listado
            "campo_que_nao_existe": "x",
        })
        self.assertEqual(set(aplicados), {"street"})

    def test_desligar_a_edicao_recusa_explicando(self):
        self.company.gz_portal_permite_editar_contato = False
        with self.assertRaises(UserError) as ctx:
            self.paciente.gz_portal_atualizar({"street": "1"})
        self.assertIn("recepção", str(ctx.exception))

    def test_foto_pode_ser_desligada_separadamente(self):
        """Dado pessoal em contexto de saúde — a clínica decide."""
        self.company.gz_portal_permite_foto = False
        aplicados = self.paciente.gz_portal_atualizar({
            "street": "Rua do Sol, 3", "image_1920": b"x"})
        self.assertNotIn("image_1920", aplicados)
        self.assertIn("street", aplicados)


@tagged("post_install", "-at_install", "gz_portal_autonomia", "gz_o2e")
class TestDependentes(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.write({"gz_referral_ativo": True,
                               "gz_referral_validade_meses": 12})
        cls.titular = cls.env["res.partner"].create({
            "name": "Titular", "is_paciente": True, "data_nascimento": "1985-01-01", "vat": "529.982.247-25",
            "company_id": cls.env.company.id})
        cls.dependente = cls.env["res.partner"].create({
            "name": "Dependente", "is_paciente": True, "data_nascimento": "1985-01-01", "vat": _cpf(318220447),
            "company_id": cls.env.company.id})
        convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (autonomia)", "is_company": True,
            "is_convenio": True})
        Vinculo = cls.env["gz.clinica.paciente.convenio"]
        Vinculo.create({"paciente_id": cls.titular.id,
                        "convenio_id": convenio.id,
                        "numero_identificacao": "UC-AUT"})
        cls.vinculo_dep = Vinculo.create({
            "paciente_id": cls.dependente.id, "convenio_id": convenio.id,
            "tipo_titularidade": "dependente",
            "titular_id": cls.titular.id,
            "numero_identificacao": "UC-AUT"})
        cls.env.user.group_ids = [(4, cls.env.ref(
            "gz_clinica.group_recepcao").id)]

    # C9 (onda 2, O2E): o portal PEDE a saída — não desliga o vínculo. Os três testes antigos
    # ("desvincular" grava `ativo=False` e estorna na hora) viraram estes; o resto da O2E está em
    # `test_o2e_portal_pedido.py` (gz_clinica) e `test_o2e_portal_exclusao.py` (balcão).
    def test_pedir_saida_nao_apaga_nem_desliga(self):
        """Com histórico, o prontuário tem guarda de vinte anos; e a saída é o termo assinado."""
        self.titular.gz_portal_pedir_exclusao(self.dependente)
        self.assertTrue(
            self.dependente.exists(),
            "O cadastro permanece.")
        self.assertTrue(self.vinculo_dep.ativo, "o portal só pede: o vínculo continua ativo")
        self.assertIn(self.dependente, self.titular._gz_portal_exclusoes_pendentes())

    def test_saida_estorna_os_pontos(self):
        """**A brecha que isto fecha**: cadastra, ganha ponto,
        sai, repete. O estorno vem na SAÍDA, não no pedido."""
        indicacao = self.env["gz.clinica.indicacao"].create({
            "indicador_id": self.titular.id,
            "indicado_id": self.dependente.id,
            "tipo": "dependente"})
        indicacao.action_confirmar()
        self.titular.invalidate_recordset()
        self.assertGreater(self.titular.gz_pontos_saldo, 0)

        self.titular.gz_portal_pedir_exclusao(self.dependente)
        self.titular.invalidate_recordset()
        self.assertGreater(self.titular.gz_pontos_saldo, 0, "o pedido não estorna")
        self.titular._gz_portal_estornar_indicacoes(self.dependente)
        self.titular.invalidate_recordset()
        self.assertEqual(
            self.titular.gz_pontos_saldo, 0,
            "Os pontos da indicação têm que voltar.")

    def test_nao_pede_saida_de_dependente_alheio(self):
        estranho = self.env["res.partner"].create({
            "name": "Alheio", "is_paciente": True, "data_nascimento": "1985-01-01"})
        with self.assertRaises(UserError) as ctx:
            self.titular.gz_portal_pedir_exclusao(estranho)
        self.assertNotIn("Alheio", str(ctx.exception), "nenhum dado de quem não é da família")


@tagged("post_install", "-at_install", "gz_portal_autonomia",
        "gz_upgrade", "gz_up_a1")
class TestJanelasDeTempo(GzClinicaTestCase):
    """Autonomia com limite. Nada hardcoded."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.company.partner_id.tz = "America/Sao_Paulo"
        cls.company.write({
            "gz_validar_agenda_profissional": False,
            "gz_portal_horas_cancelamento": 24,
            "gz_portal_horas_reagendamento": 24,
            "gz_portal_max_reagendamentos": 2,
            "gz_portal_dias_antecedencia_min": 2,
            "gz_portal_dias_antecedencia_max": 90,
        })
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Janela", "is_paciente": True, "data_nascimento": "1985-01-01",
            "company_id": cls.env.company.id})
        # A remarcação pelo portal só aceita horário da GRADE (A1): o
        # profissional atende o dia todo, todos os dias.
        cls.profissional = cls.env["hr.employee"].create({
            "name": "Dr. Janela (portal)", "is_profissional_saude": True,
            "company_id": cls.company.id})
        for dia in range(7):
            cls.env["gz.clinica.profissional.disponibilidade"].create({
                "profissional_id": cls.profissional.id,
                "dia_semana": str(dia), "hora_inicio": 0.0, "hora_fim": 24.0})

    def _consulta(self, horas_a_frente=48):
        return self.Consulta.create({
            "paciente_id": self.paciente.id,
            "data_hora": fields.Datetime.add(
                fields.Datetime.now(), hours=horas_a_frente),
            "estado": "agendada",
            "profissional_id": self.profissional.id,
        })

    def _vaga(self, horas_a_frente):
        """Início (UTC) da primeira vaga da grade a partir de agora + N h."""
        alvo = fields.Datetime.add(fields.Datetime.now(), hours=horas_a_frente)
        dia = self.Consulta._gz_local(alvo, company=self.company).date()
        for offset in range(15):
            for vaga in self.Consulta.gz_horarios_disponiveis(
                    self.profissional.id, dia + timedelta(days=offset)):
                if fields.Datetime.to_datetime(vaga["inicio"]) >= alvo:
                    return vaga["inicio"]
        self.fail("Grade sem vaga depois de %s h" % horas_a_frente)

    def test_cancelar_com_antecedencia_e_permitido(self):
        pode, _m = self._consulta(48).gz_portal_pode_cancelar()
        self.assertTrue(pode)

    def test_cancelar_em_cima_da_hora_e_bloqueado(self):
        """Cancelamento duas horas antes não dá tempo de preencher a
        vaga — e é o que esvazia a agenda."""
        pode, motivo = self._consulta(2).gz_portal_pode_cancelar()
        self.assertFalse(pode)
        self.assertIn("recepção", motivo)

    def test_janela_vem_da_configuracao(self):
        """Alterar na tela muda a regra, sem deploy."""
        consulta = self._consulta(10)
        self.company.gz_portal_horas_cancelamento = 4
        pode, _m = consulta.gz_portal_pode_cancelar()
        self.assertTrue(pode, "Com janela de 4h, 10h antes é permitido.")

    def test_zero_horas_significa_sem_janela(self):
        self.company.gz_portal_horas_cancelamento = 0
        pode, _m = self._consulta(1).gz_portal_pode_cancelar()
        self.assertTrue(pode)

    def test_limite_de_reagendamentos(self):
        """Paciente que remarca cinco vezes ocupa vaga que outro
        usaria — e cada remarcação é uma agenda que ficou vazia."""
        consulta = self._consulta(72)
        consulta.gz_portal_reagendar(self._vaga(96))
        consulta.gz_portal_reagendar(self._vaga(120))
        pode, motivo = consulta.gz_portal_pode_reagendar()
        self.assertFalse(pode)
        self.assertIn("2 vez", motivo)

    def test_reagendar_mantem_a_mesma_consulta(self):
        """Criar outra perderia a informação de que houve remarcação —
        e é ela que alimenta o limite."""
        consulta = self._consulta(72)
        antes = self.Consulta.search_count([])
        nova = consulta.gz_portal_reagendar(self._vaga(96))
        self.assertEqual(self.Consulta.search_count([]), antes)
        self.assertEqual(nova, consulta)
        self.assertEqual(consulta.gz_reagendamentos, 1)
        self.assertEqual(consulta.gz_remarcacoes, 1,
                         "Pelo `gz_remarcar`: a SEQUENCE do .ics sobe.")

    def test_reagendar_zera_a_confirmacao(self):
        """Confirmou para o horário antigo — o novo precisa de nova
        confirmação."""
        consulta = self._consulta(72)
        consulta.gz_portal_confirmar_presenca()
        self.assertEqual(consulta.gz_confirmada, "confirmada")
        consulta.gz_portal_reagendar(self._vaga(96))
        self.assertFalse(consulta.gz_confirmada)
        self.assertFalse(consulta.gz_confirmada_canal)
        self.assertFalse(consulta.gz_confirmada_em)

    def test_reagendar_so_aceita_horario_da_grade(self):
        """O POST do portal não escolhe hora livre: fora da grade (hora
        torta, madrugada de um dia sem faixa) é recusado com explicação."""
        consulta = self._consulta(72)
        torta = fields.Datetime.to_datetime(self._vaga(96)) + timedelta(minutes=7)
        with self.assertRaisesRegex(UserError, "não está mais livre"):
            consulta.gz_portal_reagendar(torta)
        self.assertEqual(consulta.gz_reagendamentos, 0)

    def test_agendar_para_daqui_a_pouco_e_recusado(self):
        """A clínica não consegue preparar."""
        with self.assertRaises(ValidationError) as ctx:
            self.Consulta.gz_portal_validar_horario(
                fields.Datetime.add(fields.Datetime.now(), minutes=10))
        self.assertIn("antecedência", str(ctx.exception))

    def test_agendar_longe_demais_e_recusado(self):
        """Agenda aberta demais enche de marcação que ninguém
        confirma."""
        with self.assertRaises(ValidationError):
            self.Consulta.gz_portal_validar_horario(
                fields.Datetime.add(fields.Datetime.now(), days=200))

    def test_confirmar_presenca(self):
        """Selo único (T6): `gz_marcar_confirmacao('confirmada', 'portal')`."""
        consulta = self._consulta(48)
        consulta.gz_portal_confirmar_presenca()
        self.assertEqual(consulta.gz_confirmada, "confirmada")
        self.assertEqual(consulta.gz_confirmada_canal, "portal")
        self.assertTrue(consulta.gz_confirmada_em)

    def test_confirmar_consulta_cancelada_e_recusado(self):
        consulta = self._consulta(48)
        consulta.gz_cancelar("paciente_desmarcou", canal="portal")
        with self.assertRaisesRegex(UserError, "Só consulta agendada"):
            consulta.gz_portal_confirmar_presenca()
        self.assertFalse(consulta.gz_confirmada)


@tagged("post_install", "-at_install", "gz_portal_autonomia")
class TestSolicitacaoConvenio(GzClinicaTestCase):
    """Convênio informado pelo paciente vira SOLICITAÇÃO.

    Carteirinha errada vira glosa semanas depois, quando ninguém mais
    lembra de onde veio o número.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Sol = cls.env["gz.clinica.solicitacao.cadastro"]
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Convênio", "is_paciente": True, "data_nascimento": "1985-01-01",
            "company_id": cls.env.company.id})
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa", "is_company": True,
            "is_convenio": True, "is_cooperativa": True})
        cls.env.user.group_ids = [(4, cls.env.ref(
            "gz_clinica.group_recepcao").id)]

    def _solicitar(self, numero="UC-12345"):
        return self.Sol.create({
            "paciente_id": self.paciente.id,
            "solicitante_id": self.paciente.id,
            "tipo": "convenio",
            "convenio_id": self.convenio.id,
            "numero_identificacao": numero,
        })

    def test_solicitacao_nao_altera_o_cadastro(self):
        """Antes da conferência, é pedido — não fato."""
        self._solicitar()
        self.assertFalse(
            self.paciente.convenio_ids,
            "O convênio só entra no cadastro depois de aprovado.")

    def test_aprovar_nao_cria_o_vinculo(self):
        """Q58 (correção 1 da obra 0512; antes: "aprovar cria o vínculo"): o portal não ativa
        ninguém — o paciente recebe o caminho da adesão (termo assinado e aprovação)."""
        solicitacao = self._solicitar()
        solicitacao.action_aprovar()
        self.paciente.invalidate_recordset()
        self.assertFalse(self.paciente.convenio_ids)
        self.assertEqual(solicitacao.estado, "aprovada")
        self.assertTrue(solicitacao.message_ids.filtered(
            lambda m: self.paciente in m.partner_ids and "adesão" in (m.body or "")))

    def test_aprovar_nao_muda_vinculo_existente(self):
        """Trocar a UC não pode criar um segundo vínculo com o mesmo
        convênio — e, desde a onda 1 (P1, ODO-2), também não muda o que
        já existe: a troca da UC é do "Editar contrato" (a família
        inteira, com o termo aditivo). A aprovação avisa o caminho."""
        # Q58: o vínculo existe por outro caminho (o portal não o cria)
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": self.paciente.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-1"})
        segunda = self._solicitar("UC-2")
        with self.assertRaises(UserError) as ctx:
            segunda.action_aprovar()
        self.assertIn("Editar contrato", str(ctx.exception))
        self.assertEqual(segunda.estado, "pendente")
        self.paciente.invalidate_recordset()
        self.assertEqual(len(self.paciente.convenio_ids), 1)
        self.assertEqual(
            self.paciente.convenio_ids[0].numero_identificacao, "UC-1")
        # pedir o que já está no cadastro só se aprova
        self._solicitar("UC-1").action_aprovar()

    def test_recusar_sem_motivo_e_bloqueado(self):
        """'Recusado' sem explicação gera exatamente a ligação que a
        solicitação existia para evitar."""
        with self.assertRaises(UserError) as ctx:
            self._solicitar().action_recusar()
        self.assertIn("motivo", str(ctx.exception))

    def test_enfermagem_nao_aprova(self):
        """Conferir documento é da recepção."""
        enfermeira = self.env["res.users"].create({
            "name": "Enf Conv", "login": "gz_enf_conv",
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("gz_clinica.group_enfermagem").id])]})
        with self.assertRaises(AccessError):
            self._solicitar().with_user(enfermeira).action_aprovar()


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_a1")
class TestPortalPortaUnica(GzClinicaTestCase):
    """Portal pelas portas únicas do modelo (A1): família, cancelamento,
    confirmação — e a saída de `gz_confirmada_paciente`."""

    POST_50 = "gz_clinica/migrations/19.0.84.0.0/post-50-confirmacao_portal.py"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.env.company.write({"gz_portal_horas_cancelamento": 24,
                               "gz_validar_agenda_profissional": False})
        Partner = cls.env["res.partner"]
        cls.titular = Partner.create({
            "name": "Titular Porta Única (A1)", "is_paciente": True, "data_nascimento": "1985-01-01",
            "vat": _cpf(735000001)})
        cls.dependente = Partner.create({
            "name": "Dependente Porta Única (A1)", "is_paciente": True, "data_nascimento": "1985-01-01",
            "vat": _cpf(735000002)})
        cls.estranho = Partner.create({
            "name": "Estranho Porta Única (A1)", "is_paciente": True, "data_nascimento": "1985-01-01",
            "vat": _cpf(735000003)})
        convenio = Partner.create({
            "name": "Coop Porta Única (A1)", "is_company": True,
            "is_convenio": True})
        Vinculo = cls.env["gz.clinica.paciente.convenio"]
        Vinculo.create({"paciente_id": cls.titular.id,
                        "convenio_id": convenio.id,
                        "numero_identificacao": "UC-A1-PU"})
        cls.vinculo_dep = Vinculo.create({
            "paciente_id": cls.dependente.id, "convenio_id": convenio.id,
            "tipo_titularidade": "dependente", "titular_id": cls.titular.id,
            "numero_identificacao": "UC-A1-PU"})

    def _consulta(self, paciente=None, horas=72):
        return self.Consulta.create({
            "paciente_id": (paciente or self.titular).id,
            "data_hora": fields.Datetime.add(fields.Datetime.now(), hours=horas),
            "estado": "agendada",
            "profissional_id": self._gz_profissional().id,
        })

    def test_para_quem_e_a_familia_pela_primitiva(self):
        """Titular + dependentes com vínculo ATIVO (`_gz_vinculos_familia`).
        Vínculo desativado tira a pessoa da lista na hora."""
        self.assertEqual(self.titular._gz_portal_para_quem(),
                         self.titular | self.dependente)
        self.assertEqual(self.dependente._gz_portal_para_quem(), self.dependente,
                         "Dependente não é titular de ninguém.")
        self.vinculo_dep.ativo = False
        self.assertEqual(self.titular._gz_portal_para_quem(), self.titular)

    def test_agendar_para_terceiro_recusa_no_modelo(self):
        with self.assertRaisesRegex(AccessError, "si ou para seus dependentes"):
            self.Consulta.gz_portal_agendar(
                self.titular, self.estranho, self._gz_profissional(),
                fields.Datetime.add(fields.Datetime.now(), hours=72))

    def test_cancelar_pelo_portal_usa_gz_cancelar(self):
        consulta = self._consulta(self.dependente)
        consulta.gz_portal_cancelar("outro", "Mudei de cidade")
        self.assertEqual(consulta.estado, "cancelada")
        self.assertEqual(consulta.gz_cancelamento_motivo, "outro")
        self.assertEqual(consulta.gz_cancelamento_quem, "paciente",
                         "\"Outro\" pelo portal é do paciente.")
        self.assertEqual(consulta.gz_cancelamento_canal, "portal")
        self.assertEqual(consulta.gz_cancelamento_obs, "Mudei de cidade")

    def test_cancelar_recusa_motivo_da_clinica_e_fora_da_janela(self):
        consulta = self._consulta()
        for motivo in ("clinica_desmarcou", "erro_agendamento", "remarcar", ""):
            with self.assertRaisesRegex(UserError, "Escolha o motivo"):
                consulta.gz_portal_cancelar(motivo)
        em_cima = self._consulta(horas=3)
        with self.assertRaisesRegex(UserError, "recepção"):
            em_cima.gz_portal_cancelar("paciente_desmarcou")
        self.assertEqual(consulta.estado, "agendada")
        self.assertEqual(em_cima.estado, "agendada")

    def test_campo_antigo_saiu_do_modelo(self):
        """Um selo só (D11/D12): `gz_confirmada_paciente` não existe mais."""
        self.assertNotIn("gz_confirmada_paciente", self.Consulta._fields)

    def _post_50(self):
        spec = importlib.util.spec_from_file_location(
            "gz_a1_post_50", file_path(self.POST_50))
        modulo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modulo)
        return modulo

    def test_post_50_leva_a_confirmacao_do_portal_ao_selo_unico(self):
        """A coluna antiga existe durante a post (ela só cai no
        `_process_end`, depois de todas as post): o SQL a lê e grava
        confirmada/portal onde o selo ainda não tem resposta."""
        cr = self.env.cr
        self.env.flush_all()
        cr.execute("ALTER TABLE gz_clinica_consulta "
                   "ADD COLUMN IF NOT EXISTS gz_confirmada_paciente boolean")
        vazia, aguardando, desmarcou, sem_portal = (
            self._consulta(horas=h) for h in (72, 96, 120, 144))
        aguardando.gz_marcar_confirmacao("aguardando", "whatsapp")
        desmarcou.gz_marcar_confirmacao("desmarcou", "whatsapp")
        self.env.flush_all()
        cr.execute("UPDATE gz_clinica_consulta SET gz_confirmada_paciente = "
                   "(id IN %s) WHERE id IN %s",
                   [(vazia.id, aguardando.id, desmarcou.id),
                    (vazia.id, aguardando.id, desmarcou.id, sem_portal.id)])
        self._post_50().migrate(cr, "19.0.83.0.0")
        self.env.invalidate_all()
        for consulta in (vazia, aguardando):
            self.assertEqual(consulta.gz_confirmada, "confirmada", consulta.name)
            self.assertEqual(consulta.gz_confirmada_canal, "portal")
            self.assertTrue(consulta.gz_confirmada_em)
        self.assertEqual(desmarcou.gz_confirmada, "desmarcou",
                         "\"Avisou que não vem\" não é sobrescrito.")
        self.assertEqual(desmarcou.gz_confirmada_canal, "whatsapp")
        self.assertFalse(sem_portal.gz_confirmada)

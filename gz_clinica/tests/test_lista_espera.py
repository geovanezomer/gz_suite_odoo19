# -*- coding: utf-8 -*-
"""Lista de espera — aproveitar a vaga que cancelou.

**O buraco que isto fecha.** Quando uma consulta era cancelada, a vaga
simplesmente desaparecia: ninguém avisado, horário vazio na agenda de um
profissional que está na clínica de qualquer forma.

Numa clínica pequena é a perda mais silenciosa que existe — o custo já
foi pago (sala, recepção, profissional presente) e a receita some. E há
paciente querendo aquele horário: quem ouviu "só tem vaga em três
semanas" e foi embora.

**A propriedade central** está em `test_candidatos_saem_ordenados`: a
ordem é urgência → preferência legal → tempo de espera. Espera sozinha
seria injusta com o caso urgente; urgência sozinha faria a lista virar
fila de quem grita mais.

E em `test_casamento_e_frouxo_de_proposito`: melhor oferecer a alguém
que talvez não sirva do que deixar a vaga morrer. Quem recusa custa um
telefonema; vaga vazia custa a consulta.
"""
from datetime import datetime

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import freeze_time, tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_espera")
class TestListaEspera(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Espera = cls.env["gz.clinica.lista.espera"]
        cls.Consulta = cls.env["gz.clinica.consulta"]
        # `_gz_profissional()` e nao `search([], limit=1)`: o
        # segundo pode devolver um funcionario que NAO e
        # profissional de saude, e ai a agenda e a triagem
        # se comportam diferente do que o teste supoe.
        cls.prof = cls._gz_profissional()
        cls.outro_prof = cls.env["hr.employee"].search(
            [("id", "!=", cls.prof.id)], limit=1)
        cls.env.user.group_ids = [(4, cls.env.ref(
            "gz_clinica.group_recepcao").id)]

    def _paciente(self, nome, idade=40, telefone="48999990000"):
        hoje = fields.Date.context_today(self.Espera)
        return self.env["res.partner"].create({
            "name": nome, "is_paciente": True, "phone": telefone,
            "data_nascimento": fields.Date.subtract(
                hoje, years=idade),
        })

    def _espera(self, nome, **extra):
        return self.Espera.create(dict({
            "paciente_id": self._paciente(nome).id,
        }, **extra))

    def _vaga(self, estado="cancelada", quando=None):
        return self.Consulta.create({
            "paciente_id": self._paciente("Cancelou").id,
            "profissional_id": self.prof.id if self.prof else False,
            "data_hora": quando or fields.Datetime.now(),
            "duracao_minutos": 30,
            "estado": estado,
        })

    # ── A ordem de prioridade ─────────────────────────────────────────

    def test_candidatos_saem_ordenados(self):
        """Urgência → preferência legal → tempo de espera.

        É a ordem em que a recepção deve ligar, e a lista chega assim.
        """
        self._espera("Normal antigo")
        self._espera("Idoso", paciente_id=self._paciente("Idoso", 70).id)
        urgente = self._espera("Urgente", urgencia="2")

        vaga = self._vaga()
        candidatos = self.Espera.gz_candidatos_para_vaga(vaga)
        self.assertTrue(candidatos)
        self.assertEqual(
            candidatos[0], urgente,
            "Urgente vem primeiro — antes de preferencial e de quem "
            "espera há mais tempo.")

    def test_idoso_e_marcado_como_preferencial(self):
        """Lei 10.048/2000. Calculado pela idade, e ajustável — gestação
        e deficiência não estão no cadastro."""
        espera = self.Espera.create({
            "paciente_id": self._paciente("Setenta", 70).id})
        self.assertTrue(espera.preferencial)

    def test_adulto_nao_e_preferencial_por_padrao(self):
        espera = self.Espera.create({
            "paciente_id": self._paciente("Quarenta", 40).id})
        self.assertFalse(espera.preferencial)

    def test_preferencial_pode_ser_marcado_a_mao(self):
        """Gestante de 25 anos é preferencial e a idade não diz isso."""
        espera = self.Espera.create({
            "paciente_id": self._paciente("Gestante", 25).id,
            "preferencial": True})
        self.assertTrue(espera.preferencial)

    # ── O casamento com a vaga ────────────────────────────────────────

    def test_casamento_e_frouxo_de_proposito(self):
        """Quem não pediu profissional específico serve para qualquer
        vaga — melhor oferecer a quem talvez não sirva do que deixar o
        horário morrer."""
        self._espera("Sem preferência")
        candidatos = self.Espera.gz_candidatos_para_vaga(self._vaga())
        self.assertTrue(candidatos)

    def test_quem_aceita_outro_profissional_entra(self):
        if not self.outro_prof or self.outro_prof == self.prof:
            self.skipTest("Base com um profissional só.")
        self._espera("Flexível",
                     profissional_id=self.outro_prof.id,
                     aceita_qualquer_profissional=True)
        candidatos = self.Espera.gz_candidatos_para_vaga(self._vaga())
        self.assertTrue(candidatos)

    def test_quem_quer_outro_profissional_e_nao_aceita_fica_fora(self):
        if not self.outro_prof or self.outro_prof == self.prof:
            self.skipTest("Base com um profissional só.")
        self._espera("Exigente",
                     profissional_id=self.outro_prof.id,
                     aceita_qualquer_profissional=False)
        candidatos = self.Espera.gz_candidatos_para_vaga(self._vaga())
        self.assertFalse(candidatos)

    def test_disponibilidade_de_manha_nao_pega_vaga_da_tarde(self):
        self._espera("Só manhã", disponibilidade="manha")
        tarde = fields.Datetime.to_datetime(
            "%s 18:00:00" % fields.Date.context_today(self.Espera))
        candidatos = self.Espera.gz_candidatos_para_vaga(
            self._vaga(quando=tarde))
        self.assertFalse(candidatos)

    def _verificar_expirada_nao_e_oferecida(self):
        vaga = self._vaga()
        # o "hoje" da FILIAL da vaga (o que `gz_candidatos_para_vaga` usa), não o
        # `context_today` do usuário sem fuso (dia UTC): depois das 21h de Brasília o
        # "ontem" do teste era o "hoje" da filial — prazo até hoje ainda vale.
        hoje = vaga.company_id._gz_hoje()
        self._espera("Vencido",
                     data_limite=fields.Date.subtract(hoje, days=1))
        candidatos = self.Espera.gz_candidatos_para_vaga(vaga)
        self.assertFalse(candidatos)

    def test_espera_expirada_nao_e_oferecida(self):
        """Lista que acumula quem já resolveu em outro lugar faz a
        recepção ligar à toa — e parar de usar a lista."""
        self._verificar_expirada_nao_e_oferecida()

    def test_espera_expirada_dos_dois_lados_do_fuso(self):
        """12h e 22h de Brasília (às 22h o dia UTC já é o seguinte)."""
        for instante in (datetime(2026, 10, 30, 15, 0, 0),
                         datetime(2026, 10, 31, 1, 0, 0)):
            with self.subTest(instante=instante), freeze_time(instante):
                self._verificar_expirada_nao_e_oferecida()

    def test_quem_ja_agendou_sai_da_lista(self):
        self._espera("Já foi", estado="agendado")
        candidatos = self.Espera.gz_candidatos_para_vaga(self._vaga())
        self.assertFalse(candidatos)

    # ── Converter em consulta ─────────────────────────────────────────

    def test_agendar_cria_consulta_no_horario_da_vaga(self):
        """Dois cliques em vez de sair, abrir a agenda e voltar."""
        vaga = self._vaga()
        espera = self._espera("Vai ocupar")
        espera.with_context(
            gz_vaga_consulta_id=vaga.id).action_agendar_nesta_vaga()
        self.assertEqual(espera.estado, "agendado")
        self.assertTrue(espera.consulta_id)
        self.assertEqual(espera.consulta_id.data_hora, vaga.data_hora)

    def test_agendar_sem_vaga_no_contexto_e_recusado(self):
        espera = self._espera("Sem vaga")
        with self.assertRaises(UserError) as ctx:
            espera.action_agendar_nesta_vaga()
        self.assertIn("Nenhuma vaga", str(ctx.exception))

    def test_a_consulta_nova_registra_a_origem(self):
        """Permite medir se a lista funciona — sem isso, ninguém sabe
        quantas vagas foram salvas."""
        vaga = self._vaga()
        espera = self._espera("Origem")
        espera.with_context(
            gz_vaga_consulta_id=vaga.id).action_agendar_nesta_vaga()
        corpo = " ".join(espera.consulta_id.message_ids.mapped("body"))
        self.assertIn("lista de espera", corpo.lower())

    # ── Contato ───────────────────────────────────────────────────────

    def test_contato_conta_tentativas(self):
        """Três ligações sem resposta é sinal de telefone trocado —
        continuar tentando consome a recepção."""
        espera = self._espera("Não atende")
        for _i in range(3):
            espera.action_registrar_contato()
        self.assertEqual(espera.tentativas_contato, 3)
        corpo = " ".join(espera.message_ids.mapped("body"))
        self.assertIn("Três tentativas", corpo)

    # ── Oferecer a vaga ───────────────────────────────────────────────

    def test_oferecer_so_vale_para_cancelada(self):
        """Consulta agendada não tem vaga a oferecer."""
        agendada = self._vaga(estado="agendada")
        with self.assertRaises(UserError) as ctx:
            agendada.action_gz_oferecer_vaga()
        self.assertIn("cancelada", str(ctx.exception))

    def test_sem_candidatos_explica_o_que_fazer(self):
        """Erro que só recusa obriga a adivinhar."""
        with self.assertRaises(UserError) as ctx:
            self._vaga().action_gz_oferecer_vaga()
        self.assertIn("disponibilidade mais restrita", str(ctx.exception))

    def test_contador_so_calcula_para_cancelada(self):
        """Calcular para toda consulta faria uma busca por linha na
        listagem de agenda — a tela mais aberta do módulo."""
        self._espera("Alguém")
        agendada = self._vaga(estado="agendada")
        self.assertEqual(agendada.gz_candidatos_espera, 0)

    def test_enfermagem_nao_agenda(self):
        """Agendar é da recepção."""
        enfermeira = self.env["res.users"].create({
            "name": "Enf Espera", "login": "gz_enf_espera",
            "group_ids": [(6, 0, [
                self.env.ref("base.group_user").id,
                self.env.ref("gz_clinica.group_enfermagem").id])],
        })
        espera = self._espera("Qualquer")
        with self.assertRaises(AccessError):
            espera.with_user(enfermeira).action_agendar_nesta_vaga()


# ══════════════════════════════════════════════════════════════════════
# Upgrade clínico, tarefa T3 (12/10/2026): a consulta que nasce da lista
# de espera registra o canal, para medir quantas vagas a lista salva.
# ══════════════════════════════════════════════════════════════════════
@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t3")
class TestListaEsperaCanalT3(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.gz_validar_agenda_profissional = False
        cls.env.user.group_ids = [(4, cls.env.ref(
            "gz_clinica.group_recepcao").id)]
        cls.prof = cls._gz_profissional()

    def test_consulta_da_lista_de_espera_tem_canal_lista_espera(self):
        vaga = self.env["gz.clinica.consulta"].create({
            "paciente_id": self._gz_paciente("Cancelou (T3)").id,
            "profissional_id": self.prof.id,
            "data_hora": fields.Datetime.add(fields.Datetime.now(), days=2),
            "estado": "cancelada",
        })
        espera = self.env["gz.clinica.lista.espera"].create({
            "paciente_id": self._gz_paciente("Esperava (T3)").id})
        espera.with_context(
            gz_vaga_consulta_id=vaga.id).action_agendar_nesta_vaga()
        self.assertEqual(espera.consulta_id.gz_canal, "lista_espera")
        self.assertEqual(espera.consulta_id.data_hora, vaga.data_hora)

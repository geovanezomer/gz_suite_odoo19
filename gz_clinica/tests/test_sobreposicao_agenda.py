# -*- coding: utf-8 -*-
"""Duplo aviso de sobreposição de agenda.

O sistema já avisava sobre PROFISSIONAL sobreposto. Faltava o
CONSULTÓRIO — e os dois têm naturezas diferentes:

**Profissional** sobreposto é decisão clínica corriqueira: encaixe,
retorno rápido, avaliação de dois minutos. O sistema informa e o humano
decide, sem pedir confirmação. Pedir a cada encaixe treinaria a equipe
a clicar "sim" sem ler.

**Consultório** sobreposto é fato físico. Dois pacientes se encontram na
porta, o segundo espera, e o atraso acumula pelo resto do dia. Por isso
exige confirmação explícita, com registro de quem autorizou.

Os dois momentos do aviso
-------------------------
1. **Ao escolher** (onchange) — chega enquanto ainda é barato mudar, com
   o seletor aberto. Não bloqueia.
2. **Ao salvar** (constraint) — pega o que o onchange não pega:
   importação de planilha, API, edição em lista, arrastar no calendário.
"""
from datetime import timedelta

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_agenda")
class TestSobreposicaoAgenda(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.sala = cls.env["gz.clinica.consultorio"].create(
            {"name": "Sala 1"})
        cls.medico_b = cls.env["hr.employee"].create(
            {"name": "Dr. Sala B", "is_profissional_saude": True})
        cls.sala_coletiva = cls.env["gz.clinica.consultorio"].create(
            {"name": "Sala de Curativo", "permite_simultaneo": True})
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente A", "is_paciente": True})
        cls.paciente_b = cls.env["res.partner"].create(
            {"name": "Paciente B", "is_paciente": True})
        cls.quando = fields.Datetime.add(fields.Datetime.now(), days=2)
        # profissional_id é required=True. Sem ele, os DEZ testes desta
        # classe morriam com NotNullViolation antes de chegar à
        # verificação — a suíte inteira da sobreposição de consultório
        # nunca tinha rodado.
        cls.medico_padrao = cls.env["hr.employee"].create(
            {"name": "Dr. Sala", "is_profissional_saude": True})

    def _consulta(self, paciente=None, sala=None, quando=None, **extra):
        """Consulta no horário PADRÃO da classe, salvo indicação.

        Sem contador de sequência aqui, ao contrário das outras suítes.
        A razão é o propósito desta: quase todo teste daqui cria duas
        consultas no MESMO horário de propósito, para verificar a
        detecção de conflito.

        Uma tentativa anterior acrescentou o contador — como em
        test_avaliacao, onde a colisão era acidental — e quebrou quatro
        testes de uma vez: a segunda consulta passava a ficar uma hora
        adiante e o conflito deixava de existir.

        Onde a colisão atrapalha, o teste passa 'quando' explícito.
        """
        vals = {
            "paciente_id": (paciente or self.paciente).id,
            "profissional_id": self.medico_padrao.id,
            "data_hora": quando or self.quando,
            "duracao_minutos": 30,
        }
        if sala is not False:
            vals["consultorio_id"] = (sala or self.sala).id
        vals.update(extra)
        return self.Consulta.create(vals)

    # ── A detecção ────────────────────────────────────────────────────

    def test_detecta_sala_ocupada(self):
        primeira = self._consulta()
        segunda = self.Consulta.new({
            "paciente_id": self.paciente_b.id,
            "consultorio_id": self.sala.id,
            "data_hora": self.quando,
            "duracao_minutos": 30,
        })
        self.assertIn(primeira, segunda._gz_conflitos_consultorio())

    def test_horarios_que_nao_colidem(self):
        self._consulta()
        longe = self.Consulta.new({
            "paciente_id": self.paciente_b.id,
            "consultorio_id": self.sala.id,
            "data_hora": fields.Datetime.add(self.quando, hours=3),
            "duracao_minutos": 30,
        })
        self.assertFalse(longe._gz_conflitos_consultorio())

    def test_sala_coletiva_nao_conflita(self):
        """Curativo, coleta e vacina comportam vários ao mesmo tempo.

        Cobrar exclusividade nessas salas seria alarme falso diário — o
        caminho mais curto para a equipe ignorar o aviso de verdade.
        """
        self._consulta(sala=self.sala_coletiva)
        outra = self.Consulta.new({
            "paciente_id": self.paciente_b.id,
            "consultorio_id": self.sala_coletiva.id,
            "data_hora": self.quando,
            "duracao_minutos": 30,
        })
        self.assertFalse(outra._gz_conflitos_consultorio())

    def test_intervalo_de_limpeza_estende_a_janela(self):
        """Sem considerar a higienização, duas consultas coladas
        parecem viáveis e a segunda começa atrasada."""
        self.sala.duracao_limpeza_minutos = 15
        self._consulta()
        # começa 5 min depois do fim da primeira — dentro do intervalo
        colada = self.Consulta.new({
            "paciente_id": self.paciente_b.id,
            "consultorio_id": self.sala.id,
            "data_hora": fields.Datetime.add(self.quando, minutes=35),
            "duracao_minutos": 30,
        })
        self.assertTrue(colada._gz_conflitos_consultorio())

    def test_cancelada_libera_a_sala(self):
        primeira = self._consulta()
        primeira.estado = "cancelada"
        outra = self.Consulta.new({
            "paciente_id": self.paciente_b.id,
            "consultorio_id": self.sala.id,
            "data_hora": self.quando,
            "duracao_minutos": 30,
        })
        self.assertFalse(outra._gz_conflitos_consultorio())

    def test_sem_consultorio_nao_verifica(self):
        """Nem toda consulta ocupa sala — teleatendimento, por exemplo."""
        self._consulta(sala=False)
        # Horário distinto: este teste verifica que consulta SEM sala
        # não entra na checagem de consultório. Colidir no horário
        # traria a validação de profissional, que é outra regra.
        outra = self._consulta(
            paciente=self.paciente_b, sala=False,
            quando=fields.Datetime.add(self.quando, hours=3))
        self.assertTrue(outra.id)

    # ── O segundo aviso ───────────────────────────────────────────────

    def test_salvar_sobre_sala_ocupada_exige_confirmacao(self):
        self._consulta()
        with self.assertRaises(ValidationError):
            self._consulta(paciente=self.paciente_b)

    def test_autorizacao_libera_o_salvamento(self):
        """A trava é o campo, não a mensagem: quem decide, passa.

        Impedir de vez empurraria a recepção a agendar por fora do
        sistema — e agenda que não reflete a realidade é pior que sala
        dividida.

        PROFISSIONAIS DIFERENTES de propósito. O que se autoriza aqui é
        a SALA compartilhada; dois atendimentos do mesmo médico no mesmo
        instante são proibidos por regra separada e deliberada
        (_check_conflito_profissional), documentada no cabeçalho de
        consulta_agenda.py: "encaixe não clona o médico".
        """
        self._consulta()
        segunda = self._consulta(paciente=self.paciente_b,
                                 profissional_id=self.medico_b.id,
                                 gz_sobreposicao_ok=True)
        self.assertTrue(segunda.id)

    def test_autorizacao_registra_quem_foi(self):
        """O que interessa quando alguém pergunta por que dois pacientes
        estavam na mesma sala."""
        self._consulta()
        segunda = self._consulta(paciente=self.paciente_b,
                                 profissional_id=self.medico_b.id,
                                 gz_sobreposicao_ok=True)
        segunda.write({"gz_sobreposicao_ok": True})
        self.assertEqual(segunda.gz_sobreposicao_por, self.env.user)

    def test_profissional_sobreposto_bloqueia(self):
        """Dois atendimentos do MESMO médico no mesmo instante: proibido.

        Este teste verificava o oposto — que não bloqueava — porque eu
        havia proposto tratar sobreposição de profissional como aviso.
        A regra vigente, anterior e deliberada, diz outra coisa, e o
        cabeçalho de consulta_agenda.py explica por quê:

            "Encaixe existe pra flexibilizar o HORÁRIO de um
             profissional que está na clínica — não pra clonar o médico
             nem pra teletransportá-lo de volta das férias."

        Faz sentido: sala compartilhada é constrangimento; médico em dois
        lugares ao mesmo tempo é registro que não corresponde ao que
        aconteceu.
        """
        prof = self.env["hr.employee"].create({
            "name": "Dra. Teste", "is_profissional_saude": True})
        self._consulta(profissional_id=prof.id, sala=False)
        with self.assertRaises(ValidationError):
            self._consulta(paciente=self.paciente_b,
                           profissional_id=prof.id, sala=False,
                           gz_sobreposicao_ok=True)

    # ── O primeiro aviso ──────────────────────────────────────────────

    def test_onchange_avisa_sem_bloquear(self):
        self._consulta()
        nova = self.Consulta.new({
            "paciente_id": self.paciente_b.id,
            "consultorio_id": self.sala.id,
            "data_hora": self.quando,
            "duracao_minutos": 30,
        })
        aviso = nova._onchange_verificar_conflito_agenda()
        self.assertTrue(aviso and aviso.get("warning"))
        self.assertIn("consultório",
                      aviso["warning"]["message"].lower())

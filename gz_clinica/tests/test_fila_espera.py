# -*- coding: utf-8 -*-
"""Tempo de espera, prioridade clínica e posição na fila.

**Os achados da varredura da Sala de Espera**, corrigidos em
30/08/2026:

1. `hora_entrada_fila` e `hora_chamada` estavam gravados, e a diferença
   entre os dois nunca era calculada. O setor onde o tempo É o serviço
   não sabia responder quanto alguém está esperando.

2. A triagem detectava PA 190/120, escrevia o alerta, e a fila
   ignorava. A ordem era `is_preferencial desc` — gestante e idoso,
   não risco clínico.

Os limiares (20 e 40 minutos) vieram de pesquisa: pacientes consideram
aceitável esperar de 15 a 30 minutos após o horário marcado. O amarelo
antes do limite dá à recepção tempo de agir, não só de constatar.
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_fila_espera")
class TestFilaEspera(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.Fila = cls.env["gz.clinica.fila"]
        cls.prof = cls.env["hr.employee"].create(
            {"name": "Prof Fila (teste)"})
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].search([], limit=1) or \
            cls.env["gz.clinica.tipo.consulta"].create(
                {"name": "Tipo Fila (teste)"})

    #: Contador de horário — a constraint de sobreposição de agenda é
    #: real e está certa: o profissional não atende dois ao mesmo
    #: tempo. Sem isto, a segunda consulta de teste é recusada.
    _gz_slot = 0

    def _gz_proximo_horario(self):
        """Um horário livre a cada chamada.

        Uma hora de intervalo: mais que qualquer duração de consulta
        que a clínica pratica, então não há sobreposição possível.
        """
        type(self)._gz_slot += 1
        return fields.Datetime.now() + timedelta(hours=self._gz_slot)

    def _consulta(self, nome="Paciente Fila (teste)"):
        paciente = self.env["res.partner"].create(
            {"name": nome, "is_paciente": True})
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": paciente.id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "estado": "sala_espera",
            "data_hora": self._gz_proximo_horario(),
            "company_id": self.empresa.id,
        })

    def _fila(self, consulta, minutos_atras=0, etapa="triagem"):
        entrada = self.Fila.create({
            "consulta_id": consulta.id, "etapa": etapa})
        if minutos_atras:
            entrada.hora_entrada_fila = (
                fields.Datetime.now() - timedelta(minutes=minutos_atras))
            entrada.invalidate_recordset()
        return entrada

    # ══════════════════════════════════════════════════════════════════
    # Tempo de espera
    # ══════════════════════════════════════════════════════════════════
    def test_conta_o_tempo_desde_a_entrada(self):
        """A regressão exata. Antes, os dois carimbos existiam e a
        diferença nunca era calculada."""
        entrada = self._fila(self._consulta(), minutos_atras=25)
        self.assertGreaterEqual(entrada.tempo_espera_min, 24)
        self.assertLessEqual(entrada.tempo_espera_min, 26)

    def test_amarelo_acima_de_20(self):
        entrada = self._fila(self._consulta(), minutos_atras=25)
        self.assertEqual(entrada.nivel_espera, "alerta")

    def test_vermelho_acima_de_40(self):
        entrada = self._fila(self._consulta(), minutos_atras=45)
        self.assertEqual(entrada.nivel_espera, "critico")

    def test_no_prazo_abaixo_do_alerta(self):
        entrada = self._fila(self._consulta(), minutos_atras=10)
        self.assertEqual(entrada.nivel_espera, "ok")

    def test_limiares_sao_configuraveis(self):
        """A pesquisa deu o padrão; a clínica ajusta se precisar."""
        self.empresa.gz_espera_alerta_min = 5
        entrada = self._fila(self._consulta(), minutos_atras=10)
        entrada.invalidate_recordset()
        self.assertEqual(entrada.nivel_espera, "alerta")
        self.empresa.gz_espera_alerta_min = 20

    def test_chamado_congela_o_tempo(self):
        """Dois campos e não um.

        O primeiro responde "quem está esperando demais AGORA"; o
        segundo, "qual foi a espera média em julho". Um campo só não
        faz as duas coisas.
        """
        entrada = self._fila(self._consulta(), minutos_atras=30)
        entrada.hora_chamada = fields.Datetime.now()
        entrada.invalidate_recordset()
        self.assertEqual(entrada.tempo_espera_min, 0)
        self.assertGreaterEqual(entrada.tempo_esperado_min, 29)

    def test_tempo_esperado_e_armazenado(self):
        """Armazenado porque é o que permite relatório histórico —
        compute não armazenado não agrega em pivot."""
        campo = self.Fila._fields["tempo_esperado_min"]
        self.assertTrue(campo.store)
        self.assertFalse(self.Fila._fields["tempo_espera_min"].store)

    # ══════════════════════════════════════════════════════════════════
    # Prioridade clínica
    # ══════════════════════════════════════════════════════════════════
    def test_alerta_clinico_NAO_reordena(self):
        """**Decisão de 30/08/2026, e o teste guardava a regra
        revogada.**

        A primeira versão dava peso ao alerta clínico. Quem opera
        corrigiu: a fila reordena por preferência LEGAL — gestante,
        idoso, PCD —, não por risco clínico. A clínica não atende
        urgências.

        O alerta continua VISÍVEL na fila e na consulta. Sinalizar não
        é reordenar.
        """
        c_alerta = self._consulta("Com alerta (teste)")
        c_pref = self._consulta("Preferencial (teste)")
        c_alerta.triagem_tem_alerta = True
        c_pref.is_preferencial = True

        f_alerta = self._fila(c_alerta)
        f_pref = self._fila(c_pref)
        f_alerta.invalidate_recordset()
        f_pref.invalidate_recordset()
        # O preferencial vem na frente; o alerta não muda a ordem.
        self.assertGreater(f_pref.prioridade, f_alerta.prioridade)
        self.assertEqual(f_alerta.prioridade, 0)

    def test_preferencial_pesa_mais_que_ordem_de_chegada(self):
        c_pref = self._consulta("Pref chegada (teste)")
        c_comum = self._consulta("Comum (teste)")
        c_pref.is_preferencial = True
        f_pref = self._fila(c_pref)
        f_comum = self._fila(c_comum, minutos_atras=30)
        f_pref.invalidate_recordset()
        self.assertGreater(f_pref.prioridade, f_comum.prioridade)

    def test_peso_deixa_espaco_para_novo_nivel(self):
        """10 para o preferencial, não 1.

        O intervalo permite encaixar um nível acima ou entre os dois
        sem renumerar o resto — se um dia a operação decidir que existe
        algo mais urgente que a preferência legal.

        **O alerta clínico NÃO soma**: a versão anterior esperava 30
        (20 do alerta + 10 do preferencial), e a decisão de 30/08/2026
        removeu o peso do alerta.
        """
        c = self._consulta("Ambos (teste)")
        c.triagem_tem_alerta = True
        c.is_preferencial = True
        f = self._fila(c)
        f.invalidate_recordset()
        self.assertEqual(f.prioridade, 10)

    def test_chamar_registra_o_autor(self):
        """"Ninguém me chamou" passa a ter resposta."""
        # **A sequência inteira do fluxo.**
        #
        # `action_chamar` na etapa `triagem` chama
        # `action_iniciar_triagem`, que exige a consulta JÁ CHAMADA —
        # o paciente é chamado da sala de espera e só então entra na
        # triagem.
        #
        # Duas versões deste teste falharam por pular etapa. A máquina
        # de estados está certa: ela recusa exatamente o que não pode
        # acontecer na clínica.
        # `sala_espera` → `aguardando_triagem` → `em_triagem`.
        #
        # `action_chamar_paciente` leva a `em_atendimento`, que é o
        # ramo do CONSULTÓRIO — outro caminho da máquina. Para a
        # triagem o passo é `action_chamar_para_triagem`.
        #
        # Três versões deste teste erraram a sequência. A máquina está
        # certa: são dois fluxos distintos, e ela não deixa misturar.
        consulta = self._consulta()
        consulta.action_fazer_checkin()
        consulta.action_chamar_para_triagem()
        entrada = self._fila(consulta)
        entrada.action_chamar()
        self.assertEqual(entrada.chamado_por_id, self.env.user)

    # ══════════════════════════════════════════════════════════════════
    # Posição na fila (portal)
    # ══════════════════════════════════════════════════════════════════
    def test_posicao_respeita_a_prioridade(self):
        """O associado vê o número REAL.

        Contar por hora de chegada mostraria uma posição que o sistema
        não vai cumprir — e ele veria o número subir.
        """
        primeiro = self._consulta("Chegou antes (teste)")
        self._fila(primeiro, minutos_atras=30)
        prioritario = self._consulta("Com risco (teste)")
        # `is_preferencial`, não `triagem_tem_alerta`: o alerta deixou
        # de reordenar em 30/08/2026 — sinalizar não é reordenar.
        prioritario.is_preferencial = True
        self._fila(prioritario)

        pos_prio = self.Fila.gz_posicao_na_fila(prioritario)
        pos_antes = self.Fila.gz_posicao_na_fila(primeiro)
        self.assertLess(pos_prio["posicao"], pos_antes["posicao"])

    def test_proximo_tem_zero_na_frente(self):
        """**Limpa a fila antes.** Outros casos da mesma classe deixam
        entradas, e o contador soma todas — o teste media o resíduo,
        não o comportamento."""
        self.Fila.search([("hora_chamada", "=", False)]).unlink()
        c = self._consulta()
        self._fila(c)
        self.assertEqual(self.Fila.gz_posicao_na_fila(c)["a_frente"], 0)

    def test_ja_chamado_devolve_none(self):
        """A tela não deve mostrar "posição 0", que sugere que já foi
        chamado sem dizer isso."""
        c = self._consulta()
        entrada = self._fila(c)
        entrada.hora_chamada = fields.Datetime.now()
        self.assertIsNone(self.Fila.gz_posicao_na_fila(c))

    def test_sem_fila_devolve_none(self):
        self.assertIsNone(self.Fila.gz_posicao_na_fila(self._consulta()))

    def test_consulta_espelha_o_tempo_da_fila(self):
        """A tela que a recepção usa lista CONSULTA, não FILA.

        Sem o espelho, o tempo existiria só na tela que ninguém abre.
        """
        c = self._consulta()
        self._fila(c, minutos_atras=25)
        c.invalidate_recordset()
        self.assertGreaterEqual(c.gz_espera_min, 24)
        self.assertEqual(c.gz_espera_nivel, "alerta")

# -*- coding: utf-8 -*-
"""Validação dos sinais vitais, tempo de triagem e série histórica.

**Os achados da varredura da Triagem**, corrigidos em 30/08/2026.

E uma CORREÇÃO de rumo na mesma sessão: a fila havia sido feita para
reordenar por risco clínico. Está errado — a clínica não atende
urgência, e a decisão de quem opera foi clara:

> "Reordena se é idoso, gestante, PCD. As classificações e riscos ficam
> no prontuário da triagem e aparecem na consulta."

Sinalizar é informar quem atende. Reordenar seria assumir um papel que
a clínica não tem.
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import ValidationError


@tagged("post_install", "-at_install", "gz_triagem_qualidade")
class TestTriagemQualidade(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Triagem (teste)", "is_paciente": True})
        cls.prof = cls.env["hr.employee"].create(
            {"name": "Enf Triagem (teste)"})
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].search([], limit=1) or \
            cls.env["gz.clinica.tipo.consulta"].create(
                {"name": "Tipo Triagem (teste)"})

    #: Contador de horário, para as consultas de teste não
    #: colidirem.
    #:
    #: A constraint de sobreposição de agenda é REAL e está certa — o
    #: profissional não atende dois ao mesmo tempo. Os testes criavam
    #: várias consultas com `Datetime.now()`, todas no mesmo instante,
    #: e a constraint recusava a partir da segunda.
    _gz_slot = 0

    def _gz_proximo_horario(self):
        """Um horário livre a cada chamada.

        Uma hora de intervalo: mais que qualquer duração de consulta
        que a clínica pratica, então não há sobreposição possível.
        """
        type(self)._gz_slot += 1
        return fields.Datetime.now() + timedelta(hours=self._gz_slot)

    def _consulta(self):
        """A triagem exige consulta — `consulta_id` é `required`.

        Descoberto ao rodar a suíte em 30/08/2026: 32 casos falhavam
        com `NotNullViolation`. O teste criava a triagem solta, e o
        modelo nunca permitiu isso.
        """
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": self._gz_proximo_horario(),
        })

    def _triagem(self, **vals):
        base = {
            "paciente_id": self.paciente.id,
            "consulta_id": self._consulta().id,
        }
        base.update(vals)
        return self.env["gz.clinica.triagem"].create(base)

    # ══════════════════════════════════════════════════════════════════
    # Validação — a plausibilidade, não a normalidade
    # ══════════════════════════════════════════════════════════════════
    def test_temperatura_absurda_e_recusada(self):
        """365 °C era aceito e disparava "febre alta"."""
        with self.assertRaises(ValidationError):
            self._triagem(temperatura=365.0)

    def test_temperatura_baixa_demais_e_recusada(self):
        """3,7 não disparava nada: a regra de hipotermia exigia
        `> 0 and < 35.5`, e 3,7 satisfazia as duas sem ser plausível."""
        with self.assertRaises(ValidationError):
            self._triagem(temperatura=3.7)

    def test_pressao_absurda_e_recusada(self):
        with self.assertRaises(ValidationError):
            self._triagem(pressao_sistolica=1900)

    def test_caso_extremo_REAL_passa(self):
        """A faixa é de plausibilidade, não de normalidade.

        PA sistólica de 240 é crise hipertensiva documentada. Recusar
        seria recusar o caso que mais precisa de registro.
        """
        t = self._triagem(pressao_sistolica=240, pressao_diastolica=130)
        self.assertTrue(t.exists())

    def test_hipotermia_grave_passa(self):
        """Temperatura de 28 °C é hipotermia sobrevivível."""
        self.assertTrue(self._triagem(temperatura=28.0).exists())

    def test_pressao_invertida_e_recusada(self):
        """O erro de digitação mais comum na aferição.

        Passa por qualquer faixa, porque os dois números são
        plausíveis isoladamente.
        """
        with self.assertRaises(ValidationError):
            self._triagem(pressao_sistolica=80, pressao_diastolica=120)

    def test_vazio_passa(self):
        """Zero e vazio são "não aferido".

        Obrigar a aferir tudo faria o enfermeiro inventar número — pior
        que campo vazio.
        """
        self.assertTrue(self._triagem().exists())

    def test_saturacao_acima_de_100_e_recusada(self):
        with self.assertRaises(ValidationError):
            self._triagem(saturacao_o2=140)

    # ══════════════════════════════════════════════════════════════════
    # Tempo de triagem
    # ══════════════════════════════════════════════════════════════════
    def test_duracao_zero_enquanto_nao_termina(self):
        self.assertEqual(self._triagem().duracao_min, 0)

    def test_duracao_calculada_ao_concluir(self):
        t = self._triagem()
        t.data_hora = fields.Datetime.now() - timedelta(minutes=12)
        t.hora_fim = fields.Datetime.now()
        t.invalidate_recordset(["duracao_min"])
        self.assertGreaterEqual(t.duracao_min, 11)

    def test_duracao_e_armazenada(self):
        """A pergunta é histórica: "a triagem demora mais que no mês
        passado?" — e compute não armazenado não agrega."""
        self.assertTrue(
            self.env["gz.clinica.triagem"]._fields["duracao_min"].store)

    # ══════════════════════════════════════════════════════════════════
    # Série histórica — e o que ela NÃO expõe
    # ══════════════════════════════════════════════════════════════════
    def test_serie_traz_peso_altura_e_imc(self):
        self._triagem(peso=82.0, altura=178.0)
        serie = self.env["res.partner"].gz_serie_sinais_vitais(
            self.paciente.id)
        self.assertTrue(serie)
        self.assertEqual(serie[0]["peso"], 82.0)
        self.assertTrue(serie[0]["imc"])

    def test_serie_vem_da_mais_recente(self):
        antiga = self._triagem(peso=80.0)
        antiga.data_hora = fields.Datetime.now() - timedelta(days=90)
        self._triagem(peso=85.0)
        serie = self.env["res.partner"].gz_serie_sinais_vitais(
            self.paciente.id)
        self.assertEqual(serie[0]["peso"], 85.0)

    def test_paciente_sem_triagem_devolve_vazio(self):
        outro = self.env["res.partner"].create(
            {"name": "Sem triagem (teste)", "is_paciente": True})
        self.assertEqual(
            self.env["res.partner"].gz_serie_sinais_vitais(outro.id), [])

    # ══════════════════════════════════════════════════════════════════
    # A CORREÇÃO: risco clínico NÃO reordena
    # ══════════════════════════════════════════════════════════════════
    def test_alerta_clinico_nao_reordena_a_fila(self):
        """A regressão da correção de rumo.

        A primeira versão dava peso 20 ao alerta clínico. A clínica não
        atende urgência — quem tem PA 190/120 precisa de emergência, e
        subir na fila da consulta eletiva não é a resposta.
        """
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": self._gz_proximo_horario(),
        })
        consulta.triagem_tem_alerta = True
        fila = self.env["gz.clinica.fila"].create(
            {"consulta_id": consulta.id, "etapa": "triagem"})
        fila.invalidate_recordset(["prioridade"])
        self.assertEqual(fila.prioridade, 0,
                         "Alerta clínico voltou a reordenar a fila.")

    def test_preferencia_legal_reordena(self):
        """Gestante, idoso e PCD furam a fila — é direito."""
        p = self.env["res.partner"].create(
            {"name": "Idosa (teste)", "is_paciente": True})
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": p.id, "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": self._gz_proximo_horario(),
        })
        consulta.is_preferencial = True
        fila = self.env["gz.clinica.fila"].create(
            {"consulta_id": consulta.id, "etapa": "triagem"})
        fila.invalidate_recordset(["prioridade"])
        self.assertEqual(fila.prioridade, 10)

    def test_alerta_continua_visivel_na_fila(self):
        """Sinalizar é informar quem atende.

        Tirar da ordenação não é tirar da tela — quem chama precisa ver
        que há alerta antes de chamar.
        """
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": self._gz_proximo_horario(),
        })
        consulta.triagem_tem_alerta = True
        fila = self.env["gz.clinica.fila"].create(
            {"consulta_id": consulta.id, "etapa": "triagem"})
        fila.invalidate_recordset(["tem_alerta_clinico"])
        self.assertTrue(fila.tem_alerta_clinico)

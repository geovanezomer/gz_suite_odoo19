# -*- coding: utf-8 -*-
"""Avaliação do atendimento.

O bug que originou esta fase: a API do aplicativo gravava ``gz_nps``,
campo que vivia no gz_clinica_automation. Mas o gz_clinica não depende
dessa ponte — ela é auto_install e serve para LIGAR os dois módulos,
não o contrário.

Numa base sem a ponte, avaliar pelo app quebrava com campo inexistente.
Dependência invertida: o módulo de baixo usando algo do de cima.

O primeiro teste aqui existe só para travar isso.
"""
from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_avaliacao")
class TestAvaliacao(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.medico = cls.env["hr.employee"].create(
            {"name": "Dr. Avaliado", "is_profissional_saude": True})
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente NPS", "is_paciente": True})

    _sequencia = 0

    def _atendida(self, **extra):
        """Consulta finalizada, cada uma em horário próprio.

        A primeira versão usava sempre 'agora - 1 dia' e os testes que
        criam cinco ou seis consultas colidiam entre si na validação de
        conflito de agenda — que estava CERTA: o mesmo profissional não
        atende dois pacientes no mesmo instante.

        O contador dá uma hora a cada uma. Preferi isso a desligar a
        validação no teste: fixture que contorna a regra deixa de
        exercitar o caminho real, e um dia a regra muda sem ninguém
        perceber.
        """
        type(self)._sequencia += 1
        vals = {
            "paciente_id": self.paciente.id,
            "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.subtract(
                fields.Datetime.now(), days=1,
                hours=type(self)._sequencia),
            "estado": "finalizada",
        }
        vals.update(extra)
        return self.Consulta.create(vals)

    # ── O bug de dependência ──────────────────────────────────────────

    def test_campo_vive_no_gz_clinica(self):
        """A avaliação é dado do PRONTUÁRIO, não da automação.

        Se voltar para a ponte, a API do app quebra em qualquer base sem
        gz_clinica_automation instalado.
        """
        campo = self.Consulta._fields["gz_nps"]
        self.assertIn(
            "gz_clinica", campo._module or "",
            "gz_nps saiu do gz_clinica — a API do app depende dele")

    # ── Registro ──────────────────────────────────────────────────────

    def test_registra_nota_e_comentario(self):
        """Nota diz que algo está errado; o comentário diz o quê."""
        consulta = self._atendida()
        self.assertTrue(consulta.gz_registrar_avaliacao(9, "Atendimento ótimo"))
        self.assertEqual(consulta.gz_nps, 9)
        self.assertEqual(consulta.gz_nps_comentario, "Atendimento ótimo")
        self.assertTrue(consulta.gz_nps_em)

    def test_nota_fora_da_faixa_recusa(self):
        consulta = self._atendida()
        self.assertFalse(consulta.gz_registrar_avaliacao(11))
        self.assertFalse(consulta.gz_registrar_avaliacao(-1))
        self.assertFalse(consulta.gz_registrar_avaliacao("bom"))

    def test_faixas_do_nps(self):
        for nota, faixa in ((10, "promotor"), (9, "promotor"),
                            (8, "neutro"), (7, "neutro"),
                            (6, "detrator"), (0, "detrator")):
            consulta = self._atendida()
            consulta.gz_registrar_avaliacao(nota)
            self.assertEqual(consulta.gz_nps_faixa, faixa,
                             "nota %s deveria ser %s" % (nota, faixa))

    def test_sem_avaliacao_nao_tem_faixa(self):
        """Zero é nota válida — não pode ser confundido com 'não
        avaliado'. Por isso a faixa depende de gz_nps_em, não de gz_nps."""
        self.assertFalse(self._atendida().gz_nps_faixa)

    # ── Detrator vira ação ────────────────────────────────────────────

    def test_detrator_gera_atividade(self):
        """Nota baixa que ninguém lê é pior que nota nenhuma — cria a
        impressão de que a clínica pergunta por educação."""
        consulta = self._atendida()
        consulta.gz_registrar_avaliacao(3, "Esperei uma hora")
        atividades = self.env["mail.activity"].search([
            ("res_model", "=", "gz.clinica.consulta"),
            ("res_id", "=", consulta.id)])
        self.assertTrue(atividades, "detrator não gerou atividade")

    def test_promotor_nao_gera_atividade(self):
        consulta = self._atendida()
        consulta.gz_registrar_avaliacao(10)
        self.assertFalse(self.env["mail.activity"].search_count([
            ("res_model", "=", "gz.clinica.consulta"),
            ("res_id", "=", consulta.id)]))

    def test_reavaliar_nao_duplica_atividade(self):
        consulta = self._atendida()
        consulta.gz_registrar_avaliacao(2)
        consulta.gz_registrar_avaliacao(3)
        self.assertLessEqual(self.env["mail.activity"].search_count([
            ("res_model", "=", "gz.clinica.consulta"),
            ("res_id", "=", consulta.id)]), 1)

    # ── Resposta do WhatsApp ──────────────────────────────────────────

    def test_extrai_nota_do_texto(self):
        """'8, demorou muito' tem a nota E o motivo. Jogar o motivo fora
        deixaria só o sintoma."""
        consulta = self._atendida()
        if not hasattr(consulta, "gz_registrar_nps"):
            self.skipTest("gz_clinica_automation não instalado")
        consulta.gz_registrar_nps("8, demorou muito")
        self.assertEqual(consulta.gz_nps, 8)
        self.assertIn("demorou", consulta.gz_nps_comentario or "")

    def test_texto_sem_numero_nao_vira_zero(self):
        consulta = self._atendida()
        if not hasattr(consulta, "gz_registrar_nps"):
            self.skipTest("gz_clinica_automation não instalado")
        self.assertFalse(consulta.gz_registrar_nps("gostei muito"))
        self.assertFalse(consulta.gz_nps_em)

    # ── Leitura por profissional ──────────────────────────────────────

    def test_media_e_score_do_profissional(self):
        for nota in (10, 10, 9, 8, 3):
            self._atendida().gz_registrar_avaliacao(nota)
        self.medico.invalidate_recordset()
        self.assertEqual(self.medico.gz_nps_total, 5)
        self.assertAlmostEqual(self.medico.gz_nps_media, 8.0, places=1)
        # 3 promotores, 1 neutro, 1 detrator → (3-1)/5 = 40
        self.assertEqual(self.medico.gz_nps_score, 40)

    def test_janela_de_90_dias(self):
        """Nota de dois anos atrás não diz nada sobre o atendimento de
        hoje, e diluiria uma queda recente — que é o que se quer ver."""
        antiga = self._atendida()
        antiga.gz_registrar_avaliacao(10)
        antiga.gz_nps_em = fields.Datetime.subtract(
            fields.Datetime.now(), days=200)
        self.medico.invalidate_recordset()
        self.assertEqual(self.medico.gz_nps_total, 0)

    def test_sem_avaliacao_nao_quebra(self):
        outro = self.env["hr.employee"].create(
            {"name": "Sem avaliação", "is_profissional_saude": True})
        self.assertEqual(outro.gz_nps_media, 0.0)
        self.assertEqual(outro.gz_nps_score, 0)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t10")
class TestAvaliacaoMedida(TransactionCase):
    """Nota no relatório e no chatter (tarefa T10).

    A nota média do pivô somava as notas (`Integer` agrega por `sum`,
    `odoo/orm/fields_numeric.py`): dez avaliações 9 viravam "90". E o
    registro no chatter saía com "<b>" literal — `message_post` escapa
    `str` puro (`mail_thread.py`, parâmetro `body`).
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.medico = cls.env["hr.employee"].create(
            {"name": "Dr. Nota T10", "is_profissional_saude": True})
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Nota T10", "is_paciente": True})

    def test_nota_agrega_por_media(self):
        campo = self.env["gz.clinica.consulta"].fields_get(
            ["gz_nps"], ["aggregator"])["gz_nps"]
        self.assertEqual(campo.get("aggregator"), "avg")

    def test_chatter_da_avaliacao_renderiza_tags_e_escapa_o_comentario(self):
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.subtract(
                fields.Datetime.now(), days=2),
            "estado": "finalizada",
        })
        consulta.gz_registrar_avaliacao(9, "<i>ótimo</i> & rápido")
        corpo = str(self.env["mail.message"].search(
            [("model", "=", consulta._name), ("res_id", "=", consulta.id)],
            order="id desc", limit=1).body)
        self.assertIn("<b>", corpo, "a marcação do texto sumiu")
        self.assertNotIn("&lt;b&gt;", corpo, "tag do texto saiu escapada")
        self.assertIn("&lt;i&gt;ótimo&lt;/i&gt;", corpo,
                      "o comentário do paciente tem de sair como texto")

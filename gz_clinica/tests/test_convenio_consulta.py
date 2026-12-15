# -*- coding: utf-8 -*-
"""Convênio validado no agendamento.

A consulta apontava para o CONVÊNIO; o paciente tinha a carteirinha com
validade e titularidade. Os dois nunca conversaram — dava para agendar
com convênio que o paciente não tem, com carteirinha vencida, ou com
carteirinha inativa, e nada era registrado.

A consequência mais cara é a última: sem a carteirinha certa, o desconto
do convênio não é aplicado — e, sem o número gravado na consulta, ninguém
consegue dizer depois qual carteirinha foi apresentada.

Aviso, não bloqueio
-------------------
Carteirinha vencida não impede agendar. Renovação atrasada é rotina — o
paciente traz a nova no dia. Bloquear empurraria a recepção a agendar
como particular e corrigir depois, e aí o dado se perde de vez.

O que o sistema faz é avisar e marcar para conferência antes de faturar.
"""
from datetime import timedelta

from datetime import datetime

from odoo import fields
from odoo.tests import TransactionCase, freeze_time, tagged

# Os dois lados do fuso (ARQ-1): de tarde o dia UTC e o da unidade coincidem; às 22h de Brasília
# (01h UTC) o dia UTC já é o seguinte. "Hoje" do teste é o da UNIDADE, como o do cálculo.
TARDE_UTC = datetime(2026, 10, 30, 15, 0, 0)   # 30/10 12h em Brasília
NOITE_UTC = datetime(2026, 10, 31, 1, 0, 0)    # 30/10 22h em Brasília (31/10 em UTC)


@tagged("post_install", "-at_install", "gz_convenio")
class TestConvenioNaConsulta(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.Carteirinha = cls.env["gz.clinica.paciente.convenio"]
        # o dia da UNIDADE (o mesmo do cálculo `_compute_gz_vencida`), não o do usuário: o
        # usuário do teste não tem fuso e `context_today` dava o dia UTC — depois das 21h de
        # Brasília, "ontem" do teste era "hoje" da unidade e a carteirinha não vencia.
        cls.hoje = cls.env.company._gz_hoje()

        cls.convenio_a = cls.env["res.partner"].create({
            "name": "Convênio Teste", "is_company": True,
            "is_convenio": True})
        cls.outra = cls.env["res.partner"].create({
            "name": "Outro Convênio", "is_company": True,
            "is_convenio": True})
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Convênio", "is_paciente": True, "data_nascimento": "1985-01-01"})
        cls.medico = cls.env["hr.employee"].create(
            {"name": "Dr. Convênio", "is_profissional_saude": True})

    def _carteirinha(self, **extra):
        vals = {
            "paciente_id": self.paciente.id,
            "convenio_id": self.convenio_a.id,
            "numero_identificacao": "123456",
        }
        vals.update(extra)
        return self.Carteirinha.create(vals)

    _sequencia = 0

    def _consulta(self, **extra):
        """profissional_id é required=True, e cada consulta em horário
        próprio para não colidir na validação de conflito."""
        type(self)._sequencia += 1
        vals = {
            "paciente_id": self.paciente.id,
            "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.add(
                fields.Datetime.now(), days=3,
                hours=type(self)._sequencia),
        }
        vals.update(extra)
        return self.Consulta.create(vals)

    # ── Situação da carteirinha ───────────────────────────────────────

    def test_carteirinha_valida(self):
        c = self._carteirinha(
            data_validade=self.hoje + timedelta(days=365))
        self.assertEqual(c.gz_situacao, "ok")
        self.assertFalse(c.gz_vencida)

    def _verificar_vencida_ontem(self, paciente=None):
        hoje = self.env.company._gz_hoje()
        c = self._carteirinha(data_validade=hoje - timedelta(days=1),
                              **({"paciente_id": paciente.id} if paciente else {}))
        self.assertEqual(c.gz_situacao, "vencida")
        self.assertTrue(c.gz_vencida)

    def test_carteirinha_vencida(self):
        self._verificar_vencida_ontem()

    def test_carteirinha_vencida_dos_dois_lados_do_fuso(self):
        """A mesma regra às 12h e às 22h de Brasília (a noite é onde o dia UTC já virou)."""
        for instante in (TARDE_UTC, NOITE_UTC):
            with self.subTest(instante=instante), freeze_time(instante):
                paciente = self.env["res.partner"].create(
                    {"name": "Paciente %s" % instante, "is_paciente": True, "data_nascimento": "1985-01-01"})
                self._verificar_vencida_ontem(paciente)

    def test_sem_validade_nao_e_vencida(self):
        """Muitos convênios não têm data. Tratar como vencida geraria
        alarme falso permanente — e alarme permanente é ignorado."""
        c = self._carteirinha(data_validade=False)
        self.assertEqual(c.gz_situacao, "sem_validade")
        self.assertFalse(c.gz_vencida)

    def test_inativa_tem_situacao_propria(self):
        c = self._carteirinha(
            ativo=False, data_validade=self.hoje + timedelta(days=365))
        self.assertEqual(c.gz_situacao, "inativa")

    def test_validade_avaliada_na_data_da_consulta(self):
        """Agendamento é para o futuro: carteirinha que vence semana que
        vem não serve para consulta do mês seguinte. Olhar só o hoje
        aprovaria o que estará vencido no dia."""
        c = self._carteirinha(data_validade=self.hoje + timedelta(days=7))
        self.assertTrue(c.gz_disponivel_em(self.hoje))
        self.assertFalse(c.gz_disponivel_em(self.hoje + timedelta(days=30)))

    # ── O alerta na consulta ──────────────────────────────────────────

    def test_particular_nao_alerta(self):
        consulta = self._consulta()
        self.assertFalse(consulta.gz_convenio_alerta)
        self.assertFalse(consulta.gz_convenio_conferir)

    def test_convenio_sem_carteirinha_cadastrada(self):
        """O caso mais comum: ninguém registra o número da carteirinha."""
        consulta = self._consulta(convenio_id=self.convenio_a.id)
        self.assertTrue(consulta.gz_convenio_conferir)
        self.assertIn("carteirinha", (consulta.gz_convenio_alerta or "").lower())

    def test_carteirinha_vencida_avisa_sem_bloquear(self):
        """Renovação atrasada é rotina — o paciente traz a nova no dia."""
        cart = self._carteirinha(data_validade=self.hoje - timedelta(days=10))
        consulta = self._consulta(gz_carteirinha_id=cart.id)
        self.assertTrue(consulta.id, "vencida não pode impedir o agendamento")
        self.assertTrue(consulta.gz_convenio_conferir)
        self.assertIn("vence", (consulta.gz_convenio_alerta or "").lower())

    def test_carteirinha_valida_nao_alerta(self):
        cart = self._carteirinha(
            data_validade=self.hoje + timedelta(days=365))
        consulta = self._consulta(gz_carteirinha_id=cart.id)
        self.assertFalse(consulta.gz_convenio_conferir)

    def test_carteirinha_de_outro_paciente(self):
        outro = self.env["res.partner"].create(
            {"name": "Outro", "is_paciente": True, "data_nascimento": "1985-01-01"})
        cart = self._carteirinha(
            paciente_id=outro.id,
            data_validade=self.hoje + timedelta(days=365))
        consulta = self._consulta(gz_carteirinha_id=cart.id)
        self.assertTrue(consulta.gz_convenio_conferir)
        self.assertIn("outro paciente",
                      (consulta.gz_convenio_alerta or "").lower())

    # ── Preenchimento automático ──────────────────────────────────────

    def test_carteirinha_define_o_convenio(self):
        """Evita a incoerência mais boba: carteirinha do convênio A com
        convênio B selecionado, que ninguém percebe até a cobrança."""
        cart = self._carteirinha(
            data_validade=self.hoje + timedelta(days=365))
        consulta = self.Consulta.new({
            "paciente_id": self.paciente.id,
            "gz_carteirinha_id": cart.id,
        })
        consulta._onchange_gz_carteirinha_id()
        self.assertEqual(consulta.convenio_id, self.convenio_a)

    def test_sugere_quando_ha_uma_so(self):
        """A maioria dos pacientes tem um convênio só. Obrigar a
        escolher numa lista de um item é digitação sem informação."""
        cart = self._carteirinha(
            data_validade=self.hoje + timedelta(days=365))
        consulta = self.Consulta.new({"paciente_id": self.paciente.id})
        consulta._onchange_gz_sugerir_carteirinha()
        self.assertEqual(consulta.gz_carteirinha_id, cart)

    def test_nao_sugere_quando_ha_duas(self):
        """Com mais de uma, escolher é decisão de quem atende."""
        self._carteirinha(data_validade=self.hoje + timedelta(days=365))
        self._carteirinha(convenio_id=self.outra.id,
                          data_validade=self.hoje + timedelta(days=365))
        consulta = self.Consulta.new({"paciente_id": self.paciente.id})
        consulta._onchange_gz_sugerir_carteirinha()
        self.assertFalse(consulta.gz_carteirinha_id)

    # ── A lista de trabalho ───────────────────────────────────────────

    def test_filtro_de_conferencia(self):
        """Descobrir na cobrança é tarde: a recepção revisa antes de
        faturar."""
        cart = self._carteirinha(data_validade=self.hoje - timedelta(days=5))
        consulta = self._consulta(gz_carteirinha_id=cart.id)
        pendentes = self.Consulta.search(
            [("gz_convenio_conferir", "=", True)])
        self.assertIn(consulta, pendentes)

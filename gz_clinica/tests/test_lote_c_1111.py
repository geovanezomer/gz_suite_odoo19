# -*- coding: utf-8 -*-
"""Pacote 0811n, grupo C (avaliação da suíte de 11/11/2026, decisões do dono 11/11 13:02).

- DB-6 (Q14): "Vencida"/"Situação" da carteirinha são armazenadas e calculadas com o "hoje" do
  momento da gravação; nada as recalculava quando a data passava — o filtro "Vencidas", o selo da
  ficha e a API do app diziam "Válida" para carteirinha vencida. Rotina diária recalcula só as que
  mudam de situação.
- Q9 (ENG-05): o prazo de "5 dias úteis" do falecimento sem certidão usa a função única do gz_base
  (com feriados nacionais), não a cópia "segunda a sexta".
- PRD-4: "Contatos a fazer" (a confirmação de amanhã) mora na Recepção; "Pendências do gestor" é um
  grupo próprio (só gestor/administrador). Permissões não mudam.
- PRD-8: com "Controle financeiro" desligado, a consulta diz por que a cobrança não aparece.
"""
from datetime import date, datetime, timedelta

from lxml import etree

from odoo.tests import TransactionCase, freeze_time, tagged

# Os dois lados do fuso (ARQ-1): 12h e 22h de Brasília (às 22h o dia UTC já é o seguinte).
TARDE_UTC = datetime(2026, 10, 30, 15, 0, 0)
NOITE_UTC = datetime(2026, 10, 31, 1, 0, 0)


@tagged("post_install", "-at_install", "gz_lote_c_1111")
class TestLoteC1111(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Carteirinha = cls.env["gz.clinica.paciente.convenio"]
        # o dia da UNIDADE (o da rotina `_cron_gz_carteirinhas_vencidas`), não o `context_today`
        # do usuário sem fuso (dia UTC): depois das 21h de Brasília o "ontem" do teste era o
        # "hoje" da unidade e a rotina, corretamente, não marcava.
        cls.hoje = cls.env.company._gz_hoje()
        cls.convenio = cls.env["res.partner"].create({
            "name": "Convênio Lote C", "is_company": True, "is_convenio": True})

    # ── DB-6 ───────────────────────────────────────────────────────────
    def _carteirinha(self, validade):
        # uma pessoa por carteirinha: uma pessoa pertence a uma família só em cada convênio
        paciente = self.env["res.partner"].create({"name": "Paciente Lote C", "is_paciente": True, "data_nascimento": "1985-01-01"})
        return self.Carteirinha.create({
            "paciente_id": paciente.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "LC-1", "data_validade": validade})

    def _passar_a_data(self, carteirinha, validade):
        """A data "passa" sem nenhuma gravação no vínculo (o que acontece de um dia para o outro):
        muda só a coluna, como se a validade fosse de ontem desde sempre."""
        self.env.flush_all()
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET data_validade = %s "
                            "WHERE id = %s", (validade, carteirinha.id))
        carteirinha.invalidate_recordset()

    def test_db6_rotina_diaria_marca_a_carteirinha_que_venceu(self):
        self._verificar_rotina_marca_a_que_venceu()

    def test_db6_rotina_dos_dois_lados_do_fuso(self):
        for instante in (TARDE_UTC, NOITE_UTC):
            with self.subTest(instante=instante), freeze_time(instante):
                self._verificar_rotina_marca_a_que_venceu()

    def _verificar_rotina_marca_a_que_venceu(self):
        hoje = self.env.company._gz_hoje()
        carteirinha = self._carteirinha(hoje + timedelta(days=30))
        self.assertEqual(carteirinha.gz_situacao, "ok")
        self._passar_a_data(carteirinha, hoje - timedelta(days=1))
        self.assertEqual(carteirinha.gz_situacao, "ok", "armazenado: ninguém recalcula sozinho")
        self.Carteirinha._cron_gz_carteirinhas_vencidas()
        carteirinha.invalidate_recordset()
        self.assertEqual(carteirinha.gz_situacao, "vencida")
        self.assertTrue(carteirinha.gz_vencida)
        self.assertIn(carteirinha, self.Carteirinha.search([("gz_vencida", "=", True)]),
                      "o filtro \"Vencidas\" (busca no banco) passa a achar")

    def test_db6_rotina_nao_toca_a_que_continua_valida(self):
        valida = self._carteirinha(self.hoje + timedelta(days=30))
        sem_data = self._carteirinha(False)
        self.Carteirinha._cron_gz_carteirinhas_vencidas()
        self.assertEqual(valida.gz_situacao, "ok")
        self.assertEqual(sem_data.gz_situacao, "sem_validade")

    def test_db6_rotina_esta_agendada_todo_dia(self):
        cron = self.env.ref("gz_clinica.cron_gz_carteirinhas_vencidas")
        self.assertEqual(cron.model_id.model, "gz.clinica.paciente.convenio")
        self.assertIn("_cron_gz_carteirinhas_vencidas", cron.code)
        self.assertEqual((cron.interval_number, cron.interval_type), (1, "days"))
        self.assertTrue(cron.active)

    # ── Q9 ─────────────────────────────────────────────────────────────
    def test_q9_prazo_do_falecimento_pula_o_feriado(self):
        from odoo.addons.gz_base import dias_uteis
        from odoo.addons.gz_clinica.models import paciente_eventos
        # sexta 13/11/2026 + 5 dias úteis: 20/11 (Consciência Negra) não conta → segunda 23/11
        self.assertEqual(paciente_eventos.somar_dias_uteis(date(2026, 11, 13), 5),
                         date(2026, 11, 23))
        self.assertIs(paciente_eventos.somar_dias_uteis, dias_uteis.somar_dias_uteis,
                      "uma função só (gz_base), não uma cópia")

    # ── PRD-4 ──────────────────────────────────────────────────────────
    def test_prd4_contatos_a_fazer_na_recepcao(self):
        menu = self.env.ref("gz_clinica.menu_contatos_fazer")
        self.assertEqual(menu.parent_id, self.env.ref("gz_clinica.menu_recepcao"))
        # permissões do item como estavam
        self.assertEqual(set(menu.group_ids.mapped(lambda g: g.get_external_id()[g.id])),
                         {"gz_clinica.group_recepcao", "gz_clinica.group_gestor",
                          "base.group_system"})

    def test_prd4_grupo_pendencias_do_gestor(self):
        grupo = self.env.ref("gz_clinica.menu_pendencias_gestor")
        self.assertEqual(grupo.name, "Pendências do gestor")
        self.assertEqual(grupo.parent_id, self.env.ref("gz_clinica.menu_clinica_root"))
        self.assertEqual(set(grupo.group_ids.mapped(lambda g: g.get_external_id()[g.id])),
                         {"gz_clinica.group_gestor", "base.group_system"})

    # ── PRD-8 ──────────────────────────────────────────────────────────
    def test_prd8_consulta_avisa_quando_a_cobranca_esta_desligada(self):
        arch = self.env["gz.clinica.consulta"].get_view(
            self.env.ref("gz_clinica.view_consulta_form").id, "form")["arch"]
        avisos = [no for no in etree.fromstring(arch).iter() if isinstance(no.tag, str)
                  and "Cobrança desligada nesta unidade" in "".join(no.itertext())
                  and no.get("invisible") == "financeiro_habilitado"]
        self.assertTrue(avisos, "o aviso aparece só com o financeiro desligado")
        texto = "".join(avisos[0].itertext())
        self.assertIn("Controle financeiro", texto, "diz onde ligar")
        aba = etree.fromstring(arch).xpath("//page[@name='faturamento']")[0]
        self.assertFalse(aba.get("invisible"), "a aba onde o aviso mora não some junto")

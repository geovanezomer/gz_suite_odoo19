# -*- coding: utf-8 -*-
"""Operação diária e aceite — 23/09/2026. Cada teste falha contra o
código anterior. Rodar: --test-tags gz_operacao
"""
from unittest.mock import patch

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_operacao")
class TestOperacao2309(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Obra 2811 (F3.1): o aceite por código está congelado (o servidor recusa); os testes do
        # código congelado o descongelam até a remoção.
        cls.startClassPatcher(patch("odoo.addons.gz_clinica.models.aceite_contrato.ACEITE_POR_CODIGO_CONGELADO", False))
        cls.env.company.gz_validar_agenda_profissional = False
        cls.medico = cls.env["hr.employee"].create(
            {"name": "Dr. Operação", "is_profissional_saude": True})
        cls.paciente = cls._gz_paciente("Paciente Operação")

    # ── Inviolabilidade ───────────────────────────────────────────────
    def test_termo_assinado_nao_se_altera_nem_se_apaga(self):
        termo = self.env["gz.clinica.consentimento"].create({
            "paciente_id": self.paciente.id, "descricao": "Extração",
            "estado": "assinado"})
        with self.assertRaisesRegex(UserError, "não se altera"):
            termo.descricao = "Outro procedimento"
        with self.assertRaisesRegex(UserError, "não se apaga"):
            termo.unlink()
        termo.estado = "revogado"
        self.assertEqual(termo.estado, "revogado", "Revogar continua livre")

    def test_anexo_do_prontuario_nao_se_apaga(self):
        consulta = self._consulta(2)
        anexo = self.env["ir.attachment"].create({
            "name": "laudo.pdf", "raw": b"%PDF-teste",
            "res_model": "gz.clinica.consulta", "res_id": consulta.id})
        with self.assertRaisesRegex(UserError, "não se apaga"):
            anexo.unlink()

    def test_vacina_nao_se_apaga(self):
        vacina = self.env["gz.clinica.paciente.vacina"].create({
            "paciente_id": self.paciente.id, "nome_vacina": "Tétano",
            "data_aplicacao": fields.Date.today()})
        with self.assertRaisesRegex(UserError, "não se apaga"):
            vacina.unlink()

    # ── Fechamento da agenda ──────────────────────────────────────────
    def _consulta(self, dias):
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id, "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.add(fields.Datetime.now(), days=dias),
            "duracao_minutos": 30})

    def test_consulta_passada_sem_checkin_vira_falta(self):
        consulta = self._consulta(1)
        # Como o tempo faria: a consulta fica no passado esperando a rotina.
        self.env.cr.execute(
            "UPDATE gz_clinica_consulta SET data_hora = now() at time zone "
            "'utc' - interval '5 hours' WHERE id = %s", (consulta.id,))
        consulta.invalidate_recordset()
        self.env.company.gz_falta_automatica = True
        self.env["gz.clinica.consulta"]._cron_gz_marcar_faltas()
        self.assertEqual(consulta.estado, "falta")

    def test_filial_sem_a_opcao_nao_marca(self):
        consulta = self._consulta(1)
        self.env.cr.execute(
            "UPDATE gz_clinica_consulta SET data_hora = now() at time zone "
            "'utc' - interval '5 hours' WHERE id = %s", (consulta.id,))
        consulta.invalidate_recordset()
        self.env.company.gz_falta_automatica = False
        self.env["gz.clinica.consulta"]._cron_gz_marcar_faltas()
        self.assertEqual(consulta.estado, "agendada")

    # ── Tipo de receita ───────────────────────────────────────────────
    def test_antimicrobiano_sai_em_duas_vias(self):
        receita = self.env["gz.clinica.prescricao"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.medico.id,
            "tipo_receita": "antimicrobiano"})
        self.assertEqual(len(receita._gz_vias_receita()), 2)
        receita.tipo_receita = "comum"
        self.assertEqual(receita._gz_vias_receita(), [False])

    # ── Aceite do contrato ────────────────────────────────────────────
    def _titular(self):
        convenio = self.env["res.partner"].create({
            "name": "Coop (aceite)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0})
        self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano aceite", "convenio_id": convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "proporcional"})
        return self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": self._gz_paciente("Titular aceite", phone="48999990000").id,
            "convenio_id": convenio.id, "numero_identificacao": "UC-AC"})

    def test_sem_aceite_nao_ha_multa(self):
        vinculo = self._titular()
        self.assertEqual(vinculo.gz_calcular_multa(), (0.0, 0))
        vinculo.gz_registrar_aceite("presencial", "termo")
        # CLI-5 (pacote 0811p, Q7): nos 7 dias da adesão não há multa — a saída é conferida depois
        depois = fields.Date.context_today(vinculo) + relativedelta(days=10)
        self.assertGreater(vinculo.gz_calcular_multa(depois)[0], 0)

    def test_codigo_por_whatsapp(self):
        vinculo = self._titular()
        enviado = {}

        def capturar(registro, telefone, texto):
            enviado["texto"] = texto
            return True

        with patch.object(type(vinculo), "_gz_enviar_codigo_aceite",
                          capturar):
            vinculo.gz_enviar_codigo_aceite()
        import re
        codigo = re.search(r"\b(\d{6})\b", enviado["texto"]).group(1)
        with self.assertRaisesRegex(UserError, "incorreto"):
            vinculo.gz_confirmar_codigo_aceite("000000" if codigo != "000000"
                                               else "111111")
        vinculo.gz_confirmar_codigo_aceite(codigo)
        self.assertEqual(vinculo.aceite_estado, "aceito")
        self.assertEqual(vinculo.aceite_metodo, "whatsapp")

    def test_aceite_nao_se_reescreve(self):
        vinculo = self._titular()
        vinculo.gz_registrar_aceite("presencial", "termo")
        with self.assertRaisesRegex(UserError, "meios próprios"):
            vinculo.aceite_estado = "pendente"


@tagged("post_install", "-at_install", "gz_operacao")
class TestPendencias2309(GzClinicaTestCase):
    """Falta do profissional, suspensão, plano faturado e prontuário."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.gz_validar_agenda_profissional = False
        cls.env.company.gz_falta_automatica = True
        cls.medico = cls.env["hr.employee"].create(
            {"name": "Dr. Ausente", "is_profissional_saude": True})
        cls.paciente = cls._gz_paciente("Paciente Pendências")

    def _consulta_passada(self):
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id, "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.add(fields.Datetime.now(), days=1),
            "duracao_minutos": 30})
        self.env.cr.execute(
            "UPDATE gz_clinica_consulta SET data_hora = now() at time zone "
            "'utc' - interval '5 hours', data_hora_fim = now() at time zone "
            "'utc' - interval '270 minutes' WHERE id = %s", (consulta.id,))
        consulta.invalidate_recordset()
        return consulta

    def _ausencia_hoje(self):
        hoje = fields.Date.context_today(self.env["gz.clinica.consulta"])
        return self.env["gz.clinica.profissional.ausencia"].create({
            "profissional_id": self.medico.id, "motivo": "pontual",
            "data_inicio": hoje - relativedelta(days=1),
            "data_fim": hoje + relativedelta(days=1), "dia_inteiro": True})

    # ── Falta do profissional ─────────────────────────────────────────
    def test_dentista_faltou_paciente_nao_e_penalizado(self):
        consulta = self._consulta_passada()
        self._ausencia_hoje()
        self.env["gz.clinica.consulta"]._cron_gz_marcar_faltas()
        self.assertEqual(consulta.estado, "cancelada",
                         "Cancelada pela clínica, não falta do paciente")
        # Motivo estruturado: entra no relatório como "profissional".
        self.assertEqual(consulta.gz_cancelamento_motivo,
                         "profissional_ausente")
        self.assertEqual(consulta.gz_cancelamento_quem, "profissional")

    def test_ausencia_lancada_depois_reverte_a_falta(self):
        consulta = self._consulta_passada()
        self.env["gz.clinica.consulta"]._cron_gz_marcar_faltas()
        self.assertEqual(consulta.estado, "falta")
        self._ausencia_hoje()
        self.assertEqual(consulta.estado, "cancelada")
        self.assertFalse(consulta.gz_falta_automatica)
        self.assertEqual(consulta.gz_cancelamento_motivo,
                         "profissional_ausente")

    def test_falta_marcada_pela_recepcao_nao_e_revertida(self):
        consulta = self._consulta_passada()
        consulta.action_marcar_falta()
        self._ausencia_hoje()
        self.assertEqual(consulta.estado, "falta",
                         "Decisão da recepção fica")

    # ── Suspensão na cooperativa ──────────────────────────────────────
    def test_uc_suspensa_aparece_no_checkin(self):
        coop = self.env["res.partner"].create({
            "name": "Coop (suspensão)", "is_company": True,
            "is_convenio": True})
        uc = self.env["gz.clinica.uc"].create({
            "numero": "998877", "cooperativa_id": coop.id,
            "situacao": "suspenso"})
        vinculo = self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": self.paciente.id, "convenio_id": coop.id,
            "numero_identificacao": "998877", "uc_id": uc.id})
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id, "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.add(fields.Datetime.now(), days=2),
            "duracao_minutos": 30})
        situacao, motivo = consulta._gz_avaliar_vinculo(
            vinculo, fields.Date.today())
        self.assertEqual(situacao, "conferir")
        self.assertIn("SUSPENSA", motivo)

    # ── Plano faturado cobre a sessão ─────────────────────────────────
    def test_sessao_de_plano_faturado_nao_e_cobrada_de_novo(self):
        self.env.company.gz_habilitar_financeiro = True
        produto = self.env["product.product"].create(
            {"name": "Restauração (plano)", "type": "service",
             "list_price": 200.0})
        proc = self.env["gz.clinica.procedimento"].create({
            "name": "Restauração (plano)", "tipo": "odontologico",
            "valor": 200.0, "product_id": produto.id})
        plano = self.env["gz.clinica.plano.tratamento"].create({
            "paciente_id": self.paciente.id,
            "company_id": self.env.company.id,
            "linha_ids": [(0, 0, {"procedimento_id": proc.id,
                                  "descricao": "Dente 36",
                                  "valor_unitario": 200.0})]})
        plano.estado = "aprovado"
        plano.action_gz_faturar_plano()
        self.assertEqual(plano.fatura_id.move_type, "out_invoice")
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id, "profissional_id": self.medico.id,
            "data_hora": fields.Datetime.add(fields.Datetime.now(), days=3),
            "duracao_minutos": 30})
        sessao = self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": proc.id,
            "plano_linha_id": plano.linha_ids.id})
        self.assertEqual(sessao.fatura_id, plano.fatura_id)
        self.assertTrue(plano.linha_ids.executado)
        # A SESSÃO do plano não fica a faturar. A consulta pode ter outros
        # itens lançados pela base (procedimento padrão do atendimento),
        # que não são o que este teste prova (26/09/2026).
        self.assertNotIn(sessao, consulta._gz_procedimentos_a_faturar())

    # ── Prontuário em PDF ─────────────────────────────────────────────
    def test_imprimir_prontuario_registra_o_acesso(self):
        Log = self.env["gz.clinica.acesso.log"].sudo()
        antes = Log.search_count([("paciente_id", "=", self.paciente.id)])
        admin = self.env.ref("base.user_admin")
        # 27/10/2026: empresa sem layout de documento → o Odoo abre antes o assistente de layout
        # para o administrador (`report_action`, config=True). As unidades reais têm layout; o
        # banco de teste não tinha — por isso este teste falhava desde 16/10.
        admin.company_id.external_report_layout_id = self.env.ref("web.external_layout_standard")
        acao = self.paciente.with_user(admin).action_gz_imprimir_prontuario()
        self.assertEqual(acao.get("type"), "ir.actions.report")
        self.assertEqual(
            Log.search_count([("paciente_id", "=", self.paciente.id)]),
            antes + 1)

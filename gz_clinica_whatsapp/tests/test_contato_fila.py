# -*- coding: utf-8 -*-
"""Obra 0811 (lote N2a) — a fila da clínica e o contato do paciente (ENG-CONTATO-5, §2.4; BUG-08).

* a troca do celular (pelo `gz_clinica`, `_gz_atualizar_contato`) leva a mensagem da clínica ainda
  na fila ao celular NOVO; a régua do profissional e o que já saiu não mudam;
* quem não recebe mensagens (falecimento informado, `_gz_recebe_mensagens`) não recebe nada dos
  quatro remetentes do módulo: a fila (`_cron_dispatch`), o comunicado, o contato a fazer e o
  código do aceite.

Vermelhos contra a base 0811 (`c0735d9`): a fila guardava o número antigo e nenhum remetente
perguntava se a pessoa recebe mensagens. Rodar: --test-tags /gz_clinica_whatsapp:TestContatoFila,
/gz_clinica_whatsapp:TestRemetentesSemMensagens
"""
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from .test_contato_whatsapp import _local_utc
from .test_regua_correcoes import PROVEDOR, _provedor_falso, _ReguaT6Comum

CELULAR_NOVO = "48988770003"
SEND_ACEITE = "odoo.addons.gz_clinica_whatsapp.models.aceite_whatsapp.send_text_safe"
SEND_CONTATO = "odoo.addons.gz_clinica_whatsapp.models.contato_whatsapp.send_text_safe"
SEND_COMUNICADO = "odoo.addons.whatsapp_mkt.models.wl_provider.send_text_safe"
#: a FRONTEIRA do provedor de WhatsApp (o aviso ao contato antigo da troca sai por ela)
PROVEDOR_DIRETO = "odoo.addons.whatsapp_mkt.models.wl_provider.get_provider"


def _trocar_celular(pessoa, celular, unidade):
    """A troca confirmada pelo caminho do `gz_clinica` (a prova aplica na hora: o gancho
    `_gz_contato_trocado` roda como em produção)."""
    return pessoa._gz_atualizar_contato(
        celular=celular, autor=pessoa.env.user, unidade=unidade, como="aprovacao",
        prova={"ref": "teste,1", "nome": "TESTE", "texto": "teste da fila", "celular": celular,
               "email": None})


def _suspender(pessoa, unidade):
    """O balcão informa o falecimento: as mensagens da pessoa ficam suspensas na hora."""
    # ontem: o "hoje" do teste pode já ser amanhã em UTC (a unidade confere pelo dia dela)
    pessoa._gz_registrar_falecimento(fields.Date.today() - timedelta(days=1), pessoa.env.user,
                                     unidade)
    pessoa.invalidate_recordset()
    assert not pessoa._gz_recebe_mensagens()


@tagged("post_install", "-at_install", "gz_clinica_whatsapp", "gz_obra_0811")
class TestContatoFila(_ReguaT6Comum, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._preparar_regua()
        cls.profissional.work_phone = "48933330000"

    def setUp(self):
        super().setUp()
        self.Msg.search([("state", "=", "queued")]).write({"state": "cancelled"})
        # Em HORAS (pacote 0811n): a consulta é de 2030 e o despacho roda hoje — uma régua em dias
        # seria pulada antes ("A consulta não é mais daqui a 1 dia(s)", BUG-02), e o que se prova
        # aqui é a suspensão.
        comum = {"company_id": self.empresa.id, "trigger_mode": "agendado",
                 "anchor_field": "data_hora", "offset_value": -2, "offset_unit": "hours",
                 "send_window_start": 0.0, "send_window_end": 24.0, "requires_opt_in": False,
                 "body": "Lembrete da clínica."}
        self.regra_paciente = self.Rule.create(dict(comum, name="Régua do paciente (0811)"))
        self.regra_profissional = self.Rule.create(dict(
            comum, name="Régua do profissional (0811)", recipient_type="profissional"))
        self.consulta = self._nova_consulta(data_hora=datetime(2030, 3, 15, 13, 0))
        self.Msg.search([("consulta_id", "=", self.consulta.id)]).unlink()
        antes = fields.Datetime.now() - timedelta(hours=1)
        self.do_paciente = self.Msg.create({
            "rule_id": self.regra_paciente.id, "consulta_id": self.consulta.id,
            "partner_id": self.paciente.id, "phone": self.paciente.phone,
            "body": "lembrete ao paciente", "scheduled_at": antes, "state": "queued"})
        self.do_profissional = self.Msg.create({
            "rule_id": self.regra_profissional.id, "consulta_id": self.consulta.id,
            "partner_id": self.paciente.id, "phone": "5548933330000",
            "body": "aviso ao profissional", "scheduled_at": antes, "state": "queued"})

    def test_troca_leva_a_fila_ao_celular_novo(self):
        # Revisão 1 (Minor 2): o aviso ao contato ANTIGO sai pelo provedor de verdade
        # (`whatsapp_direto`); remendado na fronteira, a falha de rede não abre o disjuntor em
        # memória do `whatsapp_mkt` (`_DISJUNTOR`), que o rollback não desfaz.
        provedor = MagicMock()
        provedor.send_text.return_value = {"provider_message_id": "fila-0811"}
        remendo = patch(PROVEDOR_DIRETO, return_value=provedor)
        remendo.start()
        self.addCleanup(remendo.stop)
        outra = self._nova_consulta(data_hora=datetime(2030, 3, 16, 13, 0))
        self.Msg.search([("consulta_id", "=", outra.id)]).unlink()
        ja_saiu = self.Msg.create({
            "rule_id": self.regra_paciente.id, "consulta_id": outra.id,
            "partner_id": self.paciente.id, "phone": self.paciente.phone, "body": "já saiu",
            "scheduled_at": fields.Datetime.now(), "state": "sent"})

        troca = _trocar_celular(self.paciente, CELULAR_NOVO, self.empresa)

        self.assertEqual(troca.estado, "confirmada")
        self.assertEqual(self.do_paciente.phone, "55" + CELULAR_NOVO,
                         "o lembrete na fila vai ao celular novo")
        self.assertEqual(self.do_profissional.phone, "5548933330000",
                         "a régua do profissional não muda")
        self.assertEqual(ja_saiu.phone, "5548999990061", "o que já saiu não muda")
        self.assertIn("passam ao celular novo", troca.revogados or "")
        self.assertNotIn("99990061", troca.revogados or "")
        # o aviso ao contato antigo (núcleo) passou pela fronteira remendada: nada de rede
        destinos = ["".join(c for c in str(chamada.args[0]) if c.isdigit())
                    for chamada in provedor.send_text.call_args_list]
        self.assertTrue(any(d.endswith("999990061") for d in destinos), destinos)

    def test_fila_nao_manda_a_quem_tem_mensagens_suspensas(self):
        _suspender(self.paciente, self.empresa)
        provedor = _provedor_falso()
        with patch(PROVEDOR, return_value=provedor):
            self.Msg._cron_dispatch()
        self.assertEqual(self.do_paciente.state, "skipped")
        self.assertEqual(self.do_paciente.skip_reason, "Paciente com as mensagens suspensas")
        self.assertEqual(self.do_profissional.state, "sent", "a régua do profissional segue")
        destinos = [chamada.args[0] for chamada in provedor.send_text.call_args_list]
        self.assertEqual(destinos, ["5548933330000"])


@tagged("post_install", "-at_install", "gz_clinica_whatsapp", "gz_obra_0811")
class TestRemetentesSemMensagens(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        ICP = cls.env["ir.config_parameter"].sudo()
        for chave, valor in (("gz_whatsapp.modo_envio", "normal"), ("wl.test_mode", "False"),
                             ("wl.max_per_hour", "0")):
            ICP.set_param(chave, valor)
        cls.empresa = cls.env.company
        cls.empresa.write({"gz_validar_agenda_profissional": False,
                           "gz_contato_intervalo_dias": 30})
        cls.profissional = cls.env["hr.employee"].create({
            "name": "Dra. Sem Mensagens (0811)", "is_profissional_saude": True,
            "tipo_profissional": "medico", "company_id": cls.empresa.id})

    def setUp(self):
        super().setUp()
        self.pessoa = self.env["res.partner"].create({
            "name": "Paciente Sem Mensagens", "is_paciente": True, "phone": "48999990064",
            "email": "sem.mensagens@example.com"})

    def test_comunicado_nao_sai(self):
        _suspender(self.pessoa, self.empresa)
        comunicado = self.env["gz.clinica.comunicado"].create({
            "name": "Reajuste", "mensagem": "Olá, {nome}.",
            "destinatario_ids": [(0, 0, {"paciente_id": self.pessoa.id})]})
        linha = comunicado.destinatario_ids
        with patch(SEND_COMUNICADO) as enviar:
            linha._gz_enviar()
        enviar.assert_not_called()
        self.assertEqual(linha.estado, "sem_contato")
        self.assertEqual(linha.erro, "Mensagens suspensas para esta pessoa.")
        self.assertFalse(linha.email_ok)
        self.assertFalse(self.env["mail.mail"].sudo().search(
            [("email_to", "=", "sem.mensagens@example.com")]))

    def test_contato_a_fazer_nao_sai(self):
        hoje = fields.Date.context_today(self.pessoa)
        self.env["gz.clinica.consulta"].create({
            "paciente_id": self.pessoa.id, "profissional_id": self.profissional.id,
            "company_id": self.empresa.id, "estado": "finalizada",
            "data_hora": _local_utc(self.empresa, dias=-20, hora=8),
            "gz_retorno_previsto": hoje - timedelta(days=3)})
        Pendente = self.env["gz.clinica.contato.pendente"]
        Pendente.invalidate_model()
        linha = Pendente.search([("paciente_id", "=", self.pessoa.id)], limit=1)
        self.assertTrue(linha, "o retorno vencido entra nos contatos a fazer")
        _suspender(self.pessoa, self.empresa)
        with patch(SEND_CONTATO) as enviar:
            with self.assertRaisesRegex(UserError, "estão suspensas"):
                linha._gz_conferir_envio_linha()
        enviar.assert_not_called()
        assistente = self.env["gz.clinica.contato.whatsapp.wizard"]
        self.assertFalse(assistente._gz_pacientes_permitidos(linha),
                         "nem entra numa campanha")

    def test_codigo_do_aceite_nao_sai(self):
        convenio = self.env["res.partner"].create({
            "name": "Cooperativa (sem mensagens)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano sem mensagens", "convenio_id": convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 10, "trocas_periodo_meses": 12,
            "dependentes_max": 5})
        vinculo = self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": self.pessoa.id, "convenio_id": convenio.id,
            "numero_identificacao": "UC-SEM-MSG"})
        _suspender(self.pessoa, self.empresa)
        with patch(SEND_ACEITE) as enviar:
            resultado = vinculo._gz_enviar_codigo_aceite("48999990064", "código 123456")
        enviar.assert_not_called()
        self.assertEqual(resultado["status"], "failed")
        self.assertIn("suspensas", resultado["error"])

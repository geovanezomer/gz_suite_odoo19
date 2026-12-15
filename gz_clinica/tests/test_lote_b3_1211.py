# -*- coding: utf-8 -*-
"""ARQ-1 (pacote B, grupo B3, 12/11/2026): o "hoje"/fuso da unidade do gz_clinica delega ao gz_base.

`res.company._gz_fuso` e `_gz_hoje` continuam (105 e 71 chamadores), mas a regra mora em
`odoo.addons.gz_base.hoje`, que os módulos financeiros também alcançam.

E dois chamadores migrados (os que a rotina da madrugada usa): a carteirinha "Vencida" (o cálculo
armazenado e a rotina diária DB-6) olhavam `context_today` — na rotina, o superusuário sem fuso dá o
dia UTC, e às 22h de Brasília a carteirinha que vale até hoje virava "Vencida".

Falha na 19.0.85.4.0: com um fuso inválido no parceiro da empresa (gravado por SQL ou importação),
`pytz.timezone` levantava `UnknownTimeZoneError` e derrubava a agenda, a régua e o MCP daquela
unidade; o `gz_base.hoje` cai no fuso padrão.
"""
from datetime import date, datetime, timedelta

from odoo.tests import TransactionCase, freeze_time, tagged

NOITE_UTC = datetime(2026, 10, 31, 1, 0, 0)   # 30/10 22h em Brasília


@tagged("post_install", "-at_install", "gz_clinica", "gz_b3")
class TestHojeDaUnidadeNaClinica(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.unidade = cls.env["res.company"].create({"name": "Unidade B3"})
        cls.unidade.partner_id.tz = "America/Sao_Paulo"
        cls.env.company.partner_id.tz = "America/Sao_Paulo"   # a rotina usa a empresa ativa

    def test_fuso_invalido_cai_no_padrao(self):
        self.env.cr.execute("UPDATE res_partner SET tz = 'Nao/Existe' WHERE id = %s",
                            [self.unidade.partner_id.id])
        self.unidade.partner_id.invalidate_recordset(["tz"])
        self.assertEqual(self.unidade._gz_fuso().zone, "America/Sao_Paulo")
        with freeze_time(NOITE_UTC):
            self.assertEqual(self.unidade._gz_hoje(), date(2026, 10, 30))

    def test_mesmo_dia_que_o_gz_base(self):
        from odoo.addons.gz_base.hoje import fuso, hoje
        tokyo = self.env["res.company"].create({"name": "Unidade B3 Tóquio"})
        tokyo.partner_id.tz = "Asia/Tokyo"
        with freeze_time(NOITE_UTC):
            for empresa in (self.unidade, tokyo):
                self.assertEqual(empresa._gz_hoje(), hoje(self.env, empresa))
                self.assertEqual(empresa._gz_fuso().zone, fuso(self.env, empresa).zone)

    def test_carteirinha_que_vale_hoje_nao_vence_as_22h(self):
        convenio = self.env["res.partner"].create({
            "name": "Convênio B3", "is_company": True, "is_convenio": True})
        paciente = self.env["res.partner"].create({"name": "Paciente B3", "is_paciente": True, "data_nascimento": "1985-01-01"})
        Carteirinha = self.env["gz.clinica.paciente.convenio"]
        carteirinha = Carteirinha.create({
            "paciente_id": paciente.id, "convenio_id": convenio.id,
            # obra 0512: a validade de partida é RELATIVA a hoje (era 30/10 + 30 = 29/11, fixa: a
            # carteirinha já nascia vencida depois dessa data e o teste ficava vermelho)
            "numero_identificacao": "B3-1",
            "data_validade": self.env.company._gz_hoje() + timedelta(days=30)})
        self.assertEqual(carteirinha.gz_situacao, "ok")
        # a validade "passa a ser" hoje (30/10) sem gravar o vínculo (como de um dia para o outro)
        self.env.flush_all()
        self.env.cr.execute("UPDATE gz_clinica_paciente_convenio SET data_validade = %s "
                            "WHERE id = %s", (date(2026, 10, 30), carteirinha.id))
        carteirinha.invalidate_recordset()
        rotina = Carteirinha.with_context(tz="UTC")
        with freeze_time(NOITE_UTC):
            rotina._cron_gz_carteirinhas_vencidas()
            carteirinha.invalidate_recordset()
            self.assertEqual(carteirinha.gz_situacao, "ok", "vale até hoje (30/10) na unidade")
            # e o cálculo, chamado por quem grava com o fuso em UTC, também
            carteirinha.with_context(tz="UTC").write({"numero_identificacao": "B3-2"})
            carteirinha.with_context(tz="UTC")._compute_gz_vencida()
            self.assertEqual(carteirinha.gz_situacao, "ok")
        with freeze_time(NOITE_UTC + timedelta(days=1)):
            rotina._cron_gz_carteirinhas_vencidas()
            carteirinha.invalidate_recordset()
            self.assertEqual(carteirinha.gz_situacao, "vencida", "no dia seguinte, vence")

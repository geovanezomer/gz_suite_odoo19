# -*- coding: utf-8 -*-
"""ARQ-1 (pacote B, 12/11/2026): "hoje" é o dia da UNIDADE, não o do servidor nem o do usuário.

Falha na 19.0.2.5.0: `odoo.addons.gz_base.hoje` não existia (o certo morava só no gz_clinica,
`res.company._gz_hoje`, e os financeiros não podiam usá-lo).
"""
from datetime import date, datetime, timedelta

from odoo import fields
from odoo.tests import TransactionCase, freeze_time, tagged

#: 30/10 às 22h em Brasília (UTC-3) = 31/10 01h UTC: a janela em que o dia UTC já é amanhã.
NOITE_UTC = datetime(2026, 10, 31, 1, 0, 0)
DIA_LOCAL = date(2026, 10, 30)


@tagged("post_install", "-at_install", "gz_base", "gz_b3")
class TestHojeDaUnidade(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env["res.company"].create({"name": "Unidade do teste de hoje"})
        cls.empresa.partner_id.tz = "America/Sao_Paulo"

    def test_hoje_e_o_dia_da_unidade_nao_o_utc(self):
        from odoo.addons.gz_base.hoje import hoje
        with freeze_time(NOITE_UTC):
            # o cenário do defeito: o servidor (UTC) já está em "amanhã"
            self.assertEqual(fields.Date.today(), DIA_LOCAL + timedelta(days=1))
            self.assertEqual(hoje(self.env, self.empresa), DIA_LOCAL)
            # o fuso do USUÁRIO não entra (navegador em Tóquio, mesma unidade)
            self.assertEqual(hoje(self.env(context={"tz": "Asia/Tokyo"}), self.empresa), DIA_LOCAL)

    def test_fuso_da_empresa_padrao_e_invalido(self):
        from odoo.addons.gz_base.hoje import FUSO_PADRAO, fuso, hoje
        outra = self.env["res.company"].create({"name": "Unidade em Tóquio"})
        outra.partner_id.tz = "Asia/Tokyo"
        with freeze_time(NOITE_UTC):
            self.assertEqual(hoje(self.env, outra), date(2026, 10, 31))
        outra.partner_id.tz = False
        self.assertEqual(fuso(self.env, outra).zone, FUSO_PADRAO)
        # fuso inválido gravado por SQL (o campo é seleção): cai no padrão, não derruba a rotina
        self.env.cr.execute("UPDATE res_partner SET tz = 'Nao/Existe' WHERE id = %s",
                            [outra.partner_id.id])
        outra.partner_id.invalidate_recordset(["tz"])
        self.assertEqual(fuso(self.env, outra).zone, FUSO_PADRAO)

    def test_fuso_e_pytz_como_o_resto_do_odoo_19(self):
        """O 19 usa pytz (`fields.Datetime.context_timestamp`); os chamadores do gz_clinica fazem
        `fuso.localize(...)`. O 20 trocou por zoneinfo — aqui não."""
        from odoo.addons.gz_base.hoje import fuso
        local = fuso(self.env, self.empresa).localize(datetime(2026, 10, 30, 22, 0))
        self.assertEqual(local.utcoffset(), timedelta(hours=-3))

    def test_sem_empresa_vale_a_ativa_e_momento_gravado(self):
        from odoo.addons.gz_base.hoje import agora, hoje
        self.env.user.company_ids |= self.empresa
        ativa = self.env(context={"allowed_company_ids": [self.empresa.id]})
        with freeze_time(NOITE_UTC):
            self.assertEqual(hoje(ativa), DIA_LOCAL)
            self.assertEqual(hoje(ativa, self.env["res.company"]), DIA_LOCAL)
        # um Datetime gravado (UTC ingênuo) no dia local dele
        self.assertEqual(hoje(self.env, self.empresa, momento=NOITE_UTC), DIA_LOCAL)
        local = agora(self.env, self.empresa, momento=NOITE_UTC)
        self.assertEqual((local.hour, local.utcoffset()), (22, timedelta(hours=-3)))

    def test_rotina_sem_fuso_no_usuario(self):
        """A rotina agendada roda como o superusuário, sem fuso: `context_today` dá o dia UTC."""
        from odoo.addons.gz_base.hoje import hoje
        rotina = self.env(user=self.env.ref("base.user_root"), context={"tz": "UTC"})
        with freeze_time(NOITE_UTC):
            self.assertEqual(fields.Date.context_today(rotina["res.partner"]),
                             DIA_LOCAL + timedelta(days=1))
            self.assertEqual(hoje(rotina, self.empresa), DIA_LOCAL)

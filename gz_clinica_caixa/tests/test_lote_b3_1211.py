# -*- coding: utf-8 -*-
"""ARQ-1 (pacote B, grupo B3, 12/11/2026): o dia do caixa é o dia da UNIDADE.

`fields.Date.context_today` dava o dia no fuso do USUÁRIO: quem opera com o fuso em branco (ou o
navegador em UTC) às 22h de Brasília abria o caixa de AMANHÃ — e no dia seguinte a tela dizia
"O caixa de hoje já foi fechado". Agora `odoo.addons.gz_base.hoje.hoje(env, unidade)`.

Falha na 19.0.1.5.0: o dia aberto às 22h com fuso UTC saía 31/10.
"""
from datetime import date, datetime

from odoo.tests import TransactionCase, freeze_time, tagged

NOITE_UTC = datetime(2026, 10, 31, 1, 0, 0)   # 30/10 22h em Brasília
DIA_LOCAL = date(2026, 10, 30)


@tagged("post_install", "-at_install", "gz_clinica_caixa", "gz_b3")
class TestDiaDoCaixaNaUnidade(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = "America/Sao_Paulo"
        cls.Dia = cls.env["gz.caixa.dia"]
        diario = cls.env["account.journal"].search(
            [("type", "=", "cash"), ("company_id", "=", cls.empresa.id)], limit=1)
        cls.empresa.write({"gz_caixa_journal_id": diario.id, "gz_caixa_fundo_troco": 100.0,
                           "gz_caixa_deposito_journal_id": False})
        # nenhum caixa anterior da empresa interfere (o mesmo arranjo do test_caixa)
        cls.Dia.sudo().search([("company_id", "=", cls.empresa.id)]).write({"estado": "fechado"})
        cls.env.cr.execute("UPDATE gz_caixa_dia SET data = data - 3650 WHERE company_id = %s",
                           (cls.empresa.id,))

    def test_abrir_as_22h_com_fuso_utc_abre_o_dia_da_unidade(self):
        noturno = self.Dia.with_context(tz="UTC")
        with freeze_time(NOITE_UTC):
            ultimo = noturno._gz_ultimo_fechado(self.empresa)
            contado = ultimo.fechamento_contado if ultimo else 100.0
            dia = self.Dia.browse(noturno.gz_abrir(contado))
            tela = noturno.gz_tela()
        self.assertEqual(dia.data, DIA_LOCAL)
        self.assertEqual(tela["hoje"], "30/10/2026")

    def test_valor_padrao_da_data(self):
        with freeze_time(NOITE_UTC):
            padrao = self.Dia.with_context(tz="UTC").default_get(["data"])["data"]
        self.assertEqual(str(padrao), "2026-10-30")

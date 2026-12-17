# -*- coding: utf-8 -*-
"""RT27 E5 — pendências numa lista só, avisos que não bloqueiam e atividade por resumo.

Vermelhos contra 19.0.18.12.0:

* T23 — perfil arquivado e duas naturezas de serviço passavam;
* T24 — o banner de pendências não mudava com a competência (os depends não a tinham, UX-7).
  Adaptado ao grupo A: a pendência que muda com a competência é a do período bloqueado; a da
  vigência com o botão ligado (texto do plano) é do grupo B;
* T25 — qualquer atividade "a fazer" na fatura fazia o aviso de rejeição ser pulado (UX-8).
"""
from datetime import date
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import freeze_time, tagged

from .rt27_comum import Rt27Comum


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e5")
class TestRt27Pendencias(Rt27Comum):

    def _texto_do_erro(self, fatura):
        with self.assertRaises(UserError) as ctx:
            fatura._prepare_nfse_payload()
        return str(ctx.exception)

    # ── T23 ───────────────────────────────────────────────────────────
    def test_t23_perfil_arquivado(self):
        fatura = self._fatura()
        fatura.action_post()
        self.perfil.active = False
        lista = fatura._gz_validar_pre_emissao()
        texto = [p for p in lista if "foi arquivado" in p]
        self.assertTrue(texto, "pendência do perfil arquivado: %s" % lista)
        self.assertIn(texto[0], self._texto_do_erro(fatura), "o mesmo texto na lista e no erro")
        self.assertIn("foi arquivado", fatura.l10n_br_fiscal_pendencias)

    def test_t23_duas_naturezas(self):
        outro = self.env["l10n_br.fiscal.service.profile"].create({
            "name": "Odontologia (RT27)", "service_code": "041201"})
        odonto = self.env["product.product"].create({
            "name": "Odonto", "type": "service", "l10n_br_fiscal_profile_id": outro.id})
        self.produto.l10n_br_fiscal_profile_id = self.perfil
        fatura = self._fatura(linhas=[
            (0, 0, {"product_id": self.produto.id, "quantity": 1, "price_unit": 100.0}),
            (0, 0, {"product_id": odonto.id, "quantity": 1, "price_unit": 50.0})])
        fatura.action_post()
        lista = fatura._gz_validar_pre_emissao()
        texto = [p for p in lista if "naturezas diferentes" in p]
        self.assertTrue(texto, lista)
        self.assertIn("Odontologia (RT27)", texto[0])
        self.assertIn(texto[0], self._texto_do_erro(fatura))

    # ── T24 ───────────────────────────────────────────────────────────
    @freeze_time("2027-01-05 13:00:00")
    def test_t24_banner_muda_com_a_competencia(self):
        self.empresa.sudo().sale_lock_date = date(2026, 12, 31)
        fatura = self._fatura(data=date(2027, 1, 5))
        self.assertNotIn("período bloqueado", fatura.l10n_br_fiscal_pendencias or "")
        fatura.taxable_supply_date = date(2026, 12, 31)
        self.assertIn("período bloqueado", fatura.l10n_br_fiscal_pendencias or "")

    # ── T25 ───────────────────────────────────────────────────────────
    def test_t25_atividade_mesmo_com_outra_a_fazer(self):
        fatura = self._fatura()
        todo = self.env.ref("mail.mail_activity_data_todo")
        fatura.activity_schedule(activity_type_id=todo.id, summary="Outro assunto qualquer",
                                 user_id=self.env.user.id)
        fatura._gz_avisar_erro_fiscal("recusada no teste")
        resumos = fatura.activity_ids.mapped("summary")
        self.assertIn("NFS-e rejeitada: %s" % (fatura.name or ""), resumos)
        fatura._gz_avisar_erro_fiscal("de novo")
        self.assertEqual(len(fatura.activity_ids), 2, "não empilha a mesma")

    # ── T26 ───────────────────────────────────────────────────────────
    def _avisos_em(self, agora, data, competencia):
        with freeze_time(agora):
            fatura = self._fatura(data=data, taxable_supply_date=competencia)
            return fatura._gz_rt_avisos(), fatura.l10n_br_fiscal_avisos

    def test_t26_quinto_dia_util(self):
        # Jan/2027: 1º é feriado; 4, 5, 6, 7 e 8 são os cinco dias úteis.
        avisos, faixa = self._avisos_em("2027-01-08 15:00:00", date(2027, 1, 8),
                                        date(2026, 12, 31))
        self.assertEqual(avisos, [])
        self.assertFalse(faixa)
        avisos, faixa = self._avisos_em("2027-01-11 15:00:00", date(2027, 1, 11),
                                        date(2026, 12, 31))
        self.assertEqual(len(avisos), 1)
        self.assertIn("08/01/2027", avisos[0])
        self.assertIn("fora do prazo", faixa)
        # Fev/2027: 1 a 5 são os cinco dias úteis.
        avisos, _faixa = self._avisos_em("2027-02-08 15:00:00", date(2027, 2, 8),
                                         date(2027, 1, 31))
        self.assertEqual(len(avisos), 1)
        self.assertIn("05/02/2027", avisos[0])

    # ── T27 ───────────────────────────────────────────────────────────
    def test_t27_forcar_nao_pula_bloqueio(self):
        fatura = self._fatura()
        fatura.action_post()
        self.perfil.active = False
        enviados = []
        cliente = type("Focus", (), {"emit_nfse": lambda s, ref, p: enviados.append(ref)})()
        with patch.object(type(self.empresa), "_get_fiscal_api_client", lambda s: cliente), \
                self.assertRaisesRegex(UserError, "foi arquivado"):
            fatura.gz_emitir_nota(forcar=True)
        self.assertEqual(enviados, [], "nada foi enviado à Focus")
        self.assertEqual(fatura.l10n_br_fiscal_state, "not_sent")

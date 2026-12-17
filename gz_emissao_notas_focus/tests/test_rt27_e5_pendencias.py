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

from .rt27_comum import Rt27Botao, Rt27Comum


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


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e5")
class TestRt27AvisoTardio(Rt27Botao):
    """Aviso de emissão tardia (decisão do dono, 17/12): só na regra de 2027 com empresa do regime
    regular, limite dia 15 do mês seguinte à competência (apuração assistida)."""

    # ── T26 ───────────────────────────────────────────────────────────
    # Aviso de emissão tardia (decisão do dono, 17/12): só regra 2027 + empresa regular, limite
    # dia 15 do mês seguinte à competência; vencimento = último dia útil do mês seguinte.
    def _avisos_em(self, agora, data, competencia):
        with freeze_time(agora):
            fatura = self._fatura(data=data, taxable_supply_date=competencia)
            return fatura._gz_rt_avisos(), fatura.l10n_br_fiscal_avisos

    def _ligar_2027(self):
        self._ligar()

    def test_t26_sem_aviso_na_regra_2026(self):
        self.assertFalse(self.empresa.gz_rt_ativo)
        avisos, faixa = self._avisos_em("2027-03-20 15:00:00", date(2027, 3, 20),
                                        date(2027, 1, 31))
        self.assertEqual(avisos, [])
        self.assertFalse(faixa)
        # Reforma ligada, mas a competência é de 2026: regra 2026, sem aviso.
        self._ligar_2027()
        avisos, _faixa = self._avisos_em("2027-01-20 15:00:00", date(2027, 1, 20),
                                         date(2026, 12, 31))
        self.assertEqual(avisos, [])

    def test_t26_sem_aviso_no_simples(self):
        self._ligar_2027()
        self.empresa.l10n_br_tax_regime = "simples"
        self.assertEqual(self.empresa.gz_rt_regime_ibscbs, "simples_das")
        avisos, faixa = self._avisos_em("2027-02-20 15:00:00", date(2027, 2, 20),
                                        date(2027, 1, 31))
        self.assertEqual(avisos, [])
        self.assertFalse(faixa)

    def test_t26_ate_o_dia_15_sem_aviso(self):
        self._ligar_2027()
        self.assertEqual(self.empresa.gz_rt_regime_ibscbs, "regular")
        avisos, faixa = self._avisos_em("2027-02-15 15:00:00", date(2027, 2, 15),
                                        date(2027, 1, 31))
        self.assertEqual(avisos, [])
        self.assertFalse(faixa)
        avisos, _faixa = self._avisos_em("2027-02-02 15:00:00", date(2027, 2, 2),
                                         date(2027, 1, 31))
        self.assertEqual(avisos, [])

    def test_t26_dia_16_avisa_com_o_vencimento(self):
        self._ligar_2027()
        # Competência 31/01/2027: apuração 15/02/2027; fevereiro/2027 termina num
        # domingo (28/02), então o vencimento é sexta, 26/02/2027.
        avisos, faixa = self._avisos_em("2027-02-16 15:00:00", date(2027, 2, 16),
                                        date(2027, 1, 31))
        self.assertEqual(avisos, [
            "Esta nota da competência 01/2027 não entrou na apuração assistida de 15/02/2027. "
            "Inclua o ajuste na apuração antes de pagar a CBS (vence em 26/02/2027). "
            "Nada foi bloqueado."])
        self.assertIn("não entrou na apuração assistida", faixa)

    def test_t26_vencimento_em_fim_de_semana(self):
        self._ligar_2027()
        # Último dia do mês seguinte num sábado: 31/07/2027 (competência 06/2027) -> vence sexta 30/07/2027.
        avisos, _faixa = self._avisos_em("2027-07-16 15:00:00", date(2027, 7, 16),
                                         date(2027, 6, 30))
        self.assertIn("apuração assistida de 15/07/2027", avisos[0])
        self.assertIn("vence em 30/07/2027", avisos[0])
        # Num domingo: 31/10/2027 (competência 09/2027) -> vence sexta 29/10/2027.
        avisos, _faixa = self._avisos_em("2027-10-16 15:00:00", date(2027, 10, 16),
                                         date(2027, 9, 30))
        self.assertIn("vence em 29/10/2027", avisos[0])

    def test_t26_estorno_e_aviso_leem_o_mesmo_vencimento(self):
        self._ligar_2027()
        with freeze_time("2027-02-16 15:00:00"):
            fatura = self._fatura(data=date(2027, 2, 16), taxable_supply_date=date(2027, 1, 31))
            self.assertEqual(fatura._gz_rt_vencimento_cbs(), date(2027, 2, 26))

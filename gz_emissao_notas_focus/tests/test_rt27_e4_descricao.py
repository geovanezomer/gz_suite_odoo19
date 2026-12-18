# -*- coding: utf-8 -*-
"""RT27 E4 — Lei 12.741 sem regex (F3) e descrição da NFS-e (F4).

Vermelhos contra 19.0.18.12.0 (todos pelo payload, que já existia):

* T18 — o percentual federal saía de regex no NOME do imposto: a CSLL renomeada "Retenção
  Serviços" sumia do percentual (6,15% → 5,15%);
* T19 — a descrição levava "[RECN]" e a linha de R$ 0,00;
* T20 — os marcadores do modelo não eram trocados; marcador desconhecido passava;
* T21 — descrição acima de 1.000 caracteres (xDescServ) ia assim mesmo.

Decisão do dono (17/12): os percentuais da Lei 12.741 ficam COMO HOJE (sem ramo de 2027) e não
há texto de CBS/IBS em `informacoes_complementares` (T22 saiu do plano).
"""
from datetime import date

from odoo.exceptions import UserError
from odoo.tests import freeze_time, tagged

from .rt27_comum import Rt27Comum


@tagged("post_install", "-at_install", "gz_rt27", "gz_rt27_e4")
class TestRt27Descricao(Rt27Comum):

    def _payload(self, fatura):
        fatura.action_post()
        return fatura._prepare_nfse_payload()

    # Emissão em 2026 (com PIS/COFINS retidos): a regra da retenção lê o hoje da unidade
    # (RT27 fase 1) — sem o relógio fixo o teste mudaria sozinho em 01/01/2027.
    @freeze_time("2026-12-10 13:00:00")
    def test_t18_percentual_nao_depende_do_nome(self):
        self.csll_ret.name = "Retenção Serviços"
        self.irrf_ret.name = "Retenção na fonte"
        payload = self._payload(self._fatura())
        self.assertEqual(payload["percentual_total_tributos_federais"], "6.15",
                         "0,65 + 3 + 1 + 1,5 — como hoje, pelo campo técnico")
        self.assertEqual(payload["percentual_total_tributos_estaduais"], "0.00")
        self.assertEqual(payload["percentual_total_tributos_municipais"], "0.00")

    def test_t19_sem_codigo_interno_e_sem_linha_zero(self):
        fatura = self._fatura(linhas=[
            (0, 0, {"product_id": self.produto.id, "name": "[RECN] Administração de convênio",
                    "quantity": 1, "price_unit": 29494.19,
                    "tax_ids": [(6, 0, (self.iss | self.retencoes).ids)]}),
            (0, 0, {"product_id": self.produto.id, "name": "[RECN] Taxa", "quantity": 1,
                    "price_unit": 0.0})])
        descricao = self._payload(fatura)["descricao_servico"]
        self.assertNotIn("[RECN]", descricao)
        self.assertNotIn("R$ 0.00", descricao)
        self.assertEqual(descricao, "Administração de convênio - R$ 29494.19")

    def test_t20_marcadores_sem_format(self):
        self.cliente.name = "Coop {0.__class__} {valor}"
        fatura = self._fatura(data=date(2026, 12, 10), l10n_br_service_description=(
            "Serviços para {cooperativa}, competência {competencia}, valor {valor}."))
        self.assertEqual(
            self._payload(fatura)["descricao_servico"],
            "Serviços para Coop {0.__class__} {valor}, competência 12/2026, valor 29.494,19.",
            "uma passada: o nome do cliente não é reinterpretado")

    def test_t20_marcador_desconhecido_vira_pendencia(self):
        fatura = self._fatura(l10n_br_service_description="{cooperativa.__class__} {ouro}")
        fatura.action_post()
        with self.assertRaisesRegex(UserError, "marcador desconhecido"):
            fatura._prepare_nfse_payload()
        self.assertEqual(fatura._gz_descricao_servico(), "{cooperativa.__class__} {ouro}",
                         "fica literal, sem exceção")
        self.assertIn("{ouro}", " ".join(fatura._gz_pendencias_descricao()))

    def test_t21_descricao_longa_recusa_sem_cortar(self):
        fatura = self._fatura(l10n_br_service_description="x" * 1001)
        fatura.action_post()
        with self.assertRaisesRegex(UserError, "1001 caracteres"):
            fatura._prepare_nfse_payload()
        self.assertEqual(len(fatura._gz_descricao_servico()), 1001)

    def test_metodo_velho_avisa_no_log(self):
        """F3 tempo 2: `_get_fiscal_tax_values` continua, avisando a cada chamada (30 dias)."""
        fatura = self._fatura()
        logger = "odoo.addons.gz_emissao_notas_focus.models.account_move"
        with self.assertLogs(logger, "WARNING") as captura:
            fatura._get_fiscal_tax_values()
        self.assertIn("método marcado para remoção chamado: account.move._get_fiscal_tax_values",
                      "\n".join(captura.output))

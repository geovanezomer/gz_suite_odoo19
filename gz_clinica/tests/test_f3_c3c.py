# -*- coding: utf-8 -*-
"""Obra ARQ, F3 etapa 3c — decisões 6 e 8 do dono (15/12/2026), no núcleo. Cada teste falha no
`d3457f8`:

* decisão 6: a saída pelo termo cobra a multa do DIA DO PEDIDO (a geração do termo). O núcleo só
  aceita o dia com a marca do servidor: o `gz_multa_dia` mandado pelo cliente não vale;
* decisão 8: desfazer a saída com a fatura da multa emitida E com NFS-e: o estorno contábil segue
  (REAUD-3) e o módulo de notas, quando instalado, abre a tarefa do financeiro para cancelar a
  nota — nada é cancelado automaticamente.
"""
from dateutil.relativedelta import relativedelta

from odoo.tests import new_test_user, tagged

from . import test_f3_c3_reaud as c3
from .test_f3_sabatina import _BaseSabatina
from ..models.gz_marcas import MARCA
from ..models import vinculo_contrato

#: pelo nome (no `d3457f8` a constante não existe: o teste falha, não a carga do módulo)
MARCA_DIA_DO_PEDIDO = getattr(vinculo_contrato, "MARCA_DIA_DO_PEDIDO", "gz_multa_do_pedido")


@tagged("post_install", "-at_install", "gz_f3", "gz_f3_c3c")
class TestF3C3cNucleo(_BaseSabatina):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.gestor_c3 = new_test_user(
            cls.env, login="f3_c3c_gestor", company_id=cls.unidade.id,
            company_ids=[(6, 0, cls.unidade.ids)],
            groups="base.group_user,gz_clinica.group_gestor")

    _sair_com_multa_emitida = c3.TestF3C3Reauditoria._sair_com_multa_emitida

    # ── decisão 6 ────────────────────────────────────────────────────────
    def test_dec6_a_saida_cobra_a_multa_do_dia_do_pedido(self):
        self._com_clausula()
        fam = self._familia(meses=2, n=1)
        dep = fam.vinculos_dependentes
        pedido = self._hoje() - relativedelta(days=35)
        do_pedido = dep._gz_multa_propria_na_saida(pedido)["valor"]
        de_hoje = dep._gz_multa_propria_na_saida()["valor"]
        self.assertNotEqual(do_pedido, de_hoje, "premissa: o valor muda com o tempo")
        dep.sudo().with_context(**{MARCA_DIA_DO_PEDIDO: MARCA, "gz_multa_dia": pedido}).write(
            {"ativo": False})
        self.assertEqual(self._multas(dep).valor, do_pedido)

    def test_dec6_o_dia_mandado_pelo_cliente_nao_vale(self):
        self._com_clausula()
        fam = self._familia(meses=2, n=1)
        dep = fam.vinculos_dependentes
        de_hoje = dep._gz_multa_propria_na_saida()["valor"]
        dep.with_context(**{MARCA_DIA_DO_PEDIDO: True,
                            "gz_multa_dia": self._hoje() - relativedelta(days=35)}).write(
            {"ativo": False})
        self.assertEqual(self._multas(dep).valor, de_hoje)

    def test_dec6_o_dia_do_pedido_e_o_da_unidade(self):
        """A geração às 01h30 UTC é o dia anterior na unidade (UTC-3)."""
        fam = self._familia(meses=2, n=1)
        dep = fam.vinculos_dependentes
        hoje = self._hoje()
        momento = "%s 01:30:00" % hoje
        self.assertEqual(dep._gz_dia_do_pedido_da_saida(momento), hoje - relativedelta(days=1))
        self.assertIsNone(dep._gz_dia_do_pedido_da_saida(False))

    # ── decisão 8 ────────────────────────────────────────────────────────
    def test_dec8_desfazer_com_nfse_emitida_abre_a_tarefa_do_financeiro(self):
        Move = self.env["account.move"]
        if "l10n_br_fiscal_state" not in Move._fields:
            self.skipTest("o módulo de notas (gz_emissao_notas_focus) não está instalado")
        _fam, dep, multa = self._sair_com_multa_emitida()
        fatura = multa.fatura_id.sudo()
        fatura.write({"l10n_br_fiscal_state": "authorized", "l10n_br_fiscal_ref": "REF-3C",
                      "l10n_br_fiscal_number": "987"})
        dep.with_user(self.gestor_c3).gz_desfazer_saida("Saída por engano (3c)")
        self.assertTrue(dep.ativo)
        fatura.invalidate_recordset()
        self.assertEqual(fatura.payment_state, "reversed", "o estorno contábil segue (REAUD-3)")
        self.assertEqual(fatura.l10n_br_fiscal_state, "authorized",
                         "a NFS-e não é cancelada automaticamente")
        tarefa = self.env["mail.activity"].sudo().search([
            ("res_model", "=", "account.move"), ("res_id", "=", fatura.id),
            ("summary", "like", "Cancelar a NFS-e")])
        self.assertEqual(len(tarefa), 1, "o financeiro recebe a tarefa de cancelar a nota")
        self.assertIn("987", str(tarefa.note))

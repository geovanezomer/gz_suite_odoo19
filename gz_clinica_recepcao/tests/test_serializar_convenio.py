# -*- coding: utf-8 -*-
"""O serializador da extensão lia `nome_titular`, que nunca existiu.

Auditoria 22/09/2026: AttributeError para todo paciente com convênio
ativo — a busca, o painel e a edição da extensão quebravam justamente
para os associados. Falha contra o código anterior.
"""
from datetime import datetime

from odoo.tests import TransactionCase, tagged

from odoo.addons.gz_clinica_recepcao.controllers.api import _serialize_partner


@tagged("post_install", "-at_install", "gz_recepcao")
class TestSerializarConvenio(TransactionCase):

    def test_associado_dependente_serializa_com_o_titular(self):
        convenio = self.env["res.partner"].create({
            "name": "Coop (extensão)", "is_company": True,
            "is_convenio": True})
        titular = self.env["res.partner"].create(
            {"name": "Titular (extensão)", "is_paciente": True})
        filho = self.env["res.partner"].create(
            {"name": "Filho (extensão)", "is_paciente": True})
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        Vinculo.create({"paciente_id": titular.id,
                        "convenio_id": convenio.id,
                        "numero_identificacao": "UC-EXT"})
        Vinculo.create({"paciente_id": filho.id, "convenio_id": convenio.id,
                        "tipo_titularidade": "dependente",
                        "titular_id": titular.id,
                        "numero_identificacao": "UC-EXT"})
        dados = _serialize_partner(filho)
        self.assertIn("Titular (extensão)", str(dados))


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_a3")
class TestSerializarUpgrade(TransactionCase):
    """Upgrade clínico, A3: CPF do `vat` e data e hora da extensão."""

    def test_cpf_e_o_vat_do_cadastro(self):
        com_cpf = self.env["res.partner"].create({
            "name": "Com CPF (extensão)", "is_paciente": True,
            "vat": "529.982.247-25"})
        sem_cpf = self.env["res.partner"].create(
            {"name": "Sem CPF (extensão)", "is_paciente": True})
        self.assertEqual(_serialize_partner(com_cpf)["cpf"], "529.982.247-25")
        self.assertEqual(_serialize_partner(sem_cpf)["cpf"], "")

    def test_data_hora_da_extensao_vira_utc(self):
        from odoo.addons.gz_clinica_recepcao.controllers.api import (
            _utc_ingenuo,
        )
        esperado = datetime(2026, 8, 5, 17, 30)
        for valor in ("2026-08-05 17:30:00", "2026-08-05T17:30:00",
                      "2026-08-05T17:30:00Z", "2026-08-05T17:30:00.000Z",
                      "2026-08-05T14:30:00-03:00"):
            with self.subTest(valor=valor):
                self.assertEqual(_utc_ingenuo(valor), esperado)
        for invalido in (None, "", "2026-08-05", "amanhã às 10h", 1754415000):
            with self.subTest(valor=invalido):
                self.assertIsNone(_utc_ingenuo(invalido))

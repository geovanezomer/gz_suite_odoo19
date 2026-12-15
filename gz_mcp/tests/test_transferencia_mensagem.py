# -*- coding: utf-8 -*-
"""`transferencia_executar` em modo grupo: a mensagem descreve o lançamento real.

Depois da T15 (D-9) as pernas de grupo não lançam mais no banco: ficam na
conta de transferências internas de cada empresa e o banco só muda quando a
linha do extrato é conciliada. A mensagem antiga ("o saldo de X diminuiu e o
de Y aumentou") induzia o usuário a conferir o banco na hora e achar erro.

O wizard é isolado (create/action_transferir simulados): o que se testa aqui
é o texto da ferramenta; o lançamento é coberto em
gz_financeiro_br/tests/test_transferencia_grupo_d9.py.
"""
from unittest.mock import patch

from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install", "gz_transferencia_mensagem")
class TestTransferenciaMensagem(TransactionCase):

    def test_grupo_diz_que_o_banco_muda_na_conciliacao(self):
        Transf = self.env["gz.transferencia"]
        banco = self.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", self.env.company.id)],
            limit=1)
        destino = self.env["res.company"].create({"name": "GZ T Destino Msg"})
        wizard = Transf.new({
            "modo": "grupo", "valor": 10.0,
            "company_id": self.env.company.id,
            "journal_origem_id": banco.id,
            "empresa_destino_id": destino.id,
        })
        with patch.object(type(Transf), "create", return_value=wizard), \
                patch.object(type(Transf), "action_transferir", return_value={}):
            r = self.env["ai.tool"]._gz_transferencia_executar({
                "valor": 10.0, "modo": "grupo",
                "journal_origem_id": banco.id,
                "empresa_destino_id": destino.id,
            })
        mensagem = r["mensagem"]
        self.assertNotIn("diminuiu", mensagem)
        self.assertNotIn("aumentou", mensagem)
        self.assertIn("conta de transferências internas", mensagem)
        self.assertIn("linhas do extrato forem conciliadas", mensagem)
        self.assertIn(self.env.company.name, mensagem)
        self.assertIn(destino.name, mensagem)

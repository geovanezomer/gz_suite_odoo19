# -*- coding: utf-8 -*-
"""FR4 (auditoria funcional do r3, S.3-1, MÉDIO): o termo novo do pedido "Só titular".

`_gz_refazer_termos` montava o domínio dos termos novos com a precedência implícita do Odoo
(`["|", "&", A, B] + [C, D]` = `((A e B) ou C) e D`): sem dependente a refazer, `D` era falso e o
termo novo do TITULAR — criado — não era achado. Saía "O termo não foi gerado" no "Gerar novo termo"
de um pedido só do titular (e a correção da Gestão de Contratos desfazia tudo).

Vermelho contra `r3`: o teste abaixo (o "Gerar novo termo" recusava)."""
from odoo.tests import HttpCase, tagged

from .test_cadastro_titular import DADOS_TITULAR, _foto, _Pagina


@tagged("post_install", "-at_install", "gz_up_fr4")
class TestFR4SoTitular(_Pagina, HttpCase):

    def test_gerar_novo_termo_do_pedido_so_titular(self):
        self._ate_o_formulario()
        dados = dict(DADOS_TITULAR, foto_conta=_foto(), foto_documento=_foto())
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dados)["ok"])
        self.assertTrue(self._rpc("/adesao/api/enviar", dependentes=[], aceite=True)["ok"])
        adesao = self._adesao()
        self.assertFalse(adesao.dependente_ids, "o pedido é \"Só titular\"")
        termo = adesao._gz_termos()[:1]
        self.assertTrue(termo, "o termo de adesão nasceu no envio")
        termo.sudo()._gz_interno().write({"estado": "recusado"})
        adesao.invalidate_recordset()
        adesao.sudo()._gz_novo_termo()
        novo = adesao._gz_termos().filtered(lambda c: c.estado != "assinado")
        self.assertTrue(novo and novo != termo, "o termo novo do titular é achado")
        self.assertEqual(novo.vinculo_id, adesao.titular_vinculo_id)

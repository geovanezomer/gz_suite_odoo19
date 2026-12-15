# -*- coding: utf-8 -*-
"""FR3 (22/10/2026): os ganchos do autoatendimento para o R3 da Gestão de Contratos — pequenos, com
o comportamento de sempre como padrão; a área os estende por herança.

* `_gz_situacao_termo` — a situação de cada termo na lista "Termos" da conferência (a área diz
  "Substituído");
* `_gz_dominio_sem_assinatura_extra` — o que mais tira um pedido do encerramento automático de
  30 dias (a área tira quem assinou e espera só a reassinatura de uma correção — CT1);
* a tela "Revise e assine" desenha "Confira o que mudou" quando o servidor manda `mudou` (provado
  no navegador pelo tour do `gz_portal_recepcao`; aqui, só que o bundle tem o bloco).

Vermelhos (na `r2` os ganchos não existem): `test_situacao_do_termo_pelo_gancho`,
`test_encerramento_automatico_respeita_o_gancho`, `test_tela_de_assinar_tem_o_bloco`. Guarda:
`test_padrao_igual_ao_de_antes`.
"""
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from odoo import fields
from odoo.tests import TransactionCase, tagged

from .test_conferencia import _Cenario


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fr3")
class TestP3GanchosR3(_Cenario, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar()

    def _parado(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, nomes=["Ana Gancho Lima"],
                              termo="em_assinatura", estado="aguardando_assinatura")
        pedido.write({"enviada_em": fields.Datetime.now() - timedelta(days=40)})
        return pedido

    def test_padrao_igual_ao_de_antes(self):
        """Guarda: sem extensão, a situação é o estado do termo e o encerramento acha o parado."""
        pedido = self._parado()
        termo = pedido.contrato_id
        self.assertEqual(pedido._gz_situacao_termo(termo), "Em assinatura")
        self.assertIn("Em assinatura", str(pedido.termos_html))
        corte = fields.Datetime.now() - timedelta(days=30)
        self.assertIn(pedido, pedido._gz_sem_assinatura(self.emp_a, corte, 50))

    def test_situacao_do_termo_pelo_gancho(self):
        pedido = self._parado()
        Classe = type(self.env["gz.clinica.adesao"])
        with patch.object(Classe, "_gz_situacao_termo", lambda s, t, e=None: "Situação da área",
                          create=True):
            pedido.invalidate_recordset(["termos_html"])
            self.assertIn("Situação da área", str(pedido.termos_html))

    def test_encerramento_automatico_respeita_o_gancho(self):
        pedido = self._parado()
        Classe = type(self.env["gz.clinica.adesao"])
        corte = fields.Datetime.now() - timedelta(days=30)
        with patch.object(Classe, "_gz_dominio_sem_assinatura_extra",
                          lambda s: [("id", "!=", pedido.id)], create=True):
            self.assertNotIn(pedido, pedido._gz_sem_assinatura(self.emp_a, corte, 50))

    def test_tela_de_assinar_tem_o_bloco(self):
        js = (Path(__file__).parents[1] / "static" / "src" / "js" / "gz_adesao.js").read_text()
        self.assertIn("function blocoMudou(rv)", js)
        self.assertIn('"data-gz-mudou": "1"', js)
        self.assertIn("[mudou, resumo, ler, termo, assinar, nota, area, depois]", js)

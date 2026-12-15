# -*- coding: utf-8 -*-
"""Obra 2811, frente D2 (F4.1 e F4.2, ENG-7/ODO-5): as Definições da Assinatura.

* F4.2: validade do código, tentativas, códigos por link e as margens do timbrado viram constantes
  da suíte. A produção usa o padrão desde 25/09/2026 (MCP, 28/11) e nenhum teste muda essas chaves.
  O parâmetro gravado FICA e é ignorado, com aviso no log.
* F4.1: "percorrer o documento", "Li o documento" e "cópia ao concluir" vão para o modo
  desenvolvedor e continuam valendo pela chave.

Vermelho no código antigo (a0d3e60): `gz_ler` devolvia o valor gravado, e as três opções estavam
à mostra.
"""
from lxml import etree

from odoo.tests import TransactionCase, tagged

#: as constantes esperadas (as de `gz_sign_config.CONSTANTES`)
CONSTANTES = {"codigo_validade_min": 10, "codigo_tentativas": 5, "codigo_envios_max": 10,
              "timbrado_topo_mm": 45, "timbrado_base_mm": 30}


@tagged("post_install", "-at_install", "gz_s_d2")
class TestS2811ConstantesDaAssinatura(TransactionCase):

    def test_parametro_gravado_e_ignorado_e_avisado(self):
        icp = self.env["ir.config_parameter"].sudo()
        for chave in CONSTANTES:
            icp.set_param("gz_sign." + chave, "3")
        with self.assertLogs("odoo.addons.gz_sign.models.gz_sign_config", "WARNING") as log:
            cfg = self.env["gz.sign.config"].gz_ler()
            # (no código antigo nada avisava: o `assertLogs` sozinho já fica vermelho)
        self.assertEqual({c: cfg[c] for c in CONSTANTES}, CONSTANTES)
        from odoo.addons.gz_sign.models import gz_sign_config
        self.assertEqual(getattr(gz_sign_config, "CONSTANTES", None), CONSTANTES)
        self.assertEqual(len(log.output), len(CONSTANTES))
        # o parâmetro ficou no banco (nada se apaga)
        self.assertEqual(icp.get_param("gz_sign.codigo_validade_min"), "3")

    def test_parametro_igual_ou_ausente_nao_avisa(self):
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("gz_sign.codigo_validade_min", "10")
        icp.set_param("gz_sign.timbrado_topo_mm", False)
        with self.assertNoLogs("odoo.addons.gz_sign.models.gz_sign_config", "WARNING"):
            cfg = self.env["gz.sign.config"].gz_ler()
        self.assertEqual(cfg["codigo_validade_min"], 10)
        self.assertEqual(cfg["timbrado_topo_mm"], 45)

    def test_o_que_o_dono_decide_continua_pela_chave(self):
        """O que NÃO virou constante (a produção ou os testes variam) segue o parâmetro."""
        icp = self.env["ir.config_parameter"].sudo()
        icp.set_param("gz_sign.lembrete_max", "7")
        icp.set_param("gz_sign.leitura_obrigatoria", False)
        cfg = self.env["gz.sign.config"].gz_ler()
        self.assertEqual(cfg["lembrete_max"], 7)
        self.assertFalse(cfg["leitura_obrigatoria"])


@tagged("post_install", "-at_install", "gz_s_d2")
class TestS2811TelaDaAssinatura(TransactionCase):

    def _setting(self, arch, campo):
        [no] = arch.xpath("//app[@name='gz_sign']//setting[.//field[@name='%s']]" % campo)
        return no

    def test_tecnico_no_modo_desenvolvedor_e_constante_so_leitura(self):
        vista = self.env.ref("gz_sign.res_config_settings_view_form_gz_sign")
        arch = vista._get_combined_arch()
        for campo in ("gz_sign_percorrer_documento", "gz_sign_leitura_obrigatoria",
                      "gz_sign_copia_conclusao"):
            self.assertEqual(self._setting(arch, campo).get("groups"), "base.group_no_one", campo)
        for campo in ("gz_sign_codigo_validade_min", "gz_sign_codigo_tentativas",
                      "gz_sign_codigo_envios_max", "gz_sign_timbrado_topo_mm",
                      "gz_sign_timbrado_base_mm"):
            [no] = arch.xpath("//field[@name='%s']" % campo)
            self.assertEqual(no.get("readonly"), "1", campo)
        # o que fica à mostra: os canais do link, a validade, os lembretes e o código
        cliente = etree.fromstring(self.env["res.config.settings"].get_view(
            vista.id, "form")["arch"])
        for campo in ("gz_sign_link_email", "gz_sign_link_whatsapp", "gz_sign_validade_dias",
                      "gz_sign_lembrete_ativo", "gz_sign_codigo_exigir"):
            self.assertNotEqual(self._setting(cliente, campo).get("invisible"), "1", campo)

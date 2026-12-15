# -*- coding: utf-8 -*-
"""FW1 (22/10/2026): o -u não religa as rotinas dos termos que o dono desligou em produção
("Termos: gerar e enviar ao titular", "Termos assinados: aviso de vencimento do link"). Recarregar
o XML como no -u (modo update, sem noupdate) mantém a rotina desligada; com `active` no XML, o
aviso de vencimento voltava a True."""
from odoo.tests import TransactionCase, tagged
from odoo.tools import convert_file


@tagged("post_install", "-at_install", "gz_up_fw1")
class TestFw1CronsNaoReligam(TransactionCase):

    def test_update_nao_religa(self):
        crons = self.env.ref("gz_contratos_clinica.cron_gz_termos_enviar") \
            | self.env.ref("gz_contratos_clinica.cron_gz_termo_link_aviso_vencimento") \
            | self.env.ref("gz_contratos_clinica.cron_gz_termo_link_expurgo")
        crons.write({"active": False})
        for arquivo in ("data/termos_data.xml", "data/termo_link_dados.xml"):
            convert_file(self.env, "gz_contratos_clinica", arquivo, {}, mode="update",
                         noupdate=False)
        crons.invalidate_recordset()
        self.assertEqual(set(crons.mapped("active")), {False})

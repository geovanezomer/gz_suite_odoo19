# -*- coding: utf-8 -*-


def migrate(cr, version):
    # Larguras gravadas sobre a base errada (medida depois de forçar o
    # chatter ao tamanho do conteúdo): todos voltam ao padrão do Odoo.
    cr.execute("UPDATE res_users SET gz_chatter_extra = 0 "
               "WHERE gz_chatter_extra IS NOT NULL AND gz_chatter_extra != 0")

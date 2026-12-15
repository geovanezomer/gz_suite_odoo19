# -*- coding: utf-8 -*-
"""UIX-08 (avaliação de 11/11/2026): as categorias do caixa trocam o emoji pelo ícone do Odoo
(`fa-*`). As de partida estão em `noupdate` — o -u não as regrava, daí esta migração. Emoji que não
é das de partida (cadastrado à mão) vira `fa-money`, o mesmo padrão que a tela já aplica."""

DE_PARA = {"💧": "fa-tint", "☕": "fa-coffee", "🧽": "fa-shower", "📎": "fa-paperclip",
           "🔧": "fa-wrench", "✏️": "fa-pencil", "✏": "fa-pencil", "🏦": "fa-university",
           "➕": "fa-plus", "🩺": "fa-stethoscope", "💵": "fa-money"}


def migrate(cr, version):
    cr.execute("SELECT id, icone FROM gz_caixa_categoria WHERE icone IS NULL OR icone NOT LIKE 'fa-%%'")
    for categoria_id, icone in cr.fetchall():
        cr.execute("UPDATE gz_caixa_categoria SET icone = %s WHERE id = %s",
                   (DE_PARA.get((icone or "").strip(), "fa-money"), categoria_id))

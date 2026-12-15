# -*- coding: utf-8 -*-
"""O rodapé do aviso interno ficou genérico (03/10/2026): a linha "onde se
configura" passa para o CORPO dos três templates do autoatendimento. Eles são
noupdate (as edições do usuário ficam), então a linha é acrescentada aqui,
e só se ainda não estiver lá — o resto do texto não é tocado."""
from odoo import SUPERUSER_ID, api

LINHA = ('<p style="margin:22px 0 0 0;font-size:12px;line-height:18px;color:#a1a1a6;">'
         'Quem recebe e em quais momentos: Configurações → Clínica → Autoatendimento → '
         'Avisar por e-mail.</p>')


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    for xmlid in ("mail_template_aviso_enviada", "mail_template_aviso_assinado",
                  "mail_template_aviso_atrasada"):
        template = env.ref("gz_clinica_adesao.%s" % xmlid, raise_if_not_found=False)
        if not template:
            continue
        for lang in ("pt_BR", "en_US"):
            corpo = template.with_context(lang=lang).body_html or ""
            if "Quem recebe e em quais momentos" in corpo or "</div>" not in corpo:
                continue
            i = corpo.rindex("</div>")
            template.with_context(lang=lang).body_html = corpo[:i] + LINHA + corpo[i:]

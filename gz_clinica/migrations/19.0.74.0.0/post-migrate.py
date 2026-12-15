# -*- coding: utf-8 -*-
from odoo import SUPERUSER_ID, api

PAGINAS = {
    "termos": ("/termos", "Termos do Programa",
               "Regras de funcionamento do Programa de Benefícios CONVSUL: "
               "quem pode participar, agendamentos, faltas, descontos, "
               "reajustes e cancelamento. Edite este texto no site."),
    "privacidade": ("/privacidade", "Política de Privacidade",
                    "Como a CONVSUL trata os dados pessoais de titulares e "
                    "dependentes, com que finalidade, por quanto tempo e como "
                    "exercer seus direitos (Lei 13.709/2018). Edite este "
                    "texto no site."),
}


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    icp = env["ir.config_parameter"]
    Page = env["website.page"]
    for tipo, (url, nome, texto) in PAGINAS.items():
        chave = "gz_clinica.pagina_%s_id" % tipo
        if icp.get_param(chave) or Page.search_count([("url", "=", url)]):
            continue
        view = env["ir.ui.view"].create({
            "name": nome, "type": "qweb", "key": "gz_clinica.pagina_%s" % tipo,
            "arch": '<t t-name="gz_clinica.pagina_%s"><t t-call="website.layout">'
                    '<div id="wrap" class="oe_structure oe_empty">'
                    '<section class="s_text_block pt40 pb40"><div class="container">'
                    '<h1>%s</h1><p>%s</p></div></section></div></t></t>'
                    % (tipo, nome, texto)})
        pagina = Page.create({"url": url, "view_id": view.id,
                              "is_published": True})
        icp.set_param(chave, pagina.id)
        pagina.gz_publicar_revisao("Primeira versão")

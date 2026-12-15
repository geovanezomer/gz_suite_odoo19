# -*- coding: utf-8 -*-
{
    "name": "Convsul — Portal do Paciente",
    "version": "19.0.5.8.0",
    "category": "Website/Website",
    "summary": "Deixa o portal do paciente mais claro e mais bonito",
    "description": """
Portal do Paciente — camada cosmética
======================================

**A única função deste módulo é aparência.** Nenhum modelo, nenhuma
regra de negócio, nenhum campo. Se ele for desinstalado, o portal volta
ao padrão do Odoo e nada se perde.

Por que módulo separado
-----------------------

Ele **herda templates de terceiros** — `portal.side_content`,
`portal.portal_docs_entry`. Isso é acoplamento: se o Odoo reestruturar
esses templates numa versão futura, quebra.

Isolado num módulo próprio, o estrago fica contido: desinstala, o
portal volta a funcionar feio, e a clínica segue operando. Se estivesse
dentro do `gz_clinica`, um upgrade do Odoo poderia derrubar o
agendamento junto.

O que ele faz
-------------

* agrupa os cards nas categorias que o portal já oferece, pondo os da
  clínica em destaque e o resto abaixo;
* acrescenta navegação à barra lateral que já existe;
* mostra a próxima consulta no topo;
* refina espaçamento e tipografia.

O que ele NÃO faz
-----------------

Não define cores. Tudo vem das variáveis do tema do site — trocar o
tema troca o portal junto. Cor fixa aqui seria uma segunda fonte de
verdade sobre a identidade visual.
""",
    "author": "Convsul",
    "license": "LGPL-3",
    "depends": ["portal", "website", "gz_clinica"],
    "data": [
        "security/ir.model.access.csv",
        "security/gz_portal_rules.xml",
        "data/config_parameter.xml",
        "data/gz_notificacao_cron.xml",
        "views/portal_templates.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "gz_portal/static/src/scss/portal.scss",
            "gz_portal/static/src/js/portal.js",
        ],
    },
    "installable": True,
    "application": False,
    "auto_install": False,
}

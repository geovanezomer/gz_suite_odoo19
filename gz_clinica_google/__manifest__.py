# -*- coding: utf-8 -*-
{
    "name": "GZ Clínica — Google Agenda",
    "version": "19.0.1.1.0",
    "category": "Healthcare",
    "summary": "A agenda do profissional no Google mostra só \"Ocupado\": "
               "sem paciente, sem participantes e sem Meet.",
    "description": """
GZ Clínica — Google Agenda (ponte)
==================================
Liga o espelho da consulta no Calendário (``gz_clinica``) à sincronização
com o Google (``google_calendar``). O evento enviado é neutro: título
"Ocupado", privado, sem participantes, sem descrição e sem Meet (LGPD). O
que é editado ou cancelado do lado do Google é desfeito e a versão da
clínica é reenviada; o que é apagado lá volta. Evento pessoal novo vindo do
Google entra privado. A ficha do profissional mostra se o Google dele está
conectado, e o bloco "Agenda externa" das configurações, se as credenciais
estão preenchidas.

Instala sozinho quando os dois lados estão instalados.
""",
    "author": "GZ Consultoria de Negócios & Investimentos",
    "website": "https://gzx.com.br",
    "license": "LGPL-3",
    "depends": ["gz_clinica", "google_calendar"],
    "data": [
        "views/hr_employee_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": True,
}

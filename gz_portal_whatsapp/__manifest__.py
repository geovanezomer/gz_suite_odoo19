# -*- coding: utf-8 -*-
{
    "name": "GZ Portal \u2014 espelho do WhatsApp",
    "version": "19.0.1.0.1",
    "category": "Website/Website",
    "summary": "Toda mensagem enviada por WhatsApp tamb\u00e9m aparece no "
               "portal do associado.",

    "author": "GZ Consultoria",
    "company": "Convsul",
    "website": "https://convsul.com",
    "license": "LGPL-3",

    "description": """
GZ Portal \u2014 espelho do WhatsApp
==================================

Por que um m\u00f3dulo PR\u00d3PRIO
--------------------------
A r\u00e9gua de mensagens vive no ``gz_clinica_whatsapp``; a notifica\u00e7\u00e3o vive
no ``gz_portal``. Nenhum dos dois depende do outro, e nenhum deveria:

* acrescentar ``gz_clinica_whatsapp`` ao ``gz_portal`` faria o portal
  do paciente exigir o m\u00f3dulo de WhatsApp \u2014 uma cl\u00ednica que s\u00f3 usa o
  portal passaria a instalar r\u00e9gua, fila e provedor de mensagem;
* o caminho inverso faria o WhatsApp exigir o portal.

M\u00f3dulo-ponte resolve os dois, e \u00e9 o padr\u00e3o que o
``gz_clinica_comissao`` j\u00e1 estabeleceu neste portf\u00f3lio.

``auto_install`` \u00e9 True: quando os dois lados existem, espelhar \u00e9 o
comportamento esperado \u2014 ningu\u00e9m instala portal E WhatsApp querendo
que o paciente veja o aviso s\u00f3 num deles.

O que ele faz
-------------
Quando uma mensagem passa a ``sent``, cria a notifica\u00e7\u00e3o equivalente
no portal. **No envio, e n\u00e3o no enfileiramento**: entre ``queued`` e
``sent`` h\u00e1 janela hor\u00e1ria, opt-in, throttle e or\u00e7amento, e muita
coisa \u00e9 enfileirada sem sair. Espelhar antes faria o portal mostrar
aviso que o paciente nunca recebeu.

**Modo de teste n\u00e3o espelha:** em ``test_mode`` tudo \u00e9 desviado para um
telefone \u00fanico, e postar isso no portal do paciente real seria vazar
mensagem de outra pessoa para ele.
""",

    "depends": [
        "gz_portal",
        "gz_clinica_whatsapp",
    ],

    "data": [],
    "installable": True,
    "application": False,
    "auto_install": True,
}

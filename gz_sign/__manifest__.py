# -*- coding: utf-8 -*-
{
    'name': 'GZ Sign — assinatura eletrônica',
    'version': '19.0.6.25.1',
    'category': 'Productivity',
    'summary': 'Assinatura de termo de consentimento, contrato de '
               'trabalho e documento externo, com vários signatários e '
               'trilha de IP, data e hash. Complementa a assinatura '
               'nativa do portal em vez de competir com ela.',

    'author': 'GZ Consultoria',
    'company': 'Convsul',
    'website': 'https://convsul.com',
    'license': 'LGPL-3',

    'description': """
GZ Sign
=======

Um sistema de assinatura, não vários
-------------------------------------
Antes deste módulo, o termo de consentimento da clínica guardava um PDF
escaneado: alguém imprimia, colhia a assinatura no papel e digitalizava.
Não havia prova de quem assinou, quando, nem de que o documento não
mudou depois.

Fatura, contrato de convênio e contrato de trabalho não tinham nada.

O que dá valor probatório
--------------------------
Não é o desenho da assinatura — é a TRILHA:

* **token único por signatário** — um não assina pelo outro, e o link
  não serve para um documento diferente;
* **IP e data** de cada acesso e de cada ato;
* **hash do documento** no momento do envio, conferido na assinatura —
  prova que o que foi assinado é o que está guardado;
* **log imutável**, incluindo a recusa e o motivo.

Assinar desenhando é o que as pessoas esperam, e está aqui. Mas o que
sustenta a assinatura numa disputa é o registro em volta dela.

Um sistema só, não dois
------------------------
O Odoo JÁ assina cotação e pedido pelo portal, com uma tela que o
cliente conhece. Pôr um segundo botão ao lado criou duas telas para o
mesmo ato — e ninguém sabendo qual usar.

A divisão ficou assim:

* **cotação e pedido** → tela nativa do Odoo, que continua como está;
* **termo de consentimento, contrato de trabalho, documento externo**
  → este módulo, onde o nativo não alcança.

O que o nativo não registra — IP, hash e trilha imutável — AINDA NÃO é
acrescentado a ele. O método existe (``_gz_sign_registrar_nativa``, em
``gz_sign_nativo.py``) e pode ser chamado de uma automação ou à mão, mas
nada o chama sozinho: ligar a assinatura nativa a ele exige conferir no
fonte do Odoo 19 o nome da rota, o ``type`` do endpoint e a assinatura
de ``portal_quote_accept``, e escrever isso de memória produziria uma
rota que sobrescreve a nativa com parâmetros errados — o sintoma seria o
cliente não conseguir assinar, descoberto por ele e não por nós.

Enquanto isso, cotação e pedido assinados pelo portal ficam com o que o
Odoo registra: quem e quando, sem IP nem hash.

Por que o nativo não basta sozinho
-----------------------------------
Ele guarda ``signature``, ``signed_by`` e ``signed_on``: quem e quando.
Falta o IP, o hash do documento, e sobretudo **vários signatários** —
contrato de trabalho precisa de empregado E empresa; termo de menor, de
paciente E responsável legal. O nativo comporta uma assinatura só.

Como ligar um modelo novo
--------------------------
Herdando ``gz.sign.mixin`` e sobrescrevendo dois métodos: quem assina e
qual documento. O modelo não precisa saber nada de tokens nem de PDF.
""",

    # SEM gz_clinica desde a 19.0.2.0.0.
    #
    # A dependência existia por UMA classe: o `_inherit` de
    # `gz.clinica.consentimento`. Como `_inherit` de modelo inexistente
    # aborta a instalação, não havia como torná-la condicional — e
    # assinatura eletrônica só existia com a clínica instalada.
    #
    # Assinar vai além dela: contrato CLT e PJ, aditivo, termo de
    # confidencialidade, documento do financeiro. Nada disso tem
    # paciente.
    #
    # A classe foi para `gz_clinica_sign` (ponte auto_install) e, em
    # 07/09/2026, a ponte também foi eliminada: o `gz.sign.servico`
    # assina QUALQUER registro por res_model/res_id, procurando os
    # ganchos (_gz_sign_signatarios, _gz_sign_documento...) com
    # `hasattr`. O modelo alvo define métodos comuns, não herda nada e
    # não declara dependência — a clínica ficou livre nos dois
    # sentidos, e o mixin continua como atalho para quem PODE herdar.
    'depends': ['base', 'mail', 'portal', 'account', 'sale', 'hr',
                'gz_base',
                # 24/09/2026: validador nativo de CPF/CNPJ do contato
                # (`res.partner.check_vat_br`). Já instalado via l10n_br.
                'base_vat', 'base_setup'],

    'data': [
        'security/gz_sign_groups.xml',
        'security/ir.model.access.csv',
        # 23/09/2026 — e-mail do link (o módulo nunca enviava)
        'data/gz_sign_mail_template.xml',
        "security/gz_company_rules.xml",
        # 26/09/2026 — molde dos PDFs (antes das telas que o usam)
        'views/gz_sign_documento_layout.xml',
        'views/gz_sign_request_views.xml',
        'views/gz_sign_painel_views.xml',
        # 23/09/2026 — código de confirmação, verificação e certificado
        'views/gz_sign_seguranca_views.xml',
        # 24/09/2026 — Configurações da Assinatura
        'data/gz_sign_config_data.xml',
        'views/gz_sign_templates.xml',
        'views/gz_sign_botoes.xml',
        'views/gz_sign_menus.xml',
        # DEPOIS dos menus: o menu de Configurações é filho do raiz.
        'views/gz_sign_config_views.xml',
        # 24/09/2026 — Cofre (depois dos menus: é filho do raiz)
        'views/gz_sign_cofre_views.xml',
        'data/gz_sign_data.xml',
    ],

    # `pypdf`/`PyPDF2` e `reportlab` NÃO entram em external_dependencies,
    # que
    # impediria a instalação onde não estejam presentes. O carimbo do
    # PDF é degradável: sem as bibliotecas, a assinatura é registrada e
    # o documento original fica anexado sem o carimbo — o que preserva o
    # valor probatório, que está na trilha e não na imagem.
    'installable': True,
    'application': False,
}

# -*- coding: utf-8 -*-
{
    "name": "GZ Clínica — Autoatendimento",
    "version": "19.0.5.50.1",
    "category": "Healthcare",
    "summary": "Cadastro e inclusão de dependentes pela página do site: convênio e CPF, celular "
               "e e-mail, código pelo e-mail e pelo WhatsApp, dados e foto, e o termo de inclusão para assinar "
               "pelo celular. Bloco para landing page e endereço /adesao.",
    "author": "GZ Consultoria",
    "license": "LGPL-3",
    "depends": ["gz_clinica", "gz_contratos_clinica", "whatsapp_mkt", "website", "mail", "crm"],
    "data": [
        # grupos.xml ANTES do CSV: o ACL da secretária usa o grupo (fundação a0, 15/10/2026).
        "security/grupos.xml",
        "security/ir.model.access.csv",
        "security/regras.xml",
        "data/dados.xml",
        "data/crm_estagios.xml",
        "data/mail_templates_aviso.xml",
        "data/rotinas_dados.xml",
        "data/mail_template_resumo.xml",
        # FW2 (22/10/2026): o código também por e-mail (assunto sem o código)
        "data/mail_template_codigo.xml",
        "views/assistentes_views.xml",
        "views/adesao_views.xml",
        "views/mensagem_views.xml",
        "views/conferencia_views.xml",
        "views/convenio_views.xml",
        "views/settings_views.xml",
        "views/convite_views.xml",
        "views/funil_views.xml",
        "views/crm_site_views.xml",
        "data/crm_origem.xml",
        "data/crm_site_filtros.xml",
        "views/templates.xml",
        # obra 0811 (R-FAM): o protocolo do "Registrar para o gestor" e a tela do gestor
        "data/registro_gestor.xml",
        "views/registro_gestor_views.xml",
    ],
    "assets": {
        # 2010c (FK2): a câmera guiada do site é o núcleo do gz_clinica (o mesmo do balcão);
        # o MediaPipe (gz_clinica/static/lib/mediapipe) não entra em bundle: o modo rosto o
        # carrega sob demanda.
        "web.assets_frontend": [
            ("include", "gz_clinica.camera_guiada"),
            "gz_clinica_adesao/static/src/css/gz_adesao_camera.css",
            "gz_clinica_adesao/static/src/css/gz_adesao.css",
            "gz_clinica_adesao/static/src/js/gz_adesao_camera.js",
            "gz_clinica_adesao/static/src/js/gz_adesao_rede.js",
            "gz_clinica_adesao/static/src/js/gz_adesao.js",
        ],
        # Tours do site com a câmera simulada do gz_clinica (FK2).
        "web.assets_tests": ["gz_clinica_adesao/static/tests/tours/*.js"],
    },
    "installable": True,
    "application": False,
}

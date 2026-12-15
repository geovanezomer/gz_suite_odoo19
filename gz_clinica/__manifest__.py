# -*- coding: utf-8 -*-
{
    "name": "GZ Clínica — Gestão de Clínica Médica e Odontológica",
    "version": "19.0.85.14.0",
    "category": "Healthcare",
    "summary": "Recepção, triagem, consultório, odontologia — 100% PT-BR",
    "description": """
GZ Clínica v2
=============
Módulo de gestão para clínicas médicas e odontológicas.

* Pacientes integrados ao módulo Contatos (SSOT)
* Profissionais integrados ao módulo Funcionários
* Fluxo: agendamento → check-in → triagem → atendimento → alta
* Painel de chamada de senha (tela pública)
* Prontuário SOAP + prescrições + exames
* Integração com Calendário e Google Agenda
""",
    "author": "GZ Consultoria de Negócios & Investimentos",
    "website": "https://gzx.com.br",
    "license": "LGPL-3",
    "depends": [
        # Infra compartilhada da casa — daqui vem o gz_hash_token que
        # protege os tokens de sessão da API do paciente.
        "gz_base",
        # Portal do paciente: agendamento, dependentes e pontos.
        "portal",
        "website",
        "base",
        "mail",
        "contacts",
        "hr",        # profissionais (médicos/dentistas) são hr.employee
        "account",   # a fatura do atendimento e o produto do
                     # faturamento for ativado em produção, avaliar
                     # extrair pra módulo-ponte gz_clinica_account
        "calendar",  # sincronização de consultas com o calendário
    ],
    "data": [
        # Security
        "security/security.xml",
        # Upgrade clínico (onda 0, 12/10/2026): regras por tarefa, DEPOIS
        # de security.xml (usam os grupos de lá).
        "security/relatorios_rules.xml",
        "security/espelho_rules.xml",
        "security/paciente_rules.xml",
        "security/contatos_rules.xml",
        "security/ocupacao_rules.xml",
        "security/ir.model.access.csv",

        # Data
        "data/sequencia_data.xml",
        "data/especialidade_data.xml",
        "data/tipo_consulta_data.xml",
        "data/gz.clinica.cid10.csv",
        "data/recompute_data.xml",
        "data/company_default_data.xml",
        "data/gz_clinica_sequences_novos.xml",
        "data/cron_data.xml",

        # Wizards — precisam vir ANTES das views que referenciam suas actions
        "wizard/reabrir_consulta_wizard_views.xml",
        "wizard/checkin_wizard_views.xml",
        "wizard/chamar_proximo_wizard_views.xml",
        "wizard/reagendar_wizard_views.xml",
        "wizard/cancelar_consulta_wizard_views.xml",

        # Views
        "views/paciente_views.xml",
        "views/familia_views.xml",
        "views/partner_filtros_views.xml",
        # 22/09/2026 — plano comercial (depois de paciente_views: herda dele)
        "views/plano_comercial_views.xml",
        "data/carteirinha_cron.xml",
        "data/api_cron.xml",
        "views/paciente_acesso_views.xml",
        "views/hr_employee_views.xml",
        "views/res_company_views.xml",
        "views/consultorio_views.xml",
        "views/especialidade_views.xml",
        "views/convenio_views.xml",
        "views/cid10_views.xml",
        "views/tipo_consulta_views.xml",
        "views/triagem_views.xml",
        "views/odontograma_views.xml",
        "views/plano_tratamento_views.xml",
        "views/fila_views.xml",
        # lista_atendimentos_views.xml precisa vir ANTES de
        # meus_atendimentos_views.xml: esta referencia a view
        # view_consulta_lista_atendimentos_list (ref=) nas actions
        # "Meus Atendimentos" (linhas ~207 e ~215), e o Odoo resolve
        # ref= no momento em que o XML e carregado, nao no final.
        "views/lista_atendimentos_views.xml",
        "views/meus_atendimentos_views.xml",
        "views/consulta_views.xml",
        "views/prescricao_views.xml",
        "views/prescricao_template_views.xml",
        "views/exame_views.xml",
        "views/atestado_views.xml",
        "views/relatorios_views.xml",
        "views/painel_chamada_templates.xml",
        "views/autocheckin_template.xml",
        "views/sala_espera_views.xml",
        "views/res_config_settings_views.xml",

        # Menus (after all actions are defined)
        # Estes dois estavam no disco e FORA do manifesto — nunca
        # carregavam. O de frequência tem modelo ativo e formulário
        # pronto; o de importação aponta para seis .xlsx que existem em
        # `static/`. Código morto por esquecimento, não por decisão.
        "data/substancias_alergenicas.xml",
        "data/referral_data.xml",
        "views/consentimento_autorizacao_views.xml",
        "wizard/perfil_acesso_wizard_views.xml",
        "views/fechamento_views.xml",
        "views/solicitacao_views.xml",
        "views/referral_views.xml",
        "views/portal_templates.xml",
        "views/lista_espera_views.xml",
        "views/frequencia_views.xml",
        "views/import_templates_views.xml",
        "views/exame_catalogo_views.xml",
        "views/exame_painel_views.xml",
        "views/voucher_views.xml",
        "views/uc_views.xml",
        "views/convenio_remessa_views.xml",
        "views/clube_sorteio_views.xml",
        # AUDITORIA 08/09/2026: este arquivo estava NO DISCO e FORA do
        # manifesto — nunca carregava. O controller
        # `/clinica/capturar-foto/<id>` renderiza
        # `gz_clinica.captura_foto_template`, e sem a declaração aqui a
        # rota devolvia erro de template inexistente para quem
        # clicasse. O código existia inteiro; faltava a linha que o
        # torna alcançável.
        "views/captura_foto_template.xml",
        "views/menus.xml",
        # Obra 2811 (F2.1): o tipo de atividade e a caixa "Para o gestor"
        "data/gestor_caixa_data.xml",
        "views/gestor_caixa_views.xml",
        # B1 (0811r, UX-4): as cinco unidades lado a lado (depois do menu "Configurações").
        "views/unidades_lado_a_lado_views.xml",
        # B2 (0811r): "O que falta configurar" em Pendências do gestor (menu de menus.xml).
        "views/gz_pendencias_views.xml",
        # Carga inicial DEPOIS dos menus: os dados não dependem de
        # view, mas manter junto facilita achar.
        "data/procedimento_data.xml",
        # ANTES das views que o usam: o compute procura por código.
        "data/papel_data.xml",
        "data/exame_catalogo_data.xml",
        "data/exame_subcategoria_data.xml",
        # DEPOIS do catálogo: os painéis referenciam os exames.
        "data/exame_painel_categoria_data.xml",
        "data/exame_painel_data.xml",
        # Depois de menus.xml: o menuitem de ausências usa
        # parent="menu_configuracoes", definido lá.
        "views/profissional_ausencia_views.xml",
        # 22/09/2026 — alertas por nível (azul/amarelo/vermelho); DEPOIS de
        # todas as telas que estende.
        "views/gz_alertas_views.xml",
        # 23/09/2026 — operação diária (caixa, faltas, tipo de receita)
        "views/operacao_diaria_views.xml",
        "data/reajuste_data.xml",
        "views/reajuste_views.xml",
        "views/documento_publico_views.xml",
        "data/operacao_diaria_cron.xml",
        # Upgrade clínico (onda 0): rotinas do espelho (T7) e da ocupação (R3).
        "data/espelho_cron.xml",
        "data/ocupacao_cron.xml",

        # Reports
        "report/receita_medica_report.xml",
        "report/atestado_report.xml",
        "report/odontograma_report.xml",
        # 23/09/2026 — termo de adesão (aceite do contrato)
        "report/termo_adesao_report.xml",
        "report/prontuario_report.xml",
        "views/paciente_botoes_views.xml",
        # Upgrade clínico (onda 0, 12/10/2026): uma tela por tarefa, DEPOIS
        # de menus.xml (os menus novos penduram nas seções de lá) e de
        # paciente_botoes_views.xml (as heranças do paciente vêm por cima).
        "views/agenda_motor_views.xml",
        "views/consulta_estados_views.xml",
        "views/consulta_classificacao_views.xml",
        "views/confirmacao_views.xml",
        "views/consulta_procedimento_views.xml",
        "views/agenda_externa_views.xml",
        "views/agenda_ics_templates.xml",
        "views/paciente_atividade_views.xml",
        "views/relatorios_extra_views.xml",
        "views/contatos_views.xml",
        "views/painel_views.xml",
        "views/ocupacao_views.xml",
        "views/orcamento_relatorio_views.xml",
        # Obra 0811 (N1a): a troca de contato provada, o falecimento e o CPF completado.
        "security/contato_troca_rules.xml",
        # Correção 1 da obra 0512 (REV-1/Q51): a recepção vê a divergência da sua unidade.
        "security/remessa_rules.xml",
        "data/contato_troca_data.xml",
        "views/contato_troca_views.xml",
        "views/contato_publico_templates.xml",
        # Exceções do administrador (09/11/2026): desfazer a saída por engano, reincluir sem
        # quarentena.
        "views/vinculo_excecao_views.xml",
        # Onda 1 (P1, 24/11/2026): a lista "UC com mais de um titular" (depois de menus.xml).
        "views/vinculo_uc_titular_views.xml",
        # O2C (onda 2): "Mudar de titular" (S8), a lista "Dependente de mais de um titular" e a
        # configuração D4(a) (depende de parecer jurídico).
        "views/vinculo_mudar_titular_views.xml",
        # O5A (onda 5, D6/C15): "Desfazer cancelamento" do administrador (janela + botão na lista).
        "views/vinculo_desfazer_cancelamento_views.xml",
        # O5B (onda 5): "Trocar de cooperativa ou convênio" (D1, 6b) — a janela do gestor.
        "views/vinculo_troca_convenio_views.xml",
        # Obra ARQ, F3 (motor de família, D4): a rotina que apaga as chaves antigas do clique duplo.
        "data/familia_ato_cron.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "gz_clinica/static/src/css/clinica_backend.css",
            # 2010c (FK1): a câmera guiada (núcleo JS puro, o mesmo do site) e a ação
            # interna que a usa. O MediaPipe (static/lib/mediapipe) NÃO entra em bundle:
            # é carregado sob demanda só no modo rosto.
            ("include", "gz_clinica.camera_guiada"),
            "gz_clinica/static/src/css/captura_foto.css",
            # A API da FJ2 (nomes e assinaturas) como fachada do núcleo: nenhuma lógica aqui.
            "gz_clinica/static/src/js/captura_foto/captura_util.js",
            "gz_clinica/static/src/js/captura_foto/captura_foto_action.js",
            "gz_clinica/static/src/js/captura_foto/captura_foto_action.xml",
            # Painel por perfil (R1): ação cliente OWL.
            "gz_clinica/static/src/painel/painel.js",
            "gz_clinica/static/src/painel/painel.xml",
            "gz_clinica/static/src/painel/painel.scss",
        ],
        # 2010c (FK1): o núcleo da câmera guiada, JS puro, num bundle próprio para os
        # dois usos — o backend inclui acima; o site inclui no `web.assets_frontend` do
        # módulo do site (`("include", "gz_clinica.camera_guiada")`).
        "gz_clinica.camera_guiada": [
            "gz_clinica/static/src/js/camera_guiada/analise.js",
            "gz_clinica/static/src/js/camera_guiada/camera.js",
            "gz_clinica/static/src/js/camera_guiada/rosto.js",
            "gz_clinica/static/src/js/camera_guiada/camera_guiada.js",
            "gz_clinica/static/src/css/camera_guiada.css",
        ],
        # Testes de unidade JS (Hoot) da captura de foto (2010c, FJ2) e da câmera guiada
        # (FK1). Rodam pelo `tests/test_fk1_camera_guiada.py` (e pelo
        # `gz_clinica_adesao/tests/test_fj2_captura_hoot.py`), o /web/tests do Odoo 19.
        "web.assets_unit_tests": [
            "gz_clinica/static/tests/*.test.js",
            "gz_clinica/static/tests/helpers/*.js",
        ],
        # Tour da câmera guiada no backend (FK1), com a câmera simulada.
        "web.assets_tests": [
            "gz_clinica/static/tests/helpers/*.js",
            "gz_clinica/static/tests/tours/*.js",
        ],
        # painel_chamada.css NAO entra em bundle nenhum de proposito.
        # A pagina /clinica/painel roda fora do site (website=False,
        # HTML autonomo) e ja carrega esse CSS sozinha via <link> no
        # <head> (ver views/painel_chamada_templates.xml). Colocar o
        # arquivo em web.assets_frontend injeta ele em TODAS as paginas
        # do site institucional -- e o CSS tem "* { margin:0; padding:0 }"
        # e "html, body { overflow:hidden; background:#0b1f33 }", que
        # quebra o layout do site inteiro. Bug corrigido na v19.0.2.1.1.
    },
    "installable": True,
    "application": True,
    "auto_install": False,
}

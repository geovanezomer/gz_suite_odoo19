# -*- coding: utf-8 -*-
{
    "name": "GZ Emissão de Notas (Focus NFe)",
    "version": "19.0.18.25.0",
    "category": "Accounting/Localizations",
    "summary": "Emissão de NFS-e integrada ao faturamento via Focus NFe",
    "description": """
Emissão Fiscal Brasil — NFS-e
=============================
Módulo standalone de emissão de Nota Fiscal de Serviço Eletrônica (NFS-e)
para Odoo 19 Community, integrado ao fluxo nativo de "Imprimir e enviar".

Funcionalidades:

* Emissão de NFS-e via API Focus NFe (2000+ municípios)
* Checkbox "NFS-e (Brasil)" no dialog "Imprimir e enviar"
* PDF e XML fiscal anexados automaticamente no chatter
* Consulta assíncrona de status (cron)
* Cancelamento de NFS-e
* Configuração de sandbox/produção
* Campos fiscais na fatura (código serviço LC 116, CNAE, ISS retido)
* Perfis Fiscais (templates) reutilizáveis vinculados ao Produto/Serviço —
  preenchem automaticamente os dados fiscais da fatura
* Configuração POR EMPRESA numa aba do próprio cadastro (matriz e filiais
  têm token e inscrição próprios), com botão de testar conexão e coluna
  na lista mostrando quais empresas ainda faltam configurar
* Consulta de NF-e recebidas, download de XML/DANFE e manifestação do
  destinatário — usados pelo módulo gz_importacao_mcp_notas
* Fallback de DANFSE: se o PDF oficial não vier mas o XML sim, a
  representação é reconstruída localmente e anexada, marcada como gerada
""",
    "author": "GZ Consultoria de Negócios & Investimentos",
    "website": "https://gzx.com.br",
    "license": "LGPL-3",
    "depends": [
        "account",
        "sale",
        # res.city é definido aqui. Estender o modelo sem declarar a
        # dependência funciona por acaso quando outro módulo já o carregou,
        # e quebra quando não.
        "base_address_extended",
        # O ponto "O que falta configurar" (res.company._gz_pendencias). O gz_base só depende
        # de 'base' e é auto_install: já está em toda base (B2 0811r).
        "gz_base",
    ],
    "data": [
        # Security
        "security/ir.model.access.csv",
        "security/gz_company_rules.xml",
        # A tabela de classificação vem DEPOIS do ACL: dado sem
        # permissão de leitura não é carregável.
        "data/gz_aliquotas_ibscbs.xml",
        "data/gz_classificacao_tributaria.xml",
        "data/perfil_clinico_pf.xml",

        # Data
        "data/ir_cron_data.xml",
        "data/nfse_ao_receber_cron.xml",
        "data/gz_ibge_hook.xml",

        # Views
        "views/fiscal_service_profile_views.xml",
        "views/account_tax_views.xml",
        "views/product_template_views.xml",
        "views/res_partner_views.xml",
        "views/account_move_views.xml",
        "views/res_company_views.xml",
        "views/res_config_settings_views.xml",
        "views/esteira_fiscal_views.xml",
        "views/gz_aliquota_ibscbs_views.xml",

        # Wizards
        "wizard/fiscal_cancel_wizard_views.xml",
        "wizard/gz_rt_ligar_wizard_views.xml",
    ],
    "assets": {
        "web.assets_backend": [
            "gz_emissao_notas_focus/static/src/css/fiscal_fields.css",
        ],
    },
    # brazilfiscalreport[danfse] é OPCIONAL: usada apenas para reconstruir
    # a DANFSE quando a administração tributária não devolve o PDF. Sem ela
    # a emissão funciona normalmente, só o fallback deixa de existir — por
    # isso NÃO entra em external_dependencies, que impediria a instalação.
    "installable": True,
    "application": False,
    "auto_install": False,
}

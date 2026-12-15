# -*- coding: utf-8 -*-
{
    "name": "GZ Clínica — Gestão de Contratos (recepção)",
    "version": "19.0.6.35.0",
    "category": "Healthcare",
    "summary": "A área da recepção para os contratos de adesão do convênio, fora do painel do "
               "Odoo: usuário portal nomeado, uma unidade por vez, listas, busca, conferência e "
               "histórico. R2: conferir e aprovar, Contrato de Dependentes e Relatório de inclusão. "
               "R3: corrigir, devolver ao associado, editar contrato (aditivo) e reassinar. "
               "R4: troca de UC e exclusão de dependente pelo Editar contrato, pedido de "
               "desistência/cancelamento, relatório semanal ao gestor e a transição dos links "
               "por token. FR8: aprovar e abrir o próximo, Meu dia, a tela Ligar com roteiro e "
               "resultados, atrasados para Ligar e a aba Auditoria (envio e autorização da "
               "cooperativa). FR11: Editar contrato no padrão, roteiros globais em HTML e a "
               "Auditoria só dos enviados, por período, com impressão. FR12: roteiro em caixa de "
               "texto com HTML, botões de ligação no padrão e upload das fotos na ficha. FR13: Meu "
               "dia em texto amigável e a pergunta de segunda-feira sobre o relatório à "
               "cooperativa.",
    "description": """
Gestão de Contratos (antes "Área da Recepção"): R1 (leitura) + R2 (conferir e aprovar com o
checklist e a versão vista, "Algo não confere…", capturar no balcão, reenviar, ligar, notas,
WhatsApp, 2ª via, Contrato de Dependentes e Relatório de inclusão) + R3 (corrigir com o associado
presente, devolver ao associado, editar contrato com termo aditivo, e a regra de vigência: o termo
assinado vale até o corrigido ser assinado, e então fica "Substituído", íntegro) + R4 (troca de UC e
exclusão de dependente pelo Editar contrato, que valem quando o titular assina; registro do pedido
de desistência ou cancelamento, sem cancelar nada; relatório semanal ao gestor; a chave por unidade
que desliga os links por token da página de termos; arquivar os usuários de Conferência da
unidade).

* Usuário PORTAL nomeado por recepcionista, com o grupo "Gestão de Contratos (recepção)" (que só
  implica o portal) e as unidades marcadas nele; ACL ZERO nos modelos de negócio: toda leitura
  passa pela porta única do servidor (`gz.recepcao.porta`), em `sudo`, com o domínio da unidade.
* Área em /recepcao/contratos, com layout próprio (sem `website.layout`: sem Pixel, GTM nem
  Clarity), páginas `no-store`, fotos por rota própria com registro de acesso.
* Instalado: cria a área (desligada em cada unidade até a chave "Gestão de Contratos ligada").
  Não instalado: tudo funciona como hoje. Depois de em uso, NÃO desinstalar (o registro de acesso
  é prova): desligar pela chave da unidade.
""",
    "author": "GZ Consultoria",
    "license": "LGPL-3",
    "depends": ["gz_clinica", "gz_contratos_clinica", "gz_sign", "gz_clinica_adesao", "portal",
                "utm"],
    "data": [
        # O grupo ANTES do CSV: as linhas de ACL do registro usam os grupos do gz_clinica e o base.
        "security/grupos.xml",
        "security/ir.model.access.csv",
        "security/regras.xml",
        "data/parametros.xml",
        "data/rotinas.xml",
        "data/origem.xml",
        "data/r4.xml",
        "data/fr8.xml",
        "data/fr11.xml",
        "data/fr12.xml",
        # FR14 (26/10/2026): os termos do sistema antigo (exclusão e cancelamento, só em papel)
        "data/saida.xml",
        "data/arquivo_email_tipos.xml",
        "views/layout.xml",
        "views/telas.xml",
        "views/telas_r2.xml",
        "views/telas_r3.xml",
        "views/telas_r4.xml",
        "views/telas_fr8.xml",
        "views/telas_saida.xml",
        # obra 0811 · REL: Relatórios de contratos e Auditoria
        "views/telas_relatorios.xml",
        # obra 0811: os slots (vazios; quem preenche: PLANO.md §5.3)
        "views/slots_contato.xml",
        "views/contato_telas.xml",
        "views/slots_gestor.xml",
        "views/slots_familia.xml",
        # obra 0811 · R-FAM: a ficha da família e as janelas do gestor e do CPF
        "views/telas_familia.xml",
        # onda 4 (O4A): a porta única na ficha (herda a ficha e o Editar contrato)
        "views/porta_unica.xml",
        "views/convenio_views.xml",
        "report/relatorio_inclusao.xml",
        "report/auditoria_envios.xml",
        "views/log_views.xml",
        "wizard/dar_acesso_views.xml",
        "views/r4_views.xml",
        "views/res_config_settings_views.xml",
    ],
    "installable": True,
    "application": False,
}

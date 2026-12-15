# Copyright (C) 2026 GZ Consultoria
# License LGPL-3
{
    "name": "GZ Fechamento de Competência",
    "summary": "Checklist mensal: o que falta para fechar o mês.",
    "description": """
GZ Fechamento de Competência
============================

Responde a pergunta que se faz todo dia 1º: **posso fechar julho?**

Os ingredientes da resposta já existiam espalhados pelo sistema — extrato
não conciliado, lançamento em rascunho, título vencido, nota sem
manifestação. Faltava o lugar que junta, com cada item clicável para a
tela onde se resolve.

Verificações plugáveis
----------------------
O núcleo conhece apenas o que ``account`` oferece. Cada módulo acrescenta
as suas sobrescrevendo ``_gz_verificacoes()``.

Por isso este módulo depende só de ``account`` e ``mail``: fechamento é
ritual contábil universal, e amarrá-lo ao Accounting Kit ou à stack de IA
impediria de instalá-lo onde é justamente mais útil.

Numa base sem a caixa de entrada de NF-e, as verificações fiscais
simplesmente não aparecem. Ninguém é cobrado por pendência de um recurso
que não usa.

Bloqueante e informativo
------------------------
Nem toda pendência impede fechar. Manifestação com prazo vencido é
irreversível; fatura em rascunho é trabalho não terminado, e às vezes é
rascunho de propósito.

Marcar tudo como bloqueante treina o operador a ignorar o bloqueio, que é
como um controle deixa de controlar. Só bloqueia o que produz dano que
não se desfaz.

Fechar trava
------------
Desde 11/11/2026 (FIN-4, decisão do dono Q5), fechar grava a trava global
do Odoo (``fiscalyear_lock_date``, reversível) e as de venda/compra no
último dia do mês: extrato, caixa, faturas e diversos deixam de aceitar
data no mês fechado. Reabrir recua, só do último mês fechado para trás
(FIN-9). Fechar e reabrir são do administrador da contabilidade. A trava
irreversível (``hard_lock_date``) nunca é tocada.
""",
    "version": "19.0.7.0.0",
    "category": "Accounting",
    "license": "LGPL-3",
    "author": "GZ Consultoria",
    "website": "https://www.gzconsultoria.com.br",
    "depends": [
        "gz_base","account", "mail"],
    "data": [
        "security/ir.model.access.csv",
        "security/gz_company_rules.xml",
        "security/gz_fechamento_rules.xml",
        "views/gz_fechamento_views.xml",
        "views/gz_arquivo_mensal_views.xml",
        "views/gz_prestacao_contas_views.xml",
        "wizards/gz_marcacao_analitica_views.xml",
        "report/gz_prestacao_contas_report.xml",
    ],
    "installable": True,
    "application": False,
    "auto_install": False,
}

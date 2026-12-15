# -*- coding: utf-8 -*-
{
    "name": "GZ Clínica — Cobrar no balcão",
    "version": "19.0.1.0.0",
    "category": "Healthcare",
    "summary": "Ponte gz_clinica × gz_emissao_rapida: cobrar a coparticipação da consulta numa janela",
    "author": "GZ Consultoria de Negócios & Investimentos",
    "maintainer": "Geovane Zomer",
    "depends": ["gz_clinica", "gz_emissao_rapida"],
    "description": """
Cobrar no balcão
================

Um botão na consulta (e na linha da Sala de espera) abre uma janela com o
que falta cobrar do associado — os procedimentos com valor, pelo preço
COPIADO no atendimento —, o total, a forma de pagamento (as da emissão
rápida da unidade) e nota fiscal ou recibo. Ao confirmar, o caminho é o da
emissão rápida (o modelo, não a rota pública): recebe, emite o comprovante
e a NFS-e, e a fatura sai das linhas do atendimento, o que baixa o "Falta
faturar". A recepcionista não precisa do direito de Faturamento: o papel e
a unidade são conferidos antes de o sistema escrever.

Mais "Falta cobrar hoje" na faixa "Precisa de ação" do Painel da recepção.

Ponte com ``auto_install``: o gz_clinica não depende do gz_emissao_rapida,
nem o contrário.
""",
    "data": [
        "security/ir.model.access.csv",
        "views/cobranca_balcao_views.xml",
    ],
    "license": "LGPL-3",
    "installable": True,
    "auto_install": True,
    "application": False,
}

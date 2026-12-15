# -*- coding: utf-8 -*-
"""Obra 2811 (F4.3, ENG-8): as chaves dormentes do núcleo têm data para decidir.

Cada chave abaixo liga um ramo de código que nasceu DESLIGADO nas cinco unidades (conferido na
produção pelo MCP em 28/11/2026). Ramo desligado dobra os caminhos que precisam de teste, então cada
um ganha uma data: até ela, o dono decide "ligar" ou "remover o ramo". O teste de guarda
(`tests/test_s_d1_obra2811.py`, `TestSd1ChavesDormentes`) passa a FALHAR depois da data, com a
mensagem "decida: ligar ou remover o ramo". Nada é removido agora.

Decidir é uma de duas coisas: ligar a chave (e apagar a linha daqui) ou remover o ramo em três
tempos (esconder a chave; remover o código; migração que apaga o parâmetro). Adiar a data só com o
porquê no CHANGELOG.

Este arquivo não tem modelo (não entra no `models/__init__.py`).
"""
from datetime import date

#: 30 dias depois da aprovação do plano da obra 2811 (28/11/2026)
DECIDIR_ATE = date(2026, 12, 28)

#: chave → (onde está, o que o ramo faz, data para decidir)
CHAVES_DORMENTES = {
    # 3c: `ir.config_parameter` global, lido em `identidade_associado.py`
    # (`_gz_identidade_mudancas`, `PARAM_EXIGE_TERMO`). "Ligar depois de uma semana de medição."
    "gz_clinica.identidade_exige_termo": (
        "gz_clinica/models/identidade_associado.py",
        "a ficha recusa nome, CPF e nascimento já preenchidos fora do \"Editar contrato\"",
        DECIDIR_ATE),
    # D4a: campo da unidade, lido em `vinculo_mudar_titular.py`. Depende do parecer jurídico (J5).
    "res.company.gz_saida_dependente_pelo_proprio": (
        "gz_clinica/models/vinculo_mudar_titular.py",
        "o dependente adulto com a UC no nome dele assina a própria saída (D4a)",
        DECIDIR_ATE),
}


def vencidas(hoje):
    """{chave: (onde, o que faz, prazo)} das chaves cujo prazo para decidir já passou em `hoje`."""
    return {chave: dados for chave, dados in CHAVES_DORMENTES.items() if hoje > dados[2]}

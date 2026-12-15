# -*- coding: utf-8 -*-
"""Obra 0512 (Q47): a data de nascimento ADULTA dos dados de teste da suíte da clínica.

Só adulto (18 anos na data da unidade, com a data de nascimento) vira titular. Os cenários comuns
dos testes põem a pessoa como titular, então ela nasce adulta — RELATIVA a hoje (nunca uma data
fixa, que um dia deixa de servir), como o `GzClinicaTestCase._gz_paciente` do `gz_clinica`. Quem
testa a idade passa a própria data. Módulo auxiliar (fora do `__init__`): só constantes."""
import datetime

#: a idade padrão da pessoa dos dados de teste
IDADE_ADULTA = 40


def nascimento_adulto(anos=IDADE_ADULTA):
    """1º de janeiro de `anos` anos atrás (adulto o ano inteiro, em qualquer fuso)."""
    return datetime.date(datetime.date.today().year - anos, 1, 1)


#: a data de nascimento adulta padrão (calculada ao carregar os testes)
NASCIMENTO_ADULTO = nascimento_adulto()

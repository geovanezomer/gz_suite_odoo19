# -*- coding: utf-8 -*-
"""Recupera acentos de .po que veio do PyPI em ASCII.

O wheel da OCA empacota alguns `pt_BR.po` sem UTF-8, e cada caractere
acentuado vira `??` (2 bytes) ou `????` (a sequência dupla). O Odoo
carrega assim mesmo, e a tela mostra "Liquida????o".

Não uso o `pt.po` como fonte: a redação de Portugal é diferente
("coisas relacionadas com" vs "assuntos relacionados a"), e substituir
o texto inteiro perderia a versão brasileira.
"""
import re
import sys

MAPA = {
    '????o': 'ção', '????es': 'ções', '????': 'çã',
    'comiss??es': 'comissões', 'comiss??o': 'comissão',
    'Comiss??es': 'Comissões', 'Comiss??o': 'Comissão',
    '??cone': 'ícone', 'Voc??': 'Você', 'voc??': 'você',
    'Pr??xima': 'Próxima', 'pr??xima': 'próxima',
    'Pr??ximo': 'Próximo', 'pr??ximo': 'próximo',
    't??cnico': 'técnico', 'T??cnico': 'Técnico',
    'atribu??do': 'atribuído', 'atribu??da': 'atribuída',
    'L??quido': 'Líquido', 'l??quido': 'líquido',
    'An??lise': 'Análise', 'an??lise': 'análise',
    'Necess??ria': 'Necessária', 'necess??rio': 'necessário',
    'Rela??rio': 'Relatório', 'Rela????rio': 'Relatório',
    'M??todo': 'Método', 'C??digo': 'Código', 'N??mero': 'Número',
    'Per??odo': 'Período', 'M??s': 'Mês', 'm??s': 'mês',
    'M??ximo': 'Máximo', 'M??nimo': 'Mínimo', 'M??dio': 'Médio',
    'Refer??ncia': 'Referência', 'refer??ncia': 'referência',
    'Fatur??vel': 'Faturável', 'dispon??vel': 'disponível',
    'Dispon??vel': 'Disponível', 'v??lido': 'válido',
    'usu??rio': 'usuário', 'Usu??rio': 'Usuário',
    'respons??vel': 'responsável', 'obrigat??rio': 'obrigatório',
    'autom??tico': 'automático', 'autom??tica': 'automática',
    'pre??o': 'preço', 'Pre??o': 'Preço',
    'servi??o': 'serviço', 'Servi??o': 'Serviço',
    'in??cio': 'início', 'In??cio': 'Início',
    'v??rios': 'vários', 'v??rias': 'várias',
    'n??o': 'não', 'N??o': 'Não', 'est??': 'está', 'Est??': 'Está',
    's??': 'só', 'j??': 'já', 'at??': 'até', 'At??': 'Até',
    'ap??s': 'após', '??nico': 'único', '??nica': 'única',
    'ser??': 'será', 'ter??': 'terá', 'poder??': 'poderá',
    'dever??': 'deverá', 'padr??o': 'padrão', 'Padr??o': 'Padrão',
    'm??dulo': 'módulo', 'M??dulo': 'Módulo',
    'espec??fico': 'específico', 'crit??rio': 'critério',
    'hist??rico': 'histórico', 'aten??': 'atenç',
    'Exibi': 'Exibi', 'solicitar??o': 'solicitarão',
}


def corrigir(caminho):
    s = open(caminho, encoding='utf-8', errors='replace').read()
    antes = s.count('?')
    for velho, novo in sorted(MAPA.items(), key=lambda x: -len(x[0])):
        s = s.replace(velho, novo)
    s = s.replace('charset=ASCII', 'charset=UTF-8')
    open(caminho, 'w', encoding='utf-8').write(s)
    return antes, s.count('?')


if __name__ == '__main__':
    for arq in sys.argv[1:]:
        a, d = corrigir(arq)
        print("  %s: %d -> %d interrogacoes" % (arq, a, d))

# -*- coding: utf-8 -*-
"""Preenche `paciente_nome` na auditoria da API.

O campo nasceu junto com a troca de `ondelete="cascade"` para
`"set null"` em `paciente_id`. A troca existe porque apagar o parceiro
apagava o rastro de acesso a dado de saúde — o registro que a LGPD exige
guardar, e o primeiro que uma investigação de incidente procura.

Mas um registro que sobrevive ao paciente sem dizer de quem era não
responde a pergunta nenhuma. O nome precisa estar COPIADO, como o
`dispositivo` já era pela mesma razão.

`post-migrate` porque o campo precisa existir na tabela antes de ser
preenchido — e depende do vínculo ainda estar lá, que é o caso enquanto
ninguém apagou o parceiro. É a única janela para recuperar isto.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    cr.execute("""
        UPDATE gz_clinica_api_auditoria a
           SET paciente_nome = p.name
          FROM res_partner p
         WHERE p.id = a.paciente_id
           AND (a.paciente_nome IS NULL OR a.paciente_nome = '')
    """)
    preenchidos = cr.rowcount

    cr.execute("""
        SELECT COUNT(*) FROM gz_clinica_api_auditoria
         WHERE paciente_id IS NOT NULL
           AND (paciente_nome IS NULL OR paciente_nome = '')
    """)
    restantes = cr.fetchone()[0]

    _logger.info(
        "GZ Clínica: %s registro(s) de auditoria ganharam o nome do "
        "paciente; %s ficaram sem (parceiro já removido — nada a "
        "recuperar).", preenchidos, restantes)

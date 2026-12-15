# -*- coding: utf-8 -*-
"""Sincroniza o grupo do programa de indicação.

Os menus do programa passaram a exigir `group_referral_ativo` — um
grupo técnico que a configuração liga e desliga.

Numa base que **já tem o programa ativo**, o grupo não existiria em
usuário nenhum: ele é marcado pelo `write` de `res.company`, e ninguém
vai reescrever o campo só para disparar isso.

Resultado sem esta migração: quem já usava o programa veria os menus
sumirem, e a única forma de recuperá-los seria desligar e religar o
programa — o que ninguém adivinha.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    cr.execute("""
        SELECT COUNT(*) FROM res_company WHERE gz_referral_ativo IS TRUE
    """)
    if not cr.fetchone()[0]:
        _logger.info(
            "GZ referral: programa desligado em todas as empresas — "
            "os menus ficam ocultos, que é o comportamento novo.")
        return

    cr.execute("""
        SELECT res_id FROM ir_model_data
         WHERE module = 'gz_clinica'
           AND model = 'res.groups'
           AND name = 'group_referral_ativo'
    """)
    linha = cr.fetchone()
    if not linha:
        return
    grupo_id = linha[0]

    # `share = false` exclui usuários de portal — o menu do backoffice
    # não é deles.
    cr.execute("""
        INSERT INTO res_groups_users_rel (gid, uid)
        SELECT %s, u.id FROM res_users u WHERE u.share IS NOT TRUE
        ON CONFLICT DO NOTHING
    """, (grupo_id,))

    _logger.info(
        "GZ referral: grupo do programa marcado para %s usuário(s) — "
        "os menus continuam visíveis.", cr.rowcount)

# -*- coding: utf-8 -*-
"""Preenche `modelo` e `origem` copiados do funcionário.

Na versão anterior, `modelo` era `related="employee_id.gz_modelo_repasse"`
com `store=True`. Agora é campo próprio. A coluna já existe com os
valores atuais — o que muda é que o `depends` some, e trocar o modelo
do profissional em outubro não reescreve mais os repasses antigos.

O `origem` era `related readonly=False` — gravar nele alterava o
cadastro do funcionário. Agora é campo próprio também.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    # Garante que nenhum repasse ficou com modelo NULL (criação via API
    # antes do onchange funcionar).
    cr.execute("""
        UPDATE gz_repasse r
           SET modelo = e.gz_modelo_repasse
          FROM hr_employee e
         WHERE r.employee_id = e.id
           AND r.modelo IS NULL
           AND e.gz_modelo_repasse IS NOT NULL
    """)
    _logger.info("GZ RH 4.0.0: %s repasse(s) com modelo preenchido.",
                 cr.rowcount)

    cr.execute("""
        UPDATE gz_repasse r
           SET origem = COALESCE(e.gz_origem_quantidade, 'manual')
          FROM hr_employee e
         WHERE r.employee_id = e.id
           AND r.origem IS NULL
    """)
    _logger.info("GZ RH 4.0.0: %s repasse(s) com origem preenchida.",
                 cr.rowcount)

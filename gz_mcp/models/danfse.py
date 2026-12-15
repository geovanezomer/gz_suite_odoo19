# -*- coding: utf-8 -*-
"""
Reexportação da geração de DANFSE.

A implementação vive em ``gz_emissao_notas_focus.models.danfse``, que já é
dono do cliente Focus, do XML e da representação visual das notas. Este
módulo é dependente daquele (ver ``__manifest__.py``), então a importação é
segura.

O arquivo existe só para preservar os pontos de importação internos
(``from .danfse import gerar_danfse_ou_none``) sem duplicar 60 linhas de
código que estavam divergindo apenas no comentário — o mesmo padrão de
"um caminho de código, vários chamadores" aplicado em ``gz_aplicar_nfe``.
"""
from odoo.addons.gz_emissao_notas_focus.models.danfse import (  # noqa: F401
    DISPONIVEL,
    Danfse,
    DanfseIndisponivel,
    gerar_danfse,
    gerar_danfse_ou_none,
)

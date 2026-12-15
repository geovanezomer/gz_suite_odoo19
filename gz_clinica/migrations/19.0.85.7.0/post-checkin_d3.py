# -*- coding: utf-8 -*-
"""19.0.85.7.0 — D3 (dono, 24/11/2026 13:42): ligar nas CINCO unidades a trava do check-in sem benefício.

"Não podem usar a clínica" = perdem o convênio, continuam pacientes: o check-in COMO CONVENIADO de quem está sem titular
válido (vínculo inativo, carteirinha vencida) é recusado; o atendimento particular continua (a mensagem diz isso).
Em 20/11 a trava estava ligada em 1 de 5 unidades. Roda uma vez (na subida para esta versão); depois, quem quiser
desligar numa unidade desliga em Configurações da Clínica, e a migração não volta a ligar.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("UPDATE res_company SET gz_checkin_bloqueia_sem_beneficio = TRUE "
               "WHERE gz_checkin_bloqueia_sem_beneficio IS NOT TRUE")
    _logger.info("gz_clinica 19.0.85.7.0 (D3): trava do check-in sem benefício ligada em %s unidade(s).",
                 cr.rowcount)

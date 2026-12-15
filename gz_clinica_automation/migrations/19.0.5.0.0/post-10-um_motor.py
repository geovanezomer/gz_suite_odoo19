# -*- coding: utf-8 -*-
"""Q7 (dono, 11/11/2026): as réguas da clínica no `gz_automation` são arquivadas, com a nota.

A clínica tem UM motor de mensagens, a fila do `gz_clinica_whatsapp`. As fontes de evento da clínica
saíram desta ponte (19.0.5.0.0); as réguas que as usavam ficam ARQUIVADAS — não apagadas: o
histórico de envios (`gz.regua.envio`) continua ligado a elas — com a nota no nome, que é o que a
lista de réguas arquivadas mostra. SQL: o evento da régua não está mais na lista de opções do campo.
Idempotente (a nota não se repete).
"""
import logging

_logger = logging.getLogger(__name__)

FONTES_DA_CLINICA = ("clinica.consulta_proxima", "clinica.consulta_finalizada",
                     "clinica.retorno_previsto")
NOTA = " — desativada: a fila do WhatsApp da clínica cuida disso"


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE gz_regua
           SET active = FALSE,
               name = CASE WHEN position(%(nota)s in name) > 0 THEN name ELSE name || %(nota)s END
         WHERE fonte IN %(fontes)s
     RETURNING id""", {"nota": NOTA, "fontes": FONTES_DA_CLINICA})
    ids = [linha[0] for linha in cr.fetchall()]
    _logger.info("gz_clinica_automation (Q7): %d régua(s) da clínica arquivada(s): %s",
                 len(ids), ids)

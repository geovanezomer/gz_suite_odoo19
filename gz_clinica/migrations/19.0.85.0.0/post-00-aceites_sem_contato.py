# -*- coding: utf-8 -*-
"""19.0.85.0.0 — obra 0811 (N1b, CD-2): o contato fora da prova LEGÍVEL dos aceites antigos.

Os aceites do contrato registrados por código antes da obra 0811 guardam o celular (e o e-mail)
no texto de `aceite_evidencia` — "Código enviado a <telefone digitado>" ou "Código confirmado —
WhatsApp …; e-mail …" — e no motivo do evento "aceite" do vínculo, que todo mundo que lê o vínculo
lê; depois de uma troca de contato, é o contato anterior (CD-2: só o administrador). O texto
inteiro passa para `aceite_evidencia_contato` (`base.group_system`), a prova legível fica neutra e
o motivo dos eventos é reescrito por SQL. Lógica em
`gz.clinica.paciente.convenio._gz_migrar_evidencias_aceite` (testada em `tests/test_aceite_contato.py`),
contagem antes/depois no log. Faça o backup antes do `-u` (procedimento de sempre).
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    saida = env["gz.clinica.paciente.convenio"]._gz_migrar_evidencias_aceite()
    _logger.info("gz_clinica 19.0.85.0.0 (CD-2, aceites antigos): antes %(antes)s vínculo(s) com "
                 "o contato na prova; migrados %(migrados)s; eventos reescritos %(eventos)s; "
                 "depois %(depois)s.", saida)

# -*- coding: utf-8 -*-
"""Pure reconciliation engine (no Odoo imports allowed in this package).

Everything under ``motor/`` works on the plain data types of
:mod:`.tipos` (integer cents, ``datetime.date``) so it can be tested
without a database and replayed against the golden corpus.  A static test
(``tests/test_motor_puro.py``) fails if any file here imports ``odoo``.

``VERSAO_MOTOR`` is stored on every suggestion and decision; bump it
whenever a change can alter a suggestion for the same input.
"""

# 2.0.1 (audit A-1): the suggestion fingerprint covers the proposal (action, band, display
# level, rule, target). Suggestions are unchanged (same corpus baseline content), but every
# stored fingerprint changes, so the suggestion job recomputes them all after the upgrade.
# 2.0.2 (audit N-1): a partner-mapping rule not approved by a Manager never leads to green
# (``RegraCompilada.aprovada``, default True). Same corpus results (the corpus rules carry no
# approval flag: approved); stored suggestions of unapproved mapping rules may change, so the
# version moves and the suggestion job recomputes them.
VERSAO_MOTOR = "2.0.2"

# Public entry point (contract V10).  Imported after VERSAO_MOTOR: the
# submodules read it at import time.
from .camadas import sugerir, sugerir_detalhado  # noqa: E402,F401

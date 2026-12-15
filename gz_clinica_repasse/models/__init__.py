# -*- coding: utf-8 -*-
# Regra antes da linha: a linha guarda a regra aplicada (Many2one).
from . import repasse_regra
from . import repasse_linha
# DEPOIS dos modelos do repasse: estendem modelos do gz_clinica com
# relações para eles.
from . import consulta_procedimento
from . import hr_employee
from . import res_company
# Cartões do repasse no painel (gancho de `gz.clinica.indicadores`).
from . import painel

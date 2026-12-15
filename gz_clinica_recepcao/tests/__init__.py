# -*- coding: utf-8 -*-
# Auditoria 29/08/2026 — os primeiros testes do módulo. Eram 1.407
# linhas de API usada pela recepção o dia inteiro, sem nenhuma
# verificação: rota sem teste é o que quebra num sábado.
from . import test_api_recepcao
from . import test_serializar_convenio
# FP1 (H9 do P1 da Gestão de Contratos, 22/10/2026): a API só para a equipe interna.
from . import test_portal_bloqueado

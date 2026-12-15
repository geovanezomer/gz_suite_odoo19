# -*- coding: utf-8 -*-
from . import painel_chamada
# API REST v1 — superfície do aplicativo. O app_api antigo (JSON-RPC)
# permanece por compatibilidade e será removido quando nada mais o usar.
from . import api_v1
from . import app_api
from . import portal_paciente
# Obra 0811 (N1b, Q11 e SEG-1): a conta padrão do portal (/my/account, /my/address/submit) não
# troca celular, e-mail, nome nem CPF do associado.
from . import portal_conta

# captura_foto.py (rota /clinica/capturar-foto) apagado em 06/09/2026.
# Nunca esteve neste __init__ — a captura de foto é o client action
# `gz_clinica.captura_foto` em static/src/js, chamado pelo botão do
# paciente e do funcionário. A rota HTTP e o template QWeb eram a
# versão anterior, que ficou no disco sem carregar.
from . import documentos
# Upgrade clínico (onda 0, 12/10/2026): .ics da consulta (T7).
from . import agenda_ics
# Obra 0811 (N1a, CD-1): a página pública em que a pessoa confirma o contato novo com o código.
from . import contato_publico

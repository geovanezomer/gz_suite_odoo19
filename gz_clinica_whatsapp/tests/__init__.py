# -*- coding: utf-8 -*-
# Auditoria 29/08/2026 — o link público de documento clínico, exercitado
# pela rota. Era a única das três superfícies públicas apontadas sem
# teste de integração, e é onde o token adivinhável viveu sem ser visto.
from . import test_documento_publico
from . import test_whatsapp
from . import test_modo_teste
from . import test_preparo_whatsapp
from . import test_lote_concorrente
# Upgrade clínico (onda 0, 12/10/2026): stubs das tarefas T6 e R2.
from . import test_regua_correcoes
from . import test_contato_whatsapp
# Auditoria independente (13/10/2026), achado A-05: {link_agenda} com
# Google + .ics nas réguas semeadas e nos contatos a fazer.
from . import test_fix_link_agenda
# INTA4 (onda a4, 16/10/2026): "Enviar teste agora" só para quem altera a regra.
from . import test_rpc_privado
# FW1 (22/10/2026): a fila da clínica no modo restrito do WhatsApp.
from . import test_fw1_restrito
# FW2b (22/10/2026): a ponte do código do aceite devolve o resultado (o e-mail leva junto).
from . import test_fw2b_aceite
# Obra 0811 (N2a): a fila segue o celular novo na troca; ninguém manda a quem tem as mensagens suspensas.
from . import test_contato_fila
from . import test_confirmacao_respondida
# Pacote 0811n, grupo B (11/11/2026): BUG-01, 02, 04, 05 e DB-5.
from . import test_lote_b_1111
# Pacote 0811p, grupo A4 (12/11/2026): a fila não reenvia o que pode ter saído (WPP-3) e o LID (WPP-1).
from . import test_lote_a4_1211

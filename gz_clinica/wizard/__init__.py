# -*- coding: utf-8 -*-
from . import checkin_wizard
from . import chamar_proximo_wizard
from . import reagendar_wizard
from . import cancelar_consulta_wizard
from . import reabrir_consulta_wizard
from . import perfil_acesso_wizard
from . import contrato_wizards
from . import aceite_wizard
# Obra 0811 (N1a): o "Atualizar contato" do backend (gestor), em duas etapas.
from . import contato_wizard
# Obra 0811 (N1a, correção 2): o "Registrar falecimento" do gestor (registra e confirma).
from . import falecimento_wizard
from . import vinculo_excecao_wizard
# O2C / S8 (onda 2): "Mudar de titular" com a janela "o que vai acontecer".
# Obra ARQ, F3: o mixin das janelas que chamam o motor de família (antes das janelas).
from . import familia_janela
from . import mudar_titular_wizard
# O2F (2011, onda 2): "O que vai acontecer" antes de tirar/incluir de novo um dependente, cancelar
# por falecimento e confirmar o falecimento (S1, S4, S9, D9). DEPOIS de falecimento_wizard.
from . import confirmar_acao_wizard
# O2D (D5): "Multa de contrato anterior" — o gestor registra quitada, parcelada ou perdoada.
from . import multa_aberta_wizard
# O5A (2011, onda 5): "Desfazer cancelamento" (só o administrador), com a janela "o que vai acontecer".
from . import desfazer_cancelamento_wizard
# O5B (onda 5): "Trocar de cooperativa ou convênio" com a janela "o que vai acontecer" (só o gestor).
from . import troca_convenio_wizard

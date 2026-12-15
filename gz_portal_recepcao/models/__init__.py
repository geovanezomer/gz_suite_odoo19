# -*- coding: utf-8 -*-
# Ordem: `res_users` antes de `res_company` (a empresa usa o nome do grupo de lá); `historico` faz
# `_inherit` de `gz.termo.link` (gz_contratos_clinica + gz_clinica_adesao, nas dependências).
from . import res_users
from . import res_company
from . import ir_http
from . import res_config_settings
from . import log_area
from . import ator
from . import historico
from . import consultas
# R2 (FR2)
from . import ato
from . import adesao_campos
from . import convenio
from . import acoes
from . import contrato_dependentes
from . import relatorio
# R3 (FR3): a vigência do termo corrigido ("Substituído"), a correção e o "o que mudou", os atos
# Corrigir/Devolver e o Editar contrato (aditivo ou inclusão).
from . import correcao
from . import substituido
from . import acoes_r3
from . import editar
# R4 (FR4): troca de UC e exclusão pelo Editar contrato, pedido de desistência/cancelamento,
# relatório semanal ao gestor e a transição dos links por token.
from . import editar_r4
from . import desistencia
from . import relatorio_semanal
from . import transicao_links
from . import lembrete_cooperativa
# FR9 (24/10/2026): a assinatura em papel (offline) no Contrato de Dependentes. Depois de
# contrato_dependentes e acoes (estende o modelo do contrato e usa o `_gz_fazer`).
from . import termo_papel
# FR8 (24/10/2026): aprovar e abrir o próximo, "Meu dia", atrasados para "Ligar", a tela "Ligar"
# com roteiro e resultados, e a aba "Auditoria".
from . import fr8
# FR11 (24/10/2026): roteiros globais em HTML e a Auditoria só dos enviados, por período.
from . import fr11
# FR12 (24/10/2026): roteiro em HTML de verdade (migração) e substituir as fotos pela ficha.
from . import fr12
# FR13 (24/10/2026): "Meu dia" em texto e a pergunta de segunda-feira.
from . import fr13
# FR14 (26/10/2026): exclusão de dependente ou cancelamento pela recepção (termo em papel).
from . import saida
# obra 0811: ganchos de dados do visual novo (stubs; PLANO.md §5.3)
from . import ganchos_visual
# obra 0811 · L2: o Meu dia (KPIs, semana, "O que fazer agora") e as linhas das filas no visual
# novo — DEPOIS de ganchos_visual (o stub de `_gz_o_que_fazer` não chama super)
from . import dia
# obra 0811 · REL: os relatórios de exclusão e de cancelamento (D-V6), o "baixou × enviou" (item 2)
# e a Auditoria "quem fez o quê" (O5); o CEP buscado pelo servidor (item 4).
from . import relatorio_saida
from . import exportacao
from . import auditoria
from . import cep
# obra 0811 · R-SEG parte 2: "Atualizar contato", "Não fui eu" → gestor, a conta da recepcionista
from . import contato
from . import ficha_v
# obra 0811 · R-FAM: a ficha da família, o "Registrar para o gestor" e o "Completar CPF" (depois
# dos ganchos do visual: estende `_gz_o_que_fazer` e `_gz_ficha_extra`)
from . import familia
from . import vinculo_saida
# onda 2 · O2E (C9, D8): o "tirar dependente" do portal do associado vira o termo de exclusão da
# saída (depois de `saida`: usa o `gz.recepcao.saida` e estende o efeito da exclusão)
from . import portal_exclusao
# Onda 2 (O2D, D5): a multa "a conferir pelo gestor" do balcão conta como multa em aberto na
# readesão (ponto `_gz_multas_a_conferir` do gz_clinica).
from . import multa_aberta
# onda 4 (O4A): a porta única na ficha (os cartões, o recorte do Editar, Virar titular e Mudar de
# titular) — por último: estende a ficha, o Editar e o efeito da exclusão (depois de saida/portal)
from . import porta_unica
# Onda 4 · O4B (25/11/2026): a prova do papel com código (C6/SEG-1) e as portas "Voltar a ser
# associado" e "Cancelar o contrato" a partir da pessoa (depois de saida, termo_papel e familia:
# estende os três)
from . import o4b_papel
from . import o4b_fluxos
# OP (dono, 25/11): as portas do balcão padronizadas — o "Contrato de dependentes" como busca de
# CONTRATOS com as linhas dos Concluídos (depois de dia, lembrete_cooperativa e familia: usa as linhas
# deles e a ficha)
from . import op_portas
# E5 do motor de família (obra ARQ F3, etapa 3): o balcão pelo motor (ganchos do motor)
from . import motor_balcao

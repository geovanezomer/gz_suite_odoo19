# -*- coding: utf-8 -*-
"""Obra 2811 (F2.1, conselho ENG-3/ODO-1, dono 28/11/2026): a caixa "Para o gestor".

Tudo o que o gestor decide no ciclo do contrato é uma atividade nativa (`mail.activity`) do tipo
`TIPO_GESTOR` — transferência, multa antiga, troca de cooperativa, falecimento, mudar de titular,
UC no nome de outro, o registro GES/ do balcão, a multa do cancelamento, a desistência, os papéis.
O menu "Para o gestor" lista as abertas desse tipo. Sem modelo novo: o fato continua provado nos
eventos e nos registros de cada assunto; a caixa só junta o que está ABERTO.

Use sempre `activity_schedule(TIPO_GESTOR, ...)` no lugar de "mail.mail_activity_data_todo"
quando a tarefa é do gestor.
"""

#: o xmlid do tipo de atividade da caixa do gestor (data/gestor_caixa_data.xml)
TIPO_GESTOR = "gz_clinica.mail_activity_type_gestao_contratos"

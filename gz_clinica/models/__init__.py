# -*- coding: utf-8 -*-
# PRIMEIRO de todos: define o mixin de papéis e o decorador
# `exige_papel`, que consulta_fluxo e consentimento_autorizacao importam
# no topo. Carregar depois deles produziria ImportError na instalação.
from . import gz_papeis
# Constantes de seleção (Python puro, sem modelo): quem precisa importa
# com `from .gz_selecoes import ...`. Registrado aqui só por clareza.
from . import gz_selecoes
# Marcas de fluxo do servidor (FF3c, 19/10/2026; Python puro, sem modelo): o valor que só o
# servidor põe no contexto (`MARCA`) e quem o confere (`gz_marca`). O autoatendimento e os termos
# importam daqui. Registrado aqui só por clareza.
from . import gz_marcas

from . import especialidade
from . import consultorio
from . import convenio
from . import cid10
from . import tipo_consulta
from . import procedimento
from . import odontograma
from . import plano_tratamento
from . import ir_actions_report
# Imutabilidade do chatter clínico: mensagem de atendimento não se
# edita. PRIMEIRO na lista — estende mail.message e mail.thread, que
# tudo o mais herda.
from . import mail_message_clinico
from . import res_company
from . import paciente
# Filiação (nome da mãe e do pai, 19/10/2026): `_inherit` de res.partner;
# o autoatendimento importa daqui a regra de texto dos dois nomes.
from . import paciente_filiacao
# Q63 (obra 0512, correção 2): a trava da família, fase 1 (importação recusada, saída por fora
# registrada); o `write` do vínculo (paciente_convenio) a chama.
from . import familia_trava
from . import paciente_convenio
# DEPOIS de `paciente_convenio`: faz `_inherit` dele para acrescentar
# `uc_id`.
from . import uc
# Depois de paciente_convenio: o gerador de números consulta o vínculo
# para saber quem é associado ativo.
from . import clube_sorteio
from . import paciente_doenca
from . import paciente_vacina
from . import hr_employee
from . import profissional_ausencia
from . import triagem
from . import consulta_estados
from . import consulta
# Upgrade clínico (onda 0, 12/10/2026): LOGO DEPOIS de `consulta`, e nesta
# ordem. Os três fazem `_inherit` dela; foram tirados de `consulta.py`
# (espelho no calendário, classificação do agendamento) ou nasceram
# agora (confirmação única). O `create`/`write`/`unlink` do espelho
# precisa envolver DIRETAMENTE o de `consulta.py`, para a sincronização
# com o calendário continuar rodando antes das demais camadas — não
# reordene.
from . import consulta_espelho
from . import consulta_tipo
from . import consulta_confirmacao
# DEPOIS de `consulta`: faz `_inherit` dela. Import de _inherit antes de
# quem define derruba a INSTALAÇÃO — é o que o verificador `--ordem`
# procura, e eu errei isto na primeira tentativa.
from . import consulta_faturamento
# DEPOIS de `plano_tratamento` (faz _inherit) e de
# `consulta_faturamento` (cria a cobrança que ele gera).
from . import plano_tratamento_convenio
# DEPOIS de `odontograma`, `plano_tratamento` e `consulta_faturamento`:
# faz _inherit dos três.
from . import odontograma_paciente
# DEPOIS de `consulta_faturamento` (usa `valor_total` e
# `faturar_para_id`) e de `uc` (usa `uc_id.conferencia`). Errei a ordem
# na primeira tentativa e o verificador `--ordem` pegou.
from . import consulta_fluxo
# **DEPOIS de `consulta_fluxo`.**
#
# Os dois sobrescrevem `action_fazer_checkin`, e o `consulta_fluxo` NÃO
# chama `super()` — ele define o fluxo base. Importado por último, ele
# apagava a conferência de benefício: o bloqueio configurado nunca
# executava, e paciente sem carteirinha entrava na fila.
#
# Encontrado ao rodar a suíte em 30/08/2026. Nenhum verificador pega:
# ordem de import só importa quando dois módulos tocam o mesmo método,
# e isso não aparece em análise por arquivo.
from . import checkin_beneficio

# DEPOIS de `consulta`: faz `_inherit = "gz.clinica.consulta"`, e o
# modelo precisa existir no registry. Estava dentro de `gz_papeis`, que
# carrega primeiro — e a instalação quebrava com
# "Model 'gz.clinica.consulta' does not exist in registry".
from . import gz_prontuario_imutavel
from . import consulta_clinico
from . import consulta_agenda

# DEPOIS de consulta_agenda, e o motivo é a ordem de execução: este
# módulo trava a agenda no `create`/`write`, e a trava precisa vir ANTES
# do `@api.constrains` que valida conflito. Carregado depois, seu
# `super()` envolve a validação — carregado antes, seria envolvido por
# ela e travaria tarde demais.
from . import consulta_concorrencia
# DEPOIS de consulta_agenda: reusa _intervalo e as mesmas regras de
# conflito, em vez de reimplementá-las. Grade e salvamento discordando
# seria pior que não ter grade.
from . import consulta_horarios

# Feriados e recessos. ANTES de `consulta_horarios` não daria: ele
# consulta o modelo. Depois de `consulta` porque estende a consulta.
from . import fechamento
# Reagendamento estruturado e retorno programado. DEPOIS de
# consulta_horarios: a ação de agendar retorno usa a grade de vagas.
from . import consulta_reagendamento
# Validação de convênio. DEPOIS de paciente_convenio, que define o
# modelo da carteirinha que este estende.
from . import consulta_convenio
# Acesso do paciente pelo app: token com validade, sem criar res.users.
# Sessões, auditoria e idempotência. ANTES de paciente_acesso, que
# referencia gz.clinica.paciente.sessao ao validar o código.
from . import api_sessao
from . import paciente_acesso
# Conciliação da remessa das cooperativas. DEPOIS de paciente_convenio,
# que define a carteirinha (UC) contra a qual a conciliação cruza.
# Avaliação do atendimento. Vive AQUI e não na ponte de automação: é
# dado do prontuário, e a API do app depende dele.
from . import consulta_avaliacao
# Contador de pacientes aguardando por profissional.
#
# Nasceu como filtro "Meus pacientes" e sobrou só o contador: a
# proteção contra chamar o paciente do colega já existia como ir.rule
# (rule_consulta_profissional), que é mais forte — o médico não VÊ a
# consulta alheia.
from . import consulta_minha_fila
from . import fila_atendimento
# DEPOIS de `fila_atendimento` (faz _inherit dele) e de
# `consulta_faturamento` (usa `valor_total` via related). Errei a ordem
# na primeira tentativa; o verificador `--ordem` pegou.
from . import fila_espera_tempo
# DEPOIS de `triagem` (faz _inherit) e de `consulta_fluxo` (sobrescreve
# `action_concluir_triagem`).
from . import triagem_qualidade
from . import prescricao
from . import prescricao_template
from . import exame
# DEPOIS de `exame` (faz _inherit dele) e de `procedimento` (Many2one).
from . import exame_catalogo
# DEPOIS de `exame` e `exame_catalogo`: faz _inherit do primeiro e
# Many2one para o segundo.
from . import exame_pedido
# DEPOIS de `paciente` (define is_paciente, convenio_ids) e de
# `convenio` (is_convenio).
from . import partner_filtros
from . import atestado

# Controle de frequência do profissional.
#
# **Estava aqui como nota** — "DECLARA _name gz.clinica.frequencia —
# nunca carrega" — preservado da consolidação para que aquela fosse
# refatoração pura.
#
# A avaliação que a nota pedia aconteceu: o modelo é completo (entrada,
# saída, horas, pacientes atendidos), a view existe, e o N+1 do
# `_compute_pacientes_atendidos` já foi corrigido numa auditoria. Não
# há motivo para continuar desligado.
#
# E havia consequência concreta: ao registrar a view e o ACL nas
# rodadas anteriores, sem o modelo carregado o `model_id` do
# `ir.model.access` ficava NULO e a instalação abortava com
# "null value in column model_id violates not-null constraint".
from . import frequencia

# Alerta de alergia na prescrição. O dado já existia em dois lugares e a
# prescrição não consultava nenhum — paciente com alergia a penicilina
# marcada na triagem podia receber amoxicilina sem aviso.
from . import prescricao_alergia

# Termo de consentimento e pré-autorização de convênio. O primeiro é
# exigência legal, sobretudo com menor de idade; o segundo evita glosa
# descoberta semanas depois, no retorno da remessa.
from . import consentimento_autorizacao

# Log de acesso a prontuário. Com leitura livre, a defesa deixa de ser
# "ninguém vê" e passa a ser "sabe-se quem viu" — que é o que a LGPD
# cobra de dado sensível.
from . import gz_acesso_log

# Lista de espera. Cancelamento deixava a vaga morrer: ninguém avisado,
# horário vazio na agenda de um profissional que está na clínica de
# qualquer forma. É a perda mais silenciosa de uma clínica pequena.
from . import lista_espera

# Programa de indicação. Pontos em vez de comissão: comissão a pessoa
# física é rendimento tributável, toca em terreno da ANS e do CFM, e sai
# do caixa. Ponto trocado por exame fica dentro da clínica e TRAZ o
# paciente de volta.
from . import referral_pontos
from . import referral_resgate
# DEPOIS de `referral_resgate` (herda resgate e indicacao),
# `clube_sorteio` (número extra) e `consulta_faturamento` (a linha em
# que o voucher é aplicado). Errei a ordem na primeira tentativa; o
# verificador `--ordem` pegou os dois _inherit.
from . import voucher_desconto
# DEPOIS de tudo que define campos em `res.company`: só expõe `related`
# dos que já existem.
from . import checkin_portal
from . import config_completa

# Autonomia do paciente no portal. Reduz chamada à recepção deixando ele
# resolver o comum: remarcar, atualizar contato, informar UC. O que vira
# glosa se estiver errado — convênio, carteirinha — entra como
# SOLICITAÇÃO, não como fato.
from . import portal_autonomia

# Conciliação da remessa mensal das cooperativas.
#
# DEPOIS de `paciente_convenio` e `uc`: cruza a lista enviada pela
# cooperativa contra os vínculos cadastrados, e consulta os dois.
#
# Estava escrito e nunca foi ativado — 634 linhas fora do
# models/__init__.py, view fora do manifesto, sem ACL. A auditoria de
# 03/09/2026 encontrou. O que ele resolve é caro e silencioso: titular
# que cancelou continua sendo atendido como conveniado, a clínica presta
# o serviço e não recebe, e ausência não gera evento que alguém veja.
from . import convenio_remessa
# 22/09/2026 — plano comercial: DEPOIS de paciente_convenio e convenio
# (estende o vínculo e a coparticipação) e plano antes do vínculo.
from . import plano_comercial
from . import vinculo_contrato
# Falecimento informado ou confirmado: nenhum vínculo LIGA (BUG-06/C12). DEPOIS de vinculo_contrato
# (faz _inherit do vínculo); os campos do falecimento (paciente_eventos) só são lidos em execução.
from . import vinculo_falecimento
# DEPOIS de vinculo_contrato: também estende gz_preco_para e o vínculo.
from . import limites_uso
# 23/09/2026 — inviolabilidade: DEPOIS de consentimento, doença, vacina
# e mail_message_clinico (estende os três e importa a constante).
from . import prontuario_inviolavel
# 23/09/2026 — operação diária: agenda, caixa e receita.
from . import operacao_diaria
# 23/09/2026 — aceite do contrato: DEPOIS de vinculo_contrato (sobrescreve
# multa, readesão e transferência).
from . import aceite_contrato
# FR3 (22/10/2026, D-R4): o efeito do termo ADITIVO no vínculo (depois do aceite).
from . import aditivo
# 23/09/2026 — cobrança opcional do plano e prontuário em PDF.
from . import plano_faturamento
from . import prontuario_pdf
# 24/09/2026 — arquivar = sair do convênio. DEPOIS de vinculo_contrato:
# o write daqui envolve o de lá (desarquiva antes, arquiva depois).
from . import arquivamento
from . import comunicado
from . import reajuste
from . import documento_publico
from . import gz_rotulos
from . import exame_painel_categoria
from . import exame_catalogo_subcategoria
from . import exame_preparo
from . import agenda_horarios
from . import inclusao_dependentes
# Upgrade clínico (onda 0, 12/10/2026): no FIM, nesta ordem. Fazem
# `_inherit` de consulta, paciente e empresa, ou declaram modelos novos
# (visões SQL, retrato da ocupação, contatos e o painel).
from . import consulta_agenda_visual
from . import paciente_atividade
from . import relatorio_paciente
from . import relatorio_atendimento
from . import ocupacao_dia
from . import contato_pendente
from . import painel_indicadores
# Obra 0811 (N1a): a troca de contato provada (a trava do `res.partner.write`, o registro imutável,
# a espera de 7 dias), o acesso e as sessões (`contato_acesso`), o falecimento e o CPF completado.
# No FIM: estende res.partner, res.company, res.users e o "Juntar contatos", e
# lê o vínculo e o aceite.
from . import contato
from . import contato_troca
from . import contato_acesso
from . import paciente_eventos
# Obra 0811 (N1b): o app na troca de contato (estende o gancho do núcleo — DEPOIS dele).
from . import contato_app
# Exceções do administrador (09/11/2026): desfazer a saída por engano e reincluir sem quarentena.
from . import vinculo_excecoes
# Pacote 0811p (CLI-4): "Retorno em (meses)" no procedimento preenche o retorno previsto.
from . import recall
# Pacote 0811r (B2): o que falta configurar na clínica, no ponto do gz_base.
from . import gz_pendencias_clinica
# Onda 1 (P1, 24/11/2026): "um titular por UC" no modelo e no banco (chave, índice, legado). No FIM:
# a trava do `create`/`write` roda ANTES das regras de contrato, inclusão e aceite.
from . import vinculo_uc_titular
# Onda 2 (O2A, 24/11/2026): cancelar o titular fecha tudo o que estava aberto (C7/BUG-04), as
# consultas marcadas (D3) e a prévia do "Cancelar contrato" (S2). Depois do vínculo e da consulta.
from . import vinculo_cancelamento_familia
# O2C (onda 2, 24/11/2026): "um titular só" (D10), "Mudar de titular" (P2/S8) e o dependente que
# vira titular (D4): legado, prazo herdado e a saída assinada pelo próprio (configuração).
from . import vinculo_mudar_titular
# O2F (onda 2 do ciclo do contrato, 24/11/2026): as prévias dos popups S1/S4/S9 e a tarefa do
# falecimento (D9). No FIM: estende o vínculo (vinculo_contrato, vinculo_falecimento) e o
# "Confirmar falecimento" (paciente_eventos).
from . import vinculo_confirmacao
from . import vinculo_consultas_volta
# O2B (obra 2011, onda 2): transferência de titularidade inteira — só o gestor, motivo tipificado,
# o novo assina antes, a UC vai junto, trocas e quarentena pela linhagem da família.
from . import vinculo_transferencia
# Onda 2 (O2D, 24/11/2026): readesão com um rótulo só (C8) e a multa de contrato anterior em aberto,
# resolvida pelo gestor (D5).
from . import vinculo_multa_aberta
# O5A (obra 2011, onda 5 — D6/C15): "Desfazer cancelamento" do administrador. DEPOIS do O2A (estende
# `_gz_fechar_familia_cancelada`) e do vinculo_consultas_volta (as consultas voltam no `write`).
from . import vinculo_desfazer_cancelamento
# Onda 3 (T1-A, 25/11/2026): a alteração do contrato no núcleo — a regra pura (`alteracao_regra`) e a
# prévia/aplicação no vínculo do titular. No FIM: usa o aditivo, a prévia de entrada, a do
# cancelamento (O2A) e o falecimento.
from . import alteracao_contrato
# O5B (obra 2011, onda 5): troca para OUTRA cooperativa/convênio com continuidade (D1, 6b) — multa
# isenta, prazos herdados, o elo da troca nas trocas/quarentena/desistência. DEPOIS da transferência
# (estende a linhagem dela) e do cancelamento da família (O2A).
from . import vinculo_troca_convenio
# Onda 3, Tempo 3, 3b/3c (O3T3B, 25/11/2026): a trava CUMULATIVA de identidade (C10) — o histórico
# de 12 meses, o registro da ficha (evento "correcao") e o parâmetro que exige o termo. Depois da
# alteração do contrato (usa os textos e a regra dela).
from . import identidade_associado
# Obra 0512 (frente NÚCLEO, 05/12/2026): titular só adulto (Q47) em todo caminho que faz alguém
# PASSAR a titular, e a saída do dependente adulto a pedido próprio (Q49). No FIM: a trava do
# `create`/`write` roda antes das regras dos outros arquivos (recusa cedo, nada gravado).
from . import vinculo_titular_adulto
# Obra ARQ, F3 (15/12/2026): o MOTOR DE FAMÍLIA (`gz.clinica.familia`: acoes/previa/efetivar), a
# chave contra o clique duplo (`gz.clinica.ato`) e o canal no histórico. No FIM: delega às regras de
# todos os arquivos acima (o motor CHAMA a regra existente).
from . import familia_ato
from . import familia_motor

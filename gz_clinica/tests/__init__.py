# -*- coding: utf-8 -*-
# Base compartilhada: `profissional_id` é required=True na consulta,
# e repetir o helper em cada classe produziu 47 AttributeError.
from . import comum

from . import test_fluxo_consulta
from . import test_maquina_estados
from . import test_triagem
from . import test_chatter_html
from . import test_profissional_nativo
from . import test_sobreposicao_agenda
from . import test_modelo_prescricao
from . import test_horarios_disponiveis
from . import test_reagendamento_retorno
from . import test_convenio_consulta
from . import test_app_acesso
from . import test_avaliacao
from . import test_minha_fila
from . import test_api_v1
from . import test_chatter_imutavel

# Duração da vaga. O `getattr` apontava para campo inexistente e a
# duração por tipo de consulta nunca era respeitada — a agenda oferecia
# vaga de 30 minutos para consulta de 60.
from . import test_duracao_vaga

# Alerta de alergia, consentimento e pré-autorização. O primeiro fecha
# uma lacuna de segurança: o dado existia em dois lugares e a prescrição
# não consultava nenhum.
from . import test_alergia_consentimento

# Papéis, guarda de ações e imutabilidade. A invariante central:
# consulta finalizada não é editável NEM pelo administrador — abrir
# exceção para quem tem mais poder é abrir para todo mundo.
from . import test_papeis_fluxo

# Concorrência no agendamento. O `@api.constrains` valida em Python,
# dentro da transação: com dois usuários simultâneos cada um enxerga um
# banco sem o outro, e as duas marcações passam sem erro.
from . import test_concorrencia_agenda

# Consultas ao banco por operação. N+1 não quebra nada — só fica lento,
# e devagar: com dez registros ninguém nota, com dez mil a tela trava.
from . import test_performance

# Lista de espera. Cancelamento deixava a vaga morrer — a perda mais
# silenciosa de uma clínica pequena: o custo já foi pago e a receita
# some, com paciente querendo aquele horário.
from . import test_lista_espera

# Tabela de substâncias, perfis de acesso e telas novas. O que bloqueava
# a operação era a tabela vazia: o alerta de alergia existia e nunca
# disparava.
from . import test_perfil_substancias

# Programa de indicação. Os módulos de mercado creditam NO CADASTRO —
# pagar por promessa é o que alguém explora ao descobrir que ganha ponto
# por digitar nomes.
from . import test_referral

# Segurança do portal. O erro clássico é usar sudo() antes de restringir
# o domínio — trocar o id na URL passa a dar acesso a qualquer um.
from . import test_portal_seguranca

# Autonomia do paciente no portal. Autonomia sem limite cria problema
# pior que a ligação que evita — daí as janelas configuráveis e as
# solicitações para o que vira glosa se estiver errado.
from . import test_portal_autonomia

# Feriados e recessos. Fechar num dia exigia lançar ausência para cada
# profissional — e bastava esquecer um para a agenda dele continuar
# oferecendo vaga com a porta fechada.
from . import test_fechamento

# Auditoria 29/08/2026 — o teto de pedidos de código (C2/C3). A função
# existia desde sempre e nunca fora testada; a busca por LIKE contra VAT
# formatado a tornava inócua em execução.
from . import test_rate_limit_acesso

# Auditoria 29/08/2026, parte A — dia local na chave do lock (M6) e
# auditoria da API que sobrevive à exclusão do paciente (M7).
from . import test_fuso_e_auditoria

# 30/08/2026 — clube de descontos e sorteio mensal.
from . import test_clube_sorteio

# 30/08/2026 — procedimento no atendimento, preço congelado e fatura.
from . import test_faturamento_consulta

# 30/08/2026 — Fase 1: orçamento com preço do convênio e cobrança
# gerada ao executar.
from . import test_plano_convenio

# 30/08/2026 — Fase 3: preço e cobrança no jsonrpc do aplicativo.
from . import test_app_api_faturamento

# 30/08/2026 — família da UC: quem está e quanto paga.
from . import test_familia_uc

# 30/08/2026 — UC como registro e conferência contra a remessa.
from . import test_uc

# 30/08/2026 — semáforo do benefício no check-in e fatura pendente.
from . import test_checkin_beneficio

# 30/08/2026 — tempo de espera, prioridade clínica e posição na fila.
from . import test_fila_espera

# 30/08/2026 — validação de sinais vitais, tempo e série histórica.
from . import test_triagem_qualidade

# 30/08/2026 — catálogo de exames e carga inicial de procedimentos.
from . import test_exame_catalogo

# 30/08/2026 — odontograma por paciente e regras de execução do plano.
from . import test_odontograma_paciente

# 30/08/2026 — voucher manual, comissão preservada e número extra.
from . import test_voucher_comissao

# 30/08/2026 — agrupamentos e valores nos relatórios.
from . import test_relatorios

# 30/08/2026 — toda configuração de res.company aparece na tela.
from . import test_config_completa

# 30/08/2026 — check-in pelo portal com janela de horário.
from . import test_checkin_portal

# 30/08/2026 — filtros de categoria e convênio nos contatos.
from . import test_partner_filtros
from . import test_familia_vinculo_2209
from . import test_totem_seguranca
from . import test_plano_comercial
from . import test_decisoes_2309
from . import test_operacao_2309
from . import test_arquivamento
from . import test_reajuste
from . import test_paineis
from . import test_navegacao
from . import test_regras_familia
from . import test_documentos_clinicos
from . import test_ausencias
from . import test_aba_saude
from . import test_nome_exibicao
from . import test_urls_legiveis
from . import test_painel_categoria
from . import test_catalogo_organizacao
from . import test_painel_tv
from . import test_totem_limite

# Upgrade clínico (onda 0, 12/10/2026): um arquivo por tarefa, etiquetado
# `gz_upgrade` + `gz_up_<tarefa>`. Nascem como stub; a tarefa dona escreve.
from . import test_agenda_unica
from . import test_agenda_visual
from . import test_estados_cancelamento
from . import test_tipo_agendamento
from . import test_convenio_preco
from . import test_familia_unica
from . import test_confirmacao_unica
from . import test_espelho_agenda
from . import test_agenda_ics
from . import test_paciente_atividade
from . import test_relatorios_medidas
from . import test_correcoes_pontuais
from . import test_permissoes_papeis
from . import test_portal_agendar
from . import test_api_canais
from . import test_assistente_horario
from . import test_painel
from . import test_contatos
from . import test_ocupacao
from . import test_orcamento_relatorio
# Integrador da onda 1 (pedidos A5, A8, A12–A16).
from . import test_integracao_onda1
# Integrador da onda 2 (remarcar × confirmação, tratamento sem consulta,
# faixa de ação do painel, filtros padrão das ações).
from . import test_integracao_onda2
# Auditoria independente (13/10/2026): A-03 ("A receber" sem a fatura),
# A-04 ("Minha produção" própria), A-09 (fuso da lista de espera) e A-11.
from . import test_fix_telas
# Onda a4 do autoatendimento (AC5, 16/10/2026): quem não tem papel na clínica (a secretária da
# conferência) não lê modelo clínico; portal e público não leem vínculo.
from . import test_isolamento_acesso
# INTA4 (onda a4, 16/10/2026): "Meus dados" do portal pelo parceiro da sessão; a API do contrato
# fora do RPC.
from . import test_integracao_a4
# Onda a5 (AC7, 16/10/2026): reauditoria R1 — nenhum método público do gz_clinica chega a `sudo`
# por RPC sem conferência (sinais vitais, portal, aplicativo, pontos; varredura AST).
from . import test_rpc_privado
# FF1 (19/10/2026, entrega 1910b): nome da mãe e nome do pai do paciente; obrigatórios para o
# dependente novo no balcão (linha nova de dependente na ficha).
from . import test_ff1_filiacao
# FF2 (19/10/2026, entrega 1910b): a filiação do dependente novo conferida no VÍNCULO (linha criada
# desligada e religada, vínculo direto por RPC/importação); livres: antigo, aprovação, transferência.
from . import test_ff2_vinculo_filiacao
# FF3 (19/10/2026, entrega 1910b): marcas de fluxo só do servidor (`gz_transferencia`,
# `gz_cancelamento_registrado` só em `sudo`), "aguardando aprovação" só pelo sistema, a filiação de
# quem vira dependente ou troca de pessoa, a solicitação "convênio" do portal e o texto (Cs, Co, NFC).
from . import test_ff3_marcas_filiacao
# FF3B (19/10/2026, entrega 1910b): a marca `gz_aceite_interno` só vale em `sudo` (o aceite do contrato
# não se regrava por RPC); assinatura, código, termo presencial, reabrir e readesão continuam.
from . import test_ff3b_aceite_interno
# FF3C (19/10/2026, entrega 1910b): as marcas de fluxo são a sentinela do servidor (`models/gz_marcas.py`):
# a marca que o cliente manda com um botão que eleva a `sudo` não vale (cancelar contrato, remessa,
# solicitação do portal), nem a do arquivamento e a da adesão nova; o vínculo nasce sem aceite.
from . import test_ff3c_marcas_sentinela
# FH1 (20/10/2026, pacote 2010a): as outras marcas de fluxo da clínica são a sentinela do servidor —
# expurgo de retenção (anexo/termo/histórico de saúde/acesso da API), recálculo interno e reabertura da
# consulta finalizada, agenda (passado/ausência), plano, histórico do contrato, UC, reajuste e espelho.
from . import test_fh1_marcas_clinica
# FH2 (20/10/2026, pacote 2010a): a mensagem clínica não se desmarca nem se reescreve/apaga por fora do
# servidor (`mail_message_clinico.py`); `action_recompute_is_odontologica` é privado por RPC.
from . import test_fh2_mensagem_e_recompute
# FH3 (20/10/2026, pacote 2010a): a mensagem clínica em lista branca fora do servidor (data, autor,
# destinatários, mover — H2-M1/H2-B2) e o anexo dela protegido como prontuário (H2-B1).
from . import test_fh3_mensagem_lista_branca
# FI1 (20/10/2026, pacote 2010b): a remessa casa a linha com a pessoa certa da UC (o titular
# cancelado derruba a família — H2-M2), o botão "Reabrir com justificativa" na consulta finalizada
# (H2-M1) e a evolução do médico sem "Criação de contatos" (OBS-1).
from . import test_fi1_remessa_reabrir_evolucao
# FI2 (20/10/2026, pacote 2010b): o rastro na ficha confere o PACIENTE antes do `sudo` (I1-M1), a
# remessa não casa CPF desconhecido com o titular (I1-B1) e receita/exame/atestado são do paciente
# da consulta (I1-B2).
from . import test_fi2_rastro_remessa_documento
# FJ1 (20/10/2026, pacote 2010c): a ficha (paciente, convênio, PJ, contato; consulta e pedido) abre
# para todo perfil da clínica, como o navegador — `groups=` nos nós de quem não lê o modelo
# (OBS-i1-1); `ficha_por_perfil.py` é a ferramenta (lista todos os campos que quebram).
from . import test_fj1_ficha_por_perfil
# FK1 (20/10/2026, pacote 2010c): o núcleo da câmera guiada (rosto com o MediaPipe vendorizado,
# documento e fatura sem IA, captura automática, câmera lembrada por modo, nada gravado espelhado) e
# a ação `gz_clinica.captura_foto` que o usa — Hoot, tour com a câmera simulada e os vendorizados.
from . import test_fk1_camera_guiada
# FR3 (22/10/2026, D-R4 da Gestão de Contratos): o efeito do termo aditivo no vínculo.
from . import test_fr3_aditivo
# FR4 (22/10/2026, F5/A4 da Gestão de Contratos): a troca de UC pelo termo aditivo.
from . import test_fr4_troca_uc
# FW1 (22/10/2026): o código de acesso sai no modo restrito do WhatsApp.
from . import test_fw1_codigo_acesso
# FW2b (22/10/2026): o código do aceite e o código de acesso do app pelos dois canais.
from . import test_fw2b_codigo_dois_canais
# FR14 (26/10/2026): o contrato já cancelado não se cancela de novo (multa dupla)
from . import test_fr14_multa_dupla
# Obra 0811 (N1a): a troca de contato provada no núcleo (trava, registro, código no contato novo,
# aviso ao antigo, revogação, espera de 7 dias, 90 dias), a página pública de confirmação e o
# falecimento/CPF completado.
from . import test_contato_troca
from . import test_contato_publico
from . import test_paciente_eventos
# Obra 0811 (N1b): o portal não troca o contato (Q11/SEG-1), a troca derruba o app (CD-3) e a
# espera de 7 dias no código do app; o código do aceite vai ao contato do cadastro (ENG-CONTATO-8,
# Q12, CD-2); o aditivo não grava mais o e-mail (Q6, CD-5).
from . import test_portal_contato
from . import test_aceite_contato
from . import test_aditivo_email
# Exceções do administrador (09/11/2026): desfazer a saída por engano, reincluir sem quarentena.
from . import test_vinculo_excecoes
# Pacote 0811n, grupo C (11/11/2026): DB-6, Q9, PRD-4, PRD-8.
from . import test_lote_c_1111
# Pacote 0811p, grupo A3 (12/11/2026): CLI-1, CLI-5, CLI-2, CLI-4, CLI-8, Q9.
from . import test_lote_a3_1211
# Pacote 0811r, grupo B1 (12/11/2026): UX-8 (catraca dos campos à mostra nas Definições) e UX-1.
from . import test_orcamento_definicoes
from . import test_pendencias_clinica
# Pacote B, grupo B3 (12/11/2026): ARQ-1 — hoje/fuso da unidade delegam ao gz_base.
from . import test_lote_b3_1211
# Onda 1, tarefa A (24/11/2026): "um titular por UC" no modelo e no banco (D11), S5 e remessa.
from . import test_o1a_uc_titular
# O1-C (2011): remessa x contrato atual (C3/BUG-02) e a janela do S7.
from . import test_o1c_remessa
# Tarefa E da onda 1 (P3 / C12 / BUG-06): nenhum vínculo liga para quem tem falecimento.
from . import test_o1e_falecimento
from . import test_o2b_transferencia
# Onda 1 do ciclo do contrato, tarefa B (24/11/2026): D6 (religar titular é proibido) e C2 (o aceite
# anterior não se apaga).
from . import test_o1b_readesao
# Obra 2011, onda 1, tarefa D (24/11/2026): C4 (SEG-2/SEG-3, D7: isenção de multa só o gestor) e
# ODO-4 (trava da família no cancelamento).
from . import test_o1d_multa_gestor
from . import test_o2a_cancelar_familia
# O2C (onda 2, 24/11/2026): "um titular só" (D10), "Mudar de titular" (P2/S8) e o dependente que vira
# titular (D4 a/b/c).
from . import test_o2c_titular
# Obra 2011, onda 2, tarefa O2E: o portal do associado PEDE a saída do dependente (C9) e o aviso
# legal não promete cancelar "aqui no portal" (J2).
from . import test_o2e_portal_pedido
# Obra 2011, onda 2, tarefa O2F (24/11/2026): popups S1/S4/S9 e a tarefa do falecimento (D9).
from . import test_o2f_popups
# Quarentena zero (dono, 24/11/2026 19:09): padrão 0 e migração que zera os planos.
from . import test_quarentena_zero
# Integração da onda 2 (24/11/2026): o dependente falecido sai sem gastar troca.
from . import test_o2_integracao
# Onda 2 do ciclo do contrato, O2D (24/11/2026): C8 (rótulo "Readesão"), D5 (multa de contrato
# anterior em aberto: o gestor resolve) e C13 (a prévia confere a quarentena).
from . import test_o2d_readesao
# O5A (onda 5, D6/C15): "Desfazer cancelamento" do administrador.
from . import test_o5a_desfazer_cancelamento
# Onda 3 do ciclo do contrato, T1-A (25/11/2026): a regra pura da alteração (classificar) e a
# prévia/aplicação no núcleo (porte dos testes do 20, textos do 19).
from . import test_o3_regra_pura
from . import test_o3_alteracao_nucleo
# Obra 2011, onda 3, O3B (25/11/2026): o evento guarda o antes/depois (`gz_mudancas`) e ganha o tipo
# "correcao" (C10, base da trava cumulativa de identidade do Tempo 3).
from . import test_o3b_evento_mudancas
# O5B (onda 5, 2011): troca para outra cooperativa/convênio com continuidade (D1, 6b).
from . import test_o5b_troca_convenio
# Obra 2011, onda 3, Tempo 3 — 3b/3c (O3T3B, 25/11/2026): a trava cumulativa de identidade (C10), o
# registro da ficha e o parâmetro que exige o termo.
from . import test_o3t3b_identidade
# Obra 2011, onda 3, Tempo 3 — 3a (O3T3A, 25/11/2026): D2 ligado — o dado livre (endereço, sexo,
# grafia do nome, contato do dependente) muda sem termo, com o registro do antes e depois.
from . import test_o3t3a_d2
# Obra 2811 "simplificar sem perder", frente A: caixa do gestor, regra única de quem recebe, aceite
# por código congelado, "Reincluir sem quarentena" só com quarentena.
from . import test_s_a_obra2811
from . import test_s_d1_obra2811          # obra 2811, frente D1 (segunda leva)
# Obra 2811, frente E: o relógio, o modo do WhatsApp e o profissional da base dos testes.
from . import test_s_e_base_testes
# Obra 0512, frente NÚCLEO (05/12/2026): titular só adulto (Q47), a idade máxima do dependente sai,
# a saída do dependente adulto a pedido próprio (Q49), a prévia do "Incluir de novo" aponta o
# "Desfazer a saída" (Q50) e a guarda da regra do dependente.
from . import test_obra0512_nucleo
from . import test_0512_correcao1
# Correção 2 da obra 0512 (reauditoria 0512a, Q63–Q65): trava da família (fase 1), desfazer com
# uma regra só, "Resolvida" da remessa, prévia do falecimento.
from . import test_0512_correcao2
# Obra ARQ, F2 (15/12/2026): a fábrica única dos dados de teste da família (`fabrica.py`).
from . import test_f2_fabrica
# Obra ARQ, F3 (15/12/2026): o motor de família (contrato, autorização, chave, trava, Q62).
from . import test_f3_motor
from . import test_f3_sabatina
from . import test_f3_canal
from . import test_f3_c2_revisao
# Obra ARQ F3, etapa 3b (C3): a reauditoria (BUG-7, REAUD-2..6) e as decisões do dono de 15/12
from . import test_f3_c3_reaud
# Obra ARQ F3, etapa 3c: decisões 6 (multa do dia do pedido) e 8 (NFS-e no desfazer) do dono
from . import test_f3_c3c
# Obra ARQ, limpeza 1 (15/12/2026): o aviso dos métodos públicos marcados para remoção.
from . import test_limpeza_log_0612

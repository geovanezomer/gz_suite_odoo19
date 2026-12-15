from . import test_adesao
from . import test_cadastro_titular
from . import test_aviso_assinatura
from . import test_edicao
# Fundação a0 (15/10/2026): os arquivos das tarefas do upgrade do autoatendimento.
from . import test_mensagens
from . import test_conferencia
from . import test_jornada
from . import test_tela_final
from . import test_rotinas
# Onda a4 (AC5, 16/10/2026): a secretária fora das telas do pedido — vínculos, contatos e modelos
# clínicos da outra unidade; o portal sem os vínculos.
from . import test_isolamento
# INTA4 (onda a4, 16/10/2026): integração — convite só da equipe da unidade, prazo no fuso da
# unidade, bilhete vencido; e a varredura do que a secretária ainda lê (Whats MKT fechado).
from . import test_integracao_a4
from . import test_varredura_conferencia
# PAR1 (entrega 1710a, 17/10/2026): aba "Contratos parados" na página dos termos da unidade.
from . import test_pagina_parados
# PAR2 (entrega 1710b, 17/10/2026): link de várias unidades na aba dos parados; achados P2/P3.
from . import test_parados_multiunidade
# Onda c1 (auditoria funcional 17/10/2026): identidade/duplicidade, conferência, mensagens/WhatsApp.
from . import test_c1_identidade
from . import test_c1_conferencia
from . import test_c1_mensagens
# INTC1 (onda c1, 17/10/2026): integração — a tela da confirmação do titular, uma fonte para
# "número sem WhatsApp"/fixo no Whats MKT, o encerramento automático com texto neutro.
from . import test_integracao_c1
# FC5 (entrega 1710c, 17/10/2026): reauditoria funcional da c1 (N1–N10) e auditoria de segurança da c1
# (C1-1 a C1-4): o pré-cadastro assinado de verdade, a troca de celular da inclusão, o convite.
from . import test_c2_reauditoria
# FD1 (entrega 1710d, 17/10/2026): os parados como extensão do CRM (leads antes da assinatura, estágio,
# faixa do gargalo, CRM em dia) e as notas do CRM pela página dos termos.
from . import test_d1_parados_crm
# FD2 (entrega 1710d, 17/10/2026): as correções das auditorias da `d1` (segurança D1-1…D1-5 com os
# ataques do auditor; funcional D1-M1…M3, D1-B1…B6, B9).
from . import test_d2_auditorias
# FD2c (entrega 1710d, 17/10/2026): as reauditorias da `d3` — a máscara conciliada (tabela "fica" ×
# "some"), D3-2, D3-3, D3-B2, D3-B3.
from . import test_d2c_mascara
# FE2 (entrega 1910a, 19/10/2026): termo que não pôde ser gerado avisa a equipe (E1-M1).
from . import test_e2_termo_nao_gerado
# FE3 (entrega 1910a, 19/10/2026): "Termo não gerado" só pelo envio (E2-4) e o termo que não saiu (Ce2-M2).
from . import test_e3_termo_nao_gerado
# FE3c (entrega 1910a, 19/10/2026): atividades do autoatendimento pelo OdooBot (Ce3.5).
from . import test_e3c_atividades
# FF1 (entrega 1910b, 19/10/2026): nome da mãe e nome do pai do dependente, obrigatórios na página
# (servidor), do pedido ao cadastro e ao Anexo I; conferência; fora do histórico, CRM e WhatsApp.
from . import test_f1_filiacao
# FG1 (entrega 1910b, 19/10/2026): WhatsApp e Notas na aba "Contratos assinados" da página dos termos
# (número do pedido ou do cadastro, texto da unidade, painel do termo, anotação, segurança).
from . import test_g1_assinados
# FF2 (entrega 1910b, 19/10/2026): correções da auditoria da filiação — a recusa do balcão cita o
# pedido aberto ("Conferir na recepção"), a aprovação do pedido de antes, e a ficha nova sem o grupo
# do site (OBS-1).
from . import test_f2_filiacao_vinculo
# FF3 (entrega 1910b, 19/10/2026): surrogate (Cs) recusado sem erro 500 e `dependentes` que não é
# lista pela rota pública; uso privado (Co) e NFC na limpeza dos nomes.
from . import test_ff3_rota_texto
# FF3C (entrega 1910b, 19/10/2026): a aprovação pela secretária com marcas de fluxo forjadas no contexto
# faz o de sempre (a marca do servidor é a sentinela do `gz_clinica`).
from . import test_ff3c_aprovacao_marcas
# FH1 (20/10/2026, pacote 2010a): as marcas menores do autoatendimento (`gz_titular_confirmado`,
# `gz_sem_crm`, `gz_alterada`, `gz_termo_sem_aviso`) são a sentinela do servidor.
from . import test_fh1_marcas_adesao
# FJ2 (20/10/2026, pacote 2010c): PDF na conta e no documento, tipo do documento com o verso do RG,
# foto sem EXIF, HEIC com a frase; e os testes Hoot da captura de foto do gz_clinica.
from . import test_fj2_documentos
from . import test_fj2_captura_hoot
# FK3 (20/10/2026, pacote 2010c): os botões "Capturar" do pedido pelo balcão e o método do servidor
# que grava a foto capturada (unidade, papel, pedido, campo e arquivo conferidos antes do `sudo`).
from . import test_fk3_captura_balcao
# FL1 (20/10/2026, pacote 2010c): o nome da mãe e do pai opcional, com a chave por unidade "Nome dos
# pais obrigatório" (desligada: site, balcão e termo sem os nomes; ligada: como a 1910b).
from . import test_fl1_filiacao_opcional
# FK2 (20/10/2026, pacote 2010c): a câmera guiada no site (autoatendimento e página de documentos)
# e as gravações parciais uma por vez (J3-B2).
from . import test_fk2_camera_site
# FM2 (21/10/2026, pacote 2110a): o funil curto — um código só, assinar antes das fotos.
from . import test_m2_funil_curto
# FN1 (21/10/2026, pacote 2110b): os ajustes do dono no funil curto (e-mail e CPF do dependente
# obrigatórios, o alerta dos documentos, sem "Prefiro fazer com ajuda" depois de assinado).
from . import test_n1_ajustes_funil
# FN3 (21/10/2026, pacote 2110b): a fila do processo reconfere o pedido na hora de enviar.
from . import test_n3_fila_reconfere
# FN4 (21/10/2026, pacote 2110b): os textos depois de assinar ("Levo na recepção", "Enviar depois",
# o alerta nas mensagens de documentos, "Convênio Convênio" no servidor, a situação do pedido).
from . import test_n4_textos_depois_de_assinar
# FN5 (21/10/2026, pacote 2110b): a assinatura nunca falha por causa da fila (e os padrões não
# preenchem os campos do servidor, N4-I1). A concorrência de verdade fica fora da rodada padrão.
from . import test_n5_fila_sem_disputa
# FN7 (21/10/2026, pacote 2110b): as fotos e a escolha da T6 (e as outras rotas que mexem na sessão)
# não perdem a sessão quando o Odoo repete a requisição. A concorrência de verdade fica fora da rodada
# padrão.
from . import test_n7_sessao_no_retry
# FP1 (P1 da Gestão de Contratos, 22/10/2026): CPF do dependente por idade, os ganchos H1–H8 da
# FR0 e a varredura de RPC do módulo.
from . import test_p1_cpf_idade
from . import test_p1_ganchos_area
from . import test_p1_n11_ce3m1
from . import test_rpc_privado
# FR3 (22/10/2026): os ganchos do R3 da Gestão de Contratos (situação do termo, encerramento
# automático, "Confira o que mudou" na tela de assinar).
from . import test_p3_ganchos_r3
# FR4 (22/10/2026): o termo novo do pedido "Só titular" (auditoria funcional do r3, S.3-1).
from . import test_fr4_so_titular
# FW1 (22/10/2026): a fila do autoatendimento no modo restrito do WhatsApp.
from . import test_fw1_restrito
# FW2 (22/10/2026): CPF → celular e e-mail → código pelos dois canais, com disjuntor e tetos.
from . import test_fw2_codigo_canais
# FW2b (22/10/2026), FW2-M1: CPF com cadastro → o código só aos canais do cadastro.
from . import test_fw2b_m1_canais_do_cadastro
# FR9 (24/10/2026): o pedido com o termo assinado em papel (offline).
from . import test_fr9_papel
from . import test_2611a
from . import test_2611b
from . import test_2611c_crm_site
from . import test_2611e_documento_admin
from . import test_2611f_resposta_html
# Obra 0811 (lote N2b): a troca de contato no autoatendimento — credenciais do pedido, número
# errado, falecimento, a aprovação e a "Troca de celular confirmada" pelo método único, Q3, O7.
from . import test_contato_adesao
# Obra 0811 (lote R-FAM): registro para o gestor, termos da família, Fez 18 sem CPF.
from . import test_0811_rfam
# Lote V4-ADESAO (conselho V3): CRM de titular (ENG-05) e a prévia do O7 pela regra única (ENG-04).
from . import test_v4_adesao
# Pacote 0811n, grupo C (11/11/2026): Q9, PRD-4, UIX-03/04/05.
from . import test_lote_c_1111
from . import test_2611u_preco_pagina
from . import test_2011_crm_origem_papel
# Onda 1, tarefa A (24/11/2026): o Aprovar do pré-cadastro passa pela regra "um titular por UC".
from . import test_o1a_aprovar_uc
# Onda 1 do ciclo do contrato, tarefa B (24/11/2026): D6 — a readesão pelo pedido (linha nova) e a
# família que recomeça continuam.
from . import test_o1b_readesao_site
# Obra 2011, onda 2, O2A (24/11/2026): cancelar o titular encerra o pedido aberto da família (C7).
from . import test_o2a_pedido_cancelado
# Onda 2 do ciclo do contrato, O2D (24/11/2026): a readesão pelo pedido (rótulo, multa em aberto a
# conferir pelo gestor) e a quarentena antes de ligar o cadastro existente (C13).
from . import test_o2d_readesao_site
# Obra 2011, onda 3, 3c (O3T3B, 25/11/2026): com a ficha exigindo o termo, a aprovação passa.
from . import test_o3t3b_aprovacao
# Obra 2811, frente C: GES/ na caixa do gestor, uma regra de quem recebe, vencido no resumo.
from . import test_2811_s_c
# Obra 2811, frente D2: preço real na prévia, Definições enxutas, uma lista só de pedidos do site.
from . import test_2811_s_d2
# Obra 0512, frente ADESÃO: "Saída por engano" (1 dia útil) e "Concluir transferência" no GES/.
from . import test_0512_adesao
from . import test_0512_correcao1
# Correção 2 da obra 0512: o pedido aprovado aponta o "Tirar do contrato" (RA-6).
from . import test_0512_correcao2
# Obra ARQ, F2 (15/12/2026): a fábrica única dos dados de teste da família (`fabrica.py`).
from . import test_f2_fabrica

# -*- coding: utf-8 -*-
from . import test_r1_porta
from . import test_r1_rpc_portal
from . import test_r1_sessao
from . import test_r1_cinco_unidades
from . import test_r1_funcional
from . import test_r1_tours
from . import test_r2_acoes
from . import test_r2_concorrencia
from . import test_r2_contrato_dependentes
from . import test_r2_relatorio
from . import test_r2_tours
from . import test_r2_auditoria
from . import test_r3_corrigir
from . import test_r3_devolver_editar
from . import test_r3_achados_r2
from . import test_r3_concorrencia
from . import test_r3_seguranca
from . import test_r3_tours
from . import test_r4_editar
from . import test_r4_desistencia
from . import test_r4_relatorio_semanal
from . import test_r4_transicao
from . import test_r4_seguranca
from . import test_r4_concorrencia
from . import test_r4_tours
from . import test_r4_achados_r3
from . import test_r4b_exclusao_cooperativa
from . import test_r4c_lembrete_cooperativa
from . import test_r4e_achados_r4
from . import test_r4f_uc_aprovar_e_teto
from . import test_r4b_regras_do_dono
# FW1 (22/10/2026): a área da recepção no modo restrito do WhatsApp.
from . import test_fw1_restrito
# FW2 (22/10/2026): o selo do celular não confirmado e o aviso do último código.
from . import test_fw2_codigo
# FR5 (23/10/2026): o relatório de inclusão só com dependentes, sem tipo e convênio; Concluídos.
from . import test_fr5_relatorio
# FR6 (24/10/2026): botões laranja, pacote para o convênio, CPF na conferência, arrastar a foto e o
# código nos dois canais no Contrato de Dependentes.
from . import test_fr6
# FR9 (24/10/2026): a assinatura em papel (offline) no Contrato de Dependentes.
from . import test_fr9_papel
# FR8 (24/10/2026): aprovar e abrir o próximo, Meu dia, Ligar, atrasados e a aba Auditoria.
from . import test_fr8
from . import test_fr8_tours
# FR11 (24/10/2026): Editar contrato no padrão, roteiros globais em HTML, Auditoria por período.
from . import test_fr11
from . import test_fr11_tours
# FR12 (24/10/2026): roteiro em HTML de verdade, botões de ligação com estilo, upload das fotos.
from . import test_fr12
from . import test_fr12_tours
# FR13 (24/10/2026): Meu dia em texto amigável e a pergunta de segunda-feira; o prazo de 1 a 720 h.
from . import test_fr13
from . import test_fr13_tours
# FR14 (26/10/2026): exclusão ou cancelamento pela recepção (termo em papel)
from . import test_fr14_saida
# FR15 (26/10/2026): abas pela assinatura, Editar que entende o que foi feito, rascunho
from . import test_fr15
from . import test_2610n
from . import test_2611a
from . import test_2611b
from . import test_2611c
# obra 0811 (R-SEG): itens 1, 7, 8, O8 e CD-14 (UC da conferência, rotação suave da sessão, e-mail
# do Editar e a migração, aprovação por outra pessoa, UC antiga sem números, prazo da desistência)
from . import test_0811_rseg
# obra 0811 (T0): os ganchos que a troca do visual não pode quebrar (CSP, ?v=, estáticos, templates
# sem registro, checklist sem marca, busca sem vazar) e os ajudantes de formulário por lxml.
from . import test_0811_ganchos
# obra 0811 (L1a): a guarda estática dos CSS e dos templates (cor, fontes, tema, contraste, CSP) —
# V4 (conselho V3, ENG-07): saiu da suíte do Odoo; é o script `/home/claude/obra_0811/qa/estatico_area.py`.
# obra 0811 · REL: os três relatórios e "baixar ≠ enviar" (item 2), a Auditoria O5 e o CEP no servidor
from . import test_0811_relatorios
from . import test_0811_auditoria
from . import test_0811_cep
from . import test_0811_relatorios_saida
from . import test_v_relatorios
# obra 0811 (R-SEG parte 2): Atualizar contato na área, O7 (b) no Corrigir, número errado, Q3, o canal
# da recusa do e-mail, a conta do portal da recepcionista (SEG-1) e a equipe (SEG-3)
from . import test_0811_contato
# obra 0811 · L1b: a casca (menu, topo, barra do celular, tema por cookie, rascunho com a unidade)
from . import test_v_casca
from . import test_v_casca_tours
# obra 0811 · L2: o Meu dia e as filas no visual novo (servidor e navegador)
from . import test_v_filas
from . import test_v_filas_tours
# obra 0811 · L3: a ficha (conferência e andamento), o Algo não confere… e os atos no visual novo
from . import test_v_ficha
from . import test_v_ficha_tours
# obra 0811 · L4: as telas de contrato (servidor e navegador)
from . import test_v_contratos
from . import test_v_contratos_tours
# obra 0811 · R-FAM: a ficha da família
from . import test_0811_familia
from . import test_v3_fidelidade
# V4-AREA2 (0811c): telas do conselho V3
from . import test_v4_area2
# V4-AREA1 (conselho V3): desfazer saída × lembrete da cooperativa, a pergunta única "Já enviou?",
# a "Saída" do dependente para o gestor e as saídas no resumo semanal
from . import test_v4_area1
# Pacote 0811n, grupo C (11/11/2026): PRD-6 (sessão de 120 min) e PRD-4 (menu).
from . import test_lote_c_1111
from . import test_bug_continuar_contrato
# Pacote 0811p, grupo A3 (12/11/2026): a janela dos 7 dias pelo termo (CLI-5) e a troca de titular no
# relatório de inclusão (Q8).
from . import test_lote_a3_1211
# 12/11 11:40 (dono): "Começar do zero" limpa de verdade.
from . import test_bug_comecar_do_zero
from . import test_1911_arquivo_antigo
from . import test_2011_origem_recepcao
# Tarefa E da onda 1 (C12 / BUG-06): Editar contrato e Aprovar com falecimento.
from . import test_o1e_falecimento
from . import test_o2b_transferir_balcao
# Obra 2011, onda 1, tarefa D (24/11/2026): SEG-2 — a isenção pela data declarada para trás vai ao
# gestor (V4); o balcão chama o cancelamento com a marca do servidor (C4).
from . import test_o1d_isencao_balcao
# Obra 2011, onda 2, O2A (24/11/2026): o cancelamento grava a escolha das consultas marcadas (D3) e
# encerra o termo de saída ainda por assinar (C7).
from . import test_o2a_saida_cancelamento
# Obra 2011, onda 2, tarefa O2E: o pedido do portal vira o termo de exclusão da saída (C9) e a
# assinatura no celular por unidade, desligada por padrão (D8).
from . import test_o2e_portal_exclusao
# Onda 2 do ciclo do contrato, O2D (24/11/2026): a multa "a conferir pelo gestor" do balcão conta na
# readesão (D5); a prévia do "Editar contrato" confere a quarentena (C13).
from . import test_o2d_readesao_balcao
# Onda 3, T1 (O3C, 25/11/2026): a fotografia do "Editar contrato" — o `_gz_previa` de hoje, o caminho
# pelo núcleo (`_gz_previa_via_nucleo`) e o JSON conferido à mão, iguais.
from . import test_o3_fotografia
# Onda 5 (integração): a família que trocou de cooperativa no relatório de inclusão.
from . import test_o5_relatorio_troca
# Onda 3, T2 (25/11/2026): a regra do Editar num lugar só (o núcleo); o balcão só lê e formata.
from . import test_o3_um_lugar_so
# Onda 4, O4A (25/11/2026): a porta única na ficha da família, o glossário e os cliques.
from . import test_o4a_porta
from . import test_o4b_fluxos
# Obra 2011, onda 3, Tempo 3 — 3a (O3T3A, 25/11/2026): o Editar contrato com o D2 ligado (dado
# livre sem termo, com registro; só dado livre = sem pedido; o misto separa o aditivo).
from . import test_o3t3a_d2
# OP (25/11): as portas do balcão padronizadas
from . import test_op_portas
# Obra 2811 (frente B): tarefas do gestor no tipo da caixa, um bloco do papel, busca direto à ficha
from . import test_2811_s_b
# Obra 2811 (segunda leva, frente D3): Definições do balcão, chaves dormentes, glossário e lista vazia
from . import test_2811_s_d3
# Obra 0512 (balcão, parte 1): Concluídos com a saída desfeita (B2) e os nomes no relatório de
# cancelamento, sem a idade máxima (B3); a B1 ("Mudar de titular" com a recepção) em test_o4a_porta
from . import test_0512_balcao
# Obra 0512 (integração + balcão, parte 2): "Sair do convênio (assinado por ele)" (Q49), a regra de
# adulto do núcleo nas telas (Q47) e o prazo de cada motivo na janela do gestor (Q50)
from . import test_0512_integ
from . import test_0512_correcao1
# Correção 2 da obra 0512 (reauditoria 0512a, Q63–Q65): a recusa única nas telas (RA-1), o CPF de quem
# assina a própria saída (Q65) e a chave própria do "Desfazer a saída" na prévia (RA-10).
from . import test_0512_correcao2
from . import test_f3_e5_balcao
# Obra ARQ F3, etapa 3b (C3): o FR14 com a prévia do motor (REAUD-1), Q-C na tela, REAUD-2
from . import test_f3_c3_balcao

# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.85.19.0 — 2026-12-15 (obra ARQ, F3 etapa 3c: decisões 6, 7 e 8 do dono)

MINOR (sem migração: os campos novos da janela são de assistente).

- Decisão 6 do dono (15/12): o termo de saída ("Tirar do contrato") assinado dias depois cobra a
  multa do DIA DO PEDIDO (a geração do termo), o valor que o termo imprimiu. Um dono só:
  `gz.clinica.familia._gz_multa_da_saida` lê o dia do pedido (`dados["pedido_em"]`, só do termo;
  o canal não o escolhe) por `_gz_dia_do_pedido_da_saida` (o dia da UNIDADE); o efeito grava com a
  marca do servidor `MARCA_DIA_DO_PEDIDO` + `gz_multa_dia`, lida por `_gz_multas_proprias_da_saida`
  (o `gz_multa_dia` do cliente não vale).
- Decisão 7: "Isentar a multa (gestor)" com motivo obrigatório na janela "Tirar do contrato" do
  backend (`gz.clinica.vinculo.confirmar.wizard`: `isentar_multa`, `isentar_motivo`); a janela
  repassa `isentar` ao `excluir` do motor, que confere quem pode (`_gz_pode_isentar_multa`) e o
  motivo (recusa `isencao_sem_motivo`). A opção só aparece para quem o motor deixa isentar.
- Decisão 8: desfazer a saída com a fatura da multa emitida e com NFS-e — o estorno contábil segue
  (REAUD-3) e o módulo de notas, se instalado, abre a tarefa do financeiro para cancelar a nota
  (`account.move._gz_pedir_cancelamento_nfse`, checagem opcional, sem dependência). Nada é
  cancelado automaticamente.
- Testes: `test_f3_c3c.py` (etiqueta `gz_f3_c3c`).
- Os campos novos da janela têm ajuda (o "?"; catraca `TestPadraoAuditoria2209`).

## 19.0.85.18.1 — 2026-12-15 (obra ARQ, integração arq_integ1: F3 + limpeza 1)

PATCH. Sem migração. Integra o ramo `arq_limpeza1` (cece261) sobre a F3 (`arq_f3_motor`, d3457f8).
O trabalho da limpeza foi numerado 19.0.85.13.1 no ramo dela, número que a F2 também usou e que nunca
foi publicado; aqui ele entra uma vez só, nesta versão, acima de 19.0.85.18.0 (F3) e de 19.0.85.13.1 (limpeza 1).

- Limpeza: remove a função `atos_sem_termo` (alteracao_regra.py) sem chamador (conferido no código da suíte, no fonte do Odoo, nos terceiros e nos despachos por nome; e no banco de produção em 06/12).
- Só log: `res.partner.action_agendar_consulta_paciente`, `gz.clinica.consulta.action_gz_ver_remarcacoes` passa a registrar `warning` ("método marcado para remoção chamado") a cada chamada, para a janela de 30 dias; nada mais muda. Teste `test_limpeza_log_0612`.
- Nenhuma regra da F3 muda: as funções removidas não têm chamador também no código da F3
  (conferido por nome, palavra inteira, depois do merge).

## 19.0.85.18.0 — 2026-12-15 (obra ARQ, F3 etapa 3b, C3: a reauditoria)

MINOR (sem migração).

- REAUD-1: a multa de quem sai pelo "Tirar do contrato" tem um dono só,
  `gz.clinica.familia._gz_multa_da_saida` (a prévia do motor, o termo e o efeito); a prévia diz
  também a isenção do gestor ("Sem multa: isenção do gestor").
- REAUD-2: a troca no mesmo pedido é por pessoa — cada entrada isenta UMA saída, a de maior multa
  (`_gz_pares_da_troca`, o dono da prévia da alteração, da prévia do motor, da marca do termo e
  da herança); a entrada que não acontece cobra a multa de quem saiu em par
  (`_gz_cobrar_multa_da_troca_desfeita`, no dia da saída). Dados do motor: `troca_ids` (era
  `troca_no_termo`).
- REAUD-3: desfazer a saída com a fatura da multa EMITIDA e sem pagamento estorna pela nota de
  crédito do Odoo (`_reverse_moves(cancel=True)`); com pagamento (total ou parcial), o desfazer é
  recusado. Não grava mais "perdoada" com a fatura cobrando.
- REAUD-4: o `novo_id` (mudar de titular, transferir) passa pelo escopo do ator antes de qualquer
  leitura (`_motor_autorizar`, recusa `nao_encontrado`).
- REAUD-5: "quem isenta" tem um dono (`_gz_pode_isentar_multa`; `_gz_pode_isentar` chama) e "multa
  resolvida depois" também (`_gz_resolucoes_de_multa` + `_gz_resolvida_depois`).
- BUG-7: a prévia (excluir, alterar) recusa a saída com multa num plano sem o produto da taxa
  (recusa nova `multa_sem_produto`; o dono do produto: `_gz_produto_da_taxa`).

## 19.0.85.17.0 — 2026-12-15 (obra ARQ, F3 etapa 3, C2: os achados da revisão independente)

MINOR (sem migração).

- BUG-1: a chave do termo é feita pelo motor, do próprio termo; a do canal só no formato da prévia
  (`uuid4().hex`) e nunca com o prefixo `termo:`; a chave de outro ato (outra ação ou vínculo) é
  recusada (`chave_invalida`), nunca devolve o resultado dele (`gz.clinica.ato._gz_ler`).
- BUG-2: a saída por engano com multa própria se desfaz (a multa da mesma saída não é "fato novo";
  a fatura em rascunho é cancelada, a emitida ganha `multa_resolvida`) e deixa de travar a inclusão.
- BUG-3: uma regra só da multa própria na saída, `_gz_multa_propria_na_saida` (prévia do motor,
  prévia da alteração e efeito), com as exceções.
- BUG-5: o termo autoriza só a ação dele. BUG-6: a trava S2g segue a linhagem da família.
- ENG-3: a prévia do motor do "Mudar de titular" diz a mensalidade da família que recebe.
- Q-B (dono): a recusa da multa de dependente em aberto diz de quem é a multa (vale também para
  receber alguém de outra família). Q-C (dono): `excluir` com `isentar` (só o gestor, com motivo,
  registrado no histórico). Q-A (dono): a S9 vai à produção só neste pacote (C + desfazer).

## 19.0.85.16.0 — 2026-12-15 (obra ARQ, F3 etapa 3: E5, o balcão pelo motor)

MINOR (acréscimo; sem migração).

- Motor: ação nova `alterar` (o "Editar contrato": dados, UC, quem sai e quem entra num pedido só),
  com a regra da alteração do núcleo e a versão `_gz_alteracao_versao`; o pedido vem do dono do
  pedido (o balcão), pelo gancho `_gz_motor_gerar_termo`.
- Motor: `excluir` aceita quem sai junto no mesmo termo (`dados["junto"]`); a troca no mesmo termo
  (S2d, `dados["troca_no_termo"]`) não cobra a multa própria (prévia e efeito).
- Motor: recusa `termo_aberto` (o termo de saída da família esperando assinatura) pelo despacho
  `_gz_motor_termo_aberto`; as frases do "Sair do convênio" e do "Virar titular" moram em
  `familia_frases.frases_saida_por_si` (a palavra é "troca").
- Motor: "incluir"/"alterar" devolvem o PEDIDO quando o gerador o cria (`pedido_id`).
- `_gz_encerrar_abertos_da_familia(motivo, vinculos=None)`: com `vinculos`, encerra só o que toca
  essas pessoas. `gz_mudar_titular` encerra o termo de saída aberto de quem mudou (R2).
- `_gz_herdar_permanencia_da_troca` (S2e): quem entra numa troca no mesmo termo fica com o tempo
  que faltava a quem saiu.
- A versão do motor não inclui o que só o canal coleta (`balcao`) nem `junto`.

## 19.0.85.15.0 — 2026-12-15 (obra ARQ, F3 etapa 2: decisões do dono e a ponte dos termos)

MINOR (acréscimo; sem migração de dados).

- Decisão 2 do dono (15/12): a multa PRÓPRIA de dependente em aberto trava só a INCLUSÃO no
  contrato atual (S2g); a de contrato ENCERRADO não trava a readesão — segue a D5 e vai ao gestor
  ("a conferir", com a tarefa). Regra única: `_gz_multas_de_dependente_em_aberto` (atual ×
  anteriores), lida por `_gz_multa_de_dependente_em_aberto` (S2g) e por `gz_multas_em_aberto`
  (D5) (`models/vinculo_multa_aberta.py`).
- E3 no motor (`familia_motor.py`): o termo ASSINADO (`Ator.termo`) faz a saída em `excluir`
  (o caminho de sempre do vínculo, sem segundo termo), `virar_titular` sem termo automático a
  mais, e `incluir` confere que o termo de inclusão ainda vale (o titular sem falecimento,
  BUG-06/C12) — a entrada continua na aprovação. O termo de inclusão vale também com o titular
  aguardando a aprovação (`_motor_linha_vale`).
- A inclusão pedida ao motor sem o pedido de inclusão recusa com `incluir_pelo_pedido` (não mais
  "o módulo dos termos não está instalado").
- Testes: `test_f3_sabatina.TestF3DecisoesDono` (decisões 1, 2 e 4).

## 19.0.85.14.0 — 2026-12-15 (obra ARQ, F3: o motor de família, E1–E2 + sabatina)

MINOR (acréscimo; sem migração de dados: colunas e tabela novas nascem vazias).

- Motor de família `gz.clinica.familia` (`models/familia_motor.py`): `acoes`/`previa`/`efetivar`
  com o `Ator` (`familia_ator.py`), o contrato de prévia/resultado (todos os campos, sempre), a
  autorização nas três portas antes do `sudo` ("não existe" = "não é seu"), a trava da família com
  espera de 5 s (D1, `familia_ocupada`), a versão e a chave contra o clique duplo (D4,
  `gz.clinica.ato`, só para resultado ok; rotina de expurgo de 90 dias). As ações DELEGAM às regras
  de hoje (excluir, sair pelo próprio, virar titular, mudar de titular, incluir, cancelar,
  transferir, desfazer a saída, desfazer o cancelamento, carregar pelo sistema).
- Q62: o dependente falecido (confirmado pelo gestor) sai pela recepção, sem termo e sem gastar
  troca (`excluir` com `falecimento`).
- Frases e recusas num arquivo só (`familia_frases.py`: `RECUSAS`); `TEXTO_MUDOU_CONTRATO`,
  `TEXTO_EXCLUSAO_GESTOR`, a recusa neutra e as do "só adulto" moram lá.
- Histórico: o evento guarda o `canal` de onde veio a ação.
- R1/D8: o "hoje" do contrato é o da UNIDADE (`_gz_hoje_do_vinculo`): saíram os 8
  `context_today` do `vinculo_contrato.py` e o do assistente de cancelamento; `gz_calcular_multa`
  usa a data da unidade.
- R3: uma fórmula de troca (`regra_troca`) na gravação e na prévia. S1: troca acima do limite NÃO
  é recusada — entra a mais, com a taxa de inclusão. A palavra é "troca" (saiu "substituição").
- Multa por pessoa (sabatina 06/12): S2/S4/S7 (`_gz_multa_propria`, `gz_permanencia_desde`), S6
  (`gz_multa_por_pessoa`, a soma), S9 (só com a cláusula do termo: `_gz_tem_clausula_multa_dependente`,
  despacho), S2c/S10 (a pedido próprio e mudar de titular sem multa; mudar de titular herda as
  datas), S5 (quem volta começa do zero), S8 (isenção, falecimento, janela do reajuste), S2g (multa
  de dependente em aberto trava a inclusão), S3 (as consultas de quem sai ficam particulares).
- Backend: as janelas "Tirar do contrato", "Cancelar por falecimento" e "Mudar de titular" chamam
  o motor (mixin `gz.clinica.familia.janela`: versão e chave da janela).
- Testes: `test_f3_motor.py`, `test_f3_sabatina.py`; a fábrica grava o vínculo pelo motor
  (`Ator.sistema("teste")`). Testes antigos ajustados à decisão S1 e à palavra "troca".

## 19.0.85.13.1 — 2026-12-15 (obra ARQ, F2: a fábrica única dos dados de teste)

PATCH (só testes; sem migração).

- `tests/fabrica.py` (módulo auxiliar): a fábrica da família — `pessoa` (adulta por padrão,
  `IDADE_ADULTA`; a idade mínima é a `IDADE_ADULTO` da produção, importada), `convenio`, `plano`
  (vigência 2020 e só as regras pedidas), `titular`, `dependente`, `familia(n_dependentes=…,
  titular_idade=…, plano={…}, empresa=…)`, `incluir` (a primitiva da inclusão, como o servidor),
  `cpf`/`cpf_digitos`/`cpf_do_nome`, `nascimento`/`nascimento_na_borda`/`NASCIMENTO_ADULTO`. Todo
  `create` de vínculo da fábrica passa por `fabrica.vinculo` — o ponto que a E1 do motor troca.
- `GzClinicaTestCase._gz_paciente` chama `fabrica.pessoa`; o relógio da classe mudou para
  `gz_base/tests/relogio.py` (o `comum.py` o importa).
- Saíram 15 cópias do gerador de CPF (`_cpf` em `test_o1a…`, `test_o2c…`, `test_portal_agendar` etc.)
  e os importadores apontam a fábrica. Os cenários `_Familia` (ff3), `_Base0512` (núcleo 0512), `_Pais`
  (o2c), as famílias de `test_integracao_onda1` (as 14 datas fixas "1985-01-01") e as correções 1 e 2
  da 0512 montam pela fábrica — mesmas asserções. O teste de borda das 23h30 do núcleo usa o relógio.
- Testes: `test_f2_fabrica.py` (etiqueta `gz_f2_fabrica`).

## 19.0.85.13.0 — 2026-12-05 (obra 0512, correção 2: reauditoria 0512a — Q63, Q64, RA-3, RA-5, RA-7, RA-9)

MINOR. Sem migração (nenhum campo novo; a trava é código).

- Q63 / RA-2 (fase 1 da D2/D3 da obra ARQ, `models/familia_trava.py`): a importação de dado de família é recusada em qualquer modelo — o `load` do vínculo com um campo de `CAMPOS_FAMILIA` e a importação de Contatos (ou de qualquer modelo) com uma coluna que entra no vínculo por lista (`convenio_ids/...`); a carga do módulo passa. A saída de DEPENDENTE (ativo → inativo) gravada sem a marca do servidor de um caminho de saída (`MARCAS_SAIDA_DO_SERVIDOR`: termo, saída pelo próprio, mudar de titular, transferência, cancelamento) fica registrada: log `warning` e `ir.logging` (`gz_clinica.familia.gravacao_fora`, com usuário, canal provável e trecho do código). Ainda não recusa (a recusa vem com o motor).
- RA-3: "a saída pode ser desfeita" tem UMA regra, `_gz_desfazer_conferir` (devolve a saída ou o porquê); `_gz_saida_desfazivel` (prévia) e `gz_desfazer_saida` (gestor) a leem. `_gz_excecao_conferir` ficou com papel, acesso e motivo; a regra comum das exceções é `_gz_excecao_impedimento` (também no "Reincluir sem quarentena").
- Q64 / RA-4: o "Resolvida" da remessa sobrevive à reimportação da mesma competência (chave cooperativa + competência + pessoa, `_gz_chave_resolucao`): a linha nova nasce resolvida e a tarefa da recepção não volta.
- RA-5: o `write` da linha da remessa conclui as tarefas da recepção quando "Resolvida" liga por QUALQUER caminho (o interruptor do gestor na lista também); `_gz_marcar_resolvida` grava por ele.
- RA-10: a prévia do Editar contrato no núcleo devolve as frases do "Desfazer a saída" numa chave própria (`desfazer_saida`).
- RA-9 / REV-10: a prévia do falecimento do titular com só dependentes menores fala em cancelar ("Cancelar por falecimento"), não em transferir; "precisa de" → "precisa".
- RA-7 / REV-3: os textos da migração 19.0.85.9.0 e do plano dizem a verdade (o Odoo apaga as colunas que saem; o valor fica só no log).
- RA-8: o filtro "Titular sem data de nascimento" é REV-Q57 (recomendação da revisão), não a ARQ-Q57.
- Testes: `test_0512_correcao2.py` (etiqueta `gz_0512_corr2`); `test_obra0512_nucleo` (N5) sai pelo caminho do servidor, não pela gravação direta; `test_ff2_vinculo_filiacao` afirma a recusa da importação (D3).

## 19.0.85.12.0 — 2026-12-05 (obra 0512, correção 1: canais com a mesma regra — dono 05/12 16:55)

MINOR. Sem migração.

- Q57 (D1/CAN-1): "Tirar do contrato" no backend (`gz_tirar_dependente`) PEDE a saída pelo termo de exclusão (`_gz_pedir_saida_por_termo`, ponto de despacho; o módulo da Gestão de Contratos usa o termo do balcão): o dependente só sai quando o titular assina. A prévia diz isso; o assistente abre o termo gerado. Sem o módulo dos termos, recusa (ninguém sai sem termo).
- Q60 (D12/CAN-6): a saída barrada (multa ou permanência do próprio vínculo) tem UMA recusa, com UM texto (`_gz_recusa_saida` / `_gz_exigir_saida_livre`, `TEXTO_EXCLUSAO_GESTOR` neutro: "X não sai agora: … Procure o gestor da unidade."), em toda saída do núcleo: Tirar do contrato (antes só avisava), Editar contrato, saída pelo próprio, virar titular e mudar de titular (também na prévia).
- Q58 (D5/CAN-2): o portal não ativa ninguém na hora — `/my/dependentes/novo` sem o autoatendimento manda à recepção (com ele, o fluxo do site, como já era); aprovar a solicitação de convênio do portal não cria titular ativo: o paciente recebe o caminho da adesão (`_gz_portal_link_adesao`, ponto de despacho). O cartão do portal vira "Incluir dependente" (o fluxo do site).
- Testes: `test_0512_correcao1.py` (Q60 em todo canal); `test_o2f_popups`, `test_s_d1_obra2811`, `test_obra0512_nucleo` (a saída como efeito do termo), `test_o3_alteracao_nucleo` (texto único).
- Testes ajustados ao Q57/Q58 (canais): `test_o2f_popups` (a janela fala do termo), `test_o1a_uc_titular` e `test_portal_autonomia` (a solicitação do portal não cria vínculo).

## 19.0.85.11.0 — 2026-12-05 (obra 0512, correção 1, ajuste 2)

MINOR. Sem migração.

- REV-1: a gravação do "Resolvida" é UMA (`_gz_marcar_resolvida`, privada), chamada pelo botão do backend (que confere papel e regra da unidade) e pelo balcão (que confere a porta da unidade); a lista das divergências abertas de uma unidade é `_gz_divergencias_abertas(unidade)`.

## 19.0.85.10.0 — 2026-12-05 (obra 0512, correção 1 da revisão independente)

MINOR. Sem migração (o campo novo `unidade_ids` da linha da remessa é calculado no `-u`).

- REV-1/Q51: a divergência "cancelado pela cooperativa e ainda ativo" chega à RECEPÇÃO da unidade da família: o menu Recepção › Divergências da remessa (a mesma lista do gestor), com a regra por unidade (`rule_remessa_linha_recepcao_unidade`, campo `unidade_ids` pela regra `_gz_unidades_da_familia`; o gestor continua vendo todas); o botão "Resolvida" (`action_gz_marcar_resolvida`: só esse campo, a ACL da recepção continua de leitura; conclui a tarefa); e UMA tarefa por divergência para a recepção da unidade (`res.company._gz_recepcao_responsaveis`: os usuários internos do papel Recepção da unidade; sem nenhum, a regra do gestor), na ficha do titular. Ninguém é desativado.
- REV-2/Q50: a prévia do "Editar contrato" (`_gz_previa_alteracao`) traz nos `avisos` a frase do "Desfazer a saída" de quem volta e saiu por engano (`_gz_frases_desfazer_saida` → `_gz_frase_desfazer_saida`); com recusa, a frase vem antes dela.
- Q53: "Mudar de titular" garante o termo de inclusão da família nova (`_gz_termo_garantir`, ponto de despacho do módulo dos termos); a prévia promete o termo quando há modelo (`_gz_termo_tem_modelo`).
- Q56: `gz_sair_para_ser_titular` só para adulto (a regra do núcleo) e o titular é avisado; o aviso ao titular é uma função só (`_gz_avisar_titular_da_saida`), usada também por `gz_sair_pelo_proprio`.
- REV-Q57 (recomendação da revisão, não a ARQ-Q57 do dono): o filtro "Titular sem data de nascimento" na busca de Pacientes.
- Testes: `tests/test_0512_correcao1.py` (etiqueta `gz_0512_corr1`); REV-8: `test_obra0512_nucleo.py` usa a data da UNIDADE (`gz_base.hoje`) no "hoje" do teste.
- Testes ajustados à mudança: `test_rpc_privado` (o botão "Resolvida" nas exceções, com o motivo).

## 19.0.85.9.1 — 2026-12-05 (obra 0512, frente INTEGRAÇÃO)

PATCH (só teste; nenhum efeito no sistema). Sem migração.

- `tests/test_lote_b3_1211.py`, `test_carteirinha_que_vale_hoje_nao_vence_as_22h`: a validade de
  partida da carteirinha era uma data fixa (30/10/2026 + 30 dias = 29/11) — depois dela a
  carteirinha já nascia vencida e o teste ficava vermelho. Agora é relativa a hoje; o resto do
  teste (a validade de 30/10 gravada por SQL e o relógio congelado às 22h de Brasília) não muda.

## 19.0.85.9.0 — 2026-12-05 (obra 0512 "família e contrato", frente NÚCLEO; pacote 0512a)

MINOR.
Migrações em `migrations/19.0.85.9.0/` (rodam na subida; faça o backup antes): `pre-telas_orfas.py` (apaga, antes da carga, a tela da chave D4a nas Definições e a do assistente "Desativar convênio" da remessa — a primeira citava um campo que sai e travaria a validação das Definições), `post-idade_e_d4a.py` (remove a rotina "GZ Convênio: idade máxima de dependentes" e a ação dela; loga os planos com idade máxima e as unidades com a D4a ligada — esperado: nenhum). As colunas `idade_max_dependente`, `acao_idade` (plano) e `gz_saida_dependente_pelo_proprio` (unidade) ficam no banco.
Decisões do dono que este pacote aplica: regra do dependente, Q47, Q48 (a idade máxima sai), Q49/Q49a, Q50, Q51 (05/12/2026).

- Q47 — titular só ADULTO: 18 anos na data da UNIDADE, com a data de nascimento (sem ela, recusa; sem exceção de emancipado). Um ponto só, `_gz_exigir_titular_adulto(pessoa, empresa)` (`models/vinculo_titular_adulto.py`), aplicado no `create` do vínculo que nasce titular ativo ou aguardando, no `write` que faz alguém passar a titular ativo ou aguardando (religar, aprovar, trocar a pessoa) e na transferência (o novo titular, conferido antes de gravar; também no preparo da recepção). No falecimento em que nenhum dependente é adulto, a recusa aponta "Cancelar por falecimento (sem multa)". O titular que já existe e não muda fica como está. Válvulas: só as que já existiam (`gz_transferencia`, a sentinela do servidor em `sudo`; a carga dos dados do módulo).
- Regra do dependente / Q48 — a idade máxima do dependente SAI: a rotina diária, `_gz_aplicar_idade`, `_gz_idade_vale_para`, o aviso da entrada (CLI-8, `_gz_aviso_idade_dependente`) e os campos "Idade máxima do dependente"/"Ao atingir a idade" do plano (modelo e tela). Os tipos de evento `aviso_idade`/`saida_idade` ficam (histórico). O gancho `_gz_parentesco` fica (o balcão o sobrescreve e o mostra).
- Q51 — a conferência da remessa da cooperativa só APONTA a divergência: saem o botão "Desativar convênio", o assistente "o que vai acontecer" (`gz.clinica.remessa.desativar.wizard`) e as ações `action_gz_confirmar_desativacao`/`action_gz_desativar_carteirinha`. A recepção resolve com o titular e marca "Resolvida".
- Q49 — `gz_sair_pelo_proprio(motivo=None)` no vínculo do dependente: o dependente ADULTO sai a pedido próprio (recepção ou administrador; sem gestor, sem UC no nome dele, sem multa), com o evento de exclusão que não gasta troca (`gz_sem_troca`) e o titular avisado na ficha (com notificação, sem veto). O termo assinado pela pessoa é de quem chama (o balcão); o automático do titular não nasce. A chave dormente D4a (`res.company.gz_saida_dependente_pelo_proprio`, a tela nas Definições, o ramo de `gz_sair_para_ser_titular` e a entrada em `chaves_dormentes.py`) sai; o guarda das chaves dormentes passa a conferir que ela não volta.
- Q50 — a prévia do "Incluir de novo" aponta PRIMEIRO o "Desfazer a saída" do gestor quando ele é possível (a saída é o último fato do contrato da pessoa: `_gz_saida_desfazivel`), com o porquê: sem taxa, sem gastar troca, sem recomeçar o prazo de uso do desconto. Com recusa (quarentena, limite), a frase vem antes da recusa.
- Testes: `tests/test_obra0512_nucleo.py` (etiqueta `gz_0512_nucleo`) e a seção 2 de `test_o1c_remessa.py`; a guarda da regra do dependente (família cancelada → um ex-dependente vira titular, outro entra como dependente de outro titular). O paciente de teste (`GzClinicaTestCase._gz_paciente`) nasce adulto (40 anos) quando o teste não diz a data. Os testes da idade máxima, da D4a e do "Desativar convênio" saíram ou passaram a provar o contrário.

## 19.0.85.8.0 — 2026-11-28 (obra 2811 "simplificar sem perder"; pacote 0811z10)

MINOR.
Migrações em `migrations/19.0.85.8.0/` (rodam na subida; faça o backup antes): `post-taxas_zero.py` (zera a taxa de adesão e a de inclusão de todos os planos — decisão do dono 28/11; o valor antigo de cada plano vai ao log), `post-tipo_gestor.py` (as tarefas abertas do gestor passam ao tipo "Gestão de contratos"), `post-crons_sem_uso.py` (desliga "expirar pontos" e "expirar vouchers").

- F2.1: as tarefas do gestor do ciclo do contrato (transferência — pedido e aviso da cooperativa —, troca de cooperativa, multa antiga, falecimento a confirmar e não confirmado, família do falecido, aditivo, dependente de mais de um titular, UC com mais de um titular) são do tipo "Gestão de contratos" e caem na caixa "Para o gestor".
- F2.2: uma regra só de quem recebe a tarefa do gestor (`_gz_contato_responsaveis`): os responsáveis ativos e internos; sem nenhum, os gestores ativos e internos da unidade; sem nenhum, o administrador. Nunca usuário inativo ou de portal. Os avisos de legado novos seguem a mesma regra; os que já estavam abertos continuam com o administrador.
- F3.1: aceite por código do vínculo congelado (0 uso): o servidor recusa enviar e confirmar o código; o assistente "Registrar aceite" fica só com o termo impresso e assinado. Campos e histórico ficam.
- F3.2: "Reincluir sem quarentena" só aparece (e só é aceito) quando o plano tem quarentena; sem ela, o assistente oferece "Desfazer a saída", que não cobra taxa nem recomeça prazos.
- Taxas a zero (dono, 28/11): taxa de adesão e de inclusão de dependente com padrão 0 e migração; com 0, as janelas "Tirar do contrato" e "Incluir de novo" dizem "inclusão sem taxa" (antes: "inclusão com sem taxa de inclusão").
- F4.1/F4.4: "Arquivar quem sai do convênio" e, na página Clínica, "Nome dos pais obrigatório" no modo desenvolvedor. Orçamento Clínica/gz_clinica 11 → 9; Contratos 20 → 8; Assinatura 8 → 5.
- F4.2: o aviso mínimo de reajuste e de mudança relevante nos documentos é constante da suíte (30 dias, `constantes_suite.py`); o parâmetro gravado fica e é ignorado (log).
- F4.3: as chaves dormentes do núcleo ("ficha exige termo" e D4a) têm data para decidir, 28/12/2026 (`chaves_dormentes.py`), com teste de guarda.
- F5.3: rotinas "expirar pontos vencidos" e "expirar vouchers vencidos" desligadas (0 registro nas cinco unidades). Não se apagam.
- F5.4/F5.5: "Trocas de contato" passa a "Atualizações de contato"; as listas principais com regra por unidade explicam a lista vazia (marcar as cinco unidades no seletor).
- Testes (frente E): a base `GzClinicaTestCase` usa o relógio da unidade (mixin `RelogioDaUnidade`): das 20h30 às 24h de Brasília o teste começa às 00:01 de amanhã; grava `gz_whatsapp.modo_envio = "normal"`; `_gz_profissional` cria o profissional em vez de buscá-lo no banco.

## 19.0.85.7.0 — 2026-11-25 (ondas 2 a 5 do ciclo do contrato; pacote único com a onda 1)

MINOR.
Migrações em `migrations/19.0.85.7.0/` (rodam na subida; faça o backup antes): `post-quarentena_zero.py` (zera a quarentena de todos os planos — decisão do dono 24/11 19:09; os valores de antes vão ao log), `post-checkin_d3.py` (liga a trava do check-in sem benefício nas cinco unidades — D3), `post-o2b.py`, `post-o2e.py`, `end-o2c_titular.py`.
Decisões do dono que este pacote aplica: D1–D11 (24/11 13:42), quarentena zero e readesão sem bloqueio (24/11 19:09). Decisões do coordenador registradas: filiação do dependente continua assinando; "grafia" = só acentos, caixa e espaços; "ficha exige termo" (3c) desligado no parâmetro `gz_clinica.identidade_exige_termo`.

### Onda 2 · O2A — cancelar o titular fecha tudo o que estava aberto (C7/BUG-04, D3, S2)

- **C7/BUG-04 — cancelar o titular fecha tudo o que estava aberto.** Por qualquer caminho que desliga o
  titular (assistente "Cancelar contrato", termo do balcão, remessa, RPC), dentro da trava da família:
  - quem estava "aguardando aprovação" é SOLTO: deixa de aguardar e fica no histórico. A pessoa fica livre
    para entrar como dependente de outro titular ou virar titular;
  - o que estava aberto da família é encerrado com o motivo "contrato cancelado" pelo gancho novo
    `_gz_encerrar_abertos_da_familia`. Nada se apaga: fica o estado final e a nota.
- **Situação computada `gz_situacao_familia` no vínculo** (ativo / aguardando / sem titular / inativo).
  O texto da situação "sem titular" é: "Sem titular — pode entrar como dependente de outro titular ou
  virar titular". Fica pronta para o balcão (onda 4).
- **D3 — consultas marcadas de quem perde o convênio.** Passam a PARTICULAR (o padrão) ou são
  desmarcadas, conforme a escolha. A escolha fica gravada na consulta (`gz_saida_convenio_escolha`,
  `gz_saida_convenio_vinculo_id`).
- **S2 — prévia do cancelamento.** `gz_previa_cancelamento` monta o texto "Contrato de X encerra · saem
  junto N dependente(s): … · multa R$ X (ou: sem multa porque …) · K consulta(s) marcada(s) · pedidos
  abertos encerrados: M".
- **O assistente "Cancelar contrato" passa a mostrar:**
  - "O que vai acontecer";
  - a lista do que será encerrado;
  - as consultas marcadas, cada uma com a escolha;
  - os botões "Sim, prosseguir" / "Não".
- **Aba Convênio do paciente.** O "Ativo" do titular que já existe fica só leitura na lista. O caminho
  para desligar o titular é o botão "Cancelar contrato" da linha.
- **Modelo transitório novo** `gz.clinica.contrato.cancelar.consulta`, com as linhas de consulta do
  assistente e o acesso para gestor e recepção.

### Onda 2 · O2B — transferência de titularidade inteira (C5, D7, S6)

#### Corrigido / mudado (C5, SEG-4, BUG-05; D7 do dono)
- **Só o gestor transfere.** `gz_transferir_titularidade` exige o gestor da clínica ou o administrador do
  sistema (`_gz_pode_transferir`; `env.su` não conta — o balcão chama em `sudo` com o usuário da
  recepção). Papel e `check_access` nos dois vínculos ANTES do `sudo`. A recepção prepara.
- **Motivo tipificado** (`motivo_tipo`): óbito (com a certidão; o titular sai), separação (com a
  declaração), "outro" só do gestor e com o texto (15+ letras). Sem o anexo exigido, recusa e nada muda.
- **O novo titular assina ANTES**: sem o termo assinado por ele (`termo_novo`), recusa. O termo vira o
  aceite dele ("aceito", presencial, com o documento) na MESMA gravação — antes o aceite voltava a
  "pendente" depois do fato e, sem aceite, a multa não era cobrada (a fuga).
- **A transferência não reabre os 7 dias da desistência**: quem recebe a família por transferência conta
  a janela do início do contrato da família (`_gz_janela_desistencia`, `_gz_recebeu_por_transferencia`).
  O novo que cancela em seguida paga a multa da permanência que herdou.
- **A UC vai junto**: o vínculo do novo titular recebe `uc_id`/`numero_identificacao` do antigo (ordem do
  índice "um titular por UC" da onda 1 preservada); tarefa "Avisar a cooperativa: conta de luz no nome do
  novo titular" aos gestores da unidade (J6 ao advogado).
- **Trocas e quarentena não zeram (BUG-05)**: o evento "transferencia" guarda o titular anterior
  (`gz_titular_anterior_id`, novo campo) e o motivo (`gz_motivo_transferencia`); a família é contada pela
  LINHAGEM (`_gz_dominio_eventos_familia`, `_gz_segmentos_familia`) na inclusão, na quarentena e na prévia;
  o início do contrato do novo titular é a última adesão da linhagem (`_gz_inicio_contrato_familia`).
- **A saída do antigo não gasta troca** (N4, porte do 20): evento "exclusao" com `gz_sem_troca`.
- Provas (certidão/declaração) anexadas ao vínculo do novo titular como anexo solto (inviolável).

#### Novo
- `gz.clinica.transferencia` — o pedido "a conferir" (padrão V4): a recepção prepara (`_gz_preparar`,
  mesma conferência da conclusão; tarefa aos gestores), o gestor conclui ("Concluir a transferência", que
  abre a janela S6) ou recusa. Nasce só pelo servidor; não se altera nem se apaga. Menu Configurações ›
  Convênios › Transferências de titularidade (gestor/admin). Regra multiempresa por `company_id`.
- **S6**: o assistente "Transferir titularidade" mostra "o que vai acontecer", calculado no servidor
  (`gz_transferencia_previa`): "<antigo> deixa de ser titular · <novo> assina antes · a conta de luz passa
  para o nome dele · as trocas continuam contando (não zeram)" (a quarentena só é citada se o plano tiver
  dias > 0 — decisão do dono de 24/11 19:09), mais dependentes que passam, permanência e vagas de substituição; botões "Sim, prosseguir" (gestor) / "Enviar ao gestor" (recepção) /
  "Não".
- `_gz_evento(..., extra=None)`: campos extras no evento.

#### Migração
- `migrations/19.0.85.7.0/post-o2b.py`: grava `gz_titular_anterior_id` nas transferências ANTIGAS só onde há
  um candidato único (a pessoa do grupo com adesão anterior); idempotente, só preenche a coluna nova.

### Onda 2 · O2C — um titular só (D10), Mudar de titular (P2/S8), dependente que vira titular (D4)

- **Um titular só (D10, a regra do 20).** A pessoa é dependente ATIVA de UM titular só, em todos os
  convênios (`_check_familia_integra` + `_gz_outro_titular`). O mesmo titular em dois convênios
  continua valendo (é a mesma família), e ser dependente numa família e TITULAR do próprio contrato
  noutro convênio também (como no 20). A recusa diz onde a pessoa já está (titular e convênio) e
  aponta "Mudar de titular"; vale para a ficha, a RPC, o balcão, o site e a aprovação.
- **Legado.** A migração `19.0.85.7.0/end-o2c_titular.py` marca (`gz_titular_unico_legado`) os
  vínculos de quem já era dependente de dois titulares, sem escolher nenhum, e abre uma atividade
  ao administrador por pessoa. Lista: Configurações › Convênios › "Dependente de mais de um titular".
  A marca sai sozinha quando sobrar um titular. Nada se apaga; a atualização não quebra.
- **Mudar de titular (P2).** Botão no dependente ativo (aba Convênio) → janela "o que vai acontecer"
  (S8), calculada no servidor: "<pessoa> sai da família de <A> (sem gastar substituição) e entra na
  de <B> · taxa de inclusão R$ Y · <B> assina o termo de inclusão", com "Sim, prosseguir" / "Não".
  Num ato só: a saída da família antiga não gasta troca (`gz_sem_troca`); a entrada passa pelas
  regras do plano novo (limite, trocas, quarentena, taxa). Se a família nova recusa, nada muda.
  O prazo de uso do desconto já cumprido segue com a pessoa na família nova (`gz_prazo_desde`,
  decisão do coordenador de 24/11); quem depois sai e volta ao mesmo vínculo recomeça da volta.
  Método do modelo para o balcão (onda 4): `gz_mudar_titular(novo, motivo)` e
  `gz_mudar_titular_previa(novo)`.
- **Dependente que vira titular (D4).** `gz_sair_para_ser_titular(motivo)`: (b) a saída não gasta
  troca; (c) o contrato novo que nasce até 30 dias depois da saída herda o prazo de uso do desconto
  (`gz_prazo_desde`; criação do titular e aprovação do "Contrato novo"); (a) atrás de
  `res.company.gz_saida_dependente_pelo_proprio` (Definições, modo desenvolvedor), DESLIGADA nas
  cinco unidades porque depende de parecer jurídico: ligada, o gestor conclui, a pessoa é adulta e
  tem a UC no nome dela, o termo de saída é dela e o titular é avisado sem veto.

### Onda 2 · O2D — readesão com um rótulo só (C8), multa antiga sem bloquear (D5 revista), quarentena na prévia (C13)

- **C8 — readesão com um formato só.** A readesão é sempre linha nova (D6), e o histórico diz
  "Readesão" sempre que a pessoa já teve contrato ENCERRADO como titular naquele convênio
  (`_gz_e_readesao`, decidido no servidor). Vale para o site, o "Contrato novo" do balcão
  (`_gz_readesao`) e o backend (`create` do titular). Antes o site gravava "Adesão pelo
  autoatendimento" e o backend gravava a adesão sem rótulo.
- **D5 — multa de contrato anterior em aberto. Decisão do dono de 24/11 19:09: não bloqueia.** A
  readesão conclui na hora. Se houver multa em aberto (fatura da multa não cancelada e sem
  quitação, ou multa "a conferir" informada por outro módulo pelo gancho `_gz_multas_a_conferir`),
  ela vai para a fila do gestor:
  - estado "A conferir pelo gestor" no contrato novo (`gz_multa_anterior_estado`, com o detalhe em
    `gz_multa_anterior_texto`);
  - tarefa para os gestores da unidade e nota na ficha.
  O gestor ou o administrador registra **Quitada**, **Parcelada** ou **Perdoada**, sempre com
  motivo, no assistente "Multa de contrato anterior" (botão "Multa anterior" no contrato encerrado
  da aba Convênio). Cada registro gera um evento `multa_resolvida`, imutável, no contrato
  encerrado. O registro também atualiza o estado do contrato novo e encerra a tarefa. Nada muda no
  contrato novo. O texto exibido é só informativo.
- **C13 — quarentena na prévia.** A prévia confere a quarentena com a mesma conta da aprovação:
  - a regra ficou num ponto único, `_gz_quarentena`, chamado por `_gz_incluir_dependente`;
  - `gz_quarentena_na_familia(pessoa)` é novo;
  - `gz_previa_entrada` aceita `pessoas=`.
  Com quarentena 0, nada se confere e nenhum texto fala em quarentena.
- Arquivos novos: `models/vinculo_multa_aberta.py` e `wizard/multa_aberta_wizard.py`. A vista foi
  acrescentada em `views/vinculo_excecao_views.xml`, e o ACL do assistente (gestor e admin) no CSV.
  Os campos novos do vínculo e do evento são criados pelo ORM no `-u`, sem migração.

### Onda 2 · O2E — portal: tirar dependente vira pedido com termo (C9), exclusão a distância desligada (D8)

- **C9 (ENG-2, SEG-8) — o portal do associado PEDE a saída do dependente, não tira.** O "Desvincular"
  de `/my/dependentes` (agora "Pedir a saída") não grava mais `ativo=False` em `sudo`: chama
  `res.partner.gz_portal_pedir_exclusao` (substitui `gz_portal_desvincular_dependente`), que confere
  a família do parceiro da SESSÃO (autorização por objeto; o id da URL de quem não é dependente dele
  recebe uma frase fixa, sem o nome da pessoa) e registra o pedido pelo gancho
  `_gz_portal_exclusao_registrar`. Sozinho, o `gz_clinica` cria a solicitação nova do tipo "Tirar
  dependente" (`gz.clinica.solicitacao.cadastro`), e aprová-la não tira ninguém. A tela mostra
  "Saída pedida: falta a sua assinatura" e a frase do que acontece (papel, celular ou recepção).
- Os pontos da indicação voltam na SAÍDA (`_gz_portal_estornar_indicacoes`), não no pedido.
- **J2:** a migração `post-o2e.py` troca no "Aviso ao associado" e no "Como cancelar" dos convênios
  a frase "aqui no portal ou diretamente com a sua distribuidora" por "na recepção da sua unidade ou
  diretamente com a sua distribuidora" (só essa frase; nota no histórico do convênio; outra redação
  que fale em cancelar pelo portal vai para o log, sem mudança). Idempotente. O "help" do campo
  avisa que o portal não cancela.

### Onda 2 · O2F — popups S1/S4/S9 na aba Convênio e a tarefa do falecimento (D9)

#### Popups das ações sensíveis do convênio (plano §7b: S1, S3, S4, S9) e o falecimento do titular (D9)
- **S1 — "Tirar do contrato".** Na aba Convênio do paciente, "Ativo" deixou de ser um interruptor
  (só leitura). O dependente ativo tem o botão "Tirar do contrato", que abre a janela "O que vai
  acontecer", calculada no servidor: sai hoje do contrato do titular · conta como substituição
  (n de limite usadas no período, ou "o plano não permite substituir" / "esgotadas") · mensalidade
  antes → depois · consultas marcadas · para voltar: taxa de inclusão, conta como substituição e,
  só se o plano tiver quarentena > 0, a quarentena com a data (decisão do dono 24/11 19:09:
  quarentena zero nos planos — com 0 o texto não fala em quarentena) ·
  aviso da permanência própria (ex-titular) · como desfazer. "Sim, prosseguir" sai pelo caminho de
  sempre (o `write` do vínculo, com o evento de exclusão e o motivo); "Não" não grava.
- **S4 — "Incluir de novo".** O dependente que saiu tem o botão "Incluir de novo": a janela mostra
  a taxa, se conta como substituição (pela prévia do balcão, `gz_previa_entrada`) e a mensalidade,
  ou a recusa (quarentena com a data da volta, limite/trocas do plano, titular sem contrato ativo,
  falecimento). "Sim" religa pelo caminho de sempre, que confere tudo de novo.
- **S3.** O titular de contrato encerrado mostra na lista "Para voltar, faça um 'Contrato novo'".
- **S2.** O titular ativo continua com o "Cancelar contrato" (assistente existente; a janela é da O2A).
- **S9 — "Confirmar falecimento"** abre antes a janela: as mensagens param em toda a rede · nenhum
  contrato novo · se titular, a família de n dependentes precisa transferir ou cancelar sem multa e
  quais unidades recebem a tarefa · se dependente, "Tirar do contrato" · consultas marcadas. O
  "Registrar falecimento" do gestor mostra o mesmo texto.
- **D9.** Ao CONFIRMAR o falecimento (os dois caminhos do gestor) de um titular ativo, o sistema abre a
  tarefa "Transferir ou cancelar sem multa" aos gestores de todas as unidades da família (filial do
  convênio, empresas das consultas da família, empresa dos cadastros, unidade onde foi informado;
  sem nenhuma, as cinco), uma por gestor, sem repetir.
- **D9 — "Cancelar por falecimento (sem multa)"**: botão do titular ativo com o falecimento
  confirmado; janela com quem sai junto e o lembrete de "Transferir titularidade"; cancela sem multa
  pelo caminho de sistema (`MARCA_ISENCAO`), só com o falecimento CONFIRMADO.
- Interno: a conta da quarentena da volta virou `_gz_quarentena_da_volta` (a mesma da inclusão e da
  prévia). Novos: `vinculo_confirmacao.py`, `wizard/confirmar_acao_wizard.py`
  (`gz.clinica.vinculo.confirmar.wizard`, `gz.clinica.falecimento.confirmar.wizard`), ACL, testes
  `test_o2f_popups.py` (tag `gz_o2f`).

### Onda 3 · T1-A — o núcleo da alteração do contrato (classificador e prévia únicos)

- **Alteração do contrato no núcleo (onda 3, T1 — nada visível muda ainda).** Novo
  `models/alteracao_regra.py` (regra pura, sem banco): `classificar(antes, mudancas, historico)`
  diz que ATO cada mudança é (`dado_livre`, `correcao`, `troca_uc`, `exclusao`, `inclusao`,
  `troca_dependente`, `cancelamento`) e se assina; recusas com a porta (`troca_pessoa` →
  "Trocar por outra pessoa", `cpf_titular`/`troca_convenio` → gestor, `readesao` → "Contrato
  novo"). Grafia do nome = só acentos, maiúsculas/minúsculas e espaços (decisão (b)); nome
  abreviado é correção. `D2_LIGADO = False`: o dado livre continua no aditivo até o T3.
- Novo `models/alteracao_contrato.py` no vínculo do titular: `_gz_previa_alteracao` (o "o que vai
  acontecer" sem gravar, com atos, `sem_termo`, `precisa_assinar` e `custo`), `_gz_aplicar_alteracao`
  (papel, trava das linhas, prévia refeita, versão; no T1 não grava), `_gz_alteracao_versao`,
  `_gz_conferir_correcao_dependente`, `_gz_conferir_cpf_novo`, `_gz_bloqueio_exclusao` (a regra sobe
  do balcão; o balcão ainda usa a cópia dele) e o gancho `_gz_termos_dos_atos` (`[]` no núcleo).
  Textos de recusa iguais aos do "Editar contrato" do 19.
- `_gz_travar_linhas` extraído da troca de UC do aditivo (mesma trava, mesmo tempo de espera).
- `gz_previa_entrada` devolve também `ficariam`, `trocas_usadas`, `trocas_max` e
  `dependentes_max` (`erro` e `trocas` iguais).
- Limite conhecido: o histórico de identidade (12 meses) só entra no T3; no T1 a regra "dois
  campos de identidade = outra pessoa" olha só a alteração em curso, como hoje.

### Onda 3 · T1-B — registro de antes/depois no evento e a tabela ato→termo

- **Evento do contrato guarda o antes/depois (C10, parte de dados).** `gz.clinica.vinculo.evento`
  ganha `gz_mudancas` (Json, `[{paciente_id, campo, antes, depois}]`), gravado no `create` e
  imutável depois — nem a marca de sistema do evento o reescreve. LGPD: só o Administrador da
  Clínica (`gz_clinica.group_gestor`) e o administrador do sistema leem o campo; a recepção continua
  vendo o evento, sem o antes/depois. Valores inteiros (nunca máscara com asterisco).
- **Tipo novo "Dado do cadastro corrigido (sem termo)"** (`correcao`) no evento. Nasce agora; quem
  o grava é o Tempo 3 (D2).
- **O aditivo assinado registra o que mudou.** `gz_aplicar_aditivo` grava no evento "Aditivo ao
  contrato" cada campo que de fato mudou (titular e dependentes; datas em ISO, UF pelo id) e a
  troca de UC (`campo: "uc"`). Ainda sem a trava cumulativa de identidade (Tempo 3).
- **Limite conhecido:** aditivo aplicado antes desta versão não tem `gz_mudancas` — o histórico de
  identidade (12 meses) começa no deploy.
- Gancho `_gz_termos_dos_atos(atos)` (padrão `[]`) — se o O3A já o declara em
  `alteracao_contrato.py`, fica só aquela declaração.
- Nada muda para a recepção nesta versão.

### Onda 3 · T3a — dado básico sem termo, com registro (D2)

- **D2 ligado: o dado básico muda SEM termo, com registro** (`alteracao_regra.D2_LIGADO = True`).
  Endereço (sem trocar a UC), sexo e a GRAFIA do nome (só acentos, maiúsculas/minúsculas e
  espaços — decisão (b)) do titular, e a grafia do nome e o CONTATO (celular, e-mail) do
  dependente, não geram mais termo aditivo: mudam na hora. Nome abreviado, conectivo a mais ou a
  menos, letra trocada continuam sendo correção com assinatura. Nascimento, CPF, UC, inclusão,
  exclusão, cancelamento e a FILIAÇÃO do dependente (decisão (a)) continuam assinando.
- **`_gz_aplicar_dados_livres(plano, origem)`** (novo, `@api.private`): grava o que não assina
  pelo caminho de sistema (marca do servidor `gz_dado_livre` — a ficha do parceiro não registra
  de novo), cria o evento "Dado do cadastro corrigido (sem termo)" no contrato do titular com o
  antes → depois (`gz_mudancas`, só gestor e administrador leem) e a nota na ficha do titular
  (só os rótulos, sem os valores). Confere cada linha de novo (campo da lista, nome só de grafia,
  pessoa da família): plano forjado não grava. `_gz_aplicar_alteracao` chama depois de conferir
  a versão, na mesma transação de quem chama.
- Com o D2, a grafia do nome deixa de contar como identidade: grafia + nascimento do dependente
  = correção do nascimento (assina) + grafia (na hora), e não mais "Trocar por outra pessoa".
- O contato do dependente que também é titular de um contrato (contato protegido) continua só
  pelo "Atualizar contato".
- Para a recepção: endereço, sexo e acento/maiúsculas do nome mudam na hora, sem o titular
  assinar nada; fica no histórico do contrato quem mudou, quando, o antes e o depois.

### Onda 3 · T3b/3c — trava cumulativa de identidade (C10); 'ficha exige termo' desligado

- **Trava CUMULATIVA de identidade do dependente (C10; SEG-7, BUG-07).** Dois ou mais de nome,
  nascimento e CPF (o CPF só se já estava completo) mudando na soma "últimos 12 meses + agora" =
  OUTRA pessoa: recusa com "Trocar por outra pessoa". Antes valia só dentro de um pedido do balcão:
  três aditivos seguidos (um campo cada) trocavam o dependente sem troca, quarentena nem prazo.
  Vale na prévia do núcleo (`_gz_conferir_correcao_dependente` lê o histórico quando quem chama não o
  passa; `_gz_previa_alteracao` passa o histórico ao `classificar`), no aditivo assinado
  (`gz_aplicar_aditivo`, antes de gravar) e na ficha do parceiro. Não contam: a GRAFIA do nome
  (acentos, maiúsculas/minúsculas, espaços — decisão (b)), o CPF que antes estava incompleto (a
  criança que ganha o CPF) e, no histórico e na ficha, o campo que antes estava vazio.
- **Histórico de identidade** (`gz.clinica.paciente.convenio._gz_identidade_historico`): lido dos
  eventos "Aditivo ao contrato" e "Dado do cadastro corrigido" (`gz_mudancas`), por pessoa, numa
  consulta só.
- **A ficha registra** (arquivo novo `models/identidade_associado.py`): mudar nome, CPF ou nascimento
  — ou o endereço do titular — de quem tem vínculo ATIVO com histórico, pela ficha, lista,
  importação ou RPC, cria o evento "Dado do cadastro corrigido (sem termo)" com o antes e o depois
  e quem corrigiu, em cada vínculo ativo da pessoa. Fora: os caminhos de sistema (marcas do servidor
  `gz_aditivo` — nova, o próprio aditivo —, `gz_dado_livre`, `gz_transferencia`) e a carga do
  módulo. A marca mandada pelo cliente não vale.
- **A ficha avisa antes de salvar**: "Este dado está no termo assinado: use "Editar contrato"."
  (`@api.onchange` em nome, CPF e nascimento).
- **A ficha pode exigir o termo (3c), DESLIGADO**: Definições › Clínica › Geral (modo
  desenvolvedor), "Nome, CPF e nascimento só pelo "Editar contrato"" — parâmetro global
  `gz_clinica.identidade_exige_termo`, vale para as cinco unidades. Ligado: nome, CPF e nascimento já
  preenchidos só mudam pelo aditivo assinado; o endereço, a grafia e o preenchimento do que estava
  vazio continuam livres, com registro; a aprovação de pedido não é barrada. Ligar depois de uma
  semana conferindo os eventos "correcao" (quem corrige pela ficha).
- O gestor da clínica e o administrador passam pelas recusas da ficha (cumulativa e 3c) — são a
  porta do "fale com o gestor" e do CPF do titular —, sempre com o registro. O aditivo não tem
  exceção.
- **Limite conhecido:** aditivo aplicado antes da onda 3 não tem `gz_mudancas` e não conta: a janela
  de 12 meses começa no deploy.
- Para a recepção: a ficha do associado com contrato avisa e passa a registrar as correções no
  histórico do contrato; o segundo documento trocado do mesmo dependente em 12 meses é recusado.

### Onda 5 · O5A — Desfazer cancelamento, só o administrador (D6)

- **D6/C15 — "Desfazer cancelamento" (só o administrador, `base.group_system`).** O cancelamento feito
  por engano volta pela MESMA adesão:
  - o titular e os dependentes que a cascata daquele cancelamento desligou voltam (não quem saiu antes
    por outro motivo, nem quem tem falecimento informado). Não conta como inclusão nem troca, não cobra
    taxa e o prazo de uso não recomeça: as datas são as mesmas;
  - a multa é estornada. A fatura em rascunho é cancelada. A lançada recebe a nota de crédito pelo
    assistente nativo `account.move.reversal`, é lançada e conciliada. O evento da multa fica anulado;
  - nada se apaga. O cancelamento e as exclusões da cascata ficam ANULADOS (`evento_anulado_id` /
    `anulacao_ids`). Há eventos novos: "Cancelamento desfeito (engano)" e "Multa estornada", com o
    motivo, e "Saída desfeita" em cada dependente;
  - as consultas que tinham virado "particular" voltam ao convênio;
  - limites: até 30 dias do cancelamento, a UC sem outro titular no mesmo convênio e ninguém noutra
    família ou contrato. Fora disso, a recusa aponta "Contrato novo".
- **A janela "o que vai acontecer"** (`gz.clinica.vinculo.desfazer.cancelamento.wizard`) tem o texto
  calculado no servidor, o motivo obrigatório e os botões "Sim, prosseguir" / "Não". Ela mostra também o
  que NÃO volta sozinho: inclusões aguardando, pedidos e termos encerrados e consultas desmarcadas.
- **Botão "Desfazer cancelamento"** na aba Convênio do paciente, na linha do titular encerrado, ao lado
  de "Como voltar". Só o administrador vê.
- **Campo novo `gz_cancelamento_cascata`** (Json) no vínculo do titular. Guarda o que o cancelamento
  fez e só o servidor grava. Um cancelamento anterior sem esse registro acha a cascata pela mesma
  transação.
- `_gz_fechar_familia_cancelada` (O2A) passa a devolver o que encerrou.

### Onda 5 · O5B — troca para outra cooperativa com continuidade (D1)

- **Troca para OUTRA cooperativa/convênio com continuidade (D1, cenário 6b).** Novo
  `gz_trocar_convenio(novo_convenio, nova_uc, termo=, termo_nome=, motivo=)` no vínculo do titular
  (`models/vinculo_troca_convenio.py`): só o gestor/administrador (`env.su` não conta); numa
  transação, com a trava da família, cria a família no convênio novo pelo caminho de sistema (sem
  adesão/inclusão, sem taxa), no plano VIGENTE do destino, com a UC nova e as datas herdadas
  (adesão de cada um, início do contrato, permanência, prazo de uso); passa as consultas marcadas;
  encerra o contrato antigo SEM multa (`MARCA_ISENCAO`, motivo "Mudou de cooperativa"), com a
  cascata sem gastar troca; registra o aceite com o termo de adesão assinado antes; abre a tarefa
  "Avisar a cooperativa antiga" aos gestores da unidade antiga.
- Evento novo `troca_convenio` com o elo (`gz_convenio_anterior_id`, `gz_vinculo_anterior_id`,
  `gz_inicio_familia_evento_id`): trocas, quarentena e os 7 dias da desistência continuam os do
  contrato original (nenhuma "adesão fantasma"). `_gz_trocas_no_periodo` passa a perguntar o
  convênio pela linhagem (`_gz_dominio_convenio_familia`).
- "Um titular por UC" (onda 1): recusa no convênio de destino; noutro convênio, só o alerta.
- Popup "o que vai acontecer" (`gz_troca_convenio_previa`) e o assistente
  `gz.clinica.troca.convenio.wizard` (Sim, prosseguir / Não); botão "Trocar de cooperativa ou
  convênio" na aba Convênio (só gestor). View nova `views/vinculo_troca_convenio_views.xml`
  (acrescentada ao `data` do manifesto; a versão não foi mexida).

### Testes de data que falhavam depois das 21h (só testes; nenhum defeito de produção)

#### Testes
- Três testes de data falhavam depois das 21h de Brasília (00h UTC em diante): `TestConvenioNaConsulta.test_carteirinha_vencida`,
  `TestListaEspera.test_espera_expirada_nao_e_oferecida` e `TestLoteC1111.test_db6_rotina_diaria_marca_a_carteirinha_que_venceu`.
  O defeito era só do TESTE: o "hoje" vinha de `fields.Date.context_today` (o usuário do teste não tem fuso, então era o dia UTC),
  enquanto o código de produção já usa o dia da unidade (`res.company._gz_hoje()`, ARQ-1). Os testes passam a usar o dia da
  unidade (o da empresa ativa, ou o da filial da vaga na lista de espera).
- Testes novos que cobrem os dois lados do fuso com `freeze_time` (12h e 22h de Brasília):
  `test_carteirinha_vencida_dos_dois_lados_do_fuso`, `test_espera_expirada_dos_dois_lados_do_fuso`,
  `test_db6_rotina_dos_dois_lados_do_fuso`.
- Nenhuma mudança no código de produção. Não é preciso migração.

### Integração

- Integração: a regra da quarentena num ponto só (`_gz_quarentena`, com a linhagem da transferência); quarentena padrão 0; dependente falecido sai sem gastar vaga; a consulta que virou particular volta ao convênio quando a pessoa entra numa família nova; "Desfazer cancelamento" recusa o vínculo antigo de quem trocou de cooperativa; datas no dia da unidade (ARQ-1); recusas com o glossário único ("Pôr outra pessoa no lugar", "vagas de substituição").

## 19.0.85.6.0 — 2026-11-24 (onda 1 do ciclo do contrato)

MINOR. Plano aprovado em 24/11/2026 (conselho de 20/11, decisões D1–D11 do dono).
Migração `19.0.85.6.0/pre-migrate.py` (chave da UC e marca de legado, antes do índice único) e `end-migrate.py` (atividade ao administrador se houver UC com mais de um titular). Backup antes do `-u`.

### Tarefa A — um titular por UC (P1, D11, S5)

**"Um titular por UC" no modelo e no banco (P1 da onda 1; C1 / ENG-1 / ODO-2 / BUG-01 / BUG-08; S5).**

- **Regra D11 do dono (24/11/2026):** no MESMO convênio, um titular ativo só por UC — RECUSA; em OUTRO convênio, só o
  ALERTA amarelo "A mesma UC tem titular ativo em outro convênio. Confira se é a mesma conta de luz." (coluna "UC em
  outro convênio" na aba Convênio e nota na ficha de quem entrou). Antes a regra morava só nas telas do balcão e no
  aditivo; a ficha, a RPC, a solicitação do portal e a aprovação do site no Odoo passavam por cima.
- **Chave da UC** (`gz_uc_chave`, gravada e indexada): os dígitos sem os zeros à esquerda (`0996.091-30` =
  `996.091-30`), da UC da lista ou do número digitado; só nos convênios por UC (cooperativa). Função `uc.uc_chave`.
- **Índice único no banco** (`gz_clinica_paciente_convenio_gz_um_titular_por_uc`): (convênio, chave) dos titulares
  ativos que não são legado. Nem o SQL direto põe dois titulares na mesma UC do mesmo convênio.
- **Trava no `create`/`write`**, antes de gravar, por qualquer caminho (ficha, lista, RPC, importação, aprovação do
  site, solicitação do portal). A frase é neutra — nunca diz de quem é a UC; religar um titular tem frase própria
  ("A readesão não pode religar este titular…").
- **S5 — a UC da linha só muda pelo aditivo:** na aba Convênio, "Unidade consumidora" (e o número, na cooperativa) fica
  só leitura nas linhas que já existem; no modelo, trocar a UC/número de um vínculo de cooperativa com histórico fora
  do caminho de sistema do aditivo recusa com "Use \"Editar contrato\" na Gestão de Contratos (troca da conta de luz)".
- **Solicitação de convênio do portal:** para quem JÁ tem vínculo com o convênio, "Aprovar" não grava mais a UC nem
  religa o contrato: avisa a recepção do caminho ("Editar contrato" para trocar a UC; "Contrato novo" para quem
  cancelou). Vínculo novo passa pela trava.
- **Remessa (BUG-08):** a UC da linha casa com o cadastro pela MESMA chave (a família, a pessoa da linha, as linhas
  duplicadas e os "fora da remessa"); antes, "0996.091-30" na remessa e "996.091-30" no cadastro viravam "sem
  cadastro" + "fora do relatório".
- **Uma leitura só de "UC ocupada":** `gz_uc_em_outra_familia` (aditivo) passa a usar a regra do núcleo
  (`_gz_uc_ocupantes`); o parâmetro `qualquer_convenio` ficou sem efeito (D11).
- **Transferência de titularidade:** a ordem das gravações mudou (o antigo vira dependente antes de o novo virar
  titular) para nunca haver dois titulares na mesma UC; a conferência da família roda uma vez no fim.
- **Legado:** a atualização marca como "UC com mais de um titular" TODAS as linhas de cada UC que já tinha dois
  titulares ativos no mesmo convênio (sem escolher ninguém), cria a lista **Configurações › Convênios › UC com mais de
  um titular** (gestor e administrador) e uma atividade ao administrador por convênio. A marca sai sozinha quando
  sobra um titular. Produção (20/11) não tinha duplicata; a migração confere no dia e registra no log.
- Migração: `migrations/19.0.85.6.0/pre-migrate.py` (colunas, chave por SQL, legado — antes do índice) e
  `end-migrate.py` (a atividade). Testes: `tests/test_o1a_uc_titular.py` (tag `gz_o1a`); `test_fr4_troca_uc.py`
  ajustado à D11.

### Tarefa B — readesão só por contrato novo (D6) e o aceite anterior não se apaga (C2)

- **D6 — religar titular cancelado pela lista é proibido (C2/ODO-1).** O `write` do vínculo recusa
  ligar "Ativo" no TITULAR que já foi contrato — algum evento no histórico além do "aceite"
  (`_gz_tem_contrato_anterior`). A frase: "Para voltar, faça um 'Contrato novo' (é contrato novo:
  prazos e permanência recomeçam)." A readesão é linha nova (o pedido do site/balcão, como já era).
  Vale para a lista, a ficha, o `sudo` e a aprovação da "Solicitação de convênio" do portal. Passam: a
  linha que o pedido criou desligada (só o "aceite" do termo assinado antes da aprovação), o titular
  legado sem histórico, o dependente (reinclusão) e o caminho de sistema (`gz_transferencia`, a
  sentinela). (`models/vinculo_contrato.py`)
- **C2 — o documento do aceite não se apaga.** `gz_aceite_reabrir` (transferência de titularidade,
  adesão do pedido) gravava `aceite_documento: False`, e o Odoo 19 apaga o anexo do campo. Agora o
  documento é copiado antes para um anexo solto do vínculo, "Aceite anterior — <data> — <método> —
  <arquivo>", com a evidência na descrição, e a ficha do titular registra a nota "Aceite anterior
  preservado". (`models/aceite_contrato.py`, `_gz_preservar_aceite_documento`)
- **Anexo solto do vínculo é prova do contrato:** não se troca (`datas`/`raw`), não muda de registro
  (`res_model`/`res_id`/`res_field`) e não se apaga — nem em `sudo`. A válvula é a do expurgo legal
  (`gz_expurgo_retencao` com a sentinela). (`models/prontuario_inviolavel.py`)
- Testes: `tests/test_o1b_readesao.py` (tag `gz_o1b`). Ajustados à D6: `test_ff3b_aceite_interno`
  (`test_reabrir_e_readesao_limpam_o_aceite`), `test_ff3c_marcas_sentinela`
  (`test_readesao_com_gz_adesao_nova_forjada_continua_readesao`, agora com titular legado),
  `test_plano_comercial` (`test_readesao_traz_a_familia_de_volta`, agora em linha nova).

### Tarefa C — remessa atrasada não cancela o contrato novo (C3) e confirmação antes de desativar (S7)

- **Remessa atrasada não cancela o contrato novo (C3/BUG-02).** `cancelado_ativo` só vale quando a competência da linha é igual
  ou posterior ao mês em que começou o contrato ATUAL da família (`data_inicio_contrato` do titular ativo; a readesão a põe em
  hoje). A linha "cancelado" de antes disso vira a divergência informativa nova "Cancelado de contrato anterior"
  (`cancelado_anterior`, filtro próprio na lista), sem botão de desativar. O servidor também recusa: `action_gz_desativar_carteirinha`
  levanta "linha anterior ao contrato atual" (nada é cancelado, nem multa nem cascata).
- **Confirmação antes de "Desativar convênio" (S7).** O botão da linha abre o assistente `gz.clinica.remessa.desativar.wizard`
  ("O que vai acontecer"): cancela o contrato de <titular> com multa de R$ X (ou "sem multa"), saem junto <dependentes ativos>,
  competência da linha × contrato atual desde <mês/ano>; para dependente, diz quem sai. "Sim, prosseguir" executa o caminho de
  sempre (mesma regra, mesmo papel: gestor); "Não" fecha sem gravar. ACL do assistente: gestor.
- Testes `gz_o1c` (`tests/test_o1c_remessa.py`, 14).

### Tarefa D — isenção de multa só do gestor (D7), data do pedido declarada (SEG-2) e trava da família

#### Isenção de multa só do gestor, no modelo (C4 / SEG-3; D7 do dono)
- `gz_cancelar_contrato(..., isentar_multa=True)` passa a exigir o gestor (`gz_clinica.group_gestor`) ou o
  administrador do sistema. Sem eles, só passa o que o servidor confere: a janela de saída sem multa de um
  reajuste, os 7 dias da desistência (contados até HOJE) e o caminho do sistema com a marca do servidor
  `gz_isencao_conferida` (constante `MARCA_ISENCAO`, sentinela `MARCA`, só em `sudo`). Fora disso:
  `AccessError` "Isentar a multa é do gestor…".
- SEG-2 no backend: a data anterior a hoje que tira (ou baixa) a multa também é do gestor — a recepção não
  zera a multa escolhendo uma data dentro dos 7 dias no assistente.
- Assistente "Cancelar contrato": a caixa passa a se chamar "Saída sem multa", fica só de leitura para quem
  não pode isentar (`gz_pode_isentar`) e aparece para o gestor também fora da janela do reajuste. O motivo
  registra "multa isenta por <gestor>".

#### Trava da família no cancelamento (ODO-4)
- `gz_cancelar_contrato`, a cascata `_gz_desativar_dependentes` (remessa, "Ativo" desligado na lista) e a
  entrada de um dependente ativo (`_check_familia_integra`: aprovação, inclusão, "Desfazer saída") pegam a
  MESMA trava `pg_advisory_xact_lock(73011, titular)` antes de ler a família.
- `_gz_travar_familia` também grava (sem mudar nada) a linha do titular: em REPEATABLE READ a trava sozinha não
  basta (a fotografia é da primeira consulta da transação); quem chega depois de um commit concorrente recebe
  `SerializationFailure` e o Odoo repete a requisição com a família como ficou. Fecha também a corrida das duas
  inclusões ao mesmo tempo (limite do plano), que a trava sozinha não fechava.

#### Testes
- `test_o1d_multa_gestor.py` (tags `gz_o1d`, `gz_o1d_multa`, `gz_o1d_trava`, `gz_o1d_corrida`):
  isenção do gestor (9), mecanismo da trava (4), corrida com dois cursores de verdade (2, fora da suíte padrão).

### Tarefa E — falecimento no núcleo (P3/C12)

* Falecimento informado ou confirmado: nenhum vínculo LIGA para a pessoa (nasce ativo/aguardando, é ativado, volta a aguardar, ou passa a apontar outra pessoa estando ligado), por qualquer caminho (`create`/`write` do vínculo). O vínculo que já existia continua como está; o que nasce para histórico nasce desligado. Válvula só com a marca do servidor `gz_vinculo_falecido` (migração). Novo `models/vinculo_falecimento.py`; `_gz_recusar_inclusao_se_titular_falecido` (frase com "Transferir titularidade") para o balcão, o termo de inclusão e o Aprovar (BUG-06 / C12; P3).

### Integração

- Os testes de C (remessa) e E (falecimento) montam a readesão como LINHA NOVA, e o de B aceita a frase da solicitação do portal da tarefa A: depois de D6, nenhum caminho religa um titular com histórico.

## 19.0.85.5.0 — 2026-11-12 (pacote 0811r: B1 Definições + B2 "O que falta configurar" + B3 engenharia)

**B2** — MINOR. Sem migração (texto de ações e uma linha de ACL; o ponto e a tela são do gz_base).
- **UX-3 / CLI-6 / PRD-7**: as verificações da clínica de "o que falta configurar"
  (procedimentos, especialidades, profissional de saúde, catálogo do programa de indicação)
  saíram do gz_mcp e moram em `models/gz_pendencias_clinica.py`, somadas no ponto
  `res.company._gz_pendencias()` do gz_base. Mesmos textos e gravidades; atalho para o cadastro.
- Menu "O que falta configurar" em Clínica › Pendências do gestor (gestor e administrador):
  as cinco unidades, o que impede antes do que atrapalha, e o atalho. ACL de
  `gz.configuracao.pendencia` (modelo transitório da tela) para o gestor — só a lista.
- **UX-5**: toda ação de lista do gz_clinica diz, quando vazia, o que aparece ali e o que fazer
  (título + uma frase; 30 ações não tinham texto e 20 só tinham o título). Nas listas da unidade
  (consultas, filas, documentos do atendimento), lembra de conferir a unidade marcada no seletor
  de empresas — a causa nº 1 de "sumiu". Teste: `TestListasVaziasExplicam` (catraca: ação de lista
  nova sem texto reprova).

**B1** — MINOR. Só VISTA: o campo escondido continua existindo e valendo (nó com `groups="base.group_no_one"` no lugar de sempre, nada movido — as âncoras das pontes ficam onde estão); nenhuma permissão muda, nada renomeado, sem migração. Fora do modo desenvolvedor, "Mostrar o avançado" reabre a mesma página com `?debug=1` (decisão Q10 de 12/11).
- **UX-2**: Definições › Clínica de 85 para 18 campos à mostra (85 com o avançado). No avançado: prazos do portal, pontos/teto/texto das indicações, minutos do check-in pelo celular, espera na sala, tolerância da falta, TV, cores, totem, som, nome da unidade na agenda, pacientes ativos, contatos a fazer e reajustes.
- **UX-1**: faixa no topo ("Você está configurando a unidade X… o que tem o ícone de prédio vale só para ela") e `company_dependent="1"` em todo setting cujos campos editáveis são da empresa (o ícone nativo do Odoo 19, que aparece para quem tem mais de uma empresa).
- **UX-4**: "As cinco unidades lado a lado" (Clínica › Configurações; ação `action_gz_clinica_unidades`, lista `view_company_list_gz_clinica_unidades`), só leitura, só gestor e administrador; os outros módulos acrescentam as colunas.
- **UX-8**: `tests/test_orcamento_definicoes.py` — catraca dos campos à mostra por (app, módulo) que só desce (tag `gz_orcamento_definicoes`), conferência do ícone de prédio (falta e sobra) e da lista lado a lado.

**B3** — MINOR. Sem migração.
- **ARQ-1 — `res.company._gz_fuso` e `_gz_hoje` delegam a `odoo.addons.gz_base.hoje`.** Mesmo
  resultado para fuso válido; um fuso inválido no cadastro da empresa cai no padrão
  (America/Sao_Paulo) em vez de levantar `UnknownTimeZoneError`. `FUSO_PADRAO` continua importável
  de `res_company` (os relatórios o usam).
- **A carteirinha "Vencida" no dia da unidade**: o cálculo armazenado (`_compute_gz_vencida`) e a
  rotina diária (`_cron_gz_carteirinhas_vencidas`, DB-6) usavam `context_today` — na rotina, o
  superusuário sem fuso dá o dia UTC, e às 22h de Brasília a carteirinha que vale até hoje virava
  "Vencida". Testes `test_lote_b3_1211.py`.

## 19.0.85.4.0 — 2026-11-12 (pacote 0811p, grupo A3: CLI-1, CLI-5, CLI-2, CLI-4, CLI-8, Q9)

MINOR. Sem migração (colunas novas; os dados antigos ficam como estão).
- **CLI-1 (FIX-8)**: a fatura da taxa e da multa (`_gz_faturar`) nasce na "Filial que atende" do
  convênio (`convenio_company_id`), não na empresa ativa de quem clica. Convênio sem filial: a ativa.
- **CLI-5 (FIX-14, Q7)**: desistência em até 7 dias sem multa em TODO caminho do backend —
  `_gz_janela_desistencia` é o ponto único, dentro de `gz_calcular_multa` (lista, "Cancelar contrato",
  assistente, remessa, termos, Gestão de Contratos). Conta da adesão ou da assinatura do termo de
  adesão (contribuição `_gz_assinatura_da_adesao`, respondida pelo `gz_portal_recepcao`), o mais
  tarde. O cancelamento registra "desistência em até 7 dias da adesão: sem multa (CDC art. 49)".
- **CLI-2**: a saída por idade é UMA saída no painel ("entradas − saídas" não conta `saida_idade`) e
  não gasta a troca da família (evento `gz_sem_troca`, gravado só pela marca do servidor).
- **CLI-4**: "Retorno em (meses)" no procedimento (`gz_retorno_meses`, 0–120); ao finalizar, a
  consulta sem "Retorno previsto para" ganha a data pelo menor prazo (o que o profissional escreveu
  vale). Nenhuma mensagem nova ao paciente.
- **CLI-8 (Q6)**: `_gz_aviso_idade_dependente` — o AVISO da entrada (nunca trava) para filho/enteado
  acima da idade máxima e a confirmação do parentesco "Outro"; a rotina diária da idade não tira quem
  tem parentesco conhecido fora da regra (cônjuge, pai/mãe...) e, para "Outro", só AVISA (a recepção
  confirma); sem parentesco conhecido, como antes (contribuição `_gz_parentesco`).
- **Q9**: plano com permanência acima de 12 meses ou multa proporcional acima de 20% grava e mostra o
  aviso "Acima do texto-padrão do produto…" (`gz_aviso_juridico`); não é trava.

## 19.0.85.3.0 — 2026-11-11 (pacote 0811n, grupo C: DB-6, Q9, PRD-4, PRD-8, BUG-06)

MINOR. Sem migração (cron e menus são dados atualizáveis).
- **DB-6 (Q14)**: rotina diária "GZ Convênio: carteirinhas que venceram"
  (`_cron_gz_carteirinhas_vencidas`): `gz_vencida`/`gz_situacao` são armazenados e calculados com o
  "hoje" da última gravação — a carteirinha vencida ontem seguia "Válida" no filtro "Vencidas", no
  selo da ficha e na API do app. Recalcula só as que mudam de situação.
- **Q9 (ENG-05)**: o prazo de 5 dias úteis do falecimento sem certidão usa `gz_base.dias_uteis`
  (feriados nacionais), não a cópia "segunda a sexta".
- **PRD-4**: "Contatos a fazer" (a confirmação de amanhã) sai de Relacionamento para Recepção; novo
  grupo de menu "Pendências do gestor" (só gestor/administrador), onde gz_clinica_adesao e
  gz_portal_recepcao põem os seus itens. Nenhuma permissão muda.
- **PRD-8**: com "Controle financeiro" desligado, a aba Faturamento da consulta fica à vista com o
  aviso "Cobrança desligada nesta unidade… Configurações › Clínica › Controle financeiro" (antes a
  aba inteira sumia; consentimento e autorização, que não são cobrança, voltam a aparecer nela).
- **BUG-06 (Q17)**: só o comentário da trava da agenda (`consulta_concorrencia.py`): a trava reduz,
  não fecha, a dupla marcação no mesmo segundo (REPEATABLE READ); risco aceito pelo dono.

## 19.0.85.2.0 — 2026-11-11 (levantamento de 11/11: A6, quarentena, trava do "Desfazer")

MINOR. Sem migração.
- A6 (dono: "A6 entra"): volta o teto de 10 códigos ao MESMO destino (celular ou e-mail) em 24 h,
  somando as trocas de todo mundo ("Este contato já recebeu muitos códigos hoje"). O teto por
  pessoa continua fora (ENG-02).
- Quarentena: a recusa diz a saída e a volta no dia da unidade (a saída às 22h30 aparecia com o
  dia seguinte).
- "Desfazer saída" pega a mesma trava por titular da inclusão antes de contar o limite do plano
  (`_gz_travar_familia`): dois gestores ao mesmo tempo passavam os dois.

## 19.0.85.1.0 — 2026-11-10 (obra 0811, entrega 3 / 0811c)

PATCH. Correções do conselho V3: falecimento com certidão não religa mensagens sozinho (ENG-01); espera de 7 dias só para cancelar e acesso pedido à distância (BUG-03); gestor tira o celular de um titular e registra só fixo (BUG-02); "Atualizar contato" só com validade de 10 min e 5 tentativas (ENG-02); "Juntar contatos" de contato com contrato só pelo administrador (ENG-03); funcionário titular registra o próprio contato (BUG-04); texto da trava e unidade do titular na troca (BUG-06/07); "Desfazer saída" também pelo gestor, "Reincluir sem quarentena" só administrador (OPS-3); texto da quarentena (OPS-6); limpeza (ENG-08).

## 19.0.85.0.0 (obra 0811) — exceções do administrador — 2026-11-09

Pedido do dono: "desfazer a saída feita por engano" e "aprovar manualmente, contornando [a
quarentena], desde que o aprovador seja o administrador". Só `base.group_system` (botão e servidor),
motivo obrigatório, tudo no histórico do contrato; sem tela na Gestão de Contratos.
- **Desfazer a saída** (`gz.clinica.paciente.convenio.gz_desfazer_saida`, assistente "Exceções" no
  vínculo do dependente desligado — lista da família e aba Convênio do contato): volta como se não
  tivesse saído (mesma data de adesão, sem taxa, sem troca). Evento novo `exclusao_anulada`, ligado à
  exclusão (`evento_anulado_id`); a quarentena, as trocas e o saldo do painel ignoram a exclusão
  anulada. Recusa: já ativo; a saída não é o último registro do vínculo; titular fora; contrato novo
  da família (readesão) depois; outro vínculo ativo no convênio; família no limite de dependentes.
- **Reincluir sem quarentena** (`gz_reincluir_sem_quarentena`): a reinclusão de sempre (prazo
  recomeça, limite, troca, taxa), só que a quarentena não recusa; o evento de inclusão diz
  "Quarentena dispensada pelo administrador X: motivo". A marca é do servidor.

## 19.0.85.0.0 (obra 0811) — lote N1b — 2026-11-09 (portal, app, aceite, aditivo)

Com pós-migração (`migrations/19.0.85.0.0/post-00-aceites_sem_contato.py`). Decisões Q6, Q10, Q11, Q12, CD-2, CD-3, CD-5.
- **Portal (Q11, SEG-1):** celular e e-mail saíram da lista livre do `/my/dados` (só leitura, com o
  texto "Para trocar o celular ou o e-mail, vá à recepção…"); a conta padrão do Odoo (`/my/account`,
  `/my/address/submit`, `controllers/portal_conta.py`) recusa mudar celular, e-mail, nome e CPF do
  paciente (e o contato de quem é titular) e não os exige; a RPC `res.users.write` do próprio usuário
  portal também. Gancho `res.partner._gz_portal_campos_travados()`. **Removida** a rota
  `/my/dependentes/<id>/salvar` (só trocava o contato do dependente; nenhuma tela usava). Rótulo da
  configuração: "Pode editar o endereço (celular e e-mail só na recepção)".
- **App (CD-3, Q10, BUG-08):** a troca de contato derruba o código e as sessões do aplicativo
  (`models/contato_app.py`); o código do app não sai na espera de 7 dias nem a quem não recebe
  mensagens (resposta neutra); "Revogar" o acesso zera também o código pendente.
- **Aceite (ENG-CONTATO-8, Q12, CD-2):** **API nova** `gz_enviar_codigo_aceite()` e
  `gz_confirmar_codigo_aceite(codigo)` — sem telefone: o código vai ao celular e ao e-mail do
  cadastro (o assistente mostra o celular só para leitura). Método novo `codigo` (os dois canais
  aceitos). Campos novos `aceite_codigo_email_ok` e `aceite_evidencia_contato` (só administrador: para
  onde o código foi); a prova legível e o evento "aceite" não levam mais contato — a pós-migração
  move o dos aceites antigos.
- **Aditivo (Q6, CD-5):** o e-mail saiu de `CAMPOS_TITULAR_ADITIVO`; o aditivo antigo que ainda o traz
  é aplicado sem ele, com nota e atividade "Chame para o Atualizar contato" aos responsáveis da
  unidade (`_gz_contato_responsaveis`).
- **Juntar contatos:** a recusa diz a saída de cada credencial (usuário → excluir; aplicativo → o
  administrador revoga; troca esperando → esperar vencer ou cancelar); `_gz_contato_credenciais()`.

## (obra 0811, lote N1a — a versão é posta pelo coordenador) — 2026-11-08 (troca de contato provada)

MINOR (modelos, campos, rota pública e rotinas novos; sem migração). Decisões do dono Q1, Q10, Q11,
Q13 e O7 (22:22: sem troca por telefone e sem a exceção do "cadastro que nasceu errado" no núcleo).
- **Trava:** o celular e o e-mail de quem é TITULAR (vínculo ativo ou aguardando aprovação) só mudam
  pelo "Atualizar contato" (`res.partner._gz_atualizar_contato`); o `write` de qualquer outra porta
  (backend, CRM, MCP, portal, aditivo, importação, `res.users`) é recusado, também em `sudo`. O mesmo
  número noutro formato passa. "Juntar contatos" recusa: o titular num contato de outro celular ou
  e-mail; um contato com usuário (ativo ou arquivado) no titular (entregaria o portal); o cadastro
  com falecimento num sem ele (apagaria o falecimento). Testes que arranjam cenário:
  `tests/comum.py:contato_de_teste`.
- **Troca provada:** o código e o link vão ao contato NOVO; a pessoa digita o código no PRÓPRIO
  aparelho, na página pública `/contato/confirmar/<token>` (GET nunca confirma; POST com CSRF; resposta
  neutra; sem dado pessoal; CSP estrita, `no-store`, `no-referrer`). 10 minutos, 5 tentativas por
  canal, 3 envios, 5 trocas por pessoa e 5 códigos por destino em 24 h.
- **Registro imutável** `gz.clinica.contato.troca` (ATC/AAAA/NNNNN — o TC/ é do termo de
  consentimento): gestor e administrador leem o quê, quem, quando, onde e como; o contato (o anterior
  e o novo, que é o anterior da troca seguinte) só o administrador, por 5 anos (rotina de expurgo);
  ninguém grava nem apaga. A nota no contato não leva número nem e-mail; o login do portal que era o
  e-mail anterior passa ao novo (um usuário só; sem o "Security Update: Login Changed" do Odoo; se o
  e-mail novo já é login de outro usuário, fica e o registro diz). O resultado do envio dos códigos
  do aceite e do aplicativo (`aceite_codigo_canais`, `codigo_canais`) passa a ser só do administrador.
- **Aviso ao contato anterior** (celular e e-mail de antes), sem nome, sem o contato novo, sem link.
- **Revogação do núcleo:** código do aceite pendente, sessões abertas (portal e backend: a chave do
  token de sessão gira e os aparelhos são revogados) e o link de redefinição de senha/convite.
- **Espera de segurança de 7 dias** (`carencia_ate` = o primeiro instante livre, 00:00 local do 8º
  dia; para as telas, `res.partner._gz_contato_espera_dias()` → `{"ultimo_dia", "dia_livre"}`):
  cancelamento, exclusão, troca de UC, nova troca e acesso ao portal à distância esperam; a
  redefinição de senha e o convite do portal (dar e reenviar) recusam.
- **90 dias:** a 2ª troca confirmada fica com o gestor (`liberada_por_gestor`).
- **Backend:** botão "Atualizar contato" (gestor), em duas etapas; celular/e-mail do titular só
  leitura; aba "Trocas de contato"; menu Relatórios › Convênio › Trocas de contato.
- **Falecimento** (`paciente_eventos.py`): o balcão informa e as mensagens da PESSOA param na hora; o
  gestor confirma ("Confirmar falecimento") em até 5 dias úteis; sem confirmação, voltam sozinhas (e
  um novo registro fica com o gestor). `falecido` e `data_falecimento` ficam só leitura: só os botões
  do gestor marcam e desfazem — "Registrar falecimento" (a data e a certidão, registra e confirma de
  uma vez), "Confirmar falecimento", "Não é falecimento" e "Desfazer o falecimento".
  `res.partner._gz_recebe_mensagens()` — todo canal de envio ao associado pergunta antes de mandar.
- **CPF completado** (Q5): `_gz_completar_cpf` com a foto do documento, sem aditivo; o índice único
  dos CPFs completados (`gz_cpf_completado_em`) segura duas completações simultâneas do mesmo CPF.

## 19.0.84.12.0 — 2026-10-22 (fw2b.1 e fw2b.2: o código de acesso do app quando os dois canais falham)

PATCH (sem migração). O código de ACESSO do app que não saiu na hora por nenhum canal: o código
continua valendo (fw2b.1; o fw2b o apagava) e o e-mail FICA na fila do Odoo, para sair quando o
servidor de e-mail voltar (fw2b.2; o fw2b.1 ainda o apagava, e o código não chegava a ninguém). Se a
fila só sair depois dos 10 minutos, o e-mail chega com um código vencido — ele diz a validade, a
conferência recusa o código vencido e o paciente pede outro (aceito e documentado). O código do
ACEITE do contrato não muda: os dois falharam lá, a recepção vê na hora e o e-mail sai da fila.

## 19.0.84.11.0 — 2026-10-22 (FW2b: o código do aceite e o de acesso pelos dois canais)

MINOR (campos novos; sem migração). Decisão do dono: "o código da assinatura tem SEMPRE que ser enviado
por e-mail também".
- **Código do aceite do contrato** (assistente "Registrar aceite"): o MESMO código pelo e-mail do
  cadastro do titular (primeiro, na hora) e pelo WhatsApp (espera curta e disjuntor). O assistente mostra
  por onde chegou ("Código enviado ao WhatsApp ****0077 e ao e-mail a•••@gmail.com.", ou que o
  WhatsApp está indisponível e o código foi só para o e-mail). Os dois falharam: a frase honesta e o
  código não vale. Duplo clique = um código; teto de 5 códigos por contrato por dia. O aceite pelo
  código que chegou só por e-mail fica como "Código por e-mail (o WhatsApp não aceitou o envio)"; a
  evidência traz o resultado de cada canal, com celular e e-mail mascarados.
- **Código de acesso do app:** o e-mail do cadastro primeiro e na hora, depois o WhatsApp com espera
  curta e disjuntor (antes: WhatsApp 15 s e, só se falhasse, o e-mail). Continua sem opt-out e sem o
  teto da hora (transacional) e com a resposta neutra; `codigo_canais` guarda o resultado de cada canal;
  os dois falharam na hora: ver 19.0.84.12.0.
- E-mail de usuário do sistema que não é a pessoa nunca recebe o código. As peças da FW2
  (`gz.sign.codigo.canal`) são usadas quando instaladas (ligação suave, sem dependência nova).

## 19.0.84.10.0 — 2026-10-22 (FW1: modo restrito do WhatsApp)

MINOR. FW1 — o código de acesso do paciente leva a marca de código (`gz_wa_codigo`) e sai também no modo
restrito do WhatsApp. Sem migração.

## 19.0.84.9.0 — 2026-10-22 (R4c: "só um titular por UC" — o texto)

PATCH (só o texto da recusa). Regra do dono: na troca de UC pelo aditivo (pedido de assinatura e
efeito), a UC de outra família em qualquer convênio/unidade é recusada com "Esta UC já tem um titular
ativo. Se a pessoa anterior se mudou (casa alugada, por exemplo), ela precisa cancelar o contrato dela
para liberar a UC para um novo titular. Fale com o gestor." **O modelo continua permitindo dois
titulares na mesma UC** (nenhuma restrição no vínculo; só o alerta da conferência do autoatendimento,
no mesmo convênio) — não mudou aqui (consultar o coordenador).

## 19.0.84.8.0 — 2026-10-22 (R4b: UC de outra família em qualquer convênio)

MINOR (só código; sem migração). Mesmo custo do `-u gz_clinica` (15 dependentes recarregados).

- **R4-B1** (auditoria de segurança do r4; decisão do conselho): `gz_uc_em_outra_familia(numero,
  qualquer_convenio=False)`; a troca de UC pelo aditivo (`_gz_aditivo_conferir_uc`, chamada ao criar o
  pedido de assinatura e no efeito) usa `qualquer_convenio=True`: UC de família ativa (ou aguardando)
  em OUTRO convênio ou unidade também é recusada, com "Esta UC precisa do gestor. Fale com ele." (sem
  dizer de quem é). A busca é SQL que só conta. O gestor resolve o caso legítimo no Odoo.

## 19.0.84.7.0 — 2026-10-22 (FR4: troca de UC pelo aditivo)

MINOR. Sem migração e sem coluna nova (só código). **Custo do `-u gz_clinica`:** o mesmo da
19.0.84.6.0 — recarrega os 15 módulos da suíte que dependem dele; nenhum dado muda.

- **`gz_aplicar_aditivo`** aceita o bloco `uc` ({"de", "para"}): a família INTEIRA (titular,
  dependentes ativos e os que aguardam aprovação) passa para a UC nova de uma vez
  (`numero_identificacao` e `uc_id` — a UC da lista importada da cooperativa, se houver; nunca a
  antiga), pelo caminho de gravação de sistema (`gz_transferencia`): **sem multa, sem readesão,
  sem evento de saída/entrada, sem reiniciar a permanência nem o prazo de uso** (A4). As linhas da
  família ficam travadas durante a troca (a remessa que chega junto espera; passado o tempo, a
  troca desiste sem gravar nada). O evento "Aditivo ao contrato" diz "UC X → Y".
- **`gz_uc_em_outra_familia(numero)`** (`@api.private`): os vínculos de OUTRA família (ativos ou
  aguardando aprovação) com a UC, pelos dígitos, no mesmo convênio. A troca para a UC de outra
  família é recusada, e também a troca cujo "de" já não é a UC do contrato.
- Testes: `tests/test_fr4_troca_uc.py` (tag `gz_up_fr4`).

## 19.0.84.6.0 — 2026-10-22 (FR3: aditivo ao contrato)

MINOR. Sem migração (uma opção nova num Selection; nenhuma coluna). **Custo do `-u gz_clinica`:**
recarrega os 15 módulos da suíte que dependem dele (gz_clinica_adesao, gz_clinica_adesao_mcp,
gz_clinica_automation, gz_clinica_caixa, gz_clinica_comissao, gz_clinica_google,
gz_clinica_recepcao, gz_clinica_repasse, gz_clinica_repasse_rh, gz_clinica_whatsapp,
gz_contratos_clinica, gz_contratos_clinica_mcp, gz_mcp_clinica, gz_perfil_acesso,
gz_portal_recepcao); nenhum dado muda.

- **`gz.clinica.paciente.convenio.gz_aplicar_aditivo(dados, evidencia)`** (`@api.private`;
  `models/aditivo.py`): o efeito do termo aditivo ASSINADO (D-R4). Grava no titular só nome,
  nascimento, sexo, e-mail e endereço (`CAMPOS_TITULAR_ADITIVO`) e, nos dependentes da MESMA
  família (`_gz_vinculos_familia`), nome, nascimento, CPF e filiação
  (`CAMPOS_DEPENDENTE_ADITIVO`). **Não muda** plano, permanência, multa, data de adesão nem o aceite
  do contrato (A4). Só o papel da recepção/administração e titular ativo; grava o evento novo
  "Aditivo ao contrato" (`gz.clinica.vinculo.evento`, tipo `aditivo`) e uma nota no titular.
- Testes: `tests/test_fr3_aditivo.py` (tag `gz_up_fr3`).

## 19.0.84.5.0 — 2026-10-20 (pacote 2010c)

MINOR. Sem migração.


### FL1 — "Nome dos pais obrigatório" por unidade (20/10/2026)

- **Chave nova** `res.company.gz_filiacao_obrigatoria` ("Nome dos pais obrigatório"), em Definições ›
  Clínica › Geral (o autoatendimento a mostra também em Contratos). **Padrão desligado** em todas as
  unidades, inclusive as que já existem (a coluna nova nasce vazia = desligada; sem migração).
- **Ligada** = como a 1910b: o vínculo de dependente que fica ativo pela primeira vez exige o nome da
  mãe e o do pai (ficha, vínculo direto, RPC, importação, solicitação do portal).
- **Desligada**: o dependente novo entra sem os nomes; os campos continuam na ficha (marcador "Em
  branco: Não informado no termo") e o Anexo I imprime "Não informado". Preenchidos, valem as mesmas
  regras de texto. O "Aguardando aprovação" continua só do sistema, com a chave ligada ou não.
- **Quem decide** é a unidade do vínculo: a "Filial que atende" do convênio; sem ela, a empresa do
  paciente; sem ela, a empresa ativa de quem grava (`_gz_empresa_da_filiacao`).
- Testes da filiação da 1910b (`test_ff1_filiacao`, `test_ff2_vinculo_filiacao`,
  `test_ff3_marcas_filiacao`) ligam a chave no `setUpClass` (patch da FL1).

### FJ1 — a ficha abre para todo perfil (20/10/2026, pacote 2010c)

**Defeito (OBS-i1-1).** A ficha do contato (paciente, convênio, PJ, contato comum) não abria para quem não lê
algum modelo mostrado nela: "Access Error — Failed to read field …". Médico, dentista e enfermagem esbarravam nas
abas do convênio (coparticipações, benefícios, planos) e no histórico do contrato; a Configuração da Clínica, a
secretária da unidade e qualquer usuário interno sem papel na clínica, nos contadores da caixa de botões
(consultas, prescrições, exames, agendamentos, termos, autorizações, indicações). Faltava teste que abrisse a ficha
como o navegador, perfil por perfil.

**Correção (sem ampliar acesso).** `groups=` nos nós da ficha com os grupos que já leem cada modelo no
`ir.model.access.csv` (`paciente_views.xml`, `paciente_botoes_views.xml`, `plano_comercial_views.xml`,
`referral_views.xml`): o Odoo tira o nó do arch de quem não lê; nenhum ACL, regra ou grupo mudou. O
"Profissional" da PJ (`gz_addons` 19.0.22.2.0) foi corrigido no módulo dono.

**Teste:** `tests/test_fj1_ficha_por_perfil.py` + a ferramenta `tests/ficha_por_perfil.py` (`get_views` +
`web_read` com os campos do arch, listando todos os que quebram), etiqueta `gz_up_fj1`: oito perfis × quatro fichas,
a consulta, o pedido do autoatendimento e a secretária (quando o `gz_clinica_adesao` está instalado). Falha contra a
19.0.84.4.0.

**Mudanças que a equipe vai notar:** médico, dentista e enfermagem abrem a ficha de qualquer contato (sem as abas de
coparticipação, benefícios, planos e o histórico do contrato, que não leem); quem não é da clínica abre contatos sem
os botões clínicos.

### FJ2 — captura de foto: sem espelho, câmera lembrada, Full HD e o quadro mais nítido (20/10/2026)

Na ação "Capturar foto" (ficha do paciente e do profissional, `gz_clinica.captura_foto`):

- **A foto nunca é gravada espelhada.** O "Espelhar" virou "Espelhar a prévia": espelha só a imagem
  ao vivo; a prévia depois do clique e o arquivo salvo são o que a câmera vê (antes, com o espelho
  ligado — o padrão —, a foto saía invertida no cadastro).
- **A câmera escolhida fica lembrada** naquele navegador (armazenamento local, sempre protegido:
  sem ele, segue a câmera padrão). Se a câmera lembrada não está mais ligada, aparece o aviso "A
  câmera usada da última vez não foi encontrada. Usando a câmera padrão."
- **Maior resolução**: pede Full HD também com a câmera escolhida na lista (antes, ao escolher a
  câmera, ela abria em 640×480).
- **O quadro mais nítido**: os últimos 8 quadros (~0,8 s) ficam guardados no aparelho e, no clique
  (ou no fim do timer), fica o mais nítido (variância do Laplaciano numa cópia reduzida) — não o do
  instante do clique, que costuma sair tremido. Com `ImageCapture.takePhoto()` no navegador, a foto
  em resolução cheia da câmera entra na disputa; sem suporte, ou se falhar, fica o quadro do vídeo.
  Os limites são constantes nomeadas em `static/src/js/captura_foto/captura_util.js`; nada sai do
  aparelho, nenhuma biblioteca de fora.
- **HEIC do iPhone** no "Enviar arquivo": a frase que diz o que fazer, em vez de "não foi possível
  ler".
- Testes Hoot em `static/tests/captura_foto.test.js` (bundle `web.assets_unit_tests`): quadro
  nítido escolhido, gravação não espelhada, câmera lembrada (e a que sumiu), `takePhoto` usado quando
  existe. Rodam pelo `gz_clinica_adesao/tests/test_fj2_captura_hoot.py` (`gz_up_fj2`).

### FK1 — câmera guiada: núcleo único (rosto, documento e fatura) e a ação interna (20/10/2026)

Fase 2 do prompt do dono, no Odoo 19. **Sem tela de configuração nova**; os limites são constantes
nomeadas com o porquê.

- **Núcleo JS puro** em `static/src/js/camera_guiada/` (não depende do Odoo; a lógica do
  `captura_util.js` da FJ2 foi para ele, e o arquivo ficou só como fachada com os nomes da FJ2): `abrirCameraGuiada(elemento, {modo, operador, aoCapturar, aoErro, aoAviso})`,
  documentado no topo de `camera_guiada.js`. Bundle próprio `gz_clinica.camera_guiada` (JS + CSS),
  incluído no `web.assets_backend`; o site inclui o mesmo bundle no `web.assets_frontend`.
- **Três modos** com moldura e checagem ao vivo: **rosto** (oval; rosto detectado, centralizado,
  do tamanho certo, olhos abertos, luz, sem tremor; grava 1080×1080), **documento** (retângulo no
  formato da CNH/CIN; dentro da moldura, nitidez, luz, sem reflexo forte; grava o recorte da
  moldura, 1600–2048 px) e **fatura** (retângulo em pé, A4; página inteira, nitidez, luz; mesmo
  recorte). Documento e fatura sem IA: variância do Laplaciano, histograma, área estourada e
  bordas simples nas linhas da moldura.
- **Mensagens na hora**, conforme quem opera — balcão: "Peça ao paciente para olhar para a câmera",
  "O paciente está de olhos fechados", "Peça ao paciente para se aproximar", "Mais luz", "Segure
  firme", "Encaixe o documento na moldura"…; autoatendimento: "Aproxime o rosto", "Abra os olhos"…
  Documento borrado por 4 s: "Aproxime o documento da câmera ou use uma câmera de documentos."
- **Captura automática** quando tudo fica verde por 1 s (de preferência um quadro que estava
  verde); "Tirar foto" e o timer de 3 s continuam. Vibração curta no celular.
- **Rosto e olhos no aparelho**: MediaPipe Face Landmarker **0.10.35** vendorizado em
  `static/lib/mediapipe/` (Apache 2.0; LICENSE e README com origem e sha256; ~14,7 MiB), carregado
  só ao abrir o modo rosto, do próprio Odoo (nunca de CDN). A 1.x foi descartada porque envia
  métricas de uso ao Google. Olho aberto pela razão de aspecto do olho (EAR). Sem o modelo, o modo
  rosto avisa e fica no botão manual.
- **Câmera**: maior resolução do modo (Full HD no rosto, até 4K no documento/fatura); frontal no
  rosto e traseira no documento/fatura quando não há câmera lembrada; lista por nome e botão
  "Trocar câmera"; **lembrada por modo** (o documento e a fatura se emprestam; a chave da FJ2 vale
  para o rosto); a lembrada que sumiu → aviso e a do modo. **Nada gravado espelhado**: a prévia ao
  vivo só espelha no rosto (o botão "Espelhar a prévia" saiu: o espelho é decidido pelo modo).
- **Ação `gz_clinica.captura_foto`** usa o núcleo e ganhou o contrato de parâmetros
  `{res_model, res_id, field, modo: 'rosto'|'documento'|'fatura' (padrão 'rosto'), metodo?}`. Sem
  `metodo`, grava como antes (`orm.write`, que respeita o acesso). Com `metodo`, chama
  `orm.call(res_model, metodo, [res_id], {campo: field, dado: <base64 sem prefixo>})` e nunca escreve
  o campo. As mensagens de erro (permissão, câmera ocupada, HTTPS) e o "Enviar arquivo" continuam;
  no documento e na fatura o "Enviar arquivo" aceita PDF e manda o arquivo original.
- Testes: `static/tests/camera_guiada.test.js` e `captura_foto.test.js` (Hoot) e o tour
  `static/tests/tours/camera_guiada_tour.js` (câmera simulada por `canvas.captureStream()`, duas
  câmeras, MediaPipe de verdade no rosto e detecção injetada para a captura automática), pelo
  `tests/test_fk1_camera_guiada.py` (`gz_up_fk1`).

## 19.0.84.4.0 — 2026-10-20 (pacote 2010b: remessa do titular, botão "Reabrir com justificativa" e evolução do médico)

MINOR. Sem migração (nada gravado muda). Achados da auditoria funcional 2010a (H2-M2, H2-M1, OBS-1)
e da confirmação de segurança da i1 (I1-M1, I1-B1, I1-B2).

### FI1 — a pessoa certa na remessa, o botão que faltava e o rastro na ficha (20/10/2026)

- **Remessa da cooperativa: a linha é da pessoa certa da UC (H2-M2).** A conciliação casava a
  linha com o primeiro vínculo da UC pela ordem (`limit=1`, `ativo desc, id desc`) — numa família,
  o dependente mais novo. A linha CANCELADO do titular tirava só esse dependente, e o titular que a
  cooperativa cancelou (quem autoriza o desconto na fatura) continuava ativo, sem multa nem termo.
  Agora (`_gz_vinculo_da_uc`), dentro da UC, o vínculo é o da pessoa com o CPF da linha (só os
  dígitos); sem CPF, ou sem ninguém com ele na UC, o TITULAR — filtro explícito, nunca a ordem.
  "Desativar convênio" na linha do titular segue o caminho de sempre: cancelamento do contrato,
  multa conforme o plano, termo de cancelamento, dependentes saem junto. A linha de um dependente
  continua tirando só ele. A tela da remessa mostra na linha a pessoa encontrada, e a confirmação
  do botão avisa que, se for o titular, a família sai junto.
- **"Reabrir com justificativa" no cabeçalho da consulta finalizada (H2-M1).** O assistente
  (`gz.clinica.consulta.reabrir.wizard`) existia, mas nenhuma tela o chamava. O botão aparece só
  com a consulta finalizada e só para quem o assistente aceita (Administrador da Clínica e o
  administrador do sistema — o ACL de sempre, não ampliado). O aviso vermelho da consulta
  finalizada e as recusas (editar o prontuário, "Reabrir" de cancelada/falta) citam o nome exato
  do botão.
- **O médico e o dentista sem "Criação de contatos" registram o atendimento (OBS-1).** O rastro na
  ficha do paciente ("Prontuário atualizado", "Relato editado", receita, exame e resultado,
  atestado, odontograma, plano de tratamento; e o "Convênio desativado" da remessa, que o
  Administrador da Clínica confere) era postado como o próprio usuário, e o `mail` exige
  escrita no contato para postar: quem não tinha `base.group_partner_manager` recebia "Acesso
  negado" e não gravava a evolução (nem emitia a receita). Agora `models/gz_rastro.py`
  (`registrar_na_ficha`) confere o acesso ao documento clínico que a pessoa acabou de gravar e
  posta em `sudo`, com o autor = o usuário; a mensagem continua registro clínico protegido, e a
  ficha do paciente continua fechada para quem não a edita.

### FI2 — o rastro confere o paciente, a remessa não casa CPF desconhecido e o documento é do paciente da consulta (20/10/2026)

- **O rastro na ficha confere o PACIENTE antes do `sudo` (I1-M1).** `registrar_na_ficha` conferia
  só o documento clínico: o médico da unidade A emitia receita, exame ou atestado para um paciente
  que só existe na unidade B (que ele nem lê), e a nota clínica — que ninguém apaga — entrava na
  ficha dele. Agora o paciente também é conferido (leitura, no ambiente de quem gravou); quem não o
  lê recebe "Acesso negado" e o documento não é gravado. Vale para os 8 pontos que usam o rastro
  (consulta, receita, exame, atestado, odontograma, plano, linha do plano e remessa).
- **Remessa: CPF que não é de ninguém da UC não cai no titular (I1-B1).** Só a linha SEM CPF vai
  para o titular. Com CPF que não casa ninguém da UC (o dependente menor sem CPF no cadastro, um
  erro da cooperativa), a linha fica "No relatório, sem cadastro na clínica" — a divergência de
  sempre, sem o botão "Desativar convênio" — para a recepção conferir; e o CPF não é procurado em
  outra família. UC que ninguém tem continua procurando a pessoa pelo CPF, como antes.
- **Receita, exame e atestado são do paciente da consulta (I1-B2).** A consulta do paciente X
  aceitava um documento em nome de Y (e o rastro ia para a ficha de Y). Agora o paciente do
  documento tem de ser o da consulta (ou o documento fica sem consulta). A consulta de outro
  médico continua valendo: substituição e plantão.

## 19.0.84.3.0 — 2026-10-20 (pacote 2010a: as marcas de fluxo são a sentinela do servidor em toda a clínica)

MINOR. Sem migração (nada gravado muda: a sentinela só existe na memória do processo). Esta versão
leva também o que a FF3, a FF3b e a FF3c fizeram depois da 1910b (seções abaixo): a 1910b foi
instalada com o código da `f2`, sem elas.

### FH1 — as outras marcas de fluxo da clínica (20/10/2026)

A FF3c fechou a classe F2-M1 (chave de contexto forjada por RPC desliga regra) no vínculo, nos
termos e no aceite. As outras chaves da mesma classe eram lidas do contexto da chamada — que numa
RPC é do cliente —, e qualquer perfil com acesso ao registro desligava a regra mandando a chave com
`True`. Agora todas valem só com a sentinela do servidor (`models/gz_marcas.py`, `MARCA`):
os caminhos do sistema marcam com ela, e quem confere usa `gz_marca(env, chave)`.

- **`gz_expurgo_retencao` (prontuário, CFM 1.821).** Com a chave forjada, a recepção, a enfermagem,
  o médico, o gestor, quem configura e o administrador APAGAVAM ou SUBSTITUÍAM o PDF anexado no prontuário (o laudo,
  o termo digitalizado); todos os perfis alteravam o termo de consentimento assinado (o
  administrador também o apagava); médico, dentista, gestor e administrador apagavam doença e vacina
  do histórico de saúde. Agora só a rotina de retenção abre a válvula. O registro de acesso pela API
  (`gz.clinica.api.auditoria`) já era protegido pelo ACL (ninguém apaga) e ficou com a mesma regra.
- **`gz_recompute_interno` (consulta finalizada e agenda).** Com a chave, a recepção, a enfermagem,
  o médico, o gestor e o administrador REABRIAM a consulta finalizada gravando o estado (e depois o
  prontuário era reescrito sem motivo e sem a versão anterior); médico, dentista, gestor e
  administrador alteravam a solicitação de exame, a receita (e os itens) e o atestado da consulta
  finalizada; recepção, médico, gestor e administrador agendavam no passado e na ausência do
  profissional. Os caminhos do sistema (a ligação da cópia na agenda, a operação diária que cancela
  pela clínica quando o profissional se ausenta, o recálculo do campo odontológico, a migração
  19.0.84.0.0) marcam com a sentinela.
- **`gz_reabertura_autorizada`.** A reabertura só pelo assistente "Reabrir consulta" (motivo com 15+
  caracteres, versão do prontuário guardada, registro de quem reabriu): a chave forjada não reabre.
- **`gz_plano_sem_versao`** (quem configura mudava a regra de um plano com associados e criava prazo
  nele), **`gz_espelhando_competencia`** (o gestor gravava a competência na UC sem ela entrar no
  histórico), **`gz_reajuste`** (recepção e gestor mudavam a mensalidade de um convênio com famílias
  sem "Programar reajuste"; o administrador do sistema continua podendo, como antes) e
  **`gz_espelho_interno`** (o médico remarcava ou apagava a cópia da consulta na própria agenda):
  todos fechados. **`gz_evento_sistema`** (histórico do contrato): o ACL já não deixa ninguém
  gravar; a regra ficou igual às outras (defesa a mais).
- **Ficam dados do contexto** (não desligam regra): `gz_registro_clinico` (marca a mensagem como
  registro clínico — só protege; o `gz_clinica_whatsapp` continua marcando com `True`), `gz_motivo`,
  `gz_motivo_cancelamento` e os de tela (`gz_canal`, `gz_consulta_id`, …).
- Testes: `tests/test_fh1_marcas_clinica.py` (`gz_up_fh1`), um subteste por perfil da clínica; os
  testes que montam dados pelo caminho do sistema marcam com `tests/comum.py: marca_do_servidor()`.

### FH2 — a mensagem clínica não se desmarca; o recálculo da consulta é privado (20/10/2026)

- **Registro de atendimento no chatter (`models/mail_message_clinico.py`).** A marca "Registro
  clínico" (`gz_clinico`) era só leitura na tela: o AUTOR da mensagem (recepção, enfermagem, médico,
  dentista, gestor, quem configura, administrador — medido) a desmarcava por RPC e, depois, o lápis
  do chatter reescrevia o registro ("SpO2 50%" → "100%"). E sem nem desmarcar, por RPC, o autor
  trocava o assunto e os anexos da mensagem na ficha do paciente, e o corpo da mensagem da
  CONSULTA; quem grava a consulta (recepção, enfermagem, médico, gestor, quem configura,
  administrador) a apagava. Agora, fora do servidor, a mensagem clínica não se desmarca, não muda
  de corpo, assunto nem anexos e não se apaga. O recado comum da recepção continua editável. O
  caminho do sistema (a edição nativa depois da trava, o apagar do documento inteiro) segue em
  `sudo`, como antes. No `create`, o "não clínico" mandado pelo cliente continua não vencendo o
  modelo/contexto do atendimento.
- **`gz.clinica.consulta.action_recompute_is_odontologica` é `@api.private`.** Qualquer interno o
  chamava pela `/web/dataset/call_kw` e recalculava todas as consultas. A carga do módulo
  (`data/recompute_data.xml`) continua chamando.
- Testes: `tests/test_fh2_mensagem_e_recompute.py` (`gz_up_fh2`).

### FH3 — a mensagem clínica em lista branca e o anexo dela protegido (20/10/2026)

Achados H2-M1, H2-B2 e H2-B1 da auditoria de segurança 2010a (`auditoria_adesao_1610a.md`). Sem
migração (nada gravado muda).

- **H2-M1 + H2-B2 — fora do servidor, a mensagem clínica só aceita a lista branca
  (`models/mail_message_clinico.py`, `CAMPOS_LIVRES`).** A FH2 travou desmarcar, corpo, assunto,
  anexos e apagar; o resto se regravava por RPC: o autor (os 7 perfis) mudava a data (retrodatar a
  anotação), o autor (atribuí-la a outro profissional), o remetente, "interno" e os destinatários;
  quem grava a ficha ou a consulta mudava a data e o autor da mensagem do médico; e o administrador
  do sistema movia a mensagem da consulta para outro documento ou a soltava dela. Agora o `write`
  fora de `sudo` numa mensagem clínica aceita só a estrela (`starred_partner_ids`) e o fixar
  (`pinned_at`) — o que o uso normal grava na própria mensagem, conferido no `mail` do Odoo 19;
  reagir e marcar como lida gravam outros modelos e continuam. Vale para todos, inclusive o
  administrador. O servidor (`sudo`: a correção pelo chatter, a mesclagem de contatos, o apagar do
  documento inteiro) segue como antes; o recado comum segue livre.
- **H2-B1 — o anexo da mensagem clínica é anexo de prontuário (`models/prontuario_inviolavel.py`).**
  Na ficha do paciente o anexo fica com `res_model = res.partner`, fora dos modelos clínicos: a
  recepção e o gestor trocavam o PDF e o apagavam (também pelo chatter, que apaga em `sudo`).
  Agora trocar e apagar exigem a válvula do expurgo (a sentinela), como o anexo da consulta; mudar
  de registro, só o servidor (a mesclagem de contatos leva a mensagem e o anexo juntos).
- Testes: `tests/test_fh3_mensagem_lista_branca.py` (`gz_up_fh3`).

### FF3 — marcas de fluxo só do servidor e a filiação em todo caminho (19/10/2026; depois da 1910b)

Correções da confirmação de segurança da f2 (`auditoria_adesao_1610a.md`, "Confirmação de segurança
(f2)": F2-M1, F2-B1 a F2-B4, F2-I1). Sem migração (nada a converter).

- **F2-M1 — as marcas de fluxo só valem no servidor.** `gz_transferencia` (o caminho de gravação de
  sistema: pula o retroativo, as travas de pessoa, convênio e titularidade, os eventos de entrada e
  saída, a multa e a readesão) e `gz_cancelamento_registrado` (pula a multa) eram lidas do
  CONTEXTO, que numa RPC é do cliente: a recepção desligava um titular por `call_kw` com a marca e a
  família saía sem evento, sem multa e sem termo; virava dependente, trocava a pessoa e criava
  titular sem a adesão. Agora a marca só vale em `sudo` (`_gz_marca`), e fora do `sudo` ela é
  TIRADA do contexto na entrada do `create`/`write` do vínculo (`_gz_sem_marcas_do_cliente`) — as
  gravações que o servidor faz depois em `sudo` (a cascata da família) levam o contexto de quem
  chamou. Os chamadores de dentro já gravavam em `sudo`; passaram a gravar em `sudo`, DEPOIS de
  conferir o acesso ao vínculo: `gz_cancelar_contrato` (assistente "Cancelar contrato" e remessa;
  sem isso a multa sairia em dobro) e o botão da remessa que desliga o dependente cancelado
  (`gz_origem="remessa"`, sem termo; o botão confere antes a escrita na linha — só o gestor — e no
  vínculo, e passa a constar das exceções da varredura de RPC, `tests/test_rpc_privado.py`).
- **F2-B1 — "Aguardando aprovação" só pelo sistema.** Marcar fora do `sudo` é recusado — no
  `create` (também pelo padrão do contexto ou do `ir.default` do próprio usuário) e no `write` —, e
  o "aguardando" deixou de livrar quem liga pela recepção (marcar e ligar em duas gravações deixava
  o dependente entrar sem os nomes). A aprovação do pedido (em `sudo`) continua aprovando o pedido
  de antes sem os nomes.
- **F2-B2 — a pessoa que passa a ser dependente ativa, por qualquer caminho.** A filiação é pedida
  também quando um vínculo ATIVO vira dependente (o titular de antes do histórico, pela coluna
  "Titularidade" da ficha) e quando um dependente ativo troca de pessoa (vale para a pessoa nova).
  "Já esteve na família" passa a ser o histórico DESTA pessoa NESTE vínculo (inclusão ou saída):
  o histórico de quem estava antes no vínculo não serve a quem entra. Continuam livres: mudar de
  família, corrigir a UC, religar quem já esteve no vínculo, a transferência.
- **F2-B3 — solicitação "convênio" do portal.** A aprovação pela recepção religava em `sudo` o
  vínculo escolhido pelo titular; agora a mesma regra da filiação corre antes, no ambiente de quem
  aprova: o dependente que nunca esteve na família não entra sem os dois nomes.
- **F2-B4 / F2-I1 — a regra de texto dos nomes.** O surrogate solto (categoria Cs, ex. U+D800, que
  chega pelo JSON) é controle: recusado com a frase de sempre, sem ecoar o valor — antes o INSERT
  caía (erro 500). O uso privado (Co) sai junto com a formatação, e o texto fica na forma composta
  do Unicode (NFC). Vale para a ficha, a RPC e o autoatendimento (nome do dependente e filiação).
- Testes: `tests/test_ff3_marcas_filiacao.py` (`gz_up_ff3`); o `test_aguardando_aprovacao_ativa_sem_os_nomes`
  da FF2 passa a esperar a recusa quando é uma pessoa que liga.

### FF3b — o aceite do contrato não se regrava por RPC (19/10/2026; depois da 1910b)

Pendência da FF3, a mesma classe da F2-M1 (`decisao_f3b.md`). Sem migração.

- A marca `gz_aceite_interno` (a que libera gravar o aceite do contrato: estado, data, meio,
  evidência, termo anexado) só vale em `sudo`. Ela vinha do contexto, que numa RPC é do cliente: a
  recepção regravava o aceite — de volta a "pendente" (e sem aceite a multa não é cobrada) ou
  "aceito" sem prova. Os dois caminhos próprios (`gz_registrar_aceite`, `gz_aceite_reabrir`) já
  gravavam em `sudo` depois de conferir o papel; nenhum outro chamador na suíte.
- **Continua:** assinatura eletrônica, código por WhatsApp, termo presencial, a readesão e a
  transferência (que reabrem o aceite).
- Testes: `tests/test_ff3b_aceite_interno.py` (`gz_up_ff3b`).

### FF3c — as marcas de fluxo são a sentinela do servidor (19/10/2026; depois da 1910b)

Pendências A–D da FF3b (`decisao_f3c.md`), a classe da F2-M1 por outra porta: um BOTÃO que eleva a
`sudo` ("Cancelar contrato", a remessa "Desativar carteirinha", a aprovação da solicitação
"convênio" do portal) levava junto o contexto de quem apertou, e a marca forjada chegava com `su`.
Sem migração.

- **Novo `models/gz_marcas.py`** (Python puro, sem modelo): `MARCA`, o valor que só o servidor põe
  numa marca de fluxo (um objeto que o JSON ou o XML-RPC de uma requisição não produz), e
  `gz_marca(env, chave)`, que confere por identidade (`is MARCA`). O ajudante da carga de módulo
  (`gz_na_carga_do_modulo`: `install_mode` só para o usuário do sistema) veio do
  `gz_clinica_adesao` para cá — os termos usam a mesma regra.
- As marcas `gz_transferencia`, `gz_cancelamento_registrado`, `gz_aceite_interno` (com `sudo`, como
  antes), `gz_adesao_nova` e `gz_arquivar_pelo_vinculo` só valem com a sentinela; a da remessa
  passou a ser `gz_remessa` (era `gz_origem="remessa"`). `True` ou qualquer outro valor que o
  cliente mande na mesma chave não vale em caminho nenhum: cancelar o contrato, a remessa e a
  aprovação da solicitação registram a saída/entrada no histórico e passam pelas regras do plano;
  arquivar o paciente com convênio ativo continua recusado; o rótulo da adesão não muda.
- A limpeza da marca forjada na entrada do vínculo (FF3, `_gz_sem_marcas_do_cliente`) saiu: o valor
  do cliente já não vale em nenhuma gravação, nem na cascata da família.
- **Aceite no `create`:** o vínculo nasce sem aceite — criar com os campos do aceite (no `vals` ou
  pelo padrão: `default_` do contexto, `ir.default`) fora dos meios próprios é recusado, com a
  mesma mensagem do `write`.
- `gz_motivo` (texto do motivo) e `gz_registro_clinico` (marca a mensagem como registro clínico —
  só protege) continuam dados do contexto: não desligam regra.
- Testes: `tests/test_ff3c_marcas_sentinela.py` (`gz_up_ff3c`); os testes que montam dados pelo
  caminho do sistema marcam com `tests/comum.py: marca_do_servidor()`.

## 19.0.84.2.0 — 2026-10-19 (entrega 1910b, tarefa FF1: nome da mãe e nome do pai)

MINOR. Sem migração (campos novos, vazios para quem já existe).

### O que muda para quem usa

- **Ficha do paciente: "Nome da mãe" e "Nome do pai"** (`gz_nome_mae`, `gz_nome_pai`), nos dados
  pessoais, logo abaixo do sexo. Valem para qualquer paciente, mas só são PEDIDOS para dependente.
- **Balcão: dependente novo só entra com os dois.** A linha nova de dependente na aba Convênio da
  ficha (paciente novo, ou paciente que já existia e entra agora numa família) é recusada sem os dois
  nomes, antes de gravar: "Para incluir Fulano como dependente, preencha…". Quem não tem o dado
  escreve o que for o caso (ex.: "Não declarado"). Dependente que JÁ existe não é bloqueado: a ficha
  e o vínculo se editam, desligar/religar e mudar de família não pedem os nomes; a recepção completa
  quando puder.
- **Regra de texto** (a mesma do autoatendimento): espaços aparados, sem números, até 120 letras.
- **LGPD**: sem rastreamento no histórico do contato e só para usuário interno (`groups`
  `base.group_user`): o portal e o usuário público não leem; quem lê pelo site é o código, em `sudo`.
- A primitiva comum de inclusão (`_gz_incluir_dependentes`) leva `nome_mae`/`nome_pai` ao cadastro
  com os outros dados (quem chama decide se é obrigatório).

### FF2 — a filiação conferida no vínculo (19/10/2026; mesma versão, a 1910b não saiu)

Correções da auditoria funcional da f1 (`auditoria_funcional_1710b.md`, "Auditoria da 1910b"). Sem
migração (nada a converter).

- **F1-B1 — a trava mora no vínculo, não no comando da ficha.** Antes, "linha de dependente criada
  DESLIGADA e religada depois" e o vínculo gravado direto no modelo (RPC, importação) entravam ATIVOS
  na família sem os dois nomes. Agora `gz.clinica.paciente.convenio` confere no `create` e no
  `write`, antes do INSERT e antes das regras do plano e do termo (como a titularidade): o vínculo de
  DEPENDENTE que fica ATIVO pela primeira vez — sem inclusão nem saída no histórico do vínculo
  (`gz.clinica.vinculo.evento`) — exige "Nome da mãe" e "Nome do pai" no cadastro. A mensagem é a
  mesma de antes ("Para incluir Fulano como dependente, preencha…"), de uma função só
  (`res.partner._gz_exigir_filiacao`); a leitura do comando da aba Convênio saiu (a ficha grava o
  cadastro antes das linhas, e a recusa desfaz os dois).
- **Ficam livres:** religar quem já esteve na família (inclusão ou saída no histórico — a saída
  cobre o vínculo anterior ao histórico), mudar de família, a transferência de titularidade e a
  aprovação do autoatendimento (`aguardando_aprovacao`: o pedido de antes da 1910b, já assinado,
  continua aprovável sem os nomes). Marcar "aguardando aprovação" e ligar na mesma gravação não é
  aprovação.
- **Vale para a gravação de pessoa** (tela, RPC, importação, MCP). O código do sistema em `sudo` não
  é barrado aqui — quem chama já conferiu (o site valida a linha; a aprovação; a família que
  recomeça); o portal do `gz_clinica` sozinho continua incluindo só com o nome (decisão 4 da f1).
- O padrão do PRÓPRIO usuário (`ir.default` "Titularidade" = dependente, G1-B1 da auditoria de
  segurança) também é pego: a conferência lê o padrão como o `create` (`default_get`).
- **G1-B2 (auditoria de segurança) — a regra de texto dos nomes** (`filiacao_limpa` /
  `filiacao_problema`, uma só): só TEXTO — dicionário, lista, número ou verdadeiro são recusados
  ("Confira o nome da mãe."), nunca `str()` de objeto; os invisíveis saem antes de contar as 3
  letras — formatação (Cf: U+202E e o bidi, largura zero, BOM, hífen suave), seletores de variação
  e os preenchedores (U+115F, U+1160, U+3164, U+FFA0, U+2800, U+1D159, U+17B4/5, U+034F; viram
  espaço: "ㅤㅤㅤ" fica vazio); o caractere de controle (NUL, BEL, ESC) é recusado com a frase de
  sempre — o NUL não chega mais ao banco (era erro 500). A regra inteira roda ANTES de gravar no
  `create`/`write` do paciente. Nome normal (acentos, apóstrofo, hífen) igual.
- **Gancho** `res.partner._gz_filiacao_onde_informada` (padrão vazio): a frase de onde os nomes já
  foram informados, acrescentada à recusa (o `gz_clinica_adesao` cita o pedido aberto).
- Testes: `tests/test_ff2_vinculo_filiacao.py` (`gz_up_ff2`); os do balcão da FF1 gravam como a
  recepção.

## 19.0.84.1.0 — 2026-10-16 (upgrade do autoatendimento, onda a4: acesso por RPC)

MINOR. Sem migração. Correções da auditoria independente do autoatendimento.

### O que muda para quem usa

- **Vínculo do convênio não é mais lido por portal nem por público**: a ACL de leitura de
  `gz.clinica.paciente.convenio` ganhou grupo (`base.group_user`). Páginas do portal leem em `sudo`
  depois da sessão, como antes.
- **10 modelos clínicos saíram do "Usuário interno"**: consentimento, pré-autorização, versões e
  reaberturas da consulta, lista de espera, frequência, ponto, indicação, resgate e solicitação de
  cadastro passam a exigir um papel da clínica (recepção, enfermagem, médico, dentista ou gestor;
  enfermagem ganhou escrita na lista de espera e no consentimento). Quem não tem papel da clínica —
  a secretária do autoatendimento, **o usuário do token do MCP** — deixa de ler esses modelos: dê ao
  usuário do MCP o papel de que ele precisa.
- **API do contrato fora do RPC** (`@api.private`): registrar e reabrir aceite, calcular multa,
  transferir titularidade, enviar e conferir código do aceite, cancelar contrato. "Assinatura do
  aceite" confere quem altera o vínculo antes do `sudo`. Telas e assistentes continuam iguais.
- Testes: `gz_up_ac5`, `gz_up_inta4`.

### Atualização

O `-u gz_clinica` atualiza também todos os módulos instalados que dependem dele (recepção,
WhatsApp da clínica, automações, repasse, caixa, Google, MCP da clínica, autoatendimento…): o
upgrade leva mais tempo.

### Correções da reauditoria (onda a5, 16/10/2026; mesma versão)

- **53 métodos fora do RPC** (`@api.private`): API do portal e do totem (`gz_portal_*`, código e sessão por token,
  check-in, remarcação, horários), pontos e resgates, vouchers, família do titular, localizar, revisão publicada, links da
  agenda, registros de acesso e da UC, entre outros. Quem chama é Python (controllers depois do token/sessão, outros
  módulos): telas e portal continuam iguais. Antes, por `call_kw`, o portal, a secretária e qualquer interno sem papel
  chegavam a esses métodos em `sudo` — por exemplo, os **sinais vitais de qualquer paciente** pelo id
  (`res.partner.gz_serie_sinais_vitais`, R1).
- Teste-varredura (`tests/test_rpc_privado.py`, `gz_up_ac7`): falha se aparecer método público novo que chega a `sudo` fora
  da lista de exceções justificadas (botões com conferência, catálogos públicos sem dado pessoal).
- Pendências: "Imprimir prontuário" (`action_gz_imprimir_prontuario`) não confere a unidade; "Desativar carteirinha"
  (`action_gz_desativar_carteirinha`) só tem a ACL da remessa.

---

## 19.0.84.0.0 — 2026-10-13 (upgrade clínico)

**MAJOR.** Upgrade dos módulos clínicos decidido em 12/10/2026, conforme o
documento de decisão do administrador do conselho: decisões D1–D19 e
Q1–Q9. Foi executado em quatro ondas:

- **onda 0**: fundação;
- **onda 1**: modelos e regras;
- **onda 2**: entradas, painel, listas e pontes;
- **onda 3**: indicador do MCP e aposentadoria da comissão.

**Quebram contrato:**

- o caixa antigo (`gz.clinica.caixa*`) foi removido;
- `gz_confirmada_paciente` saiu;
- `gz_remarcar` passa a devolver a consulta agendada, que é **outra**
  quando a origem é falta ou cancelada;
- `tipo_visita` passa a ter 6 valores;
- `calendar_event_id` passa de `cascade` para `set null`.

**Continuam valendo:**

- o assistente de cancelamento: `consulta_id`, `motivo`, `observacao` e
  `action_confirmar`;
- `action_confirmar_cancelamento`, com o contexto `gz_motivo_cancelamento`;
- os 4 códigos antigos de motivo de cancelamento;
- `hr.employee.gz_horarios_livres`, agora como adaptador;
- `gz_registrar_confirmacao`, da automação.

### Constantes únicas: `models/gz_selecoes.py`

Um arquivo Python puro, sem modelo, que todos os módulos importam. Ele
guarda as listas de:

- tipos de agendamento;
- canais;
- motivos de cancelamento e quem cancelou (`QUEM_POR_MOTIVO`);
- confirmação e canal da confirmação;
- situação do paciente;
- motivos de contato, separados em operacionais e de relacionamento.

### Agenda única e fuso da filial (T1a)

**Uma busca de conflito: `_gz_conflitos`**

- Usada pelas constraints, pelo onchange, pelo aviso de sala compartilhada
  e pela grade de vagas (portal, app, extensão e MCP).
- Estados livres: só cancelada e falta. A finalizada **ocupa** o horário:
  duas das quatro buscas antigas a liberavam.
- A limpeza da sala conta nos dois sentidos.
- `permite_simultaneo` é respeitado.
- `_verificar_conflitos`, `_gz_conflitos_consultorio` e `_buscar_conflito`
  viram delegação.

**Uma grade de vagas: `gz_horarios_disponiveis`**

- É a mesma para portal, app, extensão, assistente "Escolher horário" e MCP.
- Passo de 30 min.
- Considera feriado e recesso, ausência, sala e limpeza.
- A duração vem do serviço.
- `hr.employee.gz_horarios_livres` vira adaptador. O `tz_nome` é ignorado.

**Fuso da filial em todo cálculo de agenda**

- `res.company._gz_fuso()`, `_gz_hoje()`, `consulta._gz_local()`,
  `_gz_data_local()` e `_gz_para_utc(..., company=)`.
- Saem `env.user.tz` e `context_timestamp` do cálculo. Antes, o usuário em
  UTC e o usuário em São Paulo viam horas diferentes.
- A ausência é avaliada no dia local: a ausência do dia bloqueia a consulta
  das 22h locais.

**Primitivas novas**

- `gz_capacidade_minutos`: faixas − ausências − fechamentos, em datas
  locais inclusivas. Usada pelo painel e pela ocupação.
- `_gz_motivo_sem_vaga`: explica o dia sem agenda (data passada, não
  atende no dia, clínica fechada, ausência). **Não revela** o motivo da
  ausência, como férias ou licença.

**Empresa**

- A consulta sem empresa informada fica na **filial do profissional**.
- A ausência sem empresa fica na do profissional.
- A disponibilidade ganhou `company_id`, com regra multiempresa.

**Formulário**

- "Permitir em dia fechado" (`gz_fechamento_ok`) passa a ser lido pela
  constraint e aparece quando o dia está fechado, com o motivo.
- "Autorizar sala compartilhada" só aparece quando há conflito de sala
  (achado A15).

**Índices novos**

- `(company_id, data_hora)`;
- `(profissional_id, data_hora)`;
- `(paciente_id, company_id, data_hora DESC) WHERE estado='finalizada'`.

### Agenda na tela (T1b)

- **Cor fixa por tipo de agendamento** (`gz_cor_agenda`), com legenda e
  filtro lateral por tipo.
- Filtro lateral por profissional (com foto) e por sala.
- Escalas dia, semana e mês.
- **Hachurado**: agendada sem confirmação. **Riscado**: falta.
- **Feriados e recessos sombreados** (`get_unusual_days`, lendo
  `gz.clinica.fechamento`). O sombreado só aparece quando todas as filiais
  selecionadas fecham.
- **Título "Paciente · Tipo"** no calendário das ações de agenda (chave de
  contexto `gz_agenda_titulo`). O balão não mostra o paciente.
- "Agendar Consulta" abre com o filtro **"Não canceladas"**. Antes abria em
  "Agendadas", e quem fazia check-in sumia da agenda.
- Sai a segunda declaração de `action_consulta_medico`, que citava o
  filtro inexistente `filter_hoje`.

### Tipo de agendamento, canal, especialidade e serviço (T3)

- **`tipo_visita`**: rótulo "Tipo de agendamento", 6 valores (consulta,
  retorno, urgência, encaixe, teleatendimento, sessão de procedimento).
  - Decisão D1: o nome técnico fica.
  - Decisão D1b: `tipo_consulta_id` passa a se chamar **"Serviço"**, e as
    sementes "Retorno" e "Urgência" do serviço não são arquivadas.
- **`is_encaixe` é derivado do tipo** (D1c). É um compute gravado e
  editável, com inverso: as APIs que mandam `is_encaixe=True` continuam
  funcionando. Urgência fora da grade vira encaixe com motivo.
- **`gz_canal`** ("Origem"):
  - o padrão vem do contexto `gz_canal`; sem ele, usuário share é portal e
    os demais, recepção;
  - a lista de espera grava `lista_espera`;
  - o histórico anterior ao upgrade fica vazio ("não informado").
- **`gz_especialidade_id`** é congelada: depende só do profissional, então
  trocar a especialidade dele não reescreve o histórico.
- **`gz_teleatendimento_link`**: o link é da clínica, nunca Google Meet. O
  teleatendimento não ocupa sala, e a sala é limpa.
- **Serviço padrão do profissional** (`gz_tipo_consulta_padrao_id`, na
  ficha):
  - o serviço não informado vem dele; sem ele, do primeiro serviço da área;
  - a consulta do dentista deixa de sair "MED" (achado A10);
  - a grade e a consulta usam o mesmo helper (`_gz_servico_padrao` e
    `_gz_duracao_padrao`).
- **Duração vinda do serviço** (achado A11). Antes, gravar 30 min vendia uma
  vaga de 45 como 30.
- **Retorno reconhecido sozinho**: a consulta criada por qualquer canal
  fecha o retorno pendente do mesmo profissional, com data até o previsto +
  30 dias.
- **"Agendar retorno"** abre com o tipo retorno e o horário de 08:00 local.

### Estados, cancelamento e falta (T2)

**`gz_cancelar(motivo, observacao, canal, quem)`**

- É a **porta única** do cancelamento, e passa pela máquina de estados
  (`_gz_mudar_estado`). Usam essa porta:
  - o assistente;
  - a triagem;
  - o cancelamento pela clínica;
  - `action_confirmar_cancelamento`;
  - o portal, o app, a extensão e o MCP;
  - a rotina de falta.
- Grava os campos novos: `gz_cancelamento_motivo`, `_quem`, `_canal`,
  `_obs`, `gz_cancelado_em` e `gz_cancelamento_antecedencia_h`.
- O histórico é montado com `Markup.format`. Antes, o assistente publicava
  como HTML o que o usuário digitava.
- **Guarda de papel**: recepção, médico, dentista e administrador. **A
  enfermagem não cancela.**
- **"Em atendimento" não se cancela.** Antes, o assistente gravava o estado
  direto.

**Assistente de cancelamento**

- Vira uma tela fina sobre o modelo, com "Quem cancelou" (deduzido do
  motivo) e "Por onde chegou".
- O detalhe é obrigatório no motivo "Outro".

**Falta**

- Só depois do horário. A regra está no modelo (`consulta_estados.validar`)
  e o botão segue `gz_pode_marcar_falta`.
- Uma rotina só: `_cron_gz_marcar_faltas`, de hora em hora, por filial, com
  tolerância e teto de 500 por rodada.
  - O cron diário `cron_marcar_faltas` sai. Ele marcava falta até nas
    filiais com a opção desligada.
  - Na rotina, "avisou que não vem" vencido vira **cancelamento pelo
    paciente**, não falta.
  - Profissional ausente vira cancelamento pela clínica.

**Botões e telas**

- Achado A9: "Marcar falta" só depois do horário e fora de "aguardando
  médico". "Cancelar" só onde a máquina aceita. O mesmo vale na triagem.
- Achado A14: o texto de "Finalizar" deixa de dizer "apenas cancelada".
- Sai a duplicata "Falta automática / Arquivar" das configurações da
  operação diária.
- Mensagem nova para quem tenta cancelar uma falta: o caminho é reabrir e
  depois cancelar.

### Convênio automático, preço pela carteirinha, data local e linha automática (T4)

**Convênio e carteirinha automáticos**

- `convenio_id` e `gz_carteirinha_id` são compute gravado, precompute e
  editável, a partir do **paciente e da data local** da consulta. Valem em
  todo canal: antes eram só onchange de tela, e portal, app, extensão e
  assistente criavam o associado como particular.
- Uma carteirinha válida na data é preenchida sozinha. Com duas ou mais,
  quem atende escolhe. `convenio_id: False` explícito = particular.
- O `depends` é só paciente e data: mudar um vínculo não reescreve
  consultas antigas.

**Preço pela carteirinha**

- `gz_preco_para(..., vinculo=)` e `_gz_vinculo_para_preco` entram nas 3
  sobrescritas e no plano de tratamento, com ordem determinística: o
  vínculo informado e válido, depois o da empresa, depois a adesão mais
  recente.
- O preço segue **a carteirinha da consulta**, não o primeiro vínculo
  criado.
- A **data local** vale no preço (`_gz_aplicar_preco`): 22h30 do último
  dia de vigência usa a regra daquele dia.
- O semáforo de benefício do check-in usa a mesma data e o mesmo vínculo do
  preço.

**Linha automática do serviço** (D6)

- Ao finalizar a consulta, o procedimento do serviço
  (`tipo_consulta.procedimento_id`, que não era lido em lugar nenhum) vira
  uma linha congelada (`gz_automatica`).
- É idempotente por procedimento, e o histórico finalizado não recebe a
  linha.
- Com ela, a consulta incluída entra na produção, no benefício, no teto de
  incluídos e no repasse.

**Campos novos da linha de procedimento**

- `data_hora` e `profissional_id` (related gravado);
- `convenio_id` (congelado do preço);
- `categoria`: associado com benefício, associado sem benefício ou
  particular;
- `total_particular` e `total_beneficio`.

**Vocabulário** (achado A16)

"Operadora" e "glosa" saem dos textos que a recepção vê. Agora a frase é
"sem a carteirinha certa (ou a autorização), o desconto do convênio não é
aplicado".

### Família única (T5)

- Primitiva `_gz_vinculos_familia(titulares, convenio=None,
  incluir_pendentes=False)`: o vínculo ativo com `titular_id` = X e
  `paciente_id` ≠ X.
- `_compute_gz_familia`, `gz_familia_do_titular`, a inclusão de
  dependentes e `vinculo_contrato` viram camadas finas sobre ela. Também a
  usam o autoatendimento (`gz_clinica_adesao`) e o termo
  (`gz_contratos_clinica`).
- Constraint no banco: **`titular_id` preenchido se e somente se a pessoa é
  dependente** (`_titular_so_de_dependente`), com mensagem clara já no
  `create`. Antes, a titularidade vazia com titular entrava na mensalidade
  sem aparecer no portal.

### Confirmação única (T6, D11/D12)

- O selo é um só, aqui (`models/consulta_confirmacao.py`):
  - `gz_confirmada`: aguardando resposta, confirmada ou avisou que não vem;
  - `gz_confirmada_em`;
  - `gz_confirmada_canal`: WhatsApp, portal, aplicativo, telefone,
    presencial ou assistente.
- Substitui três campos: o da automação, o `wl_confirmacao` do WhatsApp e o
  `gz_confirmada_paciente` do portal.
- Um método grava: `gz_marcar_confirmacao(situacao, canal)`. Ele recusa
  consulta cancelada, com falta ou finalizada.
- Botão **"Confirmado por telefone"**.
- Filtros "Confirmadas", "Sem resposta", "Avisaram que não vêm" e
  "Confirmação não pedida".
- **Remarcar limpa a confirmação** em todos os caminhos: tela, app,
  extensão e MCP. Antes, a consulta seguia "Confirmada" para um horário que
  o paciente não confirmou.

### Cópia no Calendário, .ics e links do paciente (T7, D13)

A cópia em `calendar.event` existe para a agenda **pessoal** do
profissional (`models/consulta_espelho.py`).

**O que a cópia leva**

- O profissional é o organizador e o único participante, já aceito. Sem
  usuário, não há cópia.
- Título "<tipo de agendamento> · <código>", **sem paciente**.
- Descrição vazia; local = sala.
- `privacy='private'` e `show_as='busy'`.
- Contexto `CTX_ESPELHO`: nenhum e-mail a participante, nenhuma notificação.
- Só grava o que mudou.

**Ciclo de vida**

- Cancelar **arquiva** a cópia e reabrir reativa. A falta não arquiva.
- `calendar_event_id` com `ondelete="set null"`: apagar a cópia não apaga a
  consulta.
- **Trava** (`_gz_travar_espelho`): arrastar, editar ou apagar a cópia pelo
  Calendário dá o erro "Remarque ou cancele pela consulta".
- Regra global `rule_calendar_espelho_empresa`: a cópia só aparece na
  filial dela.
- Rotina diária de reconciliação (`cron_gz_espelho_reconciliar`): as
  agendadas dos próximos 60 dias, com teto de 500 e savepoint.

**.ics para o paciente**

- Rota pública `/gz/agenda/<id>/<token>/consulta.ics`.
- Token HMAC por consulta. Token errado, consulta inexistente ou filial com
  os links desligados → 404.
- UID estável; `SEQUENCE` = remarcações; `STATUS:CANCELLED` na cancelada.
- Leva só horário, unidade e endereço.

**Links e Ajustes**

- `gz_links_agenda()` dá os links Google e .ics. Os botões "Salvar na minha
  agenda" ficam no portal, e o `{link_agenda}` na régua.
- Bloco de Ajustes **"Agenda externa"**:
  - links de agenda para o paciente (padrão: ligado);
  - nome da unidade na agenda do paciente.
- O Google Agenda é da ponte nova `gz_clinica_google`.

### Paciente ativo, em risco e inativo (T8, D3, Q2, D19)

**Fato gravado, classificação calculada**

- As datas da primeira consulta e das últimas consultas médica e
  odontológica ficam gravadas no paciente, por compute, sem cron.
- `gz_situacao_paciente` (ativo, em risco, inativo, nunca atendido) não é
  gravado e tem `search`. Fica a melhor situação das duas áreas.

**Janelas por empresa**

- Médico: em risco depois de 6 meses, inativo depois de 12.
- Odonto: em risco depois de 3 meses, inativo depois de 6.
- Ficam no bloco de Ajustes **"Pacientes ativos"**.

**Tela e relatório**

- Visão SQL `gz.clinica.relatorio.paciente`: paciente × empresa × área.
- **Faixa-resumo** no formulário do paciente, sem aba nova: situação médica
  e odonto, associado, última e próxima consulta.

### Relatórios: menu em 4 seções (T10, T8, T9, R3)

O padrão de tela é o mesmo em todos:

- pivô, gráfico e lista;
- filtro "Período" aberto no mês;
- `__count` como primeira medida, **nunca o campo `id`**, que aborta o pivô
  no Odoo 19;
- ajuda com a pergunta e a fórmula;
- favoritos compartilhados.

A visão SQL `gz.clinica.relatorio.atendimento` (`_table_query`) põe NULL
fora do denominador, para que a média não minta (D7).

| Seção | Relatórios |
|---|---|
| **Atendimento** | Atendimentos (REL-01, com filtros por tipo, canal, motivo do cancelamento, encaixe, teleatendimento, particular) · Procedimentos realizados (REL-05) · Faltas, cancelamentos e espera (REL-03) · Novos × recorrentes (REL-16) · Situação dos pacientes (REL-08) · Agenda e ocupação (REL-14) |
| **Convênio** | Consumo por convênio (REL-02, antigo "Faturamento por convênio") · Titulares e dependentes (REL-09) · Adesões e saídas (REL-10) · Funil do autoatendimento (`gz_clinica_adesao`) · Remessas e Divergências |
| **Financeiro** | Caixas das unidades e Movimentos do caixa (`gz_clinica_caixa`) · Repasses e Conferência do repasse (`gz_clinica_repasse`) |
| **Qualidade** | Satisfação (NPS) (REL-04) · Orçamentos e tratamentos (REL-15) |

**Menus e permissões dos relatórios**

- "Relatórios" abre também para o financeiro (`account.group_account_user`),
  que vê só a seção Financeiro.
- **"Minha produção"**, em Consultório médico e odontológico, usa o
  relatório de procedimentos e mostra só o do profissional, por regra de
  acesso.

**Fórmulas**

- Taxa de faltas = faltas ÷ (finalizadas + faltas). As futuras e as
  canceladas ficam fora.
- `gz_nps` passa a agregar por média.
- "Novo" = primeira consulta finalizada na rede.

### Painel por perfil (R1, D4, D14)

**A tela**

- Ação cliente OWL **"Painel"**, primeiro item do app Clínica: é a
  **primeira tela** do app.
- Abas por perfil: Gestão, Recepção e Profissional, só as que o usuário
  tem.
- Seletor de mês: o mês até hoje × o mesmo intervalo do mês anterior.
- Cada cartão tem a dica da fórmula e o semáforo, e o clique abre a lista
  que resolve.
- Faixa **"Precisa de ação"**: os contatos a fazer por motivo, os
  detratores sem retorno e as divergências da remessa.

**Os cartões**

- **Gestão**: atendimentos realizados, faltas, ocupação dos próximos 7 dias,
  associados ativos, pacientes em risco, cobrado de pacientes e NPS (90
  dias). Mais o repasse do mês, do `gz_clinica_repasse`.
- **Recepção**: agenda de hoje, amanhã sem confirmação, na clínica agora,
  faltas sem remarcação (7 dias), retornos vencidos, aniversariantes da
  semana e solicitações pendentes. Mais o caixa do dia, do
  `gz_clinica_caixa`.
- **Profissional**: meus pacientes hoje, meus atendimentos no mês, faltas
  dos meus pacientes, retornos pedidos e não marcados, minha agenda nos
  próximos 7 dias, minha produção no mês e meus orçamentos em aberto. Mais
  o meu repasse.
- Não há cartão de NPS do próprio profissional.

**A fonte dos números: `gz.clinica.indicadores`**

- O mesmo `gz_calcular` serve o painel e o MCP (F1).
- **Sem `sudo`**: os números saem com as regras de acesso de quem olha.
- O cartão de um modelo sem ACL de leitura não é montado.
- No perfil profissional, só o próprio, mesmo para quem também é gestor.

**O semáforo**

- O padrão está no código (`SEMAFORO_PADRAO`), e o parâmetro JSON
  `gz_clinica.semaforo` o sobrescreve.
- Caixa e repasse estendem os cartões por herança de `_gz_cartoes`.

### Contatos a fazer (R2, D5, Q3)

- **Uma lista** (`gz.clinica.contato.pendente`, SQL), em Relacionamento ›
  "Contatos a fazer", para recepção e gestor.
- Painel lateral por Motivo e Unidade. Os 9 motivos são:
  - **operacionais**: confirmar a consulta de amanhã, avisou que não vem,
    retorno vencido, faltou e não remarcou, orçamento em aberto, tratamento
    sem agendamento;
  - **de relacionamento**: paciente em risco, inativo, aniversariante da
    semana.
- A linha abre a origem.
- O botão "Contatado" cria um registro (`gz.clinica.contato.registro`, sem
  exclusão). O paciente contatado some daquele motivo por **N dias**, 30
  por padrão, configurável em "Pacientes ativos".
- "Tratamento sem agendamento" e o filtro "Aprovados sem consulta futura"
  do REL-15 usam a **mesma** regra (`_gz_sql_consulta_do_tratamento`).
- O envio por WhatsApp (por linha ou em lote) é do `gz_clinica_whatsapp`.

### Ocupação e orçamentos (R3)

**Retrato diário da ocupação** (`gz.clinica.ocupacao.dia`)

- Um registro por profissional e dia, com:
  - minutos disponíveis (`gz_capacidade_minutos`), agendados (não
    cancelados) e realizados;
  - faltas e encaixes;
  - ocupação % (média).
- O dia sem minutos disponíveis fica NULL.
- A rotina diária `cron_gz_ocupacao_retratar` refaz a janela [hoje − 7,
  hoje + 30]. O que passou de 7 dias fica congelado.

**Plano de tratamento**

- Ganha `data_apresentacao`, `data_decisao` e `motivo_recusa`, gravados em
  apresentar, aprovar e recusar.
- Filtro "Aprovados sem consulta futura".
- Botão **"Agendar sessão"**: abre a consulta com o tipo sessão.

### Portal (A1)

- **Agendar e remarcar mostram as vagas**: o template percorre a lista da
  grade única, com a hora local. Antes, nenhum botão de horário aparecia.
  Sem vaga, mostra "Nenhuma vaga" e o motivo.
- **"Para quem"**: o titular agenda para os dependentes da família de que é
  titular. O `paciente_id` é conferido no servidor. Antes, o agendamento do
  dependente saía no nome do titular.
- Os profissionais aparecem agrupados por unidade. O detalhe da consulta
  mostra a unidade e o endereço.
- **Cancelamento** por `gz_cancelar`, com motivos na língua do paciente.
  "Quero outra data" leva a remarcar e não cancela.
- **Confirmação** por `gz_marcar_confirmacao('confirmada', 'portal')`. O
  `gz_confirmada_paciente` sai (post-50).
- Escritas com savepoint.

### API do app (A2)

- Toda criação leva `gz_canal='app'`. Antes saía "portal", porque o usuário
  público é share.
- A consulta criada pelo app sai com convênio, serviço padrão do
  profissional e duração do serviço.
- O pedido de cancelamento é a resposta "avisou que não vem", por
  `gz_marcar_confirmacao('desmarcou', 'app')`.
- Remarcar devolve a consulta nova na falta ou cancelada.
- A hora sai no fuso da filial da consulta.
- Só profissional de saúde ativo é agendável.
- **Corrida da idempotência**: a chave é gravada no MESMO savepoint da
  operação. Se a requisição perder a corrida, a operação é desfeita e a
  resposta memorizada é devolvida.
- A criação tem savepoint próprio: a consulta recusada pela constraint não
  fica gravada.

### Assistente "Escolher horário" (A5)

O `gz.clinica.reagendar.wizard` serve para remarcar e para agendar o
retorno.

- **Lista as próximas vagas por dia**, da grade única, com a hora local da
  filial. A recepção só escolhe. Antes, eram data e hora digitadas no
  escuro, e "Origem" e "Motivo" eram texto obrigatório.
- Campos: profissional, serviço, "Quem pediu" e detalhe opcional.
- Sem vaga, explica o motivo e oferece o **encaixe com motivo**.
- "Agendar retorno" abre o assistente no modo retorno, com o tipo retorno
  e o profissional da consulta.
- Depois de confirmar, abre a consulta que `gz_remarcar` devolveu: a
  **nova**, quando a origem é falta ou cancelada.
- `gz_remarcar(..., encaixe_motivo=)` faz o encaixe numa chamada só: na
  falta ou cancelada, o encaixe vai para a consulta nova.
- **Remarcar uma falta ou uma cancelada cria uma consulta nova**
  (`gz_remarcada_de_id`), e a original continua contando no limite de
  faltas (D15).

### Permissões e regras de portal (LGPD)

**Equipe**

- **`rule_consulta_equipe`** (Q5): recepção e enfermagem veem a agenda da
  equipe. O médico que também é recepção passa a ver a agenda toda da
  empresa. Quem é só médico ou só dentista continua vendo só as próprias.
- Regras por papel na **linha de procedimento**: médico e dentista veem só
  a das próprias consultas; recepção, enfermagem e gestor veem a filial.
- O dentista ganha leitura, escrita e criação na linha. Antes, não abria a
  própria consulta com o financeiro ligado.
- O relatório de atendimento (SQL) tem regra global de empresa. Médico e
  dentista veem só o próprio, e o gestor vê a filial.

**Recepção e ausências** (D16)

A recepção **cria e edita a ausência** do profissional, sem excluir.

**Portal**

- Regras novas de portal em `consulta.procedimento`, `exame.item` e
  `sorteio.numero`: o próprio paciente e a família de que ele é titular.
- Em `gz.clinica.uc`: só a UC em que a pessoa tem vínculo.
- Antes, um usuário do portal lia por RPC as linhas, os exames, os números
  da sorte e as UCs de **todos** os pacientes da filial.
- O nome do ganhador do sorteio continua público na filial.

**LGPD e calendário**

- A cópia no Calendário e o Google não levam nome, telefone ou e-mail do
  paciente.
- O .ics leva só horário, unidade e endereço.

### Correções pontuais (T11 e integradores)

- **Savepoint** em `api_sessao.py` (log e idempotência) e em
  `gz_acesso_log.py`: a falha de banco no log não envenena mais a
  transação do atendimento.
- **"Meus atendimentos"** inclui as agendadas de hoje (achado A18), em
  ordem de hora.
- **Domínios de "hoje"** com `.to_utc()`: depois das 21h, a consulta
  deixava de aparecer na fila e em "Meus atendimentos".
- Saem as duplicatas de `view_consulta_chamar_paciente_list` e de
  `action_chamar_paciente`.
- Sai o `search_default_hoje` inexistente de `action_fila_atendimento`.
- Sai o texto solto `confirm="…"` no cabeçalho da triagem.
- `paciente.py` usa o fuso da filial.
- A lista de espera manda o convênio só quando preenchido.
- `hr.employee.public` ganha os espelhos dos campos novos do profissional.
- `voucher_desconto.py`:
  - sai a classe morta `AccountMoveLine`, a base da comissão OCA;
  - `gz_base_comissao` passa a se chamar "Base do repasse (antes do
    voucher)".

### Caixa antigo removido (onda 0)

O "Fechamento de caixa" que morava em `operacao_diaria.py`
(`gz.clinica.caixa` e `gz.clinica.caixa.linha`) saiu. Com ele saíram:

- telas e menu;
- ACL e regra multiempresa;
- o rótulo em `gz_rotulos.py`.

O caixa do dia é o do `gz_clinica_caixa`. Os órfãos e as tabelas saem pela
post-00.

### Correções da auditoria independente (13/10/2026)

Mesma versão (nada desta entrega foi para produção).

- **"A receber" sem a contabilidade (A-03).** O filtro de "Procedimentos
  realizados" lia `fatura_id.payment_state`: o gestor da clínica sem a
  contabilidade e a recepção recebiam AccessError ao clicar. A linha de
  procedimento ganha `gz_a_receber` ("A receber"), gravado e calculado pelo
  sistema (`compute_sudo`), que acompanha a fatura pela dependência
  `fatura_id.payment_state`: cobrado > 0 e sem fatura paga (sem fatura, em
  aberto ou paga em parte). O filtro usa o campo. Vale também para a
  conferência "Executado sem regra" do repasse, que usa a busca padrão da
  linha. A coluna é calculada no `-u`.
- **"Minha produção" com ação própria (A-04).** `action_minha_producao`
  (caminho `clinica-minha-producao`), com domínio
  `profissional_id.user_id = uid`, como o "Meu repasse". Quem é médico e
  também recepção ou gestor via a filial inteira no menu "Minha" (as regras
  de grupo somam). O cartão "Minha produção no mês" do painel abre a mesma
  ação. "Procedimentos realizados" (gestão) não muda.
- **Lista de espera no dia da filial (A-09).** "Hoje" vem de
  `res.company._gz_hoje()` da filial da espera (preferencial), da vaga
  (candidatos) e de cada filial na rotina de expiração, que passa a ter laço
  por filial, teto e savepoint. Antes, sem fuso de usuário, a espera com
  prazo até hoje expirava às 21h de Brasília.
- **Ajuda do intervalo dos contatos (A-11).** "Zero = volta no dia
  seguinte" vira "Zero = não esconde: o paciente continua na lista logo
  depois de contatado", que é o que a regra faz (a regra não mudou).
- **Etiqueta (A-10).** `test_cron_antigo_de_faltas_saiu` vai para a classe
  `TestMaquinaEstadosUpgrade`, etiquetada `gz_upgrade`.
- Testes: `tests/test_fix_telas.py` (etiqueta `gz_up_fix_telas`). As buscas
  e agrupamentos de toda ação do menu de Relatórios e Contatos rodam COMO
  o gestor sem contabilidade (o teste antigo rodava como admin), mais a
  recepção, a fatura em aberto/parcial/paga, o "Minha produção" de quem
  acumula papéis e a lista de espera às 22h30 de Brasília (01h30 UTC).

### Migrações 19.0.84.0.0

| Arquivo | O que faz |
|---|---|
| `post-00-caixa_antigo.py` | Apaga `mail_activity`, `mail_followers`, `mail_message` e `ir_attachment` dos modelos `gz.clinica.caixa*`. Marca para a coleta do filestore só os arquivos que nenhum outro anexo usa. Derruba as tabelas `gz_clinica_caixa_linha` e `gz_clinica_caixa`, porque o Odoo não apaga tabela de modelo removido. |
| `post-10-tipo_agendamento.py` | Classifica o histórico, em SQL e nesta ordem: `is_encaixe` → "encaixe" (precedência); onde ainda é "consulta" e há `gz_retorno_de_id` ou serviço-semente de retorno → "retorno"; serviço-semente de urgência → "urgencia". As sementes são achadas pelo xmlid. Por fim, regrava `is_encaixe` = (tipo = encaixe). |
| `post-11-canal_historico.py` | `gz_canal = NULL` em todas as consultas existentes. O Odoo preenche a coluna nova com o padrão ("recepção"), e o histórico mentiria. |
| `post-20-convenio_consultas.py` | (1) A consulta sem convênio, cujo paciente tinha **exatamente uma** carteirinha válida na data local, recebe o convênio e a carteirinha. As ambíguas e as sem vínculo ficam e entram na contagem do log. (2) A consulta com convênio e sem carteirinha recebe a carteirinha desse convênio. (3) A linha de procedimento recebe o convênio do preço congelado, e a categoria é recalculada. Passa pelo ORM com `gz_recompute_interno`. |
| `post-40-cancelamento.py` | Na cancelada sem motivo, lê a última nota de cancelamento, na consulta ou na ficha do paciente. "Motivo: <rótulo>" → código; rótulo desconhecido → "outro", com o detalhe; "Cancelada pela clínica" → `profissional_ausente`; sem nota → "outro". O `quem` vem de `QUEM_POR_MOTIVO` ("outro" = clínica). Data e antecedência vêm da nota. O canal fica vazio. SQL, idempotente. |
| `post-45-cron_falta.py` | Apaga o `cron_marcar_faltas` (noupdate) e a ação de servidor dele. O `<delete>` de `cron_data.xml` cobre as bases que já estão na 84. |
| `post-50-confirmacao_portal.py` | `gz_confirmada_paciente` → `gz_confirmada='confirmada'`, canal "portal", onde o selo está vazio ou "aguardando". `gz_confirmada_em` = a data da nota "Presença confirmada pelo paciente" ou, sem ela, o `write_date`. "Avisou que não vem" e "confirmada por outro canal" ficam como estão, com contagem no log. Inerte sem a coluna. |
| `post-70-espelho.py` | Em lotes de 500, com `no_calendar_sync`, passa toda consulta com evento pelo sincronizador do dia a dia: preenche `gz_consulta_id` e `gz_company_id`, regrava neutro, troca o paciente pelo profissional (sem e-mail), arquiva a cópia de cancelada e de profissional sem usuário. As cópias já enviadas ao Google vão neutras na próxima rotina do Google. |
| `post-80-orcamento_ocupacao.py` | Preenche `data_apresentacao` e `data_decisao` dos planos a partir do histórico de estado, só no que está vazio. Roda o primeiro retrato da ocupação, senão o REL-14 ficaria vazio até a madrugada. |

O `calendar_event_id` (de `cascade` para `set null`) e os campos gravados
novos não precisam de script: o registry e o próprio Odoo cuidam deles no
`-u`.

### Mudanças que a equipe vai notar

**Calendário do Odoo**

- A cópia da consulta mostra "Tipo · código", sem nome do paciente, e é
  privada e só do profissional.
- O profissional sem usuário fica sem cópia.
- **O paciente deixa de receber convite por e-mail.**
- Arrastar ou apagar o evento é recusado: muda-se pela consulta.
- A consulta cancelada sai da agenda.

**Agenda**

- **Vagas**: portal, app, extensão, MCP e o assistente "Escolher horário"
  oferecem a mesma grade, com passo e duração do serviço, feriado, sala e
  limpeza, tudo no **fuso da filial**. Horários antes oferecidos podem
  sumir.
- **Empresa da consulta**: na consulta criada pelo portal ou pelo app, vale
  a filial do profissional.
- **A agenda da recepção** mostra tudo menos as canceladas, tem cor por tipo
  e hachura a consulta sem confirmação.

**Cancelamento**

- O motivo é estruturado e obrigatório.
- **"Em atendimento" não se cancela.**
- **A enfermagem não cancela.**
- O portal grava o motivo.
- "Avisou que não vem" vira cancelamento pelo paciente, não falta.

**Falta**

- Uma rotina só. A filial com a falta automática desligada não marca
  nada.
- A falta só se marca depois do horário.
- **Remarcar uma falta cria uma consulta nova**, e a falta continua
  contando.

**Tipo de agendamento**

- 6 opções.
- Urgência fora da grade = encaixe.
- O retorno é reconhecido sozinho.

**Convênio e procedimento**

- Convênio e carteirinha são preenchidos sozinhos em todo canal. O
  histórico é corrigido onde é inequívoco.
- **Finalizar lança o procedimento do serviço.** Ele conta no teto de
  incluídos (se o plano tiver teto sem lista de procedimentos), na produção
  e no repasse.

**Confirmação**

- Um selo só: somem "Confirmação WhatsApp" e "Confirmada pelo paciente".
- Botão "Confirmado por telefone".

**Permissões**

- O médico que também é recepção passa a ver a agenda toda da empresa.
- O médico deixa de ver os valores dos procedimentos dos colegas.
- **A recepção registra a ausência do profissional.**

**Menus**

- **O Painel vira a primeira tela do app Clínica.**
- Novo item "Contatos a fazer".
- Relatórios em 4 seções.
- Sai o "Fechamento de caixa" antigo.
- "Faturamento por convênio" vira "Consumo por convênio".
- "Caixas das unidades" e "Funil" mudam de lugar.
- "Minha produção" nos consultórios.

**Paciente**

- Janelas de paciente ativo: médico 6/12 meses, odonto 3/6, ajustáveis por
  empresa.
- A ficha do paciente ganha a faixa-resumo.

**Telas de trabalho**

- "Meus atendimentos" mostra também as agendadas de hoje.
- O assistente "Escolher horário" lista as vagas em vez de pedir data e
  hora.

### Pendências do dono (decisão, §7.1)

- **(a)** A base legal do lembrete operacional sem opt-in, e o rótulo
  "Urgência" diante do aviso legal. Quem decide: advogado e DPO.
- **(b)** Ligar o faturamento da clínica, se quiser o repasse no
  "recebido". O plano não depende disso.
- **(c)** As faixas iniciais do semáforo do painel (parâmetro
  `gz_clinica.semaforo`).
- **(d)** Publicar o app OAuth do Google em "produção" antes de ligar a
  sincronização. Em "teste", o token expira em 7 dias (ver
  `gz_clinica_google`).
- **(e)** Ativar o `check_company` no profissional depois de conferir os
  dados.

### Deploy (decisão, §7.2)

**Pré-checagens**, só leitura:

- estado do `gz_clinica_comissao`, do `google_calendar` e do
  `account_commission_oca`;
- regras da régua com `send_window_start ≥ 10`;
- consultas com empresa diferente da do profissional;
- `ai.consent` nas ferramentas de termos.

**O comando**, com backup antes:

- `-u gz_mcp,gz_clinica,gz_clinica_whatsapp,gz_clinica_automation,gz_clinica_caixa,gz_clinica_recepcao,gz_clinica_adesao,gz_contratos_clinica,gz_mcp_clinica,gz_rh_clts_pjs`;
- `-i gz_clinica_repasse,gz_clinica_repasse_rh,gz_contratos_clinica_mcp`;
- `gz_clinica_google` só se o `google_calendar` estiver instalado.

**Depois**, a desinstalação do `gz_clinica_comissao` é uma etapa separada,
com backup próprio.

### Testes

22 arquivos novos de teste no `gz_clinica`, com 315 casos, todos
etiquetados `gz_upgrade`:

- agenda única, agenda visual e .ics;
- tipo de agendamento, estados e cancelamento;
- convênio e preço, família única;
- confirmação única, cópia no Calendário;
- paciente ativo;
- relatórios e medidas, correções pontuais, permissões por papel;
- portal, canais da API e assistente de horário;
- painel, contatos, ocupação e orçamentos;
- integração das ondas 1 e 2.

Também foram ajustados os testes existentes cujo contrato mudou.
`tests/comum.py` ganha `contexto_do_cliente`, que avalia os domínios de
"hoje" como o navegador.

---

## Testes: 103 → 82 → correções da segunda leva

### BUG REAL — o portal respondia 403 em TODAS as rotas

Doze rotas falhavam. A causa: o template lia
`unidade.partner_id.city`, e o **usuário portal não tem permissão de
ler o `res.partner` da empresa** — record rule nativa do Odoo.

**Nunca apareceu em uso porque quem testa manualmente está logado como
interno.** Só a suíte, com sessão de portal de verdade, pegou.

Quatro pontos corrigidos com `sudo()` restrito:

| Arquivo | O quê |
|---|---|
| `res_users.py` | cidade entregue pronta no contexto |
| `contato_unidade.py` | telefone e e-mail da filial |
| `portal.py` | endereço e link do Maps |
| `painel_chamada.py` | fuso horário (rota pública com token) |

### BUG REAL — `super()` para método inexistente

O voucher sobrescrevia `action_confirmar` do resgate. Esse método é da
INDICAÇÃO; o resgate tem `action_utilizar`. `AttributeError` em toda
criação de voucher.

O código passou a nascer no `create` — melhor: não há janela em que o
resgate exista sem identidade.

### BUG REAL — campo inexistente na constraint

`_check_um_vigente` do odontograma usava `rec.active`. O modelo não tem
esse campo: o histórico é preservado por `gz_vigente=False`.

Levantaria `AttributeError` em toda gravação de odontograma.

### Spec OpenAPI desatualizada

`/precos` e `/cobrancas` existiam desde a Fase 3 e ficaram fora.
Acrescentadas.

**Spec desatualizada é pior que ausente** — quem gera cliente a partir
dela recebe contrato incompleto e descobre no aplicativo.

### Teste desatualizado, não código

`test_expurgo_nao_apaga_nao_lida` guardava a regra ANTERIOR. A decisão
de 30/08 — apagar por idade, lida ou não — está registrada em
`_cron_gz_expurgar` com a razão. O teste foi alinhado.

---

## Testes: 103 → 17 falhas

### ACHADO REAL — situação do benefício não recalculava

`_compute_gz_beneficio` tinha `@api.depends("paciente_id",
"data_hora", "company_id")` — **sem o vínculo de convênio**.

Consequência em produção: um associado que perdeu o benefício
continuava **verde na fila** até alguém tocar a consulta. O bloqueio de
check-in, quando ativo, não bloqueava.

Encontrado porque `test_com_bloqueio_ativo_recusa` desativava o vínculo
e o check-in passava. Nenhuma inspeção estática pegaria: o compute está
correto, o que falta é a dependência.

`convenio_ids`, `.ativo` e `.data_validade` entraram no depends.

### Outros achados desta rodada

**`create` do odontograma** chamava `super()` antes de aposentar o
anterior — a constraint dispara ao FIM do create, e não dava para
arrumar depois. Impediria criar o segundo odontograma de qualquer
paciente.

**Dicionário literal em `t-attf-class`** — o QWeb do Odoo 19 não
compila, e a página quebrava inteira.

**Portal respondia 403 em todas as rotas** — template lia
`res.partner` da empresa, que o usuário portal não pode. Quatro pontos
corrigidos com `sudo()` restrito.

### Testes que guardavam regras revogadas

Quatro do `TestFilaEspera` esperavam que o alerta clínico reordenasse a
fila. A decisão de 30/08 removeu isso: a fila reordena por preferência
LEGAL, e sinalizar não é reordenar.

O `help` do campo também dizia a regra antiga.

### O que os testes ensinaram sobre o próprio módulo

- `valor_particular` e `valor_beneficio` são `readonly` porque são
  CONGELADOS pelo `gz_preco_para` — se fossem editáveis, alguém poderia
  alterar o benefício de um orçamento aprovado;
- `gz_solicitar_codigo` não gera código sem telefone, e não diz por
  quê: informar revelaria que o CPF existe;
- a constraint de vigência recusa duas regras no mesmo dia, porque o
  sistema não saberia qual preço aplicar.

Todas corretas, e todas custaram falhas até a razão aparecer.

---

## O bloqueio de check-in nunca executava

**Bug silencioso, e o mais consequente da série.**

`action_fazer_checkin` era definido em dois arquivos:

| Arquivo | O quê | `super()` |
|---|---|---|
| `consulta_fluxo` | o fluxo base | não |
| `checkin_beneficio` | a conferência de benefício | sim |

**`checkin_beneficio` era importado ANTES.** O `consulta_fluxo`
sobrescrevia e apagava a conferência: o bloqueio configurado e ativo
nunca rodava, e paciente sem carteirinha entrava na fila.

### Por que nada acusava

Cada arquivo está correto isoladamente. O defeito só existe na
COMBINAÇÃO, e nenhum verificador por arquivo o vê. O `--ordem` confere
`_inherit` antes da definição — não a ordem entre dois overrides do
mesmo método.

Achei ao ler o teste que falhava, não por inspeção.

### A varredura achou mais dez

Onze métodos no `gz_clinica` são sobrescritos em dois arquivos, e em
todos o que chama `super()` já vinha depois. **Só o
`action_fazer_checkin` estava invertido** — mas isso foi sorte, não
desenho.

### A regra nova

`test_padrao_override_com_super_vem_depois`: para cada método definido
em 2+ arquivos do mesmo modelo, o que chama `super()` precisa vir
depois no `__init__.py`.

Aceita **delegação** como `super()`: `gz_prontuario_imutavel.write`
chama `self._gz_write_prontuario(vals)`, e o `super()` está lá dentro —
sem isso a regra acusava falso positivo.

### Revisão da correção anterior

O `depends` que acrescentei em `_compute_gz_beneficio` (vínculo,
`ativo`, `data_validade`) **não era a causa** — o campo não é
armazenado e recalcula a cada leitura.

Não estava errado: campo não armazenado com `depends` incompleto ainda
erra ao ser lido em cache. Mas não era isto que quebrava o bloqueio.

---

## Métodos restaurados e regras que funcionaram

### O que eu apaguei

Ao separar os computes de `store` divergente em `referral_pontos.py`,
meu recorte levou junto **dois métodos**:

- `gz_creditar_pontos` — o que credita ponto por indicação
- `action_gz_gerar_codigo` — o que gera o código do titular

Treze testes falharam com `AttributeError`. **Em produção o programa de
indicação pararia**: nenhum ponto seria creditado, e ninguém receberia
código.

Reconstruídos a partir das chamadas em `referral_resgate.py` e dos
casos de teste, não de memória. Detalhes preservados: o crédito **não
levanta** quando não há regra vigente (indicar é o ato principal), e o
código sai sem `0/O/1/I/L` porque é ditado por telefone.

### As regras de padrão rodaram pela primeira vez

Escrevi nove ao longo da sessão e nenhuma tinha sido executada. Duas
acusaram na estreia:

**Quatro campos textuais espremidos** em `exame_views` e
`exame_painel_views` — criados DEPOIS da correção em massa. A regra
pegou exatamente o que ela existe para pegar.

**Um falso positivo:** `test_padrao_helper_de_teste_existe` acusava o
próprio `test_padroes.py`, porque as docstrings CITAM helpers como
exemplo do erro. A regra se acusava sozinha; passou a pular o arquivo.

### Os 22 warnings de `compute_sudo` sumiram

Confirmado no log: zero ocorrências de `inconsistent`. A separação dos
computes resolveu.

---

## As regras de padrão acharam código real

### Cron sem savepoint — `gz_portal`

`_cron_gz_notificar_vencidas` percorre as faturas vencidas num laço sem
isolamento. **Uma fatura problemática — parceiro apagado, dado
inconsistente — derrubava a transação inteira**, e nenhum associado
recebia aviso naquela madrugada.

O cron falharia em silêncio, e ninguém perceberia até a cobrança
atrasar.

Cada aviso passou a rodar em savepoint próprio, com o corpo extraído
para `_gz_avisar_uma`.

### `env.get()` para modelo do próprio módulo

`voucher_desconto._gz_base_comissao_sem_voucher` verificava se
`gz.clinica.consulta.procedimento` existe. É modelo do PRÓPRIO módulo:
sempre existe quando aquele código roda.

A guarda sugeria que pode não existir — e esconderia um erro de
digitação no nome como se fosse ausência legítima.

### Três guardas restauradas no crédito de pontos

Minha reconstrução do `gz_creditar_pontos` tinha só a regra vigente.
Faltavam:

| Guarda | O que impede |
|---|---|
| programa desligado | pontos pingando com o interruptor desligado |
| não credita 2x | dois cliques em "Confirmar" somando o crédito |
| teto por indicador | vinte "dependentes" que nunca aparecem |

Os três testes existiam e apontaram o que faltava.

### Odontograma criado sem consulta

`gz_do_paciente(criar=True)` e `action_gz_arquivar_e_recomecar`
criavam sem `consulta_id`, que é obrigatório. Quebraria ao criar o
primeiro odontograma de um paciente.

---

## `unique(name, company_id)` não impedia nada

**Achado real.** A constraint do catálogo de exames era SQL:

    unique(name, company_id)

E `company_id` vazio é o caso NORMAL ali — exame sem empresa vale para
o grupo inteiro.

**No Postgres, `NULL` nunca é igual a `NULL`.** O índice único deixa
passar quantas linhas quiser quando o campo é nulo. A constraint
existia e não protegia nada: dois exames com o mesmo nome entravam sem
erro.

Virou `@api.constrains` em Python, que compara o vazio corretamente.

### Testes que guardavam regra correta do modelo

Três falhavam porque o MODELO está certo e o teste é que forçava o
inválido:

- **agendar no passado** — o modelo recusa, e é certo: ninguém marca
  consulta para ontem. Mas o histórico real tem consultas antigas, e o
  teste precisa simulá-lo. Passou a criar no presente e recuar pelo
  SQL.
- **odontograma sem atendimento** — `gz_do_paciente(criar=True)` agora
  recusa com mensagem acionável. O teste virou dois: um com consulta,
  outro provando a recusa.

### Falso positivo verificado

`gz.clinica.notificacao` tem `unique(paciente_id, origem_model,
origem_id, titulo)` e `origem_id` parecia anulável. É `Integer`: o Odoo
grava **0**, não NULL. A constraint funciona.

---

## As últimas 11 falhas, de uma vez

Corrigidas em bloco. **Nenhuma era bug de módulo** — todas eram testes
guardando regra antiga, dado ambíguo, ou assert frágil demais.

| Teste | O que estava errado |
|---|---|
| `test_fatura_aparece_com_situacao` | comparava total exato; o produto herda imposto da empresa |
| `test_situacao_e_da_data_da_consulta` | datas ambíguas: 25 dias para vencer cai na faixa de alerta |
| `test_medico_pode_criar_mas_nao_apagar` | lia UMA linha de ACL; o Odoo avalia a SOMA |
| `test_item_sem_exame_nem_descricao` | `constrains` é adiado; faltava `flush_recordset()` |
| `test_chamar_registra_o_autor` | chamava sem passar por `sala_espera` |
| `test_proximo_tem_zero_na_frente` | media o resíduo de outros casos na fila |
| `test_usuario_sem_papel_nao_opera` | comparava a redação exata da mensagem |
| `test_atualizar_precos_nao_toca_no_executado` | ignorava que a regra nova só vige amanhã |
| `test_sem_consulta_avisa_e_nao_trava` | guardava a regra REVOGADA em 30/08 |
| `test_cancelar_devolve_o_valor` | cancelava voucher já utilizado |
| `test_suporte_envia_email` | esperava erro de config; o e-mail vem da FILIAL agora |

### O que isso diz

Duas dessas — o voucher utilizado e o plano sem consulta — falhavam
porque o MODELO ficou mais rigoroso durante a sessão, por decisão de
quem opera. O teste é que ficou para trás.

De **103 falhas para 3** ao longo da sessão. As restantes são regras de
padrão apontando `gz_mcp` e outros módulos fora do escopo clínico.

---

## Um `@api.constrains` que nunca rodava

**Achado real, e o mecanismo vale registrar.**

`_check_identificacao` no item de exame validava
`("catalogo_id", "descricao")`. Criar um item passando só `exame_id`
não toca nenhum dos dois — **e o `constrains` nunca dispara**.

O Odoo só avalia a validação dos campos TOCADOS na gravação. Item em
branco entrava sem erro, e iria para o pedido impresso.

`exame_id` entrou no `constrains`: é `required`, então está sempre nos
vals, e garante que a validação rode em toda criação.

Varri os outros: doze `constrains` têm campos sem `default`, mas todos
validam COMBINAÇÕES que só importam quando os campos existem. Nenhum
com o mesmo risco.

### Testar comportamento, não a tabela

`test_medico_pode_criar_mas_nao_apagar` lia `ir.model.access` linha a
linha. Errado: o Odoo SOMA os acessos de todos os grupos do usuário, e
uma linha isolada não diz o que ele pode.

Duas versões falharam tentando adivinhar pela tabela. Agora usa
`check_access`, que responde exatamente o que o ORM vai fazer.

### A máquina de estados está certa

`test_chamar_registra_o_autor` falhou duas vezes por pular etapa.
`action_chamar` na fila de triagem chama `action_iniciar_triagem`, que
exige a consulta JÁ chamada — o paciente sai da sala de espera e só
então entra na triagem.

O teste passou a fazer a sequência inteira. A máquina recusa exatamente
o que não pode acontecer na clínica.

---

## ACL com as colunas trocadas

**Bug real, e escondido pela leitura errada.**

A ordem no CSV é `read, write, create, unlink`. Escrevi `1,1,0,0` para
médico e dentista achando que era "ler e criar" — é **"ler e
escrever"**.

Efeito exatamente invertido:

| | Estava | Deveria |
|---|---|---|
| editar o catálogo compartilhado | podia | não pode |
| criar exame que falta | não podia | pode |

E o botão "Criar" do Odoo não aparece sem `perm_create` — era o mesmo
sintoma que eu tinha corrigido antes no menu e no `quick_create`, com
a causa ainda de pé.

`gz.clinica.cidade` tinha o mesmo erro: ela é CRIADA pelo compute ao
gravar contato, não editada.

### Verificadas e mantidas

`gz.clinica.fila.medico` e `consulta.enfermagem` também têm write sem
create — e ali é legítimo: o médico atualiza a fila mas não cria
entrada; a enfermagem edita a consulta mas não agenda.

### A máquina de estados tem DOIS ramos

`test_chamar_registra_o_autor` errou a sequência três vezes.

`action_chamar_paciente` leva a `em_atendimento` — o ramo do
CONSULTÓRIO. Para a triagem o passo é `action_chamar_para_triagem`,
que leva a `aguardando_triagem`.

São fluxos distintos, e a máquina não deixa misturar. Ela está certa;
eu é que tratava como um caminho só.

---

## 19.0.71.6.0 — 2026-08-30 (o filtro de papéis não filtrava)

PATCH — e a causa não era óbvia.

### O sintoma

O painel mostrava os três papéis — Pacientes, Comissionados,
Funcionários — e **todo filtro voltava vazio**, mesmo com contatos
marcados como paciente.

### A causa

**`Many2many` computado com `store=True` NÃO é recomputado no
upgrade.**

O Odoo refaz campos armazenados quando o módulo atualiza, mas só os
que são COLUNA. `Many2many` é tabela de relação — e ela nasce vazia,
ficando assim até alguém gravar cada contato um por um.

O campo passa em toda inspeção estática: tipo certo, compute certo,
store certo. O defeito só aparece na tela.

### A correção

A migração agora chama `_compute_gz_papeis()` em todos os contatos, no
último passo — depois de os papéis já estarem renomeados para
"comissionado".

Os outros três campos do painel (`gz_cidade_id`, `gz_convenio_id`,
`gz_contrato_id`) são `Many2one`, que é coluna: esses o upgrade
recomputa sozinho.

### A regra nova

`test_padrao_m2m_computado_tem_recompute_na_migracao` exige que todo
`Many2many` computado e armazenado apareça em alguma migração.

Não garante que seja a migração certa, mas impede o caso em que
ninguém pensou nisso — que foi exatamente o que aconteceu aqui.

Varredura do portfólio: `whatsapp_mkt.wl_campaign.partner_ids` tem o
mesmo padrão e fica como **achado registrado**, fora do escopo desta
rodada.

---

## 19.0.71.5.0 — 2026-08-30 (varredura do campo `mobile`)

PATCH — **quatro pontos que quebrariam em produção.**

### O contexto

`res.partner.mobile` foi **removido no Odoo 19** — só existe `phone`.
Dois pontos do código já traziam o aviso em comentário
(`paciente_acesso.py`, `gz_clinica_recepcao/api.py`), mas quatro
lugares ficaram para trás.

### O mais grave: template renderizado

`portal_templates.xml` tinha um campo "Celular" com
`t-att-value="parceiro.mobile"`.

**Ler campo inexistente no QWeb não degrada nem some** — estoura a
página inteira com `AttributeError` e um 500 na cara do associado.

### Os outros três

| Onde | Risco |
|---|---|
| `_GZ_PORTAL_LIVRES` | `mobile` na allowlist: POST com esse campo chegaria ao `write` |
| `portal_paciente.py` (2 rotas) | montavam o dicionário de valores com `mobile` |
| `gz_portal/contato_unidade.py` | guarda `if "mobile" in _fields` — não quebra, mas é caminho morto |

O último foi removido mesmo sendo seguro: guarda que nunca executa
**sugere que o campo pode existir**, e alguém tentaria usá-lo.

### O que NÃO era problema

`gz_addons/whatsapp_send_message.py` tem um campo `mobile` **próprio do
wizard**, alimentado de `partner_id.phone`. Nome igual, modelo
diferente.

### Sobre o telefone único

O cadastro tem um telefone. Se um dia precisar separar fixo de celular,
o lugar é um campo próprio — não um do Odoo que foi descontinuado.

---

## 19.0.71.4.0 — 2026-08-30 (texto em coluna jsonb)

PATCH — corrige a migração abortada.

### O erro

```
ERROR: invalid input syntax for type json
DETAIL: Token "Comissionados" is invalid.
```

A migração fazia `UPDATE gz_clinica_papel SET name = 'Comissionados'`.
**`name` é `translate=True`, e no Postgres isso significa coluna
`jsonb`** — não texto.

A forma certa é `jsonb_build_object('en_US', 'Comissionados')`.

### É o pior tipo de erro de migração

Só aparece na EXECUÇÃO, depois de o upgrade ter passado por todo o
carregamento de módulos — e derruba a transação inteira. Nenhum
verificador estático lê o tipo da coluna.

O progresso, porém, foi real: as views passaram, o registry carregou,
e a falha veio no último passo.

### A regra nova

`test_padrao_migracao_nao_grava_texto_em_campo_traduzido`, no
`gz_addons`. Cruza os campos `translate=True` dos modelos com os
`UPDATE` das migrações.

Rodada sobre o portfólio: **nenhuma outra migração** grava texto em
coluna traduzida.

### Conferido no caminho

Os outros `UPDATE` desta migração tocam `gz_clinica_cidade.name`, que
NÃO é traduzido — `INITCAP` ali está correto.

---

## 19.0.71.3.0 — 2026-08-30 (campo apagado por engano)

PATCH — corrige a instalação abortada.

### O erro

```
odoo.tools.convert.ParseError: while parsing
  gz_clinica/views/partner_filtros_views.xml:11
O campo "gz_convenio_id" não existe no modelo "res.partner"
```

**Uma edição em bloco apagou a declaração do campo** e deixou o
compute e a view apontando para ele. A troca de `gz_categoria` por
`gz_papel_ids` recortou um trecho maior do que devia.

O sintoma enganava: o traceback apontava a VIEW, e o primeiro erro
citava `paciente_views.xml`. Só depois de duas tentativas ficou claro
que o problema era o modelo, não a view.

### Por que nenhum verificador pegou

`--views` confere atributos removidos no Odoo 19. `--related` confere
tipo. **Nenhum verificava se o campo citado numa view existe no
modelo** — e é o erro mais provável depois de uma edição em bloco.

### A regra nova

`test_padrao_campo_de_view_existe_no_modelo`, no `gz_addons`.

Dois recortes, ambos por falso positivo:

- **só campos `gz_*`** — os nativos vêm de módulos que não estão no
  disco;
- **só o nível de topo do `<record>`** — view embutida
  (`<field name="linha_ids">` com `<list>` dentro) muda o modelo, e os
  campos de lá pertencem ao comodel.

Sem o segundo recorte a regra acusava seis campos que existem.

Escopo em `gz_clinica` e `gz_portal`: três campos de outros módulos
aparecem como fantasma e não são — vêm de mixin ou `_inherit` que a
varredura por regex não alcança.

**Regra com falso positivo é regra que alguém desativa.**

---

## 19.0.71.2.0 — 2026-08-30 (auditoria dos filtros)

MINOR — um achado de performance e uma limpeza.

### ACHADO MÉDIO — N+1 quadrático na cidade

`gz_localizar` fazia `search([])` — buscava **todas** as cidades — e
normalizava o nome de cada uma para comparar. E `_compute_gz_cidade` o
chamava **por contato**.

Com 500 contatos e 20 cidades: **10.000 normalizações** por gravação em
massa. O sintoma apareceria só na importação de uma base real, e como
lentidão sem causa aparente.

**A causa foi uma escolha errada de tipo.** `tokens_do_nome` devolvia
`frozenset`, o que permite comparar em Python mas **não em domínio de
busca** — por isso a varredura.

Agora `chave_do_nome` devolve texto, `gz.clinica.cidade.chave` é
armazenado e indexado, e o casamento é uma busca por igualdade.

E o compute agrupa: importar mil contatos faz tantas buscas quantas
cidades DIFERENTES houver — cinco, na prática. Antes, dez contatos da
mesma cidade nova criavam dez registros.

### Filtros de busca duplicados

Pacientes, Funcionários e Comissionados existiam **duas vezes**: no
painel e no menu de filtros. Os do menu saíram — o painel já os oferece
com contador, e filtro duplicado faz o usuário se perguntar se os dois
são a mesma coisa.

Ficou "Associados ativos", que o painel não responde (ele filtra POR
convênio, não "tem algum"), e entrou "Sem convênio" — a pergunta
inversa, útil na conferência de cadastro.

### O que a auditoria confirmou como correto

**`gz.clinica.papel` e `gz.clinica.cidade` sem `company_id`**, e é
acerto: papel é igual nas cinco unidades, e "Içara" é "Içara" para
todas. `company_id` ali faria o mesmo contato aparecer em filtros
diferentes conforme a empresa ativa.

Verificadores limpos: ordem de import, related, ACL, views, colisões.

### Testes

24 casos, incluindo o que falha se o índice da chave for removido e o
que verifica que os filtros não voltaram a duplicar.

---

## 19.0.71.1.0 — 2026-08-30 (comissionado, contrato e o recompute)

MINOR — três coisas.

### 1. "Comissionado" filtrava vazio — a causa

`agent` **não está no `@api.depends`**, e não pode estar:
`commission_oca` não é dependência declarada, e citar campo de módulo
não instalado ABORTA a instalação.

Sem recompute, marcar "Representante" não fazia nada — o
`gz_papel_ids` ficava vazio e o filtro voltava sem resultado. Foi o que
aconteceu com a Maria Silva.

A ponte no `gz_clinica_comissao` cobria só o `write`, e **não o
`create`**: contato criado já marcado nascia sem papel.

Agora `create` e `write` estão no próprio `gz_clinica`, e a ponte
duplicada foi removida — duas fontes de verdade sobre o mesmo
recompute.

### 2. "Representantes" → "Comissionados"

Trocado no papel, no filtro de busca e no dado de fábrica. A migração
**renomeia** o registro existente em vez de recriar, para preservar os
vínculos Many2many.

### 3. Filtro de tipo de contrato — RAIS

Seção nova no painel, usando `contract_type_id` do Odoo: CLT, PJ,
Permanente, Temporário, Provisório, Periódico, Integral, Meio-período —
e o que a clínica acrescentar.

**`Many2one` ao tipo, não um `Selection` com PJ e CLT.** Aquele
cobriria dois e esconderia os outros seis, e cada tipo novo exigiria
desenvolvedor.

O `gz_addons` já deriva `gz_vinculo` (clt/pj/outro) do mesmo campo,
para regra fiscal. Aqui o filtro é o tipo cru, porque a pergunta é
"quantos PJ?" e não "quantos não-CLT?".

### Sobre acumular

Já resolvido na 19.0.71.0.0, quando `gz_categoria` (Selection) virou
`gz_papel_ids` (Many2many). Paciente que também é funcionário ou
comissionado aparece nos dois filtros.

### Testes

20 casos, incluindo o comissionado ao CRIAR e ao MARCAR depois.

---

## 19.0.71.0.0 — 2026-08-30 (papéis em vez de categoria)

**MAJOR**: `gz_categoria` (Selection) virou `gz_papel_ids` (Many2many).

### O defeito, e ele era conceitual

O filtro "Pacientes" voltava vazio mesmo com contatos marcados como
paciente.

**A causa:** o contato era paciente E funcionário, e a cascata do
`Selection` escolhia um só — funcionário vinha antes. Ele sumia do
filtro mais usado da clínica.

**Cascata força escolha onde não há escolha a fazer.** Um contato tem
vários papéis ao mesmo tempo: o funcionário que se consulta aqui é
paciente também, e as duas coisas são verdade.

### `gz.clinica.papel` — modelo, não Selection

O `searchpanel` precisa de relação para um contato aparecer em mais de
um filtro. Três registros de fábrica: paciente, representante,
funcionário.

Editável, porque o nome exibido pode mudar ("Representantes" ou
"Agentes"?) e isso não deveria exigir desenvolvedor. O `codigo` não —
é o que o compute usa.

### Convênio fica fora dos papéis

Tem seção própria no painel. Tê-lo nos dois lugares significava clicar
em dois sítios para a mesma pergunta, e a seção responde melhor porque
mostra QUAL convênio.

### Migração

Funde as cidades duplicadas e **remove a coluna `gz_categoria`**. Os
papéis são recomputados na atualização, então nada se perde.

Sem ela a constraint `unique(name)` da cidade falharia — já há "ICARA"
e "Icara" na tabela.

### Testes

16 casos, incluindo o que verifica que paciente-funcionário tem os
DOIS papéis.

---

## 19.0.70.3.0 — 2026-08-30 (quatro correções no painel)

MINOR — todas de coisas que eu errei.

### 1. A seção Convênio listava TODOS os contatos

Pus `domain` na definição do campo. **O `searchpanel` ignora o domain
do campo** e lista todo o comodel — por isso apareciam os treze
contatos em vez dos cinco convênios.

O domain tem que estar **na view**, no próprio `<field>` do painel.

### 2. "Convênios" e "Outros" saíram da Categoria

Convênio tem **seção própria**. Tê-lo também na categoria significava
clicar em dois lugares para a mesma pergunta — e a seção responde
melhor, porque mostra QUAL convênio.

"Outros" agrupava tudo que não é paciente, representante nem
funcionário. **Não é categoria: é o resto** — e "Tudo" já mostra todos.

Contato sem papel clínico fica com categoria vazia, que é o
comportamento certo: ele não é nada disso.

### 3. Empresa com seleção múltipla e contadores

`company_id` vazio é o caso normal num contato — significa "vale para
todas". Sem `select="multi"`, a seção mostrava "Tudo" e uma empresa só.

### 4. Cidades duplicadas

"ICARA" e "Icara", "MORRO DA FUMACA" e "MORRO DA FUMAÇA". Duas causas
somadas:

- `gz_localizar` buscava **filtrando por `state_id`**, então contato
  com estado preenchido gerava registro separado do sem estado;
- a constraint era `unique(name, state_id)`, que permitia isso.

Agora a busca varre todas as cidades e a unicidade é **pelo nome**. A
clínica atende cinco cidades de um estado só — tratar municípios
homônimos aqui criaria o problema real para evitar um hipotético.

E grava em Title Case, para a grafia não depender de quem digitou
primeiro.

### Migração

`19.0.70.3.0/post-migrate.py` funde as duplicatas já criadas e limpa a
categoria dos que estavam como `convenio` ou `outro`.

**Sem ela a constraint nova falharia na criação** — já há duplicata na
tabela.

### Testes

5 casos novos, incluindo o que verifica o domain NA VIEW.

---

## 19.0.70.2.0 — 2026-08-30 (convênio como seção do painel)

MINOR.

### O que estava errado

Convênio **já era** seção própria, ao lado de Categoria e Empresa — mas
com `expand="0"`, nascia recolhida e parecia não existir.

São cinco convênios, um por cidade. Cabem abertos, e a pergunta
"quantos associados da Cermoful?" é tão frequente quanto "quantos
pacientes?".

O argumento de recolher vale para lista longa: painel que abre com
trinta linhas empurra a lista para fora da tela. Não é o caso.

Cidade também foi expandida, pela mesma razão.

### E um defeito que a revisão achou

`gz_convenio_id` aponta para `res.partner` **sem `domain`**. No painel
lateral, isso listaria todos os parceiros em vez dos cinco convênios.

`domain="[('is_convenio', '=', True)]"` acrescentado.

### Testes

3 casos, incluindo o que falha se alguma seção voltar a `expand="0"`.

---

## 19.0.70.1.0 — 2026-08-30 (cidade e representantes no painel)

MINOR — dois defeitos da versão anterior.

### 1. "Representantes" não aparecia — campo errado

A cascata testava `gz_agente_repasse_id`, que vive em **`hr.employee`**,
não em `res.partner`. Nunca acharia representante nenhum.

O campo certo é **`agent`**, Boolean do `commission_oca` no próprio
parceiro.

E o sintoma escondia a causa: o `searchpanel` **só mostra valores que
têm registro**, então a categoria simplesmente sumia. `expand="1"` faz
todas aparecerem, mesmo com zero — categoria ausente é pior que
categoria vazia, porque quem administra conclui que o filtro não
existe.

### 2. "Estado" no lugar de "Cidade"

`city` é `Char`, e o `searchpanel` não agrupa por texto livre. Usei
`state_id` como saída — e não serve: a clínica atende cinco cidades do
sul de Santa Catarina, e "Santa Catarina (BR)" como filtro único não
separa nada.

**`gz.clinica.cidade`** é a relação derivada do `city`. Não é cadastro
para alguém manter: as cidades nascem dos próprios contatos ao gravar.

Uma tabela de municípios do IBGE seria mais correta em teoria e pior na
prática — sete mil registros para filtrar por cinco.

**Casa sem acento e sem caixa:** "Içara", "IÇARA" e "Icara" viram um
registro só. Quem digita endereço não padroniza, e três registros para
o mesmo lugar quebrariam o filtro em vez de ajudar.

### Testes

6 casos novos, incluindo o que verifica o `expand="1"` na view.

---

## 19.0.70.0.0 — 2026-08-30 (painel de filtros nos contatos)

MINOR: dois campos derivados e um `<searchpanel>`.

### A ideia veio do `muk_contacts` — o recurso é NATIVO

`<searchpanel>` existe no Odoo desde a 13. O MUK só o configura para
empresa, país e etiquetas. Não há JavaScript envolvido, e não precisa
haver.

### Os filtros

| Painel | Campo |
|---|---|
| Categoria | `gz_categoria` — paciente, representante, funcionário, convênio, outro |
| Convênio | `gz_convenio_id` — o do vínculo ATIVO |
| Estado | `state_id` nativo |
| Empresa | `company_id`, em multiempresa |

Mais filtros de busca para o **cruzamento** que o painel não faz: o
painel mostra o papel principal, e quem precisa de "o dentista que
também é paciente" usa a busca.

### Por que um campo derivado

**O `searchpanel` não aceita Boolean** — e os marcadores da clínica são
todos booleanos, espalhados por modelos diferentes: `is_paciente` e
`is_convenio` no `res.partner`, `is_profissional_saude` no
`hr.employee`, e o representante é `gz_agente_repasse_id` no módulo de
comissão.

**A cascata tem ordem, e ela importa.** Funcionário vem antes de
paciente: o dentista que se consulta na própria clínica é os dois, e a
recepção que busca "o dentista João" quer o profissional.

Ambos armazenados e **indexados** — o painel filtra a lista inteira de
contatos, e sem índice a consulta varre a tabela a cada clique.

### Dois riscos evitados

**`gz_agente_repasse_id` NÃO entra no `@api.depends`.** Ele vive no
`gz_clinica_comissao`, que este módulo não declara como dependência —
e `depends` com campo de módulo não instalado **aborta a instalação**.
O `getattr` resolve a leitura, e a ponte cobre o recompute.

**O `xpath` usa `//field[@name='name']`**, não
`//filter[@name='type_company']`. Nome de filtro muda entre versões, e
xpath que não casa aborta a instalação. O `gz_addons` já herda esta
mesma view — copiei o alvo comprovado.

### Testes

9 casos, incluindo o que verifica se algum campo do painel é Boolean —
que quebraria em silêncio: o painel simplesmente não apareceria.

---

## 19.0.69.0.0 — 2026-08-30 (auditoria: isolamento multiempresa)

**MAJOR**: 17 record rules novas.

### ACHADO ALTO — dez modelos com dado pessoal sem isolamento

O `security.xml` afirmava, num comentário:

> "Todos os modelos operacionais filtram por company_id."

**Dizia, e não era verdade.** Dezessete modelos tinham `company_id` e
nenhuma `ir.rule` que o usasse — **dez deles com dado pessoal**:

procedimento do atendimento · exame solicitado · log de acesso ·
consentimento · indicação · lista de espera · movimento de pontos ·
pré-autorização · resgate · solicitação do portal

**O campo sozinho não isola nada.** Ele existe no registro e o Odoo não
filtra por ele sem record rule. Com cinco empresas no grupo, um usuário
com acesso a duas via os pacientes, os pontos e os exames de ambas.

É a pior forma de erro: a documentação afirmando o contrário do código.

### Duas formas de domínio, e a razão

**Operacionais:** `[('company_id', 'in', company_ids)]`.

**Catálogos compartilhados** (exames, painéis, parceiros do clube):
`['|', ('company_id', '=', False), ...]` — cadastro sem empresa é do
grupo inteiro, e sem isso cada unidade precisaria recadastrar os 142
exames.

Recompensa, sorteio e fechamento têm `company_id` obrigatório: o `=
False` seria inócuo e sugeriria compartilhamento onde não há.

### ACHADO MÉDIO — dois computes N+1 na tela mais aberta

`_compute_gz_beneficio` e `_compute_gz_espera` faziam **um `search` por
registro**. Rodam na lista de check-in e na fila da recepção: com
trinta pacientes eram trinta consultas por carregamento, e o sintoma
aparecia como "a tela demora para abrir".

Ambos passaram a fazer **uma consulta para toda a lista**, com
dicionário por chave.

### A regra que impede voltar

`test_padrao_company_id_sem_record_rule` no `gz_addons`.

Escopo em `gz_clinica` e `gz_portal`: treze modelos de outros módulos
(`gz_sign`, `gz_fechamento`, `gz_financeiro_br`, `gz_mcp`,
`whatsapp_mkt`) também estão descobertos e ficam como **achado
registrado, não corrigido**. Ampliar o escopo faria a regra nascer
vermelha — e regra que nasce falhando é regra que alguém desativa.

### O que NÃO foi possível validar

Nenhum teste foi executado dentro do Odoo. Análise estática não roda o
ORM: o isolamento real das record rules só se comprova instalando e
tentando ler dado de outra empresa.

---

## 19.0.68.0.0 — 2026-08-30 (26 painéis de exame)

MINOR — de 8 para **26 rotinas** de fábrica.

### O menu já existia

**Configurações → Painéis de exames**, criado junto com a
funcionalidade e liberado a gestor, médico e dentista. Incluir,
editar e excluir pela tela.

### As 26 rotinas

**Rotina e prevenção** — check-up do adulto, do idoso, do homem acima
de 45, da mulher, pré-operatório.

**Cardiometabólico** — perfil lipídico, diabetes, resistência à
insulina, risco cardiovascular, dor torácica.

**Órgãos e sistemas** — função renal, função hepática, tireoide,
infecção urinária, queixa digestiva, doença celíaca.

**Hematologia e nutrição** — anemia, coagulação, perfil vitamínico.

**Saúde da mulher e do homem** — pré-natal, hormonal feminino, hormonal
masculino, próstata.

**Infecciosas** — rastreio de IST, síndrome gripal, reumatológico.

### 186 referências, todas conferidas

Os nomes foram casados **exame por exame** contra o catálogo real da
tabela do parceiro. Referência a exame inexistente aborta a instalação
com "External ID not found", e o traceback aponta o arquivo sem dizer a
linha.

Um não casou na primeira passada: "Painel Respiratório - Covid-19,
Influenza A" — o nome real termina em "e B e RSV".

### Teste novo

`test_nenhum_painel_nasce_vazio`: painel sem exame não aplica nada, e
o médico concluiria que a funcionalidade não funciona.

---

## 19.0.67.2.0 — 2026-08-30 (a clínica não indica laboratório)

MINOR — e é regra de produto, não ajuste de tela.

### O que estava errado

O campo dizia, no próprio help: *"nome do laboratório ou clínica onde o
exame **será** realizado"*. Futuro — era campo de **indicação prévia**.

> "Não precisamos (nem podemos) fazer indicação de laboratório."

**Não é só desnecessário.** Indicar laboratório aproxima o produto de
INTERMEDIAÇÃO, e o convênio de desconto existe justamente por não
intermediar. É a mesma razão pela qual o clube de descontos mostra o
parceiro e um botão de rota, sem nunca rotear a transação.

### O que mudou

`laboratorio` virou **"Laboratório de origem"** — preenchido DEPOIS, ao
receber o laudo, para o médico saber de onde veio o que está lendo.

E fica **invisível enquanto o pedido está em `solicitado`**: campo em
branco no momento do pedido convida a preencher, e preencher ali é
indicar.

### Conferido

O campo não aparece no portal, na API nem no pedido impresso.

### Registrado na skill

`references/dominio.md` ganhou a regra, com a pergunta que deve ser
feita se alguém propuser "sugerir laboratório parceiro": *isso faz a
Convsul entrar na relação entre paciente e laboratório?*

---

## 19.0.67.1.0 — 2026-08-30

MINOR — o exame sai do cabeçalho.

### O que mudou

`catalogo_id` e `tipo_exame` saíram do formulário do pedido. Havia
**dois lugares** para escolher o exame: o bloco do cabeçalho e as
linhas.

Dois campos para a mesma coisa é convite a preencher um e esquecer o
outro — e o pedido sairia com um exame no cabeçalho e outro na lista.

**A lista resolve os dois casos:** um exame é uma linha, vários são
várias.

O grupo virou "Realização" e ficou com o que é do pedido como um todo —
onde foi feito e quando o resultado chegou. O QUE foi pedido está nas
linhas.

Os campos continuam no MODELO: a base tem pedidos antigos que os usam,
e removê-los perderia o histórico. Só não se preenchem mais na tela.

---

## 19.0.67.0.0 — 2026-08-30 (pedido de exame com vários itens)

**MAJOR**: dois modelos novos, oito painéis de fábrica.

### O problema

> "Essa tela não condiz com a realidade de um consultório médico.
> Raramente o médico solicita apenas 1 exame. Normalmente em um exame
> de rotina são solicitados vários."

O modelo era **um registro por exame**. Um check-up — hemograma,
glicose, colesterol, TGO, TGP, creatinina, ureia, TSH — exigia oito
cadastros, oito vezes preenchendo paciente e indicação clínica, e
gerava oito papéis para o paciente levar.

A pesquisa confirmou o desenho: os prontuários de mercado tratam pedido
como **documento com múltiplos itens**, e oferecem modelos prontos para
o que é frequente.

### `gz.clinica.exame.item`

O pedido virou o documento; os exames viraram linhas, cada uma com o
próprio resultado.

`tipo_exame` e `catalogo_id` continuam existindo e ficam ocultos quando
há itens — a base tem pedidos antigos de um exame só, e migrar tudo de
uma vez quebraria o histórico.

### `gz.clinica.exame.painel` — oito cliques viram um

Conjuntos prontos: check-up do adulto, perfil lipídico, função renal,
função hepática, tireoide, diabetes, anemia e pré-natal.

**Nascem de fábrica porque funcionalidade que nasce vazia não é
usada** — a tabela de procedimentos nasceu vazia e ficou meses assim.

Aplicar um painel **acrescenta**, não substitui: o médico combina duas
rotinas ou soma um exame avulso. Um clique que apaga trabalho é um
clique que ninguém dá duas vezes.

### O RESULTADO é texto livre — e é decisão

A tentação era criar campos por analito: hemoglobina, leucócitos,
plaquetas. Seria errado aqui:

> "O paciente sai do consultório com o pedido, escolhe qualquer
> laboratório que desejar e depois retorna com os resultados."

A clínica **não recebe dado eletrônico** — recebe o PDF que o paciente
traz. Campos estruturados exigiriam digitar trinta analitos de um
hemograma, e ninguém faz isso: ficariam vazios, e campo vazio que
deveria estar cheio é pior que campo nenhum.

O que serve: o **anexo** no chatter, **texto livre** por item — "Hb 9,2,
anemia" é a informação clínica —, e a marcação de **alterado**, que
permite achar depois quem precisa de retorno.

### Guardas

Confirmar resultado exige **todos** os itens preenchidos: pedido com
oito exames e três resultados não está pronto, e marcá-lo assim faria
o paciente ser chamado para uma consulta em que faltam dados.

### Corrigido no caminho

A primeira versão dos painéis usava "Glicemia de Jejum" e
"Triglicerídeos" — nomes que **não existem** na tabela do parceiro. São
"Glicose", e o segundo não consta. Referência a exame inexistente
abortaria a instalação com "External ID not found".

Conferidos os 28 `ref` contra o catálogo real antes de empacotar.

### Testes

11 casos em `TestPedidoMultiplo`.

---

## 19.0.66.0.0 — 2026-08-30 (exame não é procedimento)

**MAJOR**: `procedimento_id` removido do catálogo, três preços de
referência acrescentados.

### O erro que eu cometi

O catálogo tinha `procedimento_id` ligando exame a procedimento
faturável. Foi analogia errada com o faturamento — e apareceu na tela
como uma lista de procedimentos ("Aplicação de vacina", "Curativo
simples") oferecida ao lado de cada exame.

**A Convsul não vende exame e não tem laboratório:**

> "O paciente recebe a indicação de fazer o exame pelo médico, sai do
> consultório com o pedido, escolhe qualquer laboratório que desejar e
> depois retorna com os resultados. Não temos contato com essa parte."

Exame é **indicação**, não venda. O elo convidava alguém a cobrar por
algo que a clínica não executa.

### Os três preços, para ESTUDO INTERNO

`preco_particular`, `preco_parceria_externa`, `preco_parceria_interna`
— extraídos da planilha original, os 142 com valor.

Servem para análise de mercado: o que o particular paga, o que o
parceiro cobra, e o que custaria trazer o exame para dentro.

**`groups="gz_clinica.group_gestor,base.group_system"`.** Não aparecem
ao médico, ao paciente, no pedido nem em documento impresso. Preço
visível ao médico criaria a pergunta "quanto vou pagar?", que a clínica
não responde.

### Corrigido no caminho

O verificador `--views` pegou: `groups` só com `group_gestor` esconde
do **administrador do sistema**, que não está nesse grupo e teria os
dados por ACL sem ver o campo na tela.

E oito linhas da planilha trazem `—` no lugar do preço — os exames que
o parceiro não precifica. Tratados como ausentes, não como erro.

### Testes

3 casos novos, incluindo o que **falha se alguém remover o `groups`**
dos preços.

---

## 19.0.65.1.0 — 2026-08-30 (o médico alcança o catálogo)

MINOR — três bloqueios que eu mesmo criei.

### O catálogo existia e o médico não chegava nele

Os 142 exames estavam carregados desde a 19.0.59.0.0, e três coisas
impediam o uso:

**1. O menu era só de gestor.** Quem PEDE exame — médico e dentista —
não via o catálogo.

**2. `options="{'no_quick_create': True}"` no campo do pedido.** Eu
havia bloqueado para forçar o uso do catálogo. Estava errado: ele tem
142 exames e a medicina tem mais. Bloquear faria o médico desistir dele
e voltar ao texto livre — o defeito que o catálogo veio resolver.

**3. ACL do médico era `1,0,0,0`.** Sem `create`, o botão "Criar" do
Odoo não aparece nem com o `quick_create` liberado.

### Agora

| Grupo | Ler | Criar | Editar | Apagar |
|---|---|---|---|---|
| Médico | ✓ | ✓ | | |
| Dentista | ✓ | ✓ | | |
| Gestor | ✓ | ✓ | ✓ | ✓ |

**Criar sim, editar e apagar não.** O catálogo é compartilhado: um
médico corrigindo a grafia mudaria o nome para todo mundo, e apagar
levaria junto o histórico de quem já pediu aquele exame.

A criação rápida funciona porque `_rec_name` é `name` e `categoria`
tem default — sem isso, `name_create` falharia pedindo campo
obrigatório.

---

## 19.0.65.0.0 — 2026-08-30 (remessa APAGADA)

**MAJOR**: modelo, views, ACL e tabelas removidos.

### O que saiu

- `models/convenio_remessa.py` — os dois modelos
- `views/convenio_remessa_views.xml`
- 4 linhas de ACL
- as duas tabelas do banco, pela migração
- a liberação da remessa no `gz_mcp_clinica`

### Apagado, não escondido

A versão anterior tirou o menu e manteve o modelo, com o argumento de
que "as remessas já importadas são registro do que a cooperativa
informou".

**Não há remessa importada** — ambiente de testes, sem dados. Modelo
órfão só acumula manutenção, e código que ninguém usa é código que
ninguém corrige.

### A migração remove as TABELAS

Apagar o arquivo Python não apaga `gz_clinica_convenio_remessa` do
banco — nem os registros em `ir_model`, `ir_model_fields` e
`ir_model_data`.

Sem a limpeza, o modelo continuaria aparecendo em listas técnicas
(regras de acesso, campos relacionados, ferramentas do MCP) e quem
auditasse o banco encontraria um modelo que não existe no código.

A migração **conta antes de apagar**: se houver dado, o log registra
quanto foi perdido. A informação existe para alguém questionar, mesmo
com a decisão tomada.

### O texto de ajuda da UC

Mandava ir em "Convênios → Remessas", que não existe mais. Agora
explica o caminho real: Ação → Baixar modelo → Favoritos → Importar.

---

## 19.0.64.0.0 — 2026-08-30 (UC unificada, menu de Remessas removido)

**MAJOR**: modelo novo, menu removido, template de importação novo.

### O problema

Dois menus para a mesma coisa: "Remessas das cooperativas" e "Unidades
consumidoras". A linha da remessa guardava os **mesmos dados** com
outros nomes:

| Remessa | UC |
|---|---|
| `uc` | `numero` |
| `nome` | `consumidor` |
| `valor` | `valor_remessa` |
| `competencia` | `competencia_remessa` |

E o envelope por competência **atrapalhava**: a mesma UC aparecia em N
remessas, e ninguém sabia qual era a atual.

> "No fim o objetivo é ter a UC e o nome do titular. E com as UCs,
> cooperados aumentando ou diminuindo, pode-se extrair dados para
> relatórios de ativos, inativos."

### A UC absorveu o que faltava

`cpf`, `situacao` (ativo/cancelado/suspenso), `dependentes_informados`
e `data_pagamento`.

**`situacao` é o que permite o relatório de ativos e inativos** — o
objetivo declarado da unificação.

### `gz.clinica.uc.competencia` — o histórico

A UC é UMA e permanece; o que muda a cada mês é o valor, a situação e
os dependentes. A série guarda isso sem duplicar o cadastro.

É dela que sai "quantos entraram e quantos saíram". Sem a série,
"diminuiu o número de cooperados" não tem como ser medido.

**Idempotente:** reimportar a mesma competência corrige, não duplica —
o oposto do que a remessa fazia.

### Template único, com os IDs das cooperativas

`action_gz_baixar_modelo` na UC. Doze colunas, incluindo
`cooperativa_id` como identificador externo.

**A aba "Cooperativas" lista os IDs das já cadastradas.** Sem ela, quem
preenche precisa ativar o modo desenvolvedor para achá-los — e é aí que
a importação costuma morrer.

### O modelo de remessa NÃO foi apagado

Só perdeu o menu. As remessas já importadas são registro do que a
cooperativa informou, e apagá-las perderia histórico.

### Corrigido no caminho

`gz_registrar` escreve de volta na UC para espelhar a competência mais
recente. Sem guarda de contexto, aquele write dispararia o `write` da
UC de novo, **em ciclo** — e o sintoma seria travamento, não erro.

### Testes

9 casos novos em `TestUcUnificada`, incluindo a não-recursão e a
comparação entre meses.

---

## 19.0.63.2.0 — 2026-08-30 (campos de texto espremidos)

MINOR — correção de UX pedida há tempo, e a regra que impede voltar.

### O problema

Campo `Text` ou `Html` dentro de `<group>` sem `colspan="2"` é
encaixado numa das duas colunas do formulário. Um campo de várias
linhas fica com uns 200 px, espremido contra o rótulo, com o texto
quebrando a cada três palavras.

Era visível em Exames → Indicação Clínica, e estava em toda parte.

### O tamanho real

| | |
|---|---|
| `gz_clinica` + `gz_portal` | **26 campos** em 15 arquivos |
| Demais módulos do portfólio | **25 campos** em 19 arquivos |
| **Total** | **51** |

Incluindo wizards — cancelar consulta, reagendar, perfil de acesso —
onde o campo é justamente o motivo que alguém precisa digitar.

### Duas passadas, e por quê

A primeira regex tratava `<group>` de primeiro nível e pulava os que
tinham `<group>` dentro. Três casos ficaram em grupos aninhados
(`profissional_ausencia`, `clube_sorteio`).

A segunda passada usa o grupo **mais interno** — que é onde o
`colspan` tem efeito. Grupo com `<group>` dentro é contêiner de
colunas, e `colspan` ali não faria nada.

### Três `Html` sem editor

`aviso_legal` e `gz_referral_texto_portal` renderizavam como textarea
de código — o administrador via as tags HTML cruas. Ganharam
`widget="html"`.

### A regra que impede voltar

`test_padrao_campo_textual_espremido` em `gz_addons`.

**Isto é o que faz a correção durar.** Sem a regra, o defeito volta no
próximo formulário — foi corrigido pontualmente antes e reapareceu, que
é a razão de o pedido ser antigo.

---

## 19.0.63.1.0 — 2026-08-30 (mais doze procedimentos)

MINOR: carga inicial vai de 12 para **24 procedimentos**.

Pedidos por quem opera. Três dos citados já existiam — glicemia
capilar, curativo simples e nebulização.

### Os novos

| Procedimento | Valor | Autoriza |
|---|---|---|
| Controle periódico de pressão arterial | R$ 20 | |
| Avaliação antropométrica | R$ 25 | |
| Aplicação de vacina | R$ 30 | |
| Teste rápido de colesterol | R$ 35 | |
| Teste rápido Covid-19 / Influenza | R$ 60 | |
| Lavagem otológica | R$ 80 | |
| Curativo complexo | R$ 90 | ✓ |
| Sondagem vesical de alívio | R$ 90 | ✓ |
| Orientação nutricional individual | R$ 90 | |
| Hidratação venosa / soroterapia | R$ 120 | ✓ |
| Raspagem supragengival | R$ 220 | |
| Teste ergométrico | R$ 250 | ✓ |

### `exige_autorizacao` marca RISCO ou custo variável, não porte

Sondagem e soroterapia porque o material nem sempre está em estoque e
há risco de infecção. Ergométrico porque leva o paciente ao limite
cardiovascular e a sala precisa de suporte. Curativo complexo pela
cobertura especial.

### A fronteira do não invasivo

A raspagem **supra**gengival entra; a **sub**gengival não — aquela é
invasiva. Cadastrar o que não se executa convida a agendar o que não
se pode atender.

O teste que varre a carga atrás de procedimento invasivo ganhou
`subgengival`, `exodontia` e `extração` na lista.

### Cada um com seu produto

`product_id` é `required=True`. 24 procedimentos, 24 produtos, todos
pareados — conferido antes de empacotar.

---

## 19.0.63.0.2 — 2026-08-30

PATCH — cosmético, do log do deploy bem-sucedido.

`gz.clinica.voucher.wizard.procedimento` é `related` do `display_name`
do procedimento e herdava a label dele:

```
Two fields (procedimento, display_name) of gz.clinica.voucher.wizard
have the same label: Display Name.
```

`string="Procedimento"` explícito. Não quebra nada — mas confunde quem
monta view, porque dois campos aparecem com o mesmo nome na lista de
seleção.

---

## 19.0.63.0.1 — nota sobre o deploy

O `gz_clinica` **atualizou inteiro** neste deploy — carga de exames,
procedimentos, migração e todos os módulos clínicos. A falha veio no
último passo, no `gz_mcp_clinica`, e o rollback reverteu tudo.

Detalhe do erro e correção: `gz_mcp_clinica` 19.0.1.1.0.

---

## 19.0.63.0.1 — 2026-08-30

PATCH — corrige a instalação abortada.

### O erro

```
TypeError: Type of related field
res.config.settings.gz_referral_texto_portal is inconsistent with
res.company.gz_referral_texto_portal
```

Declarei o `related` como `Text`; na empresa o campo é `Html`. O tipo
tem que casar com o original.

**Falhou no `_setup_models__`, antes de tocar o banco** — nenhuma
alteração foi aplicada, e a migração não chegou a rodar.

### O que isso ensina

O verificador `--related` do `odoo-auditor` **existe exatamente para
isto** e teria pegado. Eu não o rodei depois de escrever
`config_completa.py` — rodei os outros três e assumi que este estava
coberto.

Rodado agora sobre o portfólio inteiro: nenhum outro `related` com tipo
divergente.

---

## 19.0.63.0.0 — migração de dados incluída

Acrescentado `migrations/19.0.63.0.0/post-migrate.py` depois da
auditoria pré-deploy.

**As duas constraints Python desta sessão não rodam no upgrade** — só
ao salvar. A atualização passaria limpa e o problema apareceria depois,
na primeira edição. É o pior formato de defeito: sem rastro do que o
causou.

| O que | Por quê |
|---|---|
| Um odontograma vigente por paciente | `gz_vigente` nasce True para todos; quem tinha N passaria a ter N vigentes |
| Linha executada herda a consulta do plano | `_check_consulta_na_execucao` recusaria a reedição |

Linhas executadas sem consulta de onde herdar voltam a pendente, com
aviso no log — travar a edição sem explicação seria pior.

---

## 19.0.63.0.0 — 2026-08-30 (check-in pelo celular)

**MAJOR**: campos novos na consulta e na empresa.

### Apenas horário, sem cerca geográfica

Decidido em 30/08/2026. O totem resolve a presença por estar
fisicamente na clínica; o portal não tem esse âncora, e sem regra
alguém faria check-in de casa às 6h — a recepção chamaria quem não
veio.

**Por que não geolocalização.** Cerca exige permissão no navegador,
falha em prédio com sinal ruim, e recusaria quem estacionou a duas
quadras. A janela resolve o mesmo problema sem pedir permissão nenhuma.

Padrões: **30 minutos antes, 60 depois**, configuráveis — a distância
que os associados percorrem varia entre as unidades. Passado o limite,
a decisão de atender é da recepção, não do sistema.

### Reusa a validação da recepção

`gz_portal_fazer_checkin` chama `action_fazer_checkin`, que já confere
o benefício e respeita o bloqueio configurável. Um caminho próprio
faria o portal ter regras diferentes — e a divergência apareceria como
o associado entrando na fila com carteirinha vencida.

### O motivo quando o botão não aparece

`gz_portal_checkin_motivo` diz o que dizer ao associado. Botão ausente
sem explicação faz ele ligar para perguntar.

Exceção: consulta já em sala de espera não gera motivo. Quem passou
pela recepção sabe disso, e explicar seria ruído.

### Testes

`tests/test_checkin_portal.py` — 10 casos, incluindo o reuso da
validação de benefício.

---

## 19.0.62.0.0 — 2026-08-30 (toda configuração aparece na tela)

**MAJOR**: 12 configurações expostas, botão de gerar token.

### O achado

24 campos `gz_*` em `res.company`, **12 na tela**. Os invisíveis eram
justamente os que governam o portal e as indicações.

> A tela mostrava as cores do painel de TV e o som da chamada. Não
> mostrava com quantas horas de antecedência o associado pode cancelar.

E `gz_referral_ativo` **desliga o programa de indicações inteiro** — um
interruptor de produto alcançável só editando o registro da empresa.

Já estava apontado na auditoria da especificação mestra: *"autonomia do
portal já existe e está configurável. Não é para construir — é para
expor."* Continuava não exposto.

**Quem configura é o administrador** (decidido em 30/08), e a decisão
de quanto tempo antes se pode cancelar é comercial, não técnica.

### Agora: 28 de 28 visíveis

Duas seções novas em Configurações da Clínica:

**O que o associado pode fazer sozinho** — prazos de cancelamento e
reagendamento, janela de agendamento, e as três permissões de perfil.

**Programa de indicações** — o interruptor, validade dos pontos, teto
mensal de resgates e o texto do portal.

### Token do painel gerado, não digitado

`gz_painel_token` era `Char` preenchido à mão, e quem configura escreve
qualquer coisa. Token curto ou previsível esvazia a proteção da rota do
painel — 404 sem token válido, por LGPD.

Botão "Gerar token" com `secrets.token_urlsafe`.

### O teste é a rede

`tests/test_config_completa.py` compara os campos de `res.company` com
os da view e **falha** se algum ficar de fora. Quem acrescentar
configuração e esquecer de expor descobre no teste, não meses depois.

---

## 19.0.61.1.0 — 2026-08-30 (achados da varredura de Relatórios)

MINOR: agrupamentos, filtros e valores.

### O contexto reduziu o escopo

Informado em 30/08: só **administradores** usam os relatórios, a
cooperativa **não pede** nenhum específico, e o `gz_mcp` **já supre**
análise agregada por conversa.

Por isso NÃO foram criadas pivots para os demais modelos nem um
dashboard — o caminho existe e é usado. Ficou o que era barato e de
alto valor.

### Agrupamentos que faltavam

A search oferecia data, mês e filial. Agora tem também:

**Convênio** — a ausência mais séria. A administradora precisa saber
quanto cada cooperativa consome para negociar renovação, e era a única
pergunta que o negócio realmente faz aos relatórios.

**Situação** — sem ela não havia como medir **no-show**, o indicador
operacional mais básico de uma clínica. Mais filtros diretos de Faltas
e Cancelados.

E profissional, tipo de consulta e paciente.

### Os relatórios passam a ver dinheiro

`valor_total` e `valor_beneficio_total` na pivot e na lista, com soma.

São os dois números da conversa com a cooperativa: quanto foi cobrado
dos associados, e **quanto o programa entregou de benefício**. Estavam
gravados e somáveis desde a Fase 1, e não apareciam em relatório
nenhum.

### O item duplicado do menu

"Por Data" era a MESMA action de "Atendimentos", com
`search_default_group_data` — dois itens de menu para o que um clique
resolvia.

Virou **Faturamento por Convênio**, abrindo em pivot agrupado por
cooperativa, no mês corrente. É o relatório que a administração de fato
usa.

### Testes

`tests/test_relatorios.py` — 7 casos, incluindo a soma por convênio e a
verificação de que os dois valores continuam `store=True` (se algum
deixar de ser, a pivot para de somar sem erro nenhum).

---

## 19.0.61.0.0 — 2026-08-30 (voucher, comissão e número extra)

**MAJOR**: campos novos no resgate e na linha, constraint alterada.

### B — voucher zera a linha, com o código DIGITADO

Nunca automático. O paciente pode desistir antes de usar, e desconto
aplicado sozinho exigiria estorno quando ele muda de ideia.

`action_confirmar` gera um código de oito caracteres **sem O, I, 0 e
1** — o associado dita para a recepção, e essas quatro geram a maior
parte dos erros de transcrição. `secrets` e não `random`: o código dá
direito a desconto, e gerador previsível permitiria adivinhar o de
outro.

A validação explica: código inexistente, já usado, expirado, de outro
associado, ou atendimento já faturado. A recepção precisa saber POR QUE
não funcionou.

### E o desconto NÃO retira a comissão do profissional

**O achado que mais importava proteger.** A `commission_oca` calcula
sobre o subtotal da linha — conferido em `commission_mixin.py`,
`_get_commission_amount(commission, subtotal, product, quantity)`.

Sem intervenção, o voucher reduziria a comissão **silenciosamente**, e
o profissional descobriria no fim do mês.

Quem executou o procedimento fez o mesmo trabalho. Voucher, cupom e
bonificação são liberalidade da CLÍNICA, e transferir o custo da
promoção para quem não a decidiu é injusto — e desestimula justamente
quem atende.

`gz_base_comissao` guarda o valor antes do desconto, e
`_get_commission_amount` o repõe. Desconto **negociado** com o paciente
continua reduzindo a base: ali a clínica e o profissional decidiram
juntos cobrar menos.

### Sobre reaproveitar o cupom nativo

A orientação foi usar o `loyalty` do Odoo, e ela está certa como
princípio. Mas `loyalty` é desenhado para `sale.order`, e a clínica
fatura direto em `account.move`, sem pedido de venda.

Adotá-lo exigiria depender de `sale` inteiro, criar um `sale.order` por
atendimento só para aplicar o cupom, e mapear de volta para a fatura.
Mais peça móvel do que o problema tem.

O que se aproveita do nativo é o que importa: o desconto é registrado
na linha e o valor original preservado, como o contador espera ver.

### A — indicação confirmada dá número EXTRA

Um número por indicação **confirmada**, não registrada: indicar nomes
sem que ninguém se associe daria números por preencher formulário.

**A constraint `unique(sorteio_id, paciente_id)` foi trocada** por uma
condicional em Python. Ela existia para quem tem dois vínculos de
convênio não concorrer em dobro sem ter feito nada — mas indicar É
fazer algo. Agora: um número BASE por associado, e quantos extras ele
merecer.

Sem sorteio aberto, a indicação não trava: indicar é o ato principal.

### Testes

`tests/test_voucher_comissao.py` — 16 casos, incluindo a base da
comissão ignorando o voucher e os dois números base ainda recusados.

---

## 19.0.60.0.0 — 2026-08-30 (achados da varredura Odontológica)

**MAJOR**: odontograma por paciente, execução exige consulta.

### A — um odontograma por PACIENTE, atualizado

O modelo nascia um por consulta, e `action_copiar_ultimo` arrastava o
estado adiante. Isso produzia N odontogramas por paciente, e "como está
a boca dele hoje?" exigia achar o mais recente por data.

`gz_vigente` marca o corrente; criar outro **aposenta** o anterior, que
vira histórico. Apagar não é opção: diz como a boca estava naquela
data, e é registro clínico.

`gz_do_paciente()` é o método que as telas devem usar. Buscar o mais
recente por data funciona até alguém corrigir a data de um registro
antigo — e aí a tela mostra o odontograma errado sem erro nenhum.

**Constraint em Python, não SQL.** A versão em SQL seria `EXCLUDE
(paciente_id WITH =)`, que exige a extensão `btree_gist` no Postgres —
e uma instalação sem ela falharia na criação da tabela, com mensagem de
banco que não diz nada.

### D — executar SEMPRE exige consulta

> "Sempre tem que ter uma consulta. É nela que se faz a avaliação."

A versão anterior avisava no chatter e seguia, porque marcar executado
é ato clínico. Mas a regra é do negócio: sem consulta não há cobrança,
e o procedimento sai de graça sem ninguém decidir isso.

### E o inverso: nem toda consulta gera cobrança

> "Às vezes a pessoa vai ao médico, faz uma consulta e o médico dá uma
> receita. Não tem procedimentos, nem coparticipação, nem faturas."

Isso já funcionava — `gz_fatura_pendente` exige `valor_total` — mas
faltava **dizer na tela**. `gz_sem_cobranca_motivo` explica: "Só
consulta", "Tudo incluído no convênio" ou "Isento".

Sem o texto, a recepção olha um atendimento sem valor e se pergunta se
esqueceu de lançar algo.

### Corrigido: `except UserError: pass`

`action_criar_plano` engolia TRÊS erros distintos de
`action_gerar_do_odontograma` — inclusive "sem odontograma vinculado",
que é bug e não caso normal.

O dentista clicava, o plano nascia vazio, e não sabia se foi porque não
há cárie ou porque algo quebrou. Agora o motivo vai para o chatter.

### Testes

`tests/test_odontograma_paciente.py` — 13 casos, incluindo o histórico
que não é apagado e a consulta só com receita que não vira pendência.

---

## 19.0.59.0.0 — 2026-08-30 (catálogo de exames e carga inicial)

**MAJOR**: modelo novo, carga de dados na instalação.

### O achado

`gz.clinica.exame.tipo_exame` era `Char` livre — o médico digitava o
nome. Isso impedia ligar o exame à coparticipação do convênio e
responder "quais exames mais pedimos".

`gz.clinica.exame` é o **pedido**: tem paciente, consulta, estado e
resultado. Faltava a lista do que existe para pedir.

### `gz.clinica.exame.catalogo`

Catálogo separado de `gz.clinica.procedimento`, e a razão é
operacional: são **algumas centenas** de exames contra **algumas
dezenas** de procedimentos, com origens diferentes — o exame vem da
tabela do laboratório parceiro, o procedimento é o que a clínica
executa. Misturar faria a lista de procedimentos ficar impossível de
navegar.

O elo existe quando precisa: `procedimento_id` liga o exame a um
procedimento faturável, e traz a coparticipação.

### Carga inicial: 142 exames

Extraídos da tabela real do parceiro. **Só código e nome** — a clínica
não tem laboratório, e os preços de parceria mudam a cada negociação;
guardá-los criaria uma tabela que envelhece sem ninguém perceber.

**A unicidade é pelo NOME, não pelo código.** Conferido na planilha:
os nomes são únicos, e treze linhas compartilham código — oito sem
código nenhum (Covid-19, Influenza, Prova do Laço) e cinco pares
legítimos como "TSH (DB)" e "TSH (Urgente)". Constraint por código
recusaria a carga inteira.

O `id` externo também vem do nome: id duplicado faria a carga
sobrescrever registros diferentes entre si.

### Carga inicial: 12 procedimentos não invasivos

ECG, MAPA, Holter, espirometria, glicemia capilar, oximetria, curativo,
injetável, retirada de pontos, nebulização, profilaxia dentária e
flúor.

Nada que exija centro cirúrgico: a clínica não faz, e cadastrar o que
não se executa convida a agendar o que não se pode atender. Há teste
que falha se um procedimento invasivo entrar.

**Cada um vem com seu `product.product`** — `product_id` é
`required=True`, conferido antes de escrever, e sem o produto a
instalação inteira falharia. Os produtos nascem sem conta de receita:
ela varia entre as cinco empresas.

`exige_autorizacao` marcado no MAPA e no Holter — o aparelho sai da
clínica.

### Modelo em branco baixável

`action_gz_baixar_modelo`, no mesmo padrão da remessa: nomes técnicos
na linha 2 (que é o que o import nativo do Odoo procura) e aba de
instruções explicando cada coluna.

A instrução diz como ATUALIZAR em vez de criar — importar a coluna `id`
com o identificador externo. Sem ela, cada importação cria registros
novos e o nome duplicado é recusado.

### `noupdate="1"` nas duas cargas

Preço, nome ou desativação ajustados pela clínica não voltam ao padrão
na próxima atualização do módulo.

### Testes

`tests/test_exame_catalogo.py` — 12 casos, incluindo o código repetido
permitido, o exame sem código carregado, e a varredura que recusa
procedimento invasivo na carga.

---

## 19.0.58.0.0 — 2026-08-30 (achados da varredura da Triagem)

**MAJOR**: constraints novas, campos de tempo, série histórica.

### CORREÇÃO DE RUMO — risco clínico não reordena a fila

A versão 19.0.57.0.0, publicada nesta mesma sessão, dava peso 20 ao
alerta clínico na ordenação da fila. **Estava errado**, e a correção
veio de quem opera:

> "Reordena se é idoso, gestante, PCD. Não atendemos urgências e
> emergências, mas respeitamos prioridades. As classificações e riscos
> ficam no prontuário da triagem e aparecem na consulta."

A distinção importa: reordenar por risco é protocolo de pronto-socorro,
e prometeria um atendimento que esta clínica não presta. Quem tem PA
190/120 precisa de emergência — subir na fila da consulta eletiva não
é a resposta.

**O alerta continua VISÍVEL** na fila e na consulta. Sinalizar é
informar quem atende; reordenar seria assumir um papel que a clínica
não tem.

`prioridade` passa a ser 10 (preferência legal) ou 0.

### Validação dos sinais vitais

`temperatura` era `Float` e `pressao_sistolica` era `Integer`, sem
faixa nenhuma. PA 1900 e temperatura 365 entravam e disparavam alerta
vermelho falso. Pior: temperatura 3,7 não disparava nada, porque a
regra de hipotermia exigia `> 0 and < 35.5`.

**Alerta falso treina quem atende a ignorar os verdadeiros** — o pior
desfecho de uma verificação.

As faixas são de **plausibilidade, não de normalidade**: PA sistólica
até 300 passa, porque crise hipertensiva documentada chega lá;
temperatura de 28 °C passa, porque hipotermia sobrevivível existe.
Recusar o caso extremo real seria recusar justamente o que mais precisa
de registro.

Mais uma constraint de coerência: **sistólica > diastólica**. Inverter
os dois é o erro de digitação mais comum, e passa por qualquer faixa
porque ambos os números são plausíveis isoladamente.

### Tempo de triagem

`hora_fim` e `duracao_min` (armazenado). A triagem é o gargalo típico
de uma clínica e não era medida.

### Série histórica de sinais vitais

`res.partner.gz_serie_sinais_vitais()`. Peso, altura, IMC e PA ficavam
presos na triagem do dia — quem quisesse ver a evolução de um
hipertenso abria triagem por triagem.

**Método e não `One2many`:** a série é longa e só interessa quando
alguém pergunta; armazenada, carregaria todas as triagens em toda
leitura do parceiro.

### `is_odontologica` sugerido pelo tipo de consulta

Era só manual: esquecer de marcar fazia o dentista receber o paciente
sem a anamnese que evita osteonecrose por bifosfonato.

**`onchange` e não `compute`** — há triagem odontológica em consulta
que o sistema não classifica como tal, e travar obrigaria a burlar.

### Corrigido no caminho

`action_finalizar_triagem` não existe — o método é
`action_concluir_triagem(triagem_data=None)`. Um `super()` para método
inexistente teria criado um caminho que nunca roda, sem erro nenhum.

E o valor do Selection é `odontologica`, com A. Supor `odontologico`
faria a sugestão nunca disparar, em silêncio.

### Testes

`tests/test_triagem_qualidade.py` — 17 casos, incluindo o caso extremo
REAL que passa, a pressão invertida recusada, e a regressão da correção
de rumo (alerta clínico com prioridade zero).

---

## 19.0.57.0.0 — 2026-08-30 (achados da varredura da Sala de Espera)

**MAJOR**: campos novos na fila e na consulta, três configurações.

### Achado 1 — não existia tempo de espera

`hora_entrada_fila` e `hora_chamada` estavam gravados desde sempre, e a
diferença entre os dois **nunca era calculada**. Grep de `tempo_espera`
voltava vazio no módulo inteiro.

A sala de espera é o setor onde o tempo É o serviço, e o sistema não
sabia responder quanto alguém está esperando agora nem qual foi a média
do dia.

**Dois campos, e a razão:**

| Campo | Armazenado | Responde |
|---|---|---|
| `tempo_espera_min` | não | quem está esperando demais AGORA |
| `tempo_esperado_min` | **sim** | qual foi a espera média em julho |

Um campo só não faz as duas coisas: não armazenado não agrega em pivot;
armazenado não acompanha o relógio.

### Os limiares vieram de pesquisa

Pacientes consideram aceitável esperar **de 15 a 30 minutos** após o
horário marcado, e além disso começa a sensação de desorganização. O
PL 5088/19 propõe 30 como máximo.

Padrões: **20 min (amarelo) e 40 min (vermelho)**, configuráveis. O
amarelo ANTES do limite dá à recepção tempo de agir, não só de
constatar.

### Achado 2 — a triagem não reordenava a fila

A triagem detectava PA 190/120, escrevia o alerta, e a ordem era
`is_preferencial desc, data_hora asc` — gestante, idoso e PCD, **não
risco clínico**. Quem chegava com sinais alterados esperava igual a
quem veio para rotina.

`prioridade` (computada, armazenada) com pesos:

| Peso | Critério |
|---|---|
| 20 | alerta clínico da triagem |
| 10 | preferência legal |
| 0 | ordem de chegada |

**Inteiro e não booleanos ordenados**, com espaço entre os valores: se
um dia houver "urgência declarada pelo profissional", ela entra em 30
sem renumerar o resto.

E a ordem saiu do controller para o `_order` do modelo — estava
escondida em `_buscar_fila`, e qualquer outra tela usaria ordem
diferente.

### Também nesta rodada

- **`chamado_por_id`** — "ninguém me chamou" passa a ter resposta.
- **Painel: seis por consultório**, configurável. Fixo em dez, o
  décimo primeiro paciente sumia da TV sem explicação.
- **A fila mostra valor a receber e "falta faturar"** — é o último
  ponto em que o associado ainda está na clínica.
- **`gz_posicao_na_fila`** para o portal, contando pela MESMA ordem da
  fila.

### Descoberto ao implementar

A tela "Fila de Atendimento" que a recepção usa lista
`gz.clinica.consulta`, **não** `gz.clinica.fila`. Sem espelhar o tempo
na consulta, ele existiria só na tela que ninguém abre.

### Testes

`tests/test_fila_espera.py` — 17 casos, incluindo a posição respeitando
a prioridade e o `tempo_esperado_min` sendo armazenado.

---

## 19.0.56.0.0 — 2026-08-30 (achados da varredura da Recepção)

**MAJOR**: campos novos na consulta, configuração nova, campo no
procedimento.

### Achado 1 — o check-in não validava benefício

`action_fazer_checkin` mudava o estado, gravava a hora e registrava no
chatter. **Não conferia nada** — grep de `convenio` e `gz_situacao` em
`consulta_fluxo.py` voltava vazio.

O associado com carteirinha vencida passava, era triado, atendido, e a
divergência aparecia na cobrança — quando já não dava para resolver.

**O dado sempre existiu**: `paciente_convenio` computa a situação e
`gz.clinica.uc` compara cobrado × cadastrado. Faltava exibir.

Agora há semáforo com motivo:

| | Quando |
|---|---|
| 🟢 válido | vínculo ativo, carteirinha na validade |
| 🟡 conferir | vence em até 30 dias · UC com divergência |
| 🔴 sem benefício | vínculo inativo · carteirinha vencida |

Na **lista de check-in** (linha colorida), no **wizard** (alerta antes
dos dados) e no **chatter** quando alguém segue mesmo com alerta.

**A situação é da data da CONSULTA**, não de hoje: reprocessar
atendimento de ontem devolve a situação de ontem.

### Bloquear é CONFIGURÁVEL — decisão de 30/08

`gz_checkin_bloqueia_sem_beneficio` em Configurações da Clínica,
**desativado por padrão**.

Urgência não pode parar por cadastro, e trava rígida é contornada por
fora do sistema — o que é pior que não ter. Desativado, a recepção vê o
vermelho e decide.

O bloqueio **não pega o amarelo**: carteirinha que vence em 20 dias
ainda é válida hoje, e travar seria recusar quem tem direito.

### Achado 2 — finalizar não sinalizava fatura pendente

`action_finalizar_atendimento` não tocava em faturamento. A cobrança
dependia de alguém LEMBRAR de gerar a fatura — e procedimento executado
sem cobrança é perda silenciosa: ninguém reclama de não ter sido
cobrado.

`gz_fatura_pendente` (armazenado, portanto filtrável) marca atendimento
finalizado, com valor e sem fatura. E o chatter avisa na finalização.

**Não fatura sozinho** — a confirmação humana continua sendo da
recepção.

### Receber na recepção — decisão de 30/08

Botão **Receber** na consulta, abrindo `account.payment.register` com o
contexto pronto. A recepcionista escolhe dinheiro, PIX ou cartão pelo
fluxo normal do `account`.

Eram três telas; agora é uma. Recusa em rascunho: o documento fiscal
precisa existir quando o dinheiro entra.

### Autorização de procedimento — decisão de 30/08

`gz.clinica.procedimento.exige_autorizacao`. A exigência é do **ato**,
não do atendimento: marcada uma vez no cadastro, vale para todo
paciente e todo profissional.

Substitui o antipadrão `gz_convenio_conferir` (Boolean solto na
consulta) que a especificação mestra descreve em §36. O fluxo de
liberação em si é a próxima fase.

### Corrigido no caminho

Ordem de import: `checkin_beneficio` usa campos de
`consulta_faturamento` e eu o havia posto antes. O verificador
`--ordem` pegou.

E `invisible="fatura_id.state"` não funciona no Odoo 19 — o validador
exige que todo nome seja campo do MODELO. Criados `fatura_id_state`
(related) e `fatura_paga` (compute).

### Testes

`tests/test_checkin_beneficio.py` — 18 casos, incluindo a situação
sendo da data da consulta, o bloqueio não pegando o amarelo, e receber
recusando fatura em rascunho.

---

## 19.0.55.1.1 — 2026-08-30

PATCH — menu que faltava.

### Corrigido

**`action_convenio_remessa` não tinha menu.** Existia em
`convenio_remessa_views.xml` com lista, formulário e texto de ajuda, e
nenhum `menuitem` a chamava.

É o MESMO defeito que `gz.clinica.procedimento` tinha — tela pronta,
inalcançável. E aqui era pior: a remessa é o **primeiro passo** do
cadastro, porque as UCs nascem dela. Sem menu, não havia como começar.

Agora em Clínica → Configurações da Clínica → **Remessas das
cooperativas**, antes de Unidades consumidoras.

---

## 19.0.55.1.0 — 2026-08-30 (conferência do titular da UC)

MINOR.

### O que faz

Quando o vínculo é de **TITULAR**, compara o nome do cadastro com o
consumidor que a cooperativa informou para aquela UC. Divergindo,
avisa — no momento da escolha e numa coluna que persiste.

**Não bloqueia.** A UC pode legitimamente estar no nome do cônjuge, do
pai, de quem assinou a conta de luz. Travar isso mandaria a recepção
resolver por fora do sistema, que é pior do que não avisar.

Mas divergência costuma significar UC TROCADA, e descobrir isso só na
conciliação do mês seguinte é caro: o associado some da remessa e
ninguém sabe por quê.

### Só para titular

Dependente com nome diferente do consumidor é o caso **normal**.
Acusar aí treinaria o operador a ignorar o aviso — e aí ele não veria a
UC trocada do titular, que é o que interessa.

### O critério: dois tokens em comum

Escolhido testando casos do relatório real da CERGAPA:

| Cadastro | UC | Resultado |
|---|---|---|
| Adão Nuncio Feliciano | ADAO NUNCIO FELICIANO | bate |
| Adao Feliciano | ADAO NUNCIO FELICIANO | bate |
| ADAO N FELICIANO | ADAO NUNCIO FELICIANO | bate |
| João da Silva | JOAO SILVA | bate |
| Maria Luiza Zomer | GEOVANE ZOMER | **avisa** |
| Pedro Alves | ANDRE KONS | **avisa** |

Acento e maiúscula são normalizados; conectivos (de, da, dos) não
contam; palavra de uma letra não conta, para abreviação não virar
divergência.

**Exigir igualdade completa acusaria toda abreviação**, e o operador
aprenderia a ignorar — o pior desfecho de uma verificação.

UC sem consumidor não gera alerta: sem dado para comparar, não se
acusa nada.

### Testes

12 casos em `TestAlertaTitular`, incluindo o alerta que NÃO bloqueia o
salvamento e o que some ao virar dependente.

---

## 19.0.55.0.0 — 2026-08-30 (UC como registro, e o modelo em branco)

**MAJOR**: modelo novo, `uc_id` no vínculo de convênio.

### O problema, com número

Analisado o relatório real da CERGAPA, competência 07/2026: **213 UCs,
R$ 9.044,00** — a soma extraída bate exatamente com o Total Geral.

Os números têm de 9 a 12 caracteres, com pontos e hífen:
`996.091-30`, `3.249.091-84`, `4.412.091-01`. Digitar isso à mão erra,
e o erro só aparece na conciliação do mês seguinte, quando a UC não
casa e o associado some da remessa.

E os valores revelam a regra: são múltiplos da mensalidade.

| Valor | Pessoas | UCs |
|---|---|---|
| R$ 36 | 1 | 181 |
| R$ 72 | 2 | 22 |
| R$ 108 | 3 | 4 |
| R$ 144 | 4 | 3 |

**O valor cobrado diz quantas pessoas há na UC.**

### `gz.clinica.uc`

A UC vira registro, criado pela IMPORTAÇÃO da remessa — não digitado.
`numero_digitos` (indexado) guarda só os algarismos, e é por ele que a
remessa casa: `996.091-30` e `0996.091-30` são a mesma UC, e como texto
seriam duas. Mesmo raciocínio do sinal de CNPJ em `mcp_banco.py`.

**A conferência é o que a remessa passa a entregar:** compara quantas
pessoas a cooperativa cobra com quantas estão cadastradas. UC a R$ 72
com uma pessoa significa dependente faltando — e hoje a recepção só
descobre isso quando ele chega e não está no sistema.

Nada é corrigido sozinho. A tela sinaliza e alguém decide.

### Carteirinha É a UC

Para cooperativa, `uc_id` substitui o campo de texto. Deixa de ser
convenção que alguém pode quebrar e passa a ser o mesmo registro.

### Modelo em branco, baixável

`action_gz_baixar_modelo` gera a planilha com as colunas que o
importador aceita, em duas abas: dados prontos para colar, e instruções
com o que cada coluna significa.

**Existe porque o importador procurava nomes técnicos exatos e não
havia como descobrir quais são.** Quem preenchia adivinhava, errava um
acento, e a importação recusava sem dizer o que faltava.

Testado: o modelo gerado é reconhecido pelo próprio importador —
cabeçalho na linha 2, oito de oito colunas mapeadas.

### Resolve o cadastro fora de ordem

Cadastrar o dependente antes do titular deixava a UC vazia, porque o
`_onchange` copiava do vínculo do titular. Com a UC importada, ela
existe antes de qualquer associado.

### Testes

`tests/test_uc.py` — 13 casos, incluindo a UC não duplicando por
formatação e o arredondamento que não perde pessoa (R$ 108 ÷ 36 dá
2.9999 em ponto flutuante).

---

## 19.0.54.0.0 — 2026-08-30 (família da UC)

**MAJOR**: `nome_titular` (Char) virou `titular_id` (Many2one). Campo
antigo removido — sem migração, por decisão: ambiente de testes.

### O defeito, encontrado com cadastro real

O portal mostrava **R$ 36** quando havia titular e dependente na mesma
UC. Deveria ser R$ 72. Duas causas:

**1. `nome_titular` era texto livre.** Dava para escrever o nome de
alguém que NÃO EXISTE como paciente — e aí o dependente não pode ser
atendido: não há registro para consulta, receita, prontuário nem
cobrança.

O nome do campo induzia ao erro: "Nome do Titular" numa linha marcada
como dependente é ambíguo, e quem lê rápido preenche com o nome do
DEPENDENTE, invertendo o vínculo. Foi o que aconteceu.

**2. A família era contada por `child_ids`.** O vínculo de convênio é
outro registro, e quem define a família aqui é a **UC** — não o
cadastro de contato.

### O que mudou

- **`titular_id`** (Many2one para `res.partner`), obrigatório quando a
  titularidade é dependente. O cadastro errado deixa de ser possível.
- **Constraints**: dependente exige titular; titular não tem titular;
  ninguém é titular de si mesmo.
- **`_onchange_titular_id`** preenche o `parent_id` e copia a UC do
  titular — a UC é dele e a família herda, que é como a cooperativa
  funciona. Copiar evita digitar número diferente e a remessa não bater.
- **`gz_familia_do_titular` e `gz_mensalidade_da_familia`** — fonte
  única de "quem está na minha UC". Funciona nos dois sentidos: o
  dependente que acessa vê a mesma conta do titular.

### Testes

`tests/test_familia_uc.py` — 11 casos, incluindo o filho sem vínculo
que NÃO paga e o dependente vendo a mesma conta.

---

## 19.0.53.1.0 — 2026-08-30 (Fase 3: faturamento no app)

MINOR: dois endpoints no jsonrpc.

### O que resolve

O `api_v1` (REST) já tinha `/precos` e `/cobrancas`. O `app_api`
(jsonrpc) — que é o controller do aplicativo — tinha **zero**
referências a faturamento. O app mostraria consulta e receita, e nada
sobre dinheiro.

### `POST /api/clinica/precos`

Quanto ESTE paciente paga por cada procedimento. Com
`procedimento_id`, devolve um; sem, a tabela dos ativos.

**O momento em que o preço importa não é o agendamento** — é a
indicação. A coparticipação nasce do procedimento, e o procedimento
nasce depois da consulta, quando o profissional indica e o paciente
decide se faz.

### `POST /api/clinica/cobrancas`

Faturas e atendimentos do titular e dependentes, com o detalhe por
procedimento — e um `resumo` com **`beneficio_ano`**.

Sem esse número o app mostra só despesa, e o programa parece cobrança
em vez de benefício. É o argumento que sustenta a renovação, e é o
mesmo que o portal já exibe.

Associado sem movimento recebe zero e listas vazias, não chave ausente:
o app novo abre antes de qualquer atendimento, e chave faltando o
quebraria.

### Uma fonte de verdade

Quatro superfícies chamam `gz_preco_para`: backend, portal, API REST e
agora o jsonrpc. Há teste comparando o preço do app com o do modelo —
se divergir, alguém escreveu cálculo próprio, e o app passaria a
prometer um valor que a recepção não cobra.

### Testes

`tests/test_app_api_faturamento.py` — 10 casos.

---

## 19.0.53.0.0 — 2026-08-30 (Fase 1: orçamento ↔ convênio ↔ cobrança)

**MAJOR**: campos novos na linha do plano; executar passa a gerar
cobrança.

### Os dois problemas, que eram o mesmo

**1.** `plano.tratamento.linha` preenchia `valor_unitario` pela lista de
preços do paciente ou pelo preço do produto — **nunca pela regra do
convênio**. O dentista lançava R$ 250 e o associado, que pagaria R$ 80,
não ficava sabendo. Isso apaga o argumento comercial do programa
exatamente no instante em que a pessoa decide se faz.

**2.** `linha.executado` e `gz.clinica.consulta.procedimento` eram DUAS
fontes do que foi feito, sem ligação. Marcar executado não gerava
cobrança; alguém teria que digitar de novo, e as listas divergiriam na
primeira semana.

Numa fase só porque são o mesmo ciclo: **indica → decide → executa →
cobra**.

### O que mudou

- A linha ganha `valor_particular`, `valor_beneficio`, `tipo_valor` e
  `regra_id`, **congelados** na criação. O orçamento tem validade e o
  paciente aprova semanas depois — sem congelar, o valor aprovado seria
  o de hoje, não o que ele viu.
- `_onchange_procedimento_id` chama `super()` e depois aplica a regra:
  onde não há convênio, o comportamento anterior continua valendo.
- `valor_unitario` continua **editável** — negociação existe, e travar
  obrigaria a recepção a burlar o sistema por fora.
- Marcar executado cria a `consulta.procedimento` com os valores do
  **orçamento aprovado**, não os da tabela de hoje.
- Desmarcar remove a cobrança — mas **não depois de faturada**: o
  cliente tem o documento na mão.
- Sem consulta de execução, avisa no chatter e **não trava**: marcar
  executado é ato clínico, e travá-lo por causa do financeiro
  inverteria a prioridade.
- `action_atualizar_precos_convenio` reaplica a regra às linhas não
  executadas, só em rascunho ou apresentado.

### Serve ao médico também

O `plano.tratamento` aceita `consulta_id` sem odontograma. O clínico
que indica exame passa a ter onde registrar valor — mesmo modelo, sem
odontograma preenchido.

### Testes

`tests/test_plano_convenio.py` — 13 casos, incluindo o ciclo completo
(indica → aprova → executa → fatura) e o que prova que a cobrança usa o
preço **aprovado**, não o vigente na execução.

---

## 19.0.52.0.0 — 2026-08-30 (faturamento do atendimento)

**MAJOR**: modelo novo, campos na consulta, dois endpoints na API.

### O buraco

`gz.clinica.consulta` tinha `fatura_id` e `isento_fatura` declarados
desde sempre e **nada os preenchia** — grep confirmava: só a declaração
e a view. O eletrocardiograma de R$ 35 não tinha onde ser registrado nem
como virar cobrança.

### `gz.clinica.consulta.procedimento`

Uma linha por procedimento executado, com os valores **congelados**:
preço particular, valor do associado, benefício do convênio, tipo e a
regra que vigia no dia.

**Copiados, não relacionados.** Se o convênio trocar R$ 35 por R$ 40
amanhã, o atendimento de hoje continua R$ 35. Um `related` faria o
histórico mudar sozinho, e a discussão com o associado seria sobre um
valor que ninguém consegue reconstituir.

Linha de atendimento já faturado não muda — o cliente tem o documento
na mão. Só a observação continua editável, porque é anotação.

### `gz_preco_para` — fonte única

`convenio.coparticipacao.gz_preco_para(paciente, procedimento, data)`
devolve tipo, preço particular, valor do associado e benefício.

Backend, portal e API chamam daqui. Três implementações divergiriam — e
a divergência apareceria como o app prometendo R$ 35 e a recepção
cobrando R$ 40.

### `tipo_valor` e vigência na coparticipação

Quatro tipos: `incluido`, `valor_fixo`, `percentual`, `particular`. Sem
isso, "incluído no convênio" e "zero reais" eram indistinguíveis, e o
portal não podia escrever "Sem custo adicional".

A unicidade simples deu lugar a **constraint de sobreposição**: duas
regras valendo no mesmo dia fariam o valor depender da ordem da busca.
Agora dá para encerrar uma regra e criar outra, preservando o histórico
de por que o preço mudou.

### A fatura

`action_gerar_fatura` cria em **RASCUNHO**, no nome do **titular**, com
o nome do atendido na descrição da linha quando for dependente.

**Nada fatura sozinho** — decidido em 30/08/2026: a recepção confere e
gera. Cobrança automática sem alguém olhando é o caminho mais curto
para faturar o que não foi feito, e o associado descobrir na fatura.

Procedimento incluído **não vira linha de zero**: linha zerada polui a
fatura e confunde quem confere. O que o convênio absorveu fica no
atendimento, e o portal mostra de lá.

### API — pensando no aplicativo

- **`GET /api/v1/clinica/cobrancas`** — faturas e atendimentos do
  titular e dependentes, com `valor_beneficio` junto. Sem ele o app
  mostra "R$ 35" e o programa parece cobrança em vez de benefício.
- **`GET /api/v1/clinica/precos`** — quanto ESTE paciente paga por cada
  procedimento, antes de agendar. Valor que só aparece na recepção é o
  que gera discussão no balcão.

Os dois chamam `gz_preco_para`. `gz_preview_faturamento` mostra o que
seria cobrado sem criar documento.

### Corrigido no caminho

- Ordem de import: `consulta_faturamento` faz `_inherit` de `consulta` e
  eu o havia posto antes. O verificador `--ordem` pegou.
- `_erro(mensagem, codigo, status)` — a ordem não é a óbvia; conferida
  antes de chamar.

---

## 19.0.51.0.2 — 2026-08-30

PATCH — segundo erro que abortava a instalação, no mesmo botão.

### Corrigido

O botão estatístico do sorteio tinha
`context="{'search_default_sorteio_id': active_id}"`.

O validador de views do Odoo 19 confere que todo nome usado no contexto
exista como CAMPO do modelo. `active_id` não é campo — é variável de
ambiente da AÇÃO, disponível quando ela abre a view, não quando a view
é validada.

**A mensagem do Odoo desorienta:** fala em "inconsistência de direitos
de acesso" e lista grupos, quando o problema é que o nome não existe.

Os participantes viraram uma ABA no próprio formulário. Melhor que o
botão: quem confere o sorteio quer ver os números sem sair da tela.

---

## 19.0.51.0.1 — 2026-08-30

PATCH — corrige erro que ABORTAVA a instalação.

### Corrigido

`action_sorteio_numero` era referenciada por `%(...)d` num botão
estatístico e estava declarada 90 linhas ABAIXO, no mesmo arquivo.

O Odoo resolve esses marcadores ENQUANTO carrega, linha a linha:
`ValueError: External ID not found in the system`, e a base inteira
deixa de subir.

O que torna o erro caro é a mensagem — o traceback despeja o
FORMULÁRIO que referencia, não a action que falta. Quem depura procura
no lugar errado.

---

## 19.0.51.0.0 — 2026-08-30 (clube de descontos e sorteio)

**MAJOR**: três modelos novos, dois menus.

### Clube de descontos

`gz.clinica.parceiro.desconto` — o parceiro é um `res.partner`, não um
cadastro paralelo: endereço, telefone e site já existem lá, e recriá-los
daria dois lugares para atualizar quando a ótica mudar de esquina.

Modelo SEPARADO do parceiro porque o mesmo estabelecimento pode ter
benefício diferente por convênio — a ótica dá 25% ao Convsul e 40% ao
ConvMais. Campos no parceiro obrigariam um cadastro por convênio.

**Percentual OU descrição.** "15%" e "primeira sessão gratuita" são
igualmente válidos; forçar tudo em percentual excluiria metade dos
parceiros ou geraria números inventados.

**A clínica não intermedeia.** Não há reserva, cupom nem repasse — ter
esses campos convidaria alguém a construí-los, e a intermediação é o que
aproxima o produto da promessa de entrega, que caracteriza assunção de
risco.

**Vigência filtrada na LEITURA**, não por cron que desativa: parceria
vencida ontem some hoje. Um cron diário deixaria a janela aberta até a
próxima madrugada, e o associado iria ao parceiro com desconto que
acabou.

### Sorteio

`gz.clinica.sorteio` e `gz.clinica.sorteio.numero`.

**Todo associado ativo ganha um número de seis dígitos, novo a cada
sorteio.** Gerado na ABERTURA, não continuamente — dá um instante em
que a lista de participantes congela; quem se associar depois entra no
próximo.

Aleatório e não sequencial: sequencial deixaria óbvio quem entrou
primeiro, e o associado 000001 se sentiria marcado.

**A apuração é MANUAL, e é decisão.** Sorteio automático de madrugada
não responde "como sei que não foi combinado?". O sistema guarda o
número, quem registrou e quando; o sorteio acontece no canal de
divulgação, à vista.

Número sem dono REGISTRA em vez de recusar: a faixa pode ser maior que
a de participantes, e a decisão de sortear de novo é de quem organiza.

**Associado inativo não concorre** — ganhador que já saiu é o pior
desfecho possível.

### Corrigido no caminho

`<group expand=...>` e `<group string=...>` dentro de `<search>` foram
removidos na v19 e ABORTAM a instalação. O verificador pegou antes do
deploy — no `<form>` o mesmo `string` é normal, que é o que torna o erro
fácil de cometer.

---

## 19.0.50.0.0 — 2026-08-30 (convênio comercial)

**MAJOR**: modelos novos e campos no convênio.

### O achado que destravou tudo

**`gz.clinica.procedimento` não tinha menu.** A `action_procedimento`
existe em `tipo_consulta_views.xml` desde sempre, com lista e
formulário prontos, e nenhum `menuitem` a chamava.

Modelo alcançável só por Many2one de outra tela: dava para ESCOLHER um
procedimento, nunca para CADASTRAR. Por isso a tabela nasceu vazia — e
por isso a coparticipação acabou como texto fixo no template do portal,
já que não havia o que referenciar.

Uma linha de XML resolveu.

### Acrescentado no convênio (`res.partner`)

Tudo CONFIGURÁVEL: "Convsul" e "ConvMais" são dois registros deste
modelo, não duas classes. O dia em que a clínica criar um terceiro,
ninguém precisa de programador.

- `valor_mensalidade` e `valor_dependente` — cada cooperativa parceira
  com o seu valor
- `forma_cobranca` — energia, folha, boleto, débito
- **`modalidade`** — `incluso` ou `desconto`
- `aviso_legal` e `como_cancelar` (Html, traduzíveis)
- `logo`, `telefone_autorizacao`, `site`

### `modalidade` — a decisão jurídica

Pesquisa de 30/08/2026: a ANS afirma que convênio de desconto não se
enquadra no regime dos planos privados, por não haver cobertura de
risco. Mas o STJ manteve a competência dela para regulá-los, porque
oferecem rede credenciada. **A fronteira não é o nome — é o risco.**

`incluso`: o associado consulta quando quiser pela mensalidade. Quem
consulta dez vezes custa mais do que paga, e a diferença é da clínica —
assunção de risco, a modalidade sob escrutínio. A tela mostra um alerta
quando ela é escolhida.

`desconto`: preço reduzido por atendimento; o risco fica com o
associado.

**Migrar é trocar a seleção e preencher o valor da consulta.** Nenhum
registro histórico muda — é o que faz a adequação contratual não virar
migração de dados.

### Modelos novos

- **`gz.clinica.convenio.coparticipacao`** — `convenio_id` +
  `procedimento_id` → `valor_associado`. Uma linha por procedimento,
  porque eletrocardiograma e odontologia têm valores próprios e um
  percentual único não corresponde à operação.
- **`gz.clinica.convenio.beneficio`** — texto livre e ordenável, com
  `destaque` para o que diferencia no comparativo do portal.

`valor_associado`, e não `coparticipacao`, como nome do campo: o
segundo pressupõe que alguém dividiu o custo — assumiu risco. O rótulo
na tela é "Coparticipação", que é como o mercado fala.

### O elo que faltava

`procedimento_id` em `gz.clinica.tipo.consulta` e em
`gz.clinica.exame`. No exame convive com o `tipo_exame` livre em vez de
substituí-lo: a base tem exames como texto há anos, e trocar o campo
obrigaria migrar tudo de uma vez. Quem preencher ganha a coparticipação
automática; a migração acontece por uso, não por decreto.

### Carteirinha

`carteirinha_frente`, `carteirinha_verso` e `data_adesao` no vínculo
paciente↔convênio. O portal JÁ pedia a foto no aviso "sua carteirinha
vence em breve", e levava a uma tela onde não havia onde guardar.

---

## 19.0.49.2.0 — 2026-08-29 (parte A)

MINOR: campo novo e comportamento novo na auditoria.

### Corrigido

- **A chave do lock de agenda usava o dia UTC (M6).** Consultas de 20:30
  e 21:00 em Brasília caem em 23:30 e 00:00 UTC — dias diferentes —, e
  as duas transações pediam locks distintos. O par da virada ficava sem
  serialização, em silêncio.
- **A auditoria da API sobrevive à exclusão do paciente (M7).**
  `paciente_id` era `ondelete="cascade"`: apagar o parceiro apagava o
  rastro de acesso a dado de saúde, que é o registro que a LGPD exige
  guardar. Agora é `set null`, com `paciente_nome` copiado ao lado —
  registro que sobrevive sem dizer de quem era não responde nada.
- **A auditoria não se edita nem se apaga avulsa.** ACL foi de `1,1,1,1`
  para `1,0,1,0`, e o modelo ganhou `write`/`unlink` porque ACL não
  alcança `base.group_system`. O expurgo por retenção continua pelo
  cron, com `gz_expurgo_retencao` no contexto.

### Migração

- `19.0.49.2.0/post-migrate.py` — preenche `paciente_nome` enquanto o
  vínculo ainda existe. É a única janela para recuperar isso.

### Testes

- `tests/test_fuso_e_auditoria.py`.

---

## 19.0.49.1.0 — 2026-08-29

MINOR: método público novo no modelo de acesso.

### Corrigido

- **O teto de pedidos de código nunca se aplicou.**
  `gz_pode_pedir_codigo` buscava com `LIKE` sobre `paciente_id.vat`, e o
  l10n_br grava o CPF formatado (`529.982.247-25`) enquanto o app manda
  só dígitos. A busca voltava vazia, a função devolvia `True` sempre, e
  `/acesso/solicitar` disparava WhatsApp sem limite contra o telefone de
  qualquer paciente. Agora usa `regexp_replace`, a mesma técnica que
  `_gz_localizar` já usava neste arquivo.

### Acrescentado

- `gz_dentro_do_limite` e a constante `GZ_LIMITE_CODIGO_HORA` no modelo.
  Existiam DUAS superfícies para o mesmo fluxo — REST e jsonrpc — e o
  teto vivia só na primeira; a rota jsonrpc não tinha limite nenhum, e a
  superfície mais fraca definia o teto real.

### Testes

- `tests/test_rate_limit_acesso.py` — a função existia desde sempre e
  nunca fora testada. O teste grava o VAT FORMATADO de propósito: com
  dígitos crus ele passaria contra o código quebrado.

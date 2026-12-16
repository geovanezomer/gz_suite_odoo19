# CONC12 — correções da revisão independente (rodada 1)

Worktree: /home/claude/wt/arq_conc12 (ramo atual, HEAD a4943c4). Leia primeiro:
- /home/claude/obra/BRIEF_COMUM.md (regras, runner, verificadores, commits)
- /home/claude/obra/REVISAO_CONC12.md (achados com evidência e repro)
- /home/claude/obra/ref/CONCILIACAO_proposta.md (proposta aceita e decisões do dono)

## Corrigir agora (não dependem de decisão do dono)
- BUG-2: Completar não pode apagar `tax_ids` da linha base (gravar produto recalcula impostos no Odoo 19). Preserve os impostos; teste com lançamento de extrato com imposto.
- BUG-3: Desfazer de correção quando a versão anterior não é mais gravável (parceiro mesclado/arquivado, conta arquivada ou de outra empresa) deve RECUSAR com mensagem clara, nunca registrar "voltou à versão anterior" sem mudar nada.
- BUG-5 (furo): voltar o lançamento a rascunho e apagá-lo não pode deixar decisões órfãs. Feche a cascata (a proibição tem de valer também para o caminho rascunho→apagar / unlink da account.move). A trava sem saída da importação fica para a decisão do dono (abaixo) — não mexa nela ainda.
- ENG-6: zero duplicação nova no `lint.py . --linha-de-base` (use o verificador de /home/claude/wt/arq_verificador, ver BRIEF_COMUM). A regra "linha de natureza" tem de ter UM dono; a prévia de `simulacao.py` passa a chamar esse dono (e deixa de divergir da fila Completar).
- P3/P4 da revisão: corrija os que forem causa simples (desfazer do Completar não pode limpar o parceiro do banco; Corrigir/Completar recusam parceiro de outra empresa). Os demais, liste no relatório com motivo.
- Decisão do dono já aceita (15/12 11:15): rendimento de aplicação também leva o banco como parceiro automaticamente, como tarifa, IOF e juros. Use o mesmo dono/caminho que já põe o banco nessas naturezas (procure antes de escrever).
- Testes para SEG-1 e BUG-2 a BUG-5, cada um vermelho contra a4943c4 (prove).

## Aguarde (decisão do dono em andamento — virá por mensagem)
SEG-1 (Completar conta como obra do operador?), trava da importação, dispensa na fila Completar, MCP `desconciliar_linhas` em linha corrigida, trava do fechamento fail-open/closed.
Se terminar o resto antes da mensagem chegar, commite e relate; as decisões viram rodada 2.

## Entrega
Commits no ramo, bump de versão + CHANGELOG nos módulos tocados, push (`git -c push.negotiate=true push`).
Rode: suíte gz_conciliacao (+ gz_conciliacao_fechamento, gz_mcp se tocado) com o runner; verificadores (verificar.py, auditar_odoo.py --ordem --related --acl --views, detectar_colisoes.py, lint.py --linha-de-base).
Relatório em /home/claude/obra/CONC12_correcoes_relatorio.md: por achado FECHADO/NÃO FECHADO com arquivo:linha e o teste que prova; números de teste antes/depois; seção "Fontes de verdade".
Resposta final curta (≤10 linhas). O runner tem 2 vagas e o motor de família está usando; espere a vaga, não mate jobs alheios.

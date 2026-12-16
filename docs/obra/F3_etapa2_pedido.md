# F3 etapa 2 — motor de família

Worktree: /home/claude/wt/arq_f3_motor (HEAD c39c2a5). Leia: /home/claude/obra/BRIEF_COMUM.md, /home/claude/obra/F3_relatorio.md (o que você mesmo entregou na etapa 1), /home/claude/obra/ref/05_desenho_motor.md, /home/claude/obra/ref/PEDIDOS_ARQ.md.

## Decisões do dono — 15/12 (aplicar)
1. Troca dentro do limite continua pagando a taxa de inclusão do plano (já é assim: confirme com teste).
2. Multa de dependente em aberto trava SÓ a inclusão; a readesão segue a D5 (ajuste S2g se o núcleo travar readesão).
3. S2f: fatura em rascunho no titular (como está). Asaas por unidade fica fora.
4. Multa própria do dependente só no plano de multa proporcional; plano de multa fixa não gera multa por dependente.
5. Balcão NÃO passa a pedir sexo; CAMPOS_DEPENDENTE pode ser unificado só se não mudar o que o balcão pede.

## Ordem (commit + push a cada etapa verde; pare numa etapa inteira, nunca pela metade)
A. Decisões 2 e 4 com testes vermelhos contra c39c2a5. Refaça a prova do vermelho de test_f3_sabatina num worktree em /home/claude/wt/ (git worktree add a partir de c39c2a5^ ou do commit antes do motor) — a prova da etapa 1 coletou 0 testes.
B. E3 — ponte dos termos: o efeito do termo assinado passa pelo motor (sair pelo próprio, virar titular, incluir, excluir). Nada de "módulo dos termos não instalado" quando o gz_contratos_clinica estiver instalado.
C. E5 — balcão (gz_portal_recepcao) chama o motor: só coleta e chama; some "vaga de substituição"; S2d/e (troca no mesmo termo) acionado pelo balcão.
D. Se sobrar: site (gz_clinica_adesao) e MCP (só leitura + retirar pedido, Q61) pelo motor.

Bump + CHANGELOG por módulo, verificadores (verificar.py, auditar_odoo.py --ordem --related --acl --views, detectar_colisoes.py, lint.py --linha-de-base com duplicação nova 0), suíte dos 8 módulos clínicos comparada com /home/claude/obra/linha_de_base_0512a_falhas.txt.
Runner com 2 vagas, compartilhado: espere a vaga. Após restart do container, se o Postgres cair: `su postgres -c "/usr/lib/postgresql/16/bin/pg_ctl -D /var/lib/pg -l /var/lib/pg/log.txt start"`.
Relatório: /home/claude/obra/F3_etapa2_relatorio.md (por etapa, arquivo:linha, testes antes/depois, "Fontes de verdade", decisões para o dono no formato Q · ➡️ Recomendo). Resposta final ≤12 linhas.

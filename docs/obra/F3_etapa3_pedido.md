# F3 etapa 3 — balcão pelo motor (E5) e, se sobrar, site e MCP

Worktree: /home/claude/wt/arq_f3_motor (HEAD 0a16b03). Leia: /home/claude/obra/BRIEF_COMUM.md, /home/claude/obra/F3_relatorio.md, /home/claude/obra/F3_etapa2_relatorio.md (o que você mesmo entregou), /home/claude/obra/ref/05_desenho_motor.md, /home/claude/obra/ref/PEDIDOS_ARQ.md.

## Decisões do dono — 15/12 (continuam valendo)
1. Troca dentro do limite paga a taxa de inclusão do plano.
2. Multa de dependente em aberto trava SÓ a inclusão; readesão segue a D5.
3. S2f: fatura em rascunho no titular. Asaas por unidade fora.
4. Multa própria do dependente só no plano de multa proporcional.
5. Balcão NÃO passa a pedir sexo; CAMPOS_DEPENDENTE só se unifica se não mudar o que o balcão pede.

## Decisões do coordenador (sobre a §6 da etapa 2; o dono pode vetar)
- R1. "Incluir" pelo motor gera a inclusão **pelo pedido de inclusão do balcão** (o mesmo de "Editar contrato"). Nada de terceiro caminho no núcleo.
- R2. Termo de exclusão gerado antes da mudança de titular e assinado depois: mantém o "só registra". No E5, ao mudar a pessoa de família, encerre o termo de saída aberto pelo `_gz_encerrar_abertos_da_familia` que já existe (procure antes; não duplique).
- R3. O termo de cancelamento assinado passa pelo motor no E5, junto com o balcão (`saida._gz_efeito_cancelamento`). O "Cancelar contrato" do backend com termo antes continua no E4.

## Ordem (commit + push a cada etapa verde; pare numa etapa inteira, nunca pela metade)
C. E5 — balcão (gz_portal_recepcao) só coleta e chama o motor: inclusão (R1), exclusão, troca no mesmo termo (S2d/e), cancelamento (R3), R2. Some "vaga de substituição". Nenhuma regra de família fica no balcão: o que existir lá e no núcleo vira chamada ao núcleo (Fontes de verdade). Testes vermelhos contra 0a16b03.
D. Se sobrar: site (gz_clinica_adesao) pelo motor; MCP só leitura + retirar pedido (Q61).

Bump + CHANGELOG por módulo; verificadores (verificar.py, auditar_odoo.py --ordem --related --acl --views, detectar_colisoes.py, lint.py --linha-de-base com duplicação nova 0); suíte dos 8 módulos clínicos comparada com /home/claude/obra/linha_de_base_0512a_falhas.txt; tours do balcão com SEM_PT=1.
Runner com 2 vagas compartilhado: há um revisor rodando em paralelo; espere a vaga. Se o Postgres cair: `su postgres -c "/usr/lib/postgresql/16/bin/pg_ctl -D /var/lib/pg -l /var/lib/pg/log.txt start"`.
Relatório: /home/claude/obra/F3_etapa3_relatorio.md (por etapa, arquivo:linha, testes antes/depois, "Fontes de verdade", decisões para o dono no formato Q · ➡️ Recomendo). Resposta final ≤12 linhas.

## Decisões do dono — 15/12 (revisão REVISAO_F3.md)
- Q-A: a S9 só vai à produção junto com a etapa C e com o desfazer que trata a multa.
- Q-B: mudar de titular para uma família com multa de dependente em aberto trava, como inclusão; a mensagem diz de quem é a multa.
- Q-C: isentar a multa na exclusão, só pelo gestor, com motivo obrigatório.

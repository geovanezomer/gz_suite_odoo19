# Obra ARQ · F3 etapa 3b (C3) — fechar a reauditoria

Ramo `arq_f3_motor`, worktree `/home/claude/wt/arq_f3_motor`, a partir de `d64637c`.
Leia: `/home/claude/obra/REAUDITORIA_F3.md` (achados REAUD-1..6 e o placar), `/home/claude/obra/REVISAO_F3.md`,
`/home/claude/obra/F3_etapa3_relatorio.md` (§5 abertos), `/home/claude/obra/F3_etapa3_pedido.md` (regras de entrega).

## Decisões do dono — 15/12 (recomendações aceitas)

1. **FR14 com prévia (fecha REAUD-1):** "Tirar dependente" ganha o passo "o que vai acontecer" igual ao do "Sair do convênio": a prévia do motor (multa própria por `_gz_multa_propria_na_saida`, mensalidade nova), com a versão que a tela mostrou indo ao `efetivar`. O termo leva a multa calculada pelo dono da regra — fim do R$ 0,00 fixo de `saida.py:~245` e da frase "Na exclusão de dependente não há multa" (`telas_saida.xml:~109`). Termo, tela e efeito dão o mesmo valor (teste).
2. **BUG-7:** multa própria > 0 sem o produto de taxa no plano → a prévia RECUSA com "o plano não tem o produto da taxa: fale com o gestor". Recusa nova no motor (`familia_frases.RECUSAS`).
3. **REAUD-2 (troca 2×1):** cada entrada isenta UMA saída, a de maior multa. Se a entrada não se concretizar (pedido recusado/cancelado/termo de inclusão não assinado), a isenção não vale. A decisão "é troca / quem é isento" tem UM dono (hoje está em três lugares).
4. **REAUD-3 (desfazer com multa emitida):** fatura emitida e não paga → estorno com nota de crédito (mecanismo nativo do Odoo, `account.move` reversal — confira a API no fonte 19.0); paga (total ou parcial) → o desfazer é recusado com mensagem para o gestor. Nada de "perdoada" com a fatura cobrando.
5. **Q-C na tela:** o "Tirar dependente" mostra "Isentar multa" só para o gestor (papel lido do banco, como o motor já faz), com motivo obrigatório; a recepção não vê. A autorização continua no motor (a tela não é a defesa).

## Também

- **REAUD-4:** o `novo_id` do "Mudar de titular" passa pelo escopo (empresa/unidade do usuário) antes de qualquer leitura; mensagens da Q-B não podem mostrar dados de família fora do alcance de quem pede. Teste com usuário de outra unidade.
- **REAUD-5:** "quem isenta" e "multa resolvida depois" com um dono cada.
- **REAUD-6:** testes para as duas guardas da chave sem cobertura.
- Q-A: com 1–4 fechados, a S9 pode ir junto no pacote; o teste do ciclo inteiro (sair com multa → termo → assinar → desfazer com fatura emitida → estorno) tem de existir.

## Regras de entrega (as de sempre)

Cada correção com teste que fica VERMELHO contra `d64637c` (worktree de prova separado; nunca mexer nos worktrees de outros). Mutante quando o teste já passa no antigo. Procure antes de escrever; uma fonte de verdade só. Bumps de versão + CHANGELOG. Verificadores: `verificar.py`, `auditar_odoo.py --ordem --related --acl --views`, `detectar_colisoes.py`, `gz_base/lint.py --linha-de-base` (duplicação nova 0). Suíte dos 8 módulos (gz_clinica, gz_clinica_adesao, gz_clinica_caixa, gz_clinica_repasse_rh, gz_contratos, gz_contratos_clinica, gz_portal_recepcao, gz_rh_clts_pjs) sem falha fora de `/home/claude/obra/linha_de_base_0512a_falhas.txt`; tours do balcão com `SEM_PT=1`. Commit e push (`git -c push.negotiate=true push`). Relatório em `/home/claude/obra/F3_etapa3b_relatorio.md` com "Fontes de verdade" e decisões novas no formato Q · ➡️.

## Decisões do dono — 15/12 noite (abertos do relatório 3b, recomendações aceitas)

6. Termo de saída assinado dias depois: vale a multa da DATA DO PEDIDO (o valor mostrado ao gerar o termo), como no cancelamento — o efeito não recalcula na assinatura.
7. Isenção do gestor: na janela "Tirar do contrato" do BACKEND (gestor interno, motivo obrigatório). Não criar papel de gestor no portal.
8. Estorno da multa no desfazer com NFS-e emitida: criar tarefa (atividade) para o financeiro cancelar a nota pelo módulo de notas; nada cancelado automaticamente.

# Brief comum — obra ARQ (suíte Odoo 19 da Convsul), 15/12/2026

## Onde
- Repositório: `/home/claude/gz_suite_odoo19` (GitHub geovanezomer/gz_suite_odoo19). `main` = produção (0811z10); `obra0512a` = pacote 0512a ainda não instalado. Cada frente trabalha no SEU worktree em `/home/claude/wt/<ramo>` (ramo criado a partir de `obra0512a`). Não toque no worktree de outra frente nem em `/home/claude/gz_suite_odoo19`.
- Módulos da suíte na raiz; terceiros em `terceiros/` (NUNCA alterar).
- Fonte do Odoo 19: `/opt/odoo19/src` (python: `/opt/odoo19/venv/bin/python`).
- Documentos de referência: `/home/claude/obra/ref/` (desenho do motor, plano, PEDIDOS, limpeza v2, relatório do verificador, inventário de família).

## Regras (não se negociam)
1. Nunca invente campo, método, xmlid, modelo: confira no código (arquivo:linha) ou no fonte do Odoo.
2. "Isso é função de qual módulo?" Cada módulo sozinho entrega a sua função; integração entre dois módulos vai em módulo-ponte auto_install. `gz_mcp` é só gateway.
3. PRINCÍPIO DO DONO: uma fonte de verdade, nenhuma função duplicada. Procure antes de escrever; se existe, chame; se existe no lugar errado, mova e faça os outros chamarem.
4. Apagar ou mover também quebra: "sem uso" só depois de conferir código da suíte + Odoo + terceiros, despacho por nome (`getattr`, `"_gz_%s"`, `@gz_mcp_tool`), e banco de produção (já conferido para a lista da limpeza v2 §2).
5. Corrija a causa; todo comportamento novo/alterado com teste que FALHA no código antigo (prove rodando contra `obra0512a`).
6. Data de "hoje" = `gz_base.hoje.hoje(env, empresa)`. Multiempresa: 5 empresas.
7. Versão do manifesto (19.0.MAJOR.MINOR.PATCH; PATCH correção, MINOR acréscimo) + CHANGELOG em todo módulo tocado.
8. Textos ao usuário em pt-BR simples; sem máscara de CPF/e-mail com asterisco.

## Testes
- Runner: `/home/claude/bin/rodar.sh <pasta_worktree> "<mod1,mod2>" <rotulo> ["<test-tags>"]` — banco novo, instala com testes, log em `/home/claude/logs/`. Só há 2 vagas de Odoo na máquina (2 CPUs, 7 GB): rode em segundo plano (run_in_background, timeout 7200000) e espere a notificação; nunca rode dois ao mesmo tempo você mesmo. Para um teste só use test-tags `/modulo:Classe.metodo`.
- Falhas JÁ conhecidas (não são suas): gz_clinica test_cobranca ×3, test_fusao_automation, test_termo_presencial_pelo_assistente; gz_clinica_adesao test_ff3b_aceite_interno; gz_base catracas (gz_portal, gz_portal_whatsapp, gz_sign e CHANGELOG de módulos desinstalados — a pasta de produção tem módulos que o repositório antigo não tinha). A linha de base do ramo obra0512a está em /home/claude/logs/base0512a_*.log.

## Verificadores (rode no fim, no seu worktree)
S=/root/.claude/skills/synced/d5f04cdc-8906-4eb6-a3a3-c75798e877cd_7163c95a-af42-4046-8dfe-da75fa1bd5be
- `python3 -I gz_base/lint.py .` (versão × CHANGELOG = 0 nos módulos que você tocou)
- `python3 $S/gz-clinica-dev/scripts/verificar.py .` (falsos positivos conhecidos: gz_portal_recepcao.acao, gz_clinica.action_gz_abrir_origem)
- `python3 $S/convsul-odoo/scripts/detectar_colisoes.py .`
- `python3 $S/odoo-auditor/scripts/auditar_odoo.py . --ordem --related --acl --views`

## Commits
No seu ramo, mensagens em português, terminando com:
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01Hd2tABpzmBtbc4JascRs9K
Empurre o ramo: `git -C <worktree> -c push.negotiate=true push -u origin <ramo>` (aviso "push negotiation failed" não é falha).

## Entrega
Relatório em `/home/claude/obra/<FRENTE>_relatorio.md`: item → arquivo:linha → teste (vermelho no antigo / verde no novo); seção "Fontes de verdade"; números finais dos testes; o que ficou aberto. Resposta final curta: commits, versões, números de teste, pendências. Não use subagentes.

## Atualização 15/12 08:40 — linha de base deste ambiente
A suíte dos 8 módulos de clínica no ramo obra0512a, rodada neste ambiente novo (com `--load-language=pt_BR` e a pasta de produção, que tem módulos a mais), dá 8 falhas + 9 erros em 4026 testes. A lista está em `/home/claude/obra/linha_de_base_0512a_falhas.txt`. São do AMBIENTE (ex.: nomes de estágio do CRM traduzidos), não suas. Critério: nenhuma falha FORA dessa lista. Não mude o runner.
- Verificador de duplicação pronto no ramo `arq_verificador` (gz_base 19.0.2.7.0). Para conferir sem duplicação nova no seu worktree: `python3 -I /home/claude/wt/arq_verificador/gz_base/lint.py . --linha-de-base /home/claude/wt/arq_verificador/gz_base/duplicacao_base.txt` (saída 0 = nada novo).
- Tours e testes de tela (HttpCase/hoot): rode com `SEM_PT=1 /home/claude/bin/rodar.sh ...` (sem pt_BR; os tours esperam a interface em inglês). O tour 7 da conciliação já falha no main.

## Após restart do container
Se o runner der "Connection refused" no Postgres: `su postgres -c "/usr/lib/postgresql/16/bin/pg_ctl -D /var/lib/pg -l /var/lib/pg/log.txt start"`.

# Revisão independente — F2 (1cfdb63) e LIMPEZA1 (cece261) — 15/12/2026

Só leitura: não rodei o Odoo, não alterei a suíte. Base comum: obra0512a (3d633d8).
Veredito F2: APTO COM RESSALVAS (0 P0, 0 P1, 1 P2 de integração, 4 P3).
Veredito LIMPEZA1: APTO COM RESSALVAS (0 P0, 0 P1, 2 P2, 3 P3).

## Achados que valem para os dois ramos

### X1 · P2-1 · Mesma versão e mesmo trecho de CHANGELOG nos dois ramos
Onde: `__manifest__.py` e `CHANGELOG.md` de gz_clinica (85.13.1), gz_clinica_adesao (5.50.2), gz_contratos_clinica (2.34.1), gz_portal_recepcao (6.41.1); `gz_clinica/tests/__init__.py`.
Evidência: `git show 1cfdb63:<mod>/__manifest__.py` e `git show cece261:<mod>/__manifest__.py` trazem o mesmo número para os quatro módulos. As duas linhas de CHANGELOG entram logo acima de 85.13.0. As duas mudam `gz_clinica/tests/__init__.py`.
Consequência: o segundo merge conflita. Pior: se alguém resolver aceitando um dos lados, a mesma versão passa a nomear dois conteúdos e o `-u` de produção pode não rodar a conferência de versões.
Correção: decidir a ordem de entrega. O segundo ramo sobe para 85.13.2, 5.50.3, 2.34.2 e 6.41.2, com os dois blocos de CHANGELOG preservados.

## F2 — fábrica e relógio

Método: com script próprio, comparei por AST cada `test_*` dos 111 arquivos de teste alterados entre 3d633d8 e 1cfdb63. Conferi nome do teste, linhas de asserção e chaves de dicionário/kwargs. Depois li os diffs dos arquivos de maior risco.

### F2-1 · P3-1 · A fábrica do plano deixou de fixar os padrões do modelo
Onde: `gz_clinica/tests/fabrica.py:104` (`plano`); consumidores em `test_obra0512_nucleo`, `test_o2c_titular`, `test_adesao`, `test_conferencia`, `test_ff3_marcas_filiacao`.
Evidência: os `create` antigos passavam `trocas_periodo_meses: 12` e `quarentena_reinclusao_dias: 0`. Agora só a vigência 2020 é fixada. Os padrões do modelo hoje são iguais (`plano_comercial.py:118` = 12, `:124` = 0), então nada muda hoje. O próprio modelo já mudou o padrão da quarentena de 180 para 0 em 24/11.
Consequência: uma nova mudança de padrão altera dezenas de testes sem que nenhum dos arquivos diga isso. Não é asserção enfraquecida, mas o teste deixou de fixar o seu cenário.
Correção: um `PLANO_BASE = {"trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0}` explícito na fábrica, ou aceitar e registrar a decisão.

### F2-2 · P3-2 · Duas réguas de "hoje" dentro da própria fábrica
Onde: `fabrica.py:56` `nascimento()` usa `date.today().year` (UTC). `gz_clinica_adesao/tests/fabrica.py:33` `pessoa_do_pedido` usa `fields.Date.today()`. `nascimento_na_borda` recebe `hoje` de fora.
Evidência: gz_base.hoje tem o dia da unidade. A F2 quer "um relógio só".
Consequência: só aparece entre 21h e 24h de 31/12, quando o ano UTC já virou. Mesmo assim contraria o princípio e vai reaparecer na primeira regra de idade nova.
Correção: `nascimento(idade, hoje=None)` e `pessoa_do_pedido(..., hoje=None)`, com padrão `hoje_da_unidade(env)`.

### F2-3 · P3-3 · O parâmetro `idade=` esconde o campo `res.partner.idade`
Onde: `fabrica.pessoa/titular/dependente(…, idade=…, **extra)`.
Evidência: `paciente.py:107` define `idade` (Char computado). Hoje ninguém passa `idade=` para `_gz_paciente`, conferi por grep.
Consequência: uma chamada futura `_gz_paciente(idade=...)` seria engolida como idade em anos, sem erro.
Correção: renomear para `anos=` ou `idade_anos=`.

### F2-4 · P3-4 · O "ponto único" ainda não é único e o decorador de classe não tem teste
Onde: o relatório F2 §3 (328 `create` e 103 `write` diretos restantes); `test_fr13.py:48` ainda troca `res.company._gz_hoje`; `gz_base/tests/test_f2_relogio.py`.
Evidência: `test_um_ponto_so_grava_o_vinculo` só prova `familia()`, não os 328 `create` diretos. O `relogio` anuncia uso como decorador de classe, e só o decorador de método tem teste. O Odoo trata o de classe em `odoo/tests/common.py:2788`, então deve funcionar.
Consequência: a E1 (trocar o interior de `fabrica.vinculo` pelo motor) alcança só os testes migrados. O relatório já admite o resto. O FR13 mantém um segundo mecanismo de relógio, que não alcança quem chama `gz_base.hoje.hoje`.
Correção: sem ação agora. A catraca do item 5 da E8 é o que fecha isso. Acrescentar um teste de decorador de classe.

### Perguntas que o autor pediu
1. **Os testes antigos testam o mesmo?** Sim, nas amostras e nas verificações automáticas.
   - Entre 3d633d8 e 1cfdb63 só 3 linhas de asserção foram removidas em 111 arquivos. Todas são do `test_inicio_do_relogio_a_qualquer_hora`, que foi movido para o gz_base com os mesmos 6 casos e o mesmo contra-exemplo (`test_f2_relogio.py:76-95`). Era o único teste "sumido".
   - Nenhuma classe ou método de teste foi apagado.
   - Os arquivos `adulto.py` e `termo_assinado.py` saíram, sem importadores restantes (grep na árvore F2).
   - Chaves de cenário que sumiram (`is_company`, `valor_*`, `vigencia_inicio`, `paciente_id`…) reaparecem via fábrica. Conferi os valores de mensalidade e dependente em todas as 14 chamadas de `fabrica.convenio`: 30/15, 36/18, 40/20 e 30/10 batem com os `create` antigos.
   - O `quarentena=180` do `test_integracao_onda1` foi preservado (linha 293).
2. **Vínculos pelo mesmo caminho de produção?** `fabrica.vinculo` é `env[...].create(vals)`, o mesmo `create` cru que os testes antigos usavam. Os dependentes de adesão passam por `_gz_incluir_dependentes` com a marca do servidor, idêntico ao `_Cenario._pedido` e ao `_dependente` do 0512 antigos. Não há atalho novo nem passo a menos.
3. **Termo.** `fabrica_termo.termo` reproduz os 4 montadores antigos campo a campo (`state`, `documento_assinado_*`, hash, `data_assinatura`, `efeito_estado`, `pdfs[...]`). Diferenças verificadas e inofensivas: `pdfs[id]` fica com o original quando não há PDF final (o antigo guardava o final, mas nenhum teste lê esse caso, ver `test_termos_publico.py:501`); `efeito_estado` só é gravado se vier (o único chamador que passa falso omite o parâmetro).
4. **Relógio × gz_base.hoje.** Coerente.
   - `relogio` usa `gz_base.hoje.fuso` e `hoje`, e o `freeze_time` do Odoo trava `fields.Datetime.now()`, o mesmo relógio que `hoje()` lê.
   - `res.company._gz_hoje` delega a `hoje_da_unidade` (`res_company.py:256`).
   - Os dois usos migrados (borda 22h30 e 09:00 do dia 13/11) dão os mesmos instantes UTC dos `freeze_time` antigos (01:30 e 12:00 UTC).
   - Brasília é UTC-3 sem horário de verão em 2026, então 09:00 local = 12:00 UTC e 22:30 local = 01:30 UTC do dia seguinte.

## LIMPEZA1 — remoções e logs

### L1-1 · P2-2 · Subteste do `gz_conta_do_tipo_contrato` chama o método sem o argumento obrigatório
Onde: `gz_rh_clts_pjs/tests/test_limpeza_log_0612.py:14` (`('gz.rh.conta.config', 'gz_conta_do_tipo_contrato', ())`) contra `gz_rh_conta_config.py:109` (`def gz_conta_do_tipo_contrato(self, employee)`).
Evidência: `alvo()` levanta TypeError antes de qualquer linha do corpo. O `except Exception: pass` do teste engole o erro. O `assertLogs` do mesmo teste devia então falhar com "no logs of level WARNING" (reproduzi a mecânica em Python puro). Mesmo assim `l1_depois_B2_1215_095151.log` não mostra nenhum "FAIL: Subtest" para o gz_rh_clts_pjs, e o `l1_vermelho` mostra os 14. Não consegui reconciliar as duas coisas sem rodar o Odoo.
Consequência: ou o subteste é verde por um motivo que ninguém sabe explicar, ou o relatório de "14 verdes" tem um furo. Nos dois casos o teste não prova que o aviso sai.
Correção: passar um funcionário real (`self.env["hr.employee"].new({})` ou um criado) em `MARCADOS`. Rodar `--test-tags /gz_rh_clts_pjs:gz_limpeza_log` sozinho e conferir os dois subtestes.

### L1-2 · P3-5 · A "Fonte de verdade" de `_gz_diario_do_lancamento_extrato` cita o dono errado
Onde: `LIMPEZA1_relatorio.md` (Fontes de verdade); `mcp_extrato_lancar.py` não tem nenhuma busca de diário `general`.
Evidência: o dono real do diário "Diversos" é `gz_mcp/models/mcp_lancamento.py:131-137`, com a mesma regra e a mesma mensagem. A função removida era uma cópia sem chamador.
Consequência: nenhuma no código (a remoção está certa). O registro da casa aponta para um arquivo que não faz isso.
Correção: corrigir o texto do relatório e do CHANGELOG do gz_mcp para `mcp_lancamento.py`.

### L1-3 · P3-6 · Órfãos que sobraram e um segundo glossário
Onde: `gz_sign/models/gz_sign_comprovante.py: _cnpj`; `gz_mcp/models/gz_nfe_recebida.py: _gz_parceiros_prestadores_pj`; `gz_portal_recepcao/models/porta_unica.py:106 PROIBIDOS`.
Evidência: já listados pelo autor. Acrescento que `PROIBIDOS` agora não tem nenhum consumidor em código de produção. O teste `test_o4a_porta.py:44` mantém a sua cópia literal e `test_o3_um_lugar_so.py:29` tem uma terceira, diferente.
Consequência: três listas de termos proibidos sem dono. O autor manteve a constante por ser documentação; o princípio do dono pede uma fonte só.
Correção: na próxima limpeza, o `test_o4a_porta` importa `PROIBIDOS`, ou a constante sai.

### L1-4 · P3-7 · A conferência do banco não é da data do pacote instalado
Onde: protocolo §1.3 e `git log`: `e9d7ae9 Produção em 15/12/2026 (pacote 0811z10 instalado)`.
Evidência: o brief diz que o banco foi conferido em 06/12 e que "produção não mudou desde então". O commit-base diz que o 0811z10 estava instalado em 15/12. Não sei quando ele entrou.
Consequência: se o 0811z10 entrou depois de 06/12, ações de servidor, crons, modelos de e-mail ou views que mencionam `_gz_dias_de_atraso` (cobrança), `_gz_dados_empresa` ou `_gz_descricao_linha` não foram vistos. Os XMLs do repositório estão limpos; o que escapa é dado editado no banco.
Correção: antes de instalar, repetir no banco a busca dos 21 nomes em `ir_act_server.code`, `ir_cron`, `ir_ui_view.arch_db` e `mail_template` (subject, body_html, e os campos de nome e lang).

### Busca própria, método por método (21 removidos)
Comando: `grep -RIlw --exclude-dir=.git --exclude=*.pyc <nome> . /opt/odoo19/src` no worktree arq_limpeza1 (inclui `terceiros/` e `scripts/`). Repeti na cópia de produção `/home/claude/import_prod/addons`, que só tem as definições. Também busquei nos despachos por nome e no código dinâmico.
- **Resultado:** cada um dos 21 só aparece em `CHANGELOG.md`; na árvore anterior só na linha da definição. Nenhum teste, XML, CSV, JS ou QWeb os cita, nem o Odoo.
- **Despachos:** li cada `getattr` com segundo argumento dinâmico da suíte fora de `terceiros/` (`mcp_endpoint.py:233` `_mcp_{m}`, `ai_provider.py:408,559` `_fetch_models_`/`_handle_`, `ai_tool_core.py:93` `_GZ_BUILTIN_TOOLS`, `ai_tool.py:266` `decorator_method`, `gz_anomalia.py:119` `_GZ_SINAIS`, `gz_sign_request.py:801` ganchos, `vinculo_confirmacao.py:113`, `contrato.py:536,874,887`). Nenhum monta prefixo que alcance os 21 (`_evo_` só tem `_evo_post` e `_evo_remetente`; `_gz_janela` só `_gz_janela_desistencia`/`_gz_janela` de outros modelos; `_get_fiscal_` e `consultar_` sem montagem). Nenhum aparece em `@gz_mcp_tool`.
- **Vizinhos reais:** `_gz_downloads_na_hora` foi substituída por `_gz_atos_na_hora` (`termos_publico.py:465`, `termo_link.py:675`), que usa a mesma `DOWNLOADS_POR_HORA`, então o limite continua aplicado. `da_raiz` sem uso; `por_raiz` e `compativel` continuam usados. `_vinculo_titular` do controlador não tem sobrescrita em outros controladores.
- **Imports:** AST antes × depois nos 31 `.py` tocados: nenhum import novo sem uso. `base64`, `arquivos_pedido`, `DOCS_MAX_BYTES` ainda são usados em `familia.py`; `GA4` e `re` em `gz_tracking.py`.
- **Intocados:** `action_gz_abrir_painel` (`gz_clinica/models/painel_acao.py:56`) e `_gz_pj_custo` (`gz_mcp/models/gz_rh_tools.py:88`) não aparecem no diff. `_gz_uc_legado_marcar` também não: `vinculo_uc_titular.py` não está nos arquivos alterados.

### Os 14 métodos só com log
- Cada diff é uma linha `_logger.warning(...)` na primeira linha executável (depois do docstring). Não toca em `ensure_one`, decorador, retorno ou fluxo. As 5 criações de `_logger` (`import logging` e `logging.getLogger(__name__)`) e os 9 `_logger` já existentes são definidos no nível do módulo antes do uso (conferi por AST); `compileall` passa.
- Chamadores: zero em código, XML e JS para os 14 (`action_stop` só aparece num botão do `terceiros/base_accounting_kit`, de outro modelo). Portanto o aviso só sai de RPC, atalho de usuário ou ação de servidor do banco, que é o objetivo da janela de 30 dias.
- Comportamento: retorno e efeitos colaterais idênticos nos 14, exceto o aviso. O uid vem de `self.env.uid`, sem dado pessoal.
- Risco residual de teste: ver L1-1. Os outros 13 subtestes têm argumentos compatíveis com a assinatura (`gz_normalizar_telefone` leva número, `export_phones_for_group` leva `0`, os `action_*` rodam em conjunto vazio).

## O que aguentou
- F2: nenhuma asserção removida fora do teste movido; fábricas replicam os `create` antigos campo a campo; valores de convênio batem; relógio coerente com `gz_base.hoje`; a mesma lista de 17 falhas antes e depois (conferi o log, não rodei).
- F2: `fabrica.titular/dependente` só repassam `**extra` sobre os padrões antigos, então testes que sobrescreviam `tipo_titularidade`, `titular_id` ou `numero_identificacao` continuam funcionando.
- LIMPEZA1: os 21 nomes não têm nenhum alcance, nem pelo nome, nem por prefixo montado, nem na cópia de produção. Os dois itens "em uso" estão intactos. O log dos 14 não muda comportamento.
- Compilação limpa em todos os arquivos tocados dos dois ramos.

## O que não julguei
- Não rodei o Odoo, então as listas de falhas e os "14 vermelhos/14 verdes" vêm dos logs do autor. Não revisei a flutuação do `TestFaturaDoExtrato` (+1 erro no B2): a explicação do autor é plausível, mas não está provada; só dois runs do mesmo teste no obra0512a provariam.
- Banco de produção: sem acesso; ver L1-4.
- Os testes novos da F2 que montam famílias (`test_f2_fabrica` do adesão e do contratos) e os arquivos migrados que não li (a maioria dos 111): só conferi pelas verificações automáticas (asserções, chaves, nomes), sem leitura linha a linha.
- Qualidade dos CHANGELOGs, `lint.py` e `verificar.py`: confiei no relatório; não repeti.

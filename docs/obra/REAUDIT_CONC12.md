# Reauditoria restrita — CONC12 (rodada 1), `a4943c4..c023d75`

Estática, só leitura: não rodei o Odoo nem os testes. Rodei apenas o verificador de duplicação
(`gz_base/lint.py <raiz> --linha-de-base`): grupos novos no `gz_conciliacao` = 0 (restam 5, todos de
`gz_clinica`/`gz_portal_recepcao`, fora deste ramo). Fonte do Odoo 19 conferida em `/opt/odoo19/src`.

## Veredito: APTO COM RESSALVAS (corrigir N1 antes de instalar; é uma linha)

| | Qtde |
|---|---|
| FECHADO | 12 (BUG-2, 3, 4, 5, ENG-6, BUG-7, SEG-8, BUG-9, ENG-10, BUG-12*, UX-13, ENG-14) |
| NÃO FECHADO | 3 (SEG-1 por um caminho residual; ENG-11 e ENG-15 declarados em aberto) |
| Achados novos | P2 ×1, P3 ×1, P4 ×2 |

\* BUG-12 fechado no código, sem teste próprio (regra 5 do projeto).

## Achados originais

**SEG-1 · NÃO FECHADO (residual via Refazer; caminho direto está fechado).**
`versoes.py:163-181` (`e_completar`, `versao_autora`) e o uso em `previa:384`, `corrigir:443`,
`_gravar_versao:457`, `gzc_api.py:555-576` fecham o caminho original: Completar deixa de contar como
autoria e o legado continua em `ciclo`. Os 2 testes (`test_conc12.py:591,608`) falhariam em a4943c4
(lá `propria_do_dia` olhava a versão do Completar; `caminho` via `canal='ui'` dava `no_lugar`).
Mas o marcador é só `rateio_json.completar`, e o Refazer de um Completar desfeito regrava a versão
sem ele (ver N1): a autoria volta a ser de quem completou. A decisão do dono (Completar não torna
autor) não vale nesse caminho.

**BUG-2 · FECHADO.** `versoes.py:319-332` (`PROTEGIDOS` + `_comandos`) regrava `tax_ids` atual quando há
`product_id`. Confere com Odoo `account_move_line.py:957` (`_compute_tax_ids` depende de `product_id`
e dá vazio em entry) e `:1871` (escrever o mesmo valor não dispara "não modifique impostos":
`_field_will_change` em `account_move.py:7087` compara conjuntos). Teste `:434` falha em a4943c4
(`tax_ids` esvaziava).

**BUG-3 · FECHADO.** `versoes.py:236` (`NadaMudou`), `:622` (`_nao_restaura`), `:643-663`. Só o caso
"nada mudou" vira registro sem gravar; demais erros viram recusa. Como `_normalizar` agora valida só
o valor que muda (`:260-276`), um valor igual ao atual não gera falso erro. Teste `:454` falha em
a4943c4 (lá `feitas=[linha]`).

**BUG-4 · FECHADO (decisão 3 cumprida).** `aplicador.py:1495-1590` (`_versao_raiz`,
`_desfazer_linha(total=)`), `gzc_api.py:1064-1077`, adaptador `ai_tool_conciliacao.py:539-541` só
repassa `total=True`. A `desfeita` aponta para a raiz e `_ultima_decisao_efetiva` (`:300-304`) devolve
vazio: a linha volta a Pendentes junto com o casamento. Autoria conferida na vigente e na raiz
(operador não escapa por `total` via RPC: raiz de outro/legado é recusada). Teste `:618` falha em
a4943c4 por `TypeError total` (falha de assinatura, não de comportamento: prova menos do que
parece). O adaptador MCP em si não tem teste (ver N4).

**BUG-5 · FECHADO (a e b).** (a) `models/account_move.py:6-13` + `account_bank_statement_line.py:112`:
`account.move.statement_line_ids` existe (Odoo `account_move.py:912`); teste `:472` falha em a4943c4
("UserError not raised"). (b) `importador.py:822-869` + exceção em `account_bank_statement_line.py:123-130`.
Ver "Decisões do dono", item 2.

**ENG-6 · FECHADO.** Lint: 0 grupos novos no `gz_conciliacao`. Regra de natureza com dono único
`contas.py:98` (`conta_de_natureza`), usada por `linhas_natureza:104`, `dominio_natureza_incompleta:122`
e `simulacao.py:211` (esta também exclui a linha casada via `ap.pares`, formato conferido em
`aplicador.py:636,911,946,1142`). `_normalizar` chama `aplicador.validar_*`. Teste `:561` falharia em
a4943c4 (a prévia marcava natureza na linha casada).

**BUG-7 · FECHADO.** `versoes.py:629` restaura `parceiro_liquidez_antes`; Completar passa a gravá-lo
(`:793`), e o legado sem chave mantém a perna do banco. Teste `:503` falha em a4943c4 (recalculava e
limpava o banco).

**SEG-8 · FECHADO.** `aplicador.py:458-500` (`validar_parceiro/_produto/_analitica`), chamados por
Lançar, Corrigir, Completar. Teste `:525` plausivelmente falha em a4943c4 (gravava e depois caía em erro
genérico); a mensagem exata antiga não pude confirmar sem executar.

**BUG-9 · FECHADO.** `PROTEGIDOS` (`versoes.py:319`) regrava a analítica atual quando conta, parceiro ou
produto mudam. Teste `:540` falha em a4943c4 (analítica do modelo entrava). Efeito colateral aceitável:
grava `{}` onde era vazio.

**ENG-10 · FECHADO (decisão 4 cumprida).** Ver "Decisões do dono", item 4.

**ENG-11 · NÃO FECHADO** (declarado). `services/contexto.py:63-82` ainda importa `gz_base.hoje` sem
`depends`. Aceito como pendência P3.

**BUG-12 · FECHADO no código, sem teste.** `versoes.py:505`: `desfez`+`aplicou` só quando mudam
conta/produto/parceiro. Falta o teste exigido pela regra 5.

**UX-13 · FECHADO.** Texto novo em `account_bank_statement_line.py:133-137` não manda ao administrador;
coberto pelo teste de importação (`assertNotIn('administrator')`).

**ENG-14 · FECHADO.** Há teste novo para SEG-1, BUG-2, 3, 4, 5(a), e todos falhariam em a4943c4
(BUG-4 só por assinatura, ver acima).

**ENG-15 · NÃO FECHADO** (declarado, P4). `_gzc_completar_ids` (`gzc_api.py:271`) segue refazendo a
busca a cada carga.

## Decisões do dono (15/12): implementadas como escritas?

1. **Completar não torna autor:** sim no Corrigir e no caminho (`versao_autora`); Desfazer olha a vigente
   (`exige_texto_desfazer`), como escrito. Lacunas: N1 (Refazer) e N2 (desfazer Completar em legado).
2. **Gestor desfaz importação, com cópia da linha:** sim. `importador.py:869` recusa o Operador sem mandar
   ao administrador; a trava deixa passar só com token Python (`object()`, não serializa em RPC) +
   grupo gestor + todas as decisões com `linha_data` (`account_bank_statement_line.py:123-130`); cópia no
   `create` (`gzc_decisao.py:123-130`) e migração SQL `19.0.1.2.0`. Linha ainda conciliada continua
   recusada (`importador.py:853-866` vem antes). Teste `test_importador.py:302` falha em a4943c4.
3. **MCP desconciliar = desfazer total, adaptador fino:** sim (BUG-4). `gz_mcp` intocado.
4. **Fail-closed + dispensar com motivo:** sim. `gz_fechamento_mes.py:30-41` não usa mais
   `_gz_contribuir`; qualquer exceção (em savepoint) vira item `quantidade=1`, `bloqueante` só com a
   política ligada, falha no log. `versoes.py:805` `dispensar`: só Gestor, motivo obrigatório, decisão
   `dispensada` (fora de `RESULTADOS_VERSAO`), nota no chatter, sai da fila e da trava pelo mesmo
   domínio (`contas.py:134`), limpa no desfazer (`aplicador.py:1556`). Testes `test_conc12.py:643` e
   `test_ponte_fechamento.py` falham em a4943c4.

## Fora do escopo (achados novos)

### N1 · P2 · Desfazer + Refazer de um Completar faz o operador autor da linha (reabre SEG-1)
- **Onde:** `versoes.py:695-703` (`refazer` → `_gravar_versao(..., resultado='corrigida')`), `:469-473`
  (o `rateio_json` de `_gravar_versao` não leva `completar`), `:163-166` (`e_completar` só olha essa chave).
- **Evidência:** O2 completa a linha de O1 (versão Completar de O2). O2 desfaz (vigente própria, permitido)
  e refaz em até 10 min (`MINUTOS_REFAZER`, própria desfeita). A nova versão é `corrigida` de O2, hoje, sem
  marca `completar`: `versao_autora` para nela, `propria_do_dia` = True.
- **Consequência:** O2 corrige conta, produto e parceiro de lançamento de O1 sem Gestor e sem texto livre,
  exatamente o que a decisão do dono 1 proíbe (estático, não executei).
- **Correção:** em `refazer`, propagar `'completar': True` quando `original.rateio_json.get('completar')`
  (um parâmetro em `_gravar_versao`, que grava no `rateio_json`); teste: O2 completa, desfaz, refaz, e é
  recusado ao corrigir linha de O1.

### N2 · P3 · Desfazer um Completar em lançamento legado vai pelo ciclo (desfaz e refaz a conciliação)
- **Onde:** `versoes.py:457` (`caminho(env, linha, versao_autora(versao))` dentro de `_gravar_versao`, que
  `voltar_versao` também usa).
- **Evidência:** vigente = Completar sobre linha legada: `versao_autora` volta ao vazio, `caminho` devolve
  `ciclo` ("não foi lançado por esta tela"). Em a4943c4 era `no_lugar`. O Completar em si grava no lugar.
- **Consequência:** quem completou (operador) dispara, ao desfazer, o desfazer+refazer nativo de uma
  conciliação legada (o que só o Gestor deveria fazer), e o ciclo pode recusar (pagamentos). A decisão do
  dono diz que o desfazer do Completar "só devolve os brancos".
- **Correção:** no `voltar_versao` de uma versão `e_completar`, forçar `no_lugar` (ou passar a versão
  vigente a `caminho` só no desfazer, a autora só no Corrigir). Teste: legado, completar, desfazer,
  `caminho == 'no_lugar'`.

### N3 · P4 · Formulário "Dispensar" fecha mesmo quando a dispensa foi recusada
- **Onde:** `painel_feita.js:47` (`confirmarDispensa`); `conciliar_model.js:1396` devolve o objeto `res`
  também quando só há `puladas`.
- **Consequência:** o Gestor vê o aviso e perde o motivo digitado. Correção: fechar só se `res.feitas.length`.

### N4 · P4 · Adaptador MCP sem teste e BUG-12 sem teste (regra 5)
- **Onde:** `gz_conciliacao_mcp/models/ai_tool_conciliacao.py:539`; `versoes.py:505`.
- **Consequência:** se alguém tirar `total=True` ou o filtro do aprendizado, nada falha. Correção: teste
  que chame o adaptador (quando a suíte do MCP voltar a rodar) e um que confira os eventos de `gzc.padrao`.

## O que não julguei
Nada executado (runner ocupado); hoot, tours e i18n não lidos além do diff; `verificar.py`,
`auditar_odoo.py` e `detectar_colisoes.py` não rodados; o texto exato do erro antigo de SEG-8 não foi
confirmado; a premissa de produção do BUG-2 (extrato conciliado com imposto) segue sem conferência pelo MCP.

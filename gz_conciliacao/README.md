# Conciliação bancária GZ (`gz_conciliacao`)

Tela de conciliação bancária para **Odoo 19 Community**, feita para o escritório financeiro
brasileiro: importa o OFX/CSV do banco sem duplicar, sugere o que fazer com cada linha e
explica por quê, concilia com Enter, em lote ou por regra, e aprende com as suas decisões —
sem nunca marcar como "Pronto" o que não tem certeza.

- Depende só de `account`, `mail` e `web`.
- Integrações ficam em pontes que se instalam sozinhas (`auto_install`):
  `gz_conciliacao_financeiro_br` (suíte Convsul), `gz_conciliacao_mcp` (assistente MCP) e
  `gz_conciliacao_kit` (`base_accounting_kit`) e `gz_conciliacao_fechamento` (`gz_fechamento`).
  Nenhum módulo de terceiro é alterado.
- Idiomas: inglês (fonte) e português do Brasil (`i18n/pt_BR.po`, 100%).

---

## 1. Instalação

1. Copie a pasta `gz_conciliacao` para o `addons_path` (e as pontes, se usar os módulos
   correspondentes).
2. Atualize a lista de aplicativos e instale **GZ Bank Reconciliation**. Por linha de comando:

   ```bash
   odoo-bin -c odoo.conf -d <banco> -i gz_conciliacao --load-language=pt_BR --stop-after-init
   ```

   Para ver a demonstração, crie um banco novo **com dados de demonstração**
   (`--with-demo`): vem uma empresa fictícia, "Clínica Demonstração Ltda", com plano de contas
   genérico, ~60 movimentos de extrato cobrindo todos os estados da tela e as faturas e contas
   a pagar correspondentes. O administrador entra nessa empresa como Gestor.
3. Dê aos usuários o papel em **Configurações › Usuários › Conciliação bancária** (seção 3).
4. Abra **Contabilidade › Conciliar** (URL `/odoo/conciliar`).

Atualização: `-u gz_conciliacao`. Os dados (sugestões, decisões, padrões, importações) ficam
em tabelas próprias `gzc_*`; desinstalar não altera lançamentos já conciliados.

## 2. Configuração (por empresa)

Em **Configurações › Contabilidade › Conciliação bancária** (visível para o Gestor). Cada
empresa tem a sua política; com várias empresas, troque a empresa no seletor e repita.

| Bloco | Campos | Padrão | Para que serve |
|---|---|---|---|
| Sigla da empresa | Sigla | iniciais do nome | Selo da empresa na fila quando há mais de uma empresa marcada. |
| Tolerâncias e janelas | Tolerância de valor; janela de busca antes/depois; janela do verde | 0,00; 90; 30; 10 dias | Quão longe (em valor e em dias) o motor procura títulos. Título com vencimento além da janela do verde nunca fica verde. |
| Diferença irrelevante | Valor; percentual | R$ 1,00; 0,5% | Até os dois limites qualquer pessoa baixa a diferença; acima, só o Gestor, com justificativa. |
| Pronto e lote | Teto do Pronto; exigir parceiro; tamanho máximo do lote | R$ 5.000,00; sim; 200 | Sugestão verde acima do teto vira "Confira" (nunca vai em lote nem no automático). |
| Disjuntor | Precisão mínima do verde; mínimo de decisões | 98%; 50 | Se, em 30 dias, as sugestões verdes forem corrigidas demais, o lote e as regras automáticas desligam sozinhos na empresa. |
| Contas de diferença | Tarifas bancárias; juros pagos; juros recebidos; desconto concedido; desconto obtido; arredondamento | — | Para onde vai a diferença entre o banco e o título. Sem conta configurada, a opção correspondente fica desabilitada e a tela mostra **um** aviso "Configuração pendente". |
| Pares entre empresas | Botão "Configurar pares" | — | Transferências entre empresas do grupo: em cada sentido (A → B e B → A), a conta de mútuo de cada lado. Os dois sentidos são ativados juntos. |
| Regras prontas | Botão "Ativar regras prontas para bancos brasileiros" | — | Cria, na empresa atual, regras manuais que **só sugerem**: tarifas, IOF, juros/encargos, rendimentos e DAS. |

A transferência entre contas bancárias da mesma empresa usa a **conta de transferência
interna** do núcleo (Configurações › Contabilidade › Contas padrão).

### Contas das regras prontas (parâmetros `gz_conciliacao.regras_br.<regra>`)

As regras prontas procuram a conta pelo **código**. Os códigos de fábrica são os do plano da
Convsul; em outro plano, defina em **Configurações › Técnico › Parâmetros do sistema** (modo
desenvolvedor) um parâmetro por regra, com um ou mais códigos separados por vírgula (vale o
primeiro que existir na empresa):

| Parâmetro | Regra | Código de fábrica | Histórico que a regra reconhece |
|---|---|---|---|
| `gz_conciliacao.regras_br.tarifa` | Tarifas bancárias | `3.01.01.09.03.01` | TARIFA, TAR, CESTA DE SERV, PACOTE SERV, MANUTEN |
| `gz_conciliacao.regras_br.iof` | IOF | `3.01.01.09.03.01` | IOF |
| `gz_conciliacao.regras_br.juros` | Juros e encargos bancários | `3.01.01.09.03.01` | JUROS, ENCARGO(S), MORA |
| `gz_conciliacao.regras_br.rendimento` | Rendimentos de aplicação | `3.01.01.09.02.01` | RENDIMENTO(S), REND |
| `gz_conciliacao.regras_br.das` | DAS - Simples Nacional | `2.01.01.09.28` | DAS, SIMPLES NACIONAL, PGDAS |

Exemplo: `gz_conciliacao.regras_br.tarifa` = `6.2.01,620000`. Conta que não existir é pulada
com aviso; o botão pode ser usado de novo depois de criar a conta (regra já criada é mantida
como está). Ficaram de fora de propósito: débito em conta genérico, resgate de aplicação
(principal não é receita) e guias DARF/GPS/FGTS/INSS (cada uma baixa um passivo diferente).

## 3. Grupos

| Grupo | Pode |
|---|---|
| **Operador** (implica Contabilidade › Faturamento básico e leitura) | Conciliar (uma a uma e em lote os Prontos), lançar, transferir, adiar, importar extrato, criar regras **manuais com resultado "Sugerir"** e que identifiquem a contraparte (palavra do nome, CNPJ/CPF ou parceiro), desfazer a própria conciliação do dia. |
| **Gestor** (implica Operador) | Política e contas de diferença, pares de empresas, regras automáticas e regras "Pronto" (criar, editar, excluir), regras genéricas, baixa de diferença acima do limite, desfazer em lote e conciliações automáticas, aba "A revisar", esquecer padrão aprendido, reconstruir aprendizado. |

O administrador do sistema **não** vira Gestor automaticamente: atribua o grupo.

Trilha e sugestões são somente leitura para Operador e Gestor: sugestões (`gzc.sugestao`),
decisões (`gzc.decisao`), lotes (`gzc.lote`) e importações (`gzc.importacao`) são gravados
apenas pelos serviços do módulo, com o usuário real da sessão.

Regra com expressão regular criada por quem não é Gestor é julgada pelo comportamento: se casar
texto vazio, texto genérico ("PIX ENVIADO", "PAGAMENTO"...) ou texto aleatório, é recusada.
Regra de **mapeamento de parceiro** criada ou alterada por quem não é Gestor nunca deixa a linha
"Pronto" (no máximo "Confira") até um Gestor clicar em **Aprovar regra** (campo "Aprovada por").
Na instalação/atualização, as regras existentes ficam aprovadas quando o autor é o superusuário
ou já é Gestor; as demais esperam a aprovação. O lote e as regras automáticas recalculam a sugestão da linha
na hora de aplicar e só aplicam se ela continuar Pronta (ou verde de regra automática) e igual
à que foi mostrada.

## 4. Como usar

1. **Importar extrato** (ou arraste o arquivo para a tela). A prévia mostra novas, iguais pelo
   ID da transação bancária (FITID), iguais por data + valor (com "importar mesmo assim"),
   lacuna desde a última importação e se o saldo confere.
2. A fila mostra cada linha com um selo:
   - **✓ Pronto** — o motor tem certeza (valor exato, CNPJ ou nº do documento, uma única opção,
     dentro da política). Enter confirma; a aba **Prontos** confirma todas de uma vez.
   - **? Confira** — boa proposta, mas falta algo (teto, vencimento distante, regra que só
     sugere, padrão aprendido). A tela diz "Por que não está pronto".
   - **! Atenção** — há mais de uma opção (duas contas iguais, possível duplicata, outra linha
     disputando o mesmo título). Nada vem marcado: escolha.
   - **— Sem sugestão** — abre em Lançar, com as categorias habituais.
3. O painel tem três abas: **1 Casar** (títulos em aberto, 1:N, parcial, diferença), **2
   Lançar** (conta, parceiro, produto, analítica, dividir) e **3 Transferir** (entre contas
   próprias ou para empresa do grupo).
4. **Deixar para depois (A)** com data e motivo; **Criar regra (R)** a partir da linha, com
   prévia obrigatória; **Desfazer (U)** a última ação.
5. **⋯ Mais › Relatório do mês**: saldo do banco × contabilidade, com a diferença explicada.

### 4.1 Feitas: o que foi gravado, Corrigir e Desfazer (19.0.1.1.0)

- **O que foi gravado.** Na aba **Feitas**, o painel mostra as linhas do lançamento (conta, produto,
  parceiro, débito, crédito), quem conciliou, quando (hora da filial) e por qual canal (tela, lote,
  automático, MCP). Linha de natureza sem produto ou parceiro aparece marcada "falta".
- **Corrigir** muda conta, produto, parceiro, centro de custo e descrição das linhas que dizem o que foi
  o dinheiro (nunca valor, data ou título casado — para isso, Desfazer e casar de novo). A prévia diz o
  caminho antes de gravar:
  - *no lugar*: o mesmo lançamento, o mesmo número, alterado direto — quando foi esta tela que lançou, não há
    imposto e o diário não tem hash;
  - *desfaz e refaz*: ainda o mesmo lançamento e número, desfeito e lançado de novo no mesmo passo (o banco
    continua movido uma vez; o título volta quitado).
  Lançamento já selado por hash não se altera. Toda correção deixa a nota "correção" no chatter, com antes → depois.
- **Desfazer (um botão)**: se a última coisa feita na linha foi uma correção, volta à versão anterior (a
  linha continua conciliada); se não, a linha volta a Pendentes. Por alguns segundos aparece **Refazer**.
- **Versões**: a linha do tempo lista conciliação, correções e desfazimentos; a versão desfeita aparece riscada.
- **Motivo**: um toque entre *Conta ou produto errado*, *Parceiro errado*, *Título errado* e *Lançado em
  dobro*. Texto livre só é exigido ao mexer no que é de outra pessoa, de outro dia, automático ou sem
  histórico na tela.
- **Quem pode**: o Operador corrige e desfaz o que ele mesmo fez **hoje, no dia da filial** (fuso da empresa,
  não o do navegador); o resto, só o Gestor. A recusa diz quem fez e quando. Período bloqueado não muda.

### 4.2 Completar (produto e parceiro)

- Ao lançar, o caso comum se preenche sozinho: o **produto vem da conta** (quando um só produto do catálogo
  lança naquela conta) e **tarifa, IOF e juros levam o banco como parceiro** — o banco é o campo
  *Banco (parceiro)* da ficha do diário bancário (Contabilidade › Configuração › Diários; só o Gestor vê).
- O que ainda ficar sem produto ou parceiro vai para a aba **Completar**. Selecione as linhas e use
  **Completar automaticamente**, ou abra uma linha e use Corrigir. Produto de outra conta nunca é forçado.
- Com a opção *Fechar o mês só com a fila Completar vazia* ligada na empresa (Definições › Contabilidade ›
  Conciliação bancária), o fechamento do mês (`gz_fechamento`, pela ponte `gz_conciliacao_fechamento`) não
  fecha com linhas do mês nessa fila.
- Linha de extrato que já teve conciliação (mesmo desfeita) **não pode ser apagada**: a trilha fica.

## 5. Atalhos de teclado (H mostra a folha na tela)

| Tecla | Ação |
|---|---|
| ↓ / J, ↑ / K | próxima / linha anterior |
| Home / End, PageDown / PageUp | primeira / última linha; página |
| Enter | ação principal do painel |
| Shift+Enter | confirmar as selecionadas |
| Espaço, Shift+↓ / Shift+↑ | marcar / estender a seleção |
| 1 / 2 / 3 | Casar / Lançar / Transferir |
| F | buscar título em aberto |
| E | editar a proposta |
| D | bloco da diferença |
| S | dividir (Lançar) |
| → / ← | abrir / fechar outras possibilidades |
| R | criar regra a partir da linha |
| A | deixar para depois |
| U | desfazer a última ação da sessão |
| O | abrir o lançamento (Feitas) |
| G | ir para os filtros |
| Esc | sair do campo / limpar a seleção / fechar o painel |
| H | folha de atalhos |

Atalhos sem modificador não disparam dentro de campos de texto.

## 6. Perguntas frequentes

**A fila está vazia, mas eu sei que há linhas.** Quase sempre é a empresa: confira as empresas
marcadas no seletor (a tela mostra "Empresas marcadas: …" e o botão "Mostrar todas as empresas").

**Importei o mesmo arquivo duas vezes. Duplicou?** Não. O mesmo arquivo no mesmo diário é
recusado; transação com o mesmo FITID é duplicata certa e não entra; mesma data e valor com
histórico diferente aparece na prévia para você decidir e, se entrar, vem marcada como
"possível duplicata" (Atenção).

**Por que uma sugestão boa não está "Pronto"?** Pronto exige tudo ao mesmo tempo: valor exato,
identificação forte (CNPJ, nº do documento ou parceiro aprendido), uma única opção, vencimento
dentro da janela do verde, valor abaixo do teto e parceiro conhecido. Transferência entre
empresas e padrão aprendido de classificação nunca ficam Pronto.

**O sistema aprende sozinho?** Aprende com as suas confirmações: depois de três decisões
coerentes, uma chave (CNPJ, parceiro ou texto do histórico) passa a sugerir a conta ou o
parceiro de costume — como **Confira**, nunca como Pronto. Correção conta contra; desfazer
desaprende. Os padrões ficam em Contabilidade › Configuração › Conciliação bancária › Padrões aprendidos (o Gestor pode esquecer um padrão).

**O que é o disjuntor?** Se a precisão das sugestões verdes cair abaixo do mínimo nos últimos
30 dias, o lote e as regras automáticas desligam na empresa até o Gestor revisar a aba
"A revisar". A conciliação uma a uma continua funcionando.

**Errei uma conciliação.** U desfaz a última; na aba **Feitas**, abra a linha e use **Corrigir** (conta,
produto, parceiro) ou **Desfazer** (seção 4.1). Operador corrige e desfaz o próprio do dia da filial; o
resto é com o Gestor. Período bloqueado não é alterado.

**Posso usar com o `base_accounting_kit`?** Sim: a ponte `gz_conciliacao_kit` faz o botão de
conciliar do kit abrir esta tela e desliga a conciliação automática do kit (sem alterá-lo).

**Moeda estrangeira?** Nesta versão, linhas e títulos em moeda estrangeira são conciliados pela
Contabilidade; a tela avisa.

## 7. Para desenvolvedores

- Motor puro em `motor/` (sem `import odoo`), importação pura em `importacao/`, ORM fino em
  `services/`, porta única `gzc.api` (`api/gzc_api.py`) para a tela OWL e para o MCP.
- Testes: `odoo-bin -d <banco> -i gz_conciliacao --test-tags /gz_conciliacao --stop-after-init`
  (no banco com demonstração, `test_demo` confere a cobertura dos estados).
- Tradução: textos-fonte em inglês. Depois de mudar textos, gere o `.pot` pelo próprio Odoo
  (`odoo-bin i18n export -d <banco> -o i18n/gz_conciliacao.pot gz_conciliacao`) e complete o
  `pt_BR.po`; `test_i18n` falha se faltar tradução ou se um placeholder mudar.
- Corpus do motor: `tests/corpus/README.md`.
- "Hoje" da filial (CONC12): `services/contexto.hoje_unidade` chama `gz_base.hoje.hoje` (dono da regra na
  suíte) por import opcional — o módulo continua instalável só com `account`, `mail` e `web`; sem o
  `gz_base` no caminho, volta ao dia do usuário.
- Versões, Corrigir, Desfazer/Refazer e Completar: `services/versoes.py`; caso comum que se preenche
  sozinho: `services/preencher.py`; linhas de natureza: `services/contas.linhas_natureza`.

## 8. Sombra antes da virada

Antes de instalar na produção, o motor novo é medido numa **cópia** da produção no Docker
local (nunca na produção):

1. O comando `sombra_DDMMx.ps1` baixa um `pg_dump` novo da produção, restaura num banco
   novo (`gzcon_sombra`, com dono separado para o Odoo local não enxergá-lo), desliga rotinas,
   e-mail, pagamentos e credenciais, instala `-u gz_financeiro_br,gz_mcp -i gz_conciliacao` e
   para em qualquer ERROR/CRITICAL. O `gzcon` local não é tocado; o filestore não é copiado.
2. `odoo shell -d gzcon_sombra < tools/sombra.py` (somente leitura, termina em rollback)
   gera `sombra_relatorio.md/.json`: empresas e `parent_id` (risco V2), contagens da
   migração (`gz_conciliacao.migracao_ok`), pendentes por empresa e diário, e o comparativo
   dos últimos 3 meses entre o motor novo, a sugestão antiga (`gz_sugestao_*`) e a decisão
   real. O estado "antes" é reconstruído como no `tools/exportar_corpus_real.py`, sem o
   parceiro gravado pela conciliação e com padrões aprendidos só do histórico anterior ao mês.
3. **Gate**: precisão do verde novo ≥ 98% e ≥ à do antigo em cada empresa, contagens da
   migração batendo e corpus sintético sem verde falso. Reprovado, não se instala; os verdes
   falsos vêm listados pelo id da linha.
4. A planilha `rotulagem_<data>.csv` (anonimizada por `tools/anonimizar_corpus.py`) volta
   rotulada para `tests/corpus/real/` com `anonimizar_corpus.py rotular`.

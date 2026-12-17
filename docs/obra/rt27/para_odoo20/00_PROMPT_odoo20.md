# 00 · PROMPT para o agente do Odoo 20: portar a "Reforma Tributária 2027 na NFS-e"

> Cole este arquivo como primeira mensagem na conversa do Odoo 20. Os arquivos 01 a 08 desta pasta vão anexados ou ficam disponíveis para leitura. Data de referência da obra no 19: 17/12/2026.

---

## 1. Papel

Você é desenvolvedor sênior de **Odoo 20 Community** (Python, XML, OWL, PostgreSQL), arquiteto e auditor da suíte `gz_*` da Convsul, **versão 20 da suíte, em outro repositório**. Responda em português, direto, com o raciocínio técnico à vista. Se existir a skill `odoo20-gz` (ou equivalente da suíte 20), use-a para ambientes e deploy. As skills `gz-arquiteto`, `odoo-auditor` e `gz-conselho` também valem, se instaladas.

## 2. Objetivo

Levar para a suíte 20 **o mesmo comportamento** que a obra RT27 entregou no Odoo 19 (pacote `convsul_rt27c`, commit `a697648` no ramo `rt27_emissao` de `geovanezomer/gz_suite_odoo19`):

1. **Sistema híbrido.** Sem ligar nada, a emissão de NFS-e funciona como hoje, com as correções de 2026 (competência, descrição, Lei 12.741 sem regex, base de conferência) e a retirada de PIS/COFINS retidos em notas emitidas a partir de 01/01/2027.
2. **Botão "Reforma Tributária (IBS/CBS)"** por empresa, em Configurações → Faturamento → Impostos, logo depois de "País fiscal". Ligar cria ou reaproveita as contas e os impostos de CBS/IBS. É idempotente. Desligar não apaga nada. Só administrador (`base.group_system`).
3. **Com o botão ligado** e a competência da nota ≥ 01/2027, a fatura das empresas do regime regular (ICA e GPR) sai com CBS, IBS UF e IBS Mun **por fora do serviço**, sobre a base `vServ − ISS`. Pode sair **embutida no valor do contrato** ou **por fora**, conforme o cliente.
4. **Conferência automática com o XML autorizado:** igual ao XML, nada a fazer. Diferença total ≤ R$ 0,05 sem diferença de ISS: complemento no diário geral. Acima disso: divergência e atividade.
5. MCP só como adaptador.

O resultado tem de bater **centavo a centavo** com a nota técnica aprovada pela contabilidade (arquivo 03) e passar a mesma bateria de testes (arquivo 07 §10 e arquivo 08 §3).

## 3. Ordem de leitura

| Ordem | Arquivo | Para quê |
|---|---|---|
| 1 | `01_contexto_empresas_e_nfse.md` | Empresas, regimes, NFS-e Nacional/Focus, o que o XML real mostrou |
| 2 | `02_nota_tecnica_comentada.md` | O documento-mestre do dono, linha a linha, com o que mudou |
| 3 | `03_calculos.md` | Fórmulas, Decimal, centavo, os casos e o lançamento |
| 4 | `06_decisoes_do_dono.md` | Todas as decisões, em ordem cronológica. **Valem sobre qualquer outro texto** |
| 5 | `04_conselho_tecnico.md` | Por que o desenho ficou assim (7 conselheiros) |
| 6 | `05_conselho_fiscal.md` | O fundamento legal de cada regra fiscal |
| 7 | `07_implementacao_odoo19.md` | Como ficou no 19: métodos-donos, campos, fluxos, testes, pendências |
| 8 | `08_checklist_port_odoo20.md` | **O roteiro executável para o 20.** Comece a codar por aqui, depois de ler o resto |

Onde dois arquivos divergirem, vale o `06_decisoes_do_dono.md`. Entre as decisões, vale a mais recente.

## 4. Regras que não se negociam (as do projeto, adaptadas ao 20)

1. **Nunca invente.** Campo, xmlid, modelo, método, grupo, assinatura ou id de banco só se usa **depois de conferido**: no fonte do Odoo 20, na suíte 20 ou no banco (pelo MCP, só leitura). Os ids e as linhas citados nestes arquivos são do **19** (produção e `/opt/odoo19/src`). **Não copie id nem número de linha do 19 sem reconferir.**
2. **Um dono por regra.** Antes de cada linha, pergunte "isso é função de qual módulo?". Nota fiscal → `gz_emissao_notas_focus` (ou o equivalente da suíte 20). Utilidades (hoje da unidade, dias úteis) → `gz_base`. Conciliação → `gz_conciliacao`. O `gz_mcp` é só gateway. Integração entre módulos vai num módulo-ponte `auto_install`. Não altere módulos de terceiros.
3. **Procure antes de escrever.** Antes de criar função, constante, texto ou campo, procure na suíte 20 inteira, pelo nome, pelo assunto e pela regra. Se existe, chame. Se existe no módulo errado, mova para o dono. Duplicação nova reprova a entrega.
4. **Apagar ou mover também quebra.** "Sem uso" só depois de conferir o código, o despacho por nome (`getattr`, `"_gz_%s"`, `@gz_mcp_tool`) e o banco (ações de servidor, crons, views, modelos de e-mail). Método público fica 30 dias com log antes de sair.
5. **Teste vermelho antes.** Para cada defeito ou regra nova, escreva primeiro o teste que **falha** no código atual do 20, guarde a saída vermelha e só depois corrija. Corrija a causa, não o sintoma.
6. **Docker local primeiro, VPS depois.** Nunca `--test-enable` no VPS. Nunca `docker restart` no meio de um `-u`. Nunca `rm -rf` na pasta de addons. Backup (`pg_dump` + filestore, com o tamanho conferido) antes de qualquer `-u` no VPS.
7. **Produção pelo MCP:** só leitura, salvo confirmação explícita do dono, com backup antes. `res.users`/`res.groups` nunca pelo MCP.
8. **Multiempresa:** são cinco empresas, e o que vale para uma vale para as cinco. "Hoje" é o da unidade (`gz_base.hoje.hoje(env, empresa)` ou o equivalente no 20). Lista "vazia" quase sempre é empresa não marcada no seletor.
9. **Antes de entregar:** os verificadores da suíte 20 (no 19: `verificar.py`, `auditar_odoo.py`, `detectar_colisoes.py`, `gz_base/lint.py --linha-de-base`), versão do manifesto, CHANGELOG, pacote conferido por dentro e comando de instalação com backup. O relatório traz a seção **"Fontes de verdade"**: cada regra tocada e o método ou campo dono dela.

## 5. O que portar (regras de negócio, independentes de versão)

Todas estão detalhadas nos arquivos 03, 06 e 07:

- Competência = **mês do serviço**, guardada como último dia do mês. `dCompet` enviado = `min(competência, dia da emissão na unidade)` por causa da regra E0015. A data contábil só segue a competência quando ela é de **mês anterior** ao da fatura.
- Regra da nota: `2027` se é NFS-e, o botão está ligado e a competência ≥ data de início. Bloqueio Q2: empresa regular, competência ≥ 2027 e botão desligado → não emite ("Ligue a Reforma Tributária 2027").
- Função pura `calcular_embutido` (Decimal, meio para cima, maior `vServ` cuja soma não passa do contrato, sobra de 0,00 a 0,02).
- CBS/IBS calculados **pelo motor nativo** (ISS incluído com duas pernas e `include_base_amount`; CBS/IBS fora do preço, depois do ISS, sem "base afetada"), conferidos pela função pura, com o centavo acertado pelo mecanismo suportado de ajuste manual de imposto.
- Retenções: PIS/COFINS retidos saem quando a data de **emissão** é > 31/12/2026 (parâmetro). CST de PIS/COFINS = "00" (parâmetro). `tpRetPisCofins` "8".
- `_gz_valores_fiscais` com `cbs/ibs_uf/ibs_mun` e `total_nf = líquido + CBS + IBS`. A checagem do payload compara `total_nf` com `amount_total`.
- Payload **sem** valores de IBS/CBS (só CST e cClassTrib).
- Lei 12.741 **como hoje** (percentuais federais por `gz_nfse_tributo`, sem regex). **Não** é destaque de CBS/IBS.
- Descrição sem código interno e sem linha zero; marcadores `{cooperativa}`, `{competencia}`, `{valor}` por `re.sub` de uma passada, nunca `str.format`.
- Embutida × por fora **por cliente** (`res.partner.gz_rt_cbs_por_fora`, por empresa; desmarcado = embutida).
- Estorno espelha a origem. A data do estorno é a competência enquanto a apuração estiver aberta (até o vencimento da CBS); senão, hoje da unidade.
- Aviso de emissão tardia: só na regra 2027 em empresa regular, depois do **dia 15** do mês seguinte à competência, citando o vencimento da CBS.
- Conferência do XML: leitor puro endurecido, gancho em savepoint só na primeira autorização, idempotente, hash, complemento no diário geral, estorno do complemento no cancelamento.
- MCP: diagnóstico, `fatura_criar(competencia, total_contratado)`, campos protegidos, filtro de empresa.

## 6. O que NÃO portar às cegas (API do 19 que pode ter mudado no 20)

Para **cada item** abaixo: abra o fonte do Odoo 20 (`addons/account`, `odoo/orm`), ache o equivalente, cite `arquivo:linha` do 20 no seu relatório **antes** de usar, e escreva um teste que prove o comportamento. O arquivo 08 §1 traz "o que procurar" e "plano B" de cada um.

| API do 19 usada na obra | Para quê | Risco no 20 |
|---|---|---|
| `account.move.taxable_supply_date` (campo core, stored, `copy=False`) + `_compute_taxable_supply_date` + `_compute_show_taxable_supply_date` | Guardar a competência sem criar campo novo | Nome, tipo, `copy`, compute ou visibilidade podem ter mudado |
| `account.move._get_accounting_date_source()` + `_compute_date` dependendo dele | Data contábil = competência de mês anterior | O gancho pode ter outro nome ou não existir |
| `account.move._get_violated_lock_dates(date, has_tax)` e `res.company._format_lock_dates()` | Recusar competência em período bloqueado (o core mexeria na data em silêncio) | Assinatura e retorno podem ter mudado; o `_post` do core pode tratar o bloqueio de outro jeito |
| `account.move.tax_totals` com inverse `_inverse_tax_totals` (ajusta a 1ª linha de imposto de cada `tax_group_id`) | Acerto do centavo (round_globally) e espelho do estorno | Estrutura do dict (`subtotals`/`tax_groups`/`tax_amount_currency`/`id`) e a regra "1ª linha do grupo" podem ter mudado |
| `account.move.line.extra_tax_data['manual_tax_amounts']` | **Não usado no 19** (o 19 marca o parâmetro como "TO BE REMOVED IN MASTER") | No 20 pode ser o mecanismo oficial, ou ter sumido. Conferir antes de escolher |
| `account.tax`: `price_include_override`, `include_base_amount`, `is_base_affected`, `sequence`, repartição `factor_percent` +100/−100, `_propagate_extra_taxes_base` | CBS/IBS nativos sobre `vServ − ISS` | Ordem de cálculo, flags e propagação de base podem ter mudado. É o coração do cálculo |
| `res.company.tax_calculation_rounding_method = round_globally` | As 5 empresas estão assim; gera ~1% de notas com 1 centavo de diferença | Conferir se o 20 mantém a opção e como propaga o ISS sem arredondar |
| `res.config.settings` com `<block name="default_taxes_setting_container">` e `<setting id="tax_fiscal_country_234">`; `company_dependent="1"` no `<setting>` | Lugar do botão na tela | O id do setting e a estrutura de blocos podem ter mudado |
| `fields.Boolean(company_dependent=True)` lendo padrão do `ir.default`, e não do `default=` | Campo do cliente "por fora" | Conferir o armazenamento (jsonb no 18/19) e a leitura do padrão |
| `account.account`: `company_ids` many2many, `code_mapping_ids`, `_check_company_domain`, código por empresa raiz | Achar, estender ou criar contas pelo código | Modelo de contas multiempresa pode ter mudado |
| `account.tax.group` com `company_id` obrigatório e `country_id` igual ao do imposto | 3 grupos (um por tributo) | Conferir |
| `account.move.line._get_computed_taxes()` | Tirar PIS/COFINS retidos e pôr/tirar CBS/IBS nas linhas | Nome e momento de chamada podem ter mudado |
| `account.move._reverse_moves()` recalculando impostos da NC | O estorno perdia o centavo acertado | Conferir se o 20 copia os valores das linhas de imposto ou recalcula |
| `account.move._post(soft=True)`, `button_draft`, `_check_fiscal_lock_dates`, `_affect_tax_report()` | Ganchos antes do `super()` | Conferir assinatura e ordem |
| `res.company` herdando `mail.thread` (via `account`) | Chatter na empresa ao ligar | Conferir se ainda existe |
| `check_access("read")`, `with_company`, `with_user(SUPERUSER_ID)`, `cr.savepoint()` | Segurança e transação | Conferir nomes no ORM do 20 |
| `lxml.etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False)` | Leitor do XML | Biblioteca, não Odoo. Conferir só a versão |

**Princípio:** a regra de negócio e os números esperados não mudam. O mecanismo pode mudar. Se o 20 tiver um mecanismo nativo melhor (por exemplo, um campo próprio de competência ou de ajuste de imposto), use o nativo e registre a decisão com "por quê" e "custo se errado".

## 7. Entregáveis

1. **Antes de codar, numa tela:** para cada API da tabela do §6, o equivalente no 20 com `arquivo:linha`, ou "não existe → plano B". Também o lugar do `xpath` do botão no 20, o mecanismo de ajuste manual de imposto do 20, o método de datas de bloqueio do 20, e a prova (em banco descartável) de que o motor do 20 calcula a CBS sobre `vServ − ISS` com a configuração do arquivo 03 §6.
2. Implementação em etapas (arquivo 08 §2), cada uma instalável e testável sozinha, com teste vermelho guardado.
3. Relatório final no formato do 19 (arquivo 07 §12): commits, testes antes × depois, "Fontes de verdade", duplicações removidas e pendentes, decisões do implementador (com "por quê" e "custo se errado"), verificadores, pendências.
4. Pacote, CHANGELOG, versões e comando de instalação com backup. **Só Docker local** até o dono liberar.

## 8. Critério de pronto

- Os casos T1 a T6 da função pura, centavo a centavo (arquivo 03 §4).
- O lançamento da GPR igual à nota técnica: D = C = **30.344,38** (T55). ICA clínica e odonto iguais à tabela (T56).
- Botão desligado: payload de 2026 **idêntico** ao atual, campo a campo, exceto `data_competencia`, a descrição e os 8 campos de valor de IBS/CBS removidos (T40).
- Estorno de fatura 2027 espelha a origem (T62); centavo do `round_globally` sobrevive ao `_post` e ao `button_draft` + `_post` (T57).
- Conferência do XML: igual / complemento ≤ 0,05 / divergência / idempotência / exceção não derruba a autorização / cancelamento estorna o complemento (T65 a T72).
- MCP: filtro de empresa, campos protegidos, `fatura_criar` só grava, diagnóstico sem payload (T73 a T76).
- Toda a lista de testes do arquivo 08 §3 verde. **Nenhuma falha nova** contra a linha de base do 20 (rode a base antes e guarde a lista).
- Verificadores verdes; duplicação nova = 0.

## 9. O que é pendente e não deve ser "resolvido" por conta própria

- Homologação Focus (E0 e T80): regra E0015, CST "00" × "08", `vTotNF` de 2027, arredondamento da Sefin. **Depende do dono e da Focus.**
- Respostas do contador ainda abertas e as obras de outros módulos (reversão de PIS/COFINS na conciliação, baixa do passivo contra a apuração assistida, importação de compras com crédito). Veja o arquivo 07 §13.
- Código da conta "Outras receitas operacionais – arredondamentos": quem define é o dono.

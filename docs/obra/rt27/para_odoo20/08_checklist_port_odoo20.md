# 08 · Checklist executável para portar a RT27 ao Odoo 20

> Parte 8 do pacote de transferência da RT27. É o roteiro de trabalho do agente do 20. Siga na ordem. Cada item tem uma **caixa**; não avance com caixa aberta sem registrar o porquê. As referências "(19: …)" apontam para o equivalente no 19 (arquivo 07). **Nada do 19 vale no 20 sem reconferir.**

---

## 0. Antes de tudo

- [ ] Ler os arquivos 00 a 07 desta pasta.
- [ ] Localizar na suíte 20 os módulos equivalentes a `gz_emissao_notas_focus`, `gz_mcp`, `gz_financeiro_br`, `gz_base` e `gz_conciliacao`, com a versão de cada um. Se a suíte 20 já tiver parte da obra (porte anterior, por exemplo), mapear o que existe **antes** de escrever.
- [ ] Procurar na suíte 20, pelo nome e pelo assunto: `_gz_competencia`, `_gz_valores_fiscais`, `gz_nfse_tributo`, `gz.aliquota.ibscbs`, `gz_aliquotas`, `gz_calcular`, `_gz_validar_pre_emissao`, `_gz_payload_validar`, `_gz_bloco_ibs_cbs`, `_get_fiscal_tax_values`, `_process_fiscal_authorized`, `_download`, `_gz_estornar_via_wizard`, `gz_base.hoje`, `gz_base.dias_uteis`, `nfse_parser`. Anotar o arquivo:linha de cada um. **Se existe, chame; não recrie.**
- [ ] Rodar a **linha de base** do 20 (os módulos envolvidos + dependências; no 19 foi preciso acrescentar `gz_addons` no `-i`, pendência 2) e guardar a lista de falhas e erros. "Nenhuma falha nova" é medido contra ela.
- [ ] Conferir pelo MCP (só leitura) na produção do 20, se for outro banco: as 5 empresas e os regimes; os impostos de venda (ISS, retenções) com `gz_nfse_tributo`, `price_include_override`, `include_base_amount`, `sequence` e repartições; as contas 2.01.01.09.08/.13/.14/.17/.18/.19/.20, 3.01.01.01.02.06, 1.01.02.03.09/.10/.11/.94–.97 (e os rótulos pt de .09/.10) (ids, nomes, `company_ids`); a vigência 2027 (ativa? CBS?); os perfis fiscais; o `tax_calculation_rounding_method` das empresas.

## 1. Conferências no fonte do Odoo 20 (antes de qualquer código)

Para cada linha: ache no fonte do 20, cite `arquivo:linha` no relatório e, quando indicado, **prove num banco descartável**.

| # | API / comportamento | O que procurar no 20 | Prova exigida | Plano B se não existir ou mudou |
|---|---|---|---|---|
| 1.1 | **Motor de impostos: base `vServ − ISS`** (19: `account_tax.py:1031–1049` `_propagate_extra_taxes_base`; `:1226–1227`, perna negativa → `price_include=False` no cálculo) | Como `include_base_amount`, `is_base_affected`, `price_include(_override)` e `sequence` se combinam; se um imposto incluído com repartição +100/−100 ainda reduz a base dos seguintes | Fatura com preço 28.339,63, ISS 3% (incluído, `include_base_amount`, duas pernas, sequência < retenções), CBS 4,16 / IBS 0,02 / 0,02 (fora do preço, sem base afetada, sequência > ISS), CSLL −1%, IRRF −1,5%. **Esperado:** CBS 1.143,56 com `tax_base_amount` 27.489,44; IBS 5,50/5,50; ISS ±850,19; CSLL 283,40; IRRF 425,09; total 28.785,70 | Calcular as linhas pela função pura e gravá-las pelo mecanismo de ajuste manual do 20 (1.4), um grupo por tributo, **sempre como último passo** do `_post` |
| 1.2 | **Ordem do motor** (sequência, depois id) e o caso "ISS de duas pernas depois das retenções" | Onde o 20 ordena os impostos da linha | Criar o ISS **depois** das retenções, com a mesma sequência, e ver se a receita sai líquida (no 19 saía 27.761,65 em vez de 28.328,21 na ICA) | Manter a recusa "o ISS precisa vir ANTES das retenções" no preparar |
| 1.3 | **`round_globally`** e a propagação do ISS sem arredondar | Opção de arredondamento da empresa e efeito na base propagada | vServ 38.739,22 em `round_globally` → CBS nativa (o 19 dava 1.563,21; a Sefin, 1.563,20) | Se o 20 já arredondar o ISS antes de propagar, o acerto do centavo vira guarda que nunca age (manter a guarda) |
| 1.4 | **Ajuste manual de imposto** (19: `account.move.tax_totals` com inverse `_inverse_tax_totals`, `account_move.py:2590`, ajustando a 1ª linha de cada `tax_group_id`; widget `tax_totals.js:156`) | O mecanismo **suportado** que o widget de totais do 20 usa. Conferir o formato (`subtotals[].tax_groups[].id/tax_amount_currency` no 19) e se o 20 mudou para `extra_tax_data['manual_tax_amounts']` (no 19 o parâmetro tinha "TO BE REMOVED IN MASTER", `account_tax.py:1193`) | Ajustar a CBS de 1.563,21 para 1.563,20 e ver o que **sobrevive**: `_post`, `button_draft` + `_post`, mudar o rótulo; e o que **perde**: mudar o preço, tirar imposto, `copy()`, NC | Se não houver mecanismo estável: imposto `fixed` por nota não serve. Então: (a) usar `round_per_line` só em ICA/GPR, com decisão do dono (Q7 foi "manter global"); ou (b) aceitar o centavo e deixar a conferência lançar o complemento |
| 1.5 | **Competência** (19: `taxable_supply_date`, `account_move.py:396` do core, stored, `copy=False`, compute vazio, `show_taxable_supply_date`, usado por `_compute_date`) | Campo de "data de fornecimento" no `account.move` do 20 | `create` sem competência → fim do mês da `invoice_date`; `copy()` e NC sem competência | Criar `gz_competencia` (Date, stored, `copy=False`) **no dono**, com a mesma normalização e o mesmo leitor único `_gz_competencia()` |
| 1.6 | **Data contábil** (19: `_get_accounting_date_source()` `account_move.py:857`, `_compute_date` `:861`; precedente `l10n_de`) | O gancho que decide a `date` a partir da fatura | Fatura de 05/01/2027 com competência 31/12/2026 → `date` 31/12/2026 já em rascunho, nome FAT/2026/…; vencimento a partir da `invoice_date` | Se não houver gancho: compute próprio sobre `date`, cuidando de não brigar com o core (testar `invoice_date` mudando) |
| 1.7 | **Datas de bloqueio** (19: `account.move._get_violated_lock_dates(date, has_tax)` `:6817` → `res.company._get_violated_lock_dates` `company.py:726`; `res.company._format_lock_dates` `:716`; `_affect_tax_report()`; `_check_fiscal_lock_dates`) e **o `_post` do core movendo a data em silêncio** (19: `:5761–5765`) | Equivalentes e o comportamento do `_post` com data bloqueada | Competência 12/2026 com `fiscalyear_lock_date` ou `sale_lock_date` 31/12 → o 20 move a data? | Recusa própria antes do `super()._post`, com mensagem do core se existir |
| 1.8 | **`_post(soft=True)`** e o preenchimento de `invoice_date` dentro do `super` (19: `:5687–5697`) | Assinatura e momento em que o core grava `invoice_date` | `_post` sem `invoice_date` em cron (UTC) | Preencher com o hoje da unidade antes do `super`, preservando a competência digitada |
| 1.9 | **`account.move.line._get_computed_taxes`** (19: `account_move_line.py:957–976`) | Onde o 20 sugere os impostos do produto | `create()` sem onchange com data 2027 → sem PIS/COFINS retidos | Rede no `_post` (já existe no 19) e onchange |
| 1.10 | **`_reverse_moves`** (19: recalcula impostos da NC) | Se o 20 copia os valores das linhas de imposto ou recalcula | Estorno integral da fatura GPR com o centavo acertado | O espelho (`_gz_rt_espelhar_estorno`) continua |
| 1.11 | **`res.config.settings`** (19: `account/views/res_config_settings_views.xml:57` `block name="default_taxes_setting_container"`, `:104` `setting id="tax_fiscal_country_234"`; `company_dependent="1"` no `<setting>`) | O id/nome do setting "País fiscal" e do bloco Impostos no 20 | Tela com o botão na célula depois de "País fiscal" | Xpath pelo nome do campo `account_fiscal_country_id` (ou equivalente) |
| 1.12 | **`execute()` grava na empresa ativa** pelo `write` de `res.company` (19: testado pelo ODO) | Como o 20 grava campos `related` da configuração | Ligar com `with_company(B)` liga só B | Se não passar pelo `write`: gatilho em `set_values` **e** no caminho do MCP, chamando o mesmo dono |
| 1.13 | **`company_dependent`** (19: jsonb; sem valor gravado, lê do `ir.default`, não do `default=`, `fields.py:794`) | Armazenamento e leitura do padrão | Cliente sem valor gravado → "embutida" | Manter o campo invertido (`gz_rt_cbs_por_fora`, desmarcado = embutida), que não depende do padrão |
| 1.14 | **`account.account` multiempresa** (19: `company_ids` m2m obrigatório; código por empresa raiz `code_store`/`_inverse_code`; `code_mapping_ids`; `_ensure_code_is_unique`; `_check_company_domain`) | Como achar uma conta pelo código numa empresa e como estender a outra | Achar .17 compartilhada; estender .19/.20/.11 da GPR à ICA no **mesmo** registro | Seguir o modelo do 20; a regra "guarda o id, nunca o código" não muda |
| 1.15 | **`account.tax.group`** (19: `company_id` obrigatório; país do grupo = país do imposto, `account_tax.py:266`) e **repartições** (19: `:579–608`, 1 perna base e ≥ 1 de imposto, fatura e devolução espelhadas) | Restrições do 20 | Criar os 3 grupos e os 3 impostos | — |
| 1.16 | **`res.company` com chatter** (19: `account` acrescenta `mail.thread`) | Se `message_post` existe na empresa | — | Log + registro no chatter de outro lugar (ou `ir.logging`) |
| 1.17 | ORM: `check_access`, `with_company`, `with_user(SUPERUSER_ID)`, `cr.savepoint()`, `Command`, `api.depends_context`, `@api.private` | Nomes no 20 | — | — |
| 1.18 | **`l10n_br`** do 20 (no 19 sobrescreve `_get_last_sequence_domain`) e **hash/inalterabilidade** com data retroativa | Se a numeração FAT/2026 em janeiro funciona | Postar em 05/01/2027 uma fatura com competência 12/2026 | Registrar como risco; o 19 **não** testou isso com `l10n_br` instalado |

## 2. Ordem de implementação sugerida (cada etapa instala e testa sozinha)

| Etapa | Conteúdo (veja o arquivo 07 §2) | Pronto quando |
|---|---|---|
| E0 | Conferências do §1 + relatório "API do 19 → API do 20" | Todas as caixas do §1 marcadas |
| E1 | `reforma_calculo` (portável sem mudança: Python puro) + `gz_calcular` → `arredondar` | T1–T6 + arredondar |
| E2 | Competência, `dCompet = min`, data contábil, bloqueio, `_gz_rt_aplica`, `_post` (hoje da unidade) | T7–T13 + FATES + balcão |
| E3 | `gz_nfse_tributo` + cbs/ibs; `_gz_valores_fiscais` com `total_nf`; payload sem valores; CST sem vigência; MCP F2 | T14–T17, T40 |
| E4 | Lei 12.741 sem regex (tempos 1–2), descrição, marcadores | T18–T21 |
| E5 | Lista única de pendências, avisos (já com a regra final do **dia 15**), atividade por resumo | T23–T27 |
| E6 | `_download` (commit próprio), leitor XML, trava com nota enviada | T28–T32 |
| E7 | Retenções por data, CST do parâmetro, dispensa CSLL | T33–T36 |
| E8 | Botão (`_gz_rt_ligar`, `_gz_rt_pendencias`), settings, tela de vigência, `nulls last` | T41–T48 |
| E9 | Regra da nota, Q2, impostos nas linhas | T49–T54 |
| E10 | Embutido, centavo, estorno espelho e data, painel, campo do cliente | T55–T64 |
| E11 | Conferência do XML | T65–T72 |
| E12 | MCP | T73–T76 |
| F1 | **Fase 1 (rt27d)**: contas do padrão `l10n_br`, ligar com prévia (wizard + assinatura), desligar, vigência 2028, retenção pela emissão, faixa/selo, MCP em duas fases (arquivo 07 §14). No 20, pode entrar já dentro de E8/E7/E11/E12 | `test_rt27_fase1` + T41/T45/T55 novos |
| E13 | (+30 dias) remover o método velho da Lei 12.741, se o log ficar mudo | — |

Para cada etapa: teste vermelho guardado → código → verde → verificadores → versão + CHANGELOG → commit.

## 3. Testes obrigatórios com valores esperados

Alíquotas de teste: CBS 4,16%, IBS UF 0,02%, IBS Mun 0,02% (2027, 200029); ISS 3% (GPR) e 2% (ICA). Base comum "como a GPR" (arquivo 07 §10.1): ISS 3% incluído com duas pernas; PIS −0,65, COFINS −3, CSLL −1, IRRF −1,5. Com 29.494,19 em 2026, deve reproduzir a NFS-e 14: ISS 884,83, retenções 1.371,48 + 442,41, total 27.680,30, CBS prevista 102,99, base 28.609,36.

### 3.1 Função pura
| # | Entrada | Esperado |
|---|---|---|
| T1 | 29.494,19, ISS 3% | vServ 28.339,63 · ISS 850,19 · base 27.489,44 · CBS 1.143,56 · IBS 5,50/5,50 · resíduo 0 |
| T2 | 87.033,21 e 4.536,00, ISS 2% | 83.592,55 · 1.671,85 · 81.920,70 · 3.407,90 · 16,38/16,38 / 4.356,69 · 87,13 · 4.269,56 · 177,61 · 0,85/0,85 |
| T3 | 29.494,05 | vServ 28.339,49 · ISS 850,18 · CBS 1.143,56 |
| T4 | 29.494,06 | vServ 28.339,50 · ISS **850,19** |
| T5 | 29.400,16 | vServ 28.249,28 · soma 29.400,15 · resíduo **0,01** |
| T6 | 0,01 / 0,13 / 0, −10, CBS negativa / varredura 29.100,00–29.599,75 (passo 0,25, ISS 3% e 2%) | 0,01 com tributos 0 / resíduo 0,01 / `ValueError` / soma ≤ total, o vServ seguinte passa do total, sobra ≤ 0,02 |
| arred. | `arredondar(20025 × 0,02 / 100)`, `"850.185"`, `-0.005` | 4,01 · 850,19 · −0,01 |

### 3.2 Competência, payload e retenções
| # | Entrada | Esperado |
|---|---|---|
| T7 | botão off, `invoice_date` 05/01/2027, competência 31/12/2026 (digitada 15/12) | campo 31/12/2026; `data_competencia` 2026-12-31; `date` 31/12/2026; FAT/2026/… |
| T8 | fatura de 04/01/2027, competência padrão | campo 31/01/2027; `dCompet` 2027-01-04; `date` 04/01 |
| T9 | competência 01/2027 emitida em 05/02/2027 | `dCompet` 2027-01-31; `date` 31/01/2027 |
| T10 | `freeze_time 2027-02-01 02:00 UTC`, sem tz, sem `invoice_date` | competência 31/01/2027 |
| T11 | write 10/02/2027; 15/02/2028; create sem competência | 28/02/2027; 29/02/2028; fim do mês da `invoice_date` |
| T12 | competência 12/2026 com bloqueio fiscal/de venda 31/12 | `UserError`; data não movida |
| T13 | NC e `copy()` | sem competência |
| T14 | `nota_conferir_tributos` numa fatura igual à FAT/00005 | base 28.609,36; CBS prevista 102,99; IBS 11,44 |
| T15 | GPR 2027 nativa | `soma.cbs` 1.143,56; `liquido` 27.631,14; `total_nf` 28.785,70 = `amount_total` |
| T16 | payload 2027 GPR (botão on, cliente por fora ou embutido com os mesmos números) | sem `UserError`; `valor_servico` 28.339,63; `valor_csll` 283,40; `valor_irrf` 425,09; `tipo_retencao_pis_cofins` "8"; CST "00"; sem `cbs_valor`/`ibs_*`/`ibs_cbs_base_calculo` |
| T17 | sem a perna de CBS | `UserError` "não fecha" |
| T18 | CSLL renomeada "Retenção Serviços" | federal 2026 = 6,15 |
| T19 | produto `[RECN]` + linha zero | descrição sem `[RECN]` e sem "R$ 0.00" |
| T20 | nome `Coop {0.__class__} {valor}`; modelo com `{cooperativa.__class__}` e `{ouro}` | literal, sem exceção; pendência "marcador desconhecido" |
| T21 | descrição com 1.001 caracteres | pendência e recusa, sem cortar |
| T23 | perfil arquivado; duas naturezas | bloqueio, mesmo texto na lista e no erro |
| T24 | mudar a competência para mês bloqueado | o banner muda |
| T25 | outra atividade "a fazer" na fatura | a atividade nova é criada |
| T26 | (a) regra 2026 (botão off; ou on com competência 12/2026); (b) Simples; (c) regra 2027, competência 01/2027, emissão 02/02 ou 15/02/2027; (d) emissão 16/02/2027; (e) competência 06/2027 emitida 16/07 e 09/2027 emitida 16/10; (f) `_gz_rt_vencimento_cbs` da competência 01/2027 | (a)(b)(c) sem aviso; (d) exatamente "Esta nota da competência 01/2027 não entrou na apuração assistida de 15/02/2027. Inclua o ajuste na apuração antes de pagar a CBS (vence em 26/02/2027). Nada foi bloqueado."; (e) "vence em 30/07/2027" (31/07 é sábado) e "vence em 29/10/2027" (31/10 é domingo); (f) 26/02/2027, a mesma data usada pelo estorno |
| T27 | `forcar=True` com bloqueio | bloqueio mantido |
| T28 | `https://evil.example/x?focusnfe.com.br`, `https://focusnfe.com.br.evil.example`, `http://` da API; resposta > teto | sem credencial; recusa por tamanho |
| T29 | XML sintético da NFS-e 14 | vBC 28.609,36 · vCBS 102,99 · vIBSUF 11,44 · vIBSMun 0,00 · vISSQN 884,83 · pAliqAplic 3,00 · vTotNF 27.680,30 |
| T30 | XXE, billion laughs, 50 MB, dois IBSCBS, malformado | `None` |
| T31 | sem IBSCBS | `None` |
| T32 | write de competência/total/preço com nota `pending`/`authorized` (tela e MCP) | recusa; rascunho livre |
| T33 | `create()` sem onchange, emissão 05/01/2027, PIS/COFINS no produto | sem PIS/COFINS; chatter com os valores retirados |
| T34 | `out_refund` em 01/2027 de FAT de 12/2026 | PIS/COFINS da origem mantidos |
| T35 | CSLL de 10,00 (vServ 1.000,00) | retida (dispensa desligada); IRRF nunca dispensado; com a dispensa ligada, sobre o valor retido |
| T36 | repasse FATES 2027 (sem perfil) | retenções intactas, sem CBS, `date = invoice_date` |
| T40 | botão off; GPR, ICA e FOR | payload **idêntico** ao capturado no 20 antes da obra, exceto `data_competencia`, `descricao_servico` e os 8 campos de valor de IBS/CBS |

**T40 no 20:** capture o "antes" rodando o mesmo teste **no código do 20 sem a obra** e grave no teste, como foi feito no 19 (`prova_e3.log`). Exclua só os voláteis (`data_emissao`, série/número da DPS).

### 3.3 Botão, regra, embutido, conferência, MCP
| # | Entrada | Esperado |
|---|---|---|
| T41 | ligar a GPR (com .17/.18 e .09/.10 como o `l10n_br` as deixa, rótulos pt de .09/.10 trocados) | .17 reaproveitada (CBS); **.19 (IBS UF), .20 (IBS Mun) e .11 (IBS a recuperar) criadas** com nome/tipo/`reconcile` do padrão; .10 reaproveitada (CBS a recuperar); **.18 intocada**; rótulos pt: .09 → "IS Específico a Recuperar", .10 → "CBS a Recuperar"; 3 grupos + 3 impostos (4,16 / 0,02 / 0,02, seq. 10/11/12) em .17/.19/.20; ids nos campos; chatter |
| T42 | ligar a ICA depois | .17/.19/.20/.10/.11 estendidas no **mesmo** registro; impostos próprios da ICA |
| T43 | ligar → desligar → ligar | mesmos ids, sem duplicata |
| — | conta escolhida à mão antes de ligar | não sobrescrita |
| T44 | sem vigência 2027 ativa | `ValidationError` com a lista; nada gravado |
| — | sem ISS e sem classificação | a lista traz os dois |
| T45 | tela com `with_company(GPR)`: salvar a caixa não liga; ação → janela → confirmar; MCP `configuracao_definir(company_id)` em duas fases (prévia + token) | só a GPR liga; prévia não grava nada |
| F1-a | prévia (método e janela) | **nada criado** (contagem de contas, impostos, grupos; rótulos; chatter) até confirmar; confirmar = o que a prévia mostrou |
| F1-b | algo muda entre a prévia e o "sim" (tela ou MCP) | recusa "abra a prévia de novo", nada gravado |
| F1-c | plano `l10n_br` real (`try_loading("br")`) | as sete contas existem; prévia só "reaproveitar"; ligar não cria conta; impostos em .17/.19/.20 |
| F1-d | vigência: estado da produção (2027 até 2028-12-31, sem 2028) → migração duas vezes | 2027 até 2027-12-31; uma 2028 inativa com as alíquotas da 2027; edição manual vence |
| F1-e | fatura de competência 2028 com a reforma ligada | pendência `rt.vigencia` |
| F1-f | fatura de 30/12/2026 lançada em 30/12, emitida em 02/01/2027 | pendência `retencao.extinta` com o texto; payload recusado; rascunho + confirmar → sem PIS/COFINS, "8" |
| F1-g | nota enviada em 2026, lida em 2027 | `_gz_sem_retencao_pis_cofins` falso (data do envio) |
| T46 | FOR (Simples) | contas associadas, sem impostos |
| T47 | usuário sem `base.group_system`; conta de outra empresa | recusa |
| T48 | data de início 15/01/2027 ou 01/12/2026 | constraint |
| — | vigência da empresa × geral | a da empresa vence (`nulls last`) |
| T49/T50 | botão on, competência 31/12/2026 / 31/01/2027 | regra 2026 (sem CBS, preço = total) / regra 2027 |
| T51 | GPR botão off, competência 01/2027 | pendência "Ligue a Reforma Tributária 2027…" |
| — | Q2 em competência 2026 ou no Simples | não bloqueia |
| T52 | ligar a GPR | a ICA inalterada |
| T53 | alíquota do imposto ≠ vigência | bloqueio |
| T54 | regra mudou depois do `_post` | pendência "volte para rascunho e lance de novo" |
| T55 | **GPR 29.494,19 embutido** | Clientes D 28.785,70 · CSLL D 283,40 · IRRF D 425,09 · (−)ISS D 850,19 · Receita C 28.339,63 · CBS C 1.143,56 (.17) · IBS UF C 5,50 (**.19**) · IBS Mun C 5,50 (**.20**) · ISS C 850,19 · base 27.489,44 · **D = C = 30.344,38** |
| T56 | ICA 87.033,21 e 4.536,00 | tabela do arquivo 03 §8.2 (D = C = 88.705,06 / 4.623,13) |
| T57 | vServ 38.739,22 (`round_globally`) | CBS 1.563,20 após o acerto; mantida após `_post` e `button_draft` + `_post` |
| T58 | mudar o total, o produto ou `tax_ids` depois; `update_record` do total | reacertado no `_post` |
| T59 | total 29.400,16 | nota 0,01 abaixo + chatter |
| T60 | total vazio; 2 linhas com valor; quantidade 2; desconto 10% | bloqueio |
| T61 | produto + linha zero + seção + nota | passa; a linha zero sai |
| T62 | estorno da GPR 2027; estorno com o centavo acertado | NC com CBS 1.143,56, IBS 5,50/5,50, total 28.785,70; 1.563,20 (no 19, sem espelho, 1.563,21) |
| — | data do estorno | competência enquanto hoje ≤ vencimento e período aberto; senão hoje; nunca futura |
| T63 | ISS `tax_excluded` | `UserError` de configuração |
| T64 | Simples, botão on, 01/2027 | sem CBS/IBS; vServ = valor; CST/cClassTrib; sem retenção |
| — | ISS criado depois das retenções | `UserError` "o ISS precisa vir ANTES das retenções" |
| T65 | XML com diferença total de 0,02 | 1 complemento no diário **geral**, na `date` da fatura; FAT seguinte sem buraco; `amount_residual` intacto |
| — | XML igual | "Conferida: igual ao XML." |
| T66 | 3 conferências (webhook, consulta, cron) | 1 complemento |
| T67 | diferença > 0,05 ou ISS diferente | divergência + atividade; nada lançado |
| T68 | exceção forçada no gancho; período bloqueado | nota continua `authorized`; divergência marcada |
| T69 | regra 2026; Simples | nada |
| T70 | NFS-e cancelada com complemento | complemento estornado |
| T71 | reconferir com o anexo alterado; usuário sem grupo; XML sem grupo | recusa / recusa / divergência |
| T72 | +0,03 CBS e −0,03 IBS | divergência (tributo a tributo) |
| T73 | `nota_conferir_tributos` com id de outra empresa | filtrado |
| T74 | `update_record` em `gz_rt_ativo`; nos campos de resultado | recusa apontando `configuracao_definir` |
| T75 | `fatura_criar(total_contratado, competencia)` | gravados; nenhuma divisão no MCP |
| T76 | `emissao_diagnostico(move_ids)` | regra, competência, `dCompet`, vServ, previsto × XML, sem payload |

### 3.4 Homologação Focus (dono; a partir de 04/01/2027)
| # | O quê | Esperado |
|---|---|---|
| E0-a | DPS com `dCompet` futuro | rejeição E0015 (confirma o `min`) |
| E0-b | GPR com `dCompet` do mês anterior | aceita |
| E0-c | DPS com `tipo_retencao_pis_cofins` "8", CST "00" e depois "08", sem PIS próprio | registrar qual a Sefin aceita |
| E0-d | Host do XML | o XML vem do host da API? |
| T80 | GPR 29.494,19, competência 01/2027 | DANFSe: vServ 28.339,63, vBC 27.489,44, vCBS 1.143,56, vIBSUF 5,50, vIBSMun 5,50, **vTotNF 28.785,70?**; conferência "igual". Idem ICA clínica e odonto. FOR Simples com CST e sem CBS cobrada. GPR de competência 12/2026 em janeiro: regra 2026 e "8". Um total ,xx5 para descobrir o arredondamento da Sefin |

## 4. Configuração e implantação (só com o dono)

1. Docker local: backup (`pg_dump` + filestore, tamanho conferido) → `-u` dos módulos → contagem de `ERROR|CRITICAL` = 0 → só então reiniciar. Nunca reiniciar no meio de um `-u`.
2. Teste manual no Docker (roteiro do `convsul_rt27c_INSTALAR.md` do 19, adaptado): ativar a vigência 2027 com CBS 10,40 **só no local**; ligar na GPR **pela ação com prévia** (conferir a lista: .19/.20/.11 a criar, rótulos .09/.10 a corrigir, .18 fora); conferir contas e impostos; fatura de 04/01/2027 com total 29.494,19 → o quadro e o lançamento do T55; competência 12/2026 com o botão ligado → regra 2026; desligar → Q2; cliente "por fora" → serviço 29.494,19 e CBS por cima. **Não emitir NFS-e** (o banco local é cópia da produção).
3. VPS: backup; `-u` dos módulos; **botão desligado** nas cinco empresas; nunca `--test-enable`.
4. Configuração pelo MCP, com confirmação do dono **antes de cada gravação**:
   - imposto "ISS 2%" da ICA (duas pernas, **sequência menor que a das retenções**); trocar nos produtos RT da ICA; arquivar o de 3%;
   - `description_template` dos perfis clínico/odonto (redação da contabilidade);
   - retirar PIS/COFINS retidos dos produtos RT (a partir de 01/01);
   - vigência 2027: CBS 10,40, ativa (02/01) — depois da migração do rt27d ela vai até 31/12/2027; a 2028 fica desativada até a CBS de 2028 ser confirmada;
   - conta de arredondamentos (código do dono).
5. Calendário: homologação 04/01 → ligar nas cinco pela ação com prévia (04–05/01, cada uma com a empresa ativa na tela; a correção dos rótulos .09/.10 acontece na primeira, porque a conta é compartilhada) → emitir GPR e odonto da ICA (05–06/01).

> **Nota:** as datas acima são de janeiro de 2027. Se o porte ao 20 acontecer depois, a produção do 19 já estará na regra de 2027. Combine com o dono como migrar os dados (contas, impostos, `gz_rt_*`, competências gravadas, conferências) entre as versões. Essa migração **não** faz parte deste pacote.

## 5. Armadilhas que já custaram rodada no 19

| # | Armadilha | Sintoma | Como evitar |
|---|---|---|---|
| 1 | **ISS de duas pernas com sequência ≥ às retenções** | receita sai líquida do ISS; título errado | ISS com sequência menor; o preparar confere a receita = vServ |
| 2 | **`company_dependent` com `default=True`** | todos os clientes sem valor gravado ficariam "por fora" | campo invertido (`gz_rt_cbs_por_fora`) |
| 3 | **Ajuste por `tax_totals` antes de mexer em impostos/preço** | o centavo some em silêncio | acerto sempre como **último** passo do `_post` |
| 4 | **Id do grupo no `tax_totals`** ≠ `tax_group_id` do imposto | ajuste ignorado sem erro | um grupo por tributo; ler o id das próprias linhas |
| 5 | **NC recalcula** | CBS 1.178,93 e cliente com 0,01–35,71 aberto | espelho da origem |
| 6 | **`_post` do core move a data bloqueada em silêncio** | nota de dezembro vai para janeiro | recusar antes do `super` |
| 7 | **`invoice_date` vazia antes do `super()._post`** e o core preenche com o dia do **usuário** (UTC no cron) | competência recalculada por cima da digitada; regra de retenção falha calada | preencher com o hoje da unidade preservando a competência |
| 8 | **`date` de rascunho** no fuso do usuário | competência errada no cron | `_gz_competencia` não usa `date` de fatura |
| 9 | **Data contábil = competência também no mesmo mês** | lançamento futuro → auto-post | só mês anterior |
| 10 | **`dCompet` = fim do mês** | rejeição E0015 nas notas do próprio mês | `min()` só no payload |
| 11 | **Dois `vBC` no XML** | lê a base do ISS | caminho absoluto `infNFSe/IBSCBS/valores/vBC` |
| 12 | **Payload com valores de IBS/CBS** | a Focus descarta; um teste "base do payload = função pura" não prova nada | payload só com CST/cClassTrib |
| 13 | **Bloco IBS/CBS dependente da vigência** | sem vigência, o CST também sumia | CST/cClassTrib sem vigência |
| 14 | **Checagem líquido/total** | toda nota de 2027 recusada | `total_nf` |
| 15 | **Complemento no diário de venda** | consome o número da próxima FAT | diário geral |
| 16 | **`try/except` sem savepoint no gancho** | autorização desfeita → reemissão | savepoint dentro do gancho |
| 17 | **Conferência em toda chamada** (consulta manual, cron, envio) | complemento em dobro | só na 1ª autorização + idempotência + botão restrito |
| 18 | **Conferência na regra 2026** | divergência falsa em toda nota (o XML traz CBS informativa) | portão regra 2027 regular |
| 19 | **`round()` de float** | 4,005 → 4,00 | `Decimal` + `ROUND_HALF_UP` |
| 20 | **`str.format` no modelo** | vazamento de atributo ou `KeyError` | `re.sub` de uma passada |
| 21 | **Contas por código** | CBS no IRPJ (.13) | guardar o id; conferir o `name` |
| 22 | **Gancho alcançando o FATES** | CBS num repasse | `_gz_rt_aplica()` (perfil + código de serviço) |
| 23 | **`gz_vigente` com NULLs primeiro** | a vigência da empresa nunca vence | `nulls last` |
| 24 | **Validar antes de reservar a ref** | quebrou `test_reserva_fiscal` | manter a validação no payload, depois da reserva |
| 25 | **`gz_mcp` sem `gz_addons` no depends** | instalação limpa falha (ParseError) | incluir `gz_addons` no `-i` dos testes; corrigir o manifesto na obra própria |
| 26 | **Catracas do `gz_base`** (contagem de datas UTC, acoplamento) | teste do `gz_base` falha depois de tirar `context_today` | baixar a catraca no mesmo ramo (commit só de teste) |
| 27 | **`configuracao_ler` devolve `None` em `related`** | o MCP diz `None` para `gz_rt_ativo` ligado | conferir pela empresa |
| 28 | **ISS da ICA a 3% no Odoo × 2% na Sefin** | ~R$ 35 de CBS de diferença em toda nota | imposto novo antes do botão; conferência do ISS |
| 29 | **Homologação ≠ produção** (DPS 1.02 × 1.01) | teste verde que não vale | registrar o leiaute de cada teste |
| 30 | **`account_tax_python`** e `extra_tax_data` | dependência nova / JSON interno | não usar no 19; reavaliar no 20 (§1.4) |

## 6. Entrega

- [ ] Relatório com: tabela "API do 19 → API do 20" (§1), commits por etapa, vermelhos guardados, testes antes × depois, **Fontes de verdade**, duplicações removidas e pendentes, decisões do implementador (por quê + custo se errado), verificadores, pendências (arquivo 07 §13 atualizado).
- [ ] Versão do manifesto e CHANGELOG em cada módulo tocado.
- [ ] Pacote conferido por dentro (sem `__pycache__`), com hash e comando de instalação com backup.
- [ ] Nada em produção sem a confirmação do dono.

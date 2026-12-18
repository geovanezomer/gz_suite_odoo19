# 07 · Como os módulos do Odoo 19 foram atualizados

> Parte 7 do pacote de transferência da RT27. É a referência do que existe no 19, para o agente do 20 achar o equivalente. Repositório `geovanezomer/gz_suite_odoo19`, ramo `rt27_emissao`, de `a1636226` (base, `gz_emissao_notas_focus` 19.0.18.12.0) até **`a697648`** (rt27c) e, na fase 1 (rt27d), até **`ef4ca05`** (ver **§14**, que vale sobre o resto deste arquivo onde houver conflito). Arquivo:linha = estado em `a697648`. Veja também: `03` (os números), `06` (por que) e `08` (o roteiro do 20).

---

## 1. Commits e versões

| Etapa | Commit | Hora (17/12) | Conteúdo | Versão do focus |
|---|---|---|---|---|
| E1 | `aeec43a` | 16:37 | `reforma_calculo.py` (função pura) e `gz_calcular` → `arredondar` | 19.0.18.13.0 |
| E2 | `d54f2d0` | 16:46 | competência em `taxable_supply_date`, `dCompet = min`, data contábil, bloqueio, `_gz_rt_aplica`; MCP F1 | 19.0.18.14.0 |
| E3 | `94075a5` | 16:52 | `_gz_valores_fiscais` com CBS/IBS e `total_nf`, payload sem valores; MCP F2 | 19.0.18.15.0 |
| E4 | `9e1ea95` | 16:56 | Lei 12.741 por `gz_nfse_tributo` (F3, tempos 1–2), descrição (F4), marcadores | 19.0.18.16.0 |
| E5 | `62b38a7` | 17:01 | lista única de pendências, avisos, atividade por resumo | 19.0.18.17.0 |
| E6 (SEG-6) | `e2bf49d` | 17:03 | `_download` com host exato, HTTPS e teto (commit próprio) | 19.0.18.18.0 |
| E6 | `cc76c9a` | 17:04 | `nfse_xml.ler_ibs_cbs` e trava de competência/valor com nota enviada | 19.0.18.18.0 |
| E7 | `4eddccf` | 17:10 | retenções por data, CST do parâmetro, dispensa CSLL desligada | 19.0.18.19.0 |
| — | `5ed8682` | 17:13 | só teste: catracas do `gz_base` baixadas (datas UTC: focus 7→2, gz_mcp 39→38) | — |
| E8 | `ac25329` | 17:27 | o botão (`_gz_rt_ligar`), settings, tela de vigência, `nulls last` | 19.0.18.20.0 |
| E9+E10 | `0fbbcc5` | 17:49 | regra da nota, Q2, CBS nativa, embutido, centavo, estorno espelho, painel, campo do cliente | 19.0.18.21.0 |
| E11 | `069ad8f` | 17:51 | conferência com o XML | 19.0.18.22.0 |
| E12 | `6e16cbf` | 18:00 | MCP | 19.0.18.23.0 |
| aviso 15 | `a697648` | 20:01 | aviso de emissão tardia só na regra 2027 regular, dia 15; `_gz_rt_vencimento_cbs` | 19.0.18.24.0 |
| fase 1 | `6c36933`…`ef4ca05` | 21:3x | contas do padrão `l10n_br`, ligar com prévia, vigência 2028, retenção pela emissão, faixa/selo, MCP em duas fases (§14) | **19.0.18.25.0** |

Versões finais: `gz_emissao_notas_focus` **19.0.18.24.0**, `gz_mcp` **19.0.54.5.0**, `gz_financeiro_br` **19.0.43.1.2** (só testes). **Nenhuma migração** e nenhum dado de módulo novo: o campo da competência é do core, e contas/grupos/impostos só nascem pelo botão. Pacotes: `convsul_rt27a` (grupo A), `convsul_rt27b` (A+B, `6e16cbf`), **`convsul_rt27c`** (A+B+aviso, `a697648`).

Grupo A (E1–E7) corrige 2026 e não muda nada com o botão desligado. Grupo B (E8–E12) só age com o botão ligado. A única exceção é o bloqueio Q2.

**E0** (homologação Focus, sem código) e **E13** (remover `_get_fiscal_tax_values` depois de 30 dias de log mudo) estão pendentes.

## 2. O que cada etapa faz

| Etapa | Faz | Testes |
|---|---|---|
| **E1** | Função pura `calcular_embutido`/`decompor`/`arredondar` (Decimal, meio para cima, janela fixa, maior vServ ≤ total). `gz_calcular` passa a usar `arredondar` | T1–T6, `test_gz_calcular_meio_para_cima` (vermelho: `'4.00' != '4.01'`) |
| **E2** | Competência no `taxable_supply_date` (rótulo "Mês do serviço (competência)"), compute = fim do mês da `invoice_date` só em `out_invoice`, normalização no onchange/create/write, `show_taxable_supply_date` para BR. `_gz_competencia()` é o único leitor. `_gz_data_competencia_dps()` = min. `_get_accounting_date_source` só para mês anterior. `_gz_bloqueio_competencia()`. `_post` preenche a `invoice_date` com o hoje da unidade e preserva a competência digitada. `_gz_rt_aplica()` (critério NFS-e). MCP chama o dono | T7–T13, FATES, balcão |
| **E3** | `gz_nfse_tributo` + `cbs/ibs_uf/ibs_mun`. `_gz_valores_fiscais` com `cbs_ibs` e `total_nf`; base = `tax_base_amount` da CBS (2027) ou NT 009 (2026). Checagem por `total_nf`. `_gz_bloco_ibs_cbs` só CST/cClassTrib, sem depender de vigência. `_gz_ibs_cbs_previsto()` para conferência. MCP `nota_conferir_tributos` vira adaptador | T14–T17, T40 |
| **E4** | `_gz_percentuais_12741()` (como hoje, por `gz_nfse_tributo`); `_get_fiscal_tax_values` com `_logger.warning`; testes F6 migrados. `_gz_substituir_marcadores` (re.sub, uma passada), `_gz_tabela_marcadores`, `_gz_descricao_servico` (sem `[RECN]`, sem linha zero), `_gz_pendencias_descricao` (marcador desconhecido; > 1.000 caracteres) | T18–T21 |
| **E5** | `_gz_pendencias_emissao()` → `[(codigo, msg)]`, lido por `_gz_validar_pre_emissao` e `_gz_payload_validar`; validações perfil arquivado, duas naturezas, competência bloqueada; campo `l10n_br_fiscal_avisos` + faixa amarela; `_gz_atividade_por_resumo` | T23–T27 |
| **E6** | `FocusNFeClient._credencial_para` + `_download` em blocos com teto de 20 MB. `nfse_xml.ler_ibs_cbs`. `_gz_recusar_se_nota_enviada` (competência e total no `account.move`; `price_unit/quantity/discount` na linha) | T28–T32 |
| **E7** | `_gz_sem_retencao_pis_cofins` (parâmetro), `_get_computed_taxes` filtra, `_gz_retirar_retencoes_extintas` no `_post` com chatter, CST do parâmetro, dispensa CSLL desligada, estorno com o hoje da unidade | T33–T36 |
| **E8** | `res.company`: botão, data, regime, contas, impostos, situação; `_gz_rt_ligar`, `_gz_rt_pendencias`; `_gz_pendencias_fiscais` mostra a reforma só com o botão ligado; settings A/B; tela e menu de vigência; `gz_vigente` `nulls last` | T41–T48 |
| **E9** | `_gz_rt_regime_da_nota`, `_gz_rt_cbs_na_fatura`, `gz_rt_regime_aplicado` (no `_post`), `rt.regime_mudou`, Q2 `rt.desligado`, `_gz_rt_pendencias_nota` (contas, vigência 6, modelo 7, alíquota ≠ vigência, embutido), `_get_computed_taxes` com os impostos da reforma | T49–T54 |
| **E10** | `res.partner.gz_rt_cbs_por_fora`, `gz_rt_total_contratado`, `_gz_rt_preparar_fatura` (ordem fixa), `_gz_rt_acertar_centavo`, `_gz_rt_espelhar_estorno`, `_gz_rt_data_estorno`, faixa, painel, preço só leitura no embutido, `{valor}` = total | T55–T64 |
| **E11** | `_gz_rt_conferir_xml(_seguro)`, complemento no diário geral, divergência + atividade, hash, "Reconferir XML", estorno do complemento no cancelamento, filtro "Divergência de CBS" | T65–T72 |
| **E12** | `_gz_rt_diagnostico`, `_gz_alerta_classificacao` (000001), `_gz_rt_campos_protegidos`; no `gz_mcp`: filtro de empresa, `emissao_diagnostico(move_ids)`, `fatura_criar(competencia, total_contratado)`, gancho genérico de campos protegidos, `configuracao_definir` só para empresa do usuário | T73–T76 |
| aviso 15 | `_gz_rt_avisos` só na regra 2027 regular, limite dia 15, texto com o vencimento; `_gz_rt_vencimento_cbs` extraído e compartilhado com o estorno | T26 (6 testes novos) |

## 3. Arquivos tocados

`gz_emissao_notas_focus/models/`:
- **novos:** `reforma_calculo.py` (114 linhas), `nfse_xml.py` (83), `reforma_empresa.py` (336), `account_move_reforma.py` (507), `account_move_conferencia.py` (275);
- **alterados:** `account_move.py` (2.575), `account_tax.py`, `gz_classificacao_tributaria.py`, `gz_pendencias_fiscais.py`, `res_config_settings.py`, `res_partner.py`, `focus_nfe_client.py`, `__init__.py`.

Views: `account_move_views.xml`, `res_config_settings_views.xml`, `res_partner_views.xml`, `gz_aliquota_ibscbs_views.xml` (nova). Testes: `rt27_comum.py` + 16 arquivos `test_rt27_*`.

`gz_mcp/models/`: `ai_tool.py`, `mcp_conferencia_fiscal.py`, `mcp_configuracao.py`, `mcp_gestao.py`, `mcp_lote.py`; testes `test_rt27_conferir_tributos`, `test_rt27_e12_mcp`.

`gz_financeiro_br`: só `tests/test_numeros_financeiros.py` (F6 migrado) e versão. `gz_base`: só `tests/catraca_b3.py`.

## 4. Fontes de verdade (cada regra e o seu dono)

| Regra | Dono | Onde (19, `a697648`) |
|---|---|---|
| Arredondamento fiscal a 2 casas | `reforma_calculo.arredondar` | `reforma_calculo.py:51` |
| vServ a partir do total / decomposição | `calcular_embutido` / `decompor` | `reforma_calculo.py:76` / `:56` |
| Competência (mês) | `account.move._gz_competencia()` sobre `taxable_supply_date` | `account_move.py:953` (campo `:882`, compute `:891`) |
| `dCompet` enviado | `_gz_data_competencia_dps()` | `account_move.py:965` |
| "Esta fatura é NFS-e" | `_gz_rt_aplica()` | `account_move.py:974` |
| Data contábil | override de `_get_accounting_date_source()` + depends em `_compute_date` | `account_move.py:991`, `:1001` |
| Competência em período bloqueado | `_gz_bloqueio_competencia()` (usa `_get_violated_lock_dates` e `_format_lock_dates` do core) | `account_move.py:1005` |
| "Hoje" | `gz_base.hoje.hoje(env, empresa)` | `gz_base/hoje.py:70` |
| Dias úteis | `gz_base.dias_uteis` (`dia_util`, `somar_dias_uteis`) | `gz_base/dias_uteis.py:87` |
| Parâmetro de data fiscal | `_gz_param_data()` | `account_move.py:1054` |
| Fim da retenção de PIS/COFINS | `_gz_sem_retencao_pis_cofins()` (`gz_fiscal.retencao_pis_cofins_ate`) | `account_move.py:1075` |
| Rede no `_post` | `_gz_retirar_retencoes_extintas()` | `account_move.py:1088` |
| Impostos sugeridos na linha | `account.move.line._get_computed_taxes` | `account_move.py:2549` |
| CST de PIS/COFINS sem retenção | `gz_fiscal.cst_pis_cofins_sem_retencao`, lido em `_gz_bloco_pis_cofins_retencoes` | `account_move.py:1693` |
| `tpRetPisCofins` | tabela `_GZ_TIPO_RETENCAO` | `account_move.py:1687` |
| Valores fiscais (soma, base, líquido, `total_nf`) | `_gz_valores_fiscais()` | `account_move.py:1624` |
| Bloco IBS/CBS da DPS | `_gz_bloco_ibs_cbs()` (só CST e cClassTrib) | `account_move.py:1415` |
| Previsão de IBS/CBS | `_gz_ibs_cbs_previsto()` → `gz_calcular` | `account_move.py:1442` |
| Classificação suspeita (000001) | `_gz_alerta_classificacao()` | `account_move.py:1490` |
| Percentuais da Lei 12.741 | `_gz_percentuais_12741()` | `account_move.py:1524` |
| Substituição de marcadores | `_gz_substituir_marcadores()` | `account_move.py:1556` |
| Descrição da NFS-e | `_gz_descricao_servico()` (+ `_gz_pendencias_descricao`) | `account_move.py:1589`, `:1605` |
| Pendências da emissão | `_gz_pendencias_emissao()` | `account_move.py:682` |
| Avisos (não bloqueiam) | `_gz_rt_avisos()` | `account_move.py:749` |
| Atividade por resumo | `_gz_atividade_por_resumo()` | `account_move.py:2407` |
| Trava com nota enviada | `_gz_recusar_se_nota_enviada()` (move e linha) | `account_move.py:938`, `:2571` |
| Ligar (contas, grupos, impostos) | `res.company._gz_rt_ligar()` — fase 1: executa `_gz_rt_previa()` (§14) | `reforma_empresa.py:217` |
| Pendências da empresa | `res.company._gz_rt_pendencias()` | `reforma_empresa.py:148` |
| Tratamento da CBS/IBS da empresa | `res.company.gz_rt_regime_ibscbs` (compute) | `reforma_empresa.py:71`, `:117` |
| Regra da nota / leva CBS | `_gz_rt_regime_da_nota()` / `_gz_rt_cbs_na_fatura()` | `account_move_reforma.py:71` / `:88` |
| Embutido ou por fora | `res.partner.gz_rt_cbs_por_fora`, lido só em `_gz_rt_embutida_da_nota()` | `res_partner.py`, `account_move_reforma.py:99` |
| Bloqueio Q2 | `_gz_rt_bloqueio_desligado()` | `account_move_reforma.py:108` |
| Pontos percentuais → fração | `_gz_rt_aliquotas_da_nota()` | `account_move_reforma.py:126` |
| Bloqueios do embutido e da alíquota | `_gz_rt_bloqueios_fatura()` | `account_move_reforma.py:138` |
| Pendências da reforma na emissão | `_gz_rt_pendencias_nota()` | `account_move_reforma.py:180` |
| Preparar a fatura | `_gz_rt_preparar_fatura()` | `account_move_reforma.py:224` |
| Acerto do centavo (único uso do inverse de `tax_totals`) | `_gz_rt_acertar_centavo()` | `account_move_reforma.py:319` |
| Estorno: valores / data | `_gz_rt_espelhar_estorno()` / `_gz_rt_data_estorno()` | `account_move_reforma.py:376` / `:486` |
| Vencimento da CBS | `_gz_rt_vencimento_cbs()` | `account_move_reforma.py:476` |
| Leitura do XML | `nfse_xml.ler_ibs_cbs()` | `nfse_xml.py:52` |
| Conferência e complemento | `_gz_rt_conferir_xml()` (+ `_seguro`, `_lancar_complemento`, `_estornar_complemento`) | `account_move_conferencia.py:69`, `:52`, `:170`, `:206` |
| Diagnóstico para o MCP | `_gz_rt_diagnostico()` | `account_move_conferencia.py:236` |
| Campos que o MCP genérico não grava | `_gz_rt_campos_protegidos()` + `ai.tool._gz_recusar_campos_protegidos` | `reforma_empresa.py:210`, `account_move_reforma.py:503`, `gz_mcp/models/ai_tool.py` |
| Credencial no download | `FocusNFeClient._credencial_para()` | `focus_nfe_client.py` |
| Constantes de contas e impostos | `GZ_RT_CONTAS`, `GZ_RT_RENOMEAR` (❌ saiu na fase 1 → `GZ_RT_ROTULOS`), `GZ_RT_IMPOSTOS`, `GZ_RT_INICIO_MINIMO` | `reforma_empresa.py:27–48` |
| Centavo e tributos | `GZ_RT_CENTAVO = 0,01`, `GZ_RT_TRIBUTOS`, `GZ_RT_TETO_COMPLEMENTO = 0,05` | `account_move_reforma.py:38–40`, `account_move_conferencia.py:32` |

## 5. Campos novos

### 5.1 `res.company` (`reforma_empresa.py`)
| Campo | Tipo | Grupo | Quem grava |
|---|---|---|---|
| `gz_rt_ativo` | Boolean, `copy=False` | `base.group_system` | fase 1: **indicador** na tela (related somente leitura); liga pela ação com prévia ou pelo `configuracao_definir` em duas fases; o `write` continua chamando `_gz_rt_ligar` (caminho interno) |
| `gz_rt_data_inicio` | Date, padrão 2027-01-01; constraint: dia 1 e ≥ 2027-01-01 | `base.group_system` | o dono |
| `gz_rt_simples_regular` | Boolean | — | o dono. Marcado = pendência que **bloqueia** (`regApIBSCBSSN` não existe na Focus) |
| `gz_rt_regime_ibscbs` | Selection compute **stored** (`regular`/`simples_das`/`simples_regular`) a partir de `l10n_br_tax_regime` + `gz_rt_simples_regular` | — | compute |
| `gz_rt_conta_cbs_id`, `_ibs_uf_id`, `_ibs_mun_id`, `_cbs_recuperar_id`, `_ibs_recuperar_id` | Many2one `account.account`, `check_company` | `account.group_account_manager` | o botão (se vazio); a escolha manual vence |
| `gz_rt_conta_arredondamento_id` | Many2one `account.account` | idem | à mão (o botão não cria) |
| `gz_rt_tax_cbs_id`, `_ibs_uf_id`, `_ibs_mun_id` | Many2one `account.tax`, `copy=False` | idem | o botão |
| `gz_rt_situacao` | Text compute | — | `_gz_rt_pendencias` |

`res.config.settings`: `related` com `readonly=False` e os mesmos grupos para o botão, a data e as contas; `gz_rt_regime_ibscbs` e `gz_rt_situacao` só leitura.

### 5.2 `account.move`
| Campo | Tipo | Quem grava |
|---|---|---|
| `taxable_supply_date` (core, redefinido o rótulo/ajuda) | Date | compute (fim do mês da `invoice_date`, só `out_invoice`) ou o operador; normalizado no create/write/onchange; travado com nota enviada |
| `l10n_br_fiscal_avisos` | Text compute (no `_compute_fiscal_pendencias`) | `_gz_rt_avisos` |
| `gz_rt_regime_aplicado` | Selection 2026/2027, `readonly`, `copy=False` | o `_post` |
| `gz_rt_total_contratado` | Monetary (copia no Duplicar, por decisão do implementador) | o operador ou o `fatura_criar`; travado com nota enviada |
| `gz_rt_embutida`, `gz_rt_faixa` | compute | `_compute_gz_rt_faixa` |
| `gz_rt_composicao` | Html compute (sanitize) | `_compute_gz_rt_composicao` (de `_gz_valores_fiscais`) |
| `gz_rt_divergencia_xml` | Boolean, `readonly`, `copy=False`, `index` | a conferência |
| `gz_rt_conferencia` | Text, `readonly`, `copy=False` | a conferência (texto montado pelo código, sem texto bruto do XML) |
| `gz_rt_ajuste_move_id` | Many2one `account.move`, `readonly`, `copy=False` | a conferência |
| `gz_rt_xml_hash` | Char (sha256), `readonly`, `copy=False` | a conferência |

### 5.3 Outros
- `res.partner.gz_rt_cbs_por_fora`: Boolean, `company_dependent=True`, **desmarcado = embutida**. Mais `gz_rt_empresa_regular` (compute com `depends_context("company")`) para mostrar o campo só em empresa regular, na aba de faturamento (`account.view_partner_property_form`, depois de `property_account_position_id`).
- `account.tax.gz_nfse_tributo`: + `cbs` "CBS", `ibs_uf` "IBS estadual", `ibs_mun` "IBS municipal".
- Parâmetros (`ir.config_parameter`): `gz_fiscal.retencao_pis_cofins_ate` (padrão 2026-12-31), `gz_fiscal.cst_pis_cofins_sem_retencao` (padrão "00"), `gz_fiscal.dispensa_csll_ate_10` (desligado). Já existiam `gz_fiscal.ibs_cbs_desde_regime_normal` (2026-10-01) e `gz_fiscal.ibs_cbs_desde_simples` (2027-01-01).
- `gz.aliquota.ibscbs.gz_vigente`: ordem `company_id desc nulls last, data_inicio desc` (antes a vigência geral vencia a da empresa).

## 6. Os fluxos

### 6.1 O `_post` (`account_move.py:1021`)
Para cada `out_invoice` com `_gz_rt_aplica()`, **antes** do `super()._post`, nesta ordem:
1. Sem `invoice_date`: grava o **hoje da unidade**, preservando a competência digitada no mesmo `write` (o core usaria o dia do usuário, UTC no cron, e recalcularia a competência).
2. `_gz_bloqueio_competencia()`: se a competência de mês anterior cai em período bloqueado → `UserError` (o core moveria a data em silêncio).
3. `_gz_retirar_retencoes_extintas()`: emissão > 31/12/2026 → tira `pis_ret`/`cofins_ret` (e a CSLL ≤ 10 se a dispensa estiver ligada), com chatter.
4. Grava `gz_rt_regime_aplicado = _gz_rt_regime_da_nota()`.
5. `_gz_rt_preparar_fatura()`:
   - fora da regra 2027 regular: tira os impostos da reforma da empresa que tenham ficado num rascunho (botão desligado depois), com chatter, e para;
   - `_gz_rt_bloqueios_fatura()` → `UserError` com a lista (total vazio, mais de uma linha com valor, quantidade ≠ 1 ou desconto, alíquota ≠ vigência);
   - (1) retira as linhas de produto de valor zero (chatter);
   - (2) deixa nas linhas exatamente os 3 impostos da empresa;
   - (3) embutido: `price_unit = vServ` de `calcular_embutido(total)`; por fora: alvo = `decompor(valor_servico)`;
   - (4) confere a **receita bruta** = vServ (senão `UserError`: "o ISS precisa vir ANTES das retenções");
   - (5) `_gz_rt_acertar_centavo(alvo, estrito=True)`: base e tributos contra o alvo; até 0,01 por tributo, acerto pelo inverse de `tax_totals` (um grupo por tributo); acima de 0,01 → `UserError` de configuração;
   - (6) assertiva `vServ + CBS + IBS == total − resíduo`; resíduo > 0 → chatter (Q3).

Para cada `out_refund` em rascunho com `reversed_entry_id`: `_gz_rt_espelhar_estorno()` (estrito=False). Depois, `super()._post`.

**Ordem fixa** porque qualquer mudança de preço, imposto ou produto **apaga** o acerto por `tax_totals` (ODO-2/BUG-03): o acerto tem de ser o último passo. É idempotente (T57: o centavo sobrevive a `button_draft` + `_post`).

### 6.2 O botão (`reforma_empresa.py:201` e `:217`)
`write(vals)`: se `vals['gz_rt_ativo']` é verdadeiro, separa as empresas que estavam desligadas, chama o `super`, e depois `_gz_rt_ligar()` nelas. Em `_gz_rt_ligar`, por empresa:
1. Pré-requisitos (`_gz_rt_pendencias()` sem `ligada`): vigência ativa na data de início, regime, e no regular o ISS ativo (`gz_nfse_tributo='iss'`, venda) e a classificação padrão. Faltou → `ValidationError` com a lista, e a transação inteira volta (T44).
2. ❌ (fase 1: contas .17/.19/.20 e .10/.11, sem renomear a .18; ver §14) Contas (`_gz_rt_conta`): busca pelo código na empresa (`with_context(active_test=False)`, `_check_company_domain`). Se não achar, procura em outra empresa e **estende o mesmo registro** (`code_mapping_ids: Command.create({company_id, code})`, `company_ids: Command.link`). Se não existir em lugar nenhum, cria (`reconcile=True`; `liability_current` para .17/.18/.19, `asset_current` para .09/.10). Reativa conta arquivada. Renomeia a .18 só se o nome for "IBS a pagar – corrente". Campo já preenchido não é sobrescrito.
3. Regular (`_gz_rt_garantir_impostos`): alíquotas = `gz_aliquotas(data_inicio)` da classificação padrão. Para CBS, IBS UF e IBS Mun: grupo por empresa (nome "CBS"/"IBS UF"/"IBS Mun", `country_id` = país fiscal); imposto `percent`, `tax_excluded`, `include_base_amount=False`, `is_base_affected=False`, `sequence` 10/11/12, `type_tax_use='sale'`, `gz_nfse_tributo`, pernas `[clear, base, tax 100% → conta]` iguais na fatura e na devolução. Já existe → atualiza `amount` e reativa.
4. Chatter na empresa ("ligada por X, regra a partir de MM/AAAA" + lista do que foi criado ou reaproveitado) e log.

Desligar: só `gz_rt_ativo = False`. A regra volta a 2026; impostos de rascunho saem no próximo `_post`; religar reaproveita os mesmos ids (T43).

### 6.3 A conferência do XML (`account_move_conferencia.py`)
- **Gancho** em `_process_fiscal_authorized` (`account_move.py:2199`): `ja_autorizada` é lido **antes** do `write`; depois do `write` e antes do chatter, `if not ja_autorizada and xml_bytes: self._gz_rt_conferir_xml_seguro(xml_bytes)`.
- **`_seguro`**: `with self.env.cr.savepoint(): _gz_rt_conferir_xml(...)` dentro de `try/except Exception`. Se falhar, marca divergência (em outro savepoint); se nem isso der, só log. **Nunca levanta**: a autorização não pode ser desfeita por uma conferência. Sem savepoint, a transação ficaria abortada, o controlador do webhook faria rollback e devolveria 500, a autorização sumiria e o operador reemitiria (SEG-4).
- **Portão:** `gz_rt_regime_aplicado == '2027'` e empresa `regular`. Senão, não faz nada (o XML de 2026 traz CBS informativa).
- **Hash:** sha256 dos bytes. Se já há hash e mudou: reconferência recusada (`UserError`); automático → não faz nada.
- **Leitura:** `ler_ibs_cbs`. `None` (sem grupo IBSCBS ou ilegível) na regra 2027 → divergência.
- **Comparação** com `_gz_valores_fiscais()`:
  - tributo a tributo: `diferencas = XML − fatura` para CBS, IBS UF e IBS Mun;
  - problema se `vISSQN ≠ ISS da fatura`, se `pAliqAplic ≠ alíquota do ISS`, se a `|vBC − base| > 0,01`, ou se `Σ|diferenças| > 0,05`;
  - `vTotNF` entra só no texto ("informativo").
- **Decisão:**
  - algum problema → `_gz_rt_marcar_divergencia(texto)`: `gz_rt_divergencia_xml=True`, texto, hash, atividade "Conferir CBS/IBS com o XML: FAT…" (`_gz_atividade_por_resumo`), **nada lançado**;
  - já há complemento ou divergência → só reescreve o texto (idempotente; T66);
  - soma 0 → "Conferida: igual ao XML.";
  - período da `date` da fatura bloqueado → divergência ("lance à mão ou reabra");
  - senão → `_gz_rt_lancar_complemento(diferencas)`.
- **Complemento:** `move_type='entry'` no **diário geral** da empresa (no diário de venda consumiria o próximo número FAT), `date` = a da fatura, `ref` "Complemento CBS/IBS × XML — FAT…", **sem `reversed_entry_id`** e sem linha de cliente (o título fica intacto). Por tributo: XML maior → D receita / C conta do imposto da própria linha; XML menor → o inverso. Criado com `with_company(empresa).with_user(SUPERUSER_ID)` e postado. Ligado por `gz_rt_ajuste_move_id`. Chatter.
- **Cancelamento:** `account.move.write` com `l10n_br_fiscal_state='cancelled'`, vindo de qualquer caminho, chama `_gz_rt_estornar_complemento()`, que estorna o complemento na data de hoje da unidade (T70).
- **Reconferir XML:** botão só para `account.group_account_manager`, só com nota autorizada, com o autor no chatter.

## 7. MCP (`gz_mcp`, só adaptadores)

| Ferramenta | Antes | Depois |
|---|---|---|
| `nota_conferir_tributos` | base = `sum(price_subtotal)` (29.494,19, errada); competência = `invoice_date or date or context_today`; regra 000001 no adaptador; `browse(ids)` sem filtro | chama `_gz_valores_fiscais`, `_gz_ibs_cbs_previsto`, `_gz_rt_regime_da_nota`, `_gz_competencia`, `_gz_alerta_classificacao`; devolve `notas[]` (regra, conferência XML, divergência, competência, valor do serviço, base, CBS/IBS lançados e previstos); ids filtrados por `env.companies` + `check_access("read")` (`_gz_notas_da_chamada`) |
| `emissao_diagnostico` | — | com `move_id`/`move_ids`: `_gz_rt_diagnostico()` por nota (regra calculada e aplicada, competência, `dCompet`, vServ, total contratado, embutida, previsto × XML, conferência, divergência, PIS/COFINS retirados, pendências). **Sem payload bruto** |
| `fatura_criar` | `price_unit = valor` | novos `competencia` (→ `taxable_supply_date`) e `total_contratado` (→ `gz_rt_total_contratado`), **só gravados**; a normalização e o vServ são do focus |
| `update_record`, `gravar_lote` | gravavam tudo | gancho genérico `_gz_recusar_campos_protegidos(model, valores)`: se o modelo declara `_gz_rt_campos_protegidos()`, recusa e aponta `configuracao_definir` |
| `configuracao_definir` | `browse(empresa_id)` sem conferir | recusa empresa fora de `env.user.company_ids`; fase 1: `gz_rt_ativo` em **duas fases** (prévia + token do `gz.mcp.plano`), pelo `_gz_rt_previa`/`_gz_rt_ligar(assinatura)`/`_gz_rt_desligar` |

Campos protegidos: em `res.company`, `gz_rt_ativo`, `gz_rt_data_inicio`, os 3 impostos e as 5 contas; em `account.move`, `gz_rt_regime_aplicado`, `gz_rt_divergencia_xml`, `gz_rt_conferencia`, `gz_rt_ajuste_move_id` e `gz_rt_xml_hash`.

## 8. Segurança (o que foi aplicado)

- **Host da Focus:** a credencial só vai por `https` e para o **mesmo hostname** da `base_url` (`api.`/`homologacao.focusnfe.com.br`). Antes, `"focusnfe.com.br" in url` vazava o token para `https://evil.example/x?focusnfe.com.br` e para `focusnfe.com.br.evil.example`. O download lê em blocos de 64 KB com teto de 20 MB. Commit próprio (`e2bf49d`). Se a Focus servir o XML noutro subdomínio que exija token, o download falha com 401 e vira "XML não baixado" no chatter, sem perda de estado (conferir na E0).
- **Leitor XML endurecido** (arquivo 01 §5.3); testes com XXE, billion laughs, 50 MB, dois IBSCBS e malformado → `None`.
- **Marcadores:** `re.sub` de uma passada, com tabela fixa; o valor substituído não é relido; caracteres de controle viram espaço; `{0.__class__}` e `{cooperativa.__class__}` ficam literais; marcador desconhecido = pendência. Nunca `str.format`.
- **Grupos:** botão e data só para `base.group_system`; contas, impostos e "Reconferir XML" só para `account.group_account_manager`.
- **Trava com nota enviada** (`pending`/`authorized`): competência, total contratado, `price_unit`, `quantity` e `discount` não mudam, nem pelo `write` direto nem pelo `update_record`.
- **Conferência:** só na primeira autorização; savepoint; idempotente; hash; complemento com `with_user(SUPERUSER_ID)` explícito, não `sudo()` genérico; texto montado pelo código, sem texto bruto do XML.
- **Chatter** sempre como `Markup(...) % dict`.
- **MCP:** filtro de empresa, `check_access`, campos protegidos, `configuracao_definir` só para empresa do usuário.

## 9. Os três tempos do `_get_fiscal_tax_values` (F3)

1. **Tempo 1 (E4):** criado `_gz_percentuais_12741()`; `_gz_bloco_tributos` passa a chamá-lo.
2. **Tempo 2 (E4):** `_get_fiscal_tax_values` continua, mas emite `_logger.warning("método marcado para remoção chamado: account.move._get_fiscal_tax_values por uid N")` a cada chamada; os 4 testes F6 do `gz_financeiro_br` foram migrados para a função nova, com um quinto caso (nome renomeado). O MCP confirmou que nenhuma ação de servidor nem cron cita o método.
3. **Tempo 3 (E13, pendente):** remover o método depois de **30 dias sem log** em produção, numa versão própria.

## 10. Testes e resultados

### 10.1 Lista resumida (T1–T76)
| Faixa | O que provam | Arquivo (19) |
|---|---|---|
| T1–T6 + arredondar | função pura: 3 casos, ajuste para baixo, meia casa (mata HALF_EVEN), sem solução (0,01), bordas e varredura de 20 mil (nunca acima, sobra mínima ≤ 0,02) | `test_rt27_calculo` |
| E1 | `gz_calcular` meio para cima (20.025,00 × 0,02% = 4,01) | `test_rt27_e1_arredondamento` |
| T7–T13 | dezembro emitido em janeiro (competência, `dCompet`, `date` 31/12, FAT/2026); E0015 (`dCompet` = dia); janeiro em fevereiro; fuso do cron; competência digitada sobrevive ao `_post` sem data; normalização no create/write; período bloqueado recusa; NC e cópia sem competência; fatura sem perfil não muda a data; balcão envia o dia | `test_rt27_e2_competencia` |
| T14 | `nota_conferir_tributos` com base 28.609,36 (era 29.494,19) | `gz_mcp/test_rt27_conferir_tributos` |
| T15–T17 | `total_nf` = `amount_total`; payload 2027 sem valores de IBS/CBS, com "8"; sem a perna de CBS não fecha; 2026 idêntico; bloco sem vigência mantém CST | `test_rt27_e3_valores` |
| T18–T21 | Lei 12.741 independe do nome; sem `[RECN]` e sem linha zero; marcadores sem `format`; marcador desconhecido = pendência; > 1.000 caracteres recusa sem cortar; método velho avisa no log | `test_rt27_e4_descricao` |
| T23–T27 | perfil arquivado; duas naturezas; banner muda com a competência; atividade criada mesmo com outra "a fazer"; `forcar` não pula bloqueio; **aviso do dia 15** (sem aviso em 2026, no Simples e até o dia 15; aviso no dia 16 com o vencimento; vencimento em fim de semana; estorno e aviso leem o mesmo vencimento) | `test_rt27_e5_pendencias` |
| T28 | token não vaza; teto de bytes | `test_rt27_e6_download` |
| T29–T32 | leitor com a NFS-e 14 sintética; XML hostil; sem IBSCBS → `None`; competência e preço travados; rascunho livre | `test_rt27_e6_seguranca` |
| T33–T36 | emitida em 2027 sem PIS/COFINS (criada sem onchange); CST do parâmetro; o onchange já tira; 2026 igual; estorno espelha o PIS; CSLL de R$ 10 retida (dispensa desligada); dispensa ligada vale sobre o valor retido; FATES intacto | `test_rt27_e7_retencoes` |
| T40 | payload 2026 campo a campo contra o capturado em `a1636226` (GPR, ICA, FOR): só mudam `data_competencia`, a descrição e os 8 campos de valor | `test_rt27_t40_regressao` |
| T41–T48 | ligar cria/reaproveita/renomeia; segunda empresa estende as mesmas contas; ligar-desligar-ligar não duplica; escolha manual vence; sem vigência recusa e nada grava; lista todas as faltas; a tela liga só a empresa ativa; Simples só contas; só administrador; conta de outra empresa recusada; data de início; vigência da empresa vence a geral; pendências só com o botão ligado | `test_rt27_e8_botao` |
| T49–T54 | competência 2026 → regra 2026; 2027 → 2027; data de início posterior; **Q2**; Q2 não vale para 2026 nem Simples; ligar uma não liga outra; alíquota ≠ vigência bloqueia; regra mudou depois do lançamento; FATES sem CBS; imposto do produto já traz CBS; desligar tira os impostos do rascunho | `test_rt27_e9_regime` |
| T55–T64 | **lançamento GPR** D = C = 30.344,38; ICA clínica e odonto; centavo do `round_globally` sobrevive; reacerto no `_post`; nota 0,01 abaixo; bloqueios; linha zero sai; **estorno GPR** e do centavo; data do estorno; ISS fora do preço recusa; Simples sem CBS; ISS depois das retenções recusa | `test_rt27_e10_embutido`, `test_rt27_t62_estorno_prova` |
| T65–T72 | igual ao XML; complemento no diário geral; três conferências, um complemento; acima do teto ou ISS diferente; exceção no gancho não derruba; período bloqueado; regra 2026 e Simples nada; cancelada estorna o complemento; XML alterado ou sem grupo; tributo a tributo (+0,03/−0,03 não se compensam) | `test_rt27_e11_conferencia` |
| T73–T76 | id de outra empresa filtrado; 000001 vem do focus; `update_record` no botão recusado; resultado da conferência não se edita; `configuracao_definir` liga a empresa certa e recusa empresa alheia; `fatura_criar` só grava; `emissao_diagnostico` | `gz_mcp/test_rt27_e12_mcp` |

Base comum: `rt27_comum.py`. É uma empresa "como a GPR" (ISS 3% incluído com duas pernas, as quatro retenções). Com 29.494,19 reproduz a NFS-e 14 (ISS 884,83, CBS prevista 102,99). `Rt27Botao` ativa a vigência 2027 com 10,40 e cria .17/.18 (nomes antigos) e .09/.10. **Nenhum id de produção nos testes.**

### 10.2 Vermelhos provados (contra a base, em worktree separado)
- **Contra `a1636226`:** E1 (`'4.00' != '4.01'`), T7–T12, T14 (`KeyError: 'notas'`), T15–T17 (o campo `cbs` não existia), T18 (`'3.65' != '6.15'`), T19 (`[RECN]` presente), T20, T21, T23, T24, T25, T27, T28 (o token ia para as URLs hostis), T32, T33.
- **Contra `5ed8682`:** T62 (`1563.21 != 1563.2`, o cliente ficava com 0,01 aberto) e T73 (`1 != 0`, lia fatura de outra empresa).
- T13, T34, T35, T36 e as bordas de Simples/FATES passam também no código antigo: são guardas de regressão.

### 10.3 Resultados
| Rodada | Testes | Falhas | Erros | Falha nova? |
|---|---|---|---|---|
| Linha de base `a1636226` (focus + financeiro_br + mcp + gz_addons) | 1.439 | 9 | 20 | — |
| Grupo A, `4eddccf` | 1.493 | 9 | 17 | **nenhuma** (3 da base passaram) |
| Base do grupo B, `5ed8682` (com as provas vermelhas) | 1.495 | 11 | 17 | — |
| **Grupo B, `6e16cbf`** | **1.549** | 9 | 17 | **nenhuma**; T40 verde |
| `gz_base` + `gz_emissao_rapida` | 170 | 3 | — | as mesmas catracas dos dois lados |
| `a697648` (aviso 15), só o focus | 282 | 1 | 2 | nenhuma (`TestRefDuplicada` ×2 e `TestRetencoesRegime`, da base) |
| Base `arq_integ1` + conciliação 1.2.1 | 2.014 | 27 | 20 | — |
| **rt27b (`6e16cbf`) + conciliação 1.2.1** | **2.124** | 27 | 18 | **nenhuma** |

Observação: o teste conjunto com a conciliação foi feito com o rt27b (`6e16cbf`), não com o `a697648`. O commit do aviso mexe só no texto e na condição do aviso, e foi testado à parte (linha acima).

## 11. Verificadores (HEAD × base)
| Verificador | Resultado |
|---|---|
| `verificar.py` (focus, mcp, financeiro_br) | 0 que derrubam; 5 "a conferir" (comodels nativos), iguais à base |
| `auditar_odoo.py --ordem --related --acl --views` | ordem, related e ACL corretos; 4 `!!` em views do `gz_conciliacao` (`groups` sem `base.group_system`), anteriores |
| `detectar_colisoes.py` | "Nenhuma colisão perigosa" |
| `gz_base/lint.py --linha-de-base` | 426 grupos conhecidos; **duplicação nova: 0** |

## 12. Decisões do implementador (com custo se errado) que o 20 deve conhecer

- `_gz_rt_aplica()` nasceu no E2 (a data contábil e as retenções precisavam dele). O critério: `out_invoice`, diário de venda, perfil fiscal e código de serviço; a NC segue a origem.
- A sobra mínima pode ser **0,02** (medido em 1,4 milhão de totais).
- `_gz_competencia` não usa a `date` de fatura sem `invoice_date` (a `date` de rascunho está no fuso do usuário ou em UTC no cron).
- O compute da competência só preenche `out_invoice`; mudar a data da fatura recalcula a competência por cima da digitada (o operador da ICA redigita).
- O bloqueio de competência só vale para competência de mês anterior (no mesmo mês o core já trata).
- A vigência deixou de ser pendência do bloco IBS/CBS (validação 6 só na regra 2027).
- Os marcadores são trocados na **emissão**, não no onchange (prévia na tela é pendência, UX-10).
- No T27 a validação continua no payload, depois de reservar a ref (antes quebrava testes de reserva). A fatura bloqueada consome uma ref e um número de DPS, como já acontecia.
- O download exige o host **exato** da API.
- O leitor XML não é importado em `models/__init__`: é função pura importada por quem usa.
- E9 e E10 num commit (mesmo ponto do `_post`).
- Campo do cliente invertido (`gz_rt_cbs_por_fora`): `company_dependent` lê padrão do `ir.default`.
- No Simples o regime da nota pode ser "2027" (faixa, validação 7, payload), mas linhas de CBS só no regular.
- `vTotNF` só informativo; base com tolerância de 0,01; espelho do estorno só até 0,01 por tributo (o parcial fica nativo).
- Data do estorno nunca futura; limite pelo calendário civil.
- O complemento usa a conta do imposto da **própria linha** da fatura; a conta da empresa só se a linha não existir.
- `gz_rt_total_contratado` **copia** no Duplicar (a fatura mensal é duplicada; o vServ é recalculado no `_post`).
- A conta de arredondamento é pendência "atrapalha" (não bloqueia), só com o botão ligado.

## 13. Pendências

| # | Pendência | Dono | Observação |
|---|---|---|---|
| 1 | **Reversão do PIS/COFINS retido de nota de 2026 paga em 2027** (D Clientes / C 1.01.02.03.96/.97 no recebimento) e a tolerância da sobra de 0,01–0,02 para a conta de arredondamentos | `gz_conciliacao` | veredito 10; FISC-08 |
| 2 | **`gz_mcp` depende de `gz_addons` sem declarar**: a view `gz_nfe_recebida_views.xml:337` usa `res.partner.gz_is_prestador_pj`. Num banco novo, instalar só o `gz_mcp` falha (ParseError); em produção funciona porque o `gz_addons` já está instalado | `gz_mcp` | P2, anterior à obra |
| 3 | **Conta "Outras receitas operacionais – arredondamentos"**: o campo existe vazio; o dono define o código | dono | veredito 9 |
| 4 | **`vTotNF` só informativo** na conferência até a homologação (em 2026 é o líquido; em 2027, a confirmar) | T80 | depois, uma linha em `_gz_rt_conferir_xml` |
| 5 | **E13**: remover `_get_fiscal_tax_values` depois de 30 dias de log mudo | focus | versão própria |
| 6 | **ISS 2% da ICA** com **sequência menor que a das retenções** (ex.: 0), duas pernas (2.01.01.09.08 / 3.01.01.01.02.06), trocado nos produtos RT da ICA; o 325 arquivado. Na regra 2027, o sistema recusa a configuração errada; na regra 2026, não | configuração (MCP com confirmação) | achado do grupo B |
| 7 | E0 e T80 na homologação: E0015, CST "00" × "08", host do XML, `vTotNF`, arredondamento (total ,xx5), conferência "igual" nos 3 casos, FOR Simples | dono | a partir de 04/01/2027 |
| 8 | `gz_mcp/nfse_parser.py` lê `valores/vBC` (base do ISS) com ET → deve chamar `nfse_xml.ler_ibs_cbs` | `gz_mcp` | duplicação pendente |
| 9 | `gz_emissao_rapida/gz_emissao_registro.py:181 _gz_hoje` e o `context_today` do `fatura_criar` → `gz_base.hoje` | emissão rápida / `gz_mcp` | anterior |
| 10 | `configuracao_ler` devolve `None` para campos `related` das configurações (o `aplicado` de `gz_rt_ativo` mostra `None`) | `gz_mcp` | anterior |
| 11 | ~~Prévia em duas fases do `configuracao_definir` (SEG-8)~~ | `gz_mcp` | **feito na fase 1** (§14) |
| 12 | Substituição dos marcadores já no formulário (UX-10) | focus | opcional |
| 13 | Webhook com `authorization_header`, processamento assíncrono e status `negado` (FOCUS-10); `limit_req` e máscara do token no nginx (SEG-10) | focus / ops | — |
| 14 | `indDest` sempre e `regApIBSCBSSN` quando a DPS 1.02 entrar em produção na Focus | focus | FOCUS-6/12 |
| 15 | `fator_iss`/ISS 2029–2032 | obra de 2029 | ISS só no imposto |
| 16 | Relatório "passivo × apuração assistida", baixa mensal, split, crédito de compras (importação de NF de entrada lendo vCBS/vIBS; parar de inventar PIS/COFINS em 2027) | `gz_conciliacao` / importação | próximas obras |
| 17 | `description_template` dos perfis 2, 12 e 13 (redação aprovada pela contabilidade) | configuração | pré-requisito da validação 7 em 2027 |
| 18 | O teste T68 ("webhook 200") foi provado em `_process_fiscal_authorized`, não pelo controlador HTTP; o T52 foi provado no nível da empresa | teste | — |
| 19 | Vencimento da CBS pelo calendário civil nacional, sem feriado municipal da matriz | contador | Decreto 12.955, art. 45 |

## 14. Fase 1 (rt27d) — 17/12/2026, ~21h30

Decisões do dono no arquivo 06, fase 11. Ramo `rt27_emissao`, de `647acb4` a `ef4ca05`. Versões: `gz_emissao_notas_focus` **19.0.18.25.0** (migração post `19.0.18.25.0`, só a vigência), `gz_mcp` **19.0.54.6.0**, `gz_financeiro_br` sem mudança.

### 14.1 Commits
| Commit | O quê |
|---|---|
| `6c36933` | contas do padrão `l10n_br`; `_gz_rt_previa`; `_gz_rt_ligar(assinatura)`; `_gz_rt_desligar`; `gz.rt.ligar.wizard`; caixa só leitura; botões na tela |
| `2702d18` | `gz.aliquota.ibscbs._gz_rt_separar_2028` + migração + `<function>` na instalação |
| `e05ca27` | retenção de PIS/COFINS pela data de emissão + pendência `retencao.extinta` |
| `0ba350c` | faixa de divergência no topo e selo "CBS/IBS conferidos" |
| `14cce29` | `gz_mcp`: `configuracao_definir` em duas fases |
| `ef4ca05` | testes `test_rt27_fase1`, versão e CHANGELOG |

### 14.2 Contas (substitui §6.2 passo 2)
`GZ_RT_CONTAS` (campo → código, nome pt, nome en, tipo), conferido em `/opt/odoo19/src/addons/l10n_br/data/template/account.account-br.csv`:

| Campo | Código | Nome ao criar (pt / en) | Tipo |
|---|---|---|---|
| `gz_rt_conta_cbs_id` | 2.01.01.09.17 | CBS a pagar – corrente / CBS Payable – Current | `liability_current` |
| `gz_rt_conta_ibs_uf_id` | 2.01.01.09.19 | IBS UF a pagar – corrente / IBS UF Payable – Current | `liability_current` |
| `gz_rt_conta_ibs_mun_id` | 2.01.01.09.20 | IBS Mun. a pagar – corrente / IBS Mun. Payable – Current | `liability_current` |
| `gz_rt_conta_cbs_recuperar_id` | 1.01.02.03.10 | CBS a Recuperar / CBS to Recover - Credit | `asset_current` |
| `gz_rt_conta_ibs_recuperar_id` | 1.01.02.03.11 | IBS a Recuperar / IBS to Recover - Credit | `asset_current` |

- `reconcile` = falso, como no padrão (a coluna vem vazia). As .17/.18/.09/.10 da produção estão com `reconcile=True` (feitas à mão em 2026): ficam como estão.
- Os nomes pt do padrão para a .20 ("IBS Mun. Pagável – Corrente") e a .11 ("IBS para se recuperar - Crédito") são tradução de máquina; usou-se a forma do plano aprovado (decisão do implementador).
- `GZ_RT_ROTULOS`: .09 "CBS a Recuperar" → "IS Específico a Recuperar"; .10 "IBS a Recuperar" → "CBS a Recuperar". Só pela ação de ligar, só se o rótulo pt (lido com `lang=pt_BR`) ainda for o errado do padrão; sem o pt ativo, nada. Atenção no 19: com o `en_US` **inativo** (caso da base de teste), gravar em pt grava também o `en_US` (`fields_textual.py:335`).
- A .18 não é tocada. O `GZ_RT_RENOMEAR` saiu.
- No `account.tax-br.csv` do 19 a CBS de compra usa a .10 e o IBS de compra a .11; o IBS UF/Mun de venda usa .19/.20.

### 14.3 Ligar com prévia (substitui §6.2)
- **`res.company._gz_rt_previa()`** (dono, sem efeito colateral) → `{"bloqueios", "itens", "assinatura"}`. Itens com `tipo` (conta / rotulo / grupo / imposto), `chave`, `acao` (manter / reaproveitar / estender / criar / renomear / atualizar) e `texto`. A assinatura é o sha256 de `[tipo, chave, acao, id, aliquota]`.
- **`_gz_rt_ligar(assinatura=None)`**: pré-requisitos → `ValidationError`, nada gravado; assinatura diferente da prévia atual → `UserError` ("a situação mudou… abra a prévia de novo"); senão `_gz_rt_executar(itens)` (contas, rótulos, grupos, impostos, `gz_rt_ativo=True` e chatter com os mesmos textos da prévia). Exige `base.group_system` (ou superusuário).
- **`_gz_rt_desligar()`**: `gz_rt_ativo=False` + chatter; nada apagado nem arquivado.
- **Tela** (Configurações → Faturamento → Impostos): `gz_rt_ativo` related **somente leitura**; botões "Ligar a reforma nesta empresa" (desligada), "Completar (prévia)" (ligada) → `action_gz_rt_ligar_previa` → `gz.rt.ligar.wizard`; "Desligar" com `confirm`. Salvar a tela não liga nada.
- **`gz.rt.ligar.wizard`** (TransientModel, ACL só `base.group_system`): `default_get` preenche `previa` (Html), `assinatura`, `tem_bloqueio`; "Confirmar e ligar" chama `_gz_rt_ligar(assinatura)`.
- **Caminho interno**: `write({"gz_rt_ativo": True})` numa empresa desligada continua chamando `_gz_rt_ligar()` (sem assinatura) — testes e código. A tela não grava o campo e o MCP genérico o recusa.

### 14.4 MCP (duas fases)
`configuracao_definir` com `gz_rt_ativo` (sozinho na chamada): sem `token` → `{"plano", "previa", "token", "expira_em", "nada_foi_gravado": true}` (ou `bloqueios`); com o `token` → `_gz_rt_ligar(assinatura)` / `_gz_rt_desligar()` e `gz_marcar_aplicado`. O token é o do `gz.mcp.plano` que o gateway já usava (validade 15 min, uma vez, mesmo usuário, mesma operação e modelo); a ferramenta confere também a empresa. Schema ganhou `token`.

### 14.5 Vigência
`gz.aliquota.ibscbs._gz_rt_separar_2028()` (dono, idempotente): se a linha `aliquota_ibscbs_2027` termina em 2028-12-31 → 2027-12-31 (e o nome "2027-2028 — CBS a definir" → "2027 — CBS a definir"); se nenhuma linha geral (`company_id` vazio) cobre 2028 → cria "2028 — CBS a confirmar", 01/01–31/12/2028, **inativa**, com as alíquotas da 2027 e xmlid `aliquota_ibscbs_2028` (noupdate). Chamado pela migração post `19.0.18.25.0` e, na instalação, por `<function>` dentro do `<data noupdate="1">` (no 19, `_tag_function` em noupdate só roda no `init`). O modelo **não tem** `fator_iss`. A nota de competência 2028 fica parada pela validação 6 (`rt.vigencia`), que já existia.

### 14.6 Retenção pela data de emissão
`_gz_sem_retencao_pis_cofins()` (o mesmo dono): data de emissão = `hoje(env, empresa, l10n_br_fiscal_sent_at)` se a nota já foi enviada; senão `max(invoice_date, hoje da unidade)`. Pendência nova **`retencao.extinta`** em `_gz_pendencias_emissao` (`_gz_pendencia_retencao_extinta`): fatura **lançada** com `pis_ret`/`cofins_ret` nas linhas e `_gz_sem_retencao_pis_cofins()` verdadeiro → "Esta nota é emitida em 2027: PIS/COFINS não são mais retidos. Volte a fatura para rascunho e confirme de novo para retirá-los." O `_post` (`_gz_retirar_retencoes_extintas`) tira na reconfirmação. Antes da fase 1 a `invoice_date` de 2026 mantinha a retenção mesmo reconfirmando em 2027.

### 14.7 Tela da fatura
Faixa vermelha "Divergência de CBS/IBS com o XML autorizado" (com o texto da conferência) e selo verde "CBS/IBS conferidos com o XML autorizado" (com o link do complemento, se houver), depois de `oe_title`. Conferida = `gz_rt_xml_hash` gravado e `gz_rt_divergencia_xml` falso. Nenhum campo novo; a faixa do rodapé saiu.

### 14.8 Testes e resultados
- `test_rt27_fase1` (15): prévia sem efeito colateral (contagens de contas, impostos e grupos, rótulo, chatter), janela = prévia, confirmar liga e é idempotente; assinatura vencida recusa; prévia com bloqueio sem "Confirmar"; desligar pela tela; caixa só leitura e botões na view; escolha manual e rótulo manual vencem; nota de competência 2028 bloqueada; instalação já separa; migração separa, é idempotente e respeita edição manual; 30/12 emitida em 02/01 (pendência com o texto, payload recusado, reconfirmar retira, tipo "8"); nota enviada em 2026 fica como foi; faixa e selo no topo; **plano `l10n_br` real** (`try_loading("br")`: as sete contas existem, prévia só "reaproveitar", ligar não cria conta, impostos em .17/.19/.20, rótulos .09/.10 corrigidos, .18 intocada).
- `gz_mcp/test_rt27_e12_mcp`: T45 em duas fases; token de outra empresa e situação mudada recusados; `gz_rt_ativo` sozinho; desligar em duas fases.
- E8/E10/`rt27_comum`: contas como o `l10n_br` as deixa e as novas expectativas (T41, T42, T44, T45 pela janela; T55 com IBS UF na .19 e IBS Mun na .20).
- Resultados e vermelhos: ver `obra/rt27/RT27_fase1_relatorio.md`.

### 14.9 Para o 20
- Conferir se o `l10n_br` do 20 ainda traz os rótulos pt trocados de .09/.10 antes de portar `GZ_RT_ROTULOS` (se corrigidos, a regra vira no-op e pode sair).
- Conferir no 20 a semântica de `<function>` em `noupdate` e de campo traduzível com `en_US` inativo.
- O `gz.mcp.plano` (duas fases) é o mecanismo do gateway: portar junto.

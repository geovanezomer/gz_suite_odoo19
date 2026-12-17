# 04 · O conselho técnico: a visão de cada conselheiro e as decisões do coordenador

> Parte 4 do pacote de transferência da RT27. Em 17/12/2026, antes de qualquer código, o dono convocou 7 conselheiros para auditar a especificação contra o código real do 19 (`gz_emissao_notas_focus` 19.0.18.12.0), o fonte do Odoo 19 e a produção (só leitura). Depois um coordenador-relator consolidou tudo no plano. Severidade: **P0** dinheiro/dado errado ou vazado · **P1** função principal quebrada · **P2** erro em caso comum com contorno · **P3** atrito/caso raro · **P4** polimento. Veja também: `05` (conselho fiscal), `06` (decisões do dono) e `07` (o que foi implementado).

---

## 0. O que o conselho recebeu

- O prompt original (chave `gz_rt_fase` 2026/2027, CBS embutida por empresa, contas .13/.14/.15/.98/.99, `fator_iss`, `gz.rt.aliquota`) e o prompt de implementação, que o substituiu (reaproveitar `gz.aliquota.ibscbs`, `gz_aliquotas`, `gz_nfse_tributo`, `_gz_valores_fiscais`, `_gz_competencia`; defeitos F1 a F4).
- As 4 respostas técnicas já conferidas no fonte 19: o mecanismo de ajuste de imposto (`tax_totals` → `_inverse_tax_totals`, que acerta a 1ª linha do **grupo**, por isso um `account.tax.group` por tributo); o xpath (`//setting[@id='tax_fiscal_country_234']`, `position="after"`); as datas de bloqueio (`_get_violated_lock_dates`); e as tags do XML (pendentes no começo, depois conferidas no `nfse14.xml`).
- A nota técnica aprovada e um rascunho da função pura (não confiável, mas acabou aprovado no essencial).
- No meio do trabalho, as decisões do dono das 16:09 (botão híbrido) e 16:1x (contas .17/.18/.19).

## 1. ENG: engenharia de software (donos e duplicações)

**Papel:** mapear quem calcula o quê, achar duplicações e propor donos.

| Achado | Sev. | Resumo | Destino |
|---|---|---|---|
| ENG-01 | P2 | `gz_competencia` duplicaria o campo core **`taxable_supply_date`** (stored, `copy=False`, já usado pelo `_compute_date`; precedentes l10n_cz/si/bg/pl) | **Aceito.** A competência mora no campo core |
| ENG-02 | P1 | `dCompet` no último dia do mês **corrente** fica no futuro | Aceito, junto com FISC-02/FOCUS-1: `min()` |
| ENG-03 | P1 | Três arredondamentos para o mesmo tributo (float, Decimal, Sefin): 100 divergências em 10 mil bases | **Aceito**: `reforma_calculo.arredondar` é o único |
| ENG-04 | P1 | A Sefin recalcula; o payload de valores não é a fonte; ~4% dos totais não têm decomposição exata | Aceito |
| ENG-05 | **P0** | Impostos criados por migração apontariam para contas que não existem → **CBS lançada na receita** | Superado pela decisão do botão (nada por migração) |
| ENG-06 | P2 | As 4 checagens de pendência já estavam em dobro; acrescentar 7 "nos dois" dobraria a dívida | **Aceito**: `_gz_pendencias_emissao()` único |
| ENG-07 | P0 se faturam no próprio mês | Botão desligado aplicaria a regra de 2026 a competência 2027 | **Aceito**: bloqueio Q2 |
| ENG-08 | P2 | A alíquota em dois lugares (vigência e `account.tax.amount`) | Aceito: o imposto é portador, conferido |
| ENG-09 | P1 | `líquido == amount_total` quebra toda nota de 2027 | **Aceito**: `total_nf` |
| ENG-10 | P1 | `total_contratado` não pode ser inferido do `price_unit` (dividiria duas vezes num repost) | **Aceito**: total vazio bloqueia |
| ENG-11 | P1 | A conferência do XML marcaria divergência em toda nota de 2026 | **Aceito**: portão regra 2027 |
| ENG-12 | P2 | F3 tem chamador fora (testes F6 do `gz_financeiro_br`) → três tempos | **Aceito** |
| ENG-13 | P3 | `fator_iss` = segunda fonte do ISS, risco de redução dupla | **Aceito**: adiado para 2029 |
| ENG-14 | P3 | Apagar linhas zero não é função da emissão | Parcial: no embutido, o `_post` tira (com chatter); fora dele, a descrição só ignora |
| ENG-15 | P3 | Data do art. 509 em parâmetro; ISS da ICA como imposto novo | Aceito |
| ENG-16 | P4 | `.pyc` do rascunho no worktree | Pacote sem `__pycache__` |

**O que provou:** varredura das bases de 20.000,00 a 29.999,99 (100 divergências float × Decimal); estimativa por tamanho de que o payload 23145 levou o bloco de valores e a Focus descartou. **Decisões que pediu ao dono:** Q-E1 resíduo, Q-E2 complemento automático (recomendou só marcar; **vencido** pela decisão do dono no §4.7), Q-E3 `fator_iss` (adiar), Q-E4 campo da Lei 12.741, Q-E5 bloqueio, Q-E6 `taxable_supply_date`.

## 2. ODO: Python/Odoo 19 (o motor por dentro)

**Papel:** provar no fonte e num banco descartável (`odo_rt27`, módulo-sonda) como o 19 se comporta.

| Achado | Sev. | Resumo | Destino |
|---|---|---|---|
| ODO-1 | P1 | **O Odoo 19 já calcula a CBS sobre `vServ − ISS` sozinho** (ISS incluído + `include_base_amount` + duas pernas; CBS `is_base_affected=False`, sequência > ISS). Lançamento da nota técnica centavo a centavo, sem ajuste | **Aceito: é a base do desenho** |
| ODO-2 | P2 | O ajuste por `tax_totals` funciona, mas **some** quando se tira um imposto, muda o preço, no `copy()` e na NC | Aceito: o ajuste é o **último** passo; estorno espelha |
| ODO-3 | P1 | `round_globally` nas 5 empresas → ~1% das notas com 1 centavo de diferença (29 em 3.000) | **Aceito** (Q7): corrige até 0,01 |
| ODO-4 | P1 | Checagem líquido/total quebra | = ENG-09 |
| ODO-5 | P2 | Tirar PIS/COFINS da base também em 2026 | **Rejeitado** (erro, ver §8) |
| ODO-6 | P2 | O dono certo para tirar/pôr impostos é `_get_computed_taxes` (vale para tela, código e MCP); `invoice_date` pode estar vazia antes do `super()._post` | Aceito |
| ODO-7 | P2 | Data contábil pelo gancho `_get_accounting_date_source`, e não por `write(date)`; o `_post` do core **move a data em silêncio** quando há bloqueio; data futura vira auto-post | **Aceito**: só mês anterior; recusa por bloqueio |
| ODO-8 | P1 | Complemento no diário da fatura consome número de FAT; `reversed_entry_id` é armadilha; `try/except` sem savepoint deixa a transação abortada | **Aceito**: diário geral, campo próprio, savepoint |
| ODO-9 | P2 | Impostos não podem nascer antes das contas; perna sem conta lança na receita; um trio por classificação | Parcial (o botão cria as contas) |
| ODO-10 | P3 | Âncoras do xpath e `check_company` conferidos | Aceito |
| ODO-11 | P2 | Leitor: lxml com parser explícito (`resolve_entities=False`…), XXE testado | **Aceito** |
| ODO-12 | P4 | `fator_iss` dispensa migração | Sem efeito (campo adiado) |

**O que provou (o mais importante para o 20):**
- O motor nativo dá CBS 1.143,56 com `tax_base_amount` 27.489,44, e todas as variações de configuração quebram (ISS `tax_excluded`, CBS com base afetada, CBS antes do ISS).
- O que sobrevive ao ajuste por `tax_totals` e o que não sobrevive (tabela no arquivo 03 §5).
- No 19, o **id do grupo** em `tax_totals` precisa ser o `tax_group_id` do imposto; um grupo homônimo é ignorado sem erro.
- O **botão** deve agir no `res.company.write` (a tela `execute()` grava na empresa ativa; o MCP `configuracao_definir` também passa por ali; um botão `type="object"` não cobriria o MCP).
- Contas no 19: `company_ids` m2m; código por empresa raiz; estender a conta compartilhada com `code_mapping_ids` + `Command.link`.

Rejeitou `extra_tax_data['manual_tax_amounts']` (só vale com preço/impostos idênticos; JSON interno), `fixed`, `division`, `group` e `account_tax_python`.

## 3. FISC: tributário/contábil (lente de CFO)

| Achado | Sev. | Resumo | Destino |
|---|---|---|---|
| FISC-01 | **P0** | **.13/.14 já são IRPJ/CSLL** (ids 516/517); .17/.18 já existem como CBS/IBS sem uso | **Aceito**: .17/.18/.19, por id |
| FISC-02 | **P0** | E0015: último dia do mês contra o faturamento antecipado → rejeição | **Aceito**: `min()` |
| FISC-03 | **P0** | A nota de jan/2027 da GPR sairia no regime 2026 com a Sefin cobrando CBS sem passivo | **Aceito**: calendário de janeiro e bloqueio Q2 |
| FISC-04 | P1 | Checagem líquido/total | = ENG-09 |
| FISC-05 | P1 | ISS de 2029–2032 com dois donos | Aceito: ISS só no imposto |
| FISC-06 | P1 | ~3,9% sem solução (20 mil sorteios: 780 GPR, 770 ICA) | **Aceito** (Q3) |
| FISC-07 | P2 | O Sefin usa o ISS dele: ISS 2% da ICA é pré-requisito (~R$ 35 de CBS por nota) | Aceito: confere `vISSQN`/`pAliqAplic` |
| FISC-08 | P2 | Retenção pela data do **pagamento**: notas de dezembro em aberto pagas em janeiro | Aceito: pendência `gz_conciliacao` |
| FISC-09 | P2 | Dispensa de R$ 10 não é igual para CSLL e IRRF | **Aceito** |
| FISC-10 | P2 | Cancelamento/NC com CBS | Aceito: espelho + data |
| FISC-11 | P2 | Baixa do passivo contra a apuração assistida | Fora do escopo (próxima obra) |
| FISC-12 | P2 | Saldos de PIS/COFINS retidos (≈ R$ 13,5 mil) | Fora do sistema |
| FISC-13 | P1 (P0 se cair) | Enquadramento 04.03/200029 × "convênio" | Parecer + aditivo |
| FISC-14 | P3 | `gz_calcular` em float (26 em 400 mil) | = ENG-03 |
| FISC-15 | P3 | `tax_base_amount` mostraria vServ | Resolvido pelo cálculo nativo (base certa) |
| FISC-16 | P3 | Lei 12.741: o percentual de hoje são retenções | Dono: manter como hoje |
| FISC-17 | P3 | Simples: não enviar valores | Resolvido (payload sem valores) |
| FISC-18 | P4 | Citação errada do Decreto 12.955 para a transição | Corrigida (é a LC 214, art. 408) |

**O que provou:** a conferência à mão dos 3 casos (soluções únicas em ±60 centavos); D = C = 30.344,38; o ISS de 850,19 depende das duas pernas (prova: a FAT/00005 tem ISS 884,83 = 3% × 29.494,19; a FAT/00003, com uma perna, 859,05 "por dentro"); os saldos dos ativos de retenção por empresa; as datas reais de faturamento.

## 4. BUG: caça a defeitos e mutação mental

Confirmou F1, F2 e F3 com testes que ficavam vermelhos (shell com SAVEPOINT + ROLLBACK).

| Achado | Sev. | Resumo | Destino |
|---|---|---|---|
| BUG-01 | P1 | Checagem `total_nf` | = ENG-09 |
| BUG-02 | **P0** | **NC de fatura 2027 desfaz o acerto**: CBS 1.178,93, total 28.821,41, 35,71 sobrando no cliente | **Aceito**: estorno espelho (T62) |
| BUG-03 | P1 | Qualquer recálculo apaga o acerto (mexer no preço e voltar, trocar imposto, produto, quantidade) | **Aceito**: ordem fixa no `_post`, acerto por último |
| BUG-04 | **P0** | Os ganchos alcançariam o repasse **FATES** (mesmo diário, sem perfil; FAT 00015 = 108.529,34) | **Aceito**: `_gz_rt_aplica()` |
| BUG-05 | **P0** | Botão em 2026 e competência 2027 numa empresa regular | = ENG-07 (Q2) |
| BUG-06 | P1 | Competência criada sem onchange (MCP) ficaria errada | **Aceito**: normalização no create/write |
| BUG-07 | P1 | O ajuste ±0,01 nem sempre fecha; um laço "até bater" não termina | Aceito: janela fixa |
| BUG-08 | P1 | Quantidade ≠ 1 ou desconto quebram `price_unit = vServ`; linha zero recorrente | **Aceito**: bloqueio + retirada da linha zero |
| BUG-09 | P1 | Estorno em 2027 de nota de 2026 tiraria o PIS/COFINS | **Aceito**: só `out_invoice` |
| BUG-10 | P1 | Conferência sem idempotência nem desfazer | **Aceito** |
| BUG-11 | P1 | Conferência precisa de portão e de comparar tributo a tributo | **Aceito** |
| BUG-12 | P1 | Dois `vBC` no XML | **Aceito** |
| BUG-13 | P2 | `{}` na descrição e o modelo copiado cru | **Aceito**: `re.sub` |
| BUG-14 | P2 | `gz_rt_data_inicio` sem constraint; **`gz_vigente` com NULLs primeiro** (a vigência da empresa nunca vencia a geral); lote sem savepoint | Aceito: constraint, `nulls last` |

**Deixou 21 cenários de borda** como casos de teste (viraram T3, T4, T5, T6, T10, T11, T26, T33, T34, T36, T57, T58, T60, T61, T66 e outros) e a lista de mutações que a matriz original **não** pegaria: líquido sem CBS, acerto antes de mexer em `tax_ids`, estorno sem espelho, gancho no FATES, HALF_EVEN, laço sem fim, fallback sem normalizar, conferência duplicada ou na regra 2026, `vBC` errado, PIS retirado no `out_refund`, botão desligado com competência 2027.

## 5. UX: operação e mensagens

| Achado | Sev. | Resumo | Destino |
|---|---|---|---|
| UX-1 | P1 | Competência padrão = mês **anterior** à fatura | **Rejeitado** (erro, ver §8). Ficou o mês da fatura (Q5) |
| UX-2 | P2 | Dois settings (botão / contas), contas ocultas no Simples | Aceito |
| UX-3 | P2 | Erro de configuração deve chegar ao dono ao ligar, não ao financeiro ao emitir | **Aceito**: `_gz_rt_pendencias()` + `ValidationError` ao ligar |
| UX-4 | P2 | Não havia tela da vigência | **Aceito**: menu "Alíquotas de IBS/CBS" |
| UX-5 | P2 | Painel "Composição da NFS-e" | Aceito |
| UX-6 | P2 | Copiar o preço da linha para o total | **Rejeitado** (ENG-10: dividiria duas vezes) |
| UX-7 | P3 | O banner de pendências não recalculava com os campos novos | Aceito (depends) |
| UX-8 | P3 | A guarda de atividade contava qualquer "a fazer" e pulava a nova | **Aceito**: `_gz_atividade_por_resumo` |
| UX-9 | P3 | Aviso só no chatter ninguém lê | Aceito: faixa amarela + chatter |
| UX-10 | P3 | Substituir marcadores já no formulário | Adiado (troca na emissão; prévia é pendência) |
| UX-11 | P3 | A situação começa pela sigla da empresa | Aceito |

Contribuiu com os textos de mensagem (padrão "o que houve + por quê + como sair + de quem é") e com o teste das 6 perguntas do operador ("quanto cai na conta?", "por que a nota saiu menor que o contrato?" etc.).

## 6. SEG: segurança

| Achado | Sev. | Resumo | Destino |
|---|---|---|---|
| SEG-1 | P1 | Leitor: nada de `ET.fromstring` solto nem lxml no padrão; teto; recusar DOCTYPE; um único IBSCBS; regex nos números | **Aceito** (com lxml endurecido) |
| SEG-2 | P1 | Reprocessar a partir do anexo: o XML vira lançamento | Parcial: hash sha256 + botão restrito. "Complemento pelo valor do Odoo" **rejeitado** (§8) |
| SEG-3 | P1 | Só o webhook conferia o estado; os outros 4 chamadores repetiriam o complemento | **Aceito**: só na 1ª autorização + idempotência |
| SEG-4 | P1 | Falha no gancho → `rollback` do controlador desfaria a autorização → reemissão | **Aceito**: savepoint dentro do gancho |
| SEG-5 | P1 | `str.format` no template vaza atributos internos (`{cooperativa.__class__}`) e quebra com `{` | **Aceito** |
| SEG-6 | P2 | `_download` mandava o token se a URL **contivesse** "focusnfe.com.br" | **Aceito**: host exato + HTTPS + teto (commit próprio) |
| SEG-7 | P2 | Campos novos sem grupo | **Aceito**: botão `base.group_system`; contas `account.group_account_manager`; trava com nota enviada |
| SEG-8 | P2 | `update_record` genérico gravaria a chave sem prévia | **Aceito**: campos protegidos (prévia em duas fases ficou P3) |
| SEG-9 | P3 | `nota_conferir_tributos` lia ids de outra empresa | **Aceito** (T73, vermelho provado) |
| SEG-10 | P3 | Token do webhook na URL, sem `limit_req` | Pendência de ops |
| SEG-11 | P3 | Chatter com `Markup % dict` | Aceito |

**O que provou:** o `ET` com expat 2.9 recusa billion laughs e não resolve entidade externa; o lxml padrão resolve (`resolve_entities=True`).

## 7. FOCUS: conformidade com a Focus/NFS-e Nacional

| Achado | Sev. | Resumo | Destino |
|---|---|---|---|
| FOCUS-1 | P1 | E0015: dCompet futuro rejeitado | **Aceito**: `min()` só no payload |
| FOCUS-2 | P1 | **A Focus não tem campos de valor de IBS/CBS na NFS-e** (os nomes vêm de NF-e/CT-e); quem calcula é a Sefin | **Aceito**: payload sem valores |
| FOCUS-3 | P1 | Invariante do vTotNF | = ENG-09 |
| FOCUS-4 | P1 | `tpRetPisCofins` "8" exige CST (fica dentro de `piscofins`) | **Aceito**: CST por parâmetro |
| FOCUS-5 | P1 | O ISS da Sefin vem do município (`pAliqAplic`) | Aceito: conferência de ISS |
| FOCUS-6 | P1 | `regApIBSCBSSN` não existe na Focus → `simples_regular` bloqueado | **Aceito** |
| FOCUS-7 | P2 | Homologação ≠ produção; competência 01/2027 só em janeiro | Aceito (calendário corrigido, ver §8) |
| FOCUS-8 | P2 | Teto do xDescServ (1.000); texto da lei em xInfComp | Aceito (recusa acima de 1.000; texto da lei saiu por decisão) |
| FOCUS-9 | P2 | Host exato no download | = SEG-6 |
| FOCUS-10 | P3 | Webhook com `authorization_header`; status `negado` | Pendência |
| FOCUS-11 | P3 | Arredondamento da Sefin pode ser meio para o par | Pendência (T80) |
| FOCUS-12 | P3 | `indDest` sempre (DPS 1.02) | Pendência |

**Fontes:** documentação de campos da Focus (produção e homologação), referências da API, webhooks e as NT 007 e 009. A regra E0015 e o `vTotNF` de 2027 só foram vistos em **fontes de terceiros** (marcados como pendentes).

## 8. Onde os conselheiros erraram (apontado pelo relator)

| Conselheiro | Erro | Por que estava errado |
|---|---|---|
| **UX-1** | "A Convsul emite no mês seguinte ao serviço", e daí o padrão "mês anterior" | Falso para a GPR e o odonto da ICA, que emitem nos dias 1 a 4 do **próprio** mês (pré-pago). O padrão do UX erraria a nota principal da GPR |
| **ODO-5** | Tirar PIS/COFINS da base também em 2026 | Contradiz a NT 009 §2.3 (até 2026, `vBC` desconta vPIS/vCOFINS **próprios**). Sem efeito hoje (ICA/GPR não têm PIS próprio), mas errado na regra |
| **FOCUS-7/D5** (e o §8.6 do prompt) | Primeira nota de competência 2027 só em fevereiro | Não vale para a GPR: a nota de 01/2027 sai no começo de janeiro |
| **SEG-2** | Complemento "calculado pelo valor do Odoo, nunca do XML" | Não faz sentido contábil: o complemento existe justamente para alinhar o razão com o XML (documento fiscal). A proteção certa é outra: hash, teto de 0,05, botão restrito, só na 1ª autorização |
| UX-2 e a nota técnica | Contas .13/.14/.15 | Superadas pela decisão das 16:1x |
| ODO-9 | "Botão só com as 5 contas preenchidas" | Superado pela decisão "o botão cria as contas" |

## 9. As 22 decisões do coordenador (registradas no plano, fora das perguntas ao dono)

Cada uma com o "custo se errado":
1. **Campo core `taxable_supply_date`** em vez de `gz_competencia` (custo: migrar uma coluna).
2. **`min()` da E0015 só no payload**, e o campo continua no fim do mês (custo: nenhum; se a Sefin aceitar futuro, tira o `min`).
3. **Data contábil só de mês anterior**, sem o "ou regime 2027" (custo: nenhum na apuração).
4. **Botão boolean `gz_rt_ativo`** no lugar da seleção `gz_rt_fase` (custo: renomear um campo).
5. **Cálculo nativo** e não "acerto em toda nota" (custo: voltar ao acerto via `tax_totals`, já mapeado).
6. **`round_globally` mantido** e o centavo corrigido no módulo (custo: um complemento de centavo em ~1%).
7. **Base de 2026 com PIS/COFINS próprios** (rejeita ODO-5).
8. **Payload sem valores de IBS/CBS.**
9. **`fator_iss` adiado** (custo: criar o campo na obra de 2029).
10. **Complemento no diário geral** (custo: nenhum; `amount_residual` intacto).
11. **lxml endurecido**, e não ET (custo: trocar o parser numa função).
12. **Total vazio bloqueia**, sem copiar o preço (custo: o operador digita um campo).
13. **Quantidade ≠ 1 e desconto bloqueiam.**
14. **`simples_regular` bloqueado.**
15. **Grupos de acesso** (botão do dono; contas da contabilidade).
16. **Validação 7 (modelo de descrição) só na regra 2027.**
17. **Dispensa de R$ 10**: só CSLL, atrás de parâmetro desligado.
18. **Estorno espelho.**
19. **CST na tabela do dono**, não no perfil.
20. **Conferência só na regra 2027.**
21. **`_download`** com host exato, em commit separado.
22. **Simples: o botão associa as contas, sem impostos.**

Mais: CST/cClassTrib deixam de depender da vigência no payload (antes o bloco inteiro sumia sem vigência).

## 10. O que levar para o 20 deste arquivo

- Os achados **P0** viraram testes obrigatórios: FATES intacto (BUG-04), estorno espelho (BUG-02), contas por id (FISC-01), bloqueio Q2 (ENG-07/BUG-05/FISC-03), E0015 (FISC-02).
- A prova do ODO-1 tem de ser **refeita no 20** antes de qualquer código. Se o motor do 20 não fizer a propagação da base do mesmo jeito, o plano B é acertar as linhas pelo mecanismo de ajuste manual do 20, um grupo por tributo (arquivo 08 §1).
- Os erros do §8 não devem voltar: competência padrão = mês da fatura; base de 2026 com PIS/COFINS próprios; complemento alinha com o XML.

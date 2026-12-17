# 02 · A nota técnica do dono, comentada linha a linha

> Parte 2 do pacote de transferência da RT27. A nota técnica é o documento-mestre do cálculo: "CBS e IBS embutidos no valor contratado — 2027", da Diretoria Financeira, 17/12/2026, **aprovada pela contabilidade**. Caso: NFS-e mensal da GPR à CERGAPA, Lucro Real, regime regular de IBS/CBS. Duas páginas. Abaixo, cada trecho, o veredito do conselho e o fundamento. Veja também: `03` (o cálculo em detalhe), `05` (conselho fiscal) e `06` (decisões).

Legenda: ✅ confirmado sem mudança · 🔧 confirmado com ajuste · ❌ superado por decisão posterior · ⚠️ depende de confirmação externa.

---

## Página 1: o cálculo da nota

### Cabeçalho (os quatro números)

| Linha da nota técnica | Valor | Comentário |
|---|---|---|
| Total contratado | R$ 29.494,19 | ✅ O valor fixo pago pela cooperativa. No Odoo é o campo `gz_rt_total_contratado` da fatura, só no modo **embutido** |
| Valor do serviço na nota | R$ 28.339,63 | ✅ `vServ`. A função pura e o Odoo nativo chegam ao mesmo número (T1, T55) |
| CBS + IBS embutidos | R$ 1.154,56 | ✅ 1.143,56 + 5,50 + 5,50. Equivale a 3,91% do contrato |
| Líquido a receber | R$ 28.785,70 | ✅ = vServ + CBS + IBS − CSLL − IRRF = `amount_total` da fatura = `total_nf` de `_gz_valores_fiscais` |

### Premissas

**"Serviço: consultas médicas — item 04.03.01, NBS 1.2301.21.00, CST 200 / cClassTrib 200029 (saúde humana, Anexo III, redução de 60% — LC 214/2025, art. 130), indicador da operação 030101."**
- ✅ Códigos conferidos nos perfis 2 e 13 do 19.
- 🔧 **Risco de enquadramento** (FISC-13 e o conselho fiscal, pergunta 1): o enquadramento se sustenta enquanto **a própria Convsul presta as consultas**. O risco real é ser requalificado como administração ou intermediação (17.12, alíquota cheia, CBS de 10,40% em vez de 4,16%). Isso daria cerca de R$ 1,7 mil por mês a mais na GPR e R$ 5,4 mil na ICA, com multa de ofício. "Plano de saúde" também tem redução de 60% (art. 237): mudaria a base e o crédito do tomador, não a alíquota. Confiança **média**. Não é código: o aditivo deve dizer "prestação direta, não intermediação", e a descrição da nota deve dizer "consultas prestadas", sem "convênio" nem "administração".
- 🔧 Odontologia (ICA): NBS **1.2301.23.00**, item 04.12. O perfil 12 já usa.

**"Alíquotas 2027: CBS 10,40% e IBS 0,10% (0,05% estadual + 0,05% municipal). Com a redução de 60%: CBS 4,16% · IBS estadual 0,02% · IBS municipal 0,02% — carga total 4,20%."**
- ✅ A CBS de 10,40% é a referência de 10,5% (Resolução do Senado) menos 0,1 p.p. em 2027–2028 (LC 214, art. 347). O IBS de 0,05% + 0,05% está no art. 344. Decisão Q4 do dono, confirmada em 17/12.
- No sistema, **nenhuma alíquota fica no código**. Vem de `gz.aliquota.ibscbs` (vigência) × `reducao` da classificação, por `gz_aliquotas(competência)`. O imposto do Odoo é só o "portador": o `amount` dele é conferido contra a vigência, e uma diferença bloqueia (T53).

**"Base do IBS/CBS = valor do serviço menos o ISS (regra de 2027 a 2032). ISS de Grão Pará: 3%."**
- ✅ Confiança **alta**. Fundamento:
  - LC 214, art. 12, §2º, V: ISS (e ICMS, PIS, COFINS) fora da base de 01/01/2026 a 31/12/2032;
  - art. 12, §2º, I: o próprio IBS/CBS fora da base;
  - NT 009 v1.02, §2.3: `vBC = vServ − descIncond − ajustes − vISSQN` "de 2027 até 2032".
- 🔧 Nada mais sai da base: a CSLL e o IRRF retidos **integram** a base.
- 🔧 **O ISS que conta é o que a Sefin aplica** (`pAliqAplic` do XML), não o do imposto do Odoo. Na ICA o Odoo está em 3% e o Emissor aplica 2%. Sem corrigir, toda nota da ICA diverge do XML em cerca de R$ 35 de CBS (FISC-07 estimou 35,11; com o vServ fixo de 83.592,55, a diferença é 3.407,90 − 3.373,13 = 34,77). A conferência compara `vISSQN` e `pAliqAplic`, e diferença de ISS é sempre divergência.
- 🔧 De 2029 a 2032, a alíquota do ISS cai 10/20/30/40% (EC 132, ADCT; LC 214, art. 508) e o divisor muda todo ano. O conselho técnico decidiu que **o ISS tem um dono só, a alíquota do imposto de ISS da linha**. O campo `fator_iss` do prompt original **não** foi criado (risco de reduzir duas vezes). Fica para a obra de 2029.

**"Retenções (pagamento em 2027): só CSLL 1% e IRRF 1,5%, sobre o valor do serviço. PIS/COFINS deixam de ser retidos (LC 214, art. 509)."**
- ✅ Sobre o **vServ**, não sobre o total (decisão (b) do dono). A CBS/IBS por fora não é receita bruta do prestador.
- 🔧 **O dispositivo exato:** o art. 509 dá nova redação ao art. 30 da Lei 10.833, cuja lista passa a ser só "CSLL" (antes "CSLL, COFINS e PIS/PASEP"), e reescreve o caput do art. 31 (1%). O art. 542, XXI, "c" revoga o §1º do art. 31. A vigência vem do art. 544, III (red. LC 227/2026): **a partir de 01/01/2027**. O economista tinha lido que o art. 509 "só trata da CSLL". O tributarista mostrou que o efeito é justamente **tirar** o PIS e a COFINS do rol.
- 🔧 **A data que vale é a do PAGAMENTO** (o art. 30 fala em "pagamentos efetuados"). No Odoo o proxy é a **data de emissão** > 31/12/2026, em parâmetro. A nota de 2026 paga em 2027 vira reversão na conciliação (pendência do `gz_conciliacao`).
- 🔧 **Diferença de R$ 28,86 se a cooperativa reter sobre o total:** CSLL 294,94 + IRRF 442,41 = 737,35 sobre 29.494,19, contra 283,40 + 425,09 = 708,49 sobre o vServ. A diferença vai para os mesmos ativos de retenção a compensar (1.01.02.03.94/.95), com aviso no chatter, **sem erro** na emissão nem na conciliação. A regra de conciliação é do `gz_conciliacao`.
- 🔧 Dispensa de retenção ≤ R$ 10: vale para a **CSLL**, sobre o **valor retido** (Lei 10.833, art. 31, §3º, que sobrevive ao art. 509). Fica atrás de parâmetro desligado. **IRRF sem dispensa automática** (a Lei 9.430, arts. 67 e 68, não é dispensa geral para PJ). Nos contratos atuais isso nunca acontece (a CSLL só fica ≤ 10 com vServ ≤ 1.000).

### Fórmula

**"Valor do serviço = Total contratado ÷ [1 + 4,20% × (1 − 3%)] = Total ÷ 1,04074"**
- ✅ Derivação no arquivo 03 §2. Para a ICA (ISS 2%): ÷ 1,04116.
- 🔧 A fórmula dá uma **estimativa**. O resultado final sai de uma busca centavo a centavo (o arredondamento das 4 parcelas desloca alguns centavos). Na ICA clínica a estimativa é 83.592,54 e o certo é 83.592,55. No odonto, 4.356,68 → 4.356,69. Nos dois, o ajuste foi +0,01.

**"Conferência: valor do serviço + CBS + IBS estadual + IBS municipal = total contratado. Cada tributo arredondado a 2 casas; o valor do serviço é ajustado em R$ 0,01 até a soma bater."**
- ✅ Cada tributo a 2 casas, **meio para cima** (ROUND_HALF_UP em `Decimal`, nunca `round()` de float).
- 🔧 **"Até a soma bater" nem sempre é possível.** Em cerca de **3,9%** dos totais não existe vServ cuja soma dê exatamente o contrato: IBS UF e IBS Mun têm a mesma alíquota e "pulam" juntos (+0,02). Em cerca de **0,02%**, a menor sobra possível é **0,02**: um centavo a mais de serviço faz a soma andar 0,03. Exemplo: total 29.400,16 → vServ 28.249,28 soma 29.400,15, e 28.249,29 soma 29.400,17. **Decisão Q3 do dono:** a nota fica **abaixo** do contrato (sobra de 0,01, ou até 0,02), **nunca acima**, com aviso no chatter. Nenhum tributo é forçado, porque a Sefin recalcula cada um. A sobra vai na conciliação para "Outras receitas operacionais – arredondamentos" (conta nova, código a definir pelo dono).

### Tabela "Cálculo da nota"

| Item | Base | Alíquota | Valor | Comentário |
|---|---|---|---|---|
| Total contratado | — | — | 29.494,19 | ✅ |
| vServ | — | — | 28.339,63 | ✅ Resíduo 0 |
| ISS | 28.339,63 | 3,00% | 850,19 | ✅ 850,1889 → 850,19 |
| Base IBS/CBS | — | — | 27.489,44 | ✅ = `tax_base_amount` da linha de CBS no Odoo nativo |
| CBS | 27.489,44 | 4,16% | 1.143,56 | ✅ 1.143,5607 |
| IBS estadual | 27.489,44 | 0,02% | 5,50 | ✅ 5,4979 → 5,50 |
| IBS municipal | 27.489,44 | 0,02% | 5,50 | ✅ |
| Conferência | — | — | 29.494,19 | ✅ |
| (−) CSLL | 28.339,63 | 1,00% | 283,40 | ✅ 283,3963 → 283,40 |
| (−) IRRF | 28.339,63 | 1,50% | 425,09 | ✅ 425,0945 → 425,09 |
| Líquido | — | — | 28.785,70 | ✅ |

## Página 2: o lançamento contábil

| Conta (como na nota técnica) | D | C | Comentário |
|---|---|---|---|
| Clientes — CERGAPA (líquido) | 28.785,70 | | ✅ |
| CSLL retida a compensar (ativo existente) | 283,40 | | ✅ 1.01.02.03.95 |
| IRRF retido a compensar (ativo existente) | 425,09 | | ✅ 1.01.02.03.94 |
| Receita de serviços — 751 (bruta = vServ) | | 28.339,63 | ✅ Receita **bruta**. Corrige a divergência FAT/00003 × 00005 |
| CBS a recolher — **2.01.01.09.13** | | 1.143,56 | ❌ **.13 é "IRPJ a Recolher"** (id 516). Vale **2.01.01.09.17** (id 520) |
| IBS estadual a recolher — **2.01.01.09.14** | | 5,50 | ❌ **.14 é "CSLL a Recolher"** (id 517). Vale **2.01.01.09.18** (id 521, renomeada para "IBS estadual a recolher") |
| IBS municipal a recolher — **2.01.01.09.15** | | 5,50 | ❌ Vale **2.01.01.09.19** (nova, criada pelo botão) |
| Dedução da receita — ISS | 850,19 | | ✅ 3.01.01.01.02.06 (perna −100%) |
| ISS a recolher — 2.01.01.09.08 | | 850,19 | ✅ perna +100% |
| **Totais** | **30.344,38** | **30.344,38** | ✅ Fecha |

As contas a recuperar da nota técnica e do prompt (1.01.02.03.98/.99) também ❌ caíram: já existiam **1.01.02.03.09 "CBS a Recuperar" (id 60) e .10 "IBS a Recuperar" (id 61)** nas cinco empresas, sem uso (achado do contador). O dono confirmou .09/.10 em 17/12. Elas ficam associadas, mas **sem uso nesta obra** (crédito de compras é a próxima obra).

**Por que a colisão era P0 (FISC-01):** criar .13/.14 em janeiro falharia por código duplicado. Pior: se alguém configurasse "pelo código", a CBS cairia no passivo de IRPJ e o IBS no de CSLL, distorcendo a apuração de IRPJ/CSLL e a baixa por guia. Daí a regra: **a configuração guarda o id da conta, nunca o código**, e o teste confere o `name`.

**Sobre IBS em duas contas:** o contador sugeriu uma conta só para o IBS (a apuração e a guia do IBS são uma só, do CGIBS), com tag UF/Mun. **O dono decidiu duas contas** (.18 UF e .19 Mun): a decisão de 16:1x vale.

### Os três pontos finais da página 2

| Texto | Veredito |
|---|---|
| "Receita sempre bruta (valor do serviço). O ISS não reduz a linha de receita: é dedução em linha própria." | ✅ Depende do ISS de duas pernas **e** de o ISS vir **antes** das retenções na ordem do motor (achado do grupo B, arquivo 07 §13). O `_gz_rt_preparar_fatura` recusa se a receita da linha ≠ vServ |
| "CBS e IBS não passam pela DRE: saem do valor a receber direto para o passivo. Não há conta de dedução de CBS." | ✅ Os impostos CBS/IBS têm **uma perna só**, para a conta a recolher, igual na fatura e na devolução. Fundamento contábil (contador): Decreto-Lei 1.598/77, art. 12, §4º. O tributo não cumulativo destacado não integra a receita bruta |
| "As retenções sofridas vão para os ativos de retenção a compensar que já existem; PIS/COFINS retidos não existem mais em 2027." | ✅ E os saldos de PIS/COFINS retidos de 2026 (R$ 13.495,26) precisam de fechamento fora do sistema (arquivo 05, pergunta 4) |

## O que a nota técnica não dizia e o sistema teve de decidir

| Tema | Decisão | Onde |
|---|---|---|
| Competência e `dCompet` | Mês do serviço; `dCompet = min(fim do mês, emissão)` (E0015) | 03 §7, 06 |
| Nota sem solução exata | Até R$ 0,02 abaixo, nunca acima | 03 §3 |
| CBS "por fora" (cliente com aditivo) | `vServ` = preço da linha, CBS/IBS por cima | 03 §8 |
| Arredondamento global das empresas | Mantido; o módulo corrige o centavo | 03 §5 |
| Nota de crédito | Espelha a origem; data pela apuração aberta | 03 §9 |
| XML autorizado diferente | ≤ 0,05 complemento; > 0,05 divergência | 07 §6 |
| Empresa com botão desligado e competência 2027 | Bloqueio "Ligue a Reforma Tributária 2027" | 06 (Q2) |
| Lei 12.741 | Como hoje (retenções federais). Não é destaque de CBS/IBS | 03 §10 |

## Referências legais usadas (as que o conselho leu no texto)
- LC 214/2025, compilada com a LC 227/2026: arts. 10 (§§3º e 4º), 12 (§§1º, 2º e 7º), 27, 31–36, 45–47, 53, 57, 130 + Anexo III, 234–243, 271, 344, 347, 378, 408 (§§1º e 3º), 508, 509, 542, 544 (III).
- Decreto 12.955/2026 (Regulamento da CBS), consolidado com o Decreto 13.194/2026: arts. 11 (§§3º e 4º), 13 (§2º V, §6º), 18, 44, 45, 46, 57, 61-A, 616.
- NT SE/CGNFS-e 007 v1.0 (07/02/2026) e 009 v1.02 (23/10/2026).
- Lei 10.833/2003, arts. 30, 31 (§3º), 35 e 36; Lei 11.727/2008, art. 5º; Lei 9.430/1996, arts. 67, 68 e 74; Lei 12.741/2012 e Decreto 8.264/2014.
- ⚠️ O tributarista **não conseguiu ler na íntegra** a Lei 10.833 (arts. 31 §3º, 35, 36), a Lei 9.430 (arts. 67, 68) e a Lei 9.656. Onde se apoiou nelas, marcou "texto não conferido".

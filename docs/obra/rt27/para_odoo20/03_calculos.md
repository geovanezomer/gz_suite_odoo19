# 03 · Os cálculos: fórmula, arredondamento, centavo, casos, lançamento, trajetória

> Parte 3 do pacote de transferência da RT27. Todos os números abaixo foram **recalculados** com a função pura do 19 (`gz_emissao_notas_focus/models/reforma_calculo.py`, commit `a697648`) e batem com a nota técnica (arquivo 02) e com os testes T1–T6, T55–T62. Veja também: `07` (onde cada conta mora no código) e `08` (testes obrigatórios no 20).

---

## 1. Notação

| Símbolo | Significado | GPR | ICA |
|---|---|---|---|
| `T` | total contratado (o que a cooperativa paga) | 29.494,19 | 87.033,21 (clínica) / 4.536,00 (odonto) |
| `i` | alíquota do ISS, em fração | 0,03 | 0,02 |
| `a_cbs` | CBS efetiva = 10,40% × (1 − 60%) | 0,0416 | 0,0416 |
| `a_uf`, `a_mun` | IBS efetivo = 0,05% × (1 − 60%) | 0,0002 cada | 0,0002 cada |
| `a` | `a_cbs + a_uf + a_mun` | 0,0420 | 0,0420 |
| `r(x)` | arredondar a 2 casas, **meio para cima** | | |

As alíquotas efetivas saem de `gz_aliquotas(competência)`, em pontos percentuais e já com a redução. O único ponto que as converte em fração é `_gz_rt_aliquotas_da_nota()`. O ISS sai do `amount` do imposto `gz_nfse_tributo='iss'` da linha. **Nada fica fixo no código.**

## 2. Derivação da fórmula

A cooperativa paga `T`. A CBS/IBS é "por fora" do serviço e a base exclui o ISS:

```
iss   = i · vServ
base  = vServ − iss = vServ · (1 − i)
CBS   = a_cbs · base ;  IBS_UF = a_uf · base ;  IBS_Mun = a_mun · base
T     = vServ + CBS + IBS_UF + IBS_Mun
      = vServ + a · vServ · (1 − i)
      = vServ · [1 + a · (1 − i)]
⇒ vServ = T / [1 + a · (1 − i)]
```

- GPR: divisor = 1 + 0,042 × 0,97 = **1,04074** (o mesmo da nota técnica).
- ICA: divisor = 1 + 0,042 × 0,98 = **1,04116**.

Por que o ISS **não** está no divisor como "por fora": o ISS é **incluído** no vServ (ele é parte do serviço). Só reduz a base da CBS/IBS. Por que CBS e IBS não entram na base um do outro: LC 214, art. 12, §2º, I.

Sem arredondamento, a fórmula é exata. Com quatro parcelas arredondadas a 2 casas (ISS, CBS, IBS UF, IBS Mun), a soma `vServ + CBS + IBS` deixa de ser contínua e anda **aos saltos**. Por isso a fórmula só dá a **estimativa**, e o valor final sai de uma busca.

## 3. O algoritmo (função pura `calcular_embutido`)

```python
from decimal import Decimal, ROUND_HALF_UP
CENTAVO = Decimal("0.01"); _JANELA = 50

def dec(v):        # nunca herdar o erro binário do float
    return v if isinstance(v, Decimal) else Decimal(str(v if v is not None else 0))

def arredondar(v): # O ÚNICO arredondamento fiscal da suíte
    return dec(v).quantize(CENTAVO, rounding=ROUND_HALF_UP)

def decompor(vserv, i, a_cbs, a_uf, a_mun):
    vserv = arredondar(vserv); iss = arredondar(vserv * dec(i)); base = vserv - iss
    return dict(vserv=vserv, iss=iss, base=base, cbs=arredondar(base*dec(a_cbs)),
                ibs_uf=arredondar(base*dec(a_uf)), ibs_mun=arredondar(base*dec(a_mun)))

def soma_nota(p): return p["vserv"] + p["cbs"] + p["ibs_uf"] + p["ibs_mun"]

def calcular_embutido(total, i, a_cbs, a_uf, a_mun):
    total = arredondar(total)
    if total <= 0: raise ValueError(...)
    i, a_cbs, a_uf, a_mun = map(dec, (i, a_cbs, a_uf, a_mun))
    if min(i, a_cbs, a_uf, a_mun) < 0 or i >= 1: raise ValueError(...)
    est = arredondar(total / (1 + (a_cbs + a_uf + a_mun) * (1 - i)))
    est = max(min(est, total), CENTAVO)
    p = decompor(est, i, a_cbs, a_uf, a_mun)
    for _ in range(_JANELA):                    # desce enquanto passar do total
        if soma_nota(p) <= total or p["vserv"] <= CENTAVO: break
        p = decompor(p["vserv"] - CENTAVO, ...)
    else: raise ValueError("janela esgotada")
    for _ in range(_JANELA):                    # sobe enquanto o próximo centavo couber
        s = decompor(p["vserv"] + CENTAVO, ...)
        if soma_nota(s) > total: break
        p = s
    else: raise ValueError("janela esgotada")
    residuo = total - soma_nota(p)
    if residuo < 0: raise ValueError(...)
    return dict(p, residuo=residuo)
```

Propriedades que o teste T6 prova:
- **A soma cresce estritamente com o vServ.** O ISS sobe no máximo 0,01 por centavo de serviço, então a base nunca desce. Por isso "descer até caber e depois subir enquanto couber" acha **o maior vServ com soma ≤ total**.
- **Nunca acima do contrato** (decisão Q3): `soma ≤ total` sempre.
- **Sobra mínima:** se `vServ + 0,01` já passa do total, a sobra é a menor possível. Zero em ~96% dos totais, 0,01 em ~3,9% e **0,02 em ~0,02%** (medido em 1,4 milhão de totais entre 100 e 100.000, com as alíquotas da GPR e da ICA). Na faixa dos contratos (29.100 a 29.600), a varredura do T6 achou sobra máxima de 0,02.
- **Nenhum tributo é forçado.** Cada um continua `r(base × a)`, porque é isso que a Sefin recalcula.
- **Termina sempre** (janela fixa de 50 centavos). Total ≤ 0 → `ValueError`.

Por que `Decimal` e meio para cima, e não `round()` de float: o float guarda 4,005 como 4,00499…, e `round(20025 × 0,02 / 100, 2)` dá **4,00**. A Sefin cobra **4,01**. Medido pelo conselho: o `gz_calcular` antigo (float) divergia do meio para cima em 100 bases entre 20.000,00 e 29.999,99 (base 20.025,00 → 4,00 contra 4,01; base 54.425,00 → 10,88 contra 10,89). Na E1 o `gz_calcular` passou a chamar `arredondar`.

⚠️ **A regra exata de arredondamento da Sefin** (meio para cima × meio para o par) não está publicada para CBS/IBS. A NT 007 usa meio para o par em vPis/vCofins, com tolerância de 0,01. Os valores da NFS-e 14 não distinguem as duas regras. Confirmação: homologação T80, com um total que force ,xx5. Até lá vale meio para cima (o da nota técnica aprovada).

## 4. Os casos centavo a centavo

| Caso | Total | ISS | Estimativa | vServ | ISS | Base | CBS | IBS UF | IBS Mun | Soma | Sobra | CSLL 1% | IRRF 1,5% | Líquido |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| **T1** GPR clínica | 29.494,19 | 3% | 28.339,63 | **28.339,63** | 850,19 | 27.489,44 | 1.143,56 | 5,50 | 5,50 | 29.494,19 | 0,00 | 283,40 | 425,09 | **28.785,70** |
| **T2a** ICA clínica | 87.033,21 | 2% | 83.592,54 | **83.592,55** (+0,01) | 1.671,85 | 81.920,70 | 3.407,90 | 16,38 | 16,38 | 87.033,21 | 0,00 | 835,93 | 1.253,89 | **84.943,39** |
| **T2b** ICA odonto | 4.536,00 | 2% | 4.356,68 | **4.356,69** (+0,01) | 87,13 | 4.269,56 | 177,61 | 0,85 | 0,85 | 4.536,00 | 0,00 | 43,57 | 65,35 | **4.427,08** |
| **T3** ajuste para baixo | 29.494,05 | 3% | 28.339,50 | **28.339,49** (−0,01) | 850,18 | 27.489,31 | 1.143,56 | 5,50 | 5,50 | 29.494,05 | 0,00 | | | |
| **T4** meia casa | 29.494,06 | 3% | 28.339,51 | **28.339,50** | **850,19** (850,185 ↑) | 27.489,31 | 1.143,56 | 5,50 | 5,50 | 29.494,06 | 0,00 | | | |
| **T5** sem solução | 29.400,16 | 3% | 28.249,28 | **28.249,28** | 847,48 | 27.401,80 | 1.139,91 | 5,48 | 5,48 | 29.400,15 | **0,01** | | | |
| sobra 0,02 | 509,64 | 3% | | **489,68** | | | | | | 509,62 | **0,02** | | | |
| **T6** borda | 0,13 | 3% | | 0,12 | 0,00 | 0,12 | 0,00 | 0,00 | 0,00 | 0,12 | 0,01 | | | |
| **T6** borda | 0,01 | 3% | | 0,01 | 0,00 | 0,01 | 0,00 | 0,00 | 0,00 | 0,01 | 0,00 | | | |
| **T6** inválido | 0 / −10 / CBS negativa | | | `ValueError` | | | | | | | | | | |

**O T4 mata a mutação HALF_EVEN:** 28.339,50 × 3% = 850,185. Meio para cima dá 850,19; meio para o par daria 850,18.

**Por que o T5 não fecha (o caso que o dono precisou decidir):**

| vServ | ISS | Base | CBS | IBS UF | IBS Mun | Soma |
|---|---|---|---|---|---|---|
| 28.249,28 | 847,48 | 27.401,80 | 1.139,91 | 5,48 | 5,48 | **29.400,15** |
| 28.249,29 | 847,48 | 27.401,81 | 1.139,92 | 5,48 | 5,48 | **29.400,17** |

Um centavo de serviço sobe a CBS um centavo, e a soma pula de ,15 para ,17. O total ,16 não tem solução. A regra: o maior vServ com soma ≤ total → sobra 0,01, a nota fica abaixo, aviso no chatter. Em casos mais raros o pulo é de 0,03 (CBS e os dois IBS cruzam a meia casa no mesmo passo) e a sobra é 0,02.

**Valores pequenos:** com total de 10,00, sai vServ 9,61, ISS 0,29, CBS 0,39 e IBS 0,00. Nada quebra, mas CBS/IBS zerados em nota pequena precisam ser conferidos com a Sefin.

## 5. O centavo do `round_globally` (o motor nativo × a Sefin)

O Odoo calcula a CBS **nativamente** (§6). As cinco empresas estão em `round_globally`. Nesse modo o ISS é propagado para a base **sem** arredondar, mas a Sefin usa o ISS **já arredondado** (`vBC = vServ − vISSQN`). Em ~1% das notas a CBS do Odoo sai 1 centavo diferente (ODO-3, medido em 3.000 vServ aleatórios: 29 divergências):

| vServ | Odoo `round_globally` | Sefin / função pura |
|---|---|---|
| 38.739,22 | 1.563,21 | **1.563,20** |
| 98.015,34 | 3.955,11 | **3.955,12** |
| 43.831,16 | 1.768,67 | **1.768,68** |

**Decisão Q7 do dono:** manter `round_globally` (mudar mexe em todas as compras importadas de XML, efeito não medido). O módulo compara cada linha de CBS/IBS com a função pura e corrige **até 0,01 por tributo** pelo inverse de `tax_totals` (no 19). Diferença maior que 0,01 é **configuração errada** → `UserError`. Teste T57: vServ 38.739,22 → CBS 1.563,20 depois do acerto, mantida depois do `_post` e de `button_draft` + `_post`.

A base (`tax_base_amount`) também pode diferir 0,01 do `vServ − ISS` arredondado. A conferência com o XML aceita 0,01 de tolerância na base, e zero tolerância extra nos tributos.

## 6. Por que o motor nativo acerta a base `vServ − ISS` (ODO-1, provado no 19)

Configuração exigida:

| Imposto | `amount_type` | Preço | `include_base_amount` | `is_base_affected` | `sequence` | Repartição |
|---|---|---|---|---|---|---|
| ISS (330/325) | percent 3% (2% na ICA) | **incluído** (`tax_included`) | **True** | — | **menor que as retenções e que a CBS** (1 no 19; o "ISS 2%" novo da ICA deve ter 0) | +100% ISS a recolher / −100% (−) ISS |
| CBS | percent 4,16 | fora (`tax_excluded`) | False | **False** | 10 | uma perna, 100% → .17 (fatura e devolução) |
| IBS UF | percent 0,02 | fora | False | False | 11 | 100% → .18 |
| IBS Mun | percent 0,02 | fora | False | False | 12 | 100% → .19 |
| Retenções | percent negativo | fora | False | True (19) | depois do ISS | ativos a compensar |

Mecânica no fonte do 19 (`account_tax.py`): o imposto com perna negativa passa a ser tratado como `price_include=False` no cálculo (1226–1227). Mesmo assim, `_propagate_extra_taxes_base` usa o **campo** `price_include` (True) e, com `include_base_amount`, **subtrai** o ISS da base dos impostos seguintes que tenham `is_base_affected=False` (1031–1049). Resultado, sem nenhum ajuste, numa fatura de preço 28.339,63: CBS 1.143,56 com `tax_base_amount` **27.489,44**; retenções sobre 28.339,63.

**Variações que quebram (por isso a conferência é obrigatória):**
- ISS `tax_excluded` → CBS 1.178,93 e CSLL 291,90;
- CBS com `is_base_affected=True` → base = vServ;
- CBS antes do ISS na ordem → valor 1.178,93 com base 27.489,44 (incoerente);
- **ISS de duas pernas criado DEPOIS das retenções, com a mesma sequência** (achado do grupo B) → o motor trata o ISS como incluído **sem** a perna negativa, e a receita sai líquida do ISS (no teste da ICA, 27.761,65 em vez de 28.328,21). O `_gz_rt_preparar_fatura` recusa: "o ISS precisa vir ANTES das retenções".

⚠️ **No Odoo 20 isto precisa ser provado de novo** antes de qualquer código (arquivo 08 §1).

## 7. Competência, `dCompet` e data contábil

| Situação | `taxable_supply_date` (campo) | `dCompet` enviado | `date` contábil | Regra |
|---|---|---|---|---|
| GPR, fatura de 04/01/2027 (padrão) | 31/01/2027 | **2027-01-04** (min) | 04/01/2027 | Q1/Q5 + E0015 |
| Competência 01/2027 emitida em 05/02/2027 | 31/01/2027 | 2027-01-31 | **31/01/2027** | mês anterior → data contábil = competência |
| ICA clínica: competência 12/2026 digitada, fatura de 05/01/2027 | 31/12/2026 | 2026-12-31 | **31/12/2026** (FAT/2026/…) | regra 2026, sem PIS/COFINS retidos |
| Cron em `2027-02-01 02:00 UTC`, sem data | 31/01/2027 | 2027-01-31 | — | "hoje" da unidade (Brasília), não UTC |
| Digitar 10/02/2027 / 15/02/2028 | 28/02/2027 / 29/02/2028 | | | normalização no create/write/onchange |
| Competência de mês anterior em período bloqueado | — | — | **recusa** | o core moveria a data em silêncio |

## 8. O lançamento contábil

### 8.1 GPR, regra 2027, **embutida** (T55)

| Conta | D | C |
|---|---|---|
| Clientes (CERGAPA) | 28.785,70 | |
| CSLL retida a compensar (1.01.02.03.95) | 283,40 | |
| IRRF retido a compensar (1.01.02.03.94) | 425,09 | |
| (−) ISS (3.01.01.01.02.06) | 850,19 | |
| Receita de serviços (bruta = vServ) | | 28.339,63 |
| CBS a recolher (2.01.01.09.17) | | 1.143,56 |
| IBS estadual a recolher (2.01.01.09.18) | | 5,50 |
| IBS municipal a recolher (2.01.01.09.19) | | 5,50 |
| ISS a recolher (2.01.01.09.08) | | 850,19 |
| **Total** | **30.344,38** | **30.344,38** |

Conferências: `amount_total` = 28.785,70 = `total_nf` (líquido 27.631,14 + CBS/IBS 1.154,56). Base (`tax_base_amount` da CBS) = 27.489,44.

### 8.2 ICA, regra 2027, embutida (T56)

| | Clínica | Odonto |
|---|---|---|
| D Clientes | 84.943,39 | 4.427,08 |
| D CSLL / IRRF | 835,93 / 1.253,89 | 43,57 / 65,35 |
| D (−) ISS | 1.671,85 | 87,13 |
| C Receita | 83.592,55 | 4.356,69 |
| C CBS / IBS UF / IBS Mun | 3.407,90 / 16,38 / 16,38 | 177,61 / 0,85 / 0,85 |
| C ISS a recolher | 1.671,85 | 87,13 |
| **D = C** | **88.705,06** | **4.623,13** |

### 8.3 GPR com o cliente **por fora** (aditivo assinado)

`gz_rt_cbs_por_fora` marcado: o vServ é o preço da linha (29.494,19), e a CBS/IBS soma por cima pelo motor nativo.

| Conta | D | C |
|---|---|---|
| Clientes | 29.958,43 | |
| CSLL retida (1% × 29.494,19) | 294,94 | |
| IRRF retido (1,5% × 29.494,19) | 442,41 | |
| (−) ISS | 884,83 | |
| Receita | | 29.494,19 |
| CBS (4,16% × 28.609,36) | | 1.190,15 |
| IBS UF / IBS Mun | | 5,72 / 5,72 |
| ISS a recolher | | 884,83 |
| **Total** | **31.580,61** | **31.580,61** |

A cooperativa paga 30.695,78 antes das retenções (+1.201,59 sobre o contrato atual). Esse é o ponto de partida da renegociação (arquivo 05 §5).

### 8.4 O que a Sefin cobraria com o botão **desligado** (por que existe o bloqueio Q2)

Sem o botão, a fatura de competência 01/2027 sairia com vServ = 29.494,19 e nenhuma CBS no razão. Como a DPS só leva CST/cClassTrib, a Sefin calcularia sozinha CBS de r(28.609,36 × 4,16%) = **1.190,15** e IBS de 5,72 + 5,72. A CBS entraria na apuração assistida sem passivo no Odoo. Na ICA, isso daria ≈ R$ 3,6 mil por mês (≈ R$ 4,8 mil somando as duas empresas). Daí o bloqueio "Ligue a Reforma Tributária 2027".

### 8.5 A retenção sobre o total (R$ 28,86)

Se a cooperativa reter sobre o total (29.494,19): CSLL 294,94 + IRRF 442,41 = 737,35. Sobre o vServ: 283,40 + 425,09 = 708,49. Diferença **28,86**. O recebimento chega 28,86 menor. Na conciliação, a diferença vai para os mesmos ativos 1.01.02.03.94/.95, com aviso. Não é erro de emissão.

## 9. Estorno (nota de crédito) da fatura 2027

- **Valores:** espelham a origem, linha a linha (BUG-02). Sem o espelho, o 19 recalculava a NC: no caso GPR, CBS 1.178,93, IBS 5,67 + 5,67 e total 28.821,41 (com o acerto via `tax_totals` perdido); no caso do centavo, 1.563,21 em vez de 1.563,20, com 0,01 sobrando no cliente (T62, vermelho provado contra `5ed8682`). O espelho só age até 0,01 por tributo. Um estorno **parcial** fica com o cálculo nativo.
- **PIS/COFINS:** o estorno de uma FAT de 12/2026 feito em 01/2027 **mantém** o PIS/COFINS retido da origem (BUG-09, T34).
- **Data** (veredito 5 do conselho fiscal; §13 do plano):

```
se regra aplicada da origem != 2027:           data = hoje da unidade
competência = _gz_competencia()
se hoje <= competência:                        data = hoje           (nunca data futura)
limite = _gz_rt_vencimento_cbs()               (último dia útil, calendário civil, do mês seguinte)
se hoje <= limite e competência não bloqueada: data = competência
senão:                                         data = hoje
```

Exemplo: nota de competência 01/2027 cancelada em 20/02/2027 → data 31/01/2027 (apuração ainda aberta até 26/02/2027). Cancelada em 01/03/2027 → 01/03/2027, como ajuste na apuração corrente.

**Vencimento da CBS (`_gz_rt_vencimento_cbs`):** último dia útil do mês seguinte à competência, pelo calendário **civil** de `gz_base.dias_uteis`: feriados nacionais mais Sexta-feira Santa, **sem** feriados municipais. Competência 01/2027 → **26/02/2027** (sexta; 27 e 28 caem no fim de semana). O Decreto 12.955, art. 45, manda contar os feriados do domicílio da **matriz**. A diferença fica registrada como pendência menor.

## 10. Lei 12.741 em 2026 e 2027 (decisão: como hoje)

`_gz_percentuais_12741()`: federal = soma de `pis + cofins + pis_ret + cofins_ret + csll_ret + irrf_ret + cp_ret` ÷ `valor_servico` × 100, arredondado (meio para cima); estadual "0.00"; municipal "0.00".

| Nota | Federal | Est. | Mun. |
|---|---|---|---|
| GPR 2026 (PIS 0,65 + COFINS 3 + CSLL 1 + IRRF 1,5) | **6,15** | 0,00 | 0,00 |
| GPR 2027 (só CSLL 1 + IRRF 1,5) | **2,50** | 0,00 | 0,00 |
| CSLL renomeada para "Retenção Serviços" (T18) | 6,15 (antes da obra caía para 3,65 em silêncio) | | |

**Em 2027 os percentuais NÃO viram CBS/IBS/ISS** (sabatina do dono, 16:3x): a Lei 12.741 é estimativa ao consumidor final, e o destaque de CBS/IBS é da Receita, nas tags próprias do XML. O campo `gz_rt_texto_lei_12741` e o texto "CBS e IBS destacados" **saíram** do escopo (o T22 caiu). O conselho fiscal confirmou que a lei não obriga em B2B (`indFinal` 0) e que o percentual de retenções é conceitualmente impróprio. A decisão de manter é do dono: custo zero, risco fiscal nulo.

## 11. Trajetória 2027–2033 (parecer do economista)

⚠️ **Hipóteses, não norma:**
- CBS de 10,4% em 2027–2028 e de **10,5%** depois (a referência de 2029 em diante é fixada por resolução do Senado);
- IBS de referência **ilustrativo de 17,4%** (27,9% estimado no total pelo CGIBS, menos 10,5%), aplicado em 10/20/30/40% de 2029 a 2032 (arts. 361–364) e integral em 2033;
- ISS de 3%, caindo 10/20/30/40% de 2029 a 2032 (art. 508) e extinto em 2033;
- ISS fora da base até 2032. Redução de 60% sobre tudo.

Por 100 de vServ, regime "por fora":

| Ano | ISS (3%) | CBS | IBS | CBS+IBS | Carga total | Perda da Convsul se embutir |
|---|---|---|---|---|---|---|
| 2027 | 3,00 | 4,04 | 0,04 | 4,07 | 7,07 | 3,9% |
| 2028 | 3,00 | 4,04 | 0,04 | 4,07 | 7,07 | 3,9% |
| 2029 | 2,70 | 4,09 | 0,68 | 4,76 | 7,46 | 4,5% |
| 2030 | 2,40 | 4,10 | 1,36 | 5,46 | 7,86 | 5,2% |
| 2031 | 2,10 | 4,11 | 2,04 | 6,16 | 8,26 | 5,8% |
| 2032 | 1,80 | 4,12 | 2,73 | 6,86 | 8,66 | 6,4% |
| 2033 | 0 | 4,20 | 6,96 | 11,16 | 11,16 | 10,0% |

Com ISS de 2% (ICA), a CBS/IBS fica ~0,05 p.p. maior por ano e a carga total ~1 p.p. menor até 2032. Em 2033 converge para 11,16%. Cada 1 p.p. de IBS de referência mexe 0,4 p.p. no IBS efetivo de 2033. Leitura: embutido é sustentável em 2027–2028 (3,9%) e inviável em 2033 (10%). Por isso o dono vai **renegociar por fora** (arquivo 06).

**Efeito no sistema:** o divisor muda todo ano. A função pura recebe as alíquotas, sem constante, e aguenta a troca. Os divisores de 2029–2032 do FISC (com IBS hipotético) foram 1,04737 / 1,05442 / 1,06152 / 1,06866, e o vServ da GPR cairia de 28.160,35 para 27.599,19. A redução do ISS de 2029 em diante entra **na alíquota do imposto de ISS** (um dono só), não num `fator_iss` (decisão do coordenador; obra de 2029).

## 12. Checagem `total_nf` (por que nenhuma nota de 2027 sairia sem ela)

Antes: `liquido = vServ − retenções − ISS retido` = 28.339,63 − 708,49 = **27.631,14**, e a fatura soma **28.785,70**. A diferença de 1.154,56 disparava "A NFS-e não fecha com a fatura" em **toda** nota regular de 2027 (ENG-09, ODO-4, FISC-04, BUG-01 e FOCUS-3 acharam o mesmo). Depois:

```
soma ganha cbs, ibs_uf, ibs_mun (só pernas de fator positivo)
cbs_ibs  = CBS + IBS UF + IBS Mun
total_nf = liquido + cbs_ibs
checagem: (retencoes or cbs_ibs) and |total_nf − amount_total| > 0,015 → UserError
```

Em 2026, `cbs_ibs = 0` e o resultado é idêntico ao de antes. Teste T17: tirar a perna de CBS da fatura faz a checagem falhar.

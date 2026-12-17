# 05 · O conselho fiscal: as 12 perguntas, quatro especialistas e os vereditos

> Parte 5 do pacote de transferência da RT27. As 12 perguntas iam ao contador. Em 17/12/2026 o dono pediu que um conselho de especialistas na reforma (LC 214/2025, EC 132/2023, LC 227/2026, Decreto 12.955/2026, NTs da NFS-e) **respondesse e decidisse**. O veredito virou a regra implementada. O coordenador decidiu pelo argumento com a base legal mais firme. Veja também: `02` (nota técnica), `06` (decisões) e `07` (o que o código faz).

Conselheiros:
- **Tributarista**: base legal, enquadramento e risco de autuação. Leu no texto a LC 214 compilada com a LC 227, o Decreto 12.955 consolidado com o 13.194, as NT 007 e 009 e o Decreto 8.264. **Não** conseguiu ler na íntegra a Lei 10.833 (arts. 31 §3º, 35, 36), a Lei 9.430 (arts. 67, 68), a Lei 9.656 e a IN SRF 459.
- **Contador**: lançamentos, datas, compensação, apuração, baixa. Consultou a produção pelo MCP, só leitura.
- **Financeiro**: caixa, conciliação, contas a receber e controle interno. Leu fontes secundárias; marcou o que não conferiu.
- **Economista**: incidência, preço e renegociação. Leu a LC 214 por trechos.

---

## 1. As 12 perguntas, pergunta a pergunta

### P1 · O enquadramento 04.03 / cClassTrib 200029 (60%) está seguro?
| Conselheiro | Posição |
|---|---|
| Tributarista | Sustentável **se a própria Convsul presta as consultas**. O risco real é ser requalificada como administração/intermediação (17.12, alíquota cheia), não como "plano de saúde", que também tem 60% (art. 237). Odonto: NBS 1.2301.23.00. Confiança média, por inferência (arts. 130 e 234) |
| Contador | Efeito contábil: se cair, a receita não muda e o passivo de CBS sobe 6,24 p.p. Se virar plano, a apuração assistida sai no dia 20, não no 15 |
| Financeiro | Manter, mas **não tratar como seguro**: o contrato "por acesso" parece administração. Confiança média-baixa. Provisão gerencial de ~R$ 1,7 mil/mês por contrato até o parecer |
| Economista | Manter; risco médio. O sinal de "plano" é o pré-pagamento fixo com acesso ilimitado; o de "serviço" é a Convsul prestar com agenda e médicos próprios |

**Veredito:** manter 04.03/200029. Blindar o aditivo (prestação direta, não intermediação) e arquivar um parecer escrito antes de 01/2027. Confiança **média**. No sistema: sem mudança. A descrição da nota diz "consultas prestadas", sem "convênio" nem "administração".

### P2 · CST de PIS/COFINS em 2027 com só a CSLL retida: "00" ou "08"?
| Conselheiro | Posição |
|---|---|
| Tributarista | **"00 – Nenhum"** com `tpRetPisCofins` 8, `vRetCSLL` = CSLL, sem vPis/vCofins. Se a Sefin rejeitar, "08". Inferência: "08" pressupõe contribuição vigente que não incide; "00" serve ao grupo que só carrega retenção |
| Contador | Sem efeito contábil. A partir de 2027 nenhuma nota pode gerar linha em PIS/COFINS a recolher |
| Financeiro | "00" como padrão, num parâmetro único; validar na homologação. Confiança baixa |
| Economista | Sem opinião |

**Veredito:** **"00"** como padrão, em parâmetro (`gz_fiscal.cst_pis_cofins_sem_retencao`). A homologação (E0) testa "00" e "08". Confiança média-baixa no código, alta na falta de efeito tributário. Isso **substituiu** a decisão técnica da sabatina das 16:3x, que tinha escolhido "08".

### P3 · Dispensa de retenção até R$ 10
| Conselheiro | Posição |
|---|---|
| Tributarista | **CSLL: sim**, sobre o valor retido ≤ R$ 10 (pagamento ≤ R$ 1.000), por pagamento. O art. 509 reescreve só o caput do art. 31 e conserva o §3º; o §4º (soma do mês) foi revogado em 2015. **IRRF de PJ: não** (art. 67 da Lei 9.430 é linguagem de PF; art. 68 só veda DARF < 10) |
| Contador | Imaterial nos contratos atuais |
| Financeiro | CSLL sim; diz existir regra própria de dispensa para o IRRF, **sem norma conferida** |
| Economista | — |

**Veredito:** CSLL dispensada sobre o **valor retido** ≤ R$ 10, atrás de parâmetro **desligado** (`gz_fiscal.dispensa_csll_ate_10`). IRRF nunca dispensado. Confiança média.

### P4 · Saldos de PIS/COFINS retidos a compensar (~R$ 13,5 mil)
O contador achou na produção: **R$ 13.495,26** (ICA 9.189,10, de out a dez; GPR 4.306,16, de set a dez), só com débitos e **nenhuma baixa**. Boa parte é **falta de baixa contábil**, não crédito ocioso:
- a GPR pagou em 09/2026 o PIS de R$ 486,65 inteiro por DARF, sem deduzir a retenção de R$ 191,71;
- a ICA, em 09/2026, parece ter deduzido na DCTFWeb, mas o ativo não foi baixado e o passivo ficou aberto (resíduo de R$ 364,72 de PIS mais o de COFINS);
- em 10/2026 o "PIS/COFINS a recolher" da ICA é igual, centavo por centavo, às retenções do mês (a 1,65%/7,6% a base seria outra);
- 11/2026 ainda não foi lançado.

| Conselheiro | Posição |
|---|---|
| Tributarista | Deduzir na apuração de 12/2026; o excesso vai a PER/DCOMP em até 5 anos. **Não** contar com compensação contra a CBS (art. 378 fala de crédito da não cumulatividade, não de retenção) |
| Contador | **Primeiro conciliar** set–dez/2026 (Odoo × DCTFWeb) antes de 25/01/2027. Depois deduzir em 12/2026 e mandar o resto a PER/DCOMP (Lei 11.727, art. 5º). Na GPR 09/2026: retificar **ou** PER/DCOMP, nunca os dois. Lançamentos-modelo no parecer |
| Financeiro | Igual (IN RFB 2.121/2022, art. 110, I) |
| Economista | Achou que o art. 378 permitiria compensar com CBS ("prefira a via que gera caixa mais cedo") |

**Veredito:** conciliar DCTFWeb × Odoo; deduzir na apuração de 12/2026 (DARF em 25/01/2027); o resto por PER/DCOMP. **Fora do módulo.** O economista foi vencido no art. 378.

### P5 · Data do estorno/cancelamento de nota de 2027
| Conselheiro | Posição |
|---|---|
| Tributarista | Data da competência original se o cancelamento ocorrer **antes do fim do prazo de apuração** (último dia útil do mês seguinte) e o período estiver aberto; senão, data do cancelamento, como ajuste na apuração corrente. Mesma base e alíquota da original (LC 214, art. 12, §7º; Regulamento, art. 18) |
| Contador | Três casos: (1) cancelamento com a apuração aberta → data original; (2) apuração encerrada → data do cancelamento, estorno de débito na apuração corrente; (3) devolução/desfazimento **depois** do fornecimento → documento próprio na data do evento, mesma alíquota e base. Fórmula pronta para o Odoo |
| Financeiro | Data do cancelamento; só volta à competência se o período estiver aberto **e** a apuração/guia daquele mês ainda não estiver fechada. Nunca reabrir mês pago |
| Economista | Estornar na competência se o período estiver aberto |

**Veredito:** **valores espelham a origem**. Data = competência da origem se a apuração estiver aberta (hoje ≤ vencimento da CBS e período não bloqueado); senão, hoje da unidade. Confiança média (a data contábil é inferência de regime de competência). Implementado em `_gz_rt_data_estorno` (arquivo 03 §9).

### P6 · Base legal da exclusão do ISS (2027–2032)
**Unânime.** Base = **vServ − ISS** (menos desconto incondicional, se houver). Nada mais sai: CSLL e IRRF integram a base. LC 214, art. 12, §2º, V e I; NT 009 §2.3. Confiança **alta**. O economista lembrou: a exclusão cai junto com o ISS a partir de 2029 e acaba em 2033.

### P7 · Vencimento da CBS de 01/2027 e apuração assistida
**Praticamente unânime.** Apuração assistida até **15/02/2027** (quem não entrega DeRE); ajuste ou confirmação até o último dia útil; vencimento em **26/02/2027** (sexta), último dia útil de fevereiro pelo calendário da **matriz** (inclui feriado municipal; Decreto 12.955, art. 45, parágrafo único, red. Decreto 13.194). Sem manifestação, a apuração se presume correta e o crédito fica constituído (art. 46, §§3º e 7º). O IBS segue o regulamento do CGIBS, que ninguém leu; presume-se prazo uniforme (inferência). O último DARF de PIS/COFINS (12/2026) vence em 25/01/2027. Confiança média-alta.

**Efeito no sistema:** o aviso de emissão tardia passou a usar o **dia 15** (e não o 5º dia útil) e a citar o vencimento (arquivo 06, decisão de 20:01).

### P8 · Lei 12.741 em NFS-e B2B
| Conselheiro | Posição |
|---|---|
| Tributarista | **Não obriga** quando o tomador é PJ (`indFinal` 0): o Decreto 8.264, art. 2º, fala em "vendas ao consumidor". O rol do art. 3º **não inclui IR nem CSLL**: os 6,15% de retenções estão conceitualmente errados. Se mantiver: sobre o preço total, com ISS, CBS e IBS |
| Contador | Sem efeito contábil; o texto não pode criar imposto |
| Financeiro | Manter por custo zero, sobre o valor do serviço |
| Economista | Aplica-se (a cooperativa seria consumidora final), sobre vServ. Confiança média-baixa |

**Veredito:** não obriga em B2B. **Manter como hoje** (decisão do dono, sabatina 16:3x), sobre o valor do serviço, sem regex. Os percentuais não viram CBS/IBS.

### P9 · A sobra de R$ 0,01 (nota abaixo do contrato)
| Conselheiro | Posição |
|---|---|
| Tributarista | "Outras receitas operacionais – diferenças de arredondamento". A CBS sobre o centavo é 0,0004, arredonda para zero |
| Contador | Conta de resultado **nova**, "Outras receitas operacionais – arredondamentos/diferenças de recebimento". **Não** na 999001 (código fora do plano, sem mapeamento na ECD). Lançamento no recebimento: D Banco 29.494,20 / C Clientes 29.494,19 / C Outras receitas 0,01. Perda de centavos: o mesmo modelo, ao contrário |
| Financeiro | Conta de resultado "Diferenças de arredondamento/centavos", com limite por documento (≤ 0,05) e alerta se a soma do mês passar de R$ 5 (indício de erro sistemático) |
| Economista | Receita/despesa financeira ou outras receitas; nunca tributo |

**Veredito:** conta nova "Outras receitas operacionais – arredondamentos", configurável por empresa, sem CBS adicional. No 19: o campo `gz_rt_conta_arredondamento_id` existe **vazio**; o botão **não** cria a conta (o código é do dono) e mostra só um aviso. O lançamento é do `gz_conciliacao`. Depois, o grupo A mostrou que a sobra pode ser de **até 0,02**.

### P10 · Nota de dez/2026 paga em jan/2027 sem retenção de PIS/COFINS
**Unânime no mérito.** A retenção é pela data do **pagamento**: um pagamento em 2027 sofre só CSLL e IRRF. O PIS/COFINS retido lançado no ativo na emissão é **revertido contra Clientes** no recebimento (D Clientes / C 1.01.02.03.96 e .97). O PIS/COFINS próprio de 12/2026 continua devido, sem a dedução da retenção que não houve. Se a cooperativa ainda reter em 2027, é retenção indevida: pedir devolução ou PER/DCOMP. O financeiro foi além: para nota de dezembro que vai ser paga em 2027, nem lançar o ativo na emissão. Confiança **alta**. Fundamento: LC 214, art. 509 (arts. 30–31 da Lei 10.833), art. 542 e art. 544, III; art. 408, §§1º e 3º.

**No sistema:** a emissão usa a data de **emissão** como proxy. A reversão no recebimento é pendência do **`gz_conciliacao`**. Melhor ainda: cobrar FAT/2026/00007 (GPR, 27.680,30) e FAT/2026/00018/00019 (ICA, 4.257,04 e 68.679,26) ainda em dezembro.

### P11 · Baixa mensal do passivo de CBS/IBS
**Convergente.** O passivo nasce por nota e é baixado **uma vez por mês, pela apuração assistida confirmada** (débito − créditos − extintos), não pela guia isolada. CBS e IBS são apurados e liquidados **separadamente** (LC 214, art. 47, §1º, I: vedada a compensação cruzada). Quatro modalidades de extinção (art. 27), cada uma com seu lançamento:

| Modalidade | Lançamento |
|---|---|
| Compensação com créditos | D CBS a recolher (.17) / C CBS a recuperar (.09) |
| Guia | D .17 / C Banco |
| Split payment | D .17 / C Cliente, pelo valor segregado |
| Recolhimento pelo adquirente | D .17 / C Cliente, com comprovante |

Crédito de compras só com documento idôneo e fornecedor pago. Split facultativo em 2027 (obrigatório em 2028, fonte secundária). Juros e multa nunca na .17. O contador sugeriu uma conta só para o IBS; o dono manteve .18 + .19. **Fora do escopo** desta obra (próxima obra: fechamento "Apuração CBS/IBS" no `gz_conciliacao`).

### P12 · Fato gerador do contrato pré-pago com nota no dia 1; nota de 12/2026 paga em 2027
É a **maior divergência** do conselho (ver §2). Veredito:
- **GPR e odonto da ICA** (nota no dia 1 a 4, competência = mês corrente): fato gerador na emissão, no mesmo mês. A competência coincide. Confiança alta.
- **Clínica da ICA** (nota em meados de M+1): fato gerador na primeira entre a emissão, o pagamento e a data contratual do direito de receber. Pode cair em M+1. Depende da cláusula de vencimento do contrato. Confiança média.
- **Competência 12/2026:** **sem CBS**, mesmo emitida e paga em 2027 (LC 214, art. 408, §1º; Regulamento, art. 616, §1º). Gera PIS/COFINS de dezembro, a provisionar em 31/12. Confiança **alta**.

**No sistema:** a regra pela **competência** fica confirmada (`gz_rt_data_inicio` = 01/01/2027).

## 2. Onde os conselheiros divergiram

### 2.1 O art. 509: ele acaba com a retenção de PIS/COFINS?
- **Economista:** "o art. 509 altera a Lei 10.833 (retenção de CSLL, art. 31) e não parece tratar de PIS/COFINS". Pediu conferência ao jurídico. Confiança baixa (o extrator resumiu).
- **Tributarista**, com o texto: o art. 509 dá **nova redação ao art. 30** da Lei 10.833, que passa a listar **só a CSLL** (antes "CSLL, COFINS e PIS/PASEP"), e reescreve o caput do art. 31 (1%). A retenção de PIS/COFINS acaba **por supressão no próprio art. 30**. O art. 542, XXI, "c" revoga o §1º do art. 31 (alíquotas de PIS/COFINS na retenção). O art. 542 (III, IX, XVIII e XXI "a") extingue as próprias contribuições. O art. 544, III (red. LC 227) dá efeitos a partir de **01/01/2027**. A hipótese é "pagamentos efetuados" → **vale a data do pagamento**. Confiança alta.
- **Decisão:** vale o tributarista. "O economista está certo ao dizer que o art. 509 trata da CSLL; o efeito é tirar PIS e COFINS do rol."

### 2.2 Fato gerador da nota de 12/2026 emitida em 2027: LC 227 (art. 10, §3º) × art. 408, §1º
- **Economista:** fato gerador no **fornecimento** (art. 10, caput; §1º, III, "término do fornecimento"), logo dezembro de 2026 não tem CBS. Resultado certo, fundamento errado.
- **Financeiro:** pela LC 227, na execução continuada o fato gerador é a **exigibilidade da parcela ou o pagamento**, o que vier primeiro. Se o vencimento da parcela de dezembro cair em janeiro, **há risco de CBS de 2027**. Confiança média-baixa.
- **Tributarista:** o financeiro leu certo a regra geral (art. 10, §3º, e Regulamento, art. 11, §4º: havendo fatura, a parcela é exigível na emissão), e por ela a nota emitida em janeiro teria fato gerador em 2027. **Mas a regra geral não decide este caso; decide a norma de transição.** O art. 408, §1º (red. LC 227), repetido no art. 616, §1º, do Regulamento: a situação que configure fato gerador de PIS/COFINS até 31/12/2026 e de CBS a partir de 2027 → "**não será exigida a CBS**; serão exigidos PIS/COFINS". O §3º reforça: o PIS/COFINS de quem está no regime de competência (ICA e GPR, Lucro Real) considera-se ocorrido no **auferimento**, e "não será exigida a CBS sobre o recebimento".
- **Decisão:** sem CBS na competência 12/2026. Confiança **alta**. Risco operacional que sobra: não se sabe se a Sefin calcula pela `dCompet` ou pela `dhEmi` (inferência, confiança baixa). Se calcular pela data de 2027, a apuração assistida de janeiro trará um débito indevido, a retirar por ajuste. Daí a recomendação: **emitir a nota de dezembro da clínica da ICA até 31/12/2026**.

### 2.3 Outras divergências menores
| Tema | Divergência | Decisão |
|---|---|---|
| CST (P2) | A sabatina do dono tinha escolhido "08"; tributarista e financeiro, "00" | "00" em parâmetro; E0 testa os dois |
| IRRF ≤ R$ 10 (P3) | O financeiro disse que existe dispensa própria (sem norma); o tributarista, que não | Sem dispensa de IRRF |
| Saldo PIS/COFINS × CBS (P4) | O economista via compensação pelo art. 378 | Não (art. 378 = créditos, não retenções) |
| Data do estorno (P5) | Tributarista/economista: competência se aberto. Financeiro: cancelamento, salvo período aberto **e** apuração não fechada | Competência enquanto hoje ≤ vencimento da CBS e período aberto |
| Lei 12.741 (P8) | Economista: aplica-se. Tributarista: não obriga | Como hoje, por decisão do dono |
| Conta do IBS (P11) | Contador: uma conta com tag UF/Mun | Duas contas (.18 e .19), decisão do dono |
| Contas a recuperar | O brief citava .98/.99; o contador achou .09/.10 existentes (ids 60/61) | **.09/.10**, confirmado pelo dono em 17/12 |

## 3. Tabela final de vereditos (o que virou regra)

| # | Veredito | Fundamento | Confiança | Regra no Odoo |
|---|---|---|---|---|
| 1 | Manter 04.03/200029; blindar o aditivo | LC 214 art. 130 + Anexo III; arts. 234–238 | média | sem mudança |
| 2 | CST "00" padrão; E0 testa "00" e "08" | inferência (leiaute NFS-e, NT 007) | média-baixa | parâmetro, padrão "00" |
| 3 | Dispensa da CSLL sobre o valor retido ≤ 10; IRRF sem dispensa | Lei 10.833 art. 31 §3º | média | parâmetro desligado |
| 4 | Conciliar; deduzir em 12/2026; resto em PER/DCOMP | Lei 11.727 art. 5º; IN RFB 2.121/2022 | média | fora do módulo |
| 5 | Estorno: competência se a apuração estiver aberta; senão hoje; valores da original | Decreto 12.955 arts. 44, 46, 57 | média | espelho + `_gz_rt_data_estorno` |
| 6 | Base = vServ − ISS, nada mais | LC 214 art. 12 §2º V; NT 009; art. 508 | alta | já no plano |
| 7 | Assistida até 15/02/2027; vencimento 26/02/2027 | Decreto 12.955 arts. 45–46 | média-alta | aviso do dia 15 + `_gz_rt_vencimento_cbs` |
| 8 | Lei 12.741 não obriga em B2B; manter como hoje | Lei 12.741 art. 1º | média | sem regex, como hoje |
| 9 | Sobra → "Outras receitas operacionais – arredondamentos" | prática contábil | média | campo configurável; conciliação |
| 10 | Nota de 2026 paga em 2027: reverter PIS/COFINS retido no recebimento | LC 214 arts. 509, 542, 544 III | alta | aviso; reversão no `gz_conciliacao` (pendência) |
| 11 | Baixa mensal pela assistida, CBS e IBS separados | LC 214 art. 47 §1º I | média | próxima obra |
| 12 | Competência 12/2026 sem CBS; pré-pago = mês da emissão | LC 214 art. 10 §3º, art. 408 §1º; Decreto 12.955 arts. 11 §4º, 616 | alta | regra por competência |

## 4. Recomendações operacionais (fora do sistema)

| # | O quê | Quem | Quando | Origem |
|---|---|---|---|---|
| 1 | **Emitir a NFS-e de dezembro/2026 da clínica da ICA até 31/12/2026** e provisionar a receita de 12/2026 em 31/12 | financeiro | até 31/12/2026 | tributarista, contador (P12) |
| 2 | **Conciliar DCTFWeb × Odoo** do PIS/COFINS retido (set–dez/2026): **R$ 13.495,26**. Explicar ICA 10/2026; decidir GPR 09/2026 (retificar **ou** PER/DCOMP) | contador | antes de 25/01/2027 | contador (P4) |
| 3 | Cobrar ainda em 2026 as notas de dezembro em aberto (GPR FAT/2026/00007; ICA FAT/2026/00018 e 00019), para não haver PIS/COFINS retido sem retenção | financeiro | até 23/12 a 31/12/2026 | FISC-08, P10 |
| 4 | **Cláusula de reajuste tributário** no aditivo (texto-guia abaixo) e blindagem da prestação direta | dono + jurídico | renegociação | economista, P1 |
| 5 | **Perguntar a cada cooperativa o regime de IBS/CBS** em 2027 (a opção do art. 271 fechou em 15/12/2026) e se tomará crédito (risco do art. 57, II: benefício a associado pode ser "uso pessoal") | dono | antes da renegociação | economista |
| 6 | Parecer escrito sobre o enquadramento 200029, arquivado | contador/advogado | antes de 01/2027 | P1 |
| 7 | Criar a conta "Outras receitas operacionais – arredondamentos" (código do dono) | dono | antes do primeiro recebimento com sobra | P9 |
| 8 | Conferir a cláusula de exigibilidade do contrato da clínica da ICA (P12) | dono | — | contador |
| 9 | Quantificar o PIS/COFINS efetivo atual de ICA/GPR (não cumulativo: 9,25% bruto menos créditos) para o argumento de neutralidade | contador | antes da renegociação | economista |

## 5. A renegociação "CBS/IBS por fora" (economista)

- **Argumento mais forte: neutralidade.** O preço atual já embute PIS/COFINS e não embute IBS/CBS. O reajuste justo é o **diferencial** entre a carga que sai (PIS/COFINS efetivo da Convsul) e a que entra (4,07%–4,12% do vServ), e não os 4,16% cheios. Sem esse cálculo, a cobrança integral é aumento líquido.
- Outros argumentos: transparência/legalidade (o destaque "por fora" é o regime da lei); crédito do tomador (com destaque, o tomador regular pode se creditar); concessão para fechar (carência de 90 dias ou teto nos primeiros 12 meses).
- **Texto-guia da cláusula** (para o jurídico adaptar):
  1. Preço sem IBS/CBS, que serão destacados na NFS-e e pagos pela contratante, na alíquota vigente no fato gerador, sobre a base legal (serviço − ISS enquanto a lei o excluir).
  2. Mudança de alíquota, base, redução ou regime por lei ou regulamento repassa automaticamente ao tributo destacado.
  3. Mudança de classificação por decisão da administração tributária: o diferencial é da contratante a partir da decisão, sem retroagir.
  4. O preço-base é líquido de ISS; a redução do ISS de 2029 a 2032 não reduz o preço.
  5. Antecipação de pagamento (art. 10, §4º): alíquota da data do pagamento, com acerto no fornecimento.
  6. Gatilho de equilíbrio: variação de carga > 1 p.p. fora da cláusula → revisão em 30 dias.
  7. A contratante declara o regime e não cabe à contratada responder por crédito vedado ao tomador (arts. 47, 57, 238).
- **No sistema:** a opção embutida/por fora é **por cliente** (`res.partner.gz_rt_cbs_por_fora`, por empresa). Até o aditivo ser assinado, fica desmarcado = embutida. Quando a cooperativa assinar, o dono marca só para ela.

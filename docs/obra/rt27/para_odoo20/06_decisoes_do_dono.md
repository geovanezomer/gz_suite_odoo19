# 06 · Todas as decisões do dono, em ordem cronológica

> Parte 6 do pacote de transferência da RT27. **Este arquivo vale sobre todos os outros.** Entre duas decisões, vale a mais recente. Formato: **pergunta · resposta · por quê · efeito no sistema**. As horas são as registradas nos documentos da obra (17/12/2026, horário de Brasília). Quando não há hora, a ordem é a dos documentos. Veja também: `04` (decisões do coordenador, que não são do dono) e `07` (decisões do implementador).

---

## Fase 0 · O prompt original (antes de 17/12, superado em quase tudo)

| # | Pergunta | Resposta original | Situação |
|---|---|---|---|
| 0.1 | Como trocar 2026 ↔ 2027? | Chave por empresa `gz_rt_fase` (seleção "2026"/"2027") nas Configurações do Faturamento, bloco Impostos | ❌ Trocada pelo **botão liga/desliga** (16:09) |
| 0.2 | Quem decide a regra de cada nota? | A **competência** (mês do serviço), não a emissão | ✅ Mantida até o fim |
| 0.3 | CBS embutida? | Campo por empresa `gz_rt_cbs_embutida` | ❌ Virou **por cliente** (16:3x/17:1x) |
| 0.4 | Contas | CBS .13, IBS UF .14, IBS Mun .15, a recuperar .98/.99 | ❌ Hoje: **.17 / .19 / .20** e a recuperar **.10 / .11** (padrão `l10n_br`, fase 11) |
| 0.5 | Tabela de alíquotas | Modelo novo `gz.rt.aliquota` com `fator_iss` | ❌ Reaproveita `gz.aliquota.ibscbs`; `fator_iss` adiado para 2029 |
| 0.6 | Lei 12.741 | Percentuais calculados por nota, CBS + IBS + ISS em 2027, texto configurável | ❌ Como hoje (16:3x) |
| 0.7 | Quando ligar | Simples em janeiro; ICA/GPR "no início de fevereiro" | ❌ As cinco em 04–05/01 |

## Fase 1 · Decisões já fechadas no prompt de implementação (Q1–Q4)

**Q1 · Competência já nesta entrega, com a chave em 2026?**
- **Resposta:** sim. `gz_competencia` = **último dia do mês do serviço**, já nesta entrega.
- **Por quê:** o payload mandava a data do dia (defeito F1). A nota de dezembro emitida em janeiro tem de sair com competência 12/2026.
- **Efeito:** guardada no campo core `taxable_supply_date` (decisão do coordenador), com normalização para o fim do mês. Consequência aceita: competência 12/2026 postada em janeiro recebe FAT/**2026**/….

**Q2 · Corrigir a FAT/2026/00003 (receita líquida do ISS)?**
- **Resposta:** não.
- **Por quê:** postada antes da segunda perna do ISS; o histórico não muda.
- **Efeito:** nenhum código. O padrão correto é o da FAT/00005 (receita bruta, ISS em dedução).

**Q3 · Conferir as notas passadas da ICA (ISS a 3% no Odoo, 2% no Emissor)?**
- **Resposta:** não; só corrigir daqui em diante.
- **Por quê:** o passivo 2.01.01.09.08 da ICA fica superestimado em ~1% da receita por mês; o contador acerta o saldo contra as guias.
- **Efeito:** criar um imposto novo "ISS 2%" (duas pernas) e arquivar o 325. Configuração pelo MCP com confirmação. **Atenção à sequência** (fase 9).

**Q4 · Alíquota da CBS em 2027?**
- **Resposta:** **10,40%**, confirmada pelo dono em 17/12/2026.
- **Por quê:** referência de 10,5% (Resolução do Senado) − 0,1 p.p. (LC 214, art. 347).
- **Efeito:** a vigência 2027 (`aliquota_ibscbs_2027`, id 2) é ativada com `cbs = 10.40` pelo MCP (ou pela tela nova) em 02/01/2027. Nenhuma alíquota no código.

## Fase 2 · 17/12/2026, aprovações da contabilidade e do dono (brief do conselho)

**(a) Fórmula e base**
- **Resposta:** CBS/IBS por fora; não compõem a própria base nem a do outro; 2027–2032, a base exclui o ISS; cada tributo a 2 casas; vServ ajustado em ±0,01 até a soma bater; o divisor muda todo ano.
- **Efeito:** função pura `calcular_embutido`. "Até bater" depois foi corrigido pela Q3 do plano (às vezes não bate).

**(b) Retenções**
- **Resposta:** CSLL 1% e IRRF 1,5% sobre o **vServ**, não sobre o total. PIS/COFINS retidos acabam em 2027 (LC 214, art. 509). Se a cooperativa reter sobre o total, a diferença (**R$ 28,86** no caso GPR) vai para os mesmos ativos a compensar, com aviso no chatter, sem erro.
- **Efeito:** as retenções nativas já calculam sobre o `price_unit` (= vServ). A diferença na conciliação é pendência do `gz_conciliacao`.

**(c) Contas** (depois corrigidas)
- **Resposta original:** CBS .13, IBS UF .14, IBS Mun .15, a recuperar .98/.99; CBS e IBS separados; IBS em duas contas; sem dedução de CBS. "As contas só serão criadas em janeiro, quando o dono autorizar."
- **Efeito:** IBS em duas contas e "sem dedução de CBS" ficam. Os códigos mudam nas fases 4 e 7.

**Aviso de emissão tardia**
- **Resposta original:** aviso (sem bloquear) depois do **5º dia útil** do mês seguinte à competência. Primeira CBS: competência 01/2027, vencimento 26/02/2027.
- **Situação:** ❌ substituído pelo **dia 15** em 20:01 (fase 10).

## Fase 3 · 17/12/2026 **16:09**, sistema híbrido (o botão)

- **Pergunta:** como conviver 2026 e 2027?
- **Resposta:** o sistema é **híbrido**. Funciona hoje como está. Ao **ligar o botão** "Reforma Tributária 2027" no bloco Impostos das Configurações, o motor da reforma entra em operação **para aquela empresa**. **As contas e os impostos de CBS/IBS são criados pelo ato de ligar** (idempotente: se já existem, reaproveita). Nada por migração ou dado de módulo. **Desligar não apaga nada**; só para de aplicar.
- **Por quê:** subir o código em dezembro sem efeito, e ligar empresa por empresa quando estiver pronta.
- **Efeito no sistema:**
  - `res.company.gz_rt_ativo` (boolean) e o gatilho em `res.company.write` na passagem falso → verdadeiro, chamando `_gz_rt_ligar()`. A tela (`execute()` grava na empresa ativa) e o MCP (`configuracao_definir`) passam por ali.
  - Pré-requisitos com `ValidationError`, e nada é gravado: vigência ativa na data de início, regime preenchido e, no regular, ISS ativo e classificação padrão.
  - Contas: acha pelo código, estende o mesmo registro a outra empresa, ou cria. A escolha manual vence.
  - Regular: 3 grupos e 3 impostos. Simples: só associa as contas.
  - Chatter na empresa.
  - Lugar na tela: Configurações → Faturamento → Impostos, depois de "País fiscal" (`//setting[@id='tax_fiscal_country_234']` no 19).

## Fase 4 · 17/12/2026 **16:1x**, contas

- **Pergunta:** os códigos .13/.14 aprovados colidem com IRPJ/CSLL a recolher (ids 516/517, ICA e GPR). O que usar?
- **Resposta:**
  - **CBS a recolher = 2.01.01.09.17** (id 520, já existe nas 5 empresas, sem uso);
  - **IBS estadual a recolher = 2.01.01.09.18** (id 521, já existe; **renomear** para "IBS estadual a recolher");
  - **IBS municipal a recolher = 2.01.01.09.19** (nova, criada pelo botão);
  - a recuperar: .98/.99 (novas). ❌ Superado na fase 7 por .09/.10.
  - O botão procura/cria; **a configuração guarda o id, nunca o código**.
- **Por quê:** criar .13/.14 falharia por código duplicado; configurar "pelo código" mandaria a CBS para o IRPJ.
- **Efeito:** `GZ_RT_CONTAS` em `reforma_empresa.py`; `GZ_RT_RENOMEAR` só renomeia a .18 se ela ainda tiver o nome antigo ("IBS a pagar – corrente").
- ❌ **Superado na fase 11** (21h15): contas do padrão `l10n_br`; a .18 não é renomeada nem usada; `GZ_RT_RENOMEAR` saiu.

## Fase 5 · 17/12/2026, respostas às 9 perguntas do plano (§7 → §10)

**Q1 · Calendário de janeiro.** A GPR e o odonto da ICA faturam nos dias 1 a 4 do próprio mês; a competência 01/2027 só pode ser homologada a partir de 04/01 (E0015).
- **Resposta:** **segurar** essas duas notas até 05–06/01; homologar em 04/01; ligar o botão nas 5 empresas em 04–05/01.
- **Por quê:** 1 a 3 dias de atraso no caixa contra o risco de nota com CBS sem passivo (~R$ 4,8 mil por mês).
- **Efeito:** cronograma (fase 10, item 7).

**Q2 · Bloquear competência 2027 com o botão desligado?**
- **Resposta:** **bloquear** em ICA/GPR ("Ligue a Reforma Tributária 2027").
- **Por quê:** a Sefin cobraria CBS sobre o preço cheio e o Odoo não lançaria passivo: erro fiscal invisível.
- **Efeito:** `_gz_rt_bloqueio_desligado()`, pendência `rt.desligado`. É a **única** mudança visível com o botão desligado além das correções de 2026.

**Q3 · Centavo que não fecha (~3,9%).**
- **Resposta:** a nota fica **R$ 0,01 abaixo** do contrato, com aviso no chatter; a sobra vai para a conciliação. **Nunca acima.**
- **Efeito:** `calcular_embutido` devolve `residuo`; chatter no `_post`. Depois ampliado para "até 0,02" (fase 9).

**Q4 · Retirar PIS/COFINS retidos com o botão desligado?**
- **Resposta:** sim, pela **data de emissão ≥ 01/01/2027**, independente do botão.
- **Por quê:** é obrigação legal, não motor; senão a nota de dezembro da clínica da ICA emitida em janeiro declararia 4,65% que a cooperativa não vai reter.
- **Efeito:** `_gz_sem_retencao_pis_cofins()` (parâmetro `gz_fiscal.retencao_pis_cofins_ate`, padrão 2026-12-31), `_get_computed_taxes` e uma rede no `_post`.

**Q5 · Competência padrão.**
- **Resposta:** **mês da data da fatura**. A clínica da ICA digita o mês. O `fatura_criar` do MCP recebe a competência.
- **Por quê:** acerta a GPR, o odonto e o Simples; o "mês anterior" do UX erraria a nota principal da GPR.

**Q6 · Data do estorno de nota de 2027.**
- **Resposta:** esperar o contador; até lá, data do cancelamento, com valores espelhando a origem.
- **Situação:** ❌ substituída pelo veredito 5 do conselho fiscal (fase 7).

**Q7 · Arredondamento global das empresas regulares.**
- **Resposta:** **manter `round_globally`**; o módulo corrige o centavo.
- **Por quê:** mudar para "por linha" mexe em todas as compras importadas de XML, efeito não medido.

**Q8 · Quem liga o botão.**
- **Resposta:** **só administrador** (o dono); pelo MCP, só com a confirmação do dono.
- **Efeito:** `groups="base.group_system"` em `gz_rt_ativo` e `gz_rt_data_inicio`; contas com `account.group_account_manager`; `update_record`/`gravar_lote` recusam os campos protegidos.

**Q9 · Texto da Lei 12.741 e descrição.**
- **Resposta:** sem resposta naquela hora; resolvida na sabatina (fase 6).

**Execução:** começar já pelo grupo A (E1–E7), depois o grupo B no Docker.

## Fase 6 · 17/12/2026 **16:3x**, sabatina com o dono

**Lei 12.741**
- **Resposta:** os percentuais (pTotTrib) ficam **como hoje**, só sem regex (F3). Em 2027 **não** viram CBS/IBS/ISS.
- **Por quê:** a Lei 12.741 é estimativa ao consumidor final; o destaque de CBS/IBS é da Receita, nas tags próprias do XML.
- **Efeito:** `_gz_percentuais_12741()` igual ao de hoje (GPR 6,15% em 2026); saem `gz_rt_texto_lei_12741` e o texto "CBS e IBS destacados" (o T22 caiu). **Lei 12.741 ≠ destaque de CBS/IBS.**

**GPR**
- **Resposta:** a nota do início do mês é do **próprio mês** (contrato pré-pago).
- **Efeito:** confirma o calendário e a competência padrão.

**Homologação E0**
- **Resposta:** roda no **Docker local do dono**, com roteiro passo a passo; o dono devolve os XMLs.

**Contratos: embutida × por fora**
- **Resposta:** o dono vai **renegociar a CBS/IBS por fora** com as cooperativas. Até cada aditivo ser assinado, a nota sai **embutida**. A opção sai da empresa e vai para o **cliente/contrato**: campo no parceiro, por empresa, padrão "embutida". Quando a cooperativa assinar, vira "por fora" só para ela. A nota nunca cobra acima do contrato vigente.
- **Efeito:** `res.partner.gz_rt_cbs_por_fora`, `company_dependent`, **desmarcado = embutida** (fase 9).

**CST de PIS/COFINS com só CSLL retida**
- **Resposta:** padrão "08", confirmado na E0 testando "00" e "08".
- **Situação:** ❌ substituído por **"00"** no conselho fiscal (fase 7).

## Fase 7 · 17/12/2026, conselho fiscal (§12 do plano)

| Tema | Decisão | Efeito |
|---|---|---|
| Contas a recuperar | **1.01.02.03.09 "CBS a Recuperar" (id 60) e .10 "IBS a Recuperar" (id 61)**, que já existem. Não criar .98/.99. **Confirmado pelo dono**. ❌ Superado na fase 11: os rótulos pt do padrão estavam trocados; CBS = **.10**, IBS = **.11** | `GZ_RT_CONTAS` aponta para .10/.11 |
| CST PIS/COFINS ≥ 2027 | **"00"**, em parâmetro; E0 testa "00" e "08" | `gz_fiscal.cst_pis_cofins_sem_retencao` = "00" |
| Data da retenção | Acaba por **pagamento** ≥ 01/01/2027; no Odoo, o proxy é a emissão ≥ 01/01/2027; nota de 2026 paga em 2027 → reversão na conciliação | pendência `gz_conciliacao` |
| Dispensa de R$ 10 | CSLL sobre o valor retido, parâmetro desligado; IRRF sem dispensa | `gz_fiscal.dispensa_csll_ate_10` |
| Estorno 2027 | Data da competência se a apuração estiver aberta (até o vencimento: último dia útil do mês seguinte); senão hoje da unidade; valores espelham a origem | `_gz_rt_data_estorno` |
| Sobra de R$ 0,01 | "Outras receitas operacionais – arredondamentos" (nova, configurável) | campo `gz_rt_conta_arredondamento_id` |
| Fora do módulo | Emitir a nota de dezembro da clínica da ICA até 31/12/2026; conciliar DCTFWeb × Odoo do PIS/COFINS retido antes de 25/01/2027; blindar no aditivo a prestação direta; perguntar a cada cooperativa o regime de IBS/CBS | arquivo 05 §4 |

## Fase 8 · 17/12/2026 **17:1x**, ajustes para o grupo B (§13)

| Tema | Decisão |
|---|---|
| Embutida por cliente | `gz_rt_cbs_embutida` **não** é de `res.company`. Campo no `res.partner`, `company_dependent` (o mesmo cliente é de ICA e GPR), padrão embutida; lido via `partner_id.commercial_partner_id`. No Simples, ignorado. No cadastro do cliente (aba de faturamento), só em empresa regular, com a ajuda "Enquanto o aditivo de CBS/IBS por fora não for assinado com este cliente, deixe marcado" (no 19 o campo ficou invertido: "por fora", deixe **desmarcado**) |
| Contas | ❌ (superado na fase 11) A recolher .17/.18 (renomear)/.19 nova; a recuperar .09/.10 existentes. A conta de arredondamento é campo configurável na empresa; o botão **não** a cria (só sugere na pendência); o código é do dono |
| Sobra do embutido | **Até R$ 0,02** (achado do grupo A), sempre abaixo, nunca acima, com aviso no chatter |
| Validação 6 | A vigência ativa na competência entra em `_gz_pendencias_emissao` (o grupo A tirou do bloco IBS/CBS) |
| Estorno 2027 | Valores espelham a origem; data = competência da origem se a apuração estiver aberta (hoje ≤ último dia útil do mês seguinte e período não bloqueado), senão hoje da unidade |
| Botão | `gz_rt_ativo` só `base.group_system`; `_gz_rt_ligar` idempotente; Simples só associa contas; ICA/GPR criam 3 grupos + 3 impostos (sequência depois do ISS, `is_base_affected=False`, uma perna para a conta a recolher) |
| Lei 12.741 | Nada de CBS/IBS |

## Fase 9 · Decisões de configuração que vieram dos relatórios (17/12, fim da tarde)

| Tema | Decisão | Origem |
|---|---|---|
| Campo do cliente invertido | `gz_rt_cbs_por_fora` (desmarcado = embutida) em vez de `gz_rt_cbs_embutida` com `default=True`. No 19, um `company_dependent` sem valor gravado lê o padrão do `ir.default`, não o `default=`; o `default=True` deixaria todos os clientes como "por fora" | implementador, grupo B (aceito no pacote) |
| ISS 2% da ICA | O imposto novo precisa de **sequência MENOR que a das retenções** (ex.: 0); senão a receita sai líquida do ISS. O sistema recusa esse caso na regra de 2027 | achado do grupo B; vai no roteiro de implantação |

## Fase 10 · Decisões finais da conversa (17/12/2026, até ~20h)

1. **Sistema híbrido, confirmado.** O motor só entra em operação ao ligar o botão **"Reforma Tributária (IBS/CBS)"** em Configurações → Faturamento → Impostos, **depois de "País fiscal"**. Ligar cria contas e impostos e é idempotente; desligar não apaga; só administrador. (Fase 11: ligar passa a ter **prévia**; a caixa vira indicador.)
2. **Contas (❌ superadas na fase 11, ver lá as finais):**

   | Conta | Código |
   |---|---|
   | CBS a recolher | **2.01.01.09.17** |
   | IBS estadual a recolher | **2.01.01.09.18** (renomeada) |
   | IBS municipal a recolher | **2.01.01.09.19** (nova) |
   | CBS a recuperar | **1.01.02.03.09** (existente) |
   | IBS a recuperar | **1.01.02.03.10** (existente) |

   Os códigos .13/.14 originalmente aprovados colidiam com IRPJ/CSLL a recolher.
3. **Embutida × por fora é por CLIENTE** (`gz_rt_cbs_por_fora`, `company_dependent`; desmarcado = embutida até o aditivo ser assinado). O dono vai renegociar por fora.
4. **Lei 12.741 ≠ destaque de CBS/IBS.** Percentuais como hoje, sem regex; o destaque fica com a Receita nas tags do XML.
5. **A GPR fatura no início do próprio mês** (pré-pago).
6. **Aviso de emissão tardia** (commit `a697648`, 20:01):
   - só na regra 2027 em empresa regular (`_gz_rt_cbs_na_fatura`); 2026 e Simples não têm aviso;
   - limite: **dia 15 do mês seguinte** à competência (apuração assistida), pelo "hoje" da unidade;
   - texto: "Esta nota da competência MM/AAAA não entrou na apuração assistida de 15/MM/AAAA. Inclua o ajuste na apuração antes de pagar a CBS (vence em DD/MM/AAAA). Nada foi bloqueado.";
   - o vencimento vem do método dono `_gz_rt_vencimento_cbs()` (último dia útil do mês seguinte), **o mesmo** usado pela data do estorno;
   - aparece em faixa amarela antes de emitir e no chatter ao emitir.
7. **Calendário de janeiro/2027:**

   | Data | O quê | Quem |
   |---|---|---|
   | 02/01 | Ativar a vigência 2027 (CBS 10,40) | dono, MCP com confirmação |
   | 04/01 | Homologação Focus de competência 01/2027 (GPR, ICA, FOR) | dono (Docker local) |
   | 04–05/01 | Ligar o botão nas cinco empresas, cada uma com a empresa ativa na tela | dono |
   | 05–06/01 | Emitir GPR e odonto da ICA de competência 01/2027 e conferir o rodapé "conferida com o XML" | financeiro |
   | meados de jan. | Clínica da ICA de competência 12/2026: regra 2026, sem PIS/COFINS (se não emitida até 31/12) | financeiro |

   **ICA e GPR bloqueiam competência 2027 com o botão desligado.**
8. **PIS/COFINS retidos** saem por **data de emissão ≥ 01/01/2027** (a lei fala em pagamento); **CST "00" em parâmetro** (a homologação testa "00" e "08").
9. **Teste conjunto com a conciliação 1.2.1:** **2.124 testes, sem falha nova.** (Rodado com o rt27b, `6e16cbf`. O `a697648` foi testado à parte no módulo focus: 282 testes, só as falhas da linha de base. Ver arquivo 07 §10.)
10. **Pacote final `rt27c`:** `gz_emissao_notas_focus` **19.0.18.24.0**, `gz_mcp` **19.0.54.5.0**, `gz_financeiro_br` **19.0.43.1.2**; commit **`a697648`** no ramo **`rt27_emissao`** do GitHub `geovanezomer/gz_suite_odoo19`. Só Docker local até o dono liberar o VPS.

## Fase 11 · 17/12/2026 **~21h15**, melhorias vindas do conselho do Odoo 20 (PLANO v2)

Escopo: **fase 1 agora** (pacote rt27d, itens 1–6), fase 2 em janeiro (responsável fiscal e avisos como atividade; lista ✔/✖ do que falta; indicador na aba Fiscal e coluna "Reforma ligada" na lista de empresas), fase 3 antes de 2028 (impostos por vigência, escolhidos pela competência, inclusive o fator do ISS de 2029–2032).

1. **Contas finais, alinhadas ao padrão `l10n_br` 19.0** (`account.account-br.csv` / `account.tax-br.csv`). Substitui as decisões anteriores de contas.

   | Uso | Conta | Situação na produção (17/12) |
   |---|---|---|
   | CBS a recolher | **2.01.01.09.17** | existe (id 520), sem uso |
   | IBS UF a recolher | **2.01.01.09.19** | criada pelo botão, "IBS UF a pagar – corrente" |
   | IBS Mun a recolher | **2.01.01.09.20** | criada pelo botão, "IBS Mun. a pagar – corrente" |
   | (IBS total) | 2.01.01.09.18 | existe (id 521); **não renomear**, sem uso |
   | CBS a recuperar | **1.01.02.03.10** | existe (id 61); rótulo pt corrigido para "CBS a Recuperar" |
   | IBS a recuperar | **1.01.02.03.11** | criada pelo botão, "IBS a Recuperar" |
   | (IS específico a recuperar) | 1.01.02.03.09 | existe (id 60); rótulo pt corrigido para "IS Específico a Recuperar" |

   - Os rótulos pt de .09/.10 vêm **trocados** no padrão do Odoo 19 ("CBS a Recuperar" na .09, "IBS a Recuperar" na .10). A correção é escrita em produção: **só pela ação de ligar, com a prévia mostrando**, nunca por migração, e só se o rótulo ainda for o errado do padrão.
   - Conta criada: código, nome, `account_type` e `reconcile` do padrão (reconcile vazio = falso). A configuração guarda o **id**; conta escolhida à mão não é sobrescrita.
2. **Ligar com prévia.** Ação "Ligar a reforma nesta empresa" (só `base.group_system`) abre uma janela com o que será **reaproveitado**, **estendido**, **criado** ou **corrigido** (contas, rótulos, grupos, impostos com as alíquotas da vigência), sem efeito colateral; só cria ao confirmar. "Desligar" com confirmação simples. A caixa `gz_rt_ativo` vira **indicador somente leitura**; o lugar continua Configurações → Faturamento → Impostos. Pelo MCP, a mesma prévia em duas fases.
3. **Vigência:** a 2027 termina em **2027-12-31** (só se ainda estiver 2028-12-31); a **2028 nasce desativada** (mesmas alíquotas de referência, CBS a confirmar). Nota de competência 2028 sem vigência ativa **para** em vez de sair com a de 2027.
4. **Retenção pela data em que a nota é emitida**, não pela data da fatura: fatura de 30/12/2026 emitida em 02/01/2027 é bloqueada até voltar a rascunho e ser confirmada de novo (aí PIS/COFINS saem).
5. **Conferência com o XML na tela:** faixa de divergência no topo da fatura e selo "CBS/IBS conferidos".
6. **Cooperativas:** **embutido em 2027–28 + cláusula de neutralidade para 2029+** (substitui "renegociar por fora já"). O campo por cliente continua (padrão embutido).
7. **Não fazer agora:** Lei 12.741 configurável para PF (ideia); base das retenções configurável (**não fazer**: uma regra só, vServ).
8. **Fora do sistema (dono):** atualizar a nota técnica em PDF com as contas finais e validar com a contabilidade.
9. **Pacote `rt27d`:** `gz_emissao_notas_focus` **19.0.18.25.0** (migração post só da vigência), `gz_mcp` **19.0.54.6.0**; ramo `rt27_emissao`. Detalhes no arquivo 07 §14.

## Decisões ainda em aberto (não tome por conta própria no 20)

| Tema | Quem decide | Como fica até lá |
|---|---|---|
| CST "00" × "08" | homologação E0 | "00" em parâmetro |
| `vTotNF` de 2027 soma IBS/CBS? | homologação T80 | só informativo na conferência |
| Arredondamento da Sefin (meio para cima × meio para o par) | homologação T80 (total ,xx5) | meio para cima |
| E0015 oficial | homologação E0 | `min()` no payload |
| Código da conta de arredondamentos | dono | campo vazio + aviso |
| Data do estorno com feriado municipal da matriz | contador | calendário civil nacional |
| Modelo de descrição dos perfis 2, 12 e 13 (redação) | contabilidade | configuração, não código |

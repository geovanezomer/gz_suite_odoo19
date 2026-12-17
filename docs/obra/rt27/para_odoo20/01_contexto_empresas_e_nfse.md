# 01 · Contexto: as empresas, a NFS-e Nacional/Focus e o que o XML real mostrou

> Parte 1 do pacote de transferência da RT27 (Odoo 19 → Odoo 20). Os ids de banco citados são da **produção do 19** (consultados pelo MCP em 17/12/2026). No 20, reconfira tudo pelo MCP antes de usar. Veja também: `02` (nota técnica), `03` (cálculos) e `06` (decisões).

---

## 1. O negócio

A Convsul é um convênio de **consultas médicas** (sem pronto atendimento), com odontologia só em algumas unidades. A receita principal de ICA e GPR é um **contrato fixo mensal com cooperativas de eletrificação**: a CERGAPA paga a GPR e a Cooperaliança paga a ICA. A cooperativa paga pelo acesso dos associados às consultas. Sai **uma NFS-e mensal** por cooperativa, pelo emissor nacional, via Focus NFe.

Quando cada empresa fatura (isso definiu o calendário e a regra da competência):

| Faturamento | Quando emite | Competência |
|---|---|---|
| GPR (CERGAPA) | dias 1 a 4 do **próprio** mês (pré-pago) | o mês corrente |
| ICA odontologia | dias 1 a 4 do próprio mês | o mês corrente |
| ICA clínica | meados do **mês seguinte** | o mês anterior (digitada) |
| FOR / MFU / IMB (Simples) | durante o mês, inclusive no meio | o mês corrente |

Prova no banco do 19: FAT/2026/00003 (02/10), 00005 (04/11), 00007 (01/12) e ICA 00018 (01/12) saíram no começo do mês. ICA 00012 (20/10) e 00017 (16/11) têm "competência 10/2026" no texto. A MFU emitiu em 16/12, 11/12 e entre 24 e 26/11.

## 2. As cinco empresas

| id (19) | Sigla | Regime (`l10n_br_tax_regime`) | IBS/CBS em 2027 | ISS real | Retenção sofrida 2026 | Retenção sofrida 2027 |
|---|---|---|---|---|---|---|
| 1 | FOR (matriz) | `simples` | no DAS (só informa CST/cClassTrib) | no DAS | nenhuma | nenhuma |
| 7 | MFU (filial) | `simples` | idem | no DAS | nenhuma | nenhuma |
| 8 | IMB (filial) | `simples` | idem | no DAS | nenhuma | nenhuma |
| 3 | ICA (Içara) | `real` | **regular**: CBS/IBS cobrados, lançados e apurados | **2%** | PIS 0,65% + COFINS 3% + CSLL 1% + IRRF 1,5% | CSLL 1% + IRRF 1,5% |
| 9 | GPR (Grão Pará) | `real` | **regular** | **3%** | idem ICA | CSLL 1% + IRRF 1,5% |

- FOR, MFU e IMB têm a mesma raiz de CNPJ. Não optaram pelo regime regular de IBS/CBS no 1º semestre de 2027. Podem optar em março/2027 para o 2º semestre: por isso existe `gz_rt_simples_regular`, hoje **bloqueado** na emissão (arquivo 07 §5.1).
- **ISS da ICA:** o Emissor Nacional aplica 2% em Içara, mas o imposto do Odoo (id 325 no 19) está em 3%. Decisão Q3: as notas passadas não são corrigidas. A correção (imposto novo "ISS 2%") é configuração, com uma armadilha de **sequência** (arquivo 07 §13).
- As cinco empresas estão em `tax_calculation_rounding_method = round_globally` (conferido no 19). Por isso ~1% das notas sai com 1 centavo de diferença da Sefin, e o módulo corrige (arquivo 03 §5).

## 3. Cadastros fiscais que a obra usou (19)

### 3.1 Perfil fiscal de serviço (`l10n_br.fiscal.service.profile`)
Campos existentes no 19: `name`, `service_code` (cTribNac), `city_tax_code`, `cnae`, `company_id`, `description_template`, `gz_classificacao_tributaria_id` (cClassTrib), `gz_codigo_nbs`, `gz_cst_pis_cofins`, `gz_indicador_operacao` (cIndOp), `gz_tipo_operacao` (tpOper), `iss_retained_default`, `natureza_operacao`.

| id (19) | Perfil | cTribNac | NBS | cIndOp | cClassTrib |
|---|---|---|---|---|---|
| 2 | CLÍNICO MÉDICO 04.03 · NR · FOR/MFU/IMB | 040301 | 123012100 | 030101 | 200029 |
| 13 | CLÍNICO MÉDICO 04.03 · RT · ICA/GPR | 040301 | 123012100 | 030101 | 200029 |
| 12 | ODONTOLOGIA 04.12 · RT · ICA | 041201 | 123012300 | 030101 | 200029 |

Os perfis 17.12 ("administração de convênio", id 5) e 04.22 estão **arquivados**. A obra bloqueia perfil arquivado na emissão. Os três perfis ativos estavam **sem** `description_template` em 17/12.

### 3.2 Impostos de venda (`account.tax`) e o campo `gz_nfse_tributo`
O módulo identifica cada tributo da nota pelo campo técnico `gz_nfse_tributo`, nunca pelo nome nem pelo grupo (os grupos foram reorganizados em 28/11/2026). Valores no 19 depois da obra: `iss`, `pis`, `cofins`, `pis_ret`, `cofins_ret`, `csll_ret`, `irrf_ret`, `cp_ret`, **`cbs`, `ibs_uf`, `ibs_mun`** (novos) e `nenhum`.

| Empresa | Impostos (ids do 19) | Observação |
|---|---|---|
| FOR/MFU/IMB | 335 / 339 / 342 "Simples Nacional — Sem destaque", 0% | padrão de venda |
| ICA | 325 ISS 3% (incluído) + 353 PIS ret 0,65% + 354 COFINS ret 3% + 355 CSLL ret 1% + 356 IRRF ret 1,5% | o ISS real é 2% |
| GPR | 330 ISS 3% (incluído) + 349 PIS ret + 350 COFINS ret + 351 CSLL ret + 352 IRRF ret | — |

**O ISS de duas pernas** (330 e 325): percentual, `price_include_override='tax_included'`, `include_base_amount=True`, repartição **+100%** em 2.01.01.09.08 (ISS a recolher) e **−100%** em 3.01.01.01.02.06 "(−) ISS". Efeito: a soma das pernas dá zero, o Odoo cobra 3% × preço sem divisor, a **receita sai bruta** e o ISS vai para uma dedução própria. É esse desenho que sustenta toda a fórmula (arquivo 03 §6).

- FAT/2026/00005 (GPR, NFS-e 14): receita bruta de 29.494,19, impostos de −1.813,89, total de 27.680,30. É o padrão certo.
- FAT/2026/00003 (GPR, NFS-e 13): postada antes da segunda perna, ficou com receita líquida (28.635,14, ISS 859,05 "por dentro"). Decisão Q2: **não corrigir**.

As retenções são impostos **negativos**, fora do preço, e a fatura fica com o total líquido. No 19, as retenções têm `is_base_affected=True` e calculam sobre o `price_unit` (= vServ). Era exatamente o que a decisão (b) do dono pedia.

### 3.3 Alíquotas e redução
- `gz.aliquota.ibscbs` (vigência por período): `data_inicio`, `data_fim`, `ibs_uf`, `ibs_mun`, `cbs`, `company_id`, `active`, mais `gz_vigente(data, company)`. Dados `noupdate="1"`:
  - 2026 (xmlid `aliquota_ibscbs_2026`): CBS 0,9 · IBS UF 0,1 · IBS Mun 0,0;
  - 2027–2028 (xmlid `aliquota_ibscbs_2027`, id 2 na produção): IBS UF 0,05 · IBS Mun 0,05 · CBS **0,0 e inativa**. O dono ativa com CBS 10,40 em 02/01/2027.
- `gz.classificacao.tributaria`: `codigo`, `reducao` (200029 = 60,00, id 40 no 19), `_gz_cst()` (os 3 primeiros dígitos: 200), `gz_aliquotas(data, company)` → `(ibs_uf, ibs_mun, cbs)` em pontos percentuais **já reduzidos** (4 casas), ou `None` sem vigência; `gz_calcular(base, data, company)`.
- Não existia tela da vigência. A obra criou lista, formulário e o menu "Alíquotas de IBS/CBS" (UX-4).

### 3.4 Plano de contas (19, produção)

| Código | id (19) | Nome em 17/12 | Uso na obra |
|---|---|---|---|
| 2.01.01.09.08 | — | ISS a recolher | perna +100% do ISS |
| 3.01.01.01.02.06 | — | (−) ISS | perna −100% do ISS |
| 2.01.01.09.13 | 516 | **IRPJ a Recolher** (ICA/GPR) | colidia com a "CBS" da nota técnica |
| 2.01.01.09.14 | 517 | **CSLL a Recolher** (ICA/GPR) | colidia com o "IBS UF" da nota técnica |
| 2.01.01.09.17 | 520 | "CBS a pagar – corrente" (5 empresas, sem uso, `reconcile=True`) | **CBS a recolher** |
| 2.01.01.09.18 | 521 | "IBS a pagar – corrente" (5 empresas, sem uso) | **IBS estadual a recolher** (o botão renomeia) |
| 2.01.01.09.19 | — | não existia | **IBS municipal a recolher** (o botão cria) |
| 1.01.02.03.09 | 60 | "CBS a Recuperar" (5 empresas, sem uso) | CBS a recuperar (uso futuro) |
| 1.01.02.03.10 | 61 | "IBS a Recuperar" (5 empresas, sem uso) | IBS a recuperar (uso futuro) |
| 1.01.02.03.94/.95 | — | IRRF/CSLL retidos a compensar | ativos de retenção (continuam) |
| 1.01.02.03.96/.97 | — | PIS/COFINS retidos a compensar | acabam em 2027; saldo de R$ 13.495,26 (arquivo 05) |
| 999001 | — | "Ganho de diferença de caixa" | **não** usar para a sobra do embutido |

As contas 520 e 521 são **um registro só, compartilhado pelas 5 empresas** (`company_ids` [1,3,7,8,9]). No 19, o código da conta é por empresa raiz (`code_mapping_ids`). Por isso o botão **guarda o id, nunca o código**.

## 4. Como funciona a NFS-e Nacional pela Focus

- **Emitir:** `POST /v2/nfsen?ref=<referência>` com HTTP Basic (token como usuário, senha vazia). A resposta é 202 assíncrona. **Consultar:** `GET /v2/nfsen/{referencia}`, com status `autorizado | negado | cancelado | erro_autorizacao` e os campos `caminho_xml_nota_fiscal` (caminho relativo ao host da API), `url_danfse` (URL assinada do S3, **sem** credencial) e `url` (consulta pública no portal nacional).
- **Webhook:** `/v2/hooks`, evento `nfsen`. A Focus retenta por até 48 h e aceita `authorization` + `authorization_header`. No módulo, o token vai na URL (pendência SEG-10/FOCUS-10).
- **Ambientes:** `homologacao.focusnfe.com.br` e `api.focusnfe.com.br`, com token próprio por ambiente. Em 17/12/2026, a homologação da Focus estava no leiaute "NT-009 pacote 1" (DPS 1.02) e a produção na DPS 1.01. Um teste verde na homologação não garante a produção.
- **Quem calcula IBS/CBS é a Sefin Nacional**, pela calculadora integrada (NT SE/CGNFS-e 009 v1.02, §2.16). A Focus **não tem** campo de base, alíquota nem valor de IBS/CBS na NFS-e. Os únicos campos de IBS/CBS da NFS-e Nacional na Focus são:
  - `ibs_cbs_situacao_tributaria` (CST);
  - `ibs_cbs_classificacao_tributaria` (cClassTrib);
  - `ibs_cbs_credito_codigo_classificacao` (cCredPres);
  - `ibs_cbs_situacao_tributaria_regular` / `_classificacao_tributaria_regular`;
  - `*_percentual_diferimento`.

  Os nomes `cbs_valor`, `ibs_uf_valor` e `ibs_cbs_base_calculo`, que o módulo mandava, vêm dos exemplos de **NF-e/CT-e** da Focus. Na NFS-e eram **descartados**. A obra tirou do payload os 8 campos de valor (FOCUS-2).
- **Fórmula oficial da base** (NT 009 §2.3):
  - até 2026: `vBC = vServ − descIncond − ajustes − vISSQN − vPIS − vCOFINS`;
  - 2027 a 2032: `vBC = vServ − descIncond − ajustes − vISSQN`.
- **Retenções (NT 007 v1.0):** `tpRetPisCofins` fica **dentro** do grupo `tribFed/piscofins`, cujo `CST` é obrigatório (1-1) quando o grupo existe. `vRetCSLL` é a **soma** de PIS + COFINS + CSLL retidos (o nome engana). `vRetIRRF` vai fora do grupo. Domínio de `tpRetPisCofins`:

  | Código | Significado |
  |---|---|
  | 0 | nada retido |
  | 3 | PIS, COFINS e CSLL retidos |
  | 4 | PIS e COFINS retidos |
  | 5 | só PIS retido |
  | 6 | só COFINS retida |
  | 7 | COFINS e CSLL retidas |
  | **8** | **PIS/COFINS não retidos, CSLL retida** (o caso de 2027) |
  | 9 | PIS e CSLL retidos |

  No 19 isso é a tabela `_GZ_TIPO_RETENCAO` (`account_move.py:1687`), chave `(pis, cofins, csll)`.
- **Regra E0015** (vista em fonte de terceiro, citando o Anexo I v1.01 e o Anexo VI v1.04.02): "a data de competência informada na DPS deve ser anterior ou igual à data de emissão (dhEmi)". **Mês anterior: aceito. Data futura: rejeitada.** A confirmação oficial está pendente (E0 na homologação). Há também limites inferiores (E0016/E1270: não antes da ativação do convênio do município; E0018/E0020: não antes da inscrição do CNPJ).
- **Campos de texto:** `descricao_servico` → xDescServ, até **1.000** caracteres, obrigatório. `informacoes_complementares` → xInfComp, até 2.000. Lei 12.741: `percentual_total_tributos_federais/estaduais/municipais` (pTotTrib*, Decimal 2.2). Também existe `percentual_total_tributos_simples_nacional`.
- **Campos que não existem na Focus** em 17/12: `regApIBSCBSSN` (regime de apuração do IBS/CBS no Simples, criado na NT 009, DPS 1.02). Por isso o Simples híbrido fica bloqueado. Na DPS 1.02, `indDest` sai do grupo IBSCBS e vai para `infDPS` (pendência FOCUS-12).
- **Homologação de competência 2027:** por causa da E0015, uma DPS de competência 01/2027 **só pode ser testada a partir de janeiro** (a primeira segunda-feira útil foi 04/01/2027).

## 5. O que o XML real da NFS-e 14 mostrou (GPR, 04/11/2026)

Arquivo `nfse14.xml` (anexo 23147 da FAT/2026/00005), lido com `python3 -I`. Namespace padrão `http://www.sped.fazenda.gov.br/nfse`, raiz `NFSe/infNFSe`. Só as tags relevantes; o arquivo traz assinatura e dados cadastrais que **não** devem ser copiados.

### 5.1 Tags e valores

| Dado | Caminho (sob `infNFSe`) | Valor |
|---|---|---|
| Base do **ISS** | `valores/vBC` | 29494.19 ← **armadilha** |
| Alíquota ISS aplicada pela Sefin | `valores/pAliqAplic` | 3.00 |
| ISS | `valores/vISSQN` | 884.83 |
| Retenções totais | `valores/vTotalRet` | 1813.89 |
| Líquido | `valores/vLiq` | 27680.30 |
| **Base IBS/CBS** | `IBSCBS/valores/vBC` | **28609.36** |
| Alíquota/redução/efetiva UF | `IBSCBS/valores/uf/pIBSUF`, `pRedAliqUF`, `pAliqEfetUF` | 0.10 / 60.00 / 0.04 |
| idem Mun | `IBSCBS/valores/mun/pIBSMun`, `pRedAliqMun`, `pAliqEfetMun` | 0.00 / 60.00 / 0.00 |
| idem CBS | `IBSCBS/valores/fed/pCBS`, `pRedAliqCBS`, `pAliqEfetCBS` | 0.90 / 60.00 / 0.36 |
| Total da NF | `IBSCBS/totCIBS/vTotNF` | 27680.30 |
| IBS total | `IBSCBS/totCIBS/gIBS/vIBSTot` | 11.44 |
| IBS UF | `IBSCBS/totCIBS/gIBS/gIBSUFTot/vIBSUF` | 11.44 |
| IBS Mun | `IBSCBS/totCIBS/gIBS/gIBSMunTot/vIBSMun` | 0.00 |
| CBS | `IBSCBS/totCIBS/gCBS/vCBS` | 102.99 |
| Competência | `DPS/infDPS/dCompet` | **2026-11-04** (o dia da emissão) |
| Valor do serviço | `DPS/infDPS/valores/vServPrest/vServ` | 29494.19 |
| PIS/COFINS na DPS | `DPS/infDPS/valores/trib/tribFed/piscofins/CST` e `tpRetPisCofins` | "01" e "3" |
| Retenções na DPS | `.../tribFed/vRetCSLL` e `vRetIRRF` | 1371.48 (PIS+COFINS+CSLL) e 442.41 |
| Lei 12.741 | `.../totTrib/pTotTrib/pTotTribFed/Est/Mun` | 6.15 / 0 / 0 |
| IBS/CBS na DPS | `DPS/infDPS/IBSCBS/...` | só `finNFSe` 0, `indFinal` 0, `cIndOp` 030101, `indDest` 0, `CST` 200, `cClassTrib` 200029 |
| Descrição | `DPS/infDPS/serv/cServ/xDescServ` | `[RECN] Serviço Convênio Consultas Médicas - RT - R$ 29494.19` + `\n - R$ 0.00` |

### 5.2 O que isso provou

1. **A base do IBS/CBS calculada pela Sefin é `vServ − ISS`:** 29.494,19 − 884,83 = 28.609,36. Ela não subtraiu PIS/COFINS, porque a DPS não declarou PIS/COFINS **próprios** (só retidos). O Odoo chega ao mesmo número porque a GPR não tem linha de PIS/COFINS próprio. As contas coincidiram por acaso de cadastro, não porque a base tenha sido transmitida.
2. **A DPS não leva valores de IBS/CBS.** A Sefin recalcula tudo a partir da classificação. A conferência com o XML autorizado é o controle fiscal de verdade.
3. **Arredondamento da Sefin:** 28.609,36 × 0,36% = 102,993 → 102,99; × 0,04% = 11,4437 → 11,44. Arredonda por tributo, a 2 casas. Esses dois exemplos **não** distinguem "meio para cima" de "meio para o par". A regra exata fica para a homologação (T80, um total que force ,xx5).
4. **Há dois `vBC`.** `infNFSe/valores/vBC` é a base do ISS. `infNFSe/IBSCBS/valores/vBC` é a base do IBS/CBS. Um leitor com `.//vBC` pega o errado. O grupo IBSCBS dentro da DPS **não tem valores**.
5. **`dCompet` = data do dia** (04/11/2026). Isso confirmou o defeito F1: o payload mandava `context_today` como competência.
6. **Em 2026, `vTotNF` = `vLiq`** (27.680,30): IBS/CBS são informativos. Uma fonte de terceiro diz que, a partir de 2027 (pela competência), `vTotNF = vLiq + vCBS + vIBSTot`. **Não confirmado.** Por isso a obra deixou o `vTotNF` só informativo na conferência.
7. **F4 confirmado:** a descrição saiu com o código interno `[RECN]` e com uma linha de valor zero (linha 16684 da fatura, digitada à mão).
8. **Lei 12.741:** 6,15% = 0,65 + 3 + 1 + 1,5, ou seja, as retenções. O conselho fiscal apontou que isso é conceitualmente errado (retenção não é carga), mas o dono decidiu **manter como hoje** (arquivo 06, sabatina 16:3x).

### 5.3 Leitura segura do XML (para o leitor do 20)
- O XML vem de fora e é tratado como hostil: lxml com `resolve_entities=False, no_network=True, load_dtd=False, huge_tree=False`; recusar `<!DOCTYPE`; teto de 2 MB; exigir raiz `{ns}NFSe` e **um único** `infNFSe/IBSCBS`; caminhos absolutos; cada número validado por `^\d{1,13}(\.\d{1,2})?$` antes de virar `Decimal`. Qualquer falha devolve `None`, nunca exceção.
- Os testes usam um XML **sintético** com as mesmas tags e valores, nunca o arquivo de produção (LGPD).

## 6. O payload da Focus antes e depois (19)

| Campo | Antes (19.0.18.12.0) | Depois (rt27c) |
|---|---|---|
| `data_competencia` | `context_today` (data do usuário) | `_gz_data_competencia_dps()` = min(competência, hoje da unidade) |
| `descricao_servico` | `l10n_br_service_description` ou linhas com `[RECN]` e valor zero | `_gz_descricao_servico()`: modelo com marcadores, ou `product_id.name` das linhas com valor |
| `percentual_total_tributos_federais` | regex no nome do imposto | `_gz_percentuais_12741()` por `gz_nfse_tributo` (o mesmo número: GPR 6,15) |
| `situacao_tributaria_pis_cofins` | perfil ("01") | emissão ≥ 2027: parâmetro `gz_fiscal.cst_pis_cofins_sem_retencao` (padrão "00") |
| `tipo_retencao_pis_cofins` | tabela → "3" | tabela → "8" quando só a CSLL fica |
| `valor_csll` | PIS + COFINS + CSLL retidos | só a CSLL em 2027 |
| `ibs_cbs_base_calculo`, `cbs_aliquota`, `cbs_valor`, `ibs_uf_aliquota`, `ibs_uf_valor`, `ibs_mun_aliquota`, `ibs_mun_valor`, `ibs_valor_total` | enviados (e descartados pela Focus) | **removidos** |
| `ibs_cbs_situacao_tributaria`, `ibs_cbs_classificacao_tributaria` | sumiam se não houvesse vigência | sempre, sem depender da vigência |
| `valor_servico` | preço × qtd × (1 − desc) | o mesmo; no embutido, = vServ calculado |

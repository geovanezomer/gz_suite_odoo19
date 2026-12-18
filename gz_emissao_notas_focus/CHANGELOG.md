# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.18.25.0 — 2026-12-17 (RT27 fase 1 / rt27d: contas do padrão, prévia, vigência 2028, retenção pela emissão)

MINOR. **Migração post** `19.0.18.25.0` (só a vigência, idempotente). Modelo transitório novo
`gz.rt.ligar.wizard` (ACL `base.group_system`). Com o botão desligado nada muda, exceto a
retenção pela data de emissão (item 4), que independe do botão (decisão Q4).

- **Contas alinhadas ao `l10n_br` 19.0** (`GZ_RT_CONTAS`): CBS a recolher 2.01.01.09.17, IBS UF
  **.19**, IBS Mun **.20**; a recuperar CBS **1.01.02.03.10**, IBS **.11**. A .18 não é mais
  renomeada nem usada (saiu o `GZ_RT_RENOMEAR` do grupo B). Contas criadas com o código, o nome
  (en do padrão + rótulo pt) e o `account_type`/`reconcile` do padrão. Rótulos pt trocados no
  padrão (.09 "CBS a Recuperar" → "IS Específico a Recuperar"; .10 "IBS a Recuperar" → "CBS a
  Recuperar") corrigidos **só pela ação de ligar**, só se ainda estiverem com o rótulo errado.
  A configuração guarda id; conta escolhida à mão não é sobrescrita.
- **Ligar com prévia**: `res.company._gz_rt_previa()` (dono, sem efeito colateral) devolve o que
  será reaproveitado, estendido, criado ou corrigido (contas, rótulos, grupos, impostos com a
  alíquota da vigência) e uma assinatura. `_gz_rt_ligar(assinatura)` executa o MESMO plano e
  recusa se a situação mudou desde a prévia. `_gz_rt_desligar()` com chatter. Na tela
  (Configurações → Faturamento → Impostos) a caixa `gz_rt_ativo` é indicador somente leitura;
  "Ligar a reforma nesta empresa" / "Completar (prévia)" abrem `gz.rt.ligar.wizard`; "Desligar"
  pede confirmação. O `write(gz_rt_ativo=True)` continua como caminho interno (código/testes) e
  chama o mesmo dono.
- **Vigência**: `gz.aliquota.ibscbs._gz_rt_separar_2028()` (dono; chamado pela migração e, na
  instalação, por `<function>` no dado noupdate): a 2027 termina em 2027-12-31 se ainda terminar
  em 2028-12-31; cria a 2028 **desativada** (mesmas alíquotas de referência, CBS a confirmar,
  xmlid `aliquota_ibscbs_2028`) se nenhuma linha geral cobrir 2028. Nota de competência 2028 fica
  bloqueada pela validação 6 já existente (`rt.vigencia`). Não há campo `fator_iss`.
- **Retenção pela data de emissão**: `_gz_sem_retencao_pis_cofins()` usa a data do envio
  (`l10n_br_fiscal_sent_at`) se a nota já saiu; senão a maior entre a da fatura e o hoje da
  unidade. Nova pendência bloqueante `retencao.extinta` em `_gz_pendencias_emissao`
  (`_gz_pendencia_retencao_extinta`): fatura lançada com PIS/COFINS retidos emitida depois do
  parâmetro → "Esta nota é emitida em 2027: PIS/COFINS não são mais retidos. Volte a fatura para
  rascunho e confirme de novo para retirá-los." Reconfirmar agora retira (antes a `invoice_date`
  de 2026 mantinha a retenção).
- **Conferência com o XML na tela**: a faixa de divergência sobe para o topo da fatura e há o selo
  "CBS/IBS conferidos" (hash gravado e sem divergência), lendo só os campos que a conferência já
  grava.
- Testes: `test_rt27_fase1` (15, inclusive plano `l10n_br` real e a migração); E8/E10/rt27_comum
  ajustados às contas do padrão e à prévia.

## 19.0.18.24.0 — 2026-12-17 (RT27: aviso de emissão tardia só na apuração assistida)

MINOR (sem migração).

- `_gz_rt_avisos()` (PLANO RT27 §2.12): o aviso só existe na regra de 2027 com empresa do regime
  regular de IBS/CBS (`_gz_rt_cbs_na_fatura`); 2026 e Simples não têm mais aviso. O limite deixa
  de ser o 5º dia útil e passa a ser o dia 15 do mês seguinte à competência (apuração assistida).
  Texto novo, com o vencimento da CBS. Continua só aviso (faixa amarela e chatter).
- `_gz_rt_vencimento_cbs()`: dono do último dia útil do mês seguinte à competência, extraído de
  `_gz_rt_data_estorno`; os dois chamam o mesmo método.

## 19.0.18.23.0 — 2026-12-17 (RT27 E12: o que o MCP lê)

MINOR (sem migração).

- `account.move._gz_rt_diagnostico()`: o diagnóstico da nota para o `emissao_diagnostico` do MCP.
- `account.move._gz_alerta_classificacao()`: a regra "000001 suspeita", antes no adaptador MCP.
- `_gz_rt_campos_protegidos()` em `res.company` e `account.move` (lido pelo gancho do gz_mcp).

## 19.0.18.22.0 — 2026-12-17 (RT27 E11: conferência com o XML autorizado)

MINOR (sem migração; campos novos `gz_rt_divergencia_xml`, `gz_rt_conferencia`,
`gz_rt_ajuste_move_id`, `gz_rt_xml_hash`, todos `copy=False`).

- Dono `_gz_rt_conferir_xml()` (models/account_move_conferencia.py), lendo `nfse_xml.ler_ibs_cbs`.
  Portão: regra 2027 aplicada e regime regular. Tributo a tributo (vCBS, vIBSUF, vIBSMun), mais
  ISS (vISSQN, pAliqAplic) e base (tolerância 0,01); vTotNF só informativo até a homologação.
  Soma das diferenças ≤ R$ 0,05 sem diferença de ISS: complemento receita ↔ CBS/IBS a recolher no
  diário GERAL, na `date` da fatura (período bloqueado: divergência); acima: divergência +
  atividade "Conferir CBS/IBS com o XML", nada lançado.
- Gancho em `_process_fiscal_authorized` só na PRIMEIRA autorização, em savepoint, nunca levanta
  (falha vira divergência). Idempotente; sha256 do XML (reconferir com anexo alterado é
  recusado); botão "Reconferir XML" só para `account.group_account_manager`, autor no chatter.
- NFS-e cancelada (qualquer caminho, pelo `write`): o complemento é estornado.
- Filtro "Divergência de CBS" na lista de faturas; rodapé da conferência no painel.
- Testes `test_rt27_e11_conferencia` (T65–T72).

## 19.0.18.21.0 — 2026-12-17 (RT27 E9+E10: regime da nota e CBS/IBS embutidos)

MINOR (sem migração; campos novos). Com o botão desligado, a única mudança é o bloqueio Q2.

- E9 (models/account_move_reforma.py): `_gz_rt_regime_da_nota()` ('2027' = NFS-e + botão
  ligado + competência ≥ início; a NC segue a origem), `_gz_rt_cbs_na_fatura()` (2027 + regime
  regular), `gz_rt_regime_aplicado` gravado no `_post` (emissão recusa se a regra mudou depois,
  T54). `_get_computed_taxes` acrescenta/retira os impostos da reforma DA EMPRESA (tela).
- Q2: competência 2027 numa empresa regular com a reforma desligada não emite ("Ligue a Reforma
  Tributária 2027"). Pendências do regime 2027 em `_gz_rt_pendencias_nota()` (lidas por
  `_gz_pendencias_emissao`): empresa sem contas/impostos, vigência na competência (validação 6),
  modelo de descrição do perfil (7), alíquota do imposto ≠ vigência e os bloqueios do embutido.
- E10: `res.partner.gz_rt_cbs_por_fora` (por empresa; não marcado = EMBUTIDA, §11/§13);
  `account.move.gz_rt_total_contratado` (travado com a nota enviada). Dono
  `_gz_rt_preparar_fatura()` no `_post`, ordem fixa: linhas zero → impostos → vServ da função
  pura → receita bruta conferida → CBS/IBS e base conferidos, centavo pelo inverse de
  `tax_totals` (`_gz_rt_acertar_centavo`, único uso) → assertiva com a sobra (até R$ 0,02 abaixo
  do contrato, nunca acima, chatter). Botão desligado: tira os impostos da reforma do rascunho.
- Estorno: CBS/IBS espelham a origem (`_gz_rt_espelhar_estorno`, BUG-02); data pela regra de 2027
  (`_gz_rt_data_estorno`: competência da origem com a apuração aberta, senão hoje da unidade).
- `{valor}` da descrição = total contratado no embutido.
- Tela: faixa "Regra 2026/2027/Simples", "Valor do contrato (total)", preço só leitura no
  embutido, painel "Composição da NFS-e"; campo do cliente na aba de faturamento.
- Testes `test_rt27_e9_regime`, `test_rt27_e10_embutido` (T49–T64, T55 = nota técnica centavo a
  centavo) e `test_rt27_t62_estorno_prova` (vermelho em 5ed8682: NC com 1.563,21 para fatura de
  1.563,20). Testes do grupo A ajustados ao Q2: T8 (o `min()` no dono), CST do parâmetro
  (competência 12/2026) e T16 (com o botão ligado e o cliente "por fora").

## 19.0.18.20.0 — 2026-12-17 (RT27 E8: o botão da Reforma Tributária 2027)

MINOR (sem migração; campos novos com padrão). Nada muda com o botão desligado.

- `res.company` (models/reforma_empresa.py): `gz_rt_ativo` e `gz_rt_data_inicio` (padrão
  01/01/2027; dia 1 e ≥ 2027, BUG-14) só para `base.group_system` (Q8); `gz_rt_simples_regular`;
  `gz_rt_regime_ibscbs` (compute armazenado do regime: regular / simples_das / simples_regular);
  5 contas `gz_rt_conta_*` + `gz_rt_conta_arredondamento_id` e 3 impostos `gz_rt_tax_*`
  (`check_company`, `account.group_account_manager`); `gz_rt_situacao`.
- Dono `_gz_rt_ligar()`, disparado pelo `write` na passagem desligado→ligado (tela e MCP):
  pré-requisitos de `_gz_rt_pendencias()` (faltou: `ValidationError` e nada gravado); contas
  achadas pelo código (.17/.18/.19 a recolher; 1.01.02.03.09/.10 a recuperar, conselho fiscal),
  estendidas da outra empresa no MESMO registro ou criadas; a .18 renomeada só se ainda tiver o
  nome antigo; no regime regular, 3 grupos e 3 impostos (fora do preço, `is_base_affected=False`,
  sequência 10/11/12, uma perna para a conta a recolher, alíquota = `gz_aliquotas` na data de
  início). Simples: só contas. Idempotente; arquivado é reativado; chatter na empresa.
- `_gz_pendencias_fiscais` mostra as pendências da reforma só com o botão ligado.
- Configurações → Impostos: settings "Reforma Tributária (IBS/CBS)" e "Contas da CBS/IBS".
- Tela e menu "Alíquotas de IBS/CBS" (não existiam, UX-4).
- `gz_vigente`: `company_id desc nulls last` — a vigência da empresa vence a geral (BUG-14).
- Testes `test_rt27_e8_botao` (T41–T48) e a base `Rt27Botao` em `rt27_comum`.

## 19.0.18.19.0 — 2026-12-17 (RT27 E7: retenções por data)

MINOR (sem migração). Parâmetros novos (sem registro: valem os padrões).

- Dono da regra: `account.move._gz_sem_retencao_pis_cofins()` — NFS-e (`_gz_rt_aplica`) de
  cliente com EMISSÃO depois de `gz_fiscal.retencao_pis_cofins_ate` (padrão 2026-12-31) sai sem
  PIS/COFINS retidos (LC 214, art. 509; a lei fala em pagamento, a emissão é o proxy). Independe
  do botão da reforma (Q4) e da competência. Nota de crédito espelha a origem; FATES fica fora.
- `account.move.line._get_computed_taxes` já não sugere PIS/COFINS retidos (tela); rede no
  `_post` (`_gz_retirar_retencoes_extintas`) tira o que veio por código/MCP e registra no chatter
  o que saiu e o líquido.
- Payload: com a regra valendo, CST de PIS/COFINS do parâmetro `gz_fiscal.cst_pis_cofins_sem_retencao`
  (padrão "00", veredito 2 do conselho fiscal; a E0 testa "00" e "08"), nunca o "01" do perfil, e
  sem o grupo de PIS/COFINS próprios; `tipo_retencao_pis_cofins` "8" e `valor_csll` = só a CSLL
  saem da tabela que já existia.
- Dispensa da CSLL retida até R$ 10,00 (sobre o VALOR retido, art. 31 §3º Lei 10.833) atrás de
  `gz_fiscal.dispensa_csll_ate_10`, DESLIGADO; IRRF nunca é dispensado.
- `_gz_param_data`: leitura única dos parâmetros de data (a obrigatoriedade do IBS/CBS também).
- `_gz_estornar_via_wizard` usa o dia da unidade (`gz_base.hoje`) em vez de `context_today`.
- Testes `test_rt27_e7_retencoes` (T33–T36, CST, dispensa).

## 19.0.18.18.0 — 2026-12-17 (RT27 E6: segurança de base)

MINOR (sem migração).

- SEG-6/FOCUS-9 (commit próprio): `FocusNFeClient._download` só manda a credencial por HTTPS e
  para o MESMO host da API (`_credencial_para`, `urllib.parse.urlsplit`); a regra antiga
  (`"focusnfe.com.br" in url`) mandava o token para `https://evil.example/x?focusnfe.com.br` e
  `focusnfe.com.br.evil.example`. Leitura em blocos com teto de 20 MB. Teste
  `test_rt27_e6_download` (T28).
- `models/nfse_xml.py`: `ler_ibs_cbs(xml_bytes)` — leitor PURO do XML autorizado (vBC/vCBS/
  vIBSUF/vIBSMun/vTotNF de `infNFSe/IBSCBS`, vISSQN/pAliqAplic de `infNFSe/valores`; nunca a base
  do ISS nem a DPS). lxml sem entidades/rede/DTD, recusa `<!DOCTYPE`, teto de 2 MB, um único
  grupo IBSCBS, números conferidos por regex; qualquer falha → `None`, sem exceção. Ainda sem
  chamador na emissão (a conferência é do grupo B, E11). Testes T29–T31 com XML SINTÉTICO.
- Trava (SEG-7): com a NFS-e pendente ou autorizada, `write` recusa mudar a competência
  (`taxable_supply_date`) e o valor da linha de produto (`price_unit`, `quantity`, `discount`) —
  tela, código e `update_record` do MCP. Teste T32.

## 19.0.18.17.0 — 2026-12-17 (RT27 E5: pendências numa lista só, avisos, atividade por resumo)

MINOR (sem migração). Campo novo não armazenado `l10n_br_fiscal_avisos`; faixa amarela na fatura.

- `_gz_pendencias_emissao()` → `[(codigo, mensagem)]` é o dono único das pendências (ENG-06): a
  lista da tela (`_gz_validar_pre_emissao`) e a recusa do envio (`_gz_payload_validar`, agora com
  TODAS de uma vez, no mesmo texto) leem dele; acabam as quatro checagens em dobro e a recusa de
  IBS/CBS incompleto repetida no `_prepare_nfse_payload`. Novas (UX §3): perfil arquivado (3.5),
  mais de uma natureza de serviço (3.6), competência em período bloqueado (rascunho), descrição
  (E4).
- `_gz_rt_avisos()`: emissão depois do 5º dia útil (`gz_base.dias_uteis`, calendário civil) do
  mês seguinte à competência — faixa amarela antes e chatter na emissão; não bloqueia. `forcar`
  continua sem pular bloqueio (SEG-8).
- `_compute_fiscal_pendencias` ganha nos depends a competência, a data, o perfil, as linhas e a
  descrição (UX-7).
- `_gz_atividade_por_resumo()`: auxiliar único de atividade (guarda pelo RESUMO, prazo no dia da
  unidade), chamado por `_gz_avisar_erro_fiscal` e `_gz_pedir_cancelamento_nfse` (UX-8). Antes
  qualquer atividade "a fazer" na fatura fazia o aviso de rejeição ser pulado; e os dois usavam
  `context_today`.
- Testes `test_rt27_e5_pendencias` (T23–T27).

## 19.0.18.16.0 — 2026-12-17 (RT27 E4: Lei 12.741 sem regex e descrição da NFS-e)

MINOR (sem migração).

- F3 (tempos 1 e 2): `_gz_percentuais_12741()` é o dono dos percentuais da Lei 12.741 — COMO
  HOJE (decisão do dono 17/12: federal = PIS + COFINS + retenções federais sobre o serviço;
  estadual e municipal "0.00"; sem ramo de 2027, sem texto de CBS/IBS em
  `informacoes_complementares`), mas a partir de `_gz_valores_fiscais` pelo `gz_nfse_tributo`, e
  não por regex no nome. `_gz_bloco_tributos` chama o dono. `_get_fiscal_tax_values` continua e
  registra `warning` "método marcado para remoção chamado" a cada chamada (sai na E13, +30 dias,
  se o log ficar mudo; nenhuma ação de servidor nem cron o cita, conferido no MCP).
- F4: `_gz_descricao_servico()` — com texto na fatura, troca os marcadores `{cooperativa}`,
  `{competencia}`, `{valor}` na emissão por `_gz_substituir_marcadores` (uma passada, sem
  `str.format`: `{0.__class__}` fica literal); sem texto, o NOME do produto das linhas com valor
  (sem "[RECN]", sem a linha de R$ 0,00). `_gz_pendencias_descricao()`: marcador desconhecido e
  descrição acima de 1.000 caracteres recusam a emissão (nunca corta).
- Testes `test_rt27_e4_descricao` (T18–T21, log do método velho); T40 atualizado (descrição).

## 19.0.18.15.0 — 2026-12-17 (RT27 E3: valores fiscais com CBS/IBS e payload enxuto)

MINOR (sem migração). Muda o payload: saem os campos de VALOR de IBS/CBS.

- `account.tax.gz_nfse_tributo` ganha `cbs`, `ibs_uf`, `ibs_mun` (nenhum imposto os usa até o
  botão do grupo B).
- `_gz_valores_fiscais` soma CBS/IBS (pernas positivas) e devolve `cbs_ibs` e `total_nf`
  (= líquido + CBS + IBS); a base do IBS/CBS é a da linha de CBS quando ela existe (2027) e
  `serviço − ISS − PIS/COFINS próprios` sem ela (NT 009, 2026). A trava "não fecha" de
  `_gz_bloco_pis_cofins_retencoes` compara `total_nf` com o total da fatura (FOCUS-3): sem ela,
  toda nota de 2027 com CBS seria recusada. Sem CBS/IBS na fatura o resultado é o de antes.
- `_gz_bloco_ibs_cbs` manda só `ibs_cbs_situacao_tributaria` e `ibs_cbs_classificacao_tributaria`
  (FOCUS-2: a NFS-e Nacional não transmite base/alíquota/valor; a Sefin calcula) e deixa de
  depender da vigência; a vigência sai das pendências do bloco. Previsão para conferência:
  `_gz_ibs_cbs_previsto()` (base do dono, competência, `gz_calcular`).
- Testes: `test_rt27_e3_valores` (T15–T17), `test_rt27_t40_regressao` (payload de 2026 campo a
  campo contra o capturado em 19.0.18.12.0); `test_ibs_cbs` passa a conferir a previsão em vez
  do valor no payload (contrato mudado por decisão do plano, FOCUS-2).

## 19.0.18.14.0 — 2026-12-17 (RT27 E2: competência, F1)

MINOR (sem migração: o campo é do core e já existe; faturas antigas sem valor caem na data da
fatura pelo `_gz_competencia`).

- Competência no campo do core `taxable_supply_date` (19.0 `account_move.py:396`), rotulado
  "Mês do serviço (competência)" e visível na fatura de cliente: compute = último dia do mês da
  `invoice_date` (só `out_invoice`; nota de crédito e cópia ficam sem); normalizado para o fim do
  mês no onchange, no `create` e no `write` (MCP/código).
- Donos novos: `_gz_competencia()` (campo → data da fatura → hoje da UNIDADE, `gz_base.hoje`;
  sempre fim do mês), `_gz_data_competencia_dps()` = min(competência, hoje da unidade) (E0015),
  `_gz_rt_aplica()` (fatura NFS-e: `out_invoice`, diário de venda, perfil e código de serviço;
  NC segue a origem; FATES sem perfil fica fora), `_gz_bloqueio_competencia()`.
- Data contábil: override de `_get_accounting_date_source` (core :857) — NFS-e de competência de
  mês ANTERIOR é lançada no último dia desse mês (FAT/2026/… para dezembro postado em janeiro);
  `_compute_date` ganha as dependências do critério NFS-e.
- `_post`: NFS-e sem data recebe o dia da unidade preservando a competência digitada; competência
  em período bloqueado é RECUSADA (o core movia a data em silêncio, :5761).
- Chamadores: `data_competencia` do payload (era `context_today`, a data da emissão),
  `_gz_bloco_ibs_cbs` e o `nota_conferir_tributos` do gz_mcp chamam o dono.
- Testes `test_rt27_e2_competencia` (T7–T13, FATES, balcão); base comum `tests/rt27_comum.py`.

## 19.0.18.13.0 — 2026-12-17 (RT27 E1: função pura e arredondamento único)

MINOR (sem migração).

- `models/reforma_calculo.py` (função PURA, sem ORM, `Decimal`, meio para cima): `arredondar`
  (o único arredondamento fiscal a 2 casas), `decompor`, `soma_nota` e `calcular_embutido(total,
  aliq_iss, a_cbs, a_uf, a_mun)` → `vserv, iss, base, cbs, ibs_uf, ibs_mun, residuo`. Revisto a
  partir do rascunho: o laço procura o MAIOR `vServ` com soma ≤ total (a soma cresce estritamente
  com o serviço), recusa total ≤ 0 e alíquota negativa, janela fixa. A sobra mínima é 0,01 em
  ~3,9% dos totais e 0,02 em ~0,02% (medido); nunca acima do contrato. Ainda sem chamador na
  fatura (grupo B, E10).
- `gz.classificacao.tributaria.gz_calcular` passa a arredondar por `arredondar` (era `round` de
  float: 20.025,00 × 0,02% dava 4,00; a Sefin cobra 4,01). ENG-03/FISC-14.
- Testes `test_rt27_calculo` (T1–T6) e `test_rt27_e1_arredondamento` (vermelho contra 19.0.18.12.0).

## 19.0.18.12.0 — 2026-12-15 (obra ARQ, F3 etapa 3c: decisões 6, 7 e 8 do dono)

MINOR (sem migração).

- Decisão 8 do dono (15/12, obra ARQ F3 etapa 3c): `account.move._gz_pedir_cancelamento_nfse(motivo)`
  — o lançamento da fatura foi estornado por outro módulo (a multa da saída desfeita do
  `gz_clinica`) e a NFS-e continua valendo: vira uma atividade para o financeiro cancelar a nota
  pelo "Cancelar NFS-e" (ou consultar, se em emissão). Nada é cancelado automaticamente; uma
  atividade por fatura. Teste `test_pedir_cancelamento_nfse`.

## 19.0.18.11.1 — 2026-12-15 (obra ARQ, limpeza 1)

PATCH. Sem migração, sem efeito externo observável.

- Limpeza: remove `res.company._get_fiscal_prestador_data`, `consultar_nfe_recebida` (cliente Focus) sem chamador (conferido no código da suíte, no fonte do Odoo, nos terceiros e nos despachos por nome; e no banco de produção em 06/12).
- Só log: `res.city.gz_action_carregar_ibge` passa a registrar `warning` ("método marcado para remoção chamado") a cada chamada, para a janela de 30 dias; nada mais muda. Teste `test_limpeza_log_0612`.

## 19.0.18.11.0 — 2026-11-12 (pacote 0811r: B1 Definições + B2 "O que falta configurar")

**B2** — MINOR. Sem migração. Depende agora do `gz_base` (só `base`, auto_install, já instalado).
- `models/gz_pendencias_fiscais.py`: as verificações de empresa (CNPJ, país, endereço do
  prestador) e da Focus (token, aviso registrado, inscrição municipal) saíram do gz_mcp e moram
  aqui, somadas no ponto `res.company._gz_pendencias()`. Mesmos textos e gravidades; o atalho
  abre o cadastro da unidade. A tela do gz_base e a ferramenta MCP leem a mesma lista.

**B1** — PATCH. Só VISTA: o campo escondido continua existindo e valendo (nó com `groups="base.group_no_one"` no lugar de sempre, nada movido — as âncoras das pontes ficam onde estão); nenhuma permissão muda, nada renomeado, sem migração. Fora do modo desenvolvedor, "Mostrar o avançado" reabre a mesma página com `?debug=1` (decisão Q10 de 12/11).
- Definições › Contabilidade: ícone de prédio em "Conexão com a API" e "Dados do Prestador" — são da empresa. Nada mais muda.

## 19.0.18.10.0 — 2026-11-12 (pacote 0811p, FIX-1: a ref e a DPS da NFS-e sobrevivem ao timeout)

MINOR (modelo novo `gz.fiscal.reserva`). Sem migração de dado: o `-u` cria a tabela; as faturas que
já têm `l10n_br_fiscal_ref_seq`/`l10n_br_dps_numero` continuam valendo (o campo da fatura é lido
primeiro).

- **FIX-1 (P0) — a nova tentativa depois de um timeout reusa a MESMA ref e a MESMA DPS.** A
  reserva saía para a própria linha da fatura por um cursor separado; `gz_emitir_nota` trava essa
  linha (`_gz_travar_fiscal`) antes, então o UPDATE esperava 3 s, desistia e "a emissão seguia".
  No timeout da Focus o rollback apagava ref e DPS, e a nova tentativa mandava outras — a Focus
  aceitava como documento novo: duas NFS-e para um atendimento. Agora ref e DPS são reservadas na
  tabela `gz_fiscal_reserva` (sem FK, `UNIQUE(move_id)`, cursor próprio com commit, `INSERT … ON
  CONFLICT` que preserva a primeira); `_get_fiscal_ref`/`_get_dps_identificacao` leem a reserva
  antes de gerar número; a ref vinda da reserva conta como "desta fatura" (a Focus responder "ref
  já utilizada" é adoção, não colisão). Sem conseguir gravar a reserva, a emissão é RECUSADA
  antes do envio ("Tente de novo em instantes"; decisão do dono no 20). Acabou a espera de 2 × 3 s
  em toda emissão por esses caminhos, e o `SerializationFailure` da rotina da emissão rápida com a
  fatura já gravada. "Reemitir" solta a ref também na reserva. Cópia de `gz_emissao_notas`
  20.0.4.0.0 BUG-FIN-01/07. Testes: `test_reserva_fiscal.py`, `gz_emissao_rapida`
  `test_pacote_0811p.py::TestReservaFiscalNaRotina`; `test_resiliencia_focus.py` passou a ler a
  reserva.
- Leitura da tabela só para `base.group_system` (ninguém grava pelo ORM).
- Fora: o gatilho (webhook) da Focus achar a fatura pela reserva (o 20 faz). Sem ele, a nota cuja
  resposta se perdeu fica "não enviada" até a nova tentativa, que adota a mesma ref — uma nota só.

## 19.0.18.9.0 — 2026-11-11 (FIN-8: NFS-e "ao receber" reconfere o pagamento)

MINOR (a nota deixa de sair num caso). Sem migração.

- A rotina da NFS-e "ao receber" (`_cron_gz_nfse_ao_receber`) emitia toda fatura marcada e
  lançada; a marca é do momento em que a fatura ficou paga, e desfazer o pagamento nos 5 minutos
  não a apagava — saía nota de atendimento sem recebimento (cancelamento fiscal depois). Agora só
  emite com `payment_state` em pago/em pagamento; senão tira a marca (pagando de novo, marca de
  novo). Teste `test_nfse_ao_receber.py`.
- BUG-07: o IBGE pela faixa de CEP lia `start_zip`/`end_zip`, que não existem no `l10n_br.zip.range`
  do Odoo 19 (`start`/`end`) — a busca pelo CEP nunca achava. Teste
  `test_ibge_resolvido_pela_faixa_de_cep`.
- (O histórico entre 19.0.16.1.4 e 19.0.18.8.0 não está neste arquivo.)

## 19.0.16.1.4 — 2026-08-29 (parte D)

PATCH.

### Corrigido

- **Percentual de tributos federais contava o mesmo imposto uma vez por
  palavra do nome (F6).** "PIS/COFINS/CSLL 4,65%" — comum no l10n_br —
  virava 13,95% no número impresso na nota como tributos aproximados.
  Agora cada imposto contribui para no máximo UM destino.
- **`"ir"` casava qualquer nome com essas duas letras.** "Imposto sobre
  Serviços" era classificado como IR. A comparação passou a exigir
  limite de palavra, e a ordem das regras põe `csll` antes de `ir`.
- O grupo do imposto (`tax_group_id`) entra na classificação quando
  existe: é nome mais confiável que o rótulo da alíquota.

**Limitação registrada no código:** o valor continua vindo de
`price_subtotal × amount / 100`. Imposto do tipo `group` tem `amount`
zero e soma zero — erra para MENOS, de forma previsível. Fechar isso
exige o método de achatamento da hierarquia, cujo nome varia entre
versões; está marcado como PENDENTE em vez de suposto.

---

## 19.0.16.1.3 — 2026-08-29 (parte C)

PATCH.

### Alterado

- Registrada no `fiscal_cancel_wizard` a razão de manter
  `_reverse_moves` em vez do wizard `account.move.reversal`: o método é
  o do ORM que o PRÓPRIO wizard chama por dentro, e aqui passamos
  `default_values_list` explícito — nada depende de `models.NewId`, que
  é o caso em que o wizard seria obrigatório. Fica marcado como PENDENTE
  DE CONFIRMAÇÃO contra o fonte do container.

---

## 19.0.16.1.3 — 2026-08-29

PATCH.

### Corrigido

- **`rollback` antes do 500 no webhook da Focus.** Capturar a exceção e
  responder não desfaz nada: o Odoo commita a transação ao devolver a
  resposta, porque do ponto de vista dele nada falhou. O reenvio
  encontraria a fatura meio processada.

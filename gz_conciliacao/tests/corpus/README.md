# Corpus dourado do motor de conciliação

Casos com gabarito para medir o motor (`motor/`) sem banco. O gabarito é a resposta
**correta segundo a decisão do conselho** (§3.3–§3.6), não o que algum código faz.

```
sinteticos/*.json   casos escritos à mão, agrupados por tema (≥120)
real/*.json         3 meses reais anonimizados e rotulados pelo Geovane (a gerar)
```

## Formato

Cada arquivo é uma lista de casos (ou um caso) no formato de `motor/tipos.py`
(`CasoCorpus.from_dict` é o validador; chave desconhecida é erro). Dinheiro em
**centavos inteiros** com sinal (`+` entrada, `−` saída; `residual` do candidato tem o
sinal do Odoo e casa com linha do mesmo sinal); datas ISO.

- `esperado["<linha_id>"]`: `acao`, `faixa_maxima`, `exibicao_maxima` e `alvo` opcional.
  Faixa e exibição são **tetos**: o motor pode ser mais conservador, nunca mais
  otimista. `alvo` confere só as chaves presentes; omitido = não confere (ambíguo,
  sem pré-seleção).
- `descricao`: por que o gabarito é esse. `tags`: cobertura (abaixo).
- Convenções dos sintéticos: hoje = 30/09/2026; empresas FOR=1, MFU=2, IMB=3 (mesma
  raiz de CNPJ), ICA=4, GPR=5; janela verde 10 dias; teto de Pronto R$ 5.000; diferença
  imaterial = min(R$ 1,00; 0,5% do título). Documentos e nomes são fictícios (DV válido).

### Tags

| Tag | Significado (o teste `test_corpus_esquema` confere) |
|---|---|
| `L0_prefiltro` … `L8_valor`, `nada` | camada(s) exercitada(s); todas precisam aparecer |
| `tvN_<condição>_pos` / `_neg` | linha N da tabela-verdade §3.4; `_neg` não pode ter verde, `_pos` tem ao menos um |
| `pol_<regra>_pos` / `_neg` / `_isento` | política de Pronto; `_neg` não tem `pronto`, os outros têm |
| `nunca_verde` | nenhuma linha do caso pode ter teto verde |
| `eng_*`, `d1` `d2` `d6` `d9` | cenários obrigatórios (parecer ENG §7.2, lista vermelha) |
| `decisao_a_validar` | gabarito depende de ponto ambíguo da decisão (lista abaixo) |

## Acrescentar um caso

1. Escolha o arquivo do tema em `sinteticos/` e copie um caso parecido.
2. `id` único, `descricao` dizendo o porquê, `tags` com a camada e as condições.
3. Rode `--test-tags /gz_conciliacao:TestCorpusEsquema`. Na dúvida sobre o gabarito,
   releia a §3.4; se a decisão não responder, marque `decisao_a_validar` e explique.

## Corpus real (rotulagem)

Somente no Docker local, sobre **cópia** da produção (nunca na produção):

1. Exportar (somente leitura, `odoo-bin shell`; instruções na docstring):
   `tools/exportar_corpus_real.py` → `/tmp/corpus_real_bruto.json` (+ `.feito.json`).
   Esse arquivo tem dados reais: não entra no módulo nem no git.
2. Anonimizar e gerar a planilha (sal fora do repositório):
   `GZC_SAL=... python3 tools/anonimizar_corpus.py anonimizar /tmp/corpus_real_bruto.json --saida-json /tmp/anon.json --saida-csv /tmp/rotulagem.csv`
   (aborta se algum CNPJ/CPF ou palavra de nome original sobrar).
3. Rotular no Excel (`;`, vírgula decimal): `acao` (casar/lancar/transferir/
   intercompany/nenhuma), `faixa_maxima` (verde/azul/laranja/nenhuma), `alvo`
   (`aml:123,456` `conta:5201` `diario:11` `empresa:2` `par:8820` `irmas:7,8`
   `parceiro:9`; obrigatório quando verde), `observacao`. As colunas `feito` (o que foi
   feito de verdade) e `candidatos` ajudam. Linha sem `acao` fica sem gabarito.
4. `python3 tools/anonimizar_corpus.py rotular /tmp/anon.json /tmp/rotulagem.csv --saida tests/corpus/real/convsul_2026_t3.json`

## DECISÃO A VALIDAR (casos ambíguos na decisão)

1. **Ação de uma Atenção que substitui a proposta** (L0 possível duplicata; guarda
   anti-duplicidade de L3/L7). Proposta: `acao` = ação da proposta/camada
   (`casar` na duplicata; `lancar` na guarda), teto laranja, sem alvo. Casos:
   `l0_possivel_duplicata_com_titulo`, `nv_duplicata_suspeita`, `l3_guarda_titulo_aberto`,
   `l7_guarda_titulo_aberto`.
2. **"Aguardando par" na mesma empresa**: que evidência de texto vale? Proposta: o CNPJ da
   própria empresa no histórico → `transferir` azul. Caso: `l1_aguardando_par_cnpj_proprio`.
3. **Raiz FOR/MFU/IMB desambiguada pelo valor** (L1b): a §3.3 dá verde se a outra ponta é
   única; a lista "nunca verde" cita raiz igual/filial diferente (para títulos). Proposta:
   verde (Confira, nunca Pronto, por ser intercompany). Caso: `ic_raiz_com_valor_em_uma_filial`.
4. **CNPJ exato de uma filial, valor oposto em outra da mesma raiz**: pela letra, azul
   "aguardando par" com a filial do CNPJ; alternativa: Atenção "qual filial?". O caso
   `ic_cnpj_exato_valor_em_outra_filial` aceita as duas (teto azul, sem alvo).
5. Fora do corpus até decidir:
   - `tol_valor` > 0 com diferença dentro da tolerância: é "valor exato e sem diferença"
     (verde) ou diferença (azul)?
   - L6 com **dois** candidatos do parceiro que cabem no critério: ambíguo (Atenção) ou
     nenhuma ("um único candidato" não satisfeito)?
   - `move.name`/`ref` "contido no texto": substring pura ou fronteira de token?
     ("1234" dentro de "123456").
   - Dois títulos iguais do mesmo CNPJ com o número da NF de um deles no texto: a regra
     "≥2 na camada = ambíguo" mantém Atenção, embora a pontuação ordene o certo primeiro.
6. **D-6 no motor**: o contrato tem `Candidato.company_id`; o corpus exige que o motor
   ignore candidato de outra empresa (defesa em profundidade além do serviço T9).

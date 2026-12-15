# Auditoria — `titulo_baixar`

06/08/2026 · `models/mcp_titulos.py` (611 linhas) · cobertura anterior: zero


> **Estado: RESOLVIDO.** Todos os defeitos descritos abaixo foram corrigidos
> em 06/08/2026, na mesma revisão que os encontrou. Cada um tem hoje um teste
> que fixa o comportamento correto — os testes marcados `EXPECTATIVA`, que
> falhavam de propósito, foram promovidos a testes normais.
>
> Este arquivo é **registro histórico**, não lista de tarefas. Vale mantê-lo
> porque explica *por que* o código está como está: a próxima pessoa que
> pensar em simplificar uma dessas validações encontra aqui o motivo dela
> existir. Para o estado atual do código, leia os testes.
>
> Um resumo do que mudou está em `RESUMO-REVISAO.md`, na raiz.

---

O desenho da ferramenta está correto e a documentação inline é boa: a decisão de separar pagamento pelo valor de face, conciliação contra linhas exatas e encargo em lançamento próprio é a resposta certa ao comportamento do `account.payment.register`, que aplica excedente na parcela seguinte e corrompe a carteira de nota parcelada. `_gz_conta_encargos` já recusa adivinhar a conta, com o incidente que motivou a decisão registrado no docstring.

Os quatro defeitos abaixo são de execução, não de desenho.

---

## D1 · `valor_pago` é aceito, documentado e descartado — **crítico**

```python
valor_pago = params.get('valor_pago')
valor_pago = round(base + encargos, 2) if valor_pago is None else float(valor_pago)
```

A variável nunca é lida de novo. O pagamento é criado com `base`; os encargos, com `encargos`.

O agravante é que o parâmetro está no `input_schema` da ferramenta, em `data/gz_ai_tools.xml`, descrito como *"Valor efetivamente pago"*. O modelo não está passando um parâmetro inventado — está seguindo o contrato publicado.

**Cenário.** "O cliente pagou R$ 950 do boleto de R$ 1.000, com R$ 30 de juros." O LLM chama com `valor_pago=950, juros=30`. O título baixa pelos R$ 1.000 integrais, `payment_state` vira `paid`, e o retorno informa `desembolso_total: 1030`. Faltam R$ 80 na conciliação bancária e o título já não aparece em `titulos_listar`.

Sem exceção, sem log, sem sintoma em tela. O erro aparece semanas depois, no extrato.

**Decisão necessária antes da correção.** Três semânticas possíveis, e é uma escolha de negócio:

1. **Recusar a divergência** — `UserError` se `valor_pago ≠ base + encargos`, instruindo a informar os encargos que explicam a diferença. Mais conservador; converte erro silencioso em atrito visível.
2. **Baixa parcial** — o excedente ou a falta viram amortização parcial da parcela, com o residual permanecendo em aberto.
3. **Derivar os encargos** — tratar a diferença entre `valor_pago` e `base` como encargo não discriminado, lançado no rótulo genérico "Diferença de baixa".

O teste em `test_EXPECTATIVA_valor_pago_divergente_nao_pode_ser_ignorado` fixa a opção 1, por ser a única que não exige inferir intenção. Se a escolha for outra, o teste muda junto.

Alternativa mínima, se a correção for adiada: remover `valor_pago` do `input_schema`. Um parâmetro que não existe é melhor que um que mente.

---

## D2 · Falha de conciliação retorna `sucesso: True` — **alto**

`_gz_conciliar_pagamento` devolve `{'conciliado': False, 'motivo': ...}` em três caminhos: contrapartida não localizada, conta do pagamento divergente da conta do título, e exceção no `reconcile()`.

O chamador guarda o dicionário em `conciliacao` e o embute no retorno, mas **não o consulta**. O resultado sai com `'sucesso': True` no topo.

Estado resultante: pagamento postado e solto, título ainda aberto, e o LLM informando ao usuário que a baixa foi concluída. O caminho mais provável na prática é o segundo — diário com conta pendente diferente da conta do título, que é configuração comum.

---

## D3 · Encargo não lançado retorna `sucesso: True` — **alto**

Mesma forma que D2, em `_gz_lancar_encargos`. Devolve `{'lancado': False, 'motivo': ...}` quando o diário não tem conta padrão, ou quando o `create`/`action_post` levanta.

Aqui o efeito é pior que em D2, porque a operação fica **pela metade e consistente na aparência**: o título baixou pelo valor de face, `payment_state` é `paid`, e o encargo simplesmente não existe na contabilidade. Não há nada em tela indicando que faltou algo.

Vale notar o contraste com `_gz_conta_encargos`, que levanta `UserError` — decisão explícita de recusar em vez de errar. `_gz_lancar_encargos` faz o oposto no mesmo fluxo.

**Observação sobre atomicidade.** `_execute_builtin` chama o handler direto, sem `try/except` próprio. Se uma exceção propagar até o controller MCP, o cursor reverte e o estado fica limpo. Os caminhos de D2 e D3 nunca chegam lá — retornam normalmente, então a transação **commita** com o estado parcial. Levantar exceção nesses pontos é, além de mais honesto, mais seguro.

---

## D4 · Fatura em moeda estrangeira baixa pelo valor errado — **médio**

```python
base = round(sum(abs(float(l.amount_residual)) for l in alvo), 2)
...
'amount': abs(valor),
'currency_id': move.currency_id.id,
```

`amount_residual` é expresso na moeda da **empresa**. `amount_residual_currency` é o campo na moeda do documento. Numa fatura em USD com empresa em BRL, `base` sai em reais e vira o `amount` de um pagamento declarado em dólares — errado pelo fator da taxa de câmbio, sem aviso.

Severidade média apenas porque a operação atual é predominantemente doméstica. O impacto individual é alto.

**Correção:** usar `amount_residual_currency` quando `move.currency_id != move.company_id.currency_id`.

---

## Cobertura criada

`tests/test_titulo_baixar.py` — 18 casos.

**14 fixam comportamento correto e devem passar hoje:** baixa simples, recusa de rascunho e de título já quitado, juros fora do valor de face, encargo na conta configurada, inversão débito/crédito no desconto líquido, recusa sem conta configurada, recusa de conta patrimonial em `configurar_contas`, ausência de lançamento quando não há encargo, baixa de parcela específica sem tocar as demais, não-antecipação da parcela seguinte, recusa de parcela de outra fatura, reversão via `pagamento_cancelar`, e uso da conta de encargos própria de recebível.

**4 marcados `EXPECTATIVA` falham contra o código atual** — um por defeito. Não são para ser afrouxados; são a especificação de D1 a D4.

Os testes não foram executados aqui, por falta de instância Odoo no ambiente de análise. A sintaxe está validada. Rodar com:

```
odoo -d odoo_test --test-enable -i gz_mcp --stop-after-init
```

Dois pontos a conferir na primeira execução, ambos dependentes do plano de contas da base: a criação de `account.account` no `setUpClass` usa `company_ids`, que é a forma do Odoo 19 — se a base tiver plano de contas restrito, pode exigir ajuste. E `test_EXPECTATIVA_fatura_em_moeda_estrangeira` pula sozinho se a empresa já operar em USD.


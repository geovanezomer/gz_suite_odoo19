# O fork sobre `gz_mcp`

Fase 5 · 06/08/2026 · `models/ai_tool_core.py` · upstream: Cybrosys, versão 19.0.2.0.0

Este módulo estende `ai.tool`, de um addon de terceiro, e depende de detalhes **internos** dele. Nada do que está listado abaixo é API pública com garantia de estabilidade — é o interior de um addon que atualiza no ritmo do fornecedor.

Até a Fase 5, essa fragilidade existia apenas como comentário no código. Comentário não falha o build. Agora existe `tests/test_contrato_mcp.py`, que falha.

**Quando um teste de contrato quebrar, não conserte o teste.** É o sinal de que o `gz_mcp` mudou por baixo e que este arquivo precisa ser relido contra a versão nova. O teste quebrado é o aviso chegando na hora certa, em vez de um `AccessError` enigmático em produção.

---

## O que consumimos do upstream

| Símbolo | Assinatura esperada | Como usamos |
|---|---|---|
| `ai.tool` | modelo | `_inherit` |
| `ai.tool.access` | modelo | `_inherit` (liberação em massa) |
| `_execute_builtin` | `(self, parameters)` | sobrescrito; chamamos `super()` |
| `_builtin_search_records` | `(self, model, parameters)` | **substituído por inteiro** |
| `_sanitize_domain` | `(self, domain, model)` | chamado |
| `_check_model_access` | `(self, model_name, operation)` | chamado por `_gz_env` |
| `_user_model` | `(self, model_name)` | chamado por `_gz_env` |
| `_effective_uid` | `(self)` | chamado por `_gz_company` e pelo estorno |
| `_BUILTIN_OPERATION` | dict com as 5 operações | verificado |
| `ai_tool` (decorator) | deriva nome de `__qualname__` | motivo de existirmos |

Além das assinaturas, dependemos de três **comportamentos**:

1. **`_execute_builtin` despacha por `self.name`.** Nossa interceptação acontece antes do `super()` e casa pelo nome da ferramenta. Se o upstream passar a decidir o handler por outra coisa, a interceptação deixa de casar — e o sintoma seria a ferramenta GZ caindo no dispatch genérico, que exige um parâmetro `model` que ela não recebe.
2. **`_effective_uid` lê `mcp_user_id` do contexto.** Na rota MCP o env é do usuário Público e o usuário real vem no contexto. Se a chave mudar, as ferramentas GZ passam a agir como Público — sem erro imediato, com resultado errado.
3. **`_check_model_access` continua sendo o portão de allow-list.** Ver a seção seguinte.

---

## As três divergências, e por que existem

### 1 · `_builtin_search_records` substituído — correção de defeito

O original lê **todos** os campos não-binários do modelo:

```python
safe_fields = [f for f, d in model._fields.items() if d.type != 'binary']
```

Isso inclui os computados de `mail.thread`, `mail.activity`, `rating` e `website.seo`. Calculá-los dispara um flush do ORM que, no contexto da rota MCP, tenta gravar como Público e levanta um `AccessError` cuja mensagem culpa o usuário errado — o texto acusa "Usuário Publico" enquanto o usuário autenticado está correto.

Nossa versão filtra por prefixo e por nome, e aceita um parâmetro `fields` para leitura seletiva. Efeito colateral bem-vindo: em modelos largos como `account.move`, o payload encolhe drasticamente.

Uma diferença sutil vale registro: o original faz `parameters.get('limit', 5)` e o nosso faz `parameters.get('limit') or 5`. Em Odoo, `limit=0` significa *sem limite* — o original o repassaria, o nosso o converte em 5. Preferimos o nosso; um assistente que envie `limit: 0` por engano não arrasta a tabela inteira.

### 2 · `gz_mcp_tool` no lugar de `@ai_tool` — incompatibilidade

O decorator do upstream registra em `AI_TOOL_REGISTRY[func.__qualname__]`, derivando o alvo do nome da **classe Python**. Isso não resolve para modelos Odoo cujo `_name` contém pontos. Nosso decorator mantém um registro paralelo, `_GZ_BUILTIN_TOOLS`, mapeando nome da ferramenta MCP para nome do método.

`test_decorator_original_ainda_deriva_nome_do_qualname` é o gatilho para reavaliar: se o upstream corrigir isso, nosso decorator deixa de ser necessário e o fork encolhe. **Falhar aquele teste é boa notícia.**

### 3 · Interceptação antes do `super()` — e o que ela custa

As ferramentas deste módulo não seguem a assinatura `(model, params)` das built-ins originais; várias nem recebem um modelo. Por isso `_execute_builtin` as trata antes da validação de `model` feita pelo upstream.

**A consequência precisa estar explícita:** o gate automático de allow-list do upstream — aquele `_check_model_access` que ele aplica via `_BUILTIN_OPERATION` antes de despachar — **não roda para as ferramentas GZ**. Elas passam ao largo dele.

O que substitui é disciplina de chamada: cada ferramenta obtém seus modelos por `_gz_env(nome, operacao)`, que chama `_check_model_access` antes de devolver. Conferência feita nesta fase:

| Arquivo | `_gz_env` | `self.env[` direto |
|---|---:|---:|
| `mcp_banco.py` | 10 | 0 |
| `mcp_titulos.py` | 9 | 3 |
| `mcp_fiscal.py` | 16 | 1 |

Os quatro acessos diretos foram inspecionados e são legítimos: três leem ou gravam `ir.config_parameter` e `account.account` com `sudo()` para resolver a conta de encargos (configuração, não dado de negócio), e o quarto instancia `account.move.reversal` com `with_user(self._effective_uid())` **depois** de o gate já ter sido aplicado sobre `account.move` na linha anterior.

A disciplina está sendo seguida. O que faltava era alguém verificar — e é isso que o teste passa a fazer.

---

## Correções feitas nesta fase

**`move_lancar` passou a exigir consentimento.** Posta lançamento contábil. `move_estornar` já exigia; postar tem o mesmo peso e não exigia. Assimetria sem justificativa.

**`configurar_contas` passou a exigir consentimento.** Define a conta de contrapartida de **todos os encargos futuros**. É precisamente a conta cujo erro anterior — juros de fornecedor lançados em "Descontos Incondicionais e Abatimentos" — motivou a decisão de nunca mais adivinhar conta pelo nome. Mudá-la sem confirmação humana reabre aquela porta por outro caminho.

**O critério fixado no teste não é "escreve no banco".** `nfe_lancar` e `ofx_importar` também escrevem, e produzem rascunho e linha de extrato — revisáveis e descartáveis antes de virarem contabilidade. Exigir confirmação neles transformaria o consentimento em clique automático, que é como um controle deixa de controlar. O critério é **efeito não trivialmente reversível**: posta lançamento, concilia, declara à Receita, ou muda configuração que rege lançamentos futuros.

---

## Cobertura

`tests/test_contrato_mcp.py` — 15 casos em quatro grupos:

* **modelos do upstream existem** — 1 caso;
* **assinaturas dos seis métodos consumidos** — 6 casos, por `inspect.signature`;
* **premissas de comportamento** — 4 casos: `mcp_user_id` no contexto, despacho por `self.name`, `_BUILTIN_OPERATION` cobrindo as cinco operações, e o `__qualname__` no decorator original;
* **coerência interna do fork** — 4 casos: todo nome registrado tem método, todo registrado tem record `ai.tool`, todo declarado tem `input_schema`, e toda ferramenta de efeito definitivo exige consentimento.

Os quatro últimos independem do upstream e pegam o erro mais provável no dia a dia: ferramenta escrita em Python e esquecida no XML, ou o contrário.

---

## Procedimento ao atualizar o `gz_mcp`

1. Rodar a suíte antes de subir a versão nova, para ter a linha de base.
2. Atualizar o addon.
3. Rodar de novo. Toda falha em `test_contrato_mcp` é ponto a reler em `ai_tool_core.py`.
4. Se `test_decorator_original_ainda_deriva_nome_do_qualname` falhar, avaliar remover `gz_mcp_tool` — o fork pode encolher.
5. Revisar `_builtin_search_records` do upstream: se passarem a filtrar campos de mixin, nossa substituição pode virar dívida em vez de correção.

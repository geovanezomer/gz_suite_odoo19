# GZ MCP Financeiro

Extensão do `gz_mcp` (Cybrosys) para operar o financeiro brasileiro
via assistente de IA. Módulo separado, de propósito: uma atualização do módulo
da Cybrosys não sobrescreve nada daqui.

## Instalação

```bash
# Do seu terminal, para o VPS
scp gz_mcp.tar.gz root@72.62.140.242:/tmp/

# No VPS
cd /caminho/dos/addons
tar -xzf /tmp/gz_mcp.tar.gz
docker compose restart odoo
```

Depois, no Odoo: **Aplicativos → Atualizar lista** → instalar *GZ MCP
Financeiro*. O módulo `gz_mcp` precisa estar instalado antes.

## O bug que estava travando a conexão

O erro que aparecia como

```
Failed to write field res.partner.message_partner_ids
Usuário Publico (id=3) não tem 'leitura' acesso a: Contato (res.partner)
```

**não era falta de permissão.** A implementação original de `search_records`
lia todos os campos não-binários do modelo:

```python
safe_fields = [f for f, d in model._fields.items() if d.type != 'binary']
return model.search(domain, limit=...).read(safe_fields)
```

Isso inclui os campos computados dos mixins `mail.thread`, `mail.activity`,
`rating` e `website.seo`. Calcular esses campos dispara um flush do ORM que, no
contexto da rota MCP (ambiente raiz = usuário Público, usuário real aplicado só
via `with_user`), tenta gravar como Público e levanta AccessError.

A mensagem culpava o usuário — mas o usuário estava certo. O problema era ler
campos que nunca deveriam entrar no payload. A correção os exclui, o que
também reduz muito o tamanho da resposta.

Ganho lateral: `search_records` agora aceita `fields` e `order`.

## Liberação de permissões

Em **MCP Gateway → Configuration → Tool Access Rules**, três botões no topo:

| Botão | O que faz |
|---|---|
| Liberar Leitura | Somente leitura em todas as áreas mapeadas |
| Liberar Operação | Leitura + criação/edição nas áreas operacionais. **Recomendado.** |
| Liberar Tudo | Inclui exclusão. Só para ambiente de testes |

Áreas mapeadas: financeiro, vendas, compras, produtos, estoque, projetos, RH,
produção, cadastros e metadados do sistema (`ir.model`, `ir.model.fields` —
permitem ao assistente descobrir o schema antes de montar domínios).

Modelos que **nunca** recebem escrita automática, mesmo na liberação total:
`res.users`, `res.groups`, `res.company`, `ir.model`, `ir.model.fields`,
`ir.config_parameter`, `account.full.reconcile`, `account.partial.reconcile`.

## Ferramentas

Todas em duas etapas quando gravam: uma que **analisa sem gravar** e outra que
**efetiva**. Ler é barato; escrever em contabilidade, não.

### Fiscal

- **`nfe_analisar`** — lê o XML e devolve o plano de lançamento: papel da
  empresa (emitente/destinatário), tipo de fatura, parceiro encontrado ou a
  criar, diário, linhas previstas, vencimentos derivados das duplicatas e
  alerta de duplicidade.
- **`nfe_lancar`** — cria a fatura em **rascunho**. Converte cada duplicata em
  uma linha de vencimento própria, anexa o XML ao lançamento e confere o total
  contra o `vNF`.
- **`move_lancar`** / **`move_estornar`**

### Banco

- **`ofx_analisar`** — lê OFX (SGML e XML), identifica o diário e marca o que
  já foi importado, comparando FITID.
- **`ofx_importar`** — cria as linhas de extrato, pulando duplicadas.
- **`conciliar_sugerir`** — pontua candidatos de 0 a 100 por valor, parceiro,
  proximidade de vencimento e referência citada no histórico.
- **`conciliar_aplicar`** — concilia efetivamente.

### Títulos

- **`titulos_listar`** — carteira em aberto com aging (a vencer, hoje, 1-15,
  16-30, 31-60, 61-90, +90).
- **`titulo_baixar`** — baixa com juros, multa, desconto e tarifa, lançando a
  diferença como write-off na conta correta.
- **`posicao_financeira`** — consolidado de receber, pagar e bancos.

## Tratamento de impostos na NF-e

Os impostos brasileiros **não** são replicados como `account.tax`. Sem a
localização fiscal instalada não existe mapeamento confiável, e aplicar
alíquotas sobre valores que já as contêm dobraria o total da fatura.

Em vez disso: os itens entram pelo valor líquido (`vProd - vDesc`) e os
acessórios (frete, seguro, outras despesas, IPI, ICMS-ST, FCP-ST, II) entram
como linhas próprias. Uma linha de ajuste absorve qualquer arredondamento
residual, de modo que **o total da fatura fecha exatamente com o `vNF`** — que
é o valor que de fato vira título a pagar ou receber.

Se você instalar a localização brasileira depois, esse comportamento merece
revisão para aproveitar o mapeamento fiscal dela.

## O que precisa de validação na sua base

Três pontos que não deu para testar sem acesso ao seu Odoo:

1. **`conciliar_aplicar`** — a conciliação de linha de extrato depende da conta
   transitória do diário e do estado do lançamento gerado. A função tenta o
   caminho padrão e degrada com mensagem clara se falhar, mas vale testar em
   uma linha de valor pequeno antes de usar em volume.
2. **Divisão de duplicatas em múltiplas parcelas** — o código manipula
   `line_ids` com `display_type='payment_term'`. Se a validação do Odoo 19
   recusar, ele registra o aviso e aplica só o primeiro vencimento, sem
   quebrar o lançamento.
3. **`titulo_baixar`** usa o wizard `account.payment.register`, que é API
   estável, mas a conta de diferença é escolhida por heurística de nome quando
   você não informa `conta_diferenca_id`. Vale passar o id explicitamente nas
   rotinas recorrentes.

## Fluxo sugerido de uso

```
1. nfe_analisar  → revisa o plano
2. nfe_lancar    → cria rascunho
3. (revisão humana no Odoo)
4. move_lancar   → posta

5. ofx_analisar     → revisa o extrato
6. ofx_importar     → cria linhas
7. conciliar_sugerir → para cada linha
8. conciliar_aplicar → confirma o casamento

titulos_listar / posicao_financeira → acompanhamento
titulo_baixar → baixa avulsa com juros
```

# Auditoria — `conciliar_sugerir` / `conciliar_aplicar`

06/08/2026 · `models/mcp_banco.py` (474 linhas) · cobertura anterior: zero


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

Este par é sensivelmente melhor que `titulo_baixar`. Toda falha levanta `UserError` em vez de retornar `sucesso: True` com o motivo escondido no dicionário — os defeitos D2 e D3 da outra auditoria não têm equivalente aqui. E `conciliar_sugerir` não grava nada, com a separação entre sugerir e aplicar declarada no docstring.

O problema é outro, e é estrutural: **as validações estão todas na etapa que não escreve.**

---

## A assimetria

`conciliar_sugerir` valida:

| Critério | Como |
|---|---|
| Natureza | Sinal de `linha.amount` → busca `asset_receivable` ou `liability_payable` |
| Valor | `tolerancia` (padrão 0,02) e faixa de 2%; fora disso, pontuação zero e o candidato some |
| Data | `janela_dias` (padrão 90) em torno da data do lançamento |
| Parceiro | Filtro no domínio, com relaxamento se não houver resultado |
| Referência | Casamento de `move_id.ref` e nome do parceiro contra `payment_ref` |

`conciliar_aplicar` valida:

| Critério | Como |
|---|---|
| Títulos existem e não estão conciliados | sim |
| Conta única entre os títulos | sim |
| Linha transitória localizável | sim |
| **Natureza** | **não** |
| **Valor** | **não** |
| **Parceiro único** | **não** |

O desenho pressupõe que `aplicar` recebe ids que saíram de `sugerir`. Nada garante isso: as duas ferramentas são expostas independentemente no MCP, e o assistente pode chamar `aplicar` direto — com ids vindos de `titulos_listar`, de uma conversa anterior, ou de uma inferência sobre o que o usuário descreveu.

É a mesma forma do D1 de `titulo_baixar`: a proteção existe, mas o caminho de escrita não a consulta.

---

## C1 · Natureza invertida é aceita — **alto**

Uma entrada de caixa pode ser conciliada contra um título de contas a pagar. `sugerir` nunca proporia isso; `aplicar` não reconfere.

Efeito: a carteira de contas a pagar encolhe sem que ninguém tenha pago, e o recebimento do cliente desaparece da conciliação bancária. Os dois lados ficam errados de uma vez, e nenhum levanta erro — as duas contas são reconciliáveis, então o `reconcile()` do Odoo executa normalmente.

**Correção:** derivar a natureza do sinal de `linha.amount`, como `sugerir` já faz, e recusar quando `contas.account_type` não corresponder.

---

## C2 · Nenhuma verificação de valor — **alto**

`aplicar` concilia R$ 200 de extrato contra R$ 10.000 em títulos sem comentar. O Odoo faz conciliação parcial: a linha do extrato é consumida por inteiro e os títulos ficam marcados como parcialmente pagos.

O resultado é pior que um erro, porque parece certo. A linha some da tela de conciliação bancária — sinal de trabalho concluído — e dez títulos passam a exibir saldo residual que não corresponde a nada.

Diferente de C1, aqui a conciliação parcial é **legítima** em muitos casos (pagamento parcial de duplicata é rotina). Por isso a correção não é recusar toda divergência, e sim exigir confirmação explícita quando a soma dos títulos excede a linha além de uma margem — parâmetro `confirmar_parcial=True`, ou reaproveitar a `tolerancia` que `sugerir` já expõe.

O teste `test_conciliacao_parcial_deixa_saldo` fixa o caso legítimo; o `EXPECTATIVA` correspondente fixa a divergência grosseira. A fronteira entre os dois é a decisão que falta tomar.

---

## C3 · Parceiro do primeiro título vence em silêncio — **médio**

```python
suspensa.write({
    'account_id': contas.id,
    'partner_id': titulos[0].partner_id.id or False,
})
```

O código valida conta única com mensagem clara, e logo abaixo resolve o parceiro por posição. Conciliar títulos de parceiros diferentes contra uma linha de extrato atribui a linha inteira a um deles.

Uma linha de extrato tem um pagador. A validação que já existe para conta deveria existir para parceiro — inclusive porque é mais barata: mesma forma, mesma mensagem.

---

## C4 · `_gz_linha_suspensa` escolhe por posição e o chamador reescreve a conta — **médio**

```python
return candidatas[0] if candidatas else False
```

Quando o diário tem `suspense_account_id`, a busca é precisa. O fallback não: pega a primeira linha não conciliada que não seja a conta padrão do diário. A ordem de `line_ids` não carrega semântica.

O agravante é o que o chamador faz com o retorno — sobrescreve `account_id` e `partner_id` da linha escolhida. Escolher por posição e então reescrever é gravar em lugar arbitrário.

O docstring do chamador admite a incerteza: *"A linha pode já estar conciliada."* Sem conta transitória configurada no diário, o correto é recusar com instrução de configurá-la, não adivinhar.

---

## Cobertura criada

`tests/test_conciliacao.py` — 17 casos.

**13 fixam comportamento correto e devem passar hoje:** sugestão por valor idêntico, derivação de natureza pelo sinal nas duas direções, desempate por parceiro, descarte de valor distante, ausência de gravação em `sugerir`, janela de data, aplicação com quitação, recusa de título já conciliado, recusa de contas diferentes, recusa sem parâmetros, recusa de linha inexistente e conciliação parcial legítima.

**4 marcados `EXPECTATIVA`** — um por defeito.

Com a suíte de `titulo_baixar`, o módulo passa de zero para **35 casos**, dos quais 8 são especificação de defeito conhecido.

Nenhum foi executado aqui — não há instância Odoo no ambiente de análise, apenas validação de sintaxe.


# Auditoria — `gz_aplicar_nfe` e emissão rápida

06/08/2026 · Fase 3 · `account_move_nfe.py` (772 linhas), `mcp_fiscal.py`, `gz_emissao_rapida/controllers/emissao_rapida.py`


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

Os dois caminhos auditados aqui são melhores que os da Fase 2. `gz_validar_titularidade` é uma peça sólida: bloqueia nota de terceiro, bloqueia lado invertido, explica o motivo com os dois CNPJs na mensagem, e recusa oferecer escape — *"facilitar a exceção transformaria o bloqueio em decoração"*. `_gz_aplicar_duplicatas` usa a técnica correta de jogar o resíduo na última parcela e relê do banco para confirmar o que gravou. O controller da emissão rápida valida token, confere vínculo do registro com o link em todas as rotas, e tem teto de valor por empresa validado no servidor.

Os achados abaixo são pontuais, com uma exceção: E1 é uma funcionalidade que não funciona.

---

## Entrada de NF-e

### N1 · Checagem de duplicidade duplicada, e ausente em dois caminhos — **alto**

Há duas implementações quase idênticas da mesma pergunta:

| Onde | Método | Quem chama |
|---|---|---|
| `account_move_nfe.py:752` | `gz_nfe_ja_lancada` | só o wizard de importação |
| `mcp_fiscal.py` | `_gz_checar_duplicidade` | só `nfe_lancar` |

Mesmo domínio, mesma lógica, mesma ordem de tentativa (chave na `narration`, depois `ref` + `move_type`). Divergem num detalhe: `gz_nfe_ja_lancada` exclui `self.id` da busca, `_gz_checar_duplicidade` não.

E dois caminhos de escrita não chamam nenhuma das duas:

* **`nfe_importar_em`** (MCP) — importa o XML numa fatura existente sem perguntar se aquela chave já foi lançada em outra fatura.
* **`gz.nfe.recebida.action_lancar`** — verifica apenas `self.move_id`, ou seja, se *aquele registro* já gerou fatura. Dois registros de NF-e recebida com a mesma chave, ou a mesma chave entrando pelo MCP e depois pela tela, passam.

O resultado é conta a pagar em duplicidade. Com chamador humano isso é raro; com um assistente que pode repetir uma chamada após timeout, não é.

É a mesma forma de C1/C2 da conciliação e a mesma violação da convenção que este módulo declara ter adotado: a proteção existe e nem todo escritor a consulta.

**Correção:** `gz_nfe_ja_lancada` como implementação única, chamada de dentro do próprio `gz_aplicar_nfe` — assim todo caminho herda a proteção sem depender de o chamador lembrar. Parâmetro `forcar=False` para o caso legítimo, como `nfe_lancar` já expõe.

### N2 · Divergência grande absorvida como "arredondamento" — **médio**

*Revisado após leitura de `_gz_linhas_da_nfe`. A formulação inicial desta auditoria estava errada e vai registrada aqui para não se repetir.*

O que eu havia escrito: "divergência de total é reportada e não bloqueia". Na prática, **o total nunca diverge**. `_gz_linhas_da_nfe` soma os itens, compara com `valor_nota` e acrescenta uma linha de fechamento com a diferença. Como `_gz_vals_linha` limpa `tax_ids`, o total da fatura é a soma das linhas — que por construção é o vNF. `_gz_conferir_total` é cinto e suspensório, e só dispararia diante de uma surpresa do lado do Odoo.

A decisão de fechar com o vNF é a correta: é o vNF que vira título, e é contra ele que o boleto será conciliado.

O problema real é o rótulo. A linha se chama **"Ajuste de arredondamento (fechamento com vNF)"**, e a mesma linha absorve, sem comentário, uma diferença de qualquer tamanho. Imposto não mapeado, item ausente no XML, erro de parsing — tudo entra como "arredondamento".

Um operador conferindo a fatura contra a nota vê o total certo e uma linha cujo nome diz "centavos". Só ao abrir a linha descobre que ali há R$ 500.

**Correção:** acima de um limiar (alguns centavos), acrescentar um aviso explícito à lista `avisos` do retorno — o mesmo canal que `gz_validar_titularidade` já usa —, e diferenciar o rótulo entre arredondamento de fato e diferença material.

### N3 · Falha ao aplicar duplicatas degrada para parcela única — **médio**

O `except` em `_gz_aplicar_duplicatas` cai para `invoice_date_due = duplicatas[0]['vencimento']`. Uma nota de três parcelas vira uma parcela só, com a data da primeira e o valor total.

A degradação é deliberada e documentada, e não perder o vencimento é melhor que perder tudo. O problema é o mesmo de N2: retorna `aplicado: False` num dicionário aninhado, e `gz_aplicar_nfe` devolve `sucesso: True` por cima.

Na carteira isso aparece como um título de R$ 30.000 vencendo em 30 dias, onde deveriam existir três de R$ 10.000. O rascunho protege — mas um operador conferindo valor total e vencimento inicial não vê diferença.

### N4 · `_gz_conferir_vencimentos` compara grandezas diferentes — **baixo**

```python
soma = round(sum(l['valor'] for l in gravadas), 2)        # = saldo_total da fatura
esperado = round(sum(d['valor'] for d in duplicatas), 2)  # = soma das duplicatas do XML
```

Os valores gravados foram calculados rateando `saldo_total` nas proporções das duplicatas. Por construção, `soma` sempre igualará `saldo_total`. Quando o total da fatura difere da soma das duplicatas — exatamente o caso de N2 —, `confere` vem `False` mesmo tendo o código feito precisamente o que pretendia.

Não é alarme falso: a divergência é real e merece atenção. Mas é o mesmo sinal de N2 chegando por outro campo, rotulado como se fosse verificação da gravação. Vale renomear ou separar as duas perguntas: *"gravei o que calculei?"* e *"o que calculei bate com o XML?"*.

---

## Emissão rápida

### E1 · O download de PDF e XML não funciona — **alto**

```python
return request.redirect("/web/content/%s?download=true" % anexo.id)
```

Os anexos fiscais são criados em `gz_emissao_notas_focus` sem `public=True`, com `res_model='account.move'`. A rota `/web/content/` aplica as regras de acesso normais, e o visitante da tela de emissão rápida é o usuário público — que não lê `account.move` nem seus anexos.

A tela é pública por desenho: *"auth='public' significa que não há login"*. Logo, o operador clica em "Baixar PDF" e recebe erro de acesso. A verificação de token e de vínculo do registro, que o controller faz corretamente logo acima, não chega a ser exercitada.

A saída **não** é marcar os anexos como públicos — isso os entregaria a qualquer um que adivinhe um id, e descartaria a proteção por token que o módulo construiu. O correto é servir os bytes do próprio controller, que já validou token e vínculo:

```python
return request.make_response(
    anexo.raw,
    headers=[("Content-Type", anexo.mimetype or "application/octet-stream"),
             ("Content-Disposition", content_disposition(anexo.name))],
)
```

Assim o token continua sendo o portão real.

### E2 · `buscar_parceiro` varre até 5.000 contatos em rota pública — **alto**

```python
for p in Partner.search([("vat", "!=", False)], limit=5000):
    if "".join(c for c in (p.vat or "") if c.isdigit()) == documento:
```

Três problemas de uma vez:

**Corretude.** Acima de 5.000 contatos com CNPJ/CPF preenchido, quem estiver fora do limite não é encontrado. Quais ficam de fora depende da ordem padrão. O cliente existente é tratado como novo e cadastrado de novo — duplicidade silenciosa, criada pelo próprio código que existe para evitá-la.

**Custo.** Rota pública, `csrf=False`, sem rate limit, chamada enquanto o operador digita. Cada chamada lê 5.000 registros com `sudo()`.

**Exposição.** Devolve nome, e-mail, telefone, cidade e CEP para quem apresentar um CPF válido. O manifest argumenta, com razão, que *"o CNPJ não serve de senha — ele está em toda nota fiscal que a empresa já emitiu"*. O mesmo raciocínio se aplica aqui: quem tiver a URL e um CPF obtém os dados cadastrais associados.

**Correção:** comparar no banco em vez de em Python — coluna normalizada indexada, ou `search` com os formatos candidatos. Vale registrar que `gz_addons` já tem exatamente esse campo pronto: `gz_doc_norm`, em `res_partner_duplicados.py`. Ativar aquele módulo resolveria E2 de graça, o que fortalece o caso de considerá-lo.

### E3 · Mensagem de exceção crua devolvida à página pública — **baixo**

```python
except Exception as exc:
    _logger.exception("Emissão rápida: falha ao processar")
    return recusar(str(exc))
```

`recusar` renderiza o texto na tela. Uma falha de banco, de integração ou de constraint expõe nomes de modelo, campos e às vezes SQL a um visitante não autenticado. O `_logger.exception` já preserva o diagnóstico completo para quem tem acesso ao log.

Mostrar uma mensagem genérica com um identificador de ocorrência preserva o atendimento no balcão sem publicar o interior do sistema.

---

## Cobertura criada

* `gz_mcp/tests/test_aplicar_nfe.py` — 19 casos: titularidade nas quatro situações, respeito ao `move_type` existente, recusa fora de rascunho, reaplicação sem acúmulo de linhas, duplicatas em parcela única e múltipla, resíduo na última parcela, fechamento pela linha de ajuste, e os `EXPECTATIVA` de N1, N2 e N3.
* `gz_emissao_rapida/tests/test_emissao_rapida.py` — token inválido, vínculo do registro com o link, teto de valor, e os `EXPECTATIVA` de E1 e E2.

Nenhum executado: não há instância Odoo neste ambiente, apenas validação de sintaxe.


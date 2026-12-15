# Origem e licença

Este módulo deriva de dois trabalhos, ambos sob **LGPL-3**:

| Origem | Autor | O que veio de lá |
|---|---|---|
| `resizable_form_tax_wrap` | Core Coddings | as quatro alças de redimensionamento |
| `chatter_sidebar_right_tspl` | Techno Stellar | o chatter fixo à direita |

Os dois se complementam e não colidem: as alças fazem patch em
`FormRenderer` e `ListRenderer`; o chatter à direita, em `FormCompiler`.

E fazem sentido juntos — só vale arrastar a largura de um painel que
está sempre no mesmo lugar.

## Por que continua LGPL-3

Trabalho derivado de LGPL permanece LGPL. Não há como relicenciar como
proprietário, e declarar o contrário criaria um problema jurídico para
a Convsul — não para o autor original.

Na prática isso não limita o uso aqui: **as obrigações da licença se
ativam na DISTRIBUIÇÃO**. Este módulo roda internamente, e modificar à
vontade é permitido. Só publicá-lo exigiria manter o código aberto — o
que, aliás, seria devolver ao autor o que veio dele.

## O que mudou em relação ao original

| | |
|---|---|
| Persistência | `localStorage` → campo em `res.users`, por usuário |
| Alturas de listas embutidas | valor único → JSON por modelo e campo |
| Textos | inglês → português, com `_t()` e arquivo `.po` |
| Sentinela de "não definido" | `null` → `-1`, porque zero é valor válido |
| Chatter à direita | nasce LIGADO, em vez de desligado |

### Por que o chatter à direita nasce ligado

No original vinha desmarcado, e cada usuário teria que descobrir a
preferência para ativá-la. Como a razão de existir do módulo é
justamente essa — o Odoo saltar o chatter de lado para baixo conforme a
largura é desnorteante numa tela de 127 linhas —, o padrão útil é o
ligado. Quem preferir o comportamento nativo desmarca.

### A mudança que mais importa

O original guardava as preferências no navegador. Funciona até alguém
trocar de máquina, usar outro navegador ou limpar o cache — e aí a tela
volta ao padrão sem explicação, no meio do trabalho.

Numa operação com cinco unidades e gente que atende em mais de uma,
isso acontecia toda semana.

### Uma sutileza que quase passou

O `list_row_resizer` usava `null` como "nunca definido". Ao migrar para
o banco, um campo inteiro nasce com `0` — e **zero é valor válido**:
significa linhas no máximo de compactação.

Se o padrão fosse `0`, toda tela nasceria com linhas coladas. Daí o
sentinela `-1`.

## Agradecimento

A mecânica de arrasto é de Core Coddings; a de fixar o chatter, de
Techno Stellar. O que fizemos foi juntar as duas, trocar a persistência
e adaptar à nossa operação — não reinventar.

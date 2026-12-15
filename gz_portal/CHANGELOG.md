# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.5.7.0 — 2026-08-30 (check-in, e a posição na fila removida)

MINOR.

### Acrescentado: check-in pelo celular

Botão no detalhe da consulta, dentro da janela de horário. É a função
que mais tira fila do balcão — o totem exige o associado estar no
equipamento, e quem já está no estacionamento não conseguia avisar.

### REMOVIDO: posição na fila

Implementada na 19.0.5.3.0, retirada no mesmo dia. A decisão de quem
opera:

> "Não precisa mostrar nada. Apenas as informações básicas de
> agendamento que já temos."

E é a leitura certa. Posição cria expectativa que a operação não
controla: a fila anda fora de ordem por preferência legal, e o
associado veria o número SUBIR sem entender.

**Informação que gera pergunta é pior que ausência de informação.**

`gz_posicao_na_fila` continua existindo no modelo — serve ao backend e
a um eventual app, onde o contexto é outro.

---

## 19.0.5.6.0 — 2026-08-30 (contato da unidade que atende)

MINOR — correção de bug de produto.

### O bug

Telefone, WhatsApp e e-mail de suporte viviam em `ir.config_parameter`,
que é **global** — um valor para todo o banco.

São **cinco unidades em cidades diferentes**. O associado de Içara via
o telefone de Forquilhinha, e ligava para lá. O e-mail de suporte dele
caía na caixa da outra unidade.

### A correção, sem campo novo

O convênio já aponta a filial (`convenio_company_id`, "Filial que
Atende") e a empresa já tem telefone e e-mail no `res.partner`. Era só
ligar os dois.

Cascata em três degraus: filial do convênio → empresa do usuário →
parâmetro global. O terceiro existe para que uma instalação que ainda
não preencheu o contato das empresas não perca o telefone que já
funcionava — a migração acontece por preenchimento, não por decreto.

**As demais chaves continuam globais** (`url_avaliacao`,
`horario_atendimento`), porque a decisão de 30/08 diz que podem ser:
*"as configurações podem ser globais, não há problema nisso. Só o
telefone e e-mail de suporte puxar de cada filial."*

### Corrigido no caminho

`gz_portal_contexto` tem assinatura `(self, caminho=None)` — eu havia
escrito `parceiro=None`, e o `super()` com argumento nomeado errado
levantaria `TypeError` em toda página do portal.

---

## 19.0.5.5.0 — 2026-08-30 (Tratamentos no portal)

MINOR: seção nova.

### O que resolve

O orçamento de R$ 800 era visto na cadeira, numa tela que o dentista
virava. O paciente saía sem como conferir em casa ou falar com a
família.

E desde a Fase 1 o plano mostra **quanto o convênio absorve** — o
argumento mais forte do programa, que existia só naqueles trinta
segundos.

### SÓ PARA VER — e é a decisão

**Não há botão de aprovar**, deliberadamente. Decidido em 30/08/2026: o
paciente aprova na cadeira, junto com o profissional, no momento em que
decidem o que fazer.

Aprovar à distância um plano que não foi explicado é pior que não
aprovar.

Rascunho fica de fora: é trabalho em andamento do profissional.

---

## 19.0.5.4.0 — 2026-08-30 (Minhas medidas)

MINOR: seção nova.

### O que mostra

Peso, altura e IMC aferidos na triagem, com a medida mais recente em
destaque e o histórico abaixo. Do titular e dos dependentes — quem
acompanha o peso do filho é o pai.

### O que NÃO mostra, e é a decisão

Pressão, saturação e frequência ficam **fora**. São leitura clínica, e
sem contexto assustam mais que informam: o associado que vê "PA 145/92"
no celular liga para a recepção às 22h.

É o mesmo raciocínio que o endpoint `/documentos` já documentava para
diagnóstico e evolução.

Quem nunca foi aferido não aparece — linha vazia por dependente seria
ruído.

---

## 19.0.5.3.0 — 2026-08-30 (posição na fila)

MINOR.

### O que resolve

Metade da ansiedade da sala de espera é não saber quanto falta. O
portal sabia que a consulta estava em `sala_espera` e nada mais.

Agora mostra **quantas pessoas estão na frente** e a posição, acima dos
dados da consulta — quando o associado já está na clínica, é a única
informação que ele quer.

### Duas decisões

**Conta pela MESMA ordem da fila**, não por hora de chegada. Se a
triagem priorizou alguém por risco clínico, o associado vê o número
real — não um que o sistema não vai cumprir e o faria ver a posição
subir.

**Não mostra tempo estimado.** A fila anda fora de ordem
(preferencial, risco), e prometer horário que não se cumpre é pior que
não prometer nada.

---

## 19.0.5.2.0 — 2026-08-30 (quem está na UC)

MINOR.

### Corrigido

"Meu plano" contava `parceiro.child_ids` e mostrava **R$ 36** com dois
na UC. A família passa a vir de `gz_mensalidade_da_familia` — a mesma
fonte que a cobrança e a competência usam.

### Acrescentado

Bloco **"Quem está na sua UC"**: cada pessoa com titularidade, número da
UC, validade e o valor que paga, mais o total.

O total sozinho não responde "por que R$ 72?" — e é essa pergunta que
chega na recepção. Com a lista, o associado confere sem ligar.

---

## 19.0.5.1.1 — 2026-08-30

PATCH — achado da auditoria de integração.

### Corrigido

`/my/dados` carregava **todas as empresas** com `sudo()` e o template
não as usava. Sobra de quando a tela teria um seletor de unidade
preferida, que nunca chegou a existir.

Não era vazamento visível — o dado não era exibido —, mas ia para o
contexto do QWeb numa rota de portal, e consulta com `sudo()` que
ninguém consome é a definição de superfície desnecessária.

---

## 19.0.5.1.0 — 2026-08-30 (Fase 2: o associado vê o que foi feito)

MINOR.

### O que resolve

O portal mostrava a fatura em Financeiro e o associado não sabia **do
que** era. E não via o outro lado da conta: quanto o convênio absorveu.

Sem esse número o portal mostra "R$ 35" e o programa parece cobrança;
com ele mostra "R$ 35, o convênio cobriu R$ 65" e a mensalidade passa a
fazer sentido. O valor já estava gravado por linha desde a Fase 1 —
faltava mostrá-lo.

### Onde aparece

- **Detalhe da consulta** — lista dos procedimentos com preço
  particular, valor do associado e o que o convênio cobriu, mais o
  rodapé com o total. Por **herança** do template do `gz_clinica`, que
  já entra na casca pelo `portal_layout`: duas telas divergiriam na
  primeira alteração.
- **Histórico de consultas** — o valor pago na linha. É onde a pessoa
  procura ao conferir uma cobrança; obrigá-la a abrir consulta por
  consulta é o que gera a ligação.
- **Financeiro** — quanto o convênio cobriu **no ano**, com a contagem
  de atendimentos. É o número que sustenta a renovação.

### Detalhes que decidem a leitura

"Incluído no seu plano" e "Sem custo", não "R$ 0,00" — são frases
diferentes. A economia sai em verde e o valor a pagar em neutro: a cor
carrega a leitura, não o tamanho.

Bloco sem benefício **some**. "Você economizou R$ 0" seria ruído, e a
tela mentiria por otimismo.

### Implementação

`_read_group` com `groupby=[]` para o total do ano — carregar centenas
de atendimentos para exibir um número seria consulta por registro na
tela mais aberta do portal. Assinatura conferida contra o uso em
`clube_sorteio` e `frequencia`.

### Testes

`TestValoresNoPortal` — 6 casos, incluindo o bloco sumindo sem
benefício e "incluído" não virando zero.

---

## 19.0.5.0.1 — 2026-08-30

PATCH — corrige erro que impedia a base de subir.

### Corrigido

`gz.clinica.notificacao.regra_id` era um `Many2one` para
`gz.clinica.whatsapp.rule` — modelo do `gz_clinica_whatsapp`, do qual
este módulo NÃO depende, de propósito: o portal do paciente não deve
exigir régua, fila e provedor de mensagem.

`AssertionError: Field ... with unknown comodel_name`, e o registry
inteiro para. Não degrada, não avisa.

O irônico é que eu havia argumentado para não acoplar os dois módulos e
criado o `gz_portal_whatsapp` como ponte por causa disso — e deixei o
acoplamento passar num campo.

Virou `regra_ref` (Char), guardando o `display_name`. O vínculo forte
pertence à ponte, que depende dos dois lados.

---

## 19.0.5.0.0 — 2026-08-30 (fim dos mockups)

**MAJOR**: nenhuma seção do portal é mockup.

### Descontos

Lê `gz.clinica.parceiro.desconto`, filtrado por convênio e unidade.
Mostra nome, categoria, benefício, endereço, telefone e observação, com
botão **Obter localização** — que só aparece quando HÁ endereço: botão
de mapa que abre busca vazia é pior que botão nenhum.

O texto diz que a clínica não intermedeia. O desconto é dado pelo
parceiro, nas condições dele.

### Sorteio

O número da sorte vem do sorteio aberto; os apurados aparecem com o
número sorteado, e o do associado é marcado quando bate.

### Meu plano

O botão "Quero este plano" continua levando ao suporte — a troca
automática espera as regras de carência (subir na hora, descer no
próximo ciclo), que serão configuráveis.

### Corrigido

`p.partner_id.mobile` no template de parceiros. `mobile` foi removido
do `res.partner` no Odoo 19 e derruba a página com 500 — o mesmo erro
que quebrou `/my/dados` horas antes, cometido de novo. A varredura de
campos contra o `_fields` pegou.

---

## 19.0.4.3.0 — 2026-08-30 (suporte por e-mail)

MINOR: parâmetro novo, seção deixou de ser mockup.

### A decisão, e por que ela é de operação

Chegamos a desenhar `gz.clinica.chamado` com `mail.thread`,
`portal.mixin`, responsável e atividade — conversa completa dentro do
portal, com a mensagem caindo na Inbox do Discuss da recepcionista.

**Descartado.** Chamado com conversa exige alguém com a atribuição de
responder. Numa clínica de cinco funcionários essa pessoa não existe, e
caixa de entrada que ninguém lê é pior que não ter caixa: o associado
escreve, espera, e a confiança no portal cai junto.

E-mail vai para onde a recepção **já** olha todo dia. Não precisa
aprender tela nova nem lembrar de abrir um menu.

**O que se perde, e é honesto dizer:** o associado não vê histórico nem
responde pelo portal. A conversa continua por e-mail ou WhatsApp, que é
onde ela já acontecia. O portal deixa de fingir que é canal de
atendimento e passa a ser o formulário que leva ao canal de verdade.

### Detalhes que decidem se funciona

- **`reply_to` no associado.** A recepção responde no próprio cliente
  de e-mail e a resposta chega nele. Sem isso teria que copiar o
  endereço à mão — e é aí que a resposta deixa de acontecer.
- **Destino vazio RECUSA o envio** e avisa. "Enviado" na tela sem
  destino configurado seria mentira: a mensagem se perderia em silêncio
  e o associado esperaria resposta que ninguém leu.
- **Cópia no chatter do paciente.** O e-mail vive na caixa de alguém; o
  prontuário é onde a clínica procura depois.
- O texto da tela diz que **a resposta não vem pelo portal**. Prometer
  canal que não existe é o que gera a segunda mensagem, irritada.

### Parâmetro

`gz_portal.suporte_email` substitui `gz_portal.suporte_user_id`.

---

## 19.0.4.2.0 — 2026-08-30 (notificações como o WhatsApp)

MINOR.

### Alterado

- **Lista de 10**, não de 100. A lista existe para ver o que se perdeu,
  não para consultar histórico — quem quer mais tem a conversa do
  WhatsApp, onde a mensagem chegou primeiro.
- **Não vista em NEGRITO**, vista em peso normal. É o padrão que a
  pessoa já conhece de e-mail e de WhatsApp: não precisa de legenda, e
  os olhos pegam o peso antes da cor. O cabeçalho diz "N nova(s) de M",
  contado ANTES de marcar como lida.
- **Expurgo por IDADE, lida ou não.** Noventa dias e some.

  A versão anterior poupava as não lidas, com o argumento de que "aviso
  que ninguém viu precisa continuar visível". O argumento não vale para
  este conteúdo: a notificação espelha o WhatsApp, que o paciente
  recebeu de qualquer forma. Lembrete de consulta de três meses não
  vira útil por não ter sido aberto — vira lixo que empurra o recente
  para baixo.

  O registro de que a mensagem FOI ENVIADA continua em
  `gz.clinica.whatsapp.message`, com `sent_at` e id do provedor. Esta
  tabela é a cópia de leitura.

---

## 19.0.4.1.0 — 2026-08-30 (Meu plano deixou de ser mockup)

MINOR.

### Corrigido

A seção lê os convênios reais: mensalidade, benefícios com destaque,
tabela de coparticipação por procedimento e a conta de quanto o
associado paga hoje.

Só entram no comparativo os convênios com mensalidade — convênio de
terceiro (Unimed) não é produto da clínica.

**A conta aparece mesmo quando desfavorece a troca.** Quem descobre o
valor só no checkout não volta.

### Aviso legal em destaque

Acima de tudo, com borda âmbar. A decisão federal sobre cartões de
desconto exige alerta EXPRESSO de que não é plano de saúde — nota de
rodapé em cinza é justamente o que a empresa processada fazia.

Some quando não configurado: texto jurídico é do convênio, não do
módulo.

### Coparticipações antes de marcar

A lista de procedimentos com valor aparece em "Meu plano", não só na
recepção. Valor que surpreende na hora de pagar é o que gera
reclamação.

---

## 19.0.4.0.0 — 2026-08-30 (Fase 1: notificações)

**MAJOR**: modelo novo, ACL e record rules.

### O que resolve

A clínica falava com o paciente por WhatsApp; o portal não falava nada.
Quem entrava não sabia se a receita saiu, se o resultado do exame ficou
pronto, se a fatura venceu — descobria pelo WhatsApp, ou não descobria.

### `gz.clinica.notificacao`

Mensagem de **via única**. Notificação não é conversa: o paciente lê,
clica e resolve. Resposta tem lugar próprio — o chamado de suporte,
onde há responsável e prazo. Misturar criaria uma caixa de entrada que
ninguém do outro lado se compromete a ler.

**Imutável depois de criada**, no padrão de `gz.clinica.acesso.log`.
Numa reclamação, a pergunta é o que foi comunicado e quando — e
notificação editável não responde isso. Só `estado` e `lida_em` mudam.

**Não repete.** A constraint de unicidade é a defesa contra o cron que
roda de hora em hora; `gz_notificar` devolve vazio em vez de levantar,
porque duplicata não é erro que justifique derrubar quem chamou.

### De onde nasce

| Evento | Quando |
|---|---|
| Receita, atestado | na criação |
| Resultado de exame | quando o estado vira `resultado_disponivel` — não no pedido, que o paciente já tem na mão |
| Fatura vencida | por cron: vencimento não é evento que alguém grava, é data que passa |

**Falha ao notificar nunca derruba quem chamou.** O médico não pode
deixar de emitir a receita por um problema do portal.

### Portal

Sino na barra com contador, `/my/notificacoes`, e marcação como lida ao
ABRIR a lista — exigir clique em cada uma faria o contador ficar alto
para sempre.

### Segurança

Record rule por família (titular + `child_ids`), o mesmo domínio de
`_gz_dominio_consultas`. Sem ela, `perm_read` para o grupo portal daria
acesso à tabela inteira — e notificação carrega nome de exame e motivo
de fatura vencida.

### O que ficou para a ponte

A régua do `gz_clinica_whatsapp` (lembrete, confirmação,
pós-atendimento) ainda não gera notificação: ela vive noutro módulo, e
o `gz_portal` não depende dele. Vai num módulo-ponte, no padrão do
`gz_clinica_comissao` — acrescentar a dependência faria o portal exigir
o WhatsApp.

### Testes

`TestNotificacoes` — 12 casos: imutabilidade como admin, sem duplicata,
`lida_em` não reescrito, exame avisando só no resultado, falha ao
notificar não impedindo a receita, aviso de terceiro devolvendo 404, e
expurgo não apagando não lida.

---

## 19.0.3.1.0 — 2026-08-30 (Fase 7: avaliação)

MINOR: telas e rotas novas.

### Corrigido — e o erro era meu

O docstring de `_gz_avisos` afirmava que **"não há modelo de avaliação
na base"**, e usava isso para justificar a ausência do item que o
mockup mostrava.

Era falso. `gz.clinica.consulta.gz_registrar_avaliacao` existe desde
sempre, com NPS por faixa (promotor/neutro/detrator), alerta automático
de detrator criando tarefa de retorno, e `test_avaliacao.py` com onze
casos.

O erro não foi omitir — foi **justificar a omissão com uma afirmação
falsa**, gravada no código como se fosse decisão pensada. Quem lesse
depois acreditaria e não iria procurar.

### Acrescentado

- Aviso no "Precisa de você" para atendimento concluído sem nota. Um por
  vez, o mais recente, janela de 30 dias — seis avaliações pendentes é
  uma fila que ninguém responde.
- `/my/consulta/<id>/avaliar` e `/avaliar/enviar`.
- Escala 0–10, e não estrelas de 1 a 5: converter faria o número do
  relatório deixar de ser o que o paciente marcou.
- **Promotor vai para o Google; detrator vai para o Suporte.** Não é
  truque — é atender antes de expor. Quem teve problema precisa que
  alguém resolva; o alerta de detrator do gz_clinica já criou a tarefa.

**Nada foi reimplementado.** Validação da faixa, cálculo do NPS e alerta
continuam no gz_clinica; o portal apresenta e chama.

### Testes

`TestAvaliacaoPortal` — 9 casos, incluindo consulta de outro paciente
negada e nota fora da faixa não gravando.

---

## 19.0.3.0.0 — 2026-08-30

**MAJOR**: a casca passa a envolver TODA tela do portal, inclusive as
que não são deste módulo.

### O buraco

O gz_portal reescreveu nove telas. Seis do gz_clinica ficaram no portal
antigo — **agendar**, detalhe da consulta, reagendar, dependentes,
voucher — mais as do próprio Odoo (`/my/invoices`).

Quem clicava em "Marcar consulta" saía do portal novo e caía no antigo:
sem lateral, sem tema, sem navegação. Meio portal é pior que portal
nenhum, porque a pessoa não entende o que aconteceu.

### A correção

As catorze telas passam por `portal.portal_layout`. Herdando ele UMA
vez, todas entram na casca — e o miolo continua o do gz_clinica, com as
regras de horário, limite de reagendamento e vínculo de dependente que
já estão testadas lá.

Reescrever as seis daria duas implementações da mesma tela, que
divergem na primeira alteração — e a versão bonita passaria a mostrar
regra velha.

O `xpath` é no `#wrap.o_portal_wrap`, conferido no fonte do módulo
`portal` desta versão. Preserva breadcrumb, `my_details` e
`side_content`: nada do comportamento nativo se perde.

### Como

- **`res.users.gz_portal_contexto()`** — o contexto da casca saiu do
  controller e virou método de modelo, porque template não chama
  controller. Falha SEM derrubar a página: erro na lateral não pode
  quebrar `/my/invoices`, que existia antes do portal.
- **`_gz_secao_do_caminho`** acende o item certo da lateral a partir da
  URL. Prefixo mais longo vence, para `/my/documentos` (seção) não ser
  capturado por `/my/documento` (download).
- **Lateral e barra viraram templates próprios**, usados pela casca e
  pelo wrapper. Duplicados, divergiriam entre "agendar" e "consultas".
- **Fontes no `<head>` de todo o portal**, com `t-if="is_portal"` — o
  site público mantém a tipografia dele.
- **CSS de encaixe** para o miolo Bootstrap das telas nativas. Só o
  encaixe: redesenhar `.btn` e `.form-control` afetaria o site público
  e o backend, que compartilham as classes.

### Nota sobre "chamar a API"

A proposta original era o portal consumir os endpoints do `api_v1`.
Chamar HTTP de dentro do próprio Odoo é o que aquele arquivo chama de
"custo de rede sem ganho", e exigiria o fluxo de token que existe para
o app, não para sessão de portal. O que integra de verdade é
reaproveitar os métodos de MODELO — que é o que este módulo faz ao
herdar o controller do gz_clinica.

### Testes

`TestCascaEmTodaTela` — as telas alheias vêm na casca, a lateral acende
a seção certa em dez caminhos, e o contexto falha sem derrubar a página.

---

## 19.0.2.1.1 — 2026-08-30

PATCH — corrige 500 na tela de perfil.

### Corrigido

- **`/my/dados` estourava com `AttributeError: 'res.partner' object has
  no attribute 'mobile'`.** O campo `mobile` foi REMOVIDO do
  `res.partner` no Odoo 19; o template o lia direto.

  QWeb não degrada nesse caso: campo inexistente derruba a página
  inteira com 500 — na cara do paciente, não num log. O campo do
  formulário passou a ser `phone`.

  O `/my/dados/salvar` do gz_clinica ainda aceita "mobile" na lista de
  campos, e ali é inofensivo: ele só monta o dicionário com as chaves
  que vierem no formulário, e este não manda mais.

### Acrescentado

- `TestCamposDoTemplate` — confere que TODO campo lido no QWeb existe no
  modelo, direto no `_fields`.

  O teste de rota já existente pegaria este caso, mas só porque a seção
  "perfil" está na lista. Campo suposto numa ramificação condicional do
  template passaria por ele — este confere os nomes sem depender de o
  dado de teste percorrer aquele ramo.

---

## 19.0.2.1.0 — 2026-08-30

MINOR: rotas de entrada.

### Acrescentado

- **`/painel_clinica`**, com os apelidos `/portal` e `/paciente`.

  `/my` é o caminho do framework e não significa nada para um paciente.
  `convsul.com.br/painel_clinica` é o que se manda no WhatsApp, se
  imprime na ficha e se fala no telefone.

  `auth="public"`: quem chega por link normalmente não tem sessão, e a
  rota o manda ao login **com `redirect` de volta** — sem isso a pessoa
  entra e cai numa página em branco, que é onde ela desiste.

  É redirecionamento, não uma segunda tela: duas implementações da
  mesma coisa divergem na primeira alteração, e a URL bonita passaria a
  mostrar a versão velha.

### Decisão registrada: o login continua como está

A alternativa considerada era mandar todo NÃO-administrador para o
portal ao entrar. Recusada: "não administrador" inclui recepcionista,
médico e financeiro — internos que precisam do backend para trabalhar.

O Odoo já separa por GRUPO, que é o critério certo: portal vai para
`/my`, interno vai para o backend. E `_login_redirect` é do módulo
`web`, valendo para todo mundo que loga, inclusive suporte remoto e
integrações — sobrescrevê-lo por uma conveniência de portal quebraria
de um jeito difícil de diagnosticar.

---

## 19.0.2.0.0 — 2026-08-29 (portal do associado)

**MAJOR**: a tela inteira mudou. As rotas `/my/consultas`, `/my/pontos`
e `/my/dados` do gz_clinica passam a renderizar a casca nova; as ações
(confirmar, reagendar, cancelar, salvar, resgatar) continuam as dele.

### O desenho

Casca própria — lateral colapsável, barra superior, tema claro/escuro —
por dentro do `website.layout` com `no_header`/`no_footer`. Mantém
`auth="user"`, record rules, CSRF e sessão; troca só o corpo. A razão
de NÃO sair do framework está no docstring do controller e no
`api_v1.py`: o que ele faz custaria mais para reescrever do que a
liberdade vale.

Cada seção é uma ROTA, não uma aba por JS: "voltar" funciona, o link
de uma seção pode ser mandado por WhatsApp, e o `auth` se aplica a
cada uma.

### O que é real

Início (próxima consulta, avisos de fatura vencida, carteirinha
vencendo e presença a confirmar), Consultas, Documentos (com download
em PDF pelos relatórios do gz_clinica, guarda de domínio ANTES do
sudo), Financeiro (faturas do titular e dependentes, pagar e recibo
pelo portal nativo), Indicações (saldo e lista), Perfil (salvar pelo
gz_clinica), e o formulário de Suporte (grava no chatter e cria
atividade).

### O que é mockup — e está marcado como tal, na tela

Meu plano (não há modelo de plano), Descontos (não há modelo de
parceiro), número da sorte e premiações, lista de chamados. Cada um com
selo visível. Dado inventado sem selo engana quem testa.

### Parâmetros (`ir.config_parameter`)

`gz_portal.url_avaliacao` (o item "Avaliação" some se vazio),
`gz_portal.whatsapp_recepcao`, `gz_portal.telefone_recepcao`,
`gz_portal.horario_atendimento`, `gz_portal.suporte_user_id`.

### Testes

`tests/test_portal_paciente.py` — 11 casos: toda rota exige sessão e
responde com ela; documento de OUTRO paciente não é servido; documento
de dependente é; seção mockup diz que é mockup; chamado vai para o
chatter.

---

## 19.0.1.1.0 — 2026-08-29 (I1 fechado em código)

MINOR: as rotas do `home` deixaram de ser escritas à mão.

### Alterado

- **`_GZ_ROTAS_HOME` lê a lista da classe base** em tempo de import, com
  `['/my', '/my/home']` como reserva.

  A correção anterior escrevia os dois caminhos à mão — o que resolve
  hoje e congela uma lista que pertence ao módulo `portal`. Se um
  upgrade do Odoo acrescentar um terceiro caminho, ele sumiria de novo
  pelo mesmo motivo, e ninguém ligaria uma coisa à outra.

  E era isso que fazia a auditoria mandar conferir o fonte do container
  à mão. Pergunta que depende de alguém lembrar de perguntar é pendência
  disfarçada de procedimento: agora o código lê, e um teste confere.

---

## 19.0.1.0.6 — 2026-08-29 (parte D)

PATCH.

### Corrigido

- **A rota `/my` sobrescrevia a nativa e provavelmente derrubava
  `/my/home` (A4).** No `_generate_routing_rules` do Odoo, o `routes` da
  classe derivada SUBSTITUI o da base — não acumula. O menu "Minha
  conta" do site aponta para `/my/home`, então o sintoma seria 404 na
  página inicial do portal do paciente, descoberto por ele.

  Agora declara os dois caminhos, o que é seguro nos dois cenários: se a
  base tiver apenas `/my`, o `/my/home` a mais responde o mesmo.

  **PENDENTE DE CONFIRMAÇÃO** contra o fonte da versão instalada —
  rodar `diagnostico-pendencias.sh` (item I1).

---

## 19.0.1.0.5 — estado em 29/08/2026

Primeira entrada. O `VERSIONAMENTO.md` §4 exige `CHANGELOG.md` por
módulo desde a Fase 0, e nenhum dos 24 módulos tinha o arquivo — a
auditoria de 29/08/2026 registrou isso como pendência.

O histórico anterior a esta data não é reconstituído: a versão instalada
no banco governa a execução de migrações, e inventar entradas passadas
daria a impressão de um registro que não existiu. A política vale **a
partir daqui**.

Sem alterações nesta data. **Pendência conhecida:** a rota
`/my` sobrescreve a nativa e pode derrubar `/my/home` — depende de
conferir `_generate_routing_rules` no container. Sem testes.

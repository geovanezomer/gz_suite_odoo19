# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.3.15.0 — 2026-11-12 (pacote B3: UX-7)

MINOR. Sem migração.
- **UX-7 — os tokens do visual teal vêm da fonte única** `gz_base/static/src/css/tokens_convsul.css`
  (`<link>` no `layout_base`, antes do `emissao.css`); o bloco `:root` copiado saiu do
  `emissao.css`. Zero diferença de cor: os 18 valores antigos são conferidos contra a fonte em
  `gz_base/tests/test_b3_tokens.py`. `gz_base` entra no `depends` (já instalado em toda base).
  A guarda `test_pacote_0811n.py::test_visual_por_variaveis_e_alvos` passa a conferir o valor na
  fonte do gz_base e o `<link>` no layout.

## 19.0.3.14.0 — 2026-11-12 (pacote 0811p: cancelar com NFS-e em emissão; formas antes da fatura)

MINOR (recusas novas, antes de lançar). Sem migração.

- **FIX-4 (P1) — cancelar com a NFS-e "em emissão" não grava pela metade.** `gz_cancelar`
  desfazia os pagamentos PRIMEIRO e só depois esbarrava na trava da fatura (`button_draft` do
  `gz_emissao_notas_focus` recusa `pending`); a rota pública captura o `UserError` e a transação
  comitava pagamento cancelado com fatura em aberto e atendimento ativo. Agora a NFS-e `pending`
  recusa antes de mexer ("aguarde o retorno… nada foi alterado") — também no backoffice
  (`ignorar_prazo` só atravessa a trava do dia) —, a tela do dia não oferece o botão nesse estado
  (`gz_pode_cancelar`), e o desfazer (`_gz_desfazer_financeiro`) roda num savepoint: qualquer
  recusa no meio volta o pagamento. Cópia de `gz_emissao_notas` 20.0.3.2.0 BUG-01. Testes
  `test_pacote_0811p.py::TestCancelarComNotaEmEmissao`.
- **FIX-5 (P1) — forma de pagamento recusada não deixa fatura órfã.** A soma das formas e os
  diários eram conferidos em `_registrar_pagamento`, DEPOIS de a fatura ser lançada; a recusa
  deixava a fatura em aberto (o paciente "devia" o que pagou) e o envio corrigido criava a
  segunda. Agora `_gz_conferir_formas` confere antes de criar parceiro e fatura, e parceiro,
  fatura e pagamento correm num savepoint (falha no meio desfaz os três; fica o registro "erro").
  A chave por envio do 0811n continua valendo. Cópia de BUG-02 (sem a mensagem nova do
  `_formas_do_post`: extras acima do total já caem na conferência de soma, antes da fatura).
  Testes `test_pacote_0811p.py::TestFormasAntesDaFatura`.
- FIX-1: teste `TestReservaFiscalNaRotina` — a rotina de pendentes com a fatura já gravada não cai
  mais em `SerializationFailure` (a correção é do `gz_emissao_notas_focus` 19.0.18.10.0).

## 19.0.3.13.0 — 2026-11-11 (pacote 0811n: um envio só, retentativa com teto, reais, visual)

MINOR. Sem migração (campos novos com padrão; o índice único só vale para chave preenchida).

- **FIN-6 / UIX-02 — o duplo toque não cobra nem emite duas vezes.** O formulário leva uma chave
  por envio (campo oculto `chave`, nova a cada formulário aberto ou devolvido); `gz_processar`
  devolve o MESMO atendimento para a mesma chave do mesmo canal (`chave_envio`, índice único
  parcial `(link_id, chave_envio)`); dois toques simultâneos: o segundo espera o primeiro e recebe
  o resultado dele. No navegador, o botão desliga e diz "Emitindo…" no envio. Sem chave (MCP,
  script), como antes.
- **ENG-04 / FIN-11 — a retentativa não estagna.** Cada tentativa automática conta
  (`tentativas`); no teto (5) a rotina para e a mensagem diz "corrija o motivo e use Reemitir". A
  fila começa pelas menos tentadas (`order="tentativas, id"`), não pelas mais antigas.
- **UIX-07 — dinheiro em reais.** Teto do canal, últimas emissões, valor pago, a tela do dia e o
  resumo das formas no recibo saem "R$ 1.500,00" (antes "R$ 1500.00"); `numero_br`/`reais` em
  `gz_valor_extenso.py`, a mesma conta que o recibo já fazia.
- **Visual único / UIX-04/05** — teal/Montserrat da Gestão de Contratos por variáveis CSS (`--cv-*`,
  valores copiados de `area.css`; fontes no próprio módulo); rótulos ligados aos campos (`for`/`id`,
  `aria-label` nos campos da divisão e no motivo do cancelamento); rótulos de 14 px; alvos de 44 px
  e foco visível.

## 19.0.3.12.0 — 2026-11-11 (A3: o valor lido de um jeito só)

MINOR. "1.500" sem vírgula era R$ 1.500,00 no aviso de teto da tela e R$ 1,50 no servidor (e na
nota). Agora a tela e o servidor usam a mesma regra (`EmissaoRapida._ler_valor` e
`gzEmissaoReais.centavos` no JS): com vírgula, pontos de milhar; um ponto seguido de 3 algarismos e
sem vírgula é ambíguo e volta ao formulário com a pergunta ("R$ 1.500,00 ou R$ 1,50?"), no total e
nas linhas da divisão (antes, a linha ilegível era ignorada e a primeira forma levava tudo). Mais de
2 casas depois da vírgula também volta. Sem migração.

## 19.0.3.11.0 — 2026-10-22 (FW1: modo restrito do WhatsApp)

MINOR. FW1 — a entrega do documento pelo WhatsApp lê a chave global `gz_whatsapp.modo_envio`: no
restrito (ou sem a chave) vai só por e-mail, e a "Entrega ao cliente" diz por quê. A rotina não tem
mais `active` no XML. Sem migração.

## 19.0.3.0.0 — 2026-09-01

MAJOR. `situacao` ganhou o valor `cancelado` — código que enumere as
situações precisa saber.

### Acrescentado

- **Pagamento dividido.** Até três formas por atendimento, modelo
  `gz.emissao.pagamento`, um `account.payment` por forma no diário dela.
  A primeira forma leva o resto, que é como a recepção fala. Soma
  conferida no navegador e no servidor, em centavos inteiros — somar
  0.1 + 0.2 em ponto flutuante daria 0.30000000000000004 e o operador
  veria "faltam R$ 0,00" com o botão recusando.
- **Entrega ao cliente.** Os campos `enviar_email` e `enviar_whatsapp`
  só registravam intenção; não havia código de envio no módulo. Agora é
  padrão: havendo e-mail vai e-mail, WhatsApp ativo e telefone vai
  WhatsApp, ambos com o PDF anexado. Anexo e não link, porque link de
  rota pública no WhatsApp de um paciente é o token saindo do balcão.
  Falha de envio não derruba o atendimento e fica gravada em
  `envio_status`.
- **Cancelamento pela recepção.** Próprio canal, próprio dia, motivo de
  no mínimo dez caracteres. Nada é apagado: pagamento vai para
  `action_cancel`, fatura com nota autorizada para `_reverse_moves`,
  fatura sem nota para `button_cancel`.
- **Tela do dia** (`/emitir/<token>/dia`) com segunda via de recibo e
  NFS-e, cancelamento e fechamento de turno por forma de pagamento.
  Cancelado fica fora do total e visível na lista.
- **Cron de retentativa** das notas pendentes, a cada 30 minutos, com
  carência de 15 para não duplicar emissão em processamento.
- **Aviso de nota válida em atendimento cancelado**, fixo na tela do
  dia enquanto a pendência existir.

### Corrigido

- A conversão de valor do formulário era feita em dois lugares com
  regras diferentes. "1.00" viraria 100 num e 1 no outro, e a soma das
  formas jamais fecharia com o total.
- Removida a leitura de `post.get("whatsapp")`, órfã desde que o envio
  deixou de ser opcional.

### Fora de escopo por decisão

- Pedido de liberação para valores acima do limite.
- Lista de pendências fiscais no backoffice: o aviso na tela do dia
  resolve no volume atual.

---

## 19.0.2.3.0 — 2026-08-31

MINOR. O recibo passa a ser documento.

### Acrescentado

- `views/gz_emissao_recibo.xml` reescrito e **carregado**: relatório QWeb
  (`action_report_recibo`) com paperformat próprio, mais a página
  imprimível servida pela rota pública. Os dois compartilham o template
  `recibo_corpo`, para que o documento não saia diferente conforme o
  botão apertado.
- `models/gz_valor_extenso.py`: valor por extenso em português, função
  pura, sem dependência externa. É o que dá ao recibo função de prova —
  algarismo se adultera com uma canetada, extenso não.
- Rotas `/emitir/<token>/recibo/<id>` e `/emitir/<token>/recibo/<id>/pdf`,
  ambas conferindo o vínculo registro→link antes de servir qualquer
  coisa. O recibo traz nome e CPF do tomador; sem a conferência, trocar
  o número na URL entregaria o dado do atendimento alheio.
- Botão **Imprimir Recibo** no formulário do backoffice, para a segunda
  via que o cliente pede depois de perder o papel.
- Campos derivados `valor_extenso`, `data_local` e `numero_documento`.
- `tests/test_recibo.py`: 14 testes cobrindo o extenso, o fuso, o
  conteúdo do documento e o portão das rotas novas.

### Corrigido

- **O recibo impresso não era um recibo.** O botão chamava
  `window.print()` sobre a tela de atendimento e o CSS de impressão
  escondia o cabeçalho — saía uma folha A4 com uma tabela solta no alto,
  sem logo, sem razão social, sem CNPJ, sem valor por extenso e sem
  assinatura. Agora abre o documento próprio, com timbre da empresa.
- **Três horas de erro na hora impressa.** `create_date` é gravado em
  UTC e a tela pública o formatava direto; sem usuário logado o Odoo não
  tinha fuso de sessão para aplicar. Um atendimento das 14h53 saía como
  17h22. `data_local` converte para o fuso da empresa, como o painel de
  chamada do `gz_clinica` já fazia.
- **Duplicidade silenciosa de parceiro.** `_resolver_parceiro` ainda
  varria até 5.000 registros em Python; acima disso o cliente existente
  não era encontrado e virava cadastro novo — pelo próprio código escrito
  para evitar duplicidade. Passa a usar a consulta indexada que a rota
  de busca já usava.
- `@media print` da tela do balcão não esconde mais o cabeçalho da
  empresa, para que o Ctrl+P acidental ao menos identifique quem emitiu.

---

## 19.0.2.2.2 — 2026-08-29 (parte C)

PATCH.

### Alterado

- Registrada no próprio arquivo a decisão sobre
  `views/gz_emissao_recibo.xml`: está fora do manifesto porque nenhum
  controller o renderiza, e template registrado que ninguém alcança é
  peso no carregamento. O comentário traz os três passos para ativá-lo.

---

## 19.0.2.2.2 — estado em 29/08/2026

Primeira entrada. O `VERSIONAMENTO.md` §4 exige `CHANGELOG.md` por
módulo desde a Fase 0, e nenhum dos 24 módulos tinha o arquivo — a
auditoria de 29/08/2026 registrou isso como pendência.

O histórico anterior a esta data não é reconstituído: a versão instalada
no banco governa a execução de migrações, e inventar entradas passadas
daria a impressão de um registro que não existiu. A política vale **a
partir daqui**.

Alterado nesta data: registrada no próprio arquivo a
decisão sobre `views/gz_emissao_recibo.xml`, que está fora do manifesto
porque nenhum controller o renderiza.

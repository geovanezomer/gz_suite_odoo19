# CHANGELOG — GZ MCP Clínica

## 19.0.4.1.0 — 2026-10-16 (onda a5 do autoatendimento: cobertura fora do RPC)

`ai.tool.access.gz_clinica_cobertura` passa a `@api.private`: lia os menus e a
allowlist do MCP em `sudo`, e por `call_kw` o portal e qualquer interno liam o
que o gateway pode em cada modelo. Quem chama é Python (teste de cobertura,
conversa do administrador); nenhuma tela, JS, dado nem ferramenta usa o nome.
Teste: `tests/test_rpc_privado.py` (AC8).

Versão MINOR, e não PATCH, só por causa da pasta `migrations/19.0.4.0.0`: com
`19.0.4.0.1`, o `test_padrao_migracao_pendente_casa_com_a_versao` do
`gz_addons` acusaria a pasta (já aplicada) como migração ignorada.

## 19.0.4.0.0 — 2026-10-13 (upgrade clínico: assistente como canal, termos na ponte)

**MAJOR**. Três mudanças quebram contrato:

- o módulo deixa de depender do `gz_contratos_clinica`;
- as ferramentas de termos mudam de módulo;
- os schemas de `agenda_agendar`, `agenda_remarcar` e `agenda_cancelar`
  mudam.

As tarefas são A4 (onda 2) e F1 (onda 3).

### Termos saem para a ponte (D17)

- `depends` passa a ser só `gz_mcp` e `gz_clinica`. Quem tinha clínica e MCP
  era obrigado a instalar o módulo de termos para ter a agenda no
  assistente.
- `termos_ler`, `termo_nova_versao` e `termo_publicar` (código e registros)
  vão para a ponte nova **`gz_contratos_clinica_mcp`** (`auto_install`). O
  `mcp_termos.py` e o `test_ferramentas_termos.py` saem daqui.
- **Os registros não são recriados**: o xmlid troca de módulo, o id fica, e
  o consentimento (`ai.consent.tool_id`) e o histórico (`ai.tool.log`) são
  preservados.

### Agenda pelas portas únicas do modelo (A4)

O assistente passa a ser um **canal** como os outros. Tudo o que ele cria,
remarca ou cancela leva `gz_canal="assistente"`; antes caía como
"recepção". O fuso é o da **filial do profissional** (ou da consulta), por
`res.company._gz_fuso()`. Antes era o da empresa ativa da chamada, ou o do
usuário.

**`agenda_horarios_livres`**

- Usa a grade única da clínica: feriado, ausência, consultas e limpeza da
  sala, igual à da recepção e à do portal.
- A duração da vaga é a informada, senão a do serviço, senão a do serviço
  padrão do profissional. Era 30 fixo.
- Novo parâmetro `tipo_consulta_id`. A resposta traz `duracao_minutos` por
  profissional.

**`agenda_agendar`**

- `tipo_consulta_id` deixa de ser obrigatório: vale o serviço padrão do
  profissional.
- A duração vem do serviço; a filial e o convênio vêm do profissional e do
  paciente. Antes ia a filial ativa e 30 min fixos.
- `tipo_visita` declara `enum` com os 6 tipos de agendamento (consulta,
  retorno, urgencia, encaixe, teleatendimento, sessao). Um valor
  desconhecido é recusado com a lista.

**`agenda_remarcar`**

- Passa por `gz_remarcar`, e não mais pelo assistente da tela.
- **Devolve a consulta agendada**: a própria, ou a **nova** quando a origem
  é falta ou cancelada (D15).
- O encaixe pedido na remarcação de uma falta vai para a consulta nova, e a
  original não é reescrita.

**`agenda_cancelar`**

- Passa por `gz_cancelar`, com canal "assistente".
- Aceita os 6 motivos de `MOTIVOS_CANCELAMENTO`, e os 4 códigos antigos
  continuam valendo.
- Novo parâmetro `quem`, só para o motivo "outro".
- A resposta traz o motivo e quem cancelou.

**`agenda_consultar` e fila**: a hora sai no fuso da filial. O resumo da
consulta ganha `canal` e `remarcada_de_id`.

### `clinica_indicadores` sobre a fonte do painel (F1)

A ferramenta virou adaptador de `gz.clinica.indicadores.gz_calcular`, o
mesmo cálculo do painel da clínica. O assistente e a tela davam números
diferentes para a mesma pergunta:

| Número | Antes | Agora |
|---|---|---|
| taxa de faltas | faltas ÷ todas as consultas (canceladas e futuras subestimavam) | faltas ÷ (finalizadas + faltas); `null` sem base, em vez de 0% |
| pacientes novos | cadastros criados no período | primeira consulta finalizada na rede no período |
| realizadas | contagem por estado | finalizadas pela data local do atendimento |

As chaves da resposta são as mesmas. Entram `indicadores` (numerador e
denominador) e `definicoes` (o que cada número quer dizer). Os números saem
com as regras de acesso do usuário do token: o médico vê só os dele, como no
painel.

### Caixa antigo

`RESTRICOES` (`ai_tool_access.py`) deixa de citar `gz.clinica.caixa` e
`gz.clinica.caixa.linha`, removidos do `gz_clinica` 19.0.84.0.0.

### Migração `19.0.4.0.0/pre-10-termos_para_ponte.py`

**Com o `gz_contratos_clinica` instalado**, faz um
`UPDATE ir_model_data SET module='gz_contratos_clinica_mcp'` nos xmlids
`tool_termos_ler`, `tool_termo_nova_versao` e `tool_termo_publicar`:

- roda antes de o XML deste módulo carregar, então a limpeza do fim do
  upgrade não os apaga;
- é idempotente: não mexe se a ponte já tiver o xmlid.

**Sem o `gz_contratos_clinica`**, não transfere. Os registros saem com o que
o XML deixou de declarar.

**Ponte fora do mesmo deploy**: os xmlids já transferidos ficam com o
módulo da ponte, e os registros esperam a instalação dela.

**Banco que já estava na 19.0.4.0.0**: este script não roda de novo. Quem
cobre é a própria ponte, que adota ao carregar os xmlids que ainda
estiverem aqui.

### `test_cobertura`

`test_todo_modelo_liberado_existe` falhava em todo banco sem
`gz_emissao_rapida`, uma falha da linha de base. A regra passou a ser:

- modelo de módulo instalado tem de estar no registry;
- modelo de módulo não instalado tem de ser declarado por algum módulo da
  suíte.

O nome errado continua acusado.

### Mudanças que a equipe vai notar

- `tipo_visita` aceita os 6 tipos de agendamento, incluindo
  teleatendimento e sessão.
- `agenda_cancelar` grava o motivo estruturado, quem cancelou e o canal
  "Assistente".
- **Remarcar uma falta ou uma cancelada cria uma consulta nova.** A
  ferramenta devolve o `consulta_id` dela, e é esse que se usa daí em
  diante. A falta continua contando.
- As vagas oferecidas são as mesmas da recepção, do portal e do app, no fuso
  da filial do profissional. Horários que antes apareciam podem sumir.
- O indicador de faltas mudou de fórmula, e os pacientes novos passaram a
  ser contados pela primeira consulta.
- As ferramentas de termos mudaram de módulo, com os consentimentos
  preservados.
- **Deploy:** a ponte entra com `-i gz_contratos_clinica_mcp` explícito.

### Testes

- **`test_ferramentas_agenda.py`**:
  - feriado e limpeza da sala na grade;
  - cancelar grava motivo, quem e canal;
  - motivo desconhecido lista os da seleção;
  - schema com os valores das seleções;
  - instala sem `gz_contratos_clinica`;
  - fuso e filial do profissional;
  - canal e serviço padrão;
  - remarcar a cancelada devolve a nova;
  - falta com encaixe não reescreve a original;
  - o MCP dá o mesmo número do painel, também na outra filial, e o médico vê
    só o dele;
  - período sem atendimento não inventa 0%.
- **`test_cobertura.py`**: o teste acima, com a regra nova.
- Os testes de termos foram para `gz_contratos_clinica_mcp`.

---

## 19.0.2.0.0 — 2026-08-30 (cobertura completa das Configurações)

**MAJOR**: a lista de modelos saiu daqui.

### O defeito que eu criei

Varri os 19 itens do menu Configurações contra a allowlist e achei
cinco descobertos — incluindo os **painéis de exame**, criados no mesmo
dia.

Ao corrigir, descobri algo pior: **o `gz_mcp` já tinha uma área
`clinica`** com sua própria lista, e eu havia criado uma segunda aqui.
Oito modelos em ambas, cinco só lá, oito só aqui.

Duas fontes de verdade sobre quem pode o quê é exatamente o defeito que
esta auditoria vem apontando nos outros módulos — e eu o produzi.

### A consolidação

**A lista vive em `gz_mcp/models/gz_areas.py`**, na área `clinica`, que
foi de 13 para 21 modelos.

**Aqui fica o que a área não expressa: quanto cada um pode.**
`gz_liberar` trata a área inteira com a mesma permissão, e a clínica
precisa de granularidade:

| Modelo | Restrição | Por quê |
|---|---|---|
| sorteio | não altera | mudá-lo depois de aberto invalida os números distribuídos |
| UC e competência | não apaga | o histórico pende da UC |
| CID-10 | não apaga | levaria junto o diagnóstico de quem já o recebeu |
| fechamento | só lê | reabrir desfaria trava contábil sem registro |

Mais 17 modelos com escrita plena — os de configuração pura.

### `gz_clinica_cobertura`

Método novo que compara o menu Configurações com a allowlist e devolve
o que está descoberto.

**Nasceu porque a conferência à mão se esquece de refazer.** Foi assim
que cinco itens ficaram de fora. Agora vira pergunta: *"o MCP alcança
tudo das configurações?"*

### Fora da allowlist, e de propósito

`gz.clinica.whatsapp.message` — as mensagens ENVIADAS, não as regras. É
registro do que foi dito ao paciente.

`gz.clinica.perfil.acesso.wizard` — `TransientModel`, sem tabela.

`res.partner` e `hr.employee` — já tratados pelo `gz_mcp` para todo o
portfólio.

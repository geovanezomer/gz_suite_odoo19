# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.3.10.0 — 2026-11-10 (obra 0811, entrega 3 / 0811c)

PATCH. Extensão da recepção: com o celular/e-mail de titular protegido, grava o resto e avisa para usar o "Atualizar contato" (BUG-05).

## 19.0.3.9.0 — 2026-10-22 (FW1: modo restrito do WhatsApp)

MINOR. FW1 — o "Enviar" da extensão da recepção grava a mensagem como envio manual (`manual=True`): sai
também no modo restrito do WhatsApp. Sem migração.

## 19.0.3.8.0 — 2026-10-22 (P1 da Gestão de Contratos: a API só para a equipe interna)

MINOR. Contrato da API **1.1.0** sem mudança para a extensão (usuário interno). As 17 rotas
`/recepcao/api/*` são `auth="user"`, e nenhuma conferia o grupo: o usuário de PORTAL logado (o
paciente em `/my` e, com a Gestão de Contratos, a recepcionista de portal) alcançava todas — a ACL
barrava parte das leituras, não as que trabalham em `sudo`. Agora a primeira coisa de cada rota é
`_so_equipe_interna` (usuário interno, senão `{"ok": false, "error": "...", "code": "forbidden"}`),
e o teste `test_portal_bloqueado.py` reprova rota nova sem a guarda (gancho H9 da FR0).

## 19.0.3.7.0 — 2026-10-13 (upgrade clínico: contrato 1.1.0 da API)

MINOR. Contrato da API **1.1.0** (`API_VERSION`; tarefa A3, integrada na
onda 2, 12/10/2026). O formato do envelope e os nomes das rotas e dos
parâmetros antigos não mudam. O que mudou é tudo compatível com a extensão
em campo:

* `free_slots` — grade ÚNICA da clínica (a mesma do portal, do app e do
  MCP: feriado, sala, limpeza, passo de 30 min), horas no fuso da EMPRESA
  do profissional (o do navegador não entra). Novo parâmetro opcional
  `tipo_consulta_id`; sem `duracao_minutos`, a duração é a do serviço (ou
  do serviço padrão do profissional), não 30 fixo.
* `schedule_consulta` — grava a origem `gz_canal='whatsapp'`; `data_hora`
  aceita o formato que `free_slots` devolve (`AAAA-MM-DDTHH:MM:SS`) e o
  `toISOString()` do JavaScript (`...Z`, com milissegundos ou
  deslocamento) — antes o `T` derrubava a rota com erro interno;
  `duracao_minutos` opcional (padrão: a do serviço); `tipo_visita`
  conferido contra `TIPOS_AGENDAMENTO` ("encaixe" = `is_encaixe`).
* `reschedule_consulta` — devolve a consulta AGENDADA: a própria, ou a
  NOVA quando a origem é falta/cancelada (`remarcada_de_id` aponta a
  origem). Novo parâmetro opcional `motivo_tipo` (paciente, clinica,
  profissional, outro; padrão paciente). O encaixe vai como parâmetro de
  `gz_remarcar` (`encaixe_motivo`, integrador da onda 2): uma chamada só,
  e a falta remarcada como encaixe continua do tipo que era. A
  confirmação dada para o horário antigo é apagada pela regra única de
  `gz_remarcar`.
* `cancel_consulta` — pela porta única `gz_cancelar(..., canal='whatsapp')`;
  aceita os 6 motivos de `MOTIVOS_CANCELAMENTO` (os 4 códigos antigos
  continuam); novo parâmetro opcional `quem` (só no "outro").
* `cancel_reasons` — a mesma lista que `cancel_consulta` aceita.
* `form_options` — `tipos_visita` vem de `TIPOS_AGENDAMENTO` (sem
  "encaixe": a extensão tem a própria caixa, com o motivo).
* Serialização — `cpf` = `vat` (onde a suíte guarda o CPF); a consulta
  ganha `gz_canal`, `remarcada_de_id` e `cancelamento_motivo`.
* `search_partners` — CPF casa pelos dígitos (o `vat` vem formatado).
* `update_partner` — opt-in do WhatsApp carimbado com a origem "Extensão
  da recepção (WhatsApp)".

A descrição do manifesto deixou de dizer que reagendar e cancelar "usam o
wizard": usam as regras únicas do modelo.

### Também nesta versão

- **Toda escrita da API roda dentro de `cr.savepoint()`**. Vale para
  `update_partner`, `schedule_consulta`, `reschedule_consulta`,
  `cancel_consulta`, `checkin_consulta`, `create_activity` e
  `send_template`.
  - O defeito: o `create` insere a linha **antes** de a constraint recusar.
    A rota capturava o erro, respondia normalmente e a transação era
    confirmada com a consulta recusada dentro.
  - Teste: `test_agendamento_recusado_nao_deixa_consulta`.
- **`list_templates`** ordena as sugestões por "hoje" e "amanhã" **no dia
  da filial** (`_boost_por_agenda`). Antes era o dia UTC: a partir das 21h
  em Brasília, a consulta das 22h caía em "amanhã".

### Mudanças que a equipe vai notar

- **Vagas da extensão = vagas da clínica.** São as mesmas do portal, do app
  e do assistente, com:
  - passo e duração do serviço;
  - feriado, sala e limpeza;
  - fuso da filial do profissional.

  Horários que antes apareciam podem sumir.
- A consulta criada pela extensão sai com a origem "WhatsApp (extensão)",
  convênio e carteirinha preenchidos sozinhos e a duração do serviço.
- **Remarcar uma falta ou uma cancelada cria uma consulta nova.** A falta
  continua contando no limite do plano.
- O cancelamento aceita os 6 motivos estruturados e grava quem cancelou e
  o canal. Cancelar "em atendimento" é recusado.
- A confirmação dada para o horário antigo cai quando a consulta é
  remarcada.
- O opt-in de WhatsApp marcado pela extensão fica com data e origem
  ("Extensão da recepção (WhatsApp)").

### Testes

- **`test_api_recepcao.py`**, classe `TestRecepcaoApiUnificada`:
  - feriado fora da grade;
  - CPF vindo de `vat`;
  - canal whatsapp;
  - motivos novos e antigos, e motivo desconhecido listando os válidos;
  - remarcar: cancelada → nova, agendada no lugar, falta como encaixe sem
    reescrever a falta;
  - agendar pelo horário que a grade devolve;
  - agendamento recusado não deixa consulta;
  - duração e grade pelo serviço;
  - tipos de agendamento;
  - origem do opt-in.
- **`test_api_recepcao.py`**, outras classes: `TestRecepcaoApiFusoDaEmpresa`
  (grade no fuso da filial do profissional) e `TestRecepcaoSugestaoPorAgenda`
  (consulta da noite é de hoje).
- **`test_serializar_convenio.py`**, classe `TestSerializarUpgrade`: CPF é
  o `vat`; data e hora da extensão viram UTC.

## 19.0.3.2.0 — estado em 29/08/2026

Primeira entrada. O `VERSIONAMENTO.md` §4 exige `CHANGELOG.md` por
módulo desde a Fase 0, e nenhum dos 24 módulos tinha o arquivo — a
auditoria de 29/08/2026 registrou isso como pendência.

O histórico anterior a esta data não é reconstituído: a versão instalada
no banco governa a execução de migrações, e inventar entradas passadas
daria a impressão de um registro que não existiu. A política vale **a
partir daqui**.

Sem alterações nesta data. **Pendência conhecida:**
1.242 linhas de controlador sem nenhum teste — é a API que a recepção
usa o dia inteiro.

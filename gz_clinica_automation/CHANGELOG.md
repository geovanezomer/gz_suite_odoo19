# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.5.0.0 — 2026-11-11 (pacote 0811n, grupo B: Q7, um motor de mensagens para a clínica)

MAJOR (contrato: as fontes `clinica.*` deixam de existir).

- Decisão Q7 do dono: a clínica fala com o paciente por UM motor, a fila do `gz_clinica_whatsapp`.
  As fontes `clinica.consulta_proxima`, `clinica.consulta_finalizada` e `clinica.retorno_previsto`
  saíram (régua nova não as oferece); com elas o semeador (`hooks.py`), as réguas prontas do XML
  (`data/gz_regua_data.xml`) e a migração antiga que semeava (19.0.4.1.0). Fecha o ENG-02.
- Migração `19.0.5.0.0/post-10-um_motor.py`: as réguas existentes dessas fontes são ARQUIVADAS (não
  apagadas: o histórico de envios fica) com a nota no nome " — desativada: a fila do WhatsApp da
  clínica cuida disso". Idempotente.
- Continua: `gz_registrar_confirmacao` e `gz_registrar_nps` (o webhook do Whats MKT os chama por duck
  typing) e a nota de satisfação na ficha/lista da consulta.
- Testes: `test_um_motor_q7.py` novo; saíram os das réguas semeadas, da régua do retorno e da A1 na
  régua (a A1 vive na fila: `gz_clinica_whatsapp/tests/test_confirmacao_respondida.py`).

## 19.0.4.4.0 — 2026-11-11 (A1)

MINOR. A fonte `clinica.consulta_proxima` tira quem avisou que não vem e declara `ja_respondeu`
(confirmada): a régua com "Espera resposta" não pergunta de novo. Sem migração.

## 19.0.4.3.0 — 2026-10-13 (upgrade clínico: confirmação vai para o gz_clinica)

MINOR. Tarefa T6 (onda 1); o horário do lembrete de retorno vem do
integrador da onda 2.

### A confirmação muda de dono (D11, D12)

`gz_confirmada` e `gz_confirmada_em` saem daqui e passam a ser do
`gz_clinica` (`models/consulta_confirmacao.py`), junto com o canal
(`gz_confirmada_canal`). Era o mesmo defeito do `gz_nps`: a API e o app,
que vivem no `gz_clinica`, gravavam um campo desta ponte.

**Sem pre-migração.** O `gz_clinica` já declarava o campo desde a onda 0,
com xmlid próprio. Quando esta declaração sai, só o xmlid daqui é removido,
e a coluna e os valores ficam. O portão C3 da migração confere.

### `gz_registrar_confirmacao(resposta)`

- O nome e o retorno ficam: True quando entendeu, False quando não. O
  webhook do Whats MKT chama o método por duck typing.
- Ele só **interpreta** o texto. Quem grava é
  `gz_marcar_confirmacao(situacao, "whatsapp")`, do `gz_clinica`: uma regra
  só para o webhook, o portal, o app e o botão "Confirmado por telefone".
- A resposta de uma consulta cancelada, com falta ou finalizada não é
  interpretada. O "sim" atrasado não ressuscita a vaga.
- A nota no histórico entra com `Markup % texto`. O texto do paciente sai
  escapado, e o `<br/>` deixa de aparecer literal.

### Telas

Saem daqui o selo de confirmação da ficha e da lista e os filtros
"Confirmadas", "Sem resposta" e "Avisaram que não vêm". O selo único, os
mesmos filtros (e mais "Confirmação não pedida") e o botão "Confirmado por
telefone" estão no `gz_clinica` (`views/confirmacao_views.xml`). A nota de
satisfação (`gz_nps`) continua aqui.

### Lembrete de retorno no relógio da filial

A régua de retorno pendente calcula "hoje" e o horário-alvo de **09:00 na
filial**, com `_gz_hoje` e `_gz_para_utc`. Antes, o alvo era 09:00 UTC, que
são 06:00 em São Paulo.

### Mudanças que a equipe vai notar

- **Um selo só de confirmação** na consulta. Os filtros da recepção têm os
  mesmos nomes, agora no `gz_clinica`.
- O lembrete de retorno sai às 09:00 no horário da filial.

### Testes

- **`test_confirmacao_automacao.py`** (5):
  - "sim" grava no selo único, pelo WhatsApp;
  - "não vou" grava "avisou que não vem";
  - texto sem sentido não mexe;
  - a resposta de uma cancelada não é interpretada;
  - o texto vai escapado para o histórico.
- **`test_integracao_onda2.py`** (1): o alvo é 09:00 na filial.

---

## 19.0.4.0.0 — estado em 29/08/2026

Primeira entrada. O `VERSIONAMENTO.md` §4 exige `CHANGELOG.md` por
módulo desde a Fase 0, e nenhum dos 24 módulos tinha o arquivo — a
auditoria de 29/08/2026 registrou isso como pendência.

O histórico anterior a esta data não é reconstituído: a versão instalada
no banco governa a execução de migrações, e inventar entradas passadas
daria a impressão de um registro que não existiu. A política vale **a
partir daqui**.

Sem alterações nesta data. Sem testes.

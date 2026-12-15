# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.

## 19.0.1.1.0 — 2026-08-29 (D7 confirmado)

MINOR: campo novo em `hr.employee`.

### Alterado

Confirmado com quem paga o repasse:

- **A comissão incide sobre o FATURADO** — `settlement_type` continua
  `sale_invoice`, que já era o implementado. Fica registrado para que
  ninguém precise redescobrir.
- **O agente depende do profissional: os dois arranjos existem.** Há
  quem emita pela PJ e quem receba como autônomo.

  A primeira versão escolhia sozinha (PJ, com pessoa física de reserva),
  o que pressupõe um arranjo único. Regra implícita que acerta na
  maioria erra em SILÊNCIO na minoria — e o repasse sairia contra o
  documento errado, descoberto pela contabilidade meses depois.

  Agora há `gz_agente_repasse_id` na ficha do empregado, com a regra
  anterior como reserva para quem não preencher. Apontar para um
  parceiro que não é agente recusa a comissão em vez de emiti-la errado.

---

## 19.0.1.0.0 — 2026-08-29

Módulo novo. Decisão D7 da auditoria de 29/08/2026.

### O problema

Os quatro módulos OCA de comissão estavam instalados desde 23/08 e
**nenhuma linha de comissão nascia**. A OCA herda o agente do CLIENTE da
fatura (`account_commission_oca/models/account_move.py:119`) — desenho
de revenda. Numa clínica o paciente nunca tem agente cadastrado, então o
compute devolvia vazio para toda linha, sempre, sem erro nenhum.

Forma pura do defeito silencioso: o resultado é indistinguível de "está
tudo certo, só falta cadastrar".

### A ponte

Sobrescreve `_compute_agent_ids`, que é o gancho oficial — a OCA levanta
`NotImplementedError` na classe base justamente para isso. Nenhum código
de terceiro é alterado.

**Módulo próprio, e não dentro do `gz_financeiro_br`:** nenhum módulo
financeiro depende do `gz_clinica`, e essa separação foi confirmada por
fecho transitivo na revisão de arquitetura. É ela que permite instalar o
financeiro numa empresa que não é clínica.

### Pendente de validação

Três regras de negócio, no cabeçalho de `models/gz_comissao_clinica.py`:
agente é a PJ ou a pessoa física; comissão sobre o faturado ou sobre o
recebido; e o que fazer quando uma fatura agrupa vários atendimentos —
hoje a ponte se abstém, em vez de escolher um profissional.

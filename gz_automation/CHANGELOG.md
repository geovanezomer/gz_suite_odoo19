# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.4.16.1 — 2026-12-15 (obra ARQ, limpeza 1)

PATCH. Sem migração, sem efeito externo observável.

- Limpeza: remove `account.move._gz_dias_de_atraso` sem chamador (conferido no código da suíte, no fonte do Odoo, nos terceiros e nos despachos por nome; e no banco de produção em 06/12).
- Só log: `gz.alerta.action_gz_reabrir` passa a registrar `warning` ("método marcado para remoção chamado") a cada chamada, para a janela de 30 dias; nada mais muda. Teste `test_limpeza_log_0612`.

## 19.0.4.16.0 — 2026-11-28 (obra 2811 "simplificar sem perder"; pacote 0811z10)

MINOR.
Migração `migrations/19.0.4.16.0/post-tipo_alerta.py`: as atividades abertas dos alertas financeiros passam ao tipo novo.

- F2.3: tipo de atividade próprio "Alerta financeiro" para os alertas financeiros (despacho e escalonamento), fora da caixa do gestor do convênio. Não muda quem recebe.

## 19.0.4.15.0 — 2026-11-11 (pacote 0811n, grupo B)

MINOR.

- **ENG-03:** teto por hora cheio ADIA a mensagem da régua: `rate_limited` levanta `GzEnvioAdiado`, o
  registro do envio é desfeito e o próximo ciclo envia. Antes ficava "falhou", que `_ja_enviou` conta
  — a cobrança de nota PJ e o lembrete do espelho de ponto se perdiam na hora em que uma campanha
  gastasse o teto. Falha de verdade continua sem repetir.
- **Q7:** as réguas da CLÍNICA saíram (o `gz_clinica_automation` 19.0.5.0.0 não oferece mais as fontes
  e arquivou as réguas); o motor segue para RH e cobrança. A chave `ja_respondeu` da fonte fica
  (genérica).
- Testes do motor com uma fonte própria do teste (`fonte_de_teste`), sem depender de domínio
  instalado; corrigidos os 3 que falhavam por fonte vazia / fixture sem `quando`. Sem migração.

## 19.0.4.14.0 — 2026-11-11 (A1)

MINOR. A fonte pode declarar `ja_respondeu(registro)`: a régua com "Espera resposta" pula quem já
respondeu; o lembrete simples segue. Fonte sem a chave: nada muda. Sem migração.

## 19.0.4.13.0 — 2026-10-22 (FW1: modo restrito do WhatsApp)

MINOR. FW1 — modo restrito do WhatsApp. Resposta automática de CRM, régua, alerta e cobrança não mandam
WhatsApp no restrito (o e-mail segue). CRM: status novo "Não enviado (WhatsApp restrito)", que a
rotina de retentar não pega; régua: "falhou" com o motivo, sem nova tentativa; cobrança: nota no
chatter. Sem migração.

## 19.0.4.6.1 — 2026-08-29 (parte C)

PATCH.

### Corrigido

- Teto por rodada nos crons de régua, escalonamento de alertas,
  expiração de suspensão de cobrança e cobrança em si — este último
  ordenado por `invoice_date_due asc`, porque **com teto a ordem passa a
  decidir quem é cobrado**, e a regra do negócio é começar pelo mais
  vencido.
- Registrada no código a decisão de NÃO pôr teto onde a varredura é de
  `res.company`: cinco registros, e um corte silencioso deixaria uma
  filial sem processar.

---

## 19.0.4.6.1 — estado em 29/08/2026

Primeira entrada. O `VERSIONAMENTO.md` §4 exige `CHANGELOG.md` por
módulo desde a Fase 0, e nenhum dos 24 módulos tinha o arquivo — a
auditoria de 29/08/2026 registrou isso como pendência.

O histórico anterior a esta data não é reconstituído: a versão instalada
no banco governa a execução de migrações, e inventar entradas passadas
daria a impressão de um registro que não existiu. A política vale **a
partir daqui**.

Alterado nesta data: teto por rodada nos crons de régua,
escalonamento de alertas e cobrança — este último ordenado pelo
vencimento mais antigo, porque com teto a ordem passa a decidir quem é
cobrado.

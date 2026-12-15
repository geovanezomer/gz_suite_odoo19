# Padrão da casa — quem avisa quem, e onde isso mora

**Escrito em 07/09/2026**, depois de descobrir que a mesma régua de
cobrança tinha sido construída três vezes na suíte: no `gz_automation`
(genérica), no `gz_clinica_whatsapp` (fila própria) e no
`gz_rh_clts_pjs` (cron, degraus e template próprios, escritos do zero
sem que ninguém perguntasse se já existia).

Este documento existe para que a quarta vez não aconteça.

---

## As três camadas

```
    O QUE DIZER            QUANDO E A QUEM           COMO ENTREGAR
   (módulo de domínio)   →   (gz_automation)     →    (whatsapp_mkt)
```

**`whatsapp_mkt` — transporte.** Provedor, teto global por hora,
opt-out, modo teste, log de envios. Não sabe o que é consulta nem
repasse. Ponto de entrada: `send_text_safe(env, phone, text, source)`
para envio avulso; `wl.rate.limiter.consume_budget(n, source)` para
quem envia em lote.

**`gz_automation` — motor de comunicação.** Tudo que é decisão de
notificação e serve a mais de um domínio:

- régua (`gz.regua`): quando disparar em relação ao evento, tolerância
  de janela, horário comercial, dias úteis, canal
- canais: WhatsApp, e-mail e **atividade interna** (o degrau em que
  ninguém de fora é avisado — alguém da casa precisa agir)
- alertas (`gz.alerta`): destinatários, severidade, janela de
  silêncio, deduplicação por assinatura, escalonamento
- histórico unificado (`gz.regua.envio`) e captura de resposta

**Módulos de domínio — só o que é próprio deles.** Contribuem *fontes*
ao catálogo e nada mais:

- `gz.evento.fonte._gz_eventos()` → o que é o evento, onde achá-lo,
  quando ele aconteceu, qual telefone e quais marcadores extras
- `gz.alerta._gz_fontes(company)` → o que está errado agora

---

## O teste de decisão

Antes de escrever qualquer linha, responda:

| A pergunta é… | Mora em |
|---|---|
| "quando avisar e a quem?" | `gz_automation` |
| "o que dizer e por quê?" | módulo de domínio |
| "como fazer chegar?" | `whatsapp_mkt` |

**Se a resposta serve a mais de um domínio, ela não é sua — é do
motor.** Degrau, janela horária, escalonamento e retry parecem
específicos quando se está escrevendo o primeiro; não são.

---

## Proibições

1. **Nenhum módulo de domínio cria cron de notificação.** Se você está
   escrevendo `_cron_avisar_alguma_coisa`, pare: existe fonte de evento
   para isso, ou a fonte é o que você deveria estar escrevendo.
2. **Envio comum não chama `get_provider().send_text()` direto.** Fura
   o teto global (proteção anti-bloqueio do número), ignora opt-out e
   não deixa rastro. Use `send_text_safe`. Há duas exceções nomeadas,
   e só elas — veja abaixo.
3. **Nenhum módulo compara a string do consentimento à mão.** Use
   `wl.consent.is_blocked(phone)`. Em 07/09/2026, quatro lugares
   comparavam com `"opt_out"` e o valor gravado é `"opted_out"` — a
   checagem nunca disparava e gente com opt-out recebia mensagem.
4. **Nenhum módulo lê o modo teste por conta própria.** Use
   `is_test_mode(env)`.

---

## As duas exceções ao `send_text_safe`

O helper aplica opt-out e adia quando o teto está cheio. Isso é o
certo para mensagem que pode esperar e que a pessoa pode recusar.
Existem dois casos em que não é, e ambos estão implementados assim de
propósito — quem mexer neles precisa saber por quê:

**1. Transacional — a pessoa está esperando na tela.**
Exemplo: `gz_clinica/models/paciente_acesso.py`, o código de acesso do
paciente. O opt-out não se aplica (ele acabou de *pedir* o código;
opt-out é de marketing) e adiar por teto seria simplesmente não
entregar. Chama `get_provider` direto, mas **respeita `is_test_mode`**
e registra o consumo com `record_sent` — o teto não fica cego a esses
envios, só não os bloqueia.

**2. Alerta interno crítico.**
Exemplo: `gz_automation/models/gz_alerta_whatsapp.py`. Comunicação de
trabalho com destinatário cadastrado, não marketing: quem não quer
receber se remove da lista de destinatários, que é o controle correto
para o caso. E alerta crítico (prazo legal correndo) passa com o
orçamento no limite — é a única exceção ao teto em todo o portfólio,
e ela é deliberada. Alerta não crítico reserva normalmente.

Se o seu caso não é um destes dois, é `send_text_safe`.

## Exceção legítima: fila própria

`gz_clinica_whatsapp` mantém fila própria e **está certo**: envia
dezenas de lembretes por ciclo, com retry por mensagem, savepoint por
envio, reserva em lote e botões interativos. `send_text_safe` reserva
uma mensagem por chamada — usá-lo num laço de cinquenta seria cinquenta
advisory locks para o mesmo trabalho.

A regra: **fila própria com volume → `consume_budget(N)` em lote;
envio avulso → `send_text_safe`.** O que a fila própria *não* pode
fazer é decidir *quando* — isso continua sendo da régua.

---

## Como contribuir uma fonte de evento

```python
class GzEventoFonteSeuModulo(models.Model):
    _inherit = "gz.evento.fonte"

    @api.model
    def _gz_eventos(self):
        eventos = super()._gz_eventos()
        return self._gz_contribuir(
            eventos, self._gz_eventos_seu_dominio,
            origem="seu_modulo")

    @api.model
    def _gz_eventos_seu_dominio(self):
        return {
            "seu.evento": {
                "rotulo": "Rótulo que aparece na tela da régua",
                "modelo": "seu.modelo",
                "dominio": lambda env: [("state", "=", "pendente")],
                "quando": lambda rec: rec.data_referencia,
                "telefone": lambda rec: rec.partner_id.mobile or "",
                "parceiro": lambda rec: rec.partner_id,
                # opcional: marcadores próprios para o corpo
                "contexto": lambda rec: {"valor": "%.2f" % rec.total},
                # opcional: filtro que o domínio SQL não alcança
                "filtro": lambda rec: rec.status_calculado == "x",
            },
        }
```

O `_gz_contribuir` isola: se a sua fonte quebrar, as réguas dos outros
domínios continuam rodando.

## Toda fonte nasce com régua pronta — sem exceção

**Criar uma fonte de evento sem régua semeada é entrega pela metade.**
A escolha do operador é *usar ou não, ativar ou não* — nunca
*construir do zero*. Editar um texto pronto é fácil; descobrir que
existe uma tela de réguas, entender offset e janela e escrever da
estaca zero é o que faz a automação simplesmente não acontecer.

O motor faz o trabalho pesado. Declare os templates no seu módulo e
entregue-os ao semeador:

```python
# no seu hooks.py
_REGUAS_SEU_MODULO = [
    {"fonte": "seu.evento", "name": "Nome que o operador lê",
     "offset_horas": -24, "janela_horas": 4, "canal": "whatsapp",
     "hora_inicio": 9.0, "hora_fim": 19.0,
     "corpo": "Olá {nome}! ..."},
]

def post_init_hook(env):
    env["gz.regua"].sudo().gz_semear(
        _REGUAS_SEU_MODULO, origem="seu_modulo")
```

`gz_semear` garante: **uma por empresa** (a regra da casa é que o que
vale para uma vale para as cinco — `company_id` é obrigatório, e um
XML de dados fixaria a empresa do instalador), **desligadas** (ligar é
um clique; descobrir que o sistema começou a mandar mensagem sozinho é
bem pior), **idempotente por (empresa, fonte, offset)** — a chave não
inclui o corpo, então o texto que o operador ajustar sobrevive ao
próximo upgrade.

**E escreva a migração.** O `post_init_hook` só roda na instalação;
quem já tem o módulo instalado precisa de um `post-migrate` chamando o
mesmo semeador. Sem isso, a régua nova existe só para instalações
novas — e ninguém percebe, porque a ausência não dá erro. Exemplos:
`gz_rh_clts_pjs/hooks.py::gz_semear_reguas_rh` e
`gz_clinica_automation/hooks.py`.

**Um teste guarda a porta:** compare as fontes que o seu módulo
registra com as que têm template. Diferença vazia ou o teste falha.
Foi assim que se descobriu, em 07/09/2026, que
`rh.espelho_sem_assinatura` e `clinica.retorno_previsto` existiam sem
régua nenhuma.

---

## Pendente (mapeado, não feito)

- `gz_rh_clts_pjs`: crons de vencimento de ASO e de férias ainda criam
  atividades por conta própria (`_cron_alertar_vencimento`). São o
  mesmo padrão e deveriam virar fontes de `gz.alerta`. Não migrados em
  07/09/2026 por serem funcionalidade em produção às vésperas de um
  deploy — refatorar o que funciona e subir versão no mesmo dia é como
  se perde a noite.
- `gz_clinica_whatsapp`: as regras de *quando* (`gz.clinica.whatsapp.rule`)
  ainda decidem agendamento em paralelo com a régua. A fila deve ficar;
  a decisão de quando deve subir para o motor.

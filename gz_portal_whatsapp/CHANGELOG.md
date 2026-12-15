# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.

## 19.0.1.0.0 — 2026-08-30

Módulo novo. `auto_install`: quando portal e WhatsApp existem, espelhar
é o comportamento esperado — ninguém instala os dois querendo que o
paciente veja o aviso só num deles.

### O que faz

Toda mensagem que passa a `sent` vira notificação no portal, com o
mesmo corpo. Quem apagou a conversa do WhatsApp relê ali.

### Três decisões de borda

**No ENVIO, não no enfileiramento.** Entre `queued` e `sent` há janela
horária, opt-in, throttle e reserva de orçamento — muita coisa é
enfileirada e nunca sai. Espelhar antes faria o portal mostrar aviso
que o paciente não recebeu, e ele iria à clínica achando que confirmou
algo.

**Modo de teste não espelha.** Em `test_mode` tudo é desviado para um
telefone único; postar no portal do paciente real seria mostrar a ele a
mensagem de outra pessoa.

**Falha ao espelhar não reverte o envio.** A mensagem já foi entregue;
estourar reverteria o `write` que marca `sent`, e o cron reenviaria —
o paciente receberia duas vezes por causa de uma falha do portal.

### Por que módulo separado

A régua vive no `gz_clinica_whatsapp`, a notificação no `gz_portal`, e
nenhum depende do outro. Acrescentar a dependência faria o portal do
paciente exigir régua, fila e provedor de mensagem. Módulo-ponte é o
padrão que o `gz_clinica_comissao` já estabeleceu aqui.

### Testes

`TestEspelhoWhatsapp` — 6 casos, incluindo `write` posterior não
duplicando e falha do portal não revertendo o envio.

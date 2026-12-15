# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.1.1.0 — 2026-10-20 (pacote 2010a: a marca da cópia na agenda é a sentinela do servidor)

PATCH de segurança. Sem migração.

- As duas gravações do sistema na cópia da consulta (devolver ao Google a versão da clínica quando o
  evento foi mexido lá; reinserir a cópia apagada no Google) marcam `gz_espelho_interno` com a
  sentinela do servidor (`gz_clinica/models/gz_marcas.py`, `MARCA`) — o `gz_clinica` passou a exigir
  a sentinela para liberar a trava da cópia (FH1): com `True` no contexto da RPC, o profissional
  remarcava ou apagava a cópia na própria agenda. O envio ao Google depois do commit
  (`google_sync.py`, `after_commit`) reaproveita o mesmo contexto, sem serializar: a sentinela chega
  intacta.
- Sem teste novo neste módulo: os do espelho (`test_google_espelho.py`) e o do `gz_clinica`
  (`test_fh1_marcas_clinica.py`) cobrem.

## 19.0.1.0.0 — 2026-10-13 (módulo novo: Google Agenda só com "Ocupado")

Módulo novo, uma ponte `auto_install` entre `gz_clinica` e
`google_calendar`. Vem do upgrade clínico (tarefa T7) e aplica as decisões
D13 e Q6. A configuração passo a passo está no `README.md`.

### O problema

Até a v83, a cópia da consulta no Calendário levava ao Google:

- o paciente como participante;
- o nome dele no título e na descrição;
- um Google Meet, quando não havia local.

E o paciente recebia convite por e-mail.

O `gz_clinica` 19.0.84.0.0 deixou a cópia neutra no Odoo. Esta ponte faz o
mesmo do lado do Google.

### O que entra

- **`calendar.event._google_values`**: para a cópia de consulta, o payload
  é neutro:
  - `summary` "Ocupado", sem participantes, descrição ou local;
  - `visibility: private`, `transparency: opaque`, sem lembretes;
  - `status` conforme a cópia esteja ativa ou arquivada;
  - sem `conferenceData`. No patch vai `None`, para tirar o Meet antigo.
- **`_need_video_call`** devolve False para a cópia.
- **`_write_from_google`**: a alteração vinda do Google é desfeita
  (`need_sync`) e a versão da clínica é reenviada, com nota no histórico da
  consulta. O eco do próprio envio não regrava.
- **`_cancel`**: a cópia ativa apagada no Google perde o `google_id` e é
  reinserida, com nota na consulta. A cópia arquivada não volta.
- **`_odoo_values`**: o evento pessoal novo vindo do Google sem visibilidade
  entra privado.
- **`unlink`**: passa pela trava `_gz_travar_espelho` do `gz_clinica`.
- **Envio com a filial da cópia**: `_google_insert`, `_google_patch` e
  `_google_delete` levam `allowed_company_ids=[filial]`. Isso evita a
  duplicata no Google quando o profissional tem duas filiais. Se o usuário
  não tem a filial, a cópia não é enviada (aviso no log e na ficha).
- **Ficha do profissional**: `gz_google_conectado` e
  `gz_google_empresa_ok`, com aviso, na aba Dados Clínicos.
- **Ajustes › Clínica › Agenda externa**: `gz_google_credenciais_ok`.

### Mudanças que a equipe vai notar

- No Google Agenda do profissional, a consulta aparece só como
  **"Ocupado"**: privada, sem paciente e sem Meet.
- **Mexer no evento pelo Google não muda a consulta.** A alteração é
  desfeita, o evento volta e a consulta ganha uma nota dizendo para
  remarcar ou cancelar pela consulta.
- O paciente deixa de receber convite por e-mail. A cópia não tem mais o
  paciente como participante; isso vem do `gz_clinica`.
- Cada profissional conecta o próprio Google no Calendário do Odoo. A ficha
  mostra se está conectado.
- **Pendência do dono antes de ligar**: publicar o app OAuth do Google em
  "produção". Em "teste", o token expira em 7 dias.

### Deploy

Instale com `-i gz_clinica_google` só se o `google_calendar` estiver
instalado no banco (decisão, §7.2). A migração `post-70-espelho` do
`gz_clinica` regrava as cópias com `no_calendar_sync`. As cópias já
enviadas ficam pendentes e vão neutras na próxima rotina do Google: de 12
em 12 horas, ou ao abrir o Calendário.

### Testes

`test_google_espelho.py` (13):

- payload neutro, na criação e na alteração, e `cancelled` na cancelada;
- evento comum intocado;
- envio com a filial e usuário sem a filial;
- `_cancel` ativo e arquivado;
- alteração desfeita e eco sem regravar;
- evento pessoal privado;
- apagar recusado;
- "Google conectado" na ficha.

# gz_clinica_google — Google Agenda do profissional (ponte)

Versão 19.0.1.0.0 (upgrade clínico, 10/2026; tarefa T7, decisões D13 e Q6).

Leva a cópia da consulta, que o `gz_clinica` mantém no Calendário do Odoo,
para o **Google Agenda do profissional**. O que chega ao Google é neutro:
**"Ocupado"**, sem nada do paciente (LGPD).

## O que faz

**Odoo → Google: a cópia da consulta**

O evento enviado ao Google é:

- privado (`visibility: private`) e opaco (`transparency: opaque`);
- sem título, descrição, local ou participantes: só "Ocupado";
- sem **Google Meet** (`conferenceData`). Na primeira atualização, o Meet
  que uma cópia antiga tenha ganhado é removido;
- `status: cancelled` quando a consulta é cancelada, e `confirmed` quando é
  reaberta.

O envio sai com a filial da cópia. Se o usuário do profissional não tiver
acesso a essa filial, a cópia não é enviada, para não criar duplicata no
Google. A ficha do profissional avisa disso.

**Google → Odoo: a clínica é a fonte da verdade**

- **Alterou o evento no Google** (horário, título, descrição, local,
  convidados, Meet, visibilidade): a alteração é desfeita e a versão da
  clínica é reenviada. Fica uma nota no histórico da consulta: "remarque ou
  cancele pela consulta".
- **Apagou ou cancelou no Google** com a consulta ainda ativa: a cópia
  continua na agenda da clínica e é **enviada de novo** ao Google. Fica uma
  nota na consulta: "para desmarcar, cancele a consulta". Se a consulta já
  estava cancelada, nada volta.
- O eco do próprio envio não é tratado como alteração. Não há pingue-pongue.
- **Evento pessoal novo** vindo do Google sem visibilidade definida entra
  **privado** no Odoo. O `calendar.default_privacy` dos usuários não muda.

**No Odoo**

- Arrastar, editar ou apagar a cópia pelo Calendário é recusado pela trava
  do `gz_clinica`: muda-se pela consulta. Esta ponte aplica a mesma trava ao
  `unlink` da sincronização do Google.
- A ficha do profissional, aba Dados Clínicos, mostra "Google Agenda
  conectado". Também avisa quando o usuário dele não tem acesso à filial.
- Ajustes › Clínica, bloco "Agenda externa", mostra se as credenciais do
  Google estão preenchidas.

## Dependências e instalação

- Depende de `gz_clinica` e de `google_calendar` (Odoo).
- `auto_install: True`. Com o `google_calendar` já instalado, o deploy do
  upgrade instala a ponte com `-i gz_clinica_google` explícito: uma ponte
  nova não instala durante um `-u`.
- Sem o `google_calendar`, a ponte fica de fora. Quando o `google_calendar`
  for instalado depois, ela entra sozinha.

## Configuração do Google, passo a passo

1. **Credenciais OAuth da clínica** (uma vez, pelo administrador):
   1. No Google Cloud, crie o cliente OAuth do tipo aplicativo web. Ele dá o
      Client ID e o Client Secret.
   2. Em URIs de redirecionamento autorizados, ponha
      `<endereço do Odoo>/google_account/authentication`. É o endereço que
      o `google_calendar` usa (`google_calendar/utils/google_calendar.py`).
   3. No Odoo, em **Ajustes › Calendário**, marque a sincronização com o
      Google e preencha o Client ID e o Client Secret.
   4. Em **Ajustes › Clínica › Agenda externa**, confira se "Credenciais do
      Google preenchidas" ficou marcado.
2. **Publique o app OAuth em "produção"** no Google antes de ligar a
   sincronização. Em "teste", o token expira em **7 dias** e a agenda para de
   sincronizar sem aviso. Esta é a pendência (d) da decisão de 12/10/2026,
   §7.1.
3. **Cada profissional conecta a própria agenda**:
   1. Entra com o próprio usuário.
   2. Abre o Calendário do Odoo e autoriza a sincronização com o Google. O
      OAuth é por usuário.
   3. Confere na ficha dele: "Google Agenda conectado".

   Profissional sem usuário no Odoo não tem cópia no Calendário, e por isso
   não tem nada no Google.
4. **Usuário com a filial do profissional**: se a ficha mostrar o aviso
   "não tem acesso à filial", inclua a filial nas empresas permitidas do
   usuário. Sem ela, a cópia não chega ao Google.

**Quando sincroniza:** a rotina do Google roda de 12 em 12 horas, ou ao
abrir o Calendário. O que mudou fica marcado e vai na próxima ida ao
Google.

## O que o profissional vê

| Onde | O que aparece |
|---|---|
| Google Agenda dele | "Ocupado" no horário, privado, sem paciente e sem Meet |
| Calendário do Odoo | "<tipo de agendamento> · <código>", privado, só dele (cópia do `gz_clinica`) |
| Agenda da clínica (consultas) | a consulta completa, como sempre |

## Para quem

Profissionais que usam o Google Agenda pessoal e querem os horários da
clínica bloqueados nele, sem expor dado de paciente.

## Fora do escopo

- Sincronização em mão dupla: mudar o horário pelo Google.
- CalDAV e Microsoft.
- Videochamada: o link de teleatendimento é da clínica, nunca do Google
  Meet.

## Testes

- `tests/test_google_espelho.py`: payload "Ocupado" sem participantes nem
  Meet, desfazer a alteração vinda do Google, reinserir o apagado, evento
  pessoal privado e envio com a filial da cópia.

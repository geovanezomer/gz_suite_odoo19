# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.22.4.1 — 2026-12-15 (obra ARQ, limpeza 1)

PATCH. Sem migração, sem efeito externo observável.

- Só log: `gz.telefone.mixin.gz_normalizar_telefone` passa a registrar `warning` ("método marcado para remoção chamado") a cada chamada, para a janela de 30 dias; nada mais muda. Teste `test_limpeza_log_0612`.

## 19.0.22.4.0 — 2026-11-12 (pacote 0811r: B1 Definições + B2 "O que falta configurar")

**B2** — MINOR. Sem migração.
- `models/gz_pendencias_pj.py`: "profissional PJ sem empresa" saiu do gz_mcp e mora aqui (os
  campos são deste módulo), somado no ponto `res.company._gz_pendencias()` do gz_base. Mesmo
  texto e gravidade; atalho para Funcionários.

**B1** — PATCH. Só VISTA: o campo escondido continua existindo e valendo (nó com `groups="base.group_no_one"` no lugar de sempre, nada movido — as âncoras das pontes ficam onde estão); nenhuma permissão muda, nada renomeado, sem migração. Fora do modo desenvolvedor, "Mostrar o avançado" reabre a mesma página com `?debug=1` (decisão Q10 de 12/11).
- Definições: ícone de prédio (`company_dependent="1"`) na mensagem do WhatsApp e no rodapé dos PDFs — são da empresa. Nada mais muda.

## 19.0.22.3.0 — 2026-11-11 (pacote 0811n, grupo C: Q9/ENG-05)

MINOR. Sem migração.
- `models/gz_dias_uteis.py` passa a delegar ao `gz_base.dias_uteis` (a função única da suíte). Antes
  o feriado só contava com a biblioteca `workalendar` instalada (sem ela, só fim de semana, com um
  aviso no log — e no ambiente de teste ela não está: os 6 testes de feriado eram pulados). A
  assinatura não muda e o padrão daqui continua o calendário **bancário**; quem importa
  (`gz_mcp.gz_anomalia`, `gz_automation.gz_alerta`) passa a ver os feriados sempre.
- Os testes de `TestDiasUteis` deixaram de ser pulados.

## 19.0.22.2.0 — 2026-10-20 (pacote 2010c: a ficha do contato abre sem o grupo do RH)

MINOR. Sem migração (campo não armazenado; só atributos de campo).

**Defeito (F2-M1 / OBS-i1-1).** O "Profissional" (`gz_profissionais_nomes`, de quem é este CNPJ)
está na ficha de TODO contato (`base.view_partner_form`). Era um compute não armazenado que lia,
como o usuário, o one2many `gz_profissional_ids` para `hr.employee` pelo `gz_pj_partner_id`
(`groups="hr.group_hr_user"`). Sem "Funcionários: Oficial" ninguém abria a ficha de um contato
existente — paciente, convênio, PJ ou contato comum: "Access Error — Failed to read field
res.partner.gz_profissional_ids". Recepção, médico, dentista, enfermagem, administrador da
clínica, secretária e qualquer usuário interno sem RH.

**Correção (sem ampliar acesso).**

| Campo | Antes | Agora |
|---|---|---|
| `gz_profissionais_nomes` | compute como o usuário | `compute_sudo=True`: só o TEXTO (nome de quem presta serviço pela PJ, já visível nas telas de comissão) |
| `gz_profissional_ids` | sem grupo | `groups="hr.group_hr_user"`, como o inverso `hr.employee.gz_pj_partner_id` — o modelo de RH continua fechado |

**Teste:** `tests/test_fj1_profissional_sem_rh.py` (etiqueta `gz_up_fj1`): o interno e quem edita
contatos, sem RH, leem o nome, abrem a ficha e fazem o onchange; o one2many some do `fields_get`
deles e `hr.employee` continua recusado; o RH continua vendo os funcionários da PJ. Falha contra a
19.0.22.1.1 (AccessError). A guarda da ficha inteira por perfil está no `gz_clinica`
(`test_fj1_ficha_por_perfil.py`).

**Mudanças que a equipe vai notar:** a ficha de qualquer contato volta a abrir para quem não é do
RH; o "Profissional" da PJ aparece para todos que abrem a ficha.

---

## 19.0.22.1.1 — 2026-10-16 (upgrade do autoatendimento: exceções justificadas)

PATCH. Sem migração. Só `tests/test_padroes.py` mudou (e o manifesto, pela versão fixada no
plano do upgrade); nenhuma regra de padrão foi afrouxada, e cada exceção nomeia o arquivo ou a
rotina.

| Lista | Entrada | Justificativa registrada |
|---|---|---|
| `ROTAS_PUBLICAS_JUSTIFICADAS` | `gz_clinica_adesao/controllers/pedido.py:*` | as rotas do pedido em andamento saíram de `main.py` para `pedido.py` (movimento puro): mesma justificativa do autoatendimento — código no celular do cadastro, resposta idêntica ao CPF, limites silenciosos, cidade e convênio conferidos no servidor |
| `ROTAS_PUBLICAS_JUSTIFICADAS` | `gz_contratos_clinica/controllers/termos_publico.py:*` | termos assinados por unidade: token de 256 bits só em hash, expira e se revoga, trocado por sessão revalidada a cada pedido; só a unidade do link; download só de termo dela, registrado; 429 por IP; noindex/no-store/no-referrer; sem CPF |
| `CRONS_SEM_TETO_JUSTIFICADOS` | `_cron_resumo_diario` (`gz_clinica_adesao`) | varre `res.company` (uma volta por unidade); os pedidos de cada unidade têm teto um nível abaixo |
| `test_modelos_de_log_recusam_escrita` | `gz.termo.link.log` | o registro de acessos e downloads da página por token (decisão do dono D3) tem de recusar `write`/`unlink` |

**Mudanças que a equipe vai notar:** nenhuma, porque só os testes mudaram.

---

## Exceções justificadas do upgrade clínico (13/10/2026)

Sem mudança de versão: o manifesto continua em 19.0.22.1.0. Só
`tests/test_padroes.py` mudou, com duas entradas novas nas listas de
exceções justificadas. As duas vêm do upgrade clínico do `gz_clinica`
19.0.84.0.0.

| Lista | Entrada | Justificativa registrada |
|---|---|---|
| `ROTAS_PUBLICAS_JUSTIFICADAS` | `gz_clinica/controllers/agenda_ics.py:*` | "token HMAC por consulta; só horário, unidade e endereço": é a rota `.ics` da consulta, para o paciente salvar na agenda dele |
| `GESTOR_COMO_PORTEIRO_JUSTIFICADO` | `gz_clinica/models/painel_indicadores.py:_gz_perfis` | escolhe as ABAS do painel (gestão, recepção, profissional) e não libera dado: os números saem sem sudo, com as regras de acesso do usuário |

Nenhuma regra de padrão foi afrouxada. As duas exceções nomeiam o arquivo,
e a do painel nomeia também o método.

**Mudanças que a equipe vai notar:** nenhuma, porque só os testes mudaram.

---

## A migração que o Odoo ignorava em silêncio

**Descoberto no deploy do VPS, 31/08/2026.**

A pasta era `19.0.71.6.0` e o manifesto `19.0.71.6.19` — dezenove
incrementos de versão sem renomear a pasta.

**O Odoo só roda a migração cuja pasta casa com a versão de destino.**
A minha era ignorada: nenhum erro, nenhum aviso, a migração
simplesmente não acontecia. Todo o trabalho dela — fundir cidades
duplicadas, remover `gz_categoria`, renomear o papel para
"comissionado", recomputar os papéis — nunca rodou.

E o efeito colateral foi pior: cada `tar -xzf` deixava a pasta anterior
no disco, e o Odoo rodava TODAS as migrações entre a versão instalada e
a nova, inclusive as que já haviam falhado. Foi o que travou quatro
tentativas no ambiente local.

### A regra nova

`test_padrao_migracao_pendente_casa_com_a_versao` confere se a MAIOR
pasta de migração casa com o manifesto.

Só acusa quando a diferença está no PATCH: migração de versões
distantes é normal — ela foi aplicada há releases e fica como
histórico. O risco é a pasta que ficou uma versão atrás.

### Achado registrado

`gz_sign` tem o mesmo padrão: pasta `19.0.1.2.0`, manifesto
`19.0.1.2.1`. A migração ajusta chaves estrangeiras e provavelmente já
rodou — mas isso precisa ser confirmado no banco antes de renomear,
porque rodá-la duas vezes teria consequência sobre dado existente.

---

## As três últimas regras refinadas

**900 casos, 3 falhas — e as três eram falso positivo das minhas
próprias regras.**

Regra com falso positivo é regra que alguém desativa. Cada uma ganhou o
recorte que faltava:

**Plugabilidade** — os dois achados no `gz_mcp` são legítimos: aquele
módulo é carregado por ferramenta externa, e o `env.get()` protege
contra chamada antes do registry montar. Escopo limitado a
`gz_clinica` e `gz_portal`.

**`getattr` com nome inventado** — a regra lia DOCSTRINGS. O
`consulta_horarios.py` explica que usa
`getattr(profissional, "duracao_consulta_padrao", 0)`, e o texto sobre
o padrão virou acusação. Agora remove comentários e docstrings antes de
varrer, e ignora atributos do core (`request.cart`, `routing`) e campos
`l10n_*`.

**Campo obrigatório em página oculta** — só acusa `required`
INCONDICIONAL. `required="tipo_titularidade == 'dependente'"` numa
página escondida por `not is_paciente` não é armadilha: quando a
condição do campo é verdade, a página está visível. São condições que
se complementam.

Provar isso exigiria avaliar as duas expressões juntas, o que um
verificador estático não faz.

---

## 19.0.21.5.0 — 2026-08-31 (personificação de usuário)

MINOR: modelo, controller, dois grupos e a faixa.

### Para que serve

Ver o sistema pelos olhos de outro usuário — o portal como o paciente
vê, a fila como a recepcionista vê.

**Não é conveniência.** Metade dos defeitos encontrados em 30/08/2026
apareceu porque quem testava estava logado como interno, e o interno lê
tudo. Os doze 403 do portal só apareceram na suíte, com sessão de
portal de verdade.

### O que faz diferente dos módulos de mercado

Avaliei `auth_impersonate_user` e `impersonate_login`. O mecanismo de
troca de sessão é o mesmo dos dois — três linhas, e está certo. O que
falta neles:

**1. Recusa alvo com mais poder que o autor.** Nenhum dos dois
verifica. Sem a guarda, quem tem o direito de personificar assume a
sessão do administrador — escada de privilégio.

**2. Não personifica profissional de saúde sem permissão dedicada.**
A sessão de um médico dá acesso ao prontuário de todos os pacientes
dele, sem que nenhum saiba. Grupo separado, para quem responde pela
LGPD.

**3. Trilha imutável.** Um dos dois registra; nenhum impede editar.
Aqui `write` e `unlink` recusam — nem para o administrador. Auditoria
que o auditado pode alterar não é auditoria.

**4. Faixa visível.** Nenhum dos dois tem, e é a parte que mais importa
no uso diário: quem esquece que está personificando toma decisão
achando que é outra pessoa.

### Três camadas para a mesma proteção

A ACL não concede `unlink`, o modelo recusa, e a view esconde o botão.
Quem tenta pela interface recebe a mensagem; quem tenta pela API,
também.

### Testes

`tests/test_impersonate.py` — 12 casos, sendo 6 das guardas.

---

## 19.0.21.4.9 — 2026-08-30

PATCH.

### Acrescentado

`TestPadraoComodelNasDependencias` — campo relacional apontando para
modelo de módulo ausente das dependências.

Pegou o terceiro defeito que abortou a instalação em 30/08/2026. É o
mais perigoso dos três: não há tela, não há log, o registry apenas para.

A detecção olha `_name` SEM `_inherit` — quem estende `hr.employee` não
o define, e confundir os dois gerava vinte falsos positivos na primeira
versão.

---

## 19.0.21.4.8 — 2026-08-30

PATCH.

### Acrescentado

`TestPadraoContextoDeView` — **`active_id` lido em `context` de botão**.

Pegou o segundo defeito que abortou a instalação em 30/08/2026, e ele é
traiçoeiro por dois motivos: a mensagem do Odoo fala em direitos de
acesso quando o problema é nome inexistente, e `{'active_id': id}` é o
INVERSO e é perfeitamente válido — define a chave usando `id`, que é
campo.

Por isso a regra procura a LEITURA (`: active_id`) e não a menção.

---

## 19.0.21.4.7 — 2026-08-30

PATCH.

### Acrescentado

`TestPadraoOrdemXml` — **XML ID referenciado antes de declarado**, no
mesmo arquivo.

Pegou o defeito que abortou a instalação do `gz_clinica` em 30/08/2026.
Nenhuma execução de teste pegaria: a base não chega a carregar. Análise
estática resolve em segundos.

Comentários são removidos antes da varredura — o próprio aviso que
explica a regra cita o marcador, e sem isso se acusaria sozinho.

---

## 19.0.21.4.6 — 2026-08-30

PATCH — corrige um defeito que impedia salvar contato.

### Corrigido

- **Marcar "Representante" agora ABRE a aba "Vendas e Compras".**

  A OCA de comissão torna `commission_id` obrigatório quando o contato
  é marcado como representante, e o campo mora naquela aba — que este
  módulo escondia para pessoa física.

  O efeito: uma PF marcada como representante ficava impossível de
  salvar. O Odoo recusava com "Missing required fields" e **não
  apontava nada**, porque o campo inválido estava numa página
  invisível. O sintoma não sugeria a causa — a pessoa marcava "É
  Paciente", salvava, e levava um erro sobre comissão.

  Pessoa jurídica nunca deu erro, porque para ela a aba já aparecia.
  É por isso que o defeito sobreviveu à instalação dos módulos de
  comissão em 23/08 sem ninguém notar.

  A condição do campo (`agent`) é conferida em `_fields` antes de
  entrar na expressão: numa base sem a OCA, `not agent` quebraria a
  view inteira do contato.

- **O diagnóstico de páginas parou de gritar em falso.** Ele avisava em
  TODA view de `res.partner` — inclusive no formulário simplificado,
  que legitimamente não tem essas páginas. Aviso que dispara sempre é
  aviso que ninguém lê, e o verdadeiro se perdia no meio.

### Acrescentado

- Verificação em `tests/test_padroes.py`: **campo obrigatório dentro de
  página que pode estar oculta**. Monta a view final, com todas as
  heranças, e cruza as duas condições — o que nenhuma análise estática
  alcança.
- `tests/test_aba_representante.py`, incluindo o contraponto: o ajuste
  não pode reabrir a aba para todo mundo.

---

## 19.0.21.4.5 — 2026-08-29 (verificações que eram manuais)

PATCH.

### Acrescentado

Três verificações em `tests/test_padroes.py`, todas substituindo
consultas que a auditoria mandava fazer ao container à mão:

- **`_reverse_moves` existe com os parâmetros usados.** O
  `fiscal_cancel_wizard` o chama para gerar a nota de crédito do
  cancelamento de NFS-e. Assinatura mudada apareceria como traceback no
  meio de um cancelamento; agora aparece como falha nomeada.
- **`account.payment.register` tem o write-off.** Se sumir, a baixa com
  encargos volta ao caminho de reserva SILENCIOSAMENTE — e o encargo
  volta a cair fora da conta transitória, exigindo ajuste manual na
  conciliação todo mês.
- **O `gz_portal` cobre os caminhos da base.** Se a introspecção falhar
  e o Odoo tiver acrescentado uma rota, ela aparece aqui.

---

## 19.0.21.4.3 — 2026-08-29 (parte C)

PATCH.

### Corrigido

- Teto por rodada no `_cron_gz_avisar_documentos_rh`.

### Acrescentado

- **Duas regras novas em `tests/test_padroes.py`** — o verificador que
  roda DENTRO do Odoo, com o registry carregado: cron com `search` sem
  `limit`, e compute com consulta dentro do laço. As duas são de defeito
  que não produz erro, e por isso moram num teste e não num script:
  script depende de alguém lembrar de rodá-lo.
  Ambas com lista de exceções JUSTIFICADAS — varredura de `res.company`
  (cinco registros) e compute cujo parâmetro muda por registro. Regra
  que dá falso positivo é regra que ninguém olha.
- Terceira regra: os três modelos de log precisam recusar `write` no
  MODELO, não só no ACL.

---

## 19.0.21.4.3 — estado em 29/08/2026

Primeira entrada. O `VERSIONAMENTO.md` §4 exige `CHANGELOG.md` por
módulo desde a Fase 0, e nenhum dos 24 módulos tinha o arquivo — a
auditoria de 29/08/2026 registrou isso como pendência.

O histórico anterior a esta data não é reconstituído: a versão instalada
no banco governa a execução de migrações, e inventar entradas passadas
daria a impressão de um registro que não existiu. A política vale **a
partir daqui**.

Alterado nesta data: teto por rodada no cron de aviso de
documentos de RH (`_cron_gz_avisar_documentos_rh`).

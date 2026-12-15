# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

Primeira entrada deste arquivo. O histórico anterior à 19.0.5.7.0 não é
reconstituído: é a mesma política dos outros módulos (`VERSIONAMENTO.md`
§4).

## 19.0.5.51.1 — 2026-12-15 (obra ARQ, integração arq_integ1: F3 + limpeza 1)

PATCH. Sem migração. Integra o ramo `arq_limpeza1` (cece261) sobre a F3 (`arq_f3_motor`, d3457f8).
O trabalho da limpeza foi numerado 19.0.5.50.2 no ramo dela, número que a F2 também usou e que nunca
foi publicado; aqui ele entra uma vez só, nesta versão, acima de 19.0.5.51.0 (F3) e de 19.0.5.50.2 (limpeza 1).

- Limpeza: remove `_vinculo_titular` do controlador, `gz.clinica.adesao._gz_por_tempo_recente` sem chamador (conferido no código da suíte, no fonte do Odoo, nos terceiros e nos despachos por nome; e no banco de produção em 06/12).
- Nenhuma regra da F3 muda: as funções removidas não têm chamador também no código da F3
  (conferido por nome, palavra inteira, depois do merge).

## 19.0.5.51.0 — 2026-12-15 (obra ARQ, F3 etapa 3: E5)

MINOR. `_gz_encerrar_abertos_da_familia(motivo, vinculos=None)`: com `vinculos` (R2: quem mudou de
família), só o pedido cujo termo toca essas pessoas.

## 19.0.5.50.3 — 2026-12-15 (obra ARQ, F3)

PATCH (sem efeito externo).

- `cpf_valido` saiu daqui: é o do cadastro do núcleo (`gz_clinica/models/contato.py`), importado
  com o mesmo nome (o site e o balcão não mudam).

## 19.0.5.50.2 — 2026-12-15 (obra ARQ, F2: a fábrica única dos dados de teste)

PATCH (só testes; sem migração).

- `tests/fabrica.py`: a fábrica do pedido — `pedido` (o `_Cenario._pedido` de `test_conferencia`,
  que passa a chamá-la), `pessoa_do_pedido`, `termo_do_pedido`/`simular_termo_assinado` (eram o
  `tests/termo_assinado.py`, que saiu) e `pedido_aprovado` (pelo `action_aprovar`). O termo vem da
  fábrica do `gz_contratos_clinica`; a família, da do `gz_clinica`.
- `test_adesao._Base._cenario`, `test_g1_assinados` (termo e vínculo), `test_0512_adesao` (inclusão e
  relógio), `test_0512_correcao1` montam pela fábrica; `cpf_de_teste`, `_cpf_t5` e o `_cpf` de
  `test_c1_identidade`/`test_conferencia` são os da fábrica do `gz_clinica`.
- Testes: `test_f2_fabrica.py` (etiqueta `gz_f2_fabrica`).

## 19.0.5.50.1 — 2026-12-05 (obra 0512, correção 2: reauditoria 0512a)

PATCH. Sem migração.

- RA-6: encerrar o pedido já aprovado recusa apontando "Tirar do contrato" na ficha (o titular assina o termo), e não mais "desligue o vínculo" (`TEXTO_PEDIDO_JA_APROVADO`).
- RA-8: "Q58" da correção 1 (uma tarefa por responsável) virou REV-Q58 nos comentários.
- Testes: `tests/test_0512_correcao2.py` (etiqueta `gz_0512_corr2`).

## 19.0.5.50.0 — 2026-12-05 (obra 0512, correção 1: canais com a mesma regra)

MINOR. Sem migração.

- Q59 (D4): o "Aprovar" exige o termo assinado (e cada dependente num termo assinado) em TODO canal — a regra saiu do balcão e mora na aprovação (`_gz_exigir_termo_assinado`, chamada por `action_aprovar`).
- Q58: `_gz_portal_link_adesao` — o endereço da adesão pelo site do convênio, para a solicitação de convênio feita no portal.
- Testes: `tests/test_0512_correcao1.py` (etiqueta `gz_0512_corr1`).
- Testes: o pedido levado à aprovação tem o termo ASSINADO (`tests/termo_assinado.py`, `simular_termo_assinado`, no lugar de "tirar o termo do pedido"; `_Cenario._pedido` com o termo assinado por padrão).

## 19.0.5.49.0 — 2026-12-05 (obra 0512, correção 1 da revisão independente)

MINOR. Sem migração.

- Q55: o momento `saida_pelo_proprio` (fila única de mensagens, à PESSOA): o titular avisado por WhatsApp quando o dependente adulto assina a própria saída ("Sair do convênio" e "Virar titular"), só com o primeiro nome de quem saiu. Disparado pelo aviso do núcleo (`_gz_avisar_titular_da_saida`), isolado (`_gz_contribuir`).
- REV-Q58 (recomendação da revisão, não a ARQ-Q58 do dono): a tarefa do termo de um pedido do autoatendimento vai a CADA responsável da unidade do pedido (`_gz_responsaveis_atividade`), não só ao primeiro.
- `test_mensagens`: 21 momentos de processo (+ `saida_pelo_proprio`).

## 19.0.5.48.1 — 2026-12-05 (obra 0512, família e contrato; integração)

PATCH (texto de documentação e testes; nenhum efeito no sistema). Sem migração.

- `lembretes_recepcao.py`: o comentário não cita mais a rotina da idade máxima (saiu do `gz_clinica`, Q48).
- Testes: os dados que põem alguém como titular ganham data de nascimento adulta, relativa a hoje (Q47: só adulto vira titular); `test_0811_rfam` confere que o campo da idade máxima não existe mais.

## 19.0.5.48.0 — 2026-12-05 (obra 0512, família e contrato; pacote 0512a)

MINOR. Sem migração.

- Q50: novo motivo "Saída por engano" no registro para o gestor (`GES/`), com ajuda e exemplo. A frase é obrigatória (diz quem saiu). O prazo de resposta é de 1 dia útil só neste motivo; os outros seguem 2. A tarefa, a mensagem do protocolo ao associado, o cartão e o resumo diário "sem resposta no prazo" leem o mesmo prazo gravado no registro.
- `_gz_responder_ate(empresa, motivo=None)` e `_gz_motivos(empresa=None)`: o prazo por motivo (`dias_uteis` e, com a unidade, `data_resposta`). Sem os argumentos novos, tudo como antes.
- Avaliação de 05/12 (a): no registro de falecimento do titular ou de separação, o botão "Concluir transferência" abre o assistente de transferência do núcleo com o vínculo do titular e o motivo preenchidos (falecimento → óbito; separação → separação, com o dependente do registro como novo titular). Só para gestor e administrador, e só com a família ativa e um dependente ativo para assumir.
- O texto de ajuda do motivo "Separação sem o titular" deixa de dizer que só o titular assina a saída (Q49: o dependente adulto assina a própria saída na recepção).

## 19.0.5.47.0 — 2026-11-28 (obra 2811 "simplificar sem perder"; pacote 0811z10)

MINOR.
Migração `migrations/19.0.5.47.0/post-20-gestor-caixa-tipo.py`: as tarefas abertas do registro `GES/` passam ao tipo "Gestão de contratos" (idempotente).

- F2.1: o registro para o gestor (`GES/`) nasce no tipo "Gestão de contratos" e aparece em "Para o gestor".
- F2.2: a regra de quem recebe é a do núcleo: responsável ativo e interno; sem nenhum, os gestores da unidade; sem nenhum, o administrador. Inativo ou portal não recebe mais tarefa.
- F2.5: o resumo diário traz "Gestor sem resposta no prazo" (o resumo precisa estar ligado na unidade).
- A prévia das Mensagens ao associado mostra o preço do convênio da unidade (antes, "R$ 18,00" fixo). Sem convênio, "R$ XX,XX".
- Definições › Contratos: "Recepção desta unidade" e "Prazo para conferir" foram para o avançado. Os valores continuam valendo.
- Uma lista só de pedidos do site no backend ("Pedidos do site"); o menu Relacionamento › Autoatendimento só no modo desenvolvedor. Glossário: "Pedidos do site", "Registros do balcão (GES/)". Listas vazias explicam o seletor de empresas.
- Testes: a varredura da conferência justifica `client.support` (módulo de terceiro instalado na produção).

## 19.0.5.46.0 — 2026-11-25 (padronização das portas do balcão)

MINOR. Pedido do dono (25/11): um só destino para "Editar contrato" (a ficha com "O que a pessoa quer fazer?"), uma só busca.

- A orientação do "cadastro existente" (titular ativo que vai virar dependente) cita o menu pelo nome
  novo: "Alterar dependentes ou editar contrato".

## 19.0.5.45.0 — 2026-11-25 (ondas 2 a 5 do ciclo do contrato; pacote único com a onda 1)

MINOR.

### Onda 2 · O2A — cancelar o titular fecha tudo o que estava aberto (C7/BUG-04, D3, S2)

- **Pedido aberto da família.** O cancelamento do titular encerra o pedido aberto da família (site e
  "Editar contrato" do balcão) com "Encerrado: contrato cancelado …", pelo `_gz_encerrar` de sempre, sem
  aviso por WhatsApp. O pedido velho deixa de travar o "Contrato novo" do mesmo CPF.

### Onda 2 · O2D — readesão com um rótulo só (C8), multa antiga sem bloquear (D5 revista), quarentena na prévia (C13)

- D5: o pré-cadastro de readesão com multa anterior em aberto recebe um alerta só informativo
  ("o gestor vai tratar; a aprovação segue normalmente"). O gestor ganha o botão "Multa de contrato
  anterior" no pedido (campo `gz_multa_em_aberto`). Nada é mostrado na página do associado.
- C13: a linha em "Conferir na recepção" de quem saiu da família e está na quarentena do plano
  ganha a situação `quarentena`, com a frase da aprovação. Ela não é ligada nem sozinha no envio
  (2611b) nem por "Usar o cadastro existente".

### Onda 3 · T3b/3c — trava cumulativa de identidade (C10); 'ficha exige termo' desligado

- Teste: com a ficha exigindo o termo, a aprovação do pré-cadastro e da inclusão passa (sem mudança
  de código).

### Onda 4 · O4A — porta única no balcão (7 cartões) e glossário único

- Texto da conferência (titular que vai virar dependente) cita o menu novo "Tirar dependente ou cancelar".

### Onda 4 · O4B — Voltar a ser associado pelo CPF, Cancelar a partir da pessoa, código da folha (C6)

- `_gz_pedido_novo`: pela recepção (`identificada`), o CPF de um paciente ARQUIVADO (quem saiu do convênio) é o
  mesmo cadastro (`cadastro_existente_id`, e `titular_id` quando o celular do cadastro prova). Antes nascia como
  pessoa nova e a aprovação esbarrava no CPF único (ou duplicava o prontuário). O site não muda.
- `_gz_ativar_titular`: o pedido que nasceu com contato pendente passa, na aprovação, também para o cadastro
  existente ARQUIVADO (`_gz_cadastro_existente_arquivado`).

### Integração

- Integração: o teste da máscara não depende mais do relógio.

## 19.0.5.44.0 — 2026-11-24 (onda 1 do ciclo do contrato)

MINOR. Plano aprovado em 24/11/2026 (conselho de 20/11, decisões D1–D11 do dono).

### Tarefa A — um titular por UC (P1, D11, S5)

- Só testes: `tests/test_o1a_aprovar_uc.py` (tag `gz_o1a`) — o "Aprovar" do pré-cadastro no Odoo com a UC ocupada no
  mesmo convênio recusa; em outra cooperativa aprova com o alerta.

### Tarefa B — readesão só por contrato novo (D6) e o aceite anterior não se apaga (C2)

- Testes de guarda da D6: a readesão pelo pedido (`_gz_cadastrar_titular` + `_gz_ativar_titular`)
  cria linha nova e não religa a antiga; a família que recomeça (`_gz_reativar_do_encerrado`)
  continua. `tests/test_o1b_readesao_site.py` (tag `gz_o1b`). Sem mudança de código no módulo.

### Tarefa E — falecimento no núcleo (P3/C12)

* Aprovar do pedido de inclusão recusa o titular com falecimento informado ou confirmado (também o registrado depois do envio), com a frase que aponta "Transferir titularidade"; titular e dependente do pré-cadastro com falecimento já são recusados pelo vínculo (BUG-06 / C12).

## 19.0.5.43.0 — 2026-11-20 (pacote 0811z3: fechamentos por origem, nenhum lead sem origem)

MINOR. Campo novo no lead (coluna criada pelo -u); migração de dado (origem e o favorito).
- O lead do autoatendimento que nasce sem origem recebe "Comercial" (`utm_origem_comercial`, que
  reaproveita a "Comercial" criada à mão pelo dono); a recepção continua trocando para "Recepção" e a
  origem de anúncio, quando vem, fica. Na atualização, os leads do autoatendimento sem origem também.
- `crm.lead.gz_assinado_papel` ("Assinado em papel"): algum termo dos pedidos concluídos do lead
  assinado à mão. Filtros "Assinado em papel" e "Fechamentos Comercial" na busca.
- Favoritos: o "Fechamentos Comercial" de 03/11 vira "Fechamentos Geral"; novo "Fechamentos
  Comercial" = o Geral sem os assinados em papel. Os dois abrem por unidade e origem.
- Teste: `tests/test_2011_crm_origem_papel.py`, vermelho contra 0811z2.

## 19.0.5.42.0 — 2026-11-19 (pacote 0811y: o bloco volta a abrir em "Escolha o seu convênio")

PATCH de comportamento, sem migração. (19.0.5.41.0 foi o pacote 0811x, descartado antes de instalar.)
- O bloco do site volta a abrir com "Escolha o seu convênio" (pedido do dono, 19/11), desfazendo o
  "primeiro da lista já escolhido" da 19.0.5.40.0. Com UM convênio só na lista, ele continua
  escolhido; com `?convenio=`, vale o do link. Sem convênio, a página fica com o texto dela.
- Teste: `tests/test_2611u_preco_pagina.py`, vermelho contra 0811w.

## 19.0.5.40.0 — 2026-11-14 (pacote 0811w: chamada por convênio e convênio já escolhido)

MINOR. Campo novo no convênio (coluna criada pelo -u), sem migração de dado.
- Convênio › Autoatendimento: "Chamada no site" (`gz_adesao_chamada`). Escolhido o convênio, o
  bloco troca o trecho da página marcado com `data-gz-chamada` por essa frase (pedido do dono: a
  Cooperaliança não inclui dentista, "Consultas médicas para família"). Em branco: fica o texto
  da página. `/adesao/api/opcoes` manda `chamada` (lista e fixo).
- O bloco abre com o PRIMEIRO convênio da lista já escolhido (antes, só quando havia um só); a
  lista continua em ordem alfabética do nome para o público, e "Escolha o seu convênio" continua
  na lista. Com `?convenio=`, vale o convênio do link, como antes.
- Teste: `tests/test_2611u_preco_pagina.py` (a landing entra no documento antes do bloco
  começar), vermelho contra 0811v.

## 19.0.5.39.0 — 2026-11-14 (pacote 0811v: o preço da landing acompanha o convênio)

MINOR. Acréscimo retrocompatível, sem migração.
- `/adesao/api/opcoes` manda `valor_dependente` de cada convênio (e do fixo, `?convenio=`): o
  campo `valor_dependente` do convênio, a mesma fonte do backend.
- O bloco do site atualiza o preço em destaque da PÁGINA quando o convênio é escolhido: os
  pontos marcados com `data-gz-preco-dependente` (o valor), `data-gz-preco-convenio`
  (", no convênio X") e `data-gz-preco-prefixo="por"` (o "a partir de" vira "por"). Sem
  convênio escolhido, volta o texto da página. Página sem os atributos: nada muda.
- Teste: `tests/test_2611u_preco_pagina.py` (API e navegador 390x844), vermelho contra 0811u.

## 19.0.5.38.1 — 2026-11-14 (pacote 0811u)

PATCH. Só texto do JS, sem migração.
- O título da primeira tela do bloco do site passa de "Cadastro e dependentes" para
  "Pré-Cadastro e dependentes" (pedido do dono, 14/11).

## 19.0.5.38.0 — 2026-11-12 (pacote 0811r, grupo B1: Definições com o rápido à mostra e o avançado recolhido)

MINOR. Só VISTA: o campo escondido continua existindo e valendo (nó com `groups="base.group_no_one"` no lugar de sempre, nada movido — as âncoras das pontes ficam onde estão); nenhuma permissão muda, nada renomeado, sem migração. Fora do modo desenvolvedor, "Mostrar o avançado" reabre a mesma página com `?debug=1` (decisão Q10 de 12/11).
- Definições › Contratos (autoatendimento): 42 → 8 campos à mostra. À mostra: recepção desta unidade (nome, WhatsApp, horário), responsáveis, prazo para conferir, pedir selfie, vendedor dos leads, nome dos pais. No avançado: aviso e rodapé da recepção, cartão de preço, textos de WhatsApp dos termos, horário das mensagens, lembretes, link pessoal, avisar por e-mail, termo sem assinatura, resumo diário e o bloco "site inteiro" (ajuda e limites contra abuso).
- Ícone de prédio nos settings da unidade; a faixa da unidade ganhou o atalho "Mostrar o avançado".
- UX-4: colunas da recepção (nome, WhatsApp, horário, responsáveis; selfie e vendedor opcionais) em "As cinco unidades lado a lado".

## 19.0.5.37.0 — 2026-11-11 (pacote 0811n, grupo C: Q9, PRD-4, Q16, UIX-03/04/05)

MINOR. Sem migração.
- **Q9**: "o gestor responde até…" (`dias_uteis_depois`) e o resumo diário (não sai em feriado
  nacional; sai no dia útil seguinte) usam `gz_base.dias_uteis`.
- **PRD-4**: "Registros para o gestor" vai para "Pendências do gestor" (mesmos grupos).
- **Q16**: `gz.termo.link._gz_historico` aceita `aceitar(item, mensagem)` — filtro antes do limite
  (a Gestão de Contratos o usa para deixar do lead só as anotações de pessoa).
- **UIX-03**: no celular, o erro do "Continuar" rola até o aviso (`scrollIntoView`, só no erro).
- **UIX-04**: rótulos do cadastro do titular (em etapas) e do dependente ligados aos campos (`for`).
- **UIX-05**: "Recomeçar", "Prefiro fazer com ajuda" e o tipo do documento (CNH/RG/CIN) sem `btn-sm`,
  com 44 px de altura mínima (`static/src/css/gz_adesao.css`).

## 19.0.5.36.0 — 2026-11-10 (obra 0811, entrega 3 / 0811c)

PATCH. "Registrar para o gestor" sem responsável vai ao administrador (PRD-1); oportunidade do CRM de titular guarda o número dela (ENG-05); regra de corrigir contato antes da assinatura num lugar só, com prévia (ENG-04); sai a credencial do pedido na junção (ENG-03); texto "Sem contato comprovado" (PRD-6); teste do falecimento no dia da unidade.

## 19.0.5.35.0 — 2026-11-09 (obra 0811, lote R-FAM: família, gestor, CPF)

MINOR (modelo novo, sequência, regra, ACL e tela do gestor; sem migração). Depende do núcleo
(`_gz_registrar_falecimento`, `_gz_recebe_mensagens`, a junção de contatos) e do N2b (momento
`protocolo_gestor`, `_gz_adesao_numero_errado`, `_gz_adesao_e_parte`) — deploy no mesmo `-u` (CD-15).

* **Registrar para o gestor** (`models/registro_gestor.py`, `gz.clinica.registro.gestor`): protocolo
  `GES/AAAA/nnnnn`, 6 motivos (o 5 = "Separação sem o titular", O9), frase até 200 letras, unidade e
  família conferidas no modelo, recusa sem responsável cadastrado (PRD-8), tarefa a cada responsável
  com o prazo escrito (2 dias úteis no dia da unidade; respondida por um, as outras fecham),
  falecimento pelo núcleo, protocolo ao associado só a contato comprovado e nunca no falecimento nem na
  separação (a prova guarda "WhatsApp de {nome}", nunca o número — CD-2). Imutável. Tela no Odoo:
  Relacionamento › Registros para o gestor (gestor e administrador).
* **Contratos desta família** (`models/familia_termos.py`): `_gz_termos_da_familia` (vínculo e pedido),
  nome/detalhe/selo escritos (PRD E2/PRD-10) e o porquê do "Enviar ao associado" desligado (E5).
* **Fez 18 sem CPF** (`models/lembretes_recepcao.py`): `_gz_dependentes_sem_cpf_maiores(empresa)`, no
  dia da unidade, sem depender da idade máxima, sem quem faleceu.
* **Junção de contatos** (`models/credencial_pedido.py`): o pedido em andamento é credencial ("pedido"
  na lista do núcleo, com o nome e a saída na recusa).

## (versão no fechamento da obra) — 2026-11-08 (obra 0811, lote N2b: a troca de contato)

MINOR (campos novos no pedido e na fila; dois momentos de mensagem; sem migração). Depende do
núcleo da troca de contato do `gz_clinica` (lote N1a) — deploy no mesmo `-u` (CD-15).

* **Ganchos do núcleo** (`models/contato_adesao.py`): `_gz_contato_protegido` (o contato nascido no
  pedido, `gz_cadastro_pendente`, não é protegido até a aprovação); `_gz_contato_trocado` (em cada
  pedido aberto do titular: links e códigos caem — `_gz_revogar_credenciais` —, celular/e-mail do
  pedido passam ao novo, convites expiram, o termo a assinar vai de novo; a troca de celular C1-1
  fica resolvida); `res.company._gz_contato_nome_unidade/_telefone_unidade/_responsaveis`.
* **UM "assinar" por troca**: o do pedido (manual: a troca é ato da equipe, sai também no modo
  restrito), depois de as credenciais caírem; a reentrega do link que a ponte
  `gz_contratos_clinica` (N2a) faz na mesma troca passa pela origem (`_gz_sign_entrega_propria`),
  que, com a marca `gz_contato_troca`, não põe outro na fila. Termo recusado ou vencido: nenhum
  (o termo novo é da equipe). Índice `res.partner.gz_adesao_numeros_errados` (servidor): a tela
  de parados não consulta por linha.
* **Aprovação e "Troca de celular confirmada"** pelo método único do núcleo, com a prova do pedido
  (`_gz_prova_do_celular`, `_gz_prova_do_email`): sem prova o cadastro não muda e o pedido avisa
  "use Atualizar contato"; `_gz_ativar_titular` não grava mais celular nem e-mail; a nota não leva
  o número antigo; o botão pede a pessoa presente com o documento (Q2). O lead do CRM ligado na
  aprovação leva o contato do cadastro (o CRM não grava mais o contato do pedido no titular).
* **Número errado** (item 13): `_gz_marcar_numero_errado`, `_gz_numero_bloqueado`,
  `_gz_desfazer_numero_errado`, `_gz_numero_errado_texto`; campos do servidor `numero_errado_*`. A
  fila descarta, o código e o convite não saem, o destino some; a troca de contato solta sozinha.
* **Falecimento** (BUG-08): fila, código (WhatsApp e e-mail) e convite não saem para quem tem
  `_gz_recebe_mensagens()` falso.
* **BUG-12**: no pedido de titular ativo, as mensagens vão ao celular ATUAL do cadastro.
* **Q3 no site e no balcão** (`_gz_conferir_celular_digitado`, `_gz_pedido_novo`): a regra única do
  núcleo — celular de alguém da equipe recusado; compartilhado segue, com o aviso na conferência.
* **O7 do dono** (antes da assinatura, a edição é livre): `_gz_salvar_edicao(..., celular=)` e o
  e-mail do titular corrigidos pela recepção no pré-cadastro — links e códigos do contato anterior
  caem, o termo é refeito para o contato novo, sem código à parte nem aviso ao anterior; recusa
  depois de assinado, na inclusão (contato do cadastro) e para contato da equipe.
* **Momentos à pessoa** (sem pedido, ao contato atual do cadastro): `protocolo_gestor` e
  `segunda_via` (PRD §5-A3, A5); `gz.clinica.adesao.envio.partner_id`.
* BUG-11: a recusa do CPF de dependente diz os 2 passos. `chave_celular` vem do `gz_clinica`.
* **Revisão do lote (rodada 1, 09/11):** `gz_cadastro_pendente` virou campo do servidor (só com a
  marca `gz_adesao_cadastro_pendente`, também em `sudo`) e a proteção do contato só sai com a
  marca + nenhum vínculo de titular ativo + o pedido aberto que criou o contato; BUG-12 com uma
  regra só (`_gz_celular_do_cadastro_atual`) para mensagens e códigos — fixo no cadastro vale o
  celular do pedido; o "assinar" da troca respeita a espera de 7 dias do termo de alto impacto
  (`_gz_termo_bloqueio_envio` da ponte); o e-mail de alguém da equipe (ativo ou não) é recusado
  no site com a frase neutra (`_gz_conferir_email_digitado`, regra do núcleo); a 2ª via tem link
  PRÓPRIO (`gz.clinica.adesao.copia`, rota `/adesao/copia/<token>`: 30 dias a partir do envio,
  eletrônico ou papel, `no-store`, `no-referrer`, abertura registrada) e o texto do PRD A5; a
  correção O7 recusa também quando o titular já assinou e falta a empresa; notas sem dígitos do
  celular; a chave da fila à pessoa inclui a pessoa; o "Número errado" derruba o convite da ficha;
  `juntar` (higiene) importado no topo.
* **Re-revisão (rodada 2, 09/11):** o e-mail de alguém da equipe é conferido só quando MUDA e
  contra a pessoa certa (`_gz_pessoas_do_pedido`, ou `pessoa=`; o registro em memória sem pessoa —
  a prévia do Editar da área — não confere), com a frase pelo CANAL (`CANAL_PAGINA`/
  `CANAL_EQUIPE`), não pelo tipo do usuário; a cópia do termo: fora do log de requisição
  (`log_tokens`) e da fila, revogável (troca de contato, "Número errado" do cadastro e
  `gz.clinica.adesao.copia._gz_revogar_da_pessoa` para o "Não pediu"), só vale quando a mensagem
  sai (nasce inativa), teto de aberturas por hora e guarda de 12 meses do registro; a 2ª via só
  para CELULAR; `default_gz_cadastro_pendente` recusado e a junção de contato de pré-cadastro
  aberto com o motivo; `_gz_titular_ja_assinou` compara com o contratante; `_gz_email_de_usuario`
  pela regra do núcleo; o chatter do pedido sem dígito do número; na troca, os leads do CRM
  recebem o contato novo sem a linha "anterior → novo" no histórico.
* **Re-revisão (rodada 3, 09/11):** o `t_email` gravado pelo parcial não conta mais como e-mail
  "atual" (a Q3 do e-mail vale no `titular` e no envio); o padrão do `canal` em
  `_gz_validar_titular`/`_gz_salvar_titular` é `CANAL_PAGINA` (a equipe passa `CANAL_EQUIPE`); o
  envio (`_gz_conferir_titular_salvo`) confere com a frase da página; o expurgo só tira a cópia
  velha quando a última abertura dela também passou dos 12 meses.

## 19.0.5.26.0 — 2026-10-24 (FR13: prazo para conferir com limite)

PATCH (achado em produção). Com `gz_adesao_prazo_horas = 999999999` a conta do prazo estourava
(`plan_hours` desiste depois de 1400 dias; o prazo corrido estoura o `datetime`) e o prazo do pedido
ficava com o carimbo antigo: a área mostrava "prazo vencido" em todos e a frase dizia "em até
999999999 horas de expediente".

* "Prazo para conferir (horas)": de 1 a 720 (mensagem clara ao salvar); valor de fora já gravado
  vale o limite mais perto (`_gz_adesao_prazo_horas_efetivo`), em `_gz_prazo` e na frase do prazo.
* Mudou o prazo (ou o "Contar só horário comercial") da unidade: o prazo dos pedidos ABERTOS na
  conferência é refeito com o valor novo, sem aviso (`_gz_adesao_recalcular_prazos`); o que volta a
  ficar dentro do prazo deixa de ser "atrasado".
* Migração `post-10-fr13-prazo`: a mesma recomputação, uma vez, com o valor atual de cada unidade.

## 19.0.5.25.0 — 2026-10-24 (FR9: pedido com o termo assinado em papel)

MINOR (campo novo `assinatura_papel`, sem migração).

- `_gz_pedido_novo(..., sem_celular=True)` (só o servidor, a recepção): o pedido nasce "Preenchendo"
  sem celular e com `assinatura_papel` (campo do servidor: a equipe não grava por RPC nem por padrão).
- No envio, o termo do pedido em papel é só o DOCUMENTO para imprimir (sem pedido no gz_sign, fora da
  fila do envio); nenhuma mensagem vai à pessoa (`_gz_avisar` ao solicitante calado: a porta
  única das mensagens) — nem o "recebido", nem o "em aprovação", nem o "aprovado" (DECISÃO A VALIDAR).
- O termo assinado em papel leva o pedido a "Para conferir" pelo caminho de sempre; o PDF do "termo
  assinado" (e-mail à unidade, download da conferência) é o papel anexado; a lista dos termos diz
  "Assinado em papel" e "Baixar o termo assinado em papel".

## 19.0.5.24.0 — 2026-10-22 (FW2b: FW2-M1 — CPF com cadastro, o código só aos canais do cadastro)

PATCH de segurança (sem migração). Auditoria de segurança da FW2 (FW2-M1) e decisão do conselho
(opção a): CPF que JÁ tem cadastro recebe o código SÓ pelos canais DO CADASTRO — o WhatsApp do
celular cadastrado e o e-mail cadastrado, se houver; nunca o e-mail digitado na hora (com o cadastro
sem e-mail, quem só sabia o CPF digitava o próprio e-mail, recebia o mesmo código e assinava no nome
do titular, com a prova dizendo "WhatsApp e e-mail").
- Cadastro sem e-mail: só o WhatsApp do cadastro. Ele falhou (ou o disjuntor está aberto): "Não
  conseguimos enviar o código agora. Procure a recepção da sua unidade ou tente mais tarde." — sem
  dizer nada do cadastro; o código não vale.
- Troca de celular ("Não tenho mais esse número", cadastro sem celular): o código vai só ao celular
  informado, como antes da FW2 (o termo continua esperando a equipe confirmar a troca); nenhum
  e-mail recebe o código.
- O e-mail digitado continua o do pedido (`t_email`): a conferência recebe o alerta, e ele só entra
  no cadastro na aprovação (onde estava vazio). CPF novo: o celular e o e-mail digitados, como na FW2.
- A prova registra só os destinos usados; o celular só conta como confirmado se o WhatsApp aceitou.

## 19.0.5.23.0 — 2026-10-22 (FW2: CPF, depois celular e e-mail; código pelos dois canais)

MINOR (modelo novo `gz.clinica.adesao.codigo`, campos novos; migração `post-10-celular-confirmado`).

### O que muda para quem usa
- **O funil:** tela 1 = convênio e CPF (como estava); tela 2 = **celular E e-mail** na mesma tela,
  os dois obrigatórios (formato conferido na página e no servidor); depois o código, na mesma tela.
  O e-mail da tela 2 é o do titular: a etapa "Seus dados" não pede o e-mail de novo (continua
  obrigatório). A correção do pedido (alterar dados) continua com o e-mail.
- **O código vai pelos dois canais, o mesmo código:** o e-mail primeiro e na hora (remetente: o
  e-mail da unidade), depois o WhatsApp com espera curta e disjuntor — no código do pedido, no de
  ver/alterar/assinar (o "código novo" depois do Corrigir/Devolver da Gestão de Contratos), na troca
  de celular e nos reenvios. Assunto: "Seu código de acesso Convsul" (sem o código).
- **O aviso da tela** conforme o resultado de cada canal (o texto do dono para o WhatsApp
  indisponível); os dois falharam → a frase honesta e "Tentar de novo", sem perder o que foi
  digitado. Botões "Reenviar código" e "Corrigir celular ou e-mail".
- **Contra bombardeio:** o mesmo destino de novo em menos de 30 s (duas abas, duplo clique) devolve
  o aviso do envio que acabou de sair, sem mandar outro; tetos por CPF (24 h), por e-mail de destino
  (24 h, "Códigos enviados ao mesmo e-mail", padrão 6) e por conexão (1 h, padrão 20) — Definições ▸
  Contratos ▸ Limites contra abuso.
- **Celular não confirmado:** o código confirmado que chegou só por e-mail não confirma o celular
  (`celular_nao_confirmado` + alerta na conferência); a assinatura com a autenticação prévia leva o
  método e o resultado de cada canal ao gz_sign.
- **Para onde vai o e-mail (DECISÃO A VALIDAR):** CPF que já tem cadastro com e-mail → o e-mail DO
  CADASTRO (o e-mail digitado fica no pedido; diferente, alerta na conferência); cadastro sem e-mail →
  o digitado, com alerta; e-mail de usuário do sistema nunca recebe o código de outra pessoa.

### Técnico
- `models/codigo_canais.py`: `_gz_disparar_codigo` (substitui o de `adesao.py`), tetos, registro
  `gz.clinica.adesao.codigo` (30 dias; limpo pela rotina diária), `_gz_codigo_confirmado`.
- Rotas `/adesao/api/celular` (agora com `email`), `reenviar`, `celular_atualizar`,
  `pedido/codigo_enviar` e `assinar_codigo_enviar` devolvem `aviso`, `situacao`, `whatsapp`, `email`.
- Migração 19.0.5.23.0/post-10: marca `celular_confirmado_wa` nos pedidos que já passaram do código
  (antes da FW2 o código era só WhatsApp).

## 19.0.5.22.0 — 2026-10-22 (FW1: modo restrito do WhatsApp)

MINOR. FW1 — modo restrito do WhatsApp na fila do autoatendimento.

- Mensagem automática com o restrito ligado nasce (ou, vencendo, fica) "Não enviado (WhatsApp
  restrito)" — estado novo `restrito`, final: não sai depois, nem ao voltar para Normal.
- Sai: o código (`codigo=True`) e o envio manual — campo novo `manual` no envio, gravado pela marca
  `gz_wa_manual` (Reenviar não entregues, "Enviar pelo WhatsApp" do pedido de documento, convite da
  ficha, Reenviar da página dos termos e da Gestão de Contratos).
- "Reenviar mensagens não entregues" reenvia também a retida; o pedido mostra, discreto,
  "Mensagem automática não enviada (WhatsApp restrito). Use Reenviar se precisar." (`gz_wa_retida`).
- Telas: no restrito a página não promete o WhatsApp — a cópia "chega no seu e-mail", o "assine
  depois" fala do código, o "Enviar depois" não diz que mandou; o "Reenviar" da página do associado
  explica que o link não vai pelo WhatsApp agora.
- As rotinas não têm mais `active` no XML (o `-u` não religa a rotina desligada). Sem migração.

## 19.0.5.21.0 — 2026-10-22 (FR4: o termo novo do pedido "Só titular")

PATCH de comportamento (sem coluna, sem migração). Vai no `-u gz_clinica` (que já recarrega este
módulo).

- **Auditoria funcional do r3, S.3-1 (MÉDIO):** `_gz_refazer_termos` montava o domínio dos termos
  novos com a precedência implícita (`["|", "&", A, B] + [C, D]` = `((A e B) ou C) e D`): no pedido
  "Só titular" (nenhum dependente a refazer) o termo novo do titular, criado, não era achado — o
  "Gerar novo termo" dizia "O termo não foi gerado" e a correção da Gestão de Contratos desfazia
  tudo. Agora o OU é explícito (`Domain`). Os outros domínios com `"|"` do módulo foram conferidos
  (expressões completas; sem o mesmo padrão).
- Teste: `tests/test_fr4_so_titular.py` (tag `gz_up_fr4`).

## 19.0.5.20.0 — 2026-10-22 (FR3: ganchos do "Corrigir" e o "O que mudou" no site)

MINOR. Sem migração. Ganchos com o PADRÃO igual ao comportamento de antes: sem o
`gz_portal_recepcao`, tudo funciona como na 19.0.5.19.0.

- `_gz_situacao_termo(termo, estados)` (conferencia.py): o rótulo de cada termo na lista "Termos"
  da conferência (a área diz "Substituído por … em …" / "vale até … ser assinado").
- `_gz_dominio_sem_assinatura_extra()` (rotinas.py): filtro extra do encerramento automático dos
  pedidos sem assinatura (30 dias). Padrão `[]`; a área tira os pedidos cujo termo assinado está
  "em substituição" (CT1: quem estava regular não cai).
- **Site, "Revise e assine" (T5): o bloco "Confira o que mudou"** (`blocoMudou`,
  `data-gz-mudou`): mostra o antes → depois que o SERVIDOR mandou em `revisar.mudou`
  (`mudou_titulo`, `mudou_texto`, `mudou_nota`, `mudou_aviso`); sem a chave, nada aparece.
- Testes: `tests/test_p3_ganchos_r3.py`.

## 19.0.5.19.0 — 2026-10-22 (P1 da Gestão de Contratos: ganchos, CPF por idade, varredura RPC)

MINOR. Sem migração: um campo novo (`t_sem_email_motivo`, coluna criada pelo `-u`), dois momentos
de mensagem novos (semeados em toda unidade pelo `_gz_adesao_mensagens_semear` de sempre, no
`data/dados.xml`). Os ganchos são pontos de extensão com o PADRÃO igual ao comportamento de antes:
sem o módulo novo (`gz_portal_recepcao`), tudo funciona como na 19.0.5.18.0. O que já está gravado
não muda (decisão A5: N11 e Ce3-M1 corrigidos daqui em diante).

### FP1 — CPF do dependente por idade no site (F7)

- **Regra do servidor** (`_gz_validar_dependentes_do_site`, a mesma do envio e da alteração): o CPF
  do dependente é obrigatório a partir de **18 anos completos** e opcional abaixo
  (`gz.clinica.adesao.dependente._gz_validar(exigir_cpf="por_idade")`). A idade — e o "nascimento
  no futuro" — contam na data da **unidade** do pedido (`res.company._gz_hoje`), não na do servidor
  (UTC) nem na do aparelho: às 22h30 de 21/10 em São Paulo, quem nasceu em 22/10/2008 ainda tem 17.
  Dois menores sem CPF não são "o mesmo CPF" (a comparação só vale para CPF informado); CPF
  repetido, igual ao do titular ou inválido continuam recusados. O titular continua sempre com CPF.
- **Tela:** o nascimento já vinha antes do CPF; agora o CPF acompanha a idade — maior de 18:
  "CPF", obrigatório; menor: "CPF (opcional)" com a dica discreta "Costuma estar na certidão de
  nascimento.". A página conta a idade pela data que o servidor manda (`hoje` e `idade_cpf` no
  `_gz_info_formulario`, a data da unidade); sem ela (página antiga em cache), como antes.

### FP1 — ganchos da FR0 (§7.1) para a Gestão de Contratos

- **H1** `_gz_pode_capturar()`: o papel de quem captura no balcão (padrão = a equipe,
  `GRUPOS_EQUIPE`). O `check_access("write")` continua antes: o portal por RPC segue recusado.
- **H2** `_gz_pedido_novo(cpf, convenio, empresa, valores, identificada, celular, autor)`: a
  decisão "cadastro novo ou inclusão" pelo CPF saiu do controller (`_identificar`) para o modelo —
  titular ativo → inclusão; dependente ativo → recusa; cadastro existente → `cadastro_existente_id`
  e os alertas. Com `identificada` + `celular`, o pedido já nasce "Preenchendo" com o celular da
  pessoa; com `autor`, a nota "Contrato preenchido pela recepção por X". A rota do site só chama
  (os limites por navegador e conexão ficam nela) e responde igual. As consultas pelo CPF também
  (`_gz_paciente_por_cpf`, `_gz_vinculo_titular_do_cpf`).
- **H3** (A8) `_gz_validar_titular(sem_email_motivo=)` e `_gz_salvar_titular(sem_email_motivo=)`:
  parâmetro só do servidor (nenhuma rota da página o repassa). Com o motivo (5 a 200 letras), o
  e-mail vazio passa; o motivo fica em `t_sem_email_motivo` (campo novo, só leitura, no formulário
  quando preenchido), vira alerta "Sem e-mail: <motivo>." e nota no histórico; o envio reconfere
  com o motivo salvo. No site, o e-mail continua obrigatório. A idade do titular (18 anos) passou a
  contar na data da unidade.
- **H4** (Ce3-M1) `_gz_refazer_termos`: na inclusão cujo termo era a ADESÃO do titular (a junção do
  `_gz_termo_criar`), recusado/vencido/cancelado esse termo sem nenhuma adesão do titular assinada
  ou viva, o termo novo refaz também a adesão, com os dependentes (`_gz_adesao_do_titular_a_refazer`).
  Antes ele refazia só a inclusão e o aceite do titular ficava "pendente" (multa zero).
- **H5** `_gz_lembrete_previsto(momento, agora)` → `(quando, False)` ou `(False, motivo)`: a conta do
  próximo lembrete sem gravar; o `_gz_lembrar` passou a usá-la (a mesma regra, os mesmos horários).
- **H6** `_gz_salvar_edicao(autor=, sem_email_motivo=)`: a correção feita na recepção, a pedido da
  pessoa — a nota "Corrigido na recepção por X" (X é a autora), o aceite do associado não é gravado
  (ele aceita ao assinar), o aviso à equipe "corrigido na recepção" e a mensagem "Pedido corrigido
  pela recepção" (H7). Sem `autor`, como sempre.
- **H7** momentos novos `corrigido_recepcao` ("a recepção corrigiu o seu pedido (campos)… Não pediu
  esta correção? Avise já a recepção") e `devolvido` ("a recepção pediu uma correção: <motivo>.
  Corrija pelo link"), do processo, com o link do pedido; não valem mais com o pedido encerrado.
  Variável nova `{campos}`.
- **H8** (N11) `_gz_ativar_titular`: depois de ativar o titular (a adesão nova do `gz_clinica`, que
  reabre o aceite), reaplica o efeito da adesão ASSINADA do pedido (`_gz_reaplicar_aceite_assinado`):
  o aceite volta "aceito", com o PDF assinado, e a multa de permanência vale. Antes, todo
  pré-cadastro assinado e aprovado ficava com o aceite "pendente". Os aprovados antes desta versão
  não mudam (lista para decisão caso a caso nas notas da entrega).

### FP1 — varredura de RPC

- `tests/test_rpc_privado.py`: todo método público de `models/` que chega a superusuário (`sudo`,
  `with_user(SUPERUSER_ID)`, `env(su=True)`, `api.Environment(…SUPERUSER_ID…)`, direto ou por
  ajudante) tem de estar na lista de exceções com a conferência que vem antes. Na 19.0.5.18.0: 18
  métodos, todos com a conferência antes — nada a corrigir; o teste trava o próximo.

## 19.0.5.18.0 — 2026-10-21 (pacote 2110b: ajustes do dono no funil curto)

MINOR. Sem migração (nenhum campo novo; só regras do site, textos e telas). O que já está gravado
não muda: pedido antigo sem e-mail ou com dependente sem CPF continua valendo no balcão e na
aprovação; só o que é ENVIADO pelo site passa a exigir.

### FN1 — ajustes do dono (21/10/2026 13:12; `decisao_n.md`)

- **E-mail do titular obrigatório no site.** T3 "Seus dados" e a correção dos dados pela alteração
  do pedido (os dois por `_gz_validar_titular`): sem e-mail → "Informe o seu e-mail (ex.:
  nome@gmail.com)."; formato errado (sem @, sem o final com 2+ letras, com espaço, dois endereços
  colados) → "Confira o e-mail: ele precisa ter o @ e o final (ex.: nome@gmail.com)." O rótulo é
  "E-mail", sem "Opcional"; a página confere antes, o servidor confere sempre. A inclusão de
  dependente de titular já cadastrado (sem T3) não pede e-mail; a aprovação e o balcão não exigem.
- **CPF do dependente obrigatório no site** (cadastro, inclusão e alteração): uma regra só,
  `gz.clinica.adesao._gz_validar_dependentes_do_site` (o envio `/adesao/api/enviar` e
  `_gz_salvar_edicao` usam a mesma): CPF presente, dígitos verificadores, diferente do CPF do
  titular e sem repetir entre os dependentes do pedido (o envio não conferia o repetido; agora
  confere como a alteração). `gz.clinica.adesao.dependente._gz_validar` ganhou `exigir_cpf`
  (padrão desligado: fora do site, segue opcional). As regras que já existiam para o CPF do
  dependente (paciente existente, "conferir na recepção"…) continuam na ligação das linhas. Na
  página o CPF saiu de "Mais dados (opcional)" e foi para o bloco principal; "Mais dados
  (opcional)" ficou só com o sexo. Dependente gravado sem CPF num pedido antigo: ao enviar uma
  alteração pelo site (a lista vai completa), o CPF dele passa a ser pedido ("Informe o CPF de
  <nome>."). A ficha do paciente (balcão) não muda.
- **Tela das fotos (T6): o aviso virou ALERTA** (caixa amarela de atenção, ícone, `role="alert"`
  sem roubar o foco do título): "Atenção: a liberação do seu cadastro para agendar consultas e
  exames depende do recebimento destes documentos. Envie agora, depois pelo link que chega no seu
  WhatsApp, ou leve à recepção da <unidade>." (`_gz_docs_alerta`). O "Ainda falta" da tela final
  (depois de "Enviar depois", "Levo na recepção", e na página do gz_sign) mostra o MESMO alerta no
  lugar de "Sem eles, a aprovação fica parada." Sem prazo prometido.
- **Sem "Prefiro fazer com ajuda" depois de assinado**: a T6 não tem mais o botão (a tela final já
  não tinha; a recepção da unidade está no alerta e no "Precisa de ajuda?"). Antes de assinar,
  continua.
- **"Convênio Convênio Coopera"**: a página só põe "Convênio " antes do nome quando o nome do
  convênio não começa com "Convênio" (sem diferenciar maiúsculas nem acento) — T1 com convênio
  fixo, T2, T3, T4, T5 e as etapas da correção.
- **"Falta só 2 fotos" → "Faltam só 2 fotos"** (1 foto: "Falta só 1 foto"; 3 com a selfie). O título
  vem do servidor (`_gz_fotos_titulo`), pela contagem de `_gz_fotos_quantas` (a mesma do "assim
  que recebermos as N fotos": o verso do RG conta junto com o documento).
- Testes: `tests/test_n1_ajustes_funil.py` (`gz_up_fn1`) e os tours `gz_adesao_fluxo_curto`
  ajustados (e-mail, CPF do dependente no bloco principal, alerta, sem o botão de ajuda na T6 e na
  tela final, sem "Convênio Convênio" com o convênio "Convênio Coop Auto" / "CONVENIO Coop Auto").
  Testes antigos que mandavam dependente sem CPF ou titular sem e-mail pelo site ganharam o dado
  (mudança pedida).

### FN3 — a fila do processo reconfere o pedido na hora de enviar (21/10/2026; `decisao_n3.md`)

Sem migração e sem coluna nova. Corrige a 2110a em produção.

- **Defeito**: no funil curto o pedido é ENVIADO na T4 e ASSINADO na T5, com a pessoa ainda na
  página. A rotina da fila roda logo depois de cada fato e mandava o "Falta 1 passo: assinar o
  termo" (o "Pedido recebido" do fluxo antigo, em que o envio era o último passo) com a pessoa na
  tela de assinar, e o "enviado para aprovação… ainda faltam: a foto da conta de luz e a foto do
  documento" com ela tirando as fotos. As duas chegavam depois de ela ter assinado e mandado as
  fotos. Na hora do envio elas ainda eram verdade: reconferir só no envio não bastava.
- **A mensagem do passo que a pessoa ainda pode terminar na página espera**: o "Pedido recebido
  (falta assinar)" espera enquanto vale a confirmação do celular na página (30 min desde o código;
  assinou → descartado); o "Enviado para aprovação" do cadastro sem as fotos espera a tela das fotos
  (até a pessoa escolher Enviar agora / Enviar depois / Levo na recepção, ou 30 min desde a T6) e sai
  com o pedido de agora — sem "ainda faltam" quando as fotos chegaram. Pedido de antes da 2110a (sem
  as marcas do funil curto) não espera.
- **Toda mensagem é reconferida no envio** e, se não vale mais, fica "Cancelado (não vale mais)" com
  o motivo na coluna "Motivo" da aba Mensagens: "Descartada: já assinou.", "Descartada: já enviou os
  documentos.", "Descartada: vai levar os documentos na recepção." etc. As mensagens que já estão na
  fila de produção são descartadas assim, pela rotina, sem migração.
- **Os fatos "assinou" e "enviou os documentos"** (e a escolha da tela das fotos, e a captura no
  balcão) reconferem na hora as mensagens pendentes do pedido: descartam as que deixaram de valer e
  soltam as que esperavam a pessoa na página.
- Não muda: a cópia do termo assinado (sai na hora), o "Enviar depois" (o link das fotos na hora),
  os lembretes de documentos de quem assinou sem as fotos, "Levo na recepção" (sem lembretes de
  documentos), os códigos, as mensagens da equipe.
- Testes: `tests/test_n3_fila_reconfere.py` (`gz_adesao_up`, `gz_up_fn3`).

### FN4 — textos depois de assinar (21/10/2026; `decisao_n4.md`)

Sem migração. Os textos padrão (o campo vazio em "Mensagens ao associado") mudam sozinhos; o texto
que a unidade salvou não é regravado.

- **"Levo na recepção"**: o `{faltam_frase}` de quem escolheu levar os documentos diz o que levar,
  com a frase do dono e sem prazo — "Leve a conta de luz e o documento com foto à recepção da
  <unidade>. A liberação do seu cadastro para agendar consultas e exames depende desses
  documentos." (só o que ainda falta: "Leve o documento com foto… depende desse documento.") — em
  vez de "Você pode enviar pelo mesmo link" (`_gz_docs_frase_recepcao`). Vale no texto padrão e no
  texto personalizado que usa `{faltam_frase}`. O documento pedido pela equipe (com link) segue com
  a frase do link.
- **"Enviar depois": uma mensagem só.** O link das fotos sai na hora (como antes) e já diz o que
  falta; o "Enviado para aprovação… ainda faltam… pelo mesmo link" que esperava a tela das fotos é
  descartado — "Descartada: já recebeu o link dos documentos." — pela regra da FN3
  (`envio._gz_por_que_nao_vale`). Sem o link (momento "Documentos que faltam" desligado, sem
  celular), o "em aprovação" sai como antes. O "em aprovação" de um fato posterior (alteração)
  sai. Os lembretes de documentos seguem como estão.
- **O alerta da tela nas mensagens de documentos** (texto padrão de "Documentos que faltam" e
  "Documento pedido pela equipe"): "para aprovar… precisamos de" → "para o seu … ainda precisamos
  de: … A liberação do seu cadastro para agendar consultas e exames depende do recebimento destes
  documentos. Envie pelo link abaixo…".
- **"Convênio Convênio" no servidor**: `com_convenio` (`models/mensagens.py`), a mesma regra do JS
  (só prefixa "convênio" se o nome não começar com "Convênio", sem diferenciar maiúsculas nem
  acento), na mensagem de indicação da tela final, no `{dependentes_frase}` ("Bem-vindo(a) ao …",
  "… já está no seu …") e no exemplo dele na prévia.
- **Situação do pedido** (link pessoal ou CPF): pedido já assinado (`assinado` em
  `_gz_situacao_publica`) não mostra o "Prefiro fazer com ajuda"; no lugar, "Falar com a recepção
  pelo WhatsApp" (a recepção da unidade do pedido). Antes de assinar, e na página de documentos com
  o link vencido, o botão continua.
- **Segurança 2110b (auditoria da n123)**:
  - N-B1: o ENVIO do cadastro pelo site (`/adesao/api/enviar`) reconfere os dados do titular já
    salvos com a mesma regra da T3 (`_gz_conferir_titular_salvo` → `_gz_validar_titular`; as
    fotos ficam de fora); o "salvar a cada Continuar" grava só e-mail válido (o inválido fica
    vazio). Sem e-mail, com dois endereços colados ou sem CEP, o pedido não sai. A alteração já só
    aceitava o titular pela `_gz_validar_titular` (o parcial não vale depois do envio).
  - N-I1: a espera da página (FN3) tem teto — a data de referência no futuro vale como agora, e a
    mensagem não espera mais de 30 min depois de entrar na fila (`registrada_em`).
  - N-I2: fora de `sudo`, a equipe (recepção, gestor) não grava por RPC os campos que só o
    servidor grava (`CAMPOS_DO_SERVIDOR`: `autenticado_em`, `autenticacao_hash`,
    `autenticacao_final`, `funil_marcas`, `docs_escolha`, `docs_escolha_em`, `aceite_em`,
    `assinada_em`, `primeiro_envio_em`) — a mesma trava das fotos; o administrador continua.
- Testes: `tests/test_n4_textos_depois_de_assinar.py` e o tour `gz_adesao_situacao_ajuda`
  (`gz_adesao_up`, `gz_up_fn4`); o teste do "Enviar depois" da FN3 passa a esperar uma mensagem só.

### FN5 — a assinatura nunca falha por causa da fila (21/10/2026; `decisao_n5.md`)

Sem migração e sem coluna nova. Achado da auditoria funcional 2110b: assinando logo depois de
chegar à T5, a assinatura dava erro técnico ("current transaction is aborted"; 3 de 5 pela API).

- **Causa**: o "Falta 1 passo" (recebido) nascia no envio da T4 ANTES da marca `t5` e chamava a
  rotina da fila; a rotina ADIAVA a mensagem (espera da página, FN3) enquanto a assinatura a
  DESCARTAVA (`_gz_fila_reconferir`). As duas transações gravavam a mesma linha da fila; a da
  assinatura recebia "could not serialize access" no `flush` que abre o savepoint dos avisos (fora
  do `try`) e ficava perdida inteira.
- **A `t5` antes do "recebido"**: o envio da T4 indo para "Revise e assine" (`CONTEXTO_REVISAR`)
  marca a `t5` antes de registrar o "recebido" (`funil_curto._gz_programar_aviso_titular`): ele
  nasce esperando a pessoa na página e não chama a rotina. A API antiga (`aceite=True`) não muda.
- **O fato nunca disputa a linha com a rotina**: o que o fato faz nas linhas da fila (descartar,
  soltar, o "imediato" de uma mensagem já registrada) roda linha a linha num savepoint próprio,
  com a linha travada SEM esperar (`SELECT … FOR UPDATE SKIP LOCKED`,
  `envio._gz_mexer_sem_disputa`). A linha que a rotina segura, ou gravou depois do início da
  transação, fica para DEPOIS DO COMMIT (`cr.postcommit`, num cursor próprio, com o erro só no
  log) e, se ainda estiver com a rotina, para a reconferência do envio (`_gz_por_que_nao_vale`,
  `_gz_espera_na_pagina`). Vale para a assinatura, a escolha da T6, as fotos, a captura do balcão e
  o "Enviar depois". O comportamento visível da FN3/FN4 não muda.
- **A rotina também não cai** quando um fato gravou uma linha depois do início da transação dela:
  o lote e cada item são travados num savepoint; no cron, um commit e nova tentativa; fora dele,
  a rodada seguinte.
- **A linha do PEDIDO** (a mesma corrida, medida também na 2110a/`m2` em produção): a rotina grava
  o pedido ao mandar uma mensagem com o link pessoal (`acompanhar_tokens`, nasce no envio); se isso
  acontecia depois do início da assinatura, a gravação da assinatura no pedido era recusada dentro
  do `gz_sign` (que segura o erro) e a transação se perdia. Agora o fato da pessoa (assinar pela
  página, as fotos da T6, a escolha, a página de documentos, o "Capturar" do balcão) trava a linha
  do pedido LOGO NO COMEÇO (`_gz_travar_para_o_fato`, `FOR NO KEY UPDATE`, espera no máximo 5 s):
  a recusa, se houver, vem antes de qualquer gravação e a RPC do Odoo repete a requisição; e a
  rotina não disputa o pedido que a pessoa está gravando (`SKIP LOCKED`: a mensagem sai 1 minuto
  depois, sem gastar tentativa).
- **N4-I1 (segurança)**: o `default_get` do pedido ignora os campos do servidor
  (`CAMPOS_DO_SERVIDOR`) — nem o `ir.default` pessoal de quem está logado nem um `default_*` do
  contexto os preenchem num pedido novo; o valor explícito do servidor continua valendo.
- Testes: `tests/test_n5_fila_sem_disputa.py` (`gz_adesao_up`, `gz_up_fn5`); a concorrência com
  dois cursores de verdade (`TestN5Concorrencia`) fica fora da rodada padrão (`-standard`; roda
  com `gz_up_fn5` ou `gz_adesao_concorrencia`), porque grava o cenário no banco.

### FN7 — fotos e escolha sem perder a sessão no retry; o provedor lento não segura o pedido (21/10/2026; `decisao_n7.md`)

Sem migração e sem coluna nova. Achado da auditoria funcional 2110b (N.3-1): quem tocava "Enviar
agora" logo depois da última foto (ou "Enviar depois" logo depois de assinar) via "Esta página não
está mais com o seu pedido…", embora as fotos tivessem sido salvas.

- **Causa** (conferida em `odoo/http.py` e `odoo/service/model.py`): o Odoo grava a sessão HTTP no
  disco logo depois de a rota responder, ainda dentro da tentativa (`post_dispatch` →
  `Request._save_session`); só depois o `retrying` manda ao banco o que ficou pendente e confirma.
  Com a rotina da fila gravando o mesmo pedido, a recusa do PostgreSQL ("could not serialize") vinha
  nesse último envio; o Odoo repetia a requisição relendo a sessão do disco — já sem a chave das
  fotos (ou vazia, quando o `session_id` tinha sido trocado) — e a repetição não achava o pedido.
- **Correção** (`controllers/main.py`, `pedido.py`, `portal.py`): `gravar_antes_da_sessao` — toda
  rota do autoatendimento que mexe na sessão manda ao banco tudo o que gravou ANTES de responder; a
  recusa, se vier, vem dentro da rota, antes de a sessão ser gravada, e a repetição refaz o fato uma
  vez só com a sessão intacta. Nas rotas: fotos e escolha da T6, assinar pela página, enviar o
  pedido, código (inclusive o do pedido em andamento, que troca o `session_id`), "Assinar agora",
  convite, retomada, identificar (CPF), interesse, recomeçar, "Assinar como…" pelo código e as
  rotas do pedido em andamento que liberam a assinatura, e o atalho do portal.
- A rotina da fila continua sem disputar o pedido nessas rotas (a trava da FN5): medido com o
  servidor e a rotina ligados (0 de 20 erros na `n5`; 6 de 6 na `n4`) e com dois cursores.
- **N6-I1 (segurança 2110b) — o provedor lento não segura o pedido** (`models/mensagens.py`): a
  rotina segurava a linha do pedido (o link pessoal gravado ao montar o texto) durante a chamada ao
  WhatsApp (até 15–30 s); a pessoa que assinava ou mandava as fotos no mesmo pedido esperava 5 s por
  tentativa. Agora, na rotina, o envio é dividido: `_gz_preparar_envio` (conferências e texto) →
  `_gz_reservar_e_soltar_o_pedido` (o envio fica reservado por `RESERVA_ENVIO_MIN` = 10 min em
  `proxima_em`, commit — o pedido gravado e solto —, e a linha do envio travada de novo só se
  continua como foi reservada) → `_gz_mandar` (o provedor, sem nenhuma trava do pedido) → o resultado
  no envio com commit ANTES de gravar no pedido (`_gz_registrar_sem_disputa`: a linha do chatter e o
  aviso de não entregue). Nunca duas: a reserva tira o envio da consulta da rotina e a linha fica
  travada até o resultado; um fato da pessoa que descartou ou soltou o envio nesse intervalo vale.
  Fora da rotina (sem `cron_id`), tudo como antes numa transação só. Medido com o servidor e o
  Evolution levando 8 s: "Enviar agora" na `n5` 6,2–9,2 s (5 repetições da trava); agora 0,10–0,19 s,
  a mensagem uma vez só.
- Teste: `tests/test_n7_sessao_no_retry.py` (a recusa simulada pelo próprio banco, 40001; o provedor
  lento com dois cursores).

## 19.0.5.17.0 — 2026-10-21 (pacote 2110a: funil curto — assinar primeiro, fotos depois, um código só)

MINOR. Sem migração: as colunas novas de `res.company` nascem com o padrão pelo próprio ORM
(`_init_column`: "Pedir selfie" = desligada — o booleano vazio vale falso — e o cartão de preço = o
texto padrão em todas as unidades que já existiam); os campos novos do pedido nascem vazios (pedido
antigo: sem marcas do funil, sem confirmação de sessão, sem escolha de documentos). O estágio do CRM
novo entra pelo `data/crm_estagios.xml` (registro novo num bloco `noupdate`: é criado no update).
Depende da API da FM1 no `gz_sign` 19.0.6.15.0 (`_gz_assinar_por_autenticacao_previa`).

### FM2 — funil curto (21/10/2026; `decisao_m.md` e a mudança do dono das 08:38)

- **O autoatendimento pergunta o CONVÊNIO, não a cidade** (o dono: "alguns convênios pegam um
  'pedacinho' de outras cidades"). T1 = convênio (pelo "Nome para o público", já marcado quando o
  link traz o convênio) + CPF; o "Selecione sua cidade" saiu. A cidade não filtra mais nada:
  `_gz_adesao_convenios` não exige "Cidade atendida" (o campo virou "Cidade (informativa)", não é mais
  obrigatório na ficha e nenhum dado foi apagado), o convite da ficha também não, e o formulário não
  preenche cidade/UF com a cidade do convênio. Quem decide unidade, plano, mensagens e responsáveis
  continua sendo o convênio ("Unidade que atende"). "Meu convênio não está na lista" leva ao
  "avise-me" de sempre.
- **Cartão de preço por unidade** (Definições › Contratos › Autoatendimento, junto das mensagens):
  `res.company.gz_adesao_cartao_preco`, com `{valor_dependente}`, `{valor_titular}` (os valores do
  convênio) e `{plano}` (o plano comercial vigente); variável desconhecida é recusada ao salvar;
  padrão = o exemplo do dono ("R$ 18/mês na conta de luz por dependente. Sem carência para consultas
  e exames. Inclua quantos dependentes quiser." — com o valor do convênio). Aparece na T1 assim que o
  convênio é escolhido.
- **"Pedir selfie" por unidade, PADRÃO DESLIGADO** (`gz_adesao_pedir_selfie`): desligada, a selfie
  some do site, da página de documentos (também quando pedida antes da chave), do "o que falta", do
  assistente "Pedir documento", do botão "Capturar", dos lembretes (a rotina não a conta — antes o
  pedido sem selfie ocupava o teto sem lembrete a mandar) e da aprovação. O pedido antigo que já tem
  a selfie continua mostrando.
- **A ordem nova (T1–T6)**: T1 convênio + CPF → T2 celular e o código (no WhatsApp, o ÚNICO; o campo
  do código aparece na mesma tela) → T3 seus dados numa tela só (nome, nascimento, sexo, e-mail
  opcional, **CEP primeiro** — o ViaCEP preenche rua, bairro, cidade e UF, tudo editável: o endereço é
  livre —, número, complemento, UC; cada campo é salvo quando muda) → T4 dependentes ([Só eu] /
  [+ Adicionar]; nome, nascimento, parentesco e os pais pela chave da unidade; CPF e sexo em "Mais
  dados (opcional)"; total ao vivo) → T5 **revise e assine** → T6 **as fotos**. Inclusão de
  dependente: T1 → T2 → T4 → T5. Sexo continua.
- **T5 — revise e assine, com o código do início** (condições jurídicas 1, 2 e 4): resumo em 3 linhas
  (quanto paga · permanência · se sair, do plano do pedido), "Ler o contrato completo" (`/adesao/termo`,
  o PDF do termo a assinar, só para o pedido desta sessão, com "baixado" na trilha do `gz_sign`), a
  caixa "Li e concordo" e o botão **"Assinar como <nome> (CPF ***.xxx.xxx-**)"**. O código confirmado
  NESTE navegador grava no pedido a hora (`autenticado_em`) e a impressão de um segredo que fica só
  na sessão do navegador (cookie `httpOnly`) junto com o aparelho; vale 30 minutos e só para este
  pedido. Com ela, a página chama a API da FM1
  (`gz.sign.request._gz_assinar_por_autenticacao_previa`) com a evidência (método, ****NNNN, quando,
  IP, aparelho, referência da sessão em hash, o pedido como origem; o gancho
  `_gz_sign_identidade_autenticada` diz o CPF e o celular do pedido). Outro aparelho, a retomada pelo
  link do WhatsApp ou a janela vencida: a página pede o código de novo, uma vez, no celular do pedido
  (o código de ver/alterar). O "Assinar" da tela do pedido, da alteração e da tela final abre a mesma
  T5; a página de assinatura do `gz_sign` continua para quem abrir por ela.
- **Cópia imediata** (momento novo `termo_copia`, processo, na hora): assinado assim, o PDF assinado
  vai ao WhatsApp do pedido com "Não foi você? Avise já a recepção da {unidade}: {número}" (o canal do
  processo não é atendido; a saída é a recepção). O link é o do documento final no `gz_sign`, gerado
  no envio.
- **T6 — as fotos depois**: "Falta só 2 fotos" (3 com a selfie ligada): a conta de luz (foto ou PDF) e
  o documento com foto (CNH, RG frente e verso, CIN; foto ou PDF), pela câmera guiada; cada foto é
  salva na hora (`/adesao/api/fotos`); [Enviar agora] avisa a equipe uma vez; [Enviar depois] fica
  com os lembretes de sempre; [Levo na recepção] avisa a equipe ("use \"Capturar\" em cada
  documento") e para os lembretes de documentos. O aviso: "A validação final do seu cadastro depende
  destes documentos…". A aprovação continua exigindo conta + documento (verso só com RG).
- **Estágio "Assinado — aguardando documentos"** no CRM (`crm_estagio_assinado_docs`, entre a
  "Assinatura Contrato" e o "Em conferência") e em "Contratos parados" (situação "Assinado —
  aguardando documentos" ou "… vai levar na recepção", com WhatsApp, Notas e o "Reenviar link" do
  link de documentos).
- **Medição do funil**: `funil_marcas` (a primeira vez que o pedido chegou a cada etapa: entrada, CPF,
  código, dados, dependentes, assinar, assinado, fotos, documentos completos, aprovado — só o horário,
  sem dado pessoal) e `funil_etapa` (a mais avançada); Relatórios › Convênio › **Funil por etapa
  (autoatendimento)**: quantos chegaram a cada etapa e os minutos desde a entrada (gestor e admin; só
  as unidades do seletor).
- **Prévias de segurança e funcional (antes da tag)**: (M2P-B1) o `session_id` é trocado a cada
  código confirmado (`should_rotate`); a cópia diz "(o link vale por 30 dias)" (o prazo do link é do
  `gz_sign`); quem volta pelo site (convênio + CPF) sem o link e ainda não assinou vê **"Assinar
  agora"** (código no celular do pedido, uma vez, direto ao "Revise e assine"); **[Enviar depois]
  manda o link das fotos NA HORA** pelo WhatsApp (os lembretes seguem depois) e a tela diz "Enviamos
  agora no seu WhatsApp o link para as fotos — vale até dd/mm"; sem os documentos do cadastro, a tela
  final e as mensagens não prometem horário de conferência ("A conferência começa assim que
  recebermos as 2 fotos").
- **A VALIDAR PELO JURÍDICO/DONO**: a frase da cópia ("Não foi você? Avise já a recepção…" em vez de
  "Responda aqui", porque o canal do processo diz "Não responda"); "Sem carência" no cartão padrão é o
  texto do dono (o módulo chama de "prazo para uso do desconto").

## 19.0.5.16.0 — 2026-10-20 (pacote 2010c: câmera e documentos básicos; câmera guiada no site; nome dos pais opcional)

MINOR. Sem migração: os campos novos nascem vazios, e vazio vale como antes — até a 19.0.5.15.0 só
foto era aceita (o tipo do arquivo vazio = imagem), e o pedido sem tipo do documento não fica devendo
verso. A chave "Nome dos pais obrigatório" (FL1) é do `gz_clinica` e nasce desligada em todas as
unidades.

### FK2 — câmera guiada no site: autoatendimento e página de documentos (20/10/2026)

- **Câmera ao vivo no site, também no computador (webcam)**: na etapa "Convênio e documentos" do
  autoatendimento e na página de documentos por link, cada foto tem "Tirar a foto com a câmera", que
  abre a câmera guiada do `gz_clinica` (o mesmo núcleo do balcão) ali mesmo na página: conta de luz
  com a moldura A4 em pé, frente e verso do documento com a moldura do documento ("Encaixe a frente
  da CNH/do RG/da identidade", "Encaixe o verso do RG", conforme o tipo escolhido) e a selfie no oval
  ("Aproxime o rosto", "Abra os olhos"). Confere na hora (nitidez, luz, reflexo, enquadramento) e
  tira sozinha quando tudo fica verde por ~1 s; "Tirar foto" e o timer de 3 s continuam. A foto vai
  sem espelho (a prévia ao vivo só espelha na selfie); selfie 1080 px, documento e conta ≥ 1600 px.
  Tudo no aparelho, nada de CDN (o detector do rosto é o vendorizado do `gz_clinica`, carregado só na
  selfie).
- **"Enviar arquivo" continua**, agora sem o `capture` (o celular oferece a câmera dele ou os
  arquivos; o PDF da conta e da CNH/identidade digital chega). Sem câmera, sem permissão ou fora de
  página segura (https), a câmera diz o que fazer ("A câmera só funciona em página segura
  (https://). Use "Enviar arquivo".") e o arquivo segue valendo.
- **Nada muda no servidor**: o autoatendimento manda pelas gravações parciais de sempre
  (`/adesao/api/titular_parcial`); na página de documentos a foto da câmera entra no próprio campo
  do formulário e o "Enviar" faz o POST de sempre, com as mesmas validações. Sem JavaScript, a página
  funciona como antes.
- **J3-B2** (auditoria funcional da 2010c): as gravações parciais do cadastro saem uma por vez (a
  seguinte espera a anterior; o envio final também espera). Escolher o tipo do documento logo depois
  da foto da conta disparava duas gravações juntas no mesmo pedido ("could not serialize access due
  to concurrent update" no log; o Odoo repetia e o dado ficava certo).
- Arquivos: `static/src/js/gz_adesao_camera.js` (novo), `static/src/css/gz_adesao_camera.css`
  (novo), `gz_adesao.js`, `views/templates.xml` (página de documentos: cada campo num
  `[data-gz-campo]`), manifesto (`web.assets_frontend` inclui `gz_clinica.camera_guiada`; tours no
  `web.assets_tests`).
- Testes: `tests/test_fk2_camera_site.py` (etiqueta `gz_up_fk2`) com dois tours do site e a câmera
  simulada do `gz_clinica` (`canvas.captureStream()`, duas câmeras).

### FL1 — nome da mãe e do pai opcional, com a chave "Nome dos pais obrigatório" por unidade (20/10/2026)

Pedido do dono: "Deixe os campos nome do pai e mãe, opcional no cadastro, e registre isso nas
configurações, para selecionar 'Nome dos Pais obrigatório = ligado / desligado'."

- **A chave**: Definições › Contratos › "Autoatendimento do convênio — o que o associado vê nesta
  unidade" › "Nome dos pais obrigatório", por unidade (a do seletor de empresas), como as outras
  opções do bloco. O campo é do `gz_clinica` (`res.company.gz_filiacao_obrigatoria`, dono da regra
  da filiação), que também a mostra nas Definições da Clínica. **Padrão desligado** em todas as
  unidades, inclusive as que já existem (até a 1910b os dois nomes eram sempre obrigatórios).
- **Ligada** = como a 1910b: o site exige os dois nomes no envio e na alteração do pedido, o
  servidor confere, e o balcão só liga dependente novo com eles.
- **Desligada**: os dois campos continuam no formulário do site (com "Opcional" e "se não souber,
  deixe em branco"), na conferência e na ficha, e podem ficar em branco; o Anexo I do termo imprime
  "Não informado". Preenchidos, valem as mesmas regras de texto de sempre (sem números, ao menos 3
  letras, até 120, invisíveis fora, controle recusado).
- **Qual unidade decide**: a do PEDIDO (`_gz_filiacao_obrigatoria`, a mesma empresa das mensagens e
  da conferência) — nunca a empresa do site nem a ativa de quem grava. A página recebe só o
  booleano (`filiacao_obrigatoria`, nas respostas do código, da retomada e da alteração).
- `_gz_validar(dados, filiacao_obrigatoria=None)`: quem chama passa a chave da unidade do pedido (o
  envio pela rota e a alteração); sem ela, vale a da empresa ativa.
- Testes: `tests/test_fl1_filiacao_opcional.py` (etiqueta `gz_up_fl1`); os testes da filiação da
  1910b (`test_f1_filiacao`, `test_f2_filiacao_vinculo`, `test_ff3_rota_texto`) ligam a chave no
  `setUp`.

### FK3 — botões "Capturar" no pedido pelo balcão (20/10/2026)

- **Capturar no balcão**: no pedido de cadastro novo, "Capturar" ao lado da frente do documento, do
  verso (só com RG), da selfie e da conta de luz abre a câmera guiada do `gz_clinica` no modo de cada
  um (documento, rosto, fatura). Só para a recepção, o gestor e o administrador, e só antes da
  aprovação (preenchendo, aguardando assinatura, pendente de conferência).
- **Quem grava é o servidor** (`gz_capturar_foto`): confere a unidade do pedido (as regras por
  empresa, com as empresas marcadas no seletor) e o papel ANTES de gravar; só as fotos do pedido; o
  arquivo passa pela mesma validação da página (sem EXIF, na orientação certa, PDF só na conta e no
  documento, HEIC e arquivo falso recusados com a frase). Grava em `sudo` com contexto limpo (nada do
  contexto do cliente entra), registra no histórico quem capturou e o quê (sem o arquivo) e põe em dia
  o que falta: sem mais nada faltando, o link de documentos para de abrir.
- **A secretária da conferência não captura**: o fluxo dela é conferir e, faltando arquivo, "Pedir
  documento". A recepção que também confere captura (tem o papel da recepção).
- **Segurança**: fora do `sudo`, ninguém além do administrador grava as fotos, o tipo do arquivo ou o
  tipo do documento direto (o `write`/`web_save` por RPC deixava a recepção pôr qualquer arquivo sem a
  validação e sem registro).
- **Frases de PDF** (J3-B1, auditoria funcional da 2010c): "O PDF da conta de luz…", "…do documento
  (CNH, RG ou CIN)…" — antes "O PDF de a foto…".

### FJ2 — PDF, verso do RG, foto sem EXIF e HEIC com a frase certa (20/10/2026)

- **PDF na conta de luz e no documento** (a CNH digital e a identidade digital saem em PDF). O PDF é
  reconhecido pela assinatura `%PDF-` no início do arquivo, nunca pela extensão; a selfie e o verso do
  RG continuam só foto. O servidor só ABRE o PDF com a biblioteca que o Odoo 19 já traz
  (`odoo.tools.pdf`) para ver se pede senha e contar as páginas — nada é desenhado nem executado — e
  grava o arquivo como chegou, no mesmo limite de tamanho. Recusados, com a frase de cada caso: PDF
  com senha de abertura, corrompido, sem página ou com mais de 10 páginas, e o "arquivo.pdf" que não é
  PDF. (A senha só "de dono", que impede editar ou imprimir e abre sem senha em qualquer leitor, é
  aceita.) O tipo de cada arquivo fica gravado (`foto_conta_tipo`, `foto_documento_tipo`).
- **Conferência**: o PDF aparece no visualizador de PDF do Odoo (`pdf_viewer`) e a imagem como antes;
  o documento mostra o tipo, a frente e o verso lado a lado (o verso aparece com RG ou quando chegou,
  com o aviso "O verso ainda não chegou" quando falta).
- **Tipo do documento antes da foto**: CNH, RG ou identidade nova (CIN) (`tipo_documento`). CNH e CIN:
  só a frente. RG: frente e verso (`foto_documento_verso`, as mesmas regras de acesso das outras
  fotos). O que falta (tela final, mensagens, lembrete da rotina, link de documentos, aprovação) passa
  pelo `_gz_fotos_faltando`: o verso entra só com RG. O "Pedir documento" ganhou "Verso do RG" (já vem
  marcado quando falta).
- **Site e página de documentos**: "Foto ou PDF da conta de luz" e "Foto do documento, ou o PDF da CNH
  digital ou da identidade digital"; no site, o botão da câmera e o "envie o PDF" (sem `capture`, que
  no celular abre só a câmera); na página de documentos, a pergunta "Qual é o documento?" e o verso do
  RG junto (RG sem verso continua pedido pelo mesmo link). O `reduzirFoto` nunca recebe PDF.
- **Foto sem metadados**: toda foto gravada sai sem EXIF (GPS, aparelho), XMP e textos do PNG, na
  orientação certa (a rotação do EXIF é aplicada antes), também pela página de documentos (que manda
  o original do celular). JPEG sem rotação é regravado com as tabelas de qualidade dele. WEBP: o Odoo
  19 não decodifica (o Pillow fica no básico): conferido pela estrutura, sem os blocos `EXIF`/`XMP`.
  O cabeçalho falso de JPEG/PNG (que antes passava) é recusado. `models/arquivos_pedido.py`.
- **HEIC/HEIF do iPhone**: no navegador que não abre, e no servidor, a frase "O formato da foto do
  iPhone não abriu aqui; tire a foto pela câmera desta página." em vez de erro genérico.
- Testes: `tests/test_fj2_documentos.py` e `tests/test_fj2_captura_hoot.py` (roda os testes Hoot da
  captura de foto do `gz_clinica`), etiqueta `gz_up_fj2`.

## 19.0.5.15.0 — 2026-10-20 (pacote 2010a: as marcas do autoatendimento são a sentinela do servidor)

MINOR. Sem migração. Esta versão leva também o que a FF3 e a FF3c fizeram depois da 1910b (seções
abaixo): a 1910b foi instalada com o código da `f2`, sem elas.

### FH1 — as marcas menores do autoatendimento (20/10/2026)

As chaves de contexto do autoatendimento que desligam regra valem só com a sentinela do servidor
(`gz_clinica/models/gz_marcas.py`, `MARCA`):

- **`gz_titular_confirmado`** — só o botão "É a mesma pessoa — aprovar" confirma. Com a chave
  forjada no "Aprovar" comum, a conferência, a recepção, o gestor e o administrador aprovavam o
  pedido cujo nome não confere com o do cadastro do CPF (sem o aviso dos dois nomes), e o celular de
  quem digitou outro nome entrava no cadastro da outra pessoa. Agora o Aprovar para com a mensagem
  de sempre.
- **`gz_sem_crm`** — o freio das rotinas e das migrações que não mexem no CRM. Forjado na gravação
  do pedido (recepção, gestor, administrador), o lead do funil ficava desatualizado.
- **`gz_alterada`** e **`gz_termo_sem_aviso`** (o aviso "alterado pelo associado"; o termo
  recusado/vencido sem mensagem, da migração 19.0.5.8.0) — os caminhos que as leem partem da página
  pública, da assinatura e da rotina, e o estado do termo só o processo grava: por RPC ninguém os
  alcançava. Ficaram com a mesma regra.
- As migrações 19.0.5.8.0 (que já rodaram em produção) marcam com a sentinela.
- Testes: `tests/test_fh1_marcas_adesao.py` (`gz_up_fh1`); os que gravam o pedido sem mexer no CRM
  marcam com `marca_do_servidor()`.

### FF3 — o texto e a lista de dependentes pela rota pública (19/10/2026; depois da 1910b)

F2-B4 e F2-I1 da confirmação de segurança da f2. Sem migração.

- **Surrogate solto sem erro 500**: o `\ud800` do JSON na mãe, no pai ou no nome do dependente
  (`/adesao/api/enviar` e `/adesao/api/pedido/salvar`) passa a ser recusado com a frase de sempre
  ("Confira o nome da mãe de …", "Informe o nome completo do dependente."), sem ecoar o valor — a
  regra de texto é a do `gz_clinica`.
- **`dependentes` que não é lista** no envio (número, verdadeiro, texto, dicionário): "Não foi
  possível ler a lista de dependentes. Recarregue a página e tente de novo." — antes, erro 500 no
  `len()` ou a lista lida letra a letra.
- Uso privado (Co) sai dos nomes; o texto fica na forma composta (NFC).
- Testes: `tests/test_ff3_rota_texto.py` (`gz_up_ff3`).

### FF3c — as marcas de fluxo do autoatendimento são a sentinela do servidor (19/10/2026; depois da 1910b)

Pendência da FF3b (`decisao_f3c.md`). Sem migração.

- O cadastro, a edição e a aprovação marcam as gravações do vínculo com a sentinela do `gz_clinica`
  (`gz_transferencia`, `gz_adesao_nova`, `gz_termos_desligados` = `MARCA`). A aprovação pela
  secretária (que roda em `sudo`) com marcas forjadas no contexto faz o de sempre: a inclusão e a
  adesão ficam no histórico, com as regras do plano.
- `_gz_na_carga_do_modulo` saiu de `models/conferencia.py`: a regra (`install_mode` só para o
  usuário do sistema) mora no `gz_clinica` (`gz_na_carga_do_modulo`) e serve também aos termos.
- Testes: `tests/test_ff3c_aprovacao_marcas.py` (`gz_up_ff3c`).

## 19.0.5.14.0 — 2026-10-19 (entrega 1910b, tarefa FF1: nome da mãe e nome do pai do dependente)

MINOR. Sem migração (linhas de pedidos anteriores ficam sem os dois nomes).

### O que muda para quem usa

- **Página do autoatendimento**: cada dependente ganhou "Nome da mãe" e "Nome do pai",
  OBRIGATÓRIOS no cadastro novo, na inclusão e na alteração do pedido (também para quem já estava num
  pedido anterior, ao alterar). O servidor confere (`_gz_validar`: aparar, sem números, até 120
  letras); a página só ajuda. Os dois só aparecem depois do código, como o CPF e o nascimento.
- **Do pedido ao cadastro**: os dois vão para o cadastro do dependente no mesmo momento que os
  outros dados (antes do termo), e o Anexo I do termo os imprime. Corrigir na alteração do pedido
  corrige o cadastro que a linha criou e refaz o termo (assinado: assina de novo).
- **Cadastro que já existia**: nada muda antes da aprovação; na aprovação ("já está na família"), o
  que o cadastro não tem é completado com o pedido — o que ele já tem não é sobrescrito. A família
  que recomeça (cadastro desarquivado) leva os nomes digitados agora.
- **Conferência**: a secretária vê as duas colunas na aba Dependentes do pedido (só leitura).
- **LGPD**: os nomes não vão para o histórico (o histórico diz só "corrigiu Ana (nome da mãe)"),
  o CRM, o WhatsApp, o e-mail nem a resposta pública da página.

### FG1 — WhatsApp e Notas na aba "Contratos assinados" (19/10/2026; mesma versão, a 1910b não saiu)

Sem migração: o campo novo nasce com o texto padrão em TODAS as empresas que já existem (o ORM
preenche a coluna nova com o `default` ao criá-la, `BaseModel._init_column`).

- **Implementação dos ganchos** da aba dos assinados (`models/pagina_assinados.py`, novo), sempre
  pelo termo que a aba mostraria àquele link: **número** — termo do autoatendimento (tem pedido) → o
  MESMO destino das mensagens do pedido (`_gz_parado_numero`/`_gz_destino_whatsapp`); termo do balcão
  → o telefone do cadastro do titular (o 0 do DDD sai); fixo → "ligue"; sem número → o motivo;
  opt-out → o selo. **Texto**: campo novo por unidade, "Mensagem do WhatsApp (contratos assinados)"
  (`res.company.gz_adesao_whatsapp_assinados_texto`), ao lado do dos parados em Definições ›
  Contratos › Autoatendimento do convênio, com `{nome}`, `{unidade}` e `{termo}`; variável
  desconhecida recusada ao salvar. **Notas**: o mesmo painel dos parados (histórico higienizado por
  `higiene.py`, notas do CRM, motivo da recusa) — termo com pedido: lê o lead ("CRM"), o pedido
  ("Pedido") e o termo ("Termo"), grava no lead (sem lead, no pedido); termo do balcão: lê e grava no
  chatter do termo. Anotação = nota interna, autor "<nome do link> (página de termos)", sem e-mail nem
  notificação. Contador do ícone: anotações do termo, do pedido e do lead.
- **Reaproveitado, não duplicado**: `gz.contrato._gz_pedidos_da_pagina` (o pedido de cada termo, o
  mesmo da situação da página — `_gz_termos_pagina_info` passou a usá-lo), `_gz_celular_de` (o
  telefone de cadastro → WhatsApp, também o do lead), `_gz_anotar_em` (a gravação da anotação, também
  a dos parados), `_gz_anotacoes(..., termos=)` e as funções do texto do WhatsApp
  (`_variavel_desconhecida`, `_texto_whatsapp`, também as dos parados). Comportamento dos parados igual.
- Testes: `tests/test_g1_assinados.py` (`gz_up_fg1`).

### FF2 — correções da auditoria funcional da filiação (19/10/2026; mesma versão, a 1910b não saiu)

Sem migração (nada a converter).

- **F1-B3 — "Conferir na recepção": a recusa do balcão diz onde estão os nomes.** Quando a pessoa já
  era paciente e está num pedido ABERTO do autoatendimento em "Conferir na recepção" com os dois
  nomes digitados pela família, a recusa do balcão (`gz_clinica`, gancho
  `_gz_filiacao_onde_informada`) termina com "A família informou os dois nomes no pedido <nº>, aba
  Dependentes." — sem repetir os valores. A pessoa da linha é achada como a conferência acha
  (`_gz_paciente_do_cpf`), e só nos pedidos que o usuário vê (as regras por empresa do pedido e da
  linha). O cadastro continua sem mudar antes da aprovação (decisão 4 da f1).
- **F1-B1 (lado do autoatendimento):** a trava do vínculo não barra a aprovação — o pedido de antes
  da 1910b (linha sem os nomes, termo assinado, na conferência) continua aprovável.
- **G1-B2 (auditoria de segurança) — o texto que chega pela página** (`_gz_validar`, envio e
  alteração do pedido): "Nome da mãe"/"Nome do pai" que não sejam texto (dicionário, lista, número,
  verdadeiro) → "Confira o nome da mãe de X." — antes, `str()` do objeto ia para o cadastro e o Anexo
  I; os invisíveis e o controle seguem a regra do `gz_clinica` (NUL recusado, sem erro 500). O
  **nome do dependente** passa pela mesma limpeza: lista/dicionário e NUL (erro 500) → "Informe o
  nome completo do dependente."; invisíveis fora.
- **OBS-1 — a recepção e o Administrador da Clínica salvam paciente novo.** Sem "Site › Editor e
  Designer", a ficha nova dava "Failed to write field res.partner.gz_adesao_pagina_ids": o cliente web
  manda, ao criar, todos os campos da tela — o many2many vazio como `[]` (`record.js`,
  `_getChanges`) —, e o ORM confere a leitura do modelo de destino mesmo sem página nenhuma
  (`Many2many.write_real`, `check_access('read')`; `website.page` só tem ACL do designer). A mesma
  causa barrava abrir/editar a ficha pelo onchange ("Failed to read field") e o "Duplicar"
  (`copy_data` grava o many2many vazio). "Páginas com este convênio fixo" é configuração do site: na
  ficha só para `website.group_website_designer`, e `copy=False` (a página fixa de um convênio não
  passa a outro por cópia).
- **F1-B2 aceito como está** (decisão f2): o pedido de antes, já assinado, que a família ALTERA pelo
  link passa a pedir os dois nomes de todos os dependentes da alteração (também os de antes); a linha
  corrigida entra em "assinar de novo" e o termo é refeito — coerente com "os novos precisam conter".
  O termo antigo fica intacto. Antes do deploy, contar os pedidos "Pendente" com termo assinado.
- Testes: `tests/test_f2_filiacao_vinculo.py` (`gz_up_ff2`).

## 19.0.5.13.0 — 2026-10-19 (entrega 1910a, rodada FE2: termo não gerado avisa a equipe)

MINOR. Migração `migrations/19.0.5.13.0/post-10-fe3c-atividades.py` (rodada FE3c).

- **E1-M1**: quando o termo de um pedido do autoatendimento não pode ser gerado (ex.: a unidade sem
  telefone nem e-mail para o canal do encarregado citado no texto), o erro ficava só no contrato e
  no log — o associado esperava um link que não vinha e o pedido se encerrava sozinho em 30 dias.
  Agora o pedido ganha a nota "Termo não gerado" (aos responsáveis da unidade) e UMA atividade a
  cada responsável ("Termo não gerado: <titular>", com o motivo; um novo erro atualiza a mesma).
- Testes: `tests/test_e2_termo_nao_gerado.py` (`gz_up_fe1`).

### Correções da reauditoria da `e2` (rodada FE3, 19/10/2026; mesma versão)

- **E2-4**: o aviso "Termo não gerado" parte do próprio envio que falhou (`_gz_termo_envio_falhou`,
  em `sudo`, com o texto do erro do servidor), não de qualquer gravação de `envio_erro` — a recepção
  gravava o campo pelo RPC e o texto dela entrava na atividade, dentro da frase do sistema.
- **Ce2-M2**: "Gerar novo termo" vale também para o termo que não saiu (rascunho/gerado com o motivo
  do envio): o botão aparece (campo `gz_termo_nao_saiu`) e, corrigido o dado da unidade, a secretária
  gera o termo pelo próprio pedido — o termo que falhou é cancelado, o novo sai, o associado recebe
  "assinar" pela fila e o aviso se fecha. Se o dado ainda falta, o botão diz o motivo e nada muda. O
  recado do aviso diz esse caminho ("o cadastro da unidade, em Empresas, é do administrador").
- **E2-1**: `_gz_sign_vencido` do termo só vale para o pedido de assinatura dele (`request_id`).
- Testes: `tests/test_e3_termo_nao_gerado.py` (`gz_up_fe1`).

### Ajuste do auditor funcional (rodada FE3c, 19/10/2026; mesma versão)

- **"Access Error" ao abrir o pedido feito pelo celular** (Ce3.5; já nas versões entregues): as
  atividades agendadas dentro da requisição do associado (site, link pessoal, assinatura pelo link,
  webhook do WhatsApp) nasciam com `create_uid` = o usuário público, e o `/mail/data` do chatter lê o
  contato de quem criou a atividade sem `sudo` — a regra de `res.users` recusava a secretária, a cada
  abertura, e o chatter ficava sem atividades. Agora `gz.clinica.adesao.activity_schedule`, chamado
  pelo servidor (`sudo`) com um usuário que não é interno, cria a atividade como o OdooBot (todas as
  do pedido: "Conferir…", "… para aprovar", termo recusado/vencido, "Termo não gerado", "Ligar…",
  "Pediu para sair do WhatsApp"); o aviso "WhatsApp da clínica desconectado" no contato do
  administrador também. Usuário interno continua aparecendo como quem criou; pelo RPC nada muda.
- Migração `migrations/19.0.5.13.0/post-10-fe3c-atividades.py`: as atividades que já existem, criadas
  por usuário público/portal, no pedido (e o aviso de conexão), passam ao OdooBot (`base.user_root`).
- Testes: `tests/test_e3c_atividades.py` (`gz_up_fe1`).

## 19.0.5.12.0 — 2026-10-17 (entrega 1710d: contratos parados como extensão do CRM + notas)

MINOR. Migração `migrations/19.0.5.12.0/post-10-fd1-crm.py`. Tarefa FD1. Junto com
`gz_contratos_clinica` 19.0.2.12.0 (a página); `whatsapp_mkt` continua 19.0.7.11.0. Inclui a 1710c.

### O que muda para a recepção (a página dos termos, aba "Contratos parados")

- **Os leads do CRM antes da assinatura aparecem na lista**, inclusive os do "Novo Lead" (o
  formulário do site): ativos, num estágio até "Assinatura Contrato" (o estágio novo que for criado
  antes dela entra sozinho), da unidade do link e que não são de um pedido — o lead de um pedido
  aparece pela linha do PEDIDO. Lead sem empresa fica fora (não há unidade dele). Pedidos e leads
  misturados, do mais antigo para o mais novo pela data de entrada (lead: a criação).
- **A "Situação" é o estágio do CRM**: o do pedido é o que o CRM mostra (por exemplo, "Assinatura
  Contrato" com "Termo recusado" embaixo); o do lead, o dele. "Há N dias neste estágio".
- **Busca**: também pelo nome do contato, do cliente ou do lead (3 letras ou mais) e pelo CPF
  completo do cliente do lead; o período vale pela criação do lead.
- **WhatsApp do lead**: o telefone do lead (senão o do cliente) — o "48996972759" sem 55 do
  formulário do site funciona —, com a mensagem da unidade; telefone fixo vira "ligue".
- **Notas e histórico**: as notas do lead e o histórico do lead (e do pedido) em texto puro, com
  link → "[link]" e CPF, telefone e e-mail → "•••"; de e-mail ao cliente, só o assunto; de rastreio,
  só o do estágio; anexo vira "(anexo)"; atividades não. A **anotação** feita pela página vai para o
  chatter do lead (pedido sem lead: o do pedido) como nota interna, com o autor "<nome do link>
  (página de termos)" — sem e-mail e sem notificar ninguém.

### O que muda no Odoo (o CRM em dia)

- **O lead do pedido fica no estágio que o pedido indica.** Caso da produção: AUT/2026/00023 (ICA)
  com "Termo recusado" e o lead em "Em conferência" desde 17/10 09:30 — a recusa caiu na regra da
  1610a (todo pedido na conferência = "Em conferência"), que a 1710b corrigiu só dali em diante.
  Agora o alerta do termo e os termos do pedido também movem o lead (antes só a troca de estado e
  dos dados do cadastro), e a troca de estado de um termo põe o CRM em dia no fim. A migração passa
  os leads dos pedidos abertos pela mesma sincronização.
- **As "Notas" do lead não são mais reescritas a cada mudança de estágio**: a descrição automática
  ("Solicitação AUT/… do autoatendimento") só nasce com o lead; o que o vendedor escreve ali fica.

### Migração (post-10, sem mensagem a ninguém)

- Pedidos abertos (`identificada`, `aguardando_assinatura`, `pendente`) COM lead: `_gz_crm_sincronizar`
  sem o rastreio do estágio, e uma nota de sistema no lead ("Estágio posto em dia na atualização
  19.0.5.12.0 …: A → B (pedido X)"); a lista sai no log. Pedido sem lead não ganha lead (criar
  avisaria o vendedor). Idempotente.

### Para quem programa

- `models/pagina_parados_crm.py` (novo): `_gz_leads_dominio`, `_gz_lead_parado`, `_gz_lead_numero`,
  `_gz_parados_registro`, `_gz_anotacoes` (uma consulta agrupada), `_gz_historico`,
  `_gz_item_historico`, e os ganchos `_gz_parados_notas`, `_gz_parados_anotar` (por `_message_log`)
  e `_gz_parados_whatsapp_lead`; `texto_seguro`/`texto_do_html` (a higiene).
- `pagina_parados.py`: `_gz_parados_pagina` com pedidos e leads (total por `search_count`; as chaves
  dos dois conjuntos, sem teto, ordenadas e fatiadas), `_gz_parados_faixa`, `_gz_parados_linhas` (em
  lote: etapa pelo domínio, números, opt-out, mensagens, anotações), `_gz_estagio_da_linha`;
  `res.company._gz_adesao_whatsapp_parados_nome`.
- `crm_funil.py`: `_gz_crm_etapa_dominios` (o critério de `_gz_crm_etapa` em domínio),
  `_gz_crm_estagios_pre_assinatura`, `crm.lead.gz_adesao_ids` (o inverso de `lead_id`, sem coluna).
- `adesao._GZ_CAMPOS_CRM` + `termo_alerta`, `contrato_id`, `termo_ids`; `termo_hooks.write` sincroniza
  o CRM dos pedidos do termo depois de qualquer troca de estado.

### FD2 — correções das auditorias da `d1` (mesma entrega, mesma versão)

Segurança (D1-1…D1-5) e funcional (D1-M1…M3, D1-B1…B6, B9); os ataques do auditor viraram
`tests/test_d2_auditorias.py`.

- **A higiene mora em `models/higiene.py`** e normaliza antes de mascarar (NFKC, todo espaço e
  travessão Unicode, o `*`/`_`/`/` que o `html2plaintext` deixa no lugar da marcação): 8+ dígitos com
  até 3 separadores → "•••"; link sem esquema ("convsul.com.br/…"), caminho relativo ("/adesao/r/…") e
  `wa.me`/`api.whatsapp.com` → "[link]", no texto, no assunto e nas "Notas". Data, hora, nº de pedido
  ("AUT/2026/00023") e RG de 7 dígitos ficam (D1-2a/b).
- **Lista branca do corpo** (D1-2c, D1-M2a): o histórico só mostra o corpo da ANOTAÇÃO de pessoa
  (nota interna de usuário interno ou da página) e do **"Aviso à equipe"** (o aviso do autoatendimento
  no chatter do pedido: OdooBot, sem destinatário de fora — "Termo recusado", "Conferência
  atrasada"…, com o assunto). O resto vai com o rótulo e o assunto (ou o nome do subtipo); o registro
  do WhatsApp ao cliente (Whats MKT e automação do CRM) vira "Mensagem enviada: WhatsApp"; e-mail,
  e-mail de modelo, comentário não interno e notificação a contato de fora, "Mensagem enviada: <assunto>".
  O usuário público do site aparece como "Autoatendimento" (D1-B4).
- **Motivo da recusa** no cabeçalho do painel do pedido com termo recusado
  (`gz.sign.signer.motivo_recusa` do termo que trava o pedido, mascarado, até 300) (D1-M2b).
- **O caso que andou com o painel aberto ainda recebe a anotação** (D1-M1c): pedido das unidades do
  link em qualquer estado, oportunidade ativa ou perdida — "Anotação salva. Este caso andou e saiu da
  lista.", sem devolver o histórico; ler continua só para os parados (`_gz_registro_da_unidade`). A
  página só chama esse caminho com a assinatura da linha emitida no painel de quando ela era parada
  (FD2b, no `gz_contratos_clinica` 19.0.2.12.0): id qualquer das unidades, sem ela, dá 404.
- **Anotação sem nada visível é recusada**: controle e formatação (Cc/Cf: bidi, largura zero, NUL),
  menos quebra de linha e tab, saem antes do obrigatório (D1-5).
- **Nome de titular, contato e lead pela máscara** na linha, no rótulo do ícone e no painel (o Whats
  MKT cria lead "WhatsApp — <número>"); o {nome} do WhatsApp nunca é um número ou e-mail (D1-3).
- **`crm.lead.gz_adesao_ids` só do administrador** (`groups="base.group_system"`): o vendedor do CRM
  volta a fazer `read()`/`search_read()` sem lista de campos (D1-4).
- **Leads da aba**: só oportunidades (o kanban do funil; D1-B9) e o lead de pedido CANCELADO que o
  comercial reabriu volta a aparecer (D1-M3).
- "Há N dias"/"desde ontem"/"desde hoje" pela DATA local da unidade (D1-B1); a migração devolve ao
  lead movido a data do último rastreio para o estágio de agora (senão, a última movimentação do
  pedido) — o Eduardo continua "há 9 dias" (D1-B2); o 0 do DDD sai do número do lead (D1-B5); "Oi,
  {nome}!" sem nome vira "Oi!" (D1-B6).
- Pendência registrada, fora desta rodada: D1-B8 (nome/contato/telefone/e-mail do lead regravados a
  cada mudança de estágio do pedido).

### FD2c — reauditorias da `d3` (mesma entrega, mesma versão)

- **Máscara conciliada** (`models/higiene.py`; D3-M1 da funcional × D3-1/D3-4 da segurança): o HTML
  do chatter vira texto SEM marcas (parágrafo/quebra → linha, tags fora sem espaço — o telefone
  partido por `<b>` fica emendado e é mascarado —, entidades decodificadas; some o `*negrito*` e o
  `/itálico/` do `html2plaintext`, D3-B3) e a máscara corre numa ordem fixa: e-mail (inclusive com
  dígitos: `joao1985@gmail.com`, D3-1) → links (esquema/`www.`, host com TLD de verdade + `/`, `?` ou
  `:porta`, host:porta, caminho sensível `/gz/sign/` `/adesao/` `/gz/termos/` `/web/` `/my/` `/mail/`
  `/odoo/`, `?param=`, caminho relativo com letra, `wa.me`, token de 20+ caracteres; D3-4) → guarda de
  datas (`20/10`, `17/10/2026`, `17-10-2026`, `17.10.2026`), horas, valores `R$`, nº de pedido e
  código curto → CNPJ e números (8+ dígitos com até 3 separadores espaço/./-/(/), sem "/" nem "*", sem
  começar depois de "/" ou de dígito). Ficam: "1500/1203", "17/10 18/10 20/10", "retorno 20/10 (48)
  •••", "Dra.Marta/recepção", "doc.pessoal/RG"; continuam mascarados o fixo sem DDD ("1234 - 1001") e
  o CEP.
- **Lista branca do corpo** (D3-3, D3-B2): "Anotação" só para a nota interna SEM destinatário de fora
  (parceiro/notificado que não é usuário interno, `outgoing_email_to`, `mail.mail` para fora → "Mensagem
  enviada: <assunto>", também no contador do ícone); "Aviso à equipe" só com destinatários, todos
  usuários internos; a nota do OdooBot sem destinatário vira **"Registro"** (corpo mascarado); item sem
  corpo e sem assunto ("Sistema: Nota") sai do histórico.

### FD2d — confirmação da `d4` (mesma entrega, mesma versão)

- **Número grudado depois de "/"** (D4-1): a lista "3434-5566/99988-7766", "48999887766/48996970000" ou
  "CPF a/b" deixava o segundo número inteiro (no histórico, nas "Notas do CRM" e no nome do contato na
  LISTA). Uma passada própria (`_NUMERO_DEPOIS_DA_BARRA`, 8+ dígitos com separadores sem espaço logo
  depois de "/") o mascara; "1500/1203", "20/10", "17/10/2026" e "17/10 18/10 20/10" continuam
  legíveis.

## 19.0.5.11.0 — 2026-10-17 (entrega 1710c: a reauditoria e a auditoria de segurança da c1)

MINOR. Migração `migrations/19.0.5.11.0/post-10-fc5-reauditoria.py`. Tarefa FC5: os achados da
reauditoria funcional da c1 (`auditoria_funcional_1710b.md`, N1–N10) e da auditoria de segurança da
c1 (`auditoria_adesao_1610a.md`, C1-1 a C1-4). Só este módulo muda (`gz_contratos_clinica`
19.0.2.10.0 e `whatsapp_mkt` 19.0.7.11.0, os da 1710b). Odoo 19 Community.

### O que muda para o associado (a página e o WhatsApp)

- **Pré-cadastro de quem já tem cadastro com outro celular (ou sem celular), e de quem foi
  cadastrado no balcão enquanto esperava, é aprovado depois de assinado** (N1, bloqueante da 1710b):
  antes, a assinatura do termo travava a aprovação ("Não se troca a pessoa nem o convênio de um
  vínculo com histórico") e a equipe só conseguia encerrar.
- **Inclusão com troca de celular** (titular sem celular no cadastro, ou "Não tenho mais esse
  número"): até a recepção confirmar a troca com o titular, a página e as mensagens não dizem o
  nome do cadastro ("Olá"), nenhum termo é gerado nem oferecido, e a mensagem do envio explica: "Como
  este celular ainda não está no cadastro, a recepção da unidade confirma a troca de número com o
  titular antes de enviar o termo para assinar" (momento novo **"Celular novo: a recepção confirma
  antes do termo"**, editável em Mensagens ao associado). Confirmada a troca, o termo chega por
  WhatsApp no celular novo e o pedido segue como sempre (C1-1). Antes: quem sabia o CPF de um
  titular via o nome dele, recebia o termo com nome completo e UC e assinava em nome dele.
- **O dono do CPF passa à frente**: quem confirma o código no celular DO CADASTRO (pela página ou
  pelo convite da ficha) encerra o pedido aberto do mesmo CPF feito com outro celular (sem
  mensagem a ninguém; nota no pedido) e segue com o dele. A página não mostra mais os 4 últimos
  dígitos do celular de um pedido feito com troca (C1-4).
- **O convite da ficha não abre um formulário que o envio recusaria**: com um pré-cadastro aberto
  do mesmo CPF (outro titular), o link mostra a situação desse pedido (N4).
- **O "foi encerrado — refaça quando quiser" do encerramento automático (30 dias) sai no horário
  das mensagens automáticas da unidade** (não mais de madrugada; o encerramento pela equipe continua
  saindo na hora) e **não sai se o CPF já tem outro pedido em andamento** (par de pedidos antigo, ou
  um pedido novo enquanto a mensagem esperava o horário) (N2, N10).

### O que muda para a secretária e a recepção (o Odoo)

- **Faixa "Troca de celular — confirme com o titular antes"** e botão **"Troca de celular
  confirmada"** (com confirmação; a secretária da unidade pode) no pedido de inclusão feito com
  outro celular: grava o celular novo no cadastro, registra quem confirmou (pedido e cadastro), gera
  o termo e manda o "assinar" ao celular novo. O Aprovar comum some nesse caso e, por RPC, recusa
  dizendo o porquê; depois da confirmação, o Aprovar continua exigindo o termo assinado (C1-1).
- **"Enviar link de inclusão"** na ficha avisa quando o CPF já tem pedido aberto de outro titular
  (qual e em que situação), em vez de mandar um link que só mostraria esse pedido (N4).
- **"Possível duplicidade"**: "já aparece **no** pedido AUT/… / **no** cadastro de …" (dizia "em o",
  N7) e só cita pedido e pessoa da MESMA unidade do pedido; de outra unidade, "em outra unidade",
  sem número nem nome (C1-2).
- **Atividade "WhatsApp da clínica desconectado"** ao admin só quando a queda passa de 10 minutos:
  as reconexões passageiras da Evolution não abrem nem fecham atividade a cada ciclo. A fila pausa
  na hora, como antes (INFO da auditoria de segurança).
- A coerência das unidades da secretária (A4) não aceita mais `install_mode` vindo de uma RPC: só a
  carga dos dados do módulo (superusuário) vira aviso no log (C1-3).

### Migração (post-10, sem mensagem a ninguém)

- **N9**: o "Aviso não entregue" de pedido ABERTO cuja mensagem seguinte ao associado já foi
  entregue é apagado, e as tarefas "Ligar" se fecham (a regra da c1 valia só dali para frente).
- **C1-1**: pedido de inclusão com troca de celular ainda sem a troca confirmada e com o termo NÃO
  assinado: o termo é cancelado (o link para de valer) e o pedido volta à conferência para a equipe
  confirmar a troca (nota no histórico; a lista sai no log). O que já foi assinado não muda — o
  Aprovar pede a confirmação da troca antes.

### Para quem programa

- N1: `cadastro._gz_passar_vinculo_do_pedido` — o vínculo do titular que nasceu no pedido (inativo,
  aguardando, no contato pendente, histórico só o aceite) muda de pessoa com
  `with_context(gz_transferencia=True)`, o caminho de gravação de sistema do `gz_clinica`
  (`vinculo_contrato.write`), que pula todas as regras do `write` do vínculo e os termos
  automáticos; fora dessas condições, recusa com o caminho (recepção).
- C1-1: `_gz_troca_a_confirmar`, `gz_troca_a_confirmar` (faixa), `troca_confirmada_em/_por_id`,
  `action_gz_confirmar_troca`, `_gz_conferir_troca` (no Aprovar); `_gz_incluir` e
  `_gz_refazer_termos` não geram termo antes; `{nome}` = "Olá"; tela final variante "confirmar".
- C1-4: `_gz_trocas_a_superar(cpf, celular)` / `_gz_superar_trocas` — só o celular de um cadastro
  de verdade (nunca o do contato pendente de um pré-cadastro) prova o dono.
- N2: `mensagens._usa_janela(momento, contexto)` — o contexto `CONTEXTO_AUTOMATICO` usa a janela.
- C1-3: `conferencia._gz_na_carga_do_modulo(env)` avaliado por quem grava, antes do `sudo`.
- Testes: `tests/test_c2_reauditoria.py` (etiquetas `gz_adesao_up`, `gz_up_fc5`), com o termo
  assinado DE VERDADE (rota pública `/gz/sign/<token>/assinar` e o registro do signatário).
  Ajustados pelo que a 1710c decide: `test_mensagens` (15 momentos do processo) e
  `test_c1_mensagens` (a atividade de queda depois de 10 minutos).

## 19.0.5.10.0 — 2026-10-17 (aba "Contratos parados" com link de várias unidades; o funil que tem de funcionar)

MINOR. Migrações `migrations/19.0.5.10.0/post-10-whatsapp-parados.py` (PAR2), `post-20-c1-identidade.py`,
`post-30-c1-conferencia.py` e `post-40-c1-mensagens.py` (onda c1) — rodam nessa ordem, no mesmo `-u`.
Entrega 1710b: tarefa PAR2 e a onda c1 (correções da auditoria funcional de 17/10/2026, tarefas
FC1–FC4 e a integração). Depende de `gz_contratos_clinica` 19.0.2.10.0 e `whatsapp_mkt`
19.0.7.11.0 (mesmo pacote).

### Onda c1 — o que muda para o associado (a página e o WhatsApp)

- **CPF que já tem cadastro prova pelo celular DO CADASTRO** (como a inclusão): o código vai ao
  celular que a clínica tem, sem mostrar nada do cadastro. Quem não tem mais esse número segue como
  troca de celular, só com os dados que digitou — o termo não sai com o nome de outra pessoa, e
  nada é gravado no cadastro antes da conferência (A1).
- **Titular ativo sem celular (ou com telefone fixo)** segue pela inclusão, com "informe o seu
  celular", em vez de virar um cadastro novo que travava na aprovação (A6).
- **Quem recomeça continua o mesmo pedido:** no mesmo celular, a página retoma o "Preenchendo";
  quem enviou por outro aparelho tem o que parou encerrado sozinho, e um segundo envio do mesmo
  CPF é recusado com "abra pelo link que chegou no WhatsApp" — um pedido, um lead (A5).
- **Número sem WhatsApp diz a saída**, não "tente de novo": "Não tenho mais esse número" (o do
  cadastro), outro número (o digitado) ou ligar para a recepção (M10). Só é "sem WhatsApp" quando
  a Evolution diz que o número não existe nele; outro erro do envio continua "tente de novo".
- **Mensagens não se perdem com o WhatsApp da clínica fora do ar:** a fila pausa enquanto ele está
  desconectado (sem gastar tentativas) e retoma sozinha quando ele volta; erro do provedor (5xx,
  tempo esgotado) não é mais falha definitiva (A3).
- **Pedido parado sem assinar se encerra sozinho** depois de 30 dias (por unidade; 0 = nunca), com
  a mensagem "o prazo para assinar o termo terminou … é só refazer o pedido pela página" — o CPF
  fica livre e as fotos entram na limpeza dos encerrados (M1). A mensagem "Pedido encerrado"
  passou a dizer "foi encerrado" (dizia "pela equipe", falso no encerramento automático); o motivo
  diz por quê.
- **A mensagem "aprovado" diz quem ficou de fora** quando a equipe tirou alguém do pedido ("Davi
  ficou de fora deste pedido: a recepção explica e ajuda a resolver"), nunca o motivo (A2).
- "Enviado para aprovação": "a equipe confere … e **avisa** por aqui" (dizia "responde", e o
  rodapé diz "Não responda") (B6).
- O limite por conexão conta só quem não confirmou o código (mutirão e Wi-Fi da clínica não
  travam), e a mensagem dá a saída "fale com a recepção"; a equipe logada no balcão fica fora do
  limite do aparelho (M4).

### Onda c1 — o que muda para a secretária e a recepção (o Odoo)

- **Aprovar recusa enquanto houver alguém em "Conferir na recepção"**, dizendo quem e o que fazer:
  "Tirar do pedido" na linha (o resto segue, e a família é avisada) ou a recepção liga o cadastro
  existente à família e aprova de novo (A2). Quem a recepção já ligou entra como incluído; o
  cadastro arquivado pelo pedido ENCERRADO do mesmo titular volta à família sozinho (a família que
  recomeça); pedido sem ninguém para incluir não se aprova vazio.
- **"Nome não confere"**: quando o nome digitado no pré-cadastro não parece o do cadastro que tem o
  CPF, a faixa vermelha diz os dois nomes; o Aprovar dá lugar a **"É a mesma pessoa — aprovar"**
  (com confirmação, registrada no histórico do pedido e do cadastro). Outra pessoa (CPF digitado
  errado): Encerrar. O "Cadastro com este CPF" aparece só para a recepção, o gestor e o admin (A1).
- **Mesmo CPF criado no balcão** enquanto o pré-cadastro esperava: a aprovação usa esse cadastro
  (vínculos e indicações passam para ele, o contato do pedido é arquivado, nota no histórico) (M6).
- **Possível duplicidade** também para dependente sem CPF com o mesmo nome e nascimento (o bebê
  incluído pelo pai e pela mãe) (M5).
- **Secretária de várias unidades** (decisão do dono, A4): o usuário de "Conferência da unidade"
  pode ter mais de uma empresa (cobrir as férias da outra) e vê e aprova só as unidades marcadas
  nele. Ser responsável de uma unidade exige tê-la nas Empresas permitidas — salvar o contrário é
  recusado com o caminho certo.
- **Gestor e admin sem o papel Recepção** também recusam, encerram e pedem documento (M9).
- **"Reenviar mensagens não entregues"** na faixa "Aviso não entregue" do pedido; o aviso some
  sozinho quando uma mensagem posterior chega, ao aprovar e ao encerrar (com as tarefas "Ligar")
  (A3, B1). A tarefa "Ligar" diz o motivo em palavras ("este número não tem WhatsApp"), sem o JSON
  do provedor, e quem liga recebe o aviso também pelo WhatsApp (M10, B3).
- **WhatsApp à equipe só no expediente** do calendário da unidade (com "Contar só horário
  comercial"): no sábado, fica para segunda; feriado cadastrado conta (M8). Ao associado e o
  e-mail, nada muda. Um erro no e-mail da equipe não derruba mais o prazo, a atividade e o WhatsApp
  (M12).
- Resumo diário: "Termo sem assinatura" some com 0 dias (B2); "Aviso não entregue" não lista pedido
  encerrado (B1).
- CRM: termo recusado/vencido volta ao estágio "Assinatura"; encerrado/expirado fica perdido com o
  motivo (M7).
- **Aba "Contratos parados"** (página dos termos): abre com TODOS, do mais antigo para o mais novo
  (o período é filtro) (M2); "Reenviar link" funciona para o pedido do convite (o mesmo número da
  fila) (M3); telefone fixo desabilita os botões com "ligue para a família" (B5).

### Onda c1 — configuração (Definições › Autoatendimento do convênio)

- "Termo sem assinatura": **Avisar a equipe depois de N dias** e **Encerrar sozinho depois de N
  dias** (padrão 30; 0 desliga cada um).
- "Horário das mensagens automáticas": à equipe, também o expediente do calendário de trabalho da
  unidade — cadastre os feriados nele.

### Onda c1 — migração (o que acontece no deploy)

- `post-20`: pedido "Preenchendo" cujo CPF já tem outro pedido enviado e aberto é encerrado, com a
  nota "o mesmo CPF seguiu no pedido X" (o lead sai do quadro). Nada mais muda.
- `post-30`: o "Aviso não entregue" de pedido já terminado é apagado, menos onde a própria mensagem
  do fim não chegou; responsável da conferência sem a unidade nas Empresas permitidas vai para o
  log com o caminho (nada é mudado: permissão é do dono, na tela). Essa configuração (a secretária
  de uma unidade posta como responsável de outra, S15) **não aborta o `-u`**: na carga dos dados do
  módulo a regra nova só avisa no log; pela tela, a próxima gravação do usuário, do grupo ou da
  unidade recusa com o caminho certo.
- `post-40`: "responde por aqui" → "avisa por aqui" e "foi encerrado pela equipe" → "foi encerrado"
  **só** onde o texto gravado ainda era o padrão antigo; o texto que a unidade editou fica.
- **Depois do deploy, a rotina "Autoatendimento: encerrar pedido sem assinatura" (a cada hora, até
  100 por rodada) encerra os pedidos JÁ parados há mais de 30 dias** (o campo novo nasce com 30 em
  todas as unidades) e manda a mensagem a cada família — a rotina nasce ativa e roda na primeira
  passada do agendador depois de religar o Odoo. Quem não quiser encerrar os antigos de uma vez
  ajusta "Encerrar sozinho depois de" (ou desativa a rotina) ANTES de religar o serviço depois do
  `-u` (pelo shell do Odoo; na tela já é tarde).

### Onda c1 — para quem programa

- Fonte única do número: `whatsapp_mkt.models.wl_conexao.numero_sem_whatsapp` e `telefone_fixo`
  (o código, o convite, a fila e a aba dos parados só chamam; saíram `adesao._SEM_WHATSAPP` e
  `pagina_parados._fixo_brasileiro`). `celular_do_cadastro` continua aqui.
- Coerência da conferência (`res.users._gz_conferencia_conferir_unidades`): com `install_mode`
  no contexto (carga de XML/CSV de módulo), aviso no log em vez de `ValidationError`.
- Fila: `mensagens._fora_da_janela(empresa, momento, quando)` é o ponto único do horário —
  `MOMENTOS_EQUIPE` usa `res.company._gz_adesao_fora_do_expediente`.
- Novos: `cadastro_existente_id`, `gz_titular_divergente`, `action_gz_confirmar_titular`
  (`check_access("write")` antes do Aprovar); `action_gz_tirar_do_pedido` (linha);
  `_gz_frase_fora_do_pedido`; `action_gz_reenviar_nao_entregues`; `gz_adesao_encerrar_dias` e
  `_cron_encerrar_sem_assinatura` (teto, savepoint por pedido); ponte `_wl_conexao_mudou` →
  `gz.clinica.adesao.envio._gz_conexao_mudou`.
- Testes: `test_c1_identidade.py` (`gz_up_fc1`), `test_c1_conferencia.py` (`gz_up_fc2`; a classe
  `TestC1IntegracaoMensagens` é `gz_up_intc1`), `test_c1_mensagens.py` (`gz_up_fc3`),
  `test_pagina_parados.py` (`gz_up_fc4`), `test_integracao_c1.py` (`gz_up_intc1`). Ajustados pelo
  comportamento novo: `test_adesao.py`, `test_cadastro_titular.py`, `test_edicao.py`,
  `test_conferencia.py`.

### PAR2 — link de várias unidades (tarefa PAR2)

#### O que muda para a recepção e o Comercial

- **Link de várias unidades:** a aba "Contratos parados" lista e conta os parados de todas as
  unidades do link (ou só da escolhida no seletor "Unidade"), com a coluna "Unidade" (o nome da
  unidade para o associado). Reenviar e WhatsApp valem para pedido de uma unidade do link; fora
  dele, a página 404 de sempre.
- **A mensagem é da unidade do pedido:** o texto do WhatsApp (Definições da unidade) e o rodapé do
  reenvio continuam sendo os da unidade DO PEDIDO — no link do Comercial, o pedido da FOR sai com o
  texto e a recepção da FOR.
- **Texto padrão do WhatsApp neutro:** "Olá {nome}, aqui é da {unidade}. Estou aqui para ajudar
  você a concluir o seu pedido." (antes: "…o seu cadastro", também para quem já é associado e
  está incluindo dependente).
- **A aba não perde ninguém:** quem é parado agora vai inteiro na consulta, com o total contado
  no banco. Antes, acima de 2000 pedidos em andamento, os mais antigos sumiam da lista e do total
  sem aviso (achado P3 da auditoria da par1).
- A recusa de pedido fora do link conta no teto de 60 por hora do link (achado P2; ver o
  `gz_contratos_clinica`).

### Migração (o que acontece no deploy)

- O texto do WhatsApp dos contratos parados passa ao padrão novo **só** nas unidades em que ainda
  era o padrão antigo; o texto editado nas Definições fica como está. Vindo da 19.0.5.8.0, o campo
  já nasce com o padrão novo. Idempotente.

### Para quem programa

- `gz.clinica.adesao._gz_parado_dominio()` (o critério de `_gz_parado_situacao` em domínio) e
  `_gz_parado_unidade()`; `gz.termo.link._gz_parados_dominio(..., unidade=None)` com a situação no
  domínio; `_gz_parados_pagina` com `search_count` e `ORDEM_PARADOS` (sai `PARADOS_LIMITE` e
  `_gz_parados`); `_gz_rotulo_unidade` = `_gz_adesao_nome_unidade()`.
- Testes: `tests/test_parados_multiunidade.py` (`gz_up_par2`); `test_pagina_parados.py` com o
  texto padrão novo.

## 19.0.5.9.0 — 2026-10-17 (aba "Contratos parados" na página dos termos)

MINOR, sem migração (campos novos). Entrega 1710a, tarefa PAR1. Depende de `gz_contratos_clinica`
19.0.2.9.0 (mesmo pacote). Pedido do dono de 17/10/2026.

### O que muda para a recepção

- **Aba "Contratos parados"** na página dos termos da unidade (o link da secretária): todo pedido
  do autoatendimento DA UNIDADE do link que começou e não assinou — "Preenchendo" (confirmou o
  celular e parou no meio), "Falta assinar", "Termo recusado", "Termo vencido". Fora: quem ainda
  não confirmou o código, quem já assinou tudo (na conferência), aprovado e encerrado. Uma linha
  por pedido: Data de entrada · Titular (com o nº AUT) · Dependente(s) (até 3 + "e mais N") ·
  Última movimentação · Situação · Reenviar link · WhatsApp. Sem CPF, telefone, e-mail, foto ou
  UC na tela; no celular, cartões. Período pela data de entrada (quando confirmou o celular);
  a busca (nome, nº AUT, CPF completo exato) vale também aqui.
- **Reenviar link**: manda ao cliente, pela fila de mensagens do processo, com o texto e o rodapé da
  unidade, o link da etapa: parou no meio → a retomada ("Parou no meio", que é de divulgação e
  respeita o SAIR); falta assinar → "Assinar o termo" (link pessoal); termo recusado/vencido → a
  mensagem com o link para pedir termo novo. No máximo 1 por pedido a cada 12 horas (o botão fica
  desabilitado, com a hora em que libera), nota no histórico do pedido ("Link reenviado pela página
  de termos (link de …)") e registro no acesso do link. Sem celular confirmado: botão
  desabilitado, com a explicação. Fora do horário das mensagens automáticas, a mensagem sai no
  próximo início (a tela diz quando).
- **WhatsApp**: abre a conversa com o cliente (celular confirmado; sem ele, o do cadastro) já com a
  mensagem da unidade; o número nunca vai no HTML (a página passa por uma rota que confere a
  sessão e o pedido, registra o clique e redireciona). Número que pediu para sair (SAIR): selo
  "Pediu para sair do WhatsApp" ao lado (o botão continua: é contato humano).

### Configuração

- **Definições › Contratos › Autoatendimento do convênio**: "WhatsApp da página de termos
  (contratos parados)" — o texto por unidade, com `{nome}` (1º nome do titular) e `{unidade}`
  (nome da unidade para o associado); variável desconhecida é recusada ao salvar. Padrão: "Olá
  {nome}, aqui é da {unidade}. Estou aqui para ajudar você a concluir o seu cadastro."

### Técnico

- `models/pagina_parados.py` (novo): `res.company.gz_adesao_whatsapp_parados_texto` (+ related nas
  Definições), `gz.clinica.adesao.parado_reenvio_em` (a trava de 12 h, gravada com a linha do
  pedido travada) e os ganchos `gz.termo.link._gz_parados_*` do `gz_contratos_clinica`.
- Testes: `tests/test_pagina_parados.py` (`gz_adesao_up` + `gz_up_par1`, HttpCase).

## 19.0.5.8.0 — 2026-10-16 (upgrade do autoatendimento: secretária, mensagens por unidade, termo que não trava)

MINOR. Migrações `migrations/19.0.5.8.0/post-10-mensagens.py`, `post-20-termos.py`,
`post-30-selfie.py`, `post-40-carimbos.py`. Decisões do dono D1–D4 e do coordenador 5–10
(15/10/2026). Depende de `whatsapp_mkt` 19.0.7.10.0, `gz_sign` 19.0.6.13.0, `gz_contratos`
19.0.1.7.0 e `gz_contratos_clinica` 19.0.2.8.0 (mesmo pacote).

### O que muda para o associado

- **Uma mensagem só ao enviar**: "recebemos… falta 1 passo: assinar", com o **link pessoal** do
  pedido (assina, acompanha, altera). O link do `gz_sign` deixa de ir pelo WhatsApp para termos do
  autoatendimento. O "Assinar agora" na tela continua abrindo sozinho, agora em 5 segundos e com
  "Assinar depois"; o link que chegou pelo WhatsApp continua valendo depois disso, noutro aparelho.
- **Depois de assinar**: tela e WhatsApp "Pré-cadastro (ou Pedido de inclusão) enviado para
  aprovação", com o prazo, o que ainda falta (ex.: "a selfie", com o botão "Enviar os documentos
  agora") e o WhatsApp da recepção **da unidade**.
- **Lembretes** de assinatura e de documentos vêm do autoatendimento: a cada 24 h, no máximo 3 e
  2, só das 8h às 20h no horário da unidade (configurável).
- **Termo recusado ou vencido**: mensagem com o link para pedir um termo novo. **Aprovado,
  não aprovado e encerrado** pela equipe passam a ser avisados, com o motivo.
- **Toda mensagem do processo termina** com "Não responda: este é um canal apenas de comunicação
  do processo." e o WhatsApp/horário da recepção da **própria** unidade. Convite e "parou no meio"
  (captação) terminam com "Para não receber mais estas mensagens, responda SAIR." e respeitam o
  SAIR; as mensagens do pedido que a pessoa começou saem mesmo depois de um SAIR.
- **A selfie não vira mais a foto do contato** (nem no cadastro, nem na correção); a migração tira
  as que já viraram.
- Prévia de link (robô do WhatsApp, antivírus) não abre mais o convite nem a retomada em nome da
  pessoa, e não gera link de documentos pelo botão da tela final.

### O que muda para a recepção e a gestão

- **Secretária com usuário mínimo** (decisão D1): grupo "Conferência da unidade" (Serviços ›
  Autoatendimento do convênio, na tela do usuário), **uma empresa só** em "Empresas permitidas"
  (o Odoo recusa salvar com mais de uma), menu próprio **Autoatendimento › Pedidos da unidade**.
  Ela vê a fila da unidade dela, abre o pedido (fotos, linhas, termos com link de baixar), aprova,
  pede documento, recusa ou encerra com motivo. Não vê agenda, prontuário, contatos, CRM,
  configurações nem assinaturas. Pedido de outra unidade: não vê nem aprova, nem pela URL, nem
  por RPC, nem pelos assistentes.
- **Aprovar, encerrar e os assistentes conferem o acesso antes** (achados do `write` sem `sudo`,
  N1 e N2): quem não pode escrever no pedido não aprova, não recusa e não manda mensagem por ele;
  o histórico registra o autor real.
- **Mensagens ao associado por unidade × momento** (Definições › Contratos › Autoatendimento do
  convênio › Mensagens ao associado): 17 momentos com texto padrão, "Começar do texto padrão",
  variáveis conferidas ao salvar (texto inválido é recusado na tela) e a tela final configurável.
  Os dois códigos ("Código para continuar" e "para ver ou alterar o pedido") **saem sempre**: o
  "Ligado" deles fica escondido e a tela explica.
- **Fila de mensagens com situação visível**: aba "Mensagens" no pedido, selo e filtro "Aviso não
  entregue". Mensagem que não sai depois das novas tentativas → atividade "Ligar" aos
  responsáveis. Número que pediu para sair com pedido aberto → nota, notificação e atividade
  ("as mensagens do pedido continuam; confirme com a família"). Nada é enviado dentro da
  requisição (só os códigos): a rotina da fila manda, em hora local, sem duplicar.
- **Termo recusado ou vencido não deixa o pedido parado**: o pedido volta para "Pendente de
  conferência" com faixa e botão "Gerar novo termo"; "Aprovar" fica travado enquanto o termo
  estiver recusado/vencido.
- **"Cancelar" vira "Encerrar" com motivo obrigatório.** O pedido encerrado arquiva os
  dependentes criados por ele que não tenham outro vínculo nem consulta (reativáveis; o CPF fica
  no pedido).
- **Prazos e avisos por unidade**: responsáveis, prazo para conferir, janela de envio, lembretes,
  dias de termo parado, resumo diário (e-mail + WhatsApp curto às 8h locais aos responsáveis,
  repetindo os atrasados) e vendedor dos leads, em Definições › Contratos › Autoatendimento do
  convênio, trocando a empresa no seletor.
- **Linhas de dependente seguem a empresa do pedido** (regra nova): recepção multiunidade precisa
  ter as empresas marcadas no seletor.
- A atividade de "assinatura vencida"/"efeito falhou" do termo do site vai ao 1º responsável da
  unidade (antes ia ao Usuário Público).

### Migração (o que acontece no deploy)

- **Nenhuma mensagem a associado sai na migração.**
- `post-10-mensagens`: cria as mensagens de toda unidade (17 momentos, texto vazio = padrão);
  copia para "Mensagens ao associado" os textos antigos de convite/"parou no meio" que a unidade
  tinha personalizado (só os válidos); converte os avisos antigos em fila (`recebido:legado` ao
  associado, só em pedido em andamento, com o link gerado no envio; `resp_conferir:legado` aos
  responsáveis) e zera `aviso_whatsapp`/`aviso_titular` (o texto antigo levava o link em claro).
- `post-20-termos`: pedido em andamento com o termo mais novo recusado ou vencido volta para
  "pendente" com o alerta e o prazo **já vencido** (ex.: AUT/2026/00023 da ICA) — a rotina de prazo
  avisa os responsáveis (e-mail e WhatsApp) depois do deploy. Só nota interna, sem mensagem.
- `post-30-selfie`: apaga a foto do contato que é **exatamente** a selfie do pedido (mesmo
  checksum); a selfie continua no pedido; foto diferente não se toca.
- `post-40-carimbos`: preenche `primeiro_envio_em` e `assinada_em` dos pedidos antigos; troca, nos
  3 e-mails de aviso, o caminho de configuração antigo só onde o trecho está intacto.
- Todas idempotentes.

### Configuração depois do deploy (na tela, nunca pelo MCP)

Usuários das secretárias (uma empresa, "Conferência da unidade"); por unidade: responsáveis,
WhatsApp e horário da recepção, prazos, janela, lembretes, resumo; revisar "Mensagens ao
associado"; conferir as palavras de saída no Whats MKT. Lista completa no doc 04 do projeto.

### Para quem programa

- Modelos novos: `gz.clinica.adesao.mensagem` (texto por unidade × momento) e
  `gz.clinica.adesao.envio` (fila idempotente por chave; nenhum token em claro no `contexto`).
  Constantes `MOMENTOS`, `RODAPE_*`, `ESTADOS_ENVIO` em `models/mensagens.py`;
  `gz_adesao_formatar` com `str.replace` (nunca `format_map`).
- Arquivos novos: `models/conferencia.py` (aprovar/encerrar com `check_access` antes do `sudo`;
  constraint de uma empresa), `models/termo_hooks.py` (uma classe `_inherit="gz.contrato"`:
  efeitos, ganchos do `gz_sign`, página de termos, responsável da atividade),
  `models/mensagens.py`, `models/rotinas.py` (`_cron_lembretes`, `_cron_resumo_diario`),
  `models/tela_final.py`, `controllers/pedido.py` (rotas `/adesao/api/pedido/*`, movimento puro de
  `main.py`), `controllers/conferencia.py` (`/gz/adesao/<id>/termo/<contrato_id>`, `auth="user"`).
- Rotas novas/alteradas: `/adesao/api/pedido/novo_termo`; `/adesao/api/pedido/reenviar_assinatura`
  passa a exigir código ou link pessoal; `/adesao/api/enviar` e `/adesao/api/pedido/salvar`
  devolvem `"tela"`; `/adesao/documentos/agora/<id>/<vence>.<HMAC>` (bilhete de 60 min sem
  estado; o link de 7 dias nasce no clique e não gasta vaga ao montar a tela); `/adesao/k/` e
  `/adesao/r/` com filtro de robô; `Referrer-Policy: no-referrer` nas páginas com token.
- Grupo `group_conferencia` (privilégio `privilegio_autoatendimento`, implica só
  `base.group_user`; ninguém o implica). Regras globais por empresa: mensagem, envio e linha do
  dependente. Rotina da fila: o xmlid `cron_gz_clinica_adesao_avisos` foi mantido (5 min,
  `_cron_envios`); novas `cron_gz_clinica_adesao_lembretes` e `cron_gz_clinica_adesao_resumo`
  (1 h). Template `mail_template_resumo_diario` (`noupdate`).
- `crm_funil.py::_gz_crm_sincronizar`: `flush_all()` antes do laço, fora do `except` — o
  conflito de concorrência do pedido sobe para o Odoo repetir a requisição em vez de virar 500.
- Obsoletos por uma versão (saem na próxima): `gz_adesao_texto_*` da empresa e
  `aviso_whatsapp`/`aviso_titular` do pedido.
- Testes novos (etiqueta `gz_adesao_up` + `gz_up_<tarefa>`): `test_conferencia.py`,
  `test_jornada.py`, `test_mensagens.py`, `test_rotinas.py`, `test_tela_final.py`, e casos novos
  em `test_adesao.py`, `test_edicao.py`, `test_cadastro_titular.py`, `test_aviso_assinatura.py`.

### Correções da auditoria independente (onda a4, 16/10/2026; mesma versão)

A auditoria reprovou a primeira versão desta entrega (nota 8,7). O que mudou para quem usa:

- **A secretária só lê a unidade dela — e não grava nada fora do fluxo.** Por RPC ou `write`
  direto ela não altera nenhum campo do pedido (o formulário dela é só leitura; aprovar, pedir
  documento, recusar, encerrar, gerar novo termo e a nota no chatter continuam). Vínculos e contatos:
  só os da unidade dela (titulares e dependentes de pedidos e vínculos da unidade, contatos internos
  e da empresa). Whats MKT e o gateway MCP: nada (regras de grupo que negam). "Uma empresa só"
  vale também quando o usuário é posto no grupo pela tela do grupo ou da empresa.
- O que ela ainda lê, e por quê (varredura `tests/test_varredura_conferencia.py`, 214 modelos com
  motivo): o próprio trabalho; conversa e anexos (regras do mail); o próprio usuário; catálogos e
  técnicos sem pessoa. Pendência do núcleo: `hr.employee.public`, currículos/habilidades,
  `calendar.event`, `res.partner.bank`, `payment.token` (regras do `base.group_user` se somam por OU);
  e `gz.regua`, `gz.regua.envio`, `gz.alerta.evento` (`gz_automation`).
- **O WhatsApp mostrado é sempre o da recepção da unidade do pedido**, desde a tela do código; sem
  número na unidade, sem botão. O suporte geral só aparece na escolha da cidade.
- **Link de documentos com a data real**: variável nova `{validade_documentos}` ("vale até dd/mm",
  fim do 7º dia no horário da unidade). O botão "Enviar os documentos agora" abre a página com o
  próprio bilhete (60 min) e não gasta vaga nem derruba o link que foi pelo WhatsApp. Bilhete
  vencido: "Volte à página do seu pedido para abrir de novo".
- **Prazo "a equipe confere…" no horário da unidade** e coerente com o prazo real ("hoje até 17h",
  "amanhã até 12h", "até 20/10 às 12h"); antes saía no fuso do calendário (UTC).
- O código de assinatura do `gz_sign` para termo do autoatendimento começa com o nome da unidade.
- Encerrar um pedido cujo termo não pôde ser cancelado: o pedido encerra e nasce atividade ao
  responsável da unidade, com nota no chatter.
- "Enviar link de inclusão" da ficha do contato: só recepção, gestor ou admin da unidade do
  convênio, conferido antes de qualquer envio.
- Fora do RPC: o aviso de conclusão da página do `gz_sign` (dava o bilhete de documentos de
  qualquer pedido). Tokens das rotas `/adesao/r|k|documentos/` mascarados no log do servidor.
- Testes novos: `gz_up_ac1`, `gz_up_ac2`, `gz_up_ac4`, `gz_up_ac5`, `gz_up_inta4`.

---

## 19.0.5.7.0 — 2026-10-13 (upgrade clínico: família única e funil em Relatórios)

MINOR. Sem migração.

### Família pela primitiva única (tarefa T5)

O autoatendimento contava a família com buscas próprias, cada uma com um
critério. Agora lê a primitiva `_gz_vinculos_familia` do `gz_clinica`: o
vínculo ativo com `titular_id` = o titular. É a mesma leitura do portal, da
mensalidade e dos termos.

- **Formulário de inclusão** (`adesao.py`): os dependentes atuais mostrados
  são os ativos **desta UC**.
- **Limite de dependentes do plano** (`adesao.py`): conta os ativos e
  **quem aguarda aprovação** (`incluir_pendentes=True`). Quem está na
  conferência continua contando, como desde 10/10.
- **CPF de dependente** (`controllers/main.py`): quem é dependente ativo de
  alguém, em qualquer convênio (`gz_titular_familia_id`), recebe a mensagem
  "cadastrado como DEPENDENTE de outro titular" e não segue como titular.

No `gz_clinica`, a constraint nova exige `titular_id` preenchido **se e
somente se** a pessoa for dependente. Com ela, "aponta um titular" e "é
dependente" passam a ser a mesma coisa em qualquer leitura.

### Menu (REL-13, tarefa T10)

O "Funil do autoatendimento" sai de **Relacionamento** e vai para
**Relatórios › Convênio**, junto de "Titulares e dependentes" e "Adesões e
saídas". Grupos: gestor e administrador.

### Mudanças que a equipe vai notar

- O "Funil do autoatendimento" mudou de lugar: agora está em Relatórios ›
  Convênio.
- O limite de dependentes do plano conta também os pedidos ainda não
  aprovados.

### Testes

`tests/test_adesao.py`, classe `TestFamiliaUnicaAutoatendimento` (4):

- o formulário mostra os ativos desta UC;
- o limite conta os ativos e quem aguarda aprovação;
- o limite conta quem está na conferência;
- `test_ficha_conta_ativos_e_quem_aguarda_em_qualquer_convenio`: a família
  na ficha do titular.

# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

Primeira entrada deste arquivo. O histórico anterior à 19.0.2.7.0 não é
reconstituído: é a mesma política dos outros módulos (`VERSIONAMENTO.md`
§4).

## 19.0.2.40.0 — 2026-12-15 (obra ARQ, F3 etapa 3c: decisões 6, 7 e 8 do dono)

MINOR (sem migração: o campo novo nasce vazio; termos antigos usam a data de criação).

- Decisão 6 do dono (15/12): o termo de exclusão guarda o momento do pedido
  (`gz.contrato.gz_motor_pedido_em`, gravado só pelo sistema na geração pelo motor) e o leva ao
  motor (`dados["pedido_em"]`): o termo imprime e o efeito cobra a multa daquele dia, assinado
  quando for.
- Testes: `test_f3_c3c_termos.py` (decisões 6 e 7: a janela do backend com a isenção do gestor);
  `test_f3_c3_termos.py` ganhou a base sem testes `_BaseC3Termos` (o mesmo cenário).

## 19.0.2.39.1 — 2026-12-15 (obra ARQ, integração arq_integ1: F3 + limpeza 1)

PATCH. Sem migração. Integra o ramo `arq_limpeza1` (cece261) sobre a F3 (`arq_f3_motor`, d3457f8).
O trabalho da limpeza foi numerado 19.0.2.34.1 no ramo dela, número que a F2 também usou e que nunca
foi publicado; aqui ele entra uma vez só, nesta versão, acima de 19.0.2.39.0 (F3) e de 19.0.2.34.1 (limpeza 1).

- Limpeza: remove `gz.termo.link.log._gz_downloads_na_hora` sem chamador (conferido no código da suíte, no fonte do Odoo, nos terceiros e nos despachos por nome; e no banco de produção em 06/12).
- Nenhuma regra da F3 muda: as funções removidas não têm chamador também no código da F3
  (conferido por nome, palavra inteira, depois do merge).

## 19.0.2.39.0 — 2026-12-15 (obra ARQ, F3 etapa 3b, C3)

MINOR (sem migração: o campo novo nasce vazio; o `gz_motor_troca` do ramo, nunca publicado, sai).

- REAUD-1: o termo de exclusão ("excluir", o titular assina) leva a multa de quem sai pela regra
  única do motor — o dado `multa` (era a multa da família) e, no fim do texto, o parágrafo com o
  valor (ou "Sem multa: isenção do gestor"); o texto do modelo não muda.
- REAUD-2: `gz.contrato.gz_motor_troca_ids` (quem sai EM PAR com quem entra) no lugar do
  `gz_motor_troca` (sim/não do termo inteiro); vai ao motor como `troca_ids`.

## 19.0.2.38.0 — 2026-12-15 (obra ARQ, F3 etapa 3, C2)

MINOR (campo novo `gz_motor_isencao`, nasce vazio; sem migração).

- BUG-1: o adaptador do termo não passa chave (o motor a faz do termo).
- BUG-4: o termo de inclusão em voo de família já encerrada só registra.
- BUG-5: `_gz_motor_termo_autoriza(..., acao)` recusa a ação que não é a do termo.
- Q-C: a isenção do gestor fica no termo (`gz_motor_isencao`, `_gz_motor_termo_gerado`) e vale na
  assinatura.

## 19.0.2.37.0 — 2026-12-15 (obra ARQ, F3 etapa 3: E5)

MINOR (campo novo `gz_motor_troca`, nasce vazio; sem migração).

- A ação `cancelar` no termo (R3: o cancelamento do balcão assinado passa pelo motor).
- `gz_motor_troca` (S2d) e o despacho `_gz_motor_dados_do_termo` (os dados da ação do motor; o dono
  de cada termo acrescenta os dele).
- `_gz_encerrar_abertos_da_familia(motivo, vinculos=None)`: com `vinculos`, só os termos que tocam
  essas pessoas; e o termo de saída do motor de quem mudou de família (R2).

## 19.0.2.36.0 — 2026-12-15 (obra ARQ, F3 etapa 2: E3, a ponte dos termos)

MINOR (acréscimo; colunas novas nascem vazias, sem migração).

- `models/motor_termo.py`: o efeito do termo assinado passa pelo motor de família — o adaptador
  único `gz.contrato._gz_motor_efeito_do_termo` chama `efetivar(acao, vínculo, Ator.termo(termo),
  dados, SEM_PREVIA, chave="termo:<termo>:<vínculo>")`; a recusa vira "falhou" com a tarefa
  (REV-2); o termo reaplicado faz o efeito uma vez. Chamado por `_gz_efeito_exclusao` e
  `_gz_efeito_inclusao` (`contrato_clinica.py`; a conferência BUG-06 mudou-se para o motor).
- Campos `gz_motor_acao`/`gz_motor_motivo` no termo (só o sistema grava); despachos
  `_gz_motor_acao_do_termo`/`_gz_motor_motivo_do_termo` (os termos em voo respondem pela ponte
  que os gerou).
- O motor com os termos: `_gz_motor_termo_autoriza` (só o termo assinado e sem efeito, só a
  família dele) e `_gz_motor_gerar_termo` para sair pelo próprio e virar titular (o termo de
  exclusão em nome do dependente); `_gz_pedir_saida_por_termo` (ARQ-Q57) quando a Gestão de
  Contratos não está instalada.
- Testes: `test_f3_e3_ponte.py` (tag `gz_f3_e3`).

## 19.0.2.35.0 — 2026-12-15 (obra ARQ, F3: S9, a cláusula da multa do dependente)

MINOR (campo novo; sem migração).

- `gz.contrato.modelo.versao.gz_multa_dependente` ("Tem a cláusula da multa do dependente") e a
  resposta ao despacho `_gz_tem_clausula_multa_dependente` do núcleo: tem multa própria quem entrou
  por termo de adesão/inclusão assinado numa versão marcada. O texto jurídico não é deste pacote.

## 19.0.2.34.1 — 2026-12-15 (obra ARQ, F2: a fábrica única dos dados de teste)

PATCH (só testes; sem migração).

- `tests/fabrica.py`: o termo "como o `gz_sign` deixa" (`termo(vinculo, evento, …)`: o `gz.contrato`, o
  pedido de assinatura concluído, o PDF final e o hash) e `familia(…, termo_assinado=True)`. Substitui
  as cópias de `test_termos_publico`, `test_pagina_multiunidade`, `test_pagina_abas` (aqui) e do
  `gz_clinica_adesao`.
- `tests/adulto.py` saiu: `NASCIMENTO_ADULTO` é da fábrica do `gz_clinica` (55 importações repontadas
  na suíte).
- `test_0512_integ` e `test_0512_responsavel` montam pela fábrica.
- Testes: `test_f2_fabrica.py` (etiqueta `gz_f2_fabrica`).

## 19.0.2.34.0 — 2026-12-05 (obra 0512, correção 2: reauditoria 0512a, Q65)

MINOR. Sem migração.

- Q65: o termo de exclusão assinado pelo PRÓPRIO dependente (`_gz_termo_assinante`, marca `gz_saida_assina_dependente`) não nasce sem o CPF válido dele no cadastro (`TEXTO_CPF_DO_ASSINANTE`) — o termo leva o CPF de quem assina. Vale em todo canal que gere esse termo.
- RA-8: "Q58" da correção 1 virou REV-Q58 (comentário e teste).
- Testes: `test_ff3b_importacao_termos` e `test_ff3c_marcas_termos` afirmam a recusa da importação de família para todos (Q63/D3 do `gz_clinica`); a guarda do `import_file` forjado numa gravação comum continua.

## 19.0.2.33.0 — 2026-12-05 (obra 0512, correção 1 da revisão independente)

MINOR. Sem migração (dados novos em `data/termo_exclusao_proprio_data.xml`, criados no `-u`).

- REV-Q58 (recomendação da revisão, não a ARQ-Q58 do dono): a tarefa do termo ligado a um vínculo vai a CADA responsável da unidade (`_gz_responsaveis_atividade`, a regra única `_gz_contato_responsaveis`), não mais só ao primeiro.
- Q54: a saída a pedido do PRÓPRIO dependente tem texto de uma linha em nome dele (modelo `modelo_termo_exclusao_pelo_proprio`, do mesmo tipo da exclusão), escolhido pelo signatário (`_gz_termo_versao_do_assinante`); o termo assinado pelo titular não muda.
- Q53: `_gz_termo_garantir` (o termo do evento nasce mesmo com o envio automático desligado; o que já existe vale) e `_gz_termo_tem_modelo`; `_gz_termo_automatico` passa a usar este.
- Testes: `tests/test_0512_responsavel.py` (Q58).
- `test_o2c_termos`: "não promete o termo desligado" virou "promete e cria mesmo desligado" (Q53), com a guarda "sem modelo, nada".

## 19.0.2.32.0 — 2026-12-05 (obra 0512, família e contrato; integração)

MINOR. Sem migração.

- Q48 (P0): os dados do termo (`_gz_dados_extras`) liam `plano.idade_max_dependente`, que saiu do `gz_clinica` 19.0.85.9.0 — nenhum termo era gerado (AttributeError). A chave `plano.idade_maxima` sai (nenhum modelo publicado na produção a usa: conferido no banco, 05/12).
- Q49: `_gz_termo_assinante` — o termo de exclusão de UMA pessoa gerado com a marca do servidor `gz_saida_assina_dependente` é assinado por ela (o balcão, "Sair do convênio (assinado por ele)"); sem chave da empresa. Saem a constante de calendário `D4A_DECIDIR_ATE` e `_gz_termo_saida_pelo_dependente` (sem chamador desde que a D4a saiu do núcleo).
- Testes: `tests/test_0512_integ.py` (etiqueta `gz_0512_integ`); `test_o2c_termos` (D4a → Q49), `test_ff3c_marcas_termos`/`test_ff3_marcas_termos` (a remessa não desativa mais: Q51) e `test_2811_s_d2` (a guarda de calendário da D4a saiu). `tests/adulto.py`: a data de nascimento adulta, relativa a hoje, dos dados de teste da suíte.

## 19.0.2.31.0 — 2026-12-05 (obra 0512, família e contrato; pacote 0512a)

MINOR. Sem migração.

- Q46: as tarefas do termo ligado a um vínculo do convênio ("Assinatura vencida", "Contrato assinado: efeito pendente") vão a quem a regra única da unidade do vínculo indica (`_gz_contato_responsaveis`: responsáveis, senão gestores, senão administrador), e não mais a quem criou o termo. Um usuário só (o primeiro da regra); a caixa "Para o gestor" mostra a tarefa a todos os gestores. Sem vínculo ou sem unidade no convênio: como antes. As tarefas abertas não mudam de dono.

## 19.0.2.30.0 — 2026-11-28 (obra 2811 "simplificar sem perder"; pacote 0811z10)

MINOR.
Migração `migrations/19.0.2.30.0/post-20-gestor-caixa-tipo.py`: as tarefas abertas do termo passam ao tipo "Gestão de contratos".

- "Registrar termo em papel" (Termo e ações) fecha o termo eletrônico aberto: o link e os lembretes param, o termo fica assinado em papel e o aceite é registrado. Sem termo aberto, o botão some.
- F2.1: as tarefas do termo ("Assinatura vencida", "efeito pendente") passam ao tipo "Gestão de contratos".
- Com taxa de adesão ou de inclusão zero, o termo e a ficha das condições do plano dizem "sem taxa". Os modelos gravados não mudam.
- Os modelos dos quatro termos e o e-mail de arquivo por unidade foram para o avançado. Data de decisão do ramo D4(a): 28/12/2026.
- Testes: E2 prova empresa, cabeçalho e recusa sempre, e o selo só com o pyHanko (sem ele, pula com o motivo).

## 19.0.2.29.0 — 2026-11-25 (ondas 2 a 5 do ciclo do contrato; pacote único com a onda 1)

MINOR.

### Onda 2 · O2A — cancelar o titular fecha tudo o que estava aberto (C7/BUG-04, D3, S2)

- **Termos por assinar.** O cancelamento do titular encerra os termos de adesão, inclusão e ADITIVO da
  família que ainda não foram assinados. O termo fica "Cancelado", com a nota "Encerrado: contrato
  cancelado".
- **Termos que continuam.** Os termos automáticos de exclusão e de cancelamento registram fato
  consumado e continuam.
- **Botão na lista.** O botão "Cancelar contrato" volta a aparecer na linha do titular, na lista da aba
  Convênio.

### Onda 2 · O2B — transferência de titularidade inteira (C5, D7, S6)

- A transferência não cria mais um termo de adesão "a assinar" para o novo titular depois do fato: ele
  assinou antes (o termo em papel é o aceite). Os termos pendentes do contrato do titular antigo continuam
  cancelados. `gz_transferir_titularidade` repassa os argumentos novos (`**dados`).

### Onda 2 · O2C — um titular só (D10), Mudar de titular (P2/S8), dependente que vira titular (D4)

- O termo de exclusão da saída do dependente adulto (D4a ligada) nasce em nome do PRÓPRIO
  dependente (`_gz_termo_assinante`, marca do servidor `gz_saida_assina_dependente`), mesmo com a
  exclusão automática desligada (`_gz_termo_saida_pelo_dependente`).
- O registro do termo de exclusão assinado diz quem assinou de fato ("assinado pelo próprio
  dependente, <nome>" com a D4a ligada; "pelo titular" nos demais casos).
- A janela S8 só promete "assina o termo de inclusão" quando o termo vai nascer
  (`_gz_termo_automatico`: envio automático ligado e modelo escolhido).
- "Mudar de titular" usa os gatilhos de termo de sempre do vínculo: inclusão na família nova
  (contratante = novo titular) e, se ligada, a exclusão na antiga.

### Onda 3 · T1-B — registro de antes/depois no evento e a tabela ato→termo

- **Tabela ato→termo** (`models/ato_termo.py`, `TERMO_DO_ATO`) e o override de
  `_gz_termos_dos_atos`: correção, troca de UC e dado livre (enquanto assina) → aditivo; inclusão →
  inclusão; exclusão → exclusão; troca de dependente → exclusão + inclusão; cancelamento →
  cancelamento; adesão → adesão; contato e dado livre sem assinatura → nenhum termo. A filiação do
  dependente assina (decisão (a)). Recusados com a porta no texto: troca de pessoa, CPF do titular,
  troca de convênio, readesão. Ato desconhecido é erro. Ainda ninguém chama (Tempo 2).

### Onda 5 · O5A — Desfazer cancelamento, só o administrador (D6)

- **Termo de cancelamento ou exclusão ainda NÃO assinado.** Ao desfazer o cancelamento, ele é
  cancelado com a nota "Encerrado sem efeito". O termo assinado fica. A janela avisa antes.

### Onda 5 · O5B — troca para outra cooperativa com continuidade (D1)

- Na troca de cooperativa, o termo de adesão da cooperativa nova (`tipo_termo_adesao`, o caminho
  do O2B) nasce "assinado em papel" com o documento e com os dependentes que foram junto
  (`_gz_termo_adesao_assinado_antes(..., dependentes=)`). O termo de cancelamento automático da
  cooperativa antiga segue como em qualquer cancelamento, e o popup o anuncia.

## 19.0.2.28.0 — 2026-11-24 (onda 1 do ciclo do contrato)

MINOR. Plano aprovado em 24/11/2026 (conselho de 20/11, decisões D1–D11 do dono).

### Tarefa A — um titular por UC (P1, D11, S5)

- Só teste: `test_fr4_troca_uc_termo.py` — o convênio do teste é cooperativa (a chave da UC só existe nela).

### Tarefa E — falecimento no núcleo (P3/C12)

* Termo de inclusão assinado depois de o titular ganhar falecimento (informado ou confirmado): o efeito fica "falhou" com a frase e a atividade ao responsável (reexecutável depois do "Não é falecimento"), sem erro 500 (BUG-06 / C12).

## 19.0.2.27.0 — 2026-11-19 (pacote 0811z2: o backup inteiro, desde o 1º termo)

PATCH, com migração só de dado (sem coluna nova).
- `migrations/19.0.2.27.0`: além do corte em 2000, TODOS os termos de TODAS as unidades voltam a
  "não arquivado" — a primeira rotina depois do -u manda o backup inteiro para o e-mail de arquivo
  de hoje (pedido do dono: e-mail novo, backup padronizado lá). Depois, cada termo vai uma vez só.
- Teto por execução: 300 → 1000 (o histórico inteiro cabe na primeira execução).
- Teste: `tests/test_1911_arquivo_pdf.py`, vermelho contra 0811z.

## 19.0.2.26.0 — 2026-11-19 (pacote 0811z: o arquivo por e-mail vira o backup dos PDFs)

MINOR. Campo novo no tipo; migração só de parâmetro (o corte do arquivo).
- "Arquivar por e-mail" no tipo de termo (`gz.contrato.tipo.gz_arquivo_email`), em Contratos ›
  Tipos de contrato, no lugar da lista fixa: os cinco da clínica marcados uma vez só (o -u não religa
  o que o dono desmarcar).
- Assinado: continua só depois de aprovado. O termo SEM efeito assinado (os do sistema antigo) passa
  a ser "aprovado" (`_gz_termos_pagina_info`): antes ficava em conferência para sempre.
- Cancelado com PDF gerado: vai também, assunto "Termo CANCELADO (sem assinatura) — …" e a
  situação no corpo.
- `migrations/19.0.2.26.0`: o corte volta a 2000 — a primeira rotina depois do -u manda o histórico
  que ainda não foi (cada termo continua indo uma vez só).
- Teste: `tests/test_1911_arquivo_pdf.py`, vermelho contra 0811y.

## 19.0.2.25.0 — 2026-11-12 (pacote 0811r, grupo B1: Definições com o rápido à mostra e o avançado recolhido)

MINOR. Só VISTA: o campo escondido continua existindo e valendo (nó com `groups="base.group_no_one"` no lugar de sempre, nada movido — as âncoras das pontes ficam onde estão); nenhuma permissão muda, nada renomeado, sem migração. Fora do modo desenvolvedor, "Mostrar o avançado" reabre a mesma página com `?debug=1` (decisão Q10 de 12/11).
- Definições › Contratos › Termos: os quatro "Enviar automaticamente" e "Pendentes de arquivo" no avançado; os quatro modelos e os e-mails de arquivo continuam à mostra.

## 19.0.2.24.0 — 2026-11-10 (obra 0811, entrega 3 / 0811c)

PATCH. A espera de 7 dias na ponte dos termos vale só para o cancelamento (BUG-03).

## 19.0.2.23.0 — 2026-11-09 (obra 0811, lote N2a: a ponte da troca de contato)

### O que muda para quem usa
- **O termo pendente acompanha a troca do contato** (`res.partner._gz_contato_trocado`, o gancho do
  `gz_clinica`): partes dos termos ainda não assinados e assinaturas pendentes do titular passam ao
  contato novo; o link antigo morre e o novo vai ao contato novo.
- **Espera de 7 dias nos termos de alto impacto** (cancelamento, exclusão, aditivo que troca a conta
  de luz — `gz.contrato._gz_acao_alto_impacto`): na troca, o link é derrubado e NÃO é reenviado
  (nota no termo); pelo link não se assina (`gz.contrato._gz_sign_bloqueio`, o texto do
  `gz_clinica`); o envio (`_gz_termo_enviar_agora`) grava o motivo em `envio_erro` e o "Reenviar
  termo" recusa com ele. No balcão, em papel, nada espera.
- **Mensagens suspensas** (falecimento informado): o termo não sai pelo link (`envio_erro`) e o
  signatário não recebe nada do `gz_sign`.

- **Revisão 1:** a nota do termo retido e a trilha do `gz_sign` dizem o motivo para a equipe
  ("Espera de segurança depois da troca de contato: até dd/mm, … só no balcão"), sem nome nem
  contato; o reenvio que falha não desfaz a troca (nota no termo, linha no registro da troca).

- **Rodada do núcleo:** a trilha diz o ÚLTIMO dia da espera ("até 17/11", pelo `_gz_contato_espera_dias` do núcleo, no fuso da unidade), não o 1º dia livre; o link da troca de contato (`/contato/confirmar/<token>`) sai mascarado no log (prefixo registrado na ponte).

### Técnico
- Arquivo novo `models/contato_ponte.py` (também `_gz_sign_bloqueio_equipe`); teste novo
  `tests/test_contato_ponte.py`;
  `tests/test_termos.py` grava o contato do titular com `contato_de_teste`.

## 19.0.2.22.0 — 2026-10-24 (FR9: termo assinado em papel)

MINOR. Sem migração.

- **Adesão em papel**: o efeito registra o aceite do vínculo pelo mecanismo existente
  (`gz_registrar_aceite("presencial", "Termo … impresso e assinado à mão, anexado por X em dd/mm/aaaa",
  documento=o papel)`); inclusão/exclusão/cancelamento: a nota leva "(em papel)".
- **Página dos termos assinados** (verificação): o termo em papel entra na lista, com "Assinado em papel
  (anexo)" no lugar do hash e do "Verificar"; o download entrega o papel anexado (foto ou PDF).
- **Arquivo diário por e-mail (FR7)**: "Assinatura: Assinado em papel (anexo)" e o papel anexado no
  lugar do PDF selado.
- `/gz/termo/<vínculo>/pdf` e o detalhe do termo no convênio ("Assinado em papel (anexo) em …").
- Assinado em papel, o termo sai da fila do envio (`envio_pendente`).

## 19.0.2.21.0 — 2026-10-24 (FR7: arquivo diário dos contratos assinados por e-mail)

MINOR. Pedido do dono: todo termo assinado e aprovado vai, uma vez por dia, para um e-mail de arquivo
da empresa, com o PDF. Sem migração (a coluna nova nasce vazia pelo `-u`).

- **Quais termos**: os cinco tipos da clínica (adesão, inclusão, exclusão, cancelamento, aditivo)
  com `estado = assinado` e situação "aprovado" da página dos termos (`_gz_termos_pagina_info`): no
  balcão, efeito executado; no autoatendimento, o pedido concluído (gancho do `gz_clinica_adesao`).
  Só os assinados a partir da data de corte `gz_termos.arquivo_email_corte`, gravada uma vez na
  instalação/-u (`data/arquivo_email_dados.xml`): o histórico não é despejado.
- **Destino**: `res.company.gz_contratos_email_arquivo` ("E-mail de arquivo dos contratos", em
  Definições › Contratos, por unidade); vazio → `gz_termos.arquivo_email` (todas as unidades); os
  dois vazios → não envia e a rotina registra 1 aviso no log.
- **Rotina** "Contratos assinados: arquivo diário por e-mail" (diária, 06:00 de Brasília, `noupdate`):
  um `mail.mail` por termo (remetente = e-mail da unidade, `with_company` da unidade), com o PDF
  assinado anexado; teto de 300 por execução. `gz.contrato.gz_arquivo_email_em` (só do servidor)
  marca o enviado — não reenvia.
- **E-mail**: assunto "Contrato assinado — <número> — <titular>"; corpo com titular, UC, dependentes
  ("—" se nenhum), convênio, data da assinatura, link `/gz/verificar/<código>` do `gz_sign` e
  "Arquivo interno da <unidade>". Sem CPF.
- **Definições**: contador de pendentes e "Enviar agora os pendentes" (só administrador).
- R7-I1 (segurança): `gz_contratos_email_arquivo` (empresa e Definições) só para `base.group_system`; a rotina lê em `sudo`.
- Testes: `tests/test_fr7_arquivo_email.py` (tag `gz_up_fr7`).

## 19.0.2.20.0 — 2026-10-22 (FW1: modo restrito do WhatsApp)

MINOR. FW1 — "Reenviar termo" é envio manual (sai no modo restrito do WhatsApp). A rotina "Termos
assinados: aviso de vencimento do link" não tem mais `active` no XML: o `-u` não a religa. Sem
migração.

## 19.0.2.19.0 — 2026-10-22 (R4b: o fecho do termo aditivo)

PATCH (só código; o texto do modelo semeado não muda). Decisão do dono: o Anexo I "O que muda" do
aditivo termina com **"Demais condições do termo original mantidas."** (o corpo já cita o termo anterior
por número e data); na troca de UC, acrescenta a **nova autorização de débito** na UC nova, no lugar da
antiga. Teste em `tests/test_fr4_troca_uc_termo.py`.

## 19.0.2.18.0 — 2026-10-22 (FR4: troca de UC no aditivo)

MINOR. Sem migração (só código). Vai junto com o `-u gz_clinica` (que já recarrega este módulo).

- `_gz_validar_efeito_aditivo`: o aditivo com troca de UC é conferido de novo ao criar o pedido de
  assinatura (UC nova de outra família, ou a UC do contrato trocada no meio do caminho → o termo não
  sai, `envio_erro` diz por quê). Na assinatura, o efeito (`gz_clinica`) confere de novo.
- Testes: `tests/test_fr4_troca_uc_termo.py` (tag `gz_up_fr4`).

## 19.0.2.17.0 — 2026-10-22 (FR3: o termo aditivo)

MINOR. Sem migração: as colunas novas do `gz.contrato` nascem vazias pelo `-u`; o tipo de termo,
o modelo e a versão publicada do aditivo nascem uma vez (`data/termo_aditivo_data.xml`,
`noupdate`).

- **Tipo de termo "Termo aditivo" (TADIT), efeito `aditivo`** (D-R4): o texto padrão ("Termo
  aditivo ao contrato de adesão … demais condições mantidas …", com a cláusula da MP 2.200-2) e o
  **Anexo I — O que muda** (tabela antes → depois, gerada do conteúdo gravado). Texto padrão **a
  validar pelo jurídico**; troca-se publicando versão nova do modelo (parâmetro
  `gz_termos.aditivo_modelo_id`, ou o modelo semeado).
- Campos do servidor no termo: `gz_aditivo_dados` (o que o efeito aplica), `gz_aditivo_resumo`
  (antes → depois, CPF mascarado) e `gz_aditivo_original_id` (o contrato que o aditivo
  retifica); ninguém grava à mão (`create`/`write` recusam fora do `sudo`; `default_get` os
  ignora).
- **Efeito ao assinar**: `_gz_efeito_aditivo` → `gz_aplicar_aditivo` do vínculo (gz_clinica). Até
  a assinatura, o contrato atual vale como está; recusado ou vencido, nada muda.
- `gz.clinica.paciente.convenio._gz_termo_aditivo(dados, resumo, original)`: gera o termo pelo
  mesmo `_gz_termo_criar` dos outros termos.
- Testes: `tests/test_fr3_aditivo_termo.py` (tag `gz_up_fr3`).

## 19.0.2.16.0 — 2026-10-21 (pacote 2110a: cláusula de aceite eletrônico nos termos)

MINOR. Migração `migrations/19.0.2.16.0/post-10-clausula-aceite.py`.

### O que muda para quem usa

- **Termos de adesão e de inclusão com a cláusula de aceite eletrônico** — **TEXTO PADRÃO, A VALIDAR
  PELO JURÍDICO**: "As partes reconhecem a validade da assinatura eletrônica realizada por
  confirmação de código enviado ao celular do signatário, nos termos do art. 10, §2º, da MP
  2.200-2/2001." (decisão m, condição 5: a assinatura do autoatendimento passa a valer com o código
  do início do atendimento). O termo de adesão tinha só "Reconheço a validade da assinatura
  eletrônica deste termo…"; o de inclusão, nada.
- **Onde mora (configurável):** no texto da versão do modelo de cada termo (Contratos › Modelos), o
  modelo escolhido nas Configurações dos termos. A migração publica uma **versão nova** do modelo
  de adesão e do de inclusão com a cláusula (antes do parágrafo do local e data; sem ele, no fim) e
  os mesmos anexos; o rascunho em aberto também a recebe. Os termos já emitidos ficam na versão
  deles. Texto que já cita a MP 2.200-2 não muda. Para trocar o texto (depois do jurídico): nova
  versão do modelo, como sempre.

### Para quem programa

- `gz.contrato.modelo._gz_garantir_clausula_aceite()` (idempotente; devolve as versões
  publicadas) e `gz_corpo_com_clausula(corpo)` em `models/clausula_aceite.py`; instalação nova: a
  versão 1 dos dados já vem com a cláusula (`data/termos_data.xml`).
- Testes: `tests/test_m1_clausula_aceite.py` (`gz_up_fm1`).

## 19.0.2.15.0 — 2026-10-20 (pacote 2010a: as marcas do link dos termos são a sentinela do servidor)

MINOR. Sem migração. Esta versão leva também o que a FF3, a FF3b e a FF3c fizeram depois da 1910b
(seções abaixo): a 1910b foi instalada com o código da `f2`, sem elas.

### FH1 — o link dos termos assinados (20/10/2026)

- **`gz_termo_link_interno`** só com a sentinela do servidor (`gz_clinica/models/gz_marcas.py`):
  com a chave forjada no contexto, o administrador reabria um link REVOGADO com o mesmo endereço
  (que pode ter vazado) e regravava o endereço e a revogação sem os botões (sem o registro no
  histórico do link). Os botões "Gerar novo link", "Prorrogar", "Revogar" e o "Arquivar" da tela
  continuam.
- **`gz_expurgo_retencao`** no registro de acesso (`gz.termo.link.log`): só a rotina de retenção
  (o ACL já não deixava ninguém apagar; a regra ficou igual às outras).
- Testes: `tests/test_fh1_marcas_termo_link.py` (`gz_up_fh1`).

### FF3 — as marcas que calam o termo só valem no servidor (19/10/2026; depois da 1910b)

F2-M1 da confirmação de segurança da f2. Sem migração.

- `_gz_termos_ignorar` (remessa, transferência, cascata do titular, "termos desligados", carga de
  módulo, importação) só vale em `sudo`: as marcas vinham do contexto, que numa RPC é do cliente, e
  a recepção incluía, excluía ou cancelava sem o termo da família. Quem marca de dentro grava em
  `sudo` (a remessa e a transferência no `gz_clinica`, a cascata do titular, a aprovação e o
  cadastro do autoatendimento; a carga de módulo é do `SUPERUSER_ID`).
- ~~**Muda:** a importação de vínculos pela tela passa a gerar os termos~~ — revisto na FF3b
  (abaixo): a importação do administrador do sistema continua sem termos.
- Testes: `tests/test_ff3_marcas_termos.py` (`gz_up_ff3`).

### FF3b — a importação do administrador não manda termos (19/10/2026; depois da 1910b)

Ajuste da FF3 (`decisao_f3b.md`). Sem migração.

- `_gz_termos_ignorar`: `import_file` (posto pelo `base_import` com o usuário que importa, sem
  `sudo`) vale também para quem é **administrador do sistema** (`base.group_system` — quem já pode
  desligar os termos nas Configurações). Uma carga dele mandaria um termo a cada família de uma vez,
  e mensagem enviada não se desfaz. As outras marcas continuam só em `sudo`.
- **Continua:** recepção e gestor importando (ou com `import_file` forjado por RPC numa gravação)
  geram e enviam o termo como qualquer inclusão, exclusão ou cancelamento. O administrador fora da
  importação também.
- Testes: `tests/test_ff3b_importacao_termos.py` (`gz_up_ff3b`): o `load` e a importação pela tela
  (`base_import.import.execute_import`) do administrador, sem termos; recepção e gestor, com termos.

### FF3c — as marcas que calam o termo são do servidor (19/10/2026; depois da 1910b)

Pendências A–C da FF3b (`decisao_f3c.md`). Sem migração.

- `_gz_termos_ignorar`: as marcas da suíte (`gz_remessa`, `gz_transferencia`, `gz_termo_cascata`,
  `gz_termos_desligados`) valem só com a sentinela do servidor (`gz_clinica/models/gz_marcas.py`) e
  em `sudo`; `install_mode` só para o usuário do sistema (a carga de módulo, `gz_na_carga_do_modulo`
  do `gz_clinica`); `import_file` só quando o usuário real é o administrador do sistema (a
  importação dele, FF3b) — o `sudo` não troca o usuário. A cascata do titular marca com a sentinela.
- **Efeito:** "Cancelar contrato", a remessa do titular e a aprovação da solicitação "convênio" do
  portal geram o termo mesmo com as marcas no contexto da requisição (antes: sem termo de
  cancelamento ou de inclusão). A transferência, a remessa do dependente (sem termo), a importação
  do administrador (sem termo) e a carga de módulo (sem termo) continuam como antes.
- Testes: `tests/test_ff3c_marcas_termos.py` (`gz_up_ff3c`; o caso A também pela rota
  `/web/dataset/call_kw` + `call_button`).

## 19.0.2.14.0 — 2026-10-19 (entrega 1910b, tarefa FF1: filiação no Anexo I)

MINOR. Sem migração.

### O que muda para quem usa

- **Anexo I ("Grupo familiar")**: em cada DEPENDENTE, depois da data de nascimento, "Nome da mãe" e
  "Nome do pai" (do cadastro do paciente, `gz_clinica`). Dependente sem o dado (entrou antes) sai
  "Não informado". Vale para os termos de adesão, inclusão e exclusão (a mesma ficha); o titular não
  ganha as linhas. Termo já gerado ou assinado não muda (o documento guardado é o assinado).

### FG1 — WhatsApp e Notas na aba "Contratos assinados" (19/10/2026; mesma versão, a 1910b não saiu)

Pedido do dono: "na parte de termos assinados, junto com o botão de 'baixar', preciso também de um
botão de WhatsApp e notas. Semelhante ao que temos na aba de 'Contratos parados'." Sem migração.

- **Página** (`/gz/termos/painel`, aba dos assinados): na coluna "Ações", o "Baixar PDF" de sempre e,
  ao lado, o **WhatsApp** e o ícone das **Notas** com o contador de anotações (no celular, "Notas (N)")
  — o MESMO pedaço da aba dos parados (`termos_acoes_contato`, extraído de `termos_parado_acoes`). O
  WhatsApp desabilitado diz o motivo (fixo, sem celular); quem pediu para sair ganha o selo e o botão
  continua. Sem o autoatendimento, a coluna é a de antes.
- **Rotas**: `GET /gz/termos/painel/whatsapp/termo/<id>` (303 para o wa.me; o número nunca no HTML;
  registro `whatsapp` com o termo); o painel `GET/POST /gz/termos/painel/notas/<ref>` aceita a
  referência `t<id>` (o termo), com as mesmas regras dos parados: tetos (`viu_notas` 300/h, `anotou`
  no de 60/h), registro com o termo, assinatura da linha (HMAC, 24 h) exigida em todo POST, CSRF,
  página neutra (404) + "Recusado" para o termo que a aba não mostraria àquele link.
- **Ganchos** novos em `gz.termo.link` (padrão vazio/None): `_gz_assinados_acoes`,
  `_gz_assinados_whatsapp`, `_gz_assinados_notas`, `_gz_assinados_anotar`; e `_gz_termo_da_aba` (o
  termo, pelo domínio de sempre, de todas as unidades do link). Implementados no `gz_clinica_adesao`.
- **Nada muda** no download, no hash, na verificação e na lista dos assinados.
- Testes: `tests/test_g1_assinados.py` (`gz_up_fg1`, ganchos simulados).

## 19.0.2.13.0 — 2026-10-19 (entrega 1910a, rodada FE2: o aceite antigo na empresa do convênio)

MINOR. Sem migração. Junto com `gz_sign` 19.0.6.14.0 e `gz_contratos` 19.0.1.8.0.

- **E1-2**: o aceite antigo por assinatura do vínculo (`gz_clinica`, botão e assistente) criava o
  pedido na empresa ATIVA e selava o termo de um convênio da MFU com o certificado da FOR. A ponte
  responde ao gancho novo do `gz_sign` (`_gz_sign_empresa()`): a "Filial que atende" do convênio;
  sem ela, a empresa do titular. O termo antigo sai com o cabeçalho dessa empresa (`_gz_termo_pdf`
  com `with_company`). Quem não é da empresa do convênio não cria o pedido. `gz_clinica` intocado.
- **E1-3**: a ligação automática do convênio no contrato usa o caminho interno novo (`_gz_interno`).
- Testes: `tests/test_e2_aceite_empresa.py` (`gz_up_fe1`).

### Correções da reauditoria da `e2` (rodada FE3, 19/10/2026; mesma versão)

- **E2-2 (anterior à 1910a)**: a "Filial que atende" do convênio (`res.partner.convenio_company_id`,
  campo do `gz_clinica`) decide a empresa dos termos e do aceite (texto e selo) — e era gravável por
  uma recepcionista de outra unidade. Agora (`models/convenio_filial.py`, sem tocar o `gz_clinica`):
  trocá-la, ou criar o convênio já com ela, fora do `sudo`, só o Administrador da Clínica
  (`gz_clinica.group_gestor`; o Gestor da Rede e o administrador do sistema herdam), só entre
  empresas dele (a de antes e a nova), com nota no histórico do convênio (de qual para qual, quem).
- **E2-4**: `envio_erro` (o motivo de o termo não ter saído) só é gravado pelo envio (`create`/`write`
  recusam fora do `sudo`); o envio que falha chama o gancho novo `_gz_termo_envio_falhou(motivo)` —
  é dele que o autoatendimento parte para o aviso "Termo não gerado", e não de qualquer gravação.
- Testes: `tests/test_e3_filial_e_origem.py` (`gz_up_fe1`): também o pedido avulso apontando para o
  vínculo de um convênio da MFU (E2-1), que não registra mais o aceite.

### Ajuste da reauditoria da `e3` (rodada FE3b, 19/10/2026; mesma versão)

- **E3-1**: a "Filial que atende" e o `envio_erro` são conferidos no registro CRIADO (não só no
  `vals`): a recepção só da FOR criava, com `default_convenio_company_id` (ou o seu `ir.default`), um
  convênio "da ICA", e o `default_envio_erro` gravava o motivo do termo não enviado.
- Testes: `tests/test_e3b_defaults.py` (`gz_up_fe1`), também o E2-1 pelo contexto no vínculo.

## 19.0.2.12.0 — 2026-10-17 (contratos parados como extensão do CRM + notas)

MINOR. Entrega 1710d, tarefa FD1. Sem migração neste módulo (o `gz_clinica_adesao` 19.0.5.12.0 traz
a dele). Pedido do dono de 17/10/2026: "Qualquer estágio antes da assinatura deveria aparecer em
contratos parados, inclusive 'Novo Lead'. O label deve ser o label do estágio, funcionando como uma
extensão do CRM … Ao lado do botão de WhatsApp poderia ter um ícone de 'notas' que exibe as notas
do CRM e possibilita incluir novos detalhes … Essas informações adicionadas pela página de termos
ficam gravadas no chatter."

### O que muda para quem usa (a página dos termos, aba "Contratos parados")

- **Faixa do gargalo** acima da tabela: todos os estágios do CRM até a assinatura, na ordem do
  funil, cada um com quantos estão parados nele (vale a unidade, o período e a busca). Tocar num
  estágio filtra a lista; "Todos" limpa; estágio sem ninguém aparece esmaecido. No celular, a faixa
  rola dentro do cartão. O contador da aba continua sendo o total.
- **"Situação" = o estágio do CRM**, na cor do estágio; embaixo, "Termo recusado"/"Termo vencido"
  quando acrescenta, e "há N dias neste estágio".
- **Ícone "Notas e histórico"** ao lado do WhatsApp (no celular, "Notas (N)"), com o número de
  anotações. Abre um **painel lateral** (a "ficha do caso"; no celular, tela cheia): o estágio, o
  pedido ou o lead, os botões da linha, as notas do CRM, **"Nova anotação"** (até 1000 caracteres;
  fica no histórico do Odoo como anotação interna, em nome de quem tem o link, sem nada ir para o
  cliente) e o histórico (mais novo primeiro). "‹ anterior / próximo ›" percorre a página sem
  fechar; Esc, × ou o fundo fecham. Sem JavaScript, o ícone abre a mesma ficha numa página com
  "Voltar à lista".
- O lead do CRM (sem pedido) aparece na lista com "Lead do CRM · <nome>" e só o WhatsApp (não há
  link a reenviar).

### Segurança (página pública por token)

- Rotas novas: `GET/POST /gz/termos/painel/notas/<ref>` (`ref` = `p<id>` pedido ou `l<id>` lead,
  conferida por `^[pl][0-9]{1,9}$`; `?fragmento=1` devolve só o painel) e
  `GET /gz/termos/painel/whatsapp/lead/<id>`. Sessão revalidada em toda chamada, robô → página
  neutra, cabeçalhos privados; referência fora do formato, de outra unidade ou que deixou de ser
  parada → página neutra (404) + "Recusado" da sessão. POST com CSRF.
- Registro: "Fez uma anotação" (`anotou`, conta no teto de 60 ações por hora) e "Abriu as notas"
  (`viu_notas`, teto PRÓPRIO de 300 por hora contra raspagem do histórico — passou, 429 e uma
  atividade por dia a quem gerou o link), os dois guardados 12 meses. O texto da anotação não vai
  para o registro (fica no chatter).
- O filtro do estágio (`estagio`/`estagio_atual`) só aceita dígitos e um estágio DA FAIXA; o resto
  vira "todos" — nunca amplia.

### Para quem programa

- Ganchos novos em `gz.termo.link` (padrão None — sem o autoatendimento, as rotas novas dão 404):
  `_gz_parados_notas(ref)`, `_gz_parados_anotar(ref, texto)`, `_gz_parados_whatsapp_lead(lead_id)`;
  `_gz_parados_pagina` ganha `estagio` e devolve `estagios`, `estagio` e `total_geral`; as linhas
  ganham `ref`, `lead`, `lead_nome`, `primeiro_nome`, `estagio`, `anotacoes` e `sem_reenvio`.
- `gz.termo.link.log._gz_registrar(..., referencia=)` e `_gz_notas_na_hora`; `referencia` passa a se
  chamar "Referência" (pedido ou lead) e aparece no registro de acesso, com o filtro "Notas".
- Templates novos: `termos_parado_situacao`, `termos_parado_acoes` (a linha e o painel usam os
  mesmos botões), `termos_notas_conteudo` (o painel) e `termos_notas_pagina` (sem JS). O JS fica no
  `<script>` que já existia, sem biblioteca.

### FD2 — correções das auditorias da `d1` (mesma entrega, mesma versão)

- **O POST das notas que não grava é uma leitura** (texto vazio, invisível ou longo devolve o painel
  com o histórico): teto próprio das notas (300/h, 429) e registro `viu_notas` antes de devolver
  (D1-1 da auditoria de segurança: um link vazado lia todo o histórico sem limite nem rastro).
- **A anotação não se perde** (D1-M1): a falha no envio não troca mais o painel — o erro aparece
  acima da caixa e o texto fica (rascunho no `sessionStorage` do navegador até salvar); o recado do
  404 cobre os dois casos ("Não deu para abrir: este caso saiu da lista (andou no funil) ou a sessão
  terminou. Atualize a página."); o caso que andou e saiu da lista ainda recebe a anotação, com o
  aviso "Anotação salva. Este caso andou e saiu da lista." e sem o histórico (template novo
  `termos_notas_saiu`; o gancho `_gz_parados_anotar` devolve `saiu`).
- **Motivo da recusa** no cabeçalho do painel (`motivo_recusa` do gancho `_gz_parados_notas`) e o tipo
  "Aviso à equipe" no histórico (D1-M2).
- **"Buscar" procura em todos os estágios** (o botão manda `buscar`; Enter usa o mesmo): o filtro da
  faixa que valia não esconde o resultado; com estágio e busca, o vazio diz "Nada encontrado para
  “…” em “<estágio>”. Toque em “Todos”…" (D1-B3).
- **FD2b — assinatura da linha na gravação das notas.** O formulário do painel de uma linha PARADA
  leva um campo oculto `assinatura` = "<carimbo>.<HMAC do servidor>" (`odoo.tools.misc.hmac`, chave
  `database.secret`, escopo `gz_contratos_clinica.termos.nota_linha`) sobre (id do link, impressão
  atual do link, ref, carimbo), válida por 24 h (`gz.termo.link._gz_assinar_linha` /
  `_gz_assinatura_valida`). TODO POST das notas exige a assinatura daquela linha, daquele link e do
  endereço atual: ausente, adulterada, de outra ref, de outro link, de endereço trocado ou vencida →
  a mesma página neutra (404) e "Recusado" da ref que não existe — o gancho nem é chamado. Fecha o
  "gravar em qualquer id das unidades" e o oráculo 200 × 404 do caso que andou; a resposta do caso
  que saiu devolve a MESMA assinatura (não renova).
- **FD2c — reauditorias da `d3`.** Assinatura fora do formato (HMAC que não é hexadecimal minúsculo
  de 64 caracteres, inclusive com caractere não ASCII) → "Recusado" + página neutra 404, conferida
  ANTES do `consteq` (antes dava 500 sem registro, D3-2). O rascunho da anotação passa ao
  `localStorage`, por (link, linha), válido por 24 h e apagado ao salvar (vale na aba nova do link
  aberto de novo; D3-B1); o recado do 404 diz "Abra o link de novo (pode ser noutra aba)…". Estilo do
  item "Registro" no histórico.

## 19.0.2.11.0 — 2026-10-17 (página dos links dos termos fluida)

MINOR (marcação e CSS da página pública; sem migração, sem mudança de regra). Entrega 1710c, tarefa
FC6. Pedido do dono de 17/10/2026, com captura da produção: "ocupar mais a largura da tela … alguns
botões 'vazando' pra fora do layout … deixar essas páginas dos links mais fluidas".

### O que muda para quem usa

- **A página usa a largura da tela** (até 1680 px, margem lateral de 16 a 32 px): cabeçalho,
  filtros, abas, tabelas e rodapé no mesmo contêiner. Antes: 1180 px fixos, centrados.
- **Nada vaza do cartão** nas duas abas, com uma ou várias unidades: o nome da unidade, o titular e
  os dependentes quebram linha dentro da própria coluna; data, selo de situação ("Termo recusado",
  "Falta assinar") e botões não quebram. Na captura do dono (link de várias unidades, 1490 px), as
  colunas "Reenviar link" e "WhatsApp" ficavam para fora e o selo, cortado.
- **Aba "Contratos parados": coluna "Ações"** com "Reenviar link" e "WhatsApp" — lado a lado a partir
  de 1200 px, um embaixo do outro abaixo disso; o motivo do botão desabilitado continua logo
  depois dele (e ao passar o mouse). Quando os dois estão desabilitados pelo mesmo motivo (sem
  celular, telefone fixo), o motivo aparece uma vez só.
- **Busca e "Unidade" na mesma linha** quando cabem (link de várias unidades).
- **Coluna "Unidade"**: mostra o "Nome para o associado" da unidade (Definições › Contratos ›
  "Autoatendimento do convênio — o que o associado vê nesta unidade") quando preenchido, com a razão
  social completa ao passar o mouse; em branco, a razão social, que quebra linha sem empurrar as
  outras colunas. Preencher esse nome em cada unidade deixa a coluna (e o seletor) mais curtos.
- **Tablet (641–1023 px)**: se a tabela não couber, ela rola **dentro** do cartão, com a coluna dos
  botões presa à direita; a página nunca rola na horizontal. **Celular (até 640 px)**: o modo de
  cartões de sempre.

### Para quem programa

- `termos_publico_templates.xml`: contêiner `--gz-largura`/`--gz-margem`; `.gz-filtros-linha`;
  tabelas dentro de `div.gz-rolagem` (`overflow-x: auto; position: relative` — o texto só para
  leitor de tela, absoluto, também fica dentro); `th.gz-col-acoes`; a aba dos parados tem uma
  coluna "Ações" (`td.gz-acao.gz-acao-parado` > `div.gz-acoes`, flex em coluna, grid de 2 colunas a
  partir de 1200 px); `td.gz-unidade` com `width: 15%` e `title` (o `data-rotulo` vem depois do
  `title` para continuar colado ao texto).
- `controllers/termos_publico.py`: `GzTermosPublico._gz_nomes_completos(unidades, rotulos)` →
  `nomes_unidades` no contexto do painel ({rótulo da coluna: razão social}, só quando o rótulo é
  diferente da razão social e não se repete entre as unidades do link).
- Teste: `tests/test_c1_pagina.py::TestFC6PaginaFluida` (`gz_adesao_up`, `gz_up_fc6`).

## 19.0.2.10.0 — 2026-10-17 (link dos termos com várias unidades e o seletor "Unidade"; correções da auditoria funcional)

MINOR. Migração `migrations/19.0.2.10.0/post-10-links-unidades.py`. Entrega 1710b: tarefa PAR2 e a
onda c1 (auditoria funcional de 17/10/2026, tarefa FC4). Pedido do dono de 17/10/2026 ("dar acesso
a mais de uma empresa por link … e um seletor de empresa"). Vai junto com o `gz_clinica_adesao`
19.0.5.10.0 (mesmo pacote).

### Onda c1 — o que muda para quem usa

- **Aviso antes de o link vencer** (M11): 7 dias antes, quem gerou o endereço (sem ele, o
  administrador) recebe a atividade "O link de <nome> vence em dd/mm — Prorrogar" — uma vez por
  validade; prorrogar fecha a atividade, revogar a apaga. Rotina nova "Termos assinados: aviso de
  vencimento do link (7 dias antes)", diária, até 200 links por rodada.
- **A recepção não tranca mais a entrada das outras** (bloqueio do IP): só as recusas na ENTRADA
  pelo endereço contam nas 10 em 15 minutos; as recusas de quem já está com a página aberta (pedido
  que andou, link revogado no meio) ficam no registro ("Recusa dentro da sessão") e no teto da hora
  do link. Na clínica, todas as recepções saem pelo mesmo IP.
- **Aba "Contratos parados"** abre com TODOS, do mais antigo para o mais novo; o período é filtro
  opcional (M2; o parado antigo é o que mais precisa de alguém). Ver o `gz_clinica_adesao` para o
  reenvio do pedido do convite e o telefone fixo.
- Endereço com `?unidade=` com dígito estranho ("²") ou `?p=` enorme não dá mais erro 500: o
  primeiro é ignorado, o segundo vai para a última página (Q1, Q2).

### Onda c1 — para quem programa

- `gz.termo.link._cron_aviso_vencimento(limite=200)`, `_gz_avisar_vencimento`,
  `vencimento_avisado_em`; tipo de atividade `atividade_link_vence`;
  `gz.termo.link.log.na_sessao` e `_gz_registrar(..., na_sessao=False)`; `_gz_ip_bloqueado` conta
  só `na_sessao = False`. Testes: `tests/test_c1_pagina.py` (`gz_up_fc4`).

### PAR2 — o que muda para quem usa

- **Um link, várias unidades** (Contratos › Configuração › Links dos termos assinados): o campo
  "Unidade" virou **"Unidades"** — marque uma (a secretária), algumas (quem cobre a outra) ou todas
  (o Comercial, visão 360 dos contratos). Padrão: a empresa ativa. Ao menos uma.
- **Incluir ou tirar unidade num link já entregue** vale na hora, **sem trocar o endereço** (a
  secretária que cobre a outra só pelo tempo da falta) — inclusive para quem está com a página
  aberta, na próxima requisição. Cada mudança fica no histórico do link (quem incluiu/tirou qual
  unidade e quando). Só grava quem enxerga todas as unidades envolvidas: as atuais (regra de
  empresa) e as incluídas (marcadas no seletor de empresas de quem grava).
- **Na página**, com mais de uma unidade: o seletor **"Unidade"** ("Todas as unidades", padrão, e
  cada unidade do link), que filtra as duas abas e os dois contadores e passa de uma tela para a
  outra como a busca e o período; as tabelas ganham a coluna **"Unidade"** (o nome público da
  unidade); o cabeçalho diz "Termos assinados · N unidades". Com uma unidade, a página é a de
  antes.
- **Segurança igual, por conjunto:** a lista, o download do PDF, o reenvio e o WhatsApp valem para
  as unidades do link e só para elas (fora delas: a mesma página 404 de sempre). O seletor só
  aceita unidade do link — qualquer outro valor é ignorado (volta "todas as unidades" do link).
- **Lista dos links:** um link de várias unidades aparece só com todas elas marcadas no seletor de
  empresas (ver o link é ver os termos de todas). O registro de acesso leva a unidade do ato (a do
  termo baixado, a do pedido); abrir, recusa e limite de um link de várias ficam sem unidade e
  aparecem junto com o link.
- **Teto da hora:** a recusa de um id fora do link (termo ou pedido) passou a contar nos 60 por
  hora (achado P2 da auditoria da par1): varrer ids dá 429 depois de 60 tentativas, e o registro
  guarda só os 10 primeiros "Acima do limite" da hora (o aviso a quem gerou o link continua).

### Migração (o que acontece no deploy)

- Cada link existente fica com a unidade que tinha (mesmo endereço, validade e registro). A
  migração confere link a link e para o `-u` se algum ficar sem a unidade; depois apaga a coluna
  antiga `gz_termo_link.company_id` (a unidade passa a morar só em `gz_termo_link_company_rel`).
  Idempotente.

### Para quem programa

- `gz.termo.link.company_ids` (M2M); `company_id` é calculado, sem coluna (a unidade quando há
  uma; `create`/`write` com `company_id` ainda funcionam e viram `company_ids`).
  `_order = "name, id"`. `_gz_unidades_mudaram`: depois de gravar as unidades, `AccessError` se
  alguma incluída não está em `env.companies` (fora de `sudo`) e nota no chatter do link.
- Novos: `_gz_unidades`, `_gz_ids_unidades(unidade)` (o conjunto nunca passa do link: unidade de
  fora → nenhuma), `_gz_rotulo_unidade(empresa)` (gancho; o autoatendimento usa o nome público),
  `_gz_fuso_link`, `gz.contrato._gz_termos_pagina_unidade`, `gz.termo.link.log._gz_limites_na_hora`.
- Assinaturas: `_gz_dominio_termos(..., unidade=None)`, `_gz_data_local(..., empresa=None)`,
  `_gz_registrar(..., empresa=None)`, `_gz_parados_pagina(..., unidade=None)` (`por_pagina=0` = só o
  total); os ganchos de reenvio/WhatsApp devolvem também `"empresa"` (a unidade do pedido).
- Regras: `regra_gz_termo_link_empresa` = todas as unidades do link entre as marcadas
  (`company_ids not any [id not in company_ids, active]`); `regra_gz_termo_link_log_empresa` soma a
  mesma condição pelo link.
- Controller: parâmetro `unidade` no painel e no reenvio; o PDF confere o teto ANTES da recusa.
- Testes: `tests/test_pagina_multiunidade.py` (`gz_up_par2`); `test_pagina_abas.py`: o teste das
  duas abas pula sem o autoatendimento (achado P1).

## 19.0.2.9.0 — 2026-10-17 (página dos termos: abas "Contratos assinados" e "Contratos parados")

MINOR, sem migração (colunas novas no registro de acesso). Entrega 1710a, tarefa PAR1. Pedido do
dono de 17/10/2026.

### O que muda para quem usa

- **Duas abas na página dos termos** (link da secretária): "Contratos assinados" — a lista de
  sempre, sem mudança — e "Contratos parados", com o contador. A aba nova só existe com o
  autoatendimento (`gz_clinica_adesao`) instalado; sem ele, a página fica exatamente como antes.
- Os botões da aba nova (`/gz/termos/painel/reenviar/<id>`, POST com CSRF, e
  `/gz/termos/painel/whatsapp/<id>`) vivem na sessão aberta pelo token, como o download: sem
  credencial no caminho, com os mesmos cabeçalhos privados, 404 idêntico para pedido de outra
  unidade ou sessão inválida, robô sem efeito.
- **Teto da hora único**: download, reenvio do link e clique no WhatsApp contam juntos nos 60 por
  hora do link (429 + registro "Acima do limite", como já era o download).
- **Registro de acesso**: atos novos "Reenviou o link" e "Abriu o WhatsApp" (imutáveis, 12 meses
  de guarda), com o pedido do ato (`res_model`, `res_id`, `referencia` = nº AUT).

### Técnico

- Ponto de extensão em `gz.termo.link` (`models/termo_link.py`): `_gz_parados_disponivel`,
  `_gz_parados_pagina`, `_gz_parados_reenviar`, `_gz_parados_whatsapp` (base: "não há"); o
  autoatendimento os implementa (`gz_clinica_adesao/models/pagina_parados.py`).
- `controllers/termos_publico.py`: o painel virou `_gz_painel` (as duas abas, `aba`/`aba_atual`;
  os botões das abas enviam o formulário da busca por POST — a busca e o período passam de uma aba
  para a outra sem ir para o endereço). `gz.termo.link.log._gz_registrar(..., registro=None)` e
  `_gz_atos_na_hora`.
- Testes: `tests/test_pagina_abas.py` (`gz_up_par1`): sem o autoatendimento a página é a de antes
  e as rotas novas dão 404; com ele, as duas abas; as rotas novas sem credencial no caminho.

## 19.0.2.8.0 — 2026-10-16 (upgrade do autoatendimento: termo na unidade certa e página dos termos assinados)

MINOR. Migração `migrations/19.0.2.8.0/post-10-termos-empresa.py`. Decisões do dono D2 e D3 e
decisões 5 e 7 do coordenador (15/10/2026).

### O que muda para quem usa

- **O termo de inclusão nasce na unidade do convênio** (achado A3). Antes nascia na empresa do
  site: o termo de um convênio da MFU saía com a razão social e o CNPJ da FOR, e o pedido de
  assinatura e os avisos herdavam a empresa errada. Convênio "válido em todas" (sem filial): como
  antes. Consequência na tela: quem não marca a unidade no seletor de empresas não vê esses termos
  na lista de Contratos.
- **Página dos termos assinados por link, sem login** (Contratos › Configuração › Links dos
  termos assinados, só administrador). Um link por secretária, de UMA unidade: lista os termos
  assinados de adesão, inclusão, exclusão e cancelamento dos últimos 30 dias (ou outro período,
  até 366 dias), busca por nome, referência ou CPF completo exato (o CPF nunca aparece na tela), 50
  por página, e baixa o PDF assinado.
  - O endereço aparece **uma vez**, ao gerar ("Copiei" fecha). Perdeu: "Gerar novo link" (o antigo
    para na hora). Validade de 90 dias, "Prorrogar 90 dias" mantém o endereço (máximo 365 dias a
    partir de hoje), "Revogar" vale na próxima requisição, inclusive para quem está com a página
    aberta.
  - Sem PIN: cada abertura, busca, download, recusa e excesso fica num registro **imutável** (nem
    o administrador edita). 10 recusas do mesmo IP em 15 minutos → bloqueio temporário (429); mais de 60
    downloads por hora no mesmo link → 429, registro e uma atividade por dia a quem gerou o link.
  - Robôs (prévia de link do WhatsApp, antivírus) recebem página neutra, sem lista e sem registro.
  - A página não carrega nada de fora, não entra em buscador nem em cache e não manda o endereço
    como `Referer`.
  - Retenção do registro: abriu/buscou/baixou 12 meses; recusado e acima do limite, 30 dias
    (rotina diária "Termos assinados: expurgo do registro de acesso").
- Com o autoatendimento instalado, a página mostra o nº AUT e a situação do pedido (aprovado, não
  aprovado, em conferência) e a busca também acha pelo nº AUT; sem ele, a página funciona igual
  (só os termos).

### Migração (o que acontece no deploy)

- Termos **já existentes** fora da unidade do convênio **não são regravados** (o assinado é
  inviolável; o que está em assinatura exigiria cancelar e reenviar). Cada um ganha **uma** nota
  interna no histórico ("Empresa do termo diferente da unidade do convênio", marca
  `ref. A3-19.0.2.8.0`), sem notificar ninguém, e uma linha no log. O destino é decisão do dono e
  do jurídico. Idempotente.

### Para quem programa

- `models/termos.py` (`_gz_termo_criar`): empresa = `convenio_id.convenio_company_id` do vínculo
  do titular → `titular.company_id` → `env.company`.
- Modelos novos `gz.termo.link`, `gz.termo.link.log` (imutável: `write`/`unlink` recusados fora do
  expurgo) e o assistente `gz.termo.link.mostrar`; token só em hash (`token_hash`,
  `groups="base.group_system"`) + `token_dica` (4 últimos caracteres).
- Rotas (`controllers/termos_publico.py`): `/gz/termos/<token>` (troca o token por sessão e
  redireciona), `/gz/termos/painel`, `/gz/termos/painel/pdf/<contrato_id>`, `/gz/termos/sair`.
  Inválido, revogado e vencido devolvem **a mesma** página 404. Cabeçalhos: `no-store`,
  `noindex`, `no-referrer`, `DENY`, `frame-ancestors 'none'`, `nosniff`.
- Ganchos `gz.contrato._gz_termos_pagina_info` / `_gz_termos_pagina_busca` (estender com
  `super()`; o autoatendimento usa).
- Regras globais `regra_gz_termo_link_empresa` e `regra_gz_termo_link_log_empresa`; ACL só
  `base.group_system`. Rotina `cron_gz_termo_link_expurgo` (diária, teto por rodada).
- Testes: `tests/test_termos_publico.py` (`gz_up_ad1p`, passa também sem o autoatendimento);
  `tests/test_termos.py::TestTermoEmpresaDoConvenio` (`gz_up_ad1k`).

### Correções da auditoria independente (onda a4, 16/10/2026; mesma versão)

- **"Reenviar termo" e "Imprimir termo" só para quem altera o vínculo** (recepção, gestor, admin);
  imprimir o PDF que já existe pede só a leitura. Antes, por RPC, qualquer usuário logado reenviava
  o termo de qualquer família (o link novo derruba o anterior). `gz_transferir_titularidade` fora do
  RPC.
- Página de termos: `/gz/termos/<token>` não aparece em claro no log do servidor; a ação "Links dos
  termos assinados" ganhou endereço próprio (`/odoo/contratos-links-termos`); "Revogar"/excluir
  conferem o acesso antes da contagem em `sudo`.
- Testes: `tests/test_rpc_privado.py` (`gz_up_ac3`).

---

## 19.0.2.7.0 — 2026-10-13 (upgrade clínico: família única no anexo do termo)

MINOR. Sem migração.

### Família pela primitiva única (tarefa T5)

O anexo "grupo familiar" do termo lia os dependentes com uma busca própria
(`contrato_clinica.py`). Quando o termo não traz os dependentes
explicitamente, ele agora chama a primitiva `_gz_vinculos_familia` do
`gz_clinica`: os vínculos ativos com `titular_id` = o titular, **nesta
UC**. É a mesma leitura do portal, da mensalidade e do autoatendimento. Sem
vínculo no termo, a lista vem vazia.

### Ferramentas MCP dos termos

As ferramentas `termos_ler`, `termo_nova_versao` e `termo_publicar`
continuam existindo, mas não moram mais no `gz_mcp_clinica`. Elas foram
para a ponte nova `gz_contratos_clinica_mcp` (`auto_install`), com o mesmo
registro e o consentimento preservado. Nada muda neste módulo por isso.
Quem tem o `gz_mcp_clinica` deixa de ser obrigado a instalar este módulo.

### Mudanças que a equipe vai notar

Nenhuma no dia a dia. Os termos saem com a mesma família que o portal e a
mensalidade mostram.

### Testes

`tests/test_termos.py`, classe `TestFamiliaUnicaTermos`:
`test_anexo_traz_os_ativos_desta_uc`.

# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

Primeira entrada deste arquivo. O histórico anterior à 19.0.36.11.0 não é
reconstituído: é a mesma política dos outros módulos (`VERSIONAMENTO.md`
§4).

## 19.0.36.14.1 — 2026-12-15 (obra ARQ, limpeza 1)

PATCH. Sem migração, sem efeito externo observável.

- Limpeza: remove `gz.repasse._gz_descricao_linha` sem chamador (conferido no código da suíte, no fonte do Odoo, nos terceiros e nos despachos por nome; e no banco de produção em 06/12).
- Só log: `gz.repasse.action_gz_reconferir`, `gz.rh.conta.config.gz_conta_do_tipo_contrato` passa a registrar `warning` ("método marcado para remoção chamado") a cada chamada, para a janela de 30 dias; nada mais muda. Teste `test_limpeza_log_0612`.

## 19.0.36.14.0 — 2026-12-05 (obra 0512, frente INTEGRAÇÃO)

MINOR. Sem migração.

- A ação "Gerar repasses da competência" (`action_gz_repasse_gerar`, o assistente do botão no
  repasse) ganha o `path` `rh-repasse-gerar`: sem ele o Odoo 19 punha o nome técnico do modelo na
  URL, e a guarda da suíte (`gz_clinica/tests/test_urls_legiveis.py`,
  `test_toda_acao_de_menu_da_suite_tem_caminho`) estava vermelha desde a 19.0.36.13.0.

## 19.0.36.13.0 — 2026-12-04 (valores combinados por unidade no cadastro do PJ)

MINOR. Migração `migrations/19.0.36.13.0/post-migrate.py`: só cria a regra do MCP para o modelo
novo (ler, criar, alterar; sem excluir), se ainda não houver. A tabela nasce **vazia**: nenhum valor
do cadastro vira linha; a carga inicial é feita depois, pelo MCP, com prévia.

- **Modelo novo `gz.pj.valor` ("Valores por unidade")**: profissional PJ × unidade × função
  (atendimento da especialidade, direção técnica, outro) × forma (por período, por atendimento,
  mensal) × vigência. Trava de sobreposição: uma linha de especialidade por forma em cada unidade
  (o repasse tem um só valor por turno), uma direção técnica por unidade, um "outro" por descrição.
  Direção técnica e "outro" são sempre mensais. `valor_vigente(employee, company, competencia,
  tipo, especialidade=None, forma=None)` devolve a linha que vale no 1º dia da competência.
- **Linha usada em repasse já apurado não muda** (valor, forma, unidade, função, início) — nem
  com o repasse reaberto (`gz_ja_apurado`) —, não se apaga nem se arquiva, e não termina antes da
  última competência que pagou. O repasse anota só as linhas cujo valor de fato usou. Linha ainda
  não usada se corrige na própria linha, e "Atualizar valores combinados" leva a correção ao
  acréscimo; apagá-la tira o acréscimo do rascunho pelo ORM (líquido recalculado). O assistente
  **"Reajustar"** (por percentual ou valor novo) encerra as vigentes na véspera e cria as novas.
- **Cadastro do PJ**: aba "Valores por unidade" (lista editável; o histórico aparece apagado), aviso
  quando a tabela difere do padrão do cadastro, "Reajustar" e "Ver vigentes por unidade". Menu
  Fechamentos › "Valores por unidade (PJ)" com o filtro "Vigentes" e agrupado por unidade.
- **Repasse** (`gz.repasse`): ao criar, a linha vigente da unidade vence o padrão do cadastro
  (turno, atendimento, mensal e o modelo); valor passado explicitamente por quem chama é mantido.
  Direção técnica e "outro" entram como acréscimo (tipo novo "Direção técnica"), anotados com a
  linha (`gz_valor_id`) e somados ao total que se apura e que a nota cobra
  (`_gz_total_apuravel`) — a unidade onde o PJ só é diretor técnico apura. "Apurar" completa o que
  está zerado e acompanha a linha reajustada entre criar e apurar (troca o acréscimo da DT, não
  soma), sem desfazer valor digitado à mão nem devolver o acréscimo que alguém apagou; "Atualizar
  valores combinados" (rascunho) regrava tudo — também pelo analista do RH. Duplicar o repasse não
  dobra a DT. Repasse apurado ou conferido nunca muda, nem as linhas usadas pela API. Aba
  "Valores combinados" com as linhas usadas (`gz_valor_ids`).
- **Gerar repasses da competência** (botão "Gerar com prévia"): um repasse por profissional e
  unidade com linha vigente (com tabela, a unidade do cadastro só entra se tiver linha, ou se a
  tabela só tiver mensais à parte, como a direção técnica noutra unidade); prévia
  com situação (será criado, já existe, sem modelo, unidade fora do seletor, cadastro em unidade
  fora do seletor) e a origem dos valores. O botão
  "Adicionar contratos PJ ativos" usa o mesmo serviço. **Quem não tem tabela segue exatamente a
  regra de antes.**
- **Duplicidade** do repasse passa a ser por profissional × unidade × mês: o mesmo PJ na MFU e na
  ICA no mesmo mês não é duplicidade.
- Segurança: RH (`hr.group_hr_user`) lê, cria e altera; gerente de RH também apaga; os demais não
  veem. Regra multiempresa: unidade da linha **ou** do profissional (a FOR vê o acordo da ICA do
  próprio cadastro; a ICA vê só o dela).
- Reajustar sugere, pelo cadastro, só as linhas de especialidade; "valor novo" único para funções
  ou formas diferentes é recusado.
- **Corrigido (defeito antigo): o líquido do repasse não acompanhava acréscimo nem desconto
  lançado depois de criar.** Dois `@api.depends` empilhados no `_compute_totais_pj` — o de cima
  sobrescrevia o de baixo. Sem migração: a produção não tem repasse gravado.
- Corrigido teste que quebrava com o calendário: `test_dominio_acha_repasse_sem_nota` usava a
  competência fixa de agosto/2026, fora da janela de 90 dias da régua desde dezembro.
- Testes: `tests/test_pj_valor.py` (tag `gz_rh_valores`), com os achados da revisão independente.

## 19.0.36.12.0 — 2026-11-12 (pacote 0811p, A2: segredo por RPC e feriado no fuso)

PATCH de segurança e de cálculo. **Migração:** recalcula a apuração gravada
dos dias vizinhos a feriado, só os ABERTOS (`migrations/19.0.36.12.0`).

- **FIX-3 — `gz.rh.config.gz_get`/`gz_ligado` privados e só chaves do RH.**
  Eram RPC públicos e liam qualquer `ir.config_parameter` em `sudo`
  (`database.secret`, senha do Secullum) para todo usuário interno. Agora
  `@api.private` e só `PADROES` ou prefixo `gz_rh.` (outra chave → `None` /
  `False`). Chamadores: só Python do próprio módulo (nenhuma view/JS).
- **FIX-6 — feriado no fuso.** `_gz_horas_previstas` e
  `_gz_eh_domingo_ou_feriado` comparavam o feriado (UTC) com o dia sem fuso:
  o dia seguinte ao feriado saía com previsto zero e extra a 100%. O dia
  agora é o LOCAL do funcionário (`tz` do recurso → calendário → empresa),
  convertido para UTC (`_gz_limites_utc_do_dia`, `_gz_tem_feriado`).
  Feriado por empresa (BUG-07 do 20) não entrou — decisão do dono (Q4).
- Testes: `tests/test_a2_seguranca_fuso.py` (tag `gz_rh_a2`).

## 19.0.36.11.0 — 2026-10-13 (upgrade clínico: gancho do apurado e "Recebe o repasse como")

MINOR. Sem migração. O RH continua sem depender da clínica: a ligação com o
repasse da clínica é da ponte `gz_clinica_repasse_rh`, que é
`auto_install`.

### Gancho `gz.repasse._gz_total_apuravel()` (tarefa B1)

O valor que precisa existir para a apuração fechar. Aqui ele é o bruto
(`valor_total`). A ponte da clínica soma a produção, que entra como
acréscimo. Três lugares passam a usar o gancho:

- **"Apurar"** (`action_apurar`): antes recusava "O total está zerado" para
  quem só recebe pela produção da clínica.
- **Status da nota** (`_compute_gz_nota_status`): diferença e convergência
  da NFS-e. Os acréscimos (`acrescimo_ids.valor`, `acrescimo_ids.tipo`)
  entram no `depends`. Comparar só com o bruto dava "divergente" para toda
  nota certa com produção. É o pedido B4 do integrador da onda 2.
- **Auto-conferência** (`_gz_auto_conferir_se_exato`): a nota que bate ao
  centavo com o apurado é conferida sozinha, e a mensagem mostra o apurado.

### "Recebe o repasse como" (`hr.employee.gz_agente_repasse_id`)

- **Sem domínio.** O antigo `[('agent', '=', True)]` filtrava pela marca de
  representante da comissão OCA, que só a PJ recebia. Por isso a pessoa
  física, o outro arranjo que a ajuda do campo promete, nunca aparecia no
  seletor. A marca sai de uso com o `gz_clinica_comissao`.
- **`_compute_partner_id`** lê os campos direto: "Recebe o repasse como",
  depois a PJ, depois o contato. A guarda `in e._fields` nunca era falsa, e
  o comentário dizia que o campo vinha do `gz_clinica_comissao`, mas o campo
  é do RH.

### Origem da quantidade em toda criação

O `create` do `gz.repasse` copia "Como foi contado" (`origem`) do cadastro
do profissional **sempre**. Antes, isso só acontecia quando o `modelo` não
vinha nos valores. O botão "Adicionar contratos ativos" manda o modelo, e o
repasse de quem conta na clínica nascia "Informe manual".

### Mudanças que a equipe vai notar

- Em "Recebe o repasse como", agora dá para escolher a **pessoa física** do
  profissional, e não só a PJ.
- Com a ponte da clínica instalada, a conferência da nota do PJ compara a
  nota com o bruto **mais a produção da clínica**. Quem só recebe pela
  produção consegue apurar.
- O repasse criado por "Adicionar contratos ativos" já nasce com o "Como
  foi contado" do cadastro.
- A desinstalação do `gz_clinica_comissao` não apaga a coluna
  `gz_agente_repasse_id`: este módulo declara o mesmo campo.

### Testes

`tests/test_rh.py`:

- `test_rh_nao_depende_da_clinica`
- `test_recebe_o_repasse_como_aceita_pj_e_pessoa_fisica`
- `test_empresa_do_repasse_prefere_quem_recebe`
- `test_origem_vem_do_cadastro_mesmo_com_modelo_informado`

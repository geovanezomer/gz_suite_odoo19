# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

Primeira entrada deste arquivo. O histórico anterior à 19.0.36.11.0 não é
reconstituído: é a mesma política dos outros módulos (`VERSIONAMENTO.md`
§4).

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

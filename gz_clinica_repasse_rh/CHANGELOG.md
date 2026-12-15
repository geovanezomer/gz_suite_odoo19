# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.1.2.0 — 2026-12-04 (a especialidade nos valores por unidade do RH)

MINOR. Sem migração (coluna nova, vazia; a tabela do RH nasce vazia).

- `gz.pj.valor` (do `gz_rh_clts_pjs` 19.0.36.13.0) ganha `especialidade_id`
  (`gz.clinica.especialidade`): sugerida do cadastro do profissional na clínica, editável,
  obrigatória na linha "Atendimento da especialidade" e vazia nas outras. O RH não depende do
  `gz_clinica`; sem esta ponte a linha usa a descrição. `valor_vigente(..., especialidade=)`
  filtra por ela.
- Telas: a coluna "Especialidade" na lista, no formulário e na aba "Valores por unidade" do
  cadastro.
- Testes: `tests/test_pj_valor_especialidade.py` (tag `gz_rh_valores`).

## 19.0.1.1.0 — 2026-10-20 (pacote 2010a: a marca da produção é a sentinela do servidor)

MINOR. Sem migração (nada gravado muda). Achado H2-B3 da auditoria de segurança 2010a
(`auditoria_adesao_1610a.md`).

- **`gz_producao_clinica` vale só com a sentinela do `gz_clinica` (`models/gz_repasse.py`,
  `gz_clinica/models/gz_marcas.py`; o `gz_clinica` vem pela dependência do `gz_clinica_repasse`).**
  A chave com que o botão "Trazer produção" grava o acréscimo "Produção da clínica" era lida com
  `True`: o analista do RH, mandando-a no contexto da RPC, digitava uma produção sem linha nenhuma
  por trás ou mudava o valor da trazida (R$ 30 → R$ 1000). Agora o botão marca com `MARCA` e o
  acréscimo confere com `gz_marca`. O botão continua trazendo e atualizando; a descrição segue
  editável.
- Testes: `tests/test_fh3_producao_sentinela.py` (`gz_up_fh3`); o `test_repasse_rh.py` cria o
  acréscimo "pelo servidor" com a sentinela.

## 19.0.1.0.1 — 2026-10-16 (onda a5 do autoatendimento: teste de RPC)

Sem mudança de código. `action_gz_trazer_producao` já conferia a escrita do
repasse (`check_access("write")`) antes do `sudo`; o teste novo
`tests/test_rpc_privado.py` (AC8) prova por RPC que portal, interno sem papel
e quem não altera o repasse são barrados, e que o fluxo do RH continua. A
versão sobe para o pacote ficar coerente com o código entregue.

## 19.0.1.0.0 — 2026-10-13 (módulo novo: produção da clínica no repasse do RH)

Módulo novo, uma ponte `auto_install` entre `gz_clinica_repasse` e
`gz_rh_clts_pjs`. Vem do upgrade clínico, tarefa B1, e aplica a decisão D2:
as regras da clínica mandam no **variável**, e o RH segue com o fixo e o
fiscal. O que o módulo faz e como usar está no `README.md`.

### O que entra

- **`gz.repasse.action_gz_trazer_producao`** (botão "Trazer produção", só
  em rascunho):
  - soma as linhas liberadas do profissional, da empresa e das competências
    até a do repasse num acréscimo "Produção da clínica";
  - o tipo `producao_clinica` entra por `selection_add`, com
    `ondelete="cascade"`;
  - as linhas ficam apuradas, com `gz_repasse_id`, `apurado_em` e
    `apuracao_ref`.
- **Soltar as linhas**: voltar a rascunho, apagar o repasse, apagar o
  acréscimo ou trocar o profissional, a empresa ou a competência devolve as
  linhas a "liberado". A cópia do repasse não leva a produção.
- **Constraints**:
  - um repasse com produção por profissional × empresa × competência;
  - produção não soma com o "valor por atendimento";
  - o acréscimo de produção não pode ser digitado à mão.
- **`gz.clinica.repasse.linha.gz_repasse_id`**: Many2one com
  `ondelete="set null"`. A ponte estende `_gz_campos_gravaveis()` para poder
  gravá-lo na linha congelada.
- **`_gz_total_apuravel()`**: soma a produção ao bruto. Assim apura quem só
  recebe pela produção, e a conferência da NF do PJ fecha com a nota certa.
  O gancho é do `gz_rh_clts_pjs` 19.0.36.11.0.
- **Ficha do profissional (RH)**: "Como contar" fica visível nos modelos
  fixo e fixo + variável. Com "Contar no módulo clínico", o "Valor por
  atendimento" some.
- **"Meus fechamentos"** (médico e dentista):
  - ACL de leitura de `gz.repasse`, `gz.repasse.acrescimo` e
    `gz.repasse.desconto`;
  - regra "só o próprio" (`employee_id.user_id = user.id`);
  - regra `1=1` para o RH, para que quem é RH **e** médico continue vendo
    todos.

### Mudanças que a equipe vai notar

- No fechamento do mês, o repasse do RH ganha o botão **"Trazer produção"**.
  A produção da clínica aparece como o acréscimo "Produção da clínica".
- Com "Contar no módulo clínico", o "valor por atendimento" do RH some da
  ficha e **não soma** com as regras da clínica: o sistema recusa os dois no
  mesmo repasse.
- Médico e dentista ganham "Meus fechamentos": leem o próprio fechamento do
  RH, sem editar.
- O RH não lê as linhas de repasse da clínica, que têm paciente e
  procedimento. Vê a soma, a contagem e as competências.

### Correções da auditoria final (A-01, A-02, A-14 — 13/10/2026)

- **A-02**: "Trazer produção" apura e o soltar libera pelos caminhos do
  sistema (`apuracao` e `soltar`, `gz_clinica_repasse`). A ponte estende
  `_gz_campos_do_caminho()` com o `gz_repasse_id` e
  `_gz_conferir_transicoes()`: a linha só fica apurada **dentro** de um
  repasse do RH. O gestor não solta nem cancela a linha apurada pelo RPC.
- **A-14**: soltar chama `_gz_repasse_apos_soltar()` nas linhas soltas: o
  ajuste pendente da linha solta cai e ela carrega o devido, em vez de o
  ajuste negativo ser pago sozinho no próximo "Trazer produção".
- **A-01** (pelo caminho real): a quantidade corrigida depois da apuração
  gera ajuste, que entra no repasse seguinte.

### Testes

- `test_repasse_correcoes_rh.py` (5, etiqueta `gz_up_fix_repasse`): 4
  falham no código anterior à correção.
- `test_repasse_rh.py` (14). Cobre:
  - trazer produção, só em rascunho;
  - segundo repasse da competência recusado;
  - valor por atendimento + produção recusado;
  - médico lê só o próprio;
  - soltar as linhas: voltar a rascunho, apagar o repasse, apagar o
    acréscimo;
  - cópia sem produção;
  - apuração de quem só recebe pela produção;
  - ficha sem "valor por atendimento".
- `test_integracao_onda2.py` (1): nota igual à produção converge e é
  conferida sozinha.

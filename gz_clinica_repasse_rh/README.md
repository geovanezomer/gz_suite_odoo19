# gz_clinica_repasse_rh — Repasse da clínica no RH (ponte)

Versão 19.0.1.2.0 (criado no upgrade clínico, 10/2026, na 19.0.1.0; tarefa B1, decisão D2).

Liga o repasse da clínica (`gz_clinica_repasse`) ao repasse mensal do RH
(`gz_rh_clts_pjs`, `gz.repasse`). A divisão de responsabilidades é:

- as **regras da clínica mandam no variável**;
- o **RH continua com o fixo** (mensal, turno, benefício) **e com o
  fiscal** (produto, PJ, retenções, nota).

## O que faz

**Especialidade nos valores por unidade do RH (19.0.1.2.0).** A linha "Atendimento da
especialidade" de `gz.pj.valor` (o valor combinado com o PJ por unidade, do `gz_rh_clts_pjs`)
usa a especialidade do cadastro da clínica (`especialidade_id`), sugerida do profissional e
obrigatória ali. Sem esta ponte, a linha usa a descrição.

**Botão "Trazer produção"**

Fica no repasse do RH, e só aparece com o repasse em rascunho. Ao clicar:

- o botão soma as linhas de repasse **liberadas** do profissional, na
  empresa do repasse, das competências até a do repasse. A linha liberada
  depois do fechamento do mês entra no repasse seguinte;
- a soma entra como **um** acréscimo "Produção da clínica", de tipo
  `producao_clinica`;
- as linhas ficam **apuradas** e apontam para o repasse (`gz_repasse_id`).

O botão "Ver linhas" mostra o que foi trazido. Ele é para quem lê as linhas
da clínica.

**Soltar as linhas**

As linhas voltam a liberadas, sem repasse, quando:

- o repasse volta para rascunho;
- o repasse é apagado;
- o acréscimo de produção é apagado;
- o repasse muda de profissional, empresa ou competência.

A linha solta que tinha **ajuste pendente** (feito enquanto estava apurada:
fatura desfeita, procedimento alterado ou removido) é conferida de novo
contra o procedimento: o ajuste corrigia uma apuração que deixou de
existir, então cai, e a linha passa a carregar o devido — refeita se o
valor mudou, cancelada se o procedimento saiu, prevista se a fatura do
item está em aberto. Assim o ajuste nunca é pago sozinho.

A cópia de um repasse não leva a produção.

**Travas no modelo** (o botão é só um dos caminhos)

- Um repasse com produção por profissional × empresa × competência: dois
  trariam a mesma produção duas vezes.
- Produção não soma com o "valor por atendimento"
  (`qtd_atendimentos × valor_consulta`): seriam dois jeitos de pagar o mesmo
  atendimento.
- O acréscimo "Produção da clínica" não pode ser digitado à mão. Só o botão
  o cria.
- A linha da clínica só fica apurada **dentro** de um repasse do RH (pelo
  "Trazer produção") e só volta a liberada pelo "soltar". Ninguém — nem o
  gestor pelo RPC ou pela importação — apura, solta ou cancela a linha à
  mão.

**Apuração e nota do PJ**

O total apurável inclui a produção (`_gz_total_apuravel`). Por isso:

- quem só recebe pela produção da clínica consegue apurar;
- a conferência da NFS-e do PJ compara a nota com o bruto + a produção.

**"Como contar" na ficha do profissional**

Na aba Remuneração do RH, com "Contar no módulo clínico", o "Valor por
atendimento" some: quem paga o variável são as regras da clínica.

**"Meus fechamentos"**, para médico e dentista

- Ficam em Consultório médico / odontológico.
- Mostram o fechamento mensal do próprio profissional, com acréscimos e
  descontos, só para leitura.
- O detalhe por atendimento continua em "Meu repasse", do
  `gz_clinica_repasse`.

## Permissões

- Médico e dentista leem só o próprio `gz.repasse`, com os acréscimos e
  descontos dele. A ACL e a regra vêm juntas, nesta ponte.
- O RH (`hr.group_hr_user`) vê todos os repasses, dentro das empresas do
  seletor. Sem essa regra, quem é do RH **e** médico passaria a ver só o
  próprio.
- O RH **não lê** as linhas da clínica, que têm paciente e procedimento. Ele
  vê a soma, a contagem e as competências. O botão confere o acesso de
  escrita ao repasse e mexe nas linhas com `sudo`, no domínio fixado pelo
  próprio repasse.

## Dependências e instalação

- Depende de `gz_clinica_repasse` e `gz_rh_clts_pjs`.
- `auto_install: True`: instala sozinha quando os dois lados estão
  instalados.
- No deploy do upgrade, entra com `-i gz_clinica_repasse_rh` explícito: uma
  ponte nova não instala durante um `-u`.

## Configuração

Não tem configuração própria. Para usar:

1. Cadastre as regras de repasse do profissional (aba Repasse, do
   `gz_clinica_repasse`).
2. Na ficha do profissional (RH), escolha **"Contar no módulo clínico"** em
   "Como contar".
3. No fechamento do mês, abra o repasse do RH em rascunho, clique em
   **"Trazer produção"** e siga a apuração de sempre.

## Para quem

- RH e financeiro: o fechamento mensal.
- Médicos e dentistas: "Meus fechamentos".

## Testes

- `tests/test_repasse_rh.py`
- `tests/test_integracao_onda2.py`

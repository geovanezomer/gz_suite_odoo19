# gz_clinica_repasse — Repasse ao profissional

Versão 19.0.1.3.0 (criado no upgrade clínico, 10/2026, na 19.0.1.0; tarefas T9 e B1).

Diz quanto cabe a cada profissional pelo que ele executou na clínica.
Substitui o `gz_clinica_comissao` (comissão OCA), que foi aposentado (ver o
README dele).

## O que faz

**Regra com vigência** (`gz.clinica.repasse.regra`)

- Por profissional. Pode ser geral, sem procedimento, ou de um procedimento.
- Modo **valor fixo**: R$ por item × quantidade.
- Modo **percentual**, sobre uma de duas bases (escolhida em cada regra):
  - o **cobrado**: o valor antes do voucher (`gz_base_comissao`);
  - a **tabela**: `valor_particular` × quantidade.
- Precedência: a regra do procedimento vence a regra geral. **Sem regra, o
  repasse é R$ 0,00** e nenhuma linha nasce.
- Duas regras com vigências sobrepostas para o mesmo profissional e
  procedimento são recusadas.
- Mudar o combinado é encerrar a regra ("Vale até") e criar outra a partir
  do dia seguinte. A vigência é o histórico do combinado.

**Linha congelada** (`gz.clinica.repasse.linha`)

- Uma linha por procedimento executado. A linha **copia** a regra aplicada
  (modo, percentual, valor fixo e base), e por isso mudar a regra depois não
  muda o que já foi gerado.
- Nasce quando a consulta é finalizada, ou quando uma linha de procedimento
  é acrescentada a uma consulta já finalizada.
- A geração é idempotente: rodar de novo não duplica (índice único parcial
  no banco).
- Situações da linha: **previsto** → **liberado** → **apurado**, ou
  **cancelado**.
- A trava fica no modelo, e vale até para o administrador. O `write` só
  aceita a situação e os dados da apuração, e o `unlink` é recusado.
- **A situação só muda pelo próprio sistema** (máquina de estados no
  modelo). Cada caminho faz só a sua transição:
  - rotina do recebido: previsto ↔ liberado;
  - "Trazer produção" do repasse do RH: liberado → apurado, sempre com o
    repasse;
  - repasse do RH reaberto ou apagado: apurado → liberado;
  - procedimento alterado ou removido: previsto/liberado → cancelado.

  Apurado nunca vira cancelado, e cancelado não volta. Gestor, importação
  e RPC (até do administrador) são recusados, mesmo mandando a chave de
  contexto: o caminho exige o superusuário, que só o servidor dá.
- O que muda depois de apurado vira **linha de ajuste**, apontando para a
  original. Os ajustes nascem liberados, na competência do mês atual.
- **O repasse acompanha a linha de procedimento.** Em consulta finalizada,
  mudar a quantidade, o procedimento, os valores da base (tabela, cobrado
  antes do voucher) ou o profissional, a data ou a empresa da consulta
  refaz o repasse:
  - repasse ainda não apurado → a linha é cancelada e gerada de novo;
  - repasse já apurado → ajuste pela diferença (positivo ou negativo);
  - mesmo procedimento e data → valem as condições copiadas na linha (a
    regra editada ou arquivada depois não entra); procedimento ou data
    novos → a regra vigente na data;
  - profissional trocado → zera para o anterior (cancelamento ou ajuste
    negativo, e a linha dele sai do procedimento) e gera a do novo.

  Voucher aplicado depois não muda nada: a base é o valor antes do voucher.
  Consulta reaberta fica como estava e é conferida de novo ao ser
  finalizada.
- Linha de procedimento removida da consulta:
  - repasse ainda não apurado → cancelado;
  - repasse já apurado → ajuste negativo.

**Momento**: quando o valor fica disponível

- O padrão é por empresa: **executado** (o padrão) ou **recebido**.
- Cada profissional pode ter o seu ("Padrão da empresa", "Executado" ou
  "Recebido").
- No recebido, a linha é liberada quando a fatura do item (a da linha, ou a
  do plano de tratamento) fica `paid` ou `in_payment`:
  - pagamento parcial não libera;
  - o item incluído no convênio, sem nada a receber, é liberado na
    execução;
  - pagamento desfeito: a linha liberada volta a prevista, e a apurada gera
    ajuste.
- A rotina "Clínica: liberar repasse recebido" roda de hora em hora.

## Telas e menus

| Onde | O quê | Quem |
|---|---|---|
| Ficha do profissional › aba **Repasse** | momento, regras editáveis, aviso "sem regra = R$ 0,00", botão "Copiar regras de outro profissional" | regras e momento: Configuração da Clínica |
| Relatórios › Financeiro › **Repasses** | pivô profissional × competência (quantidade, base, repasse) | gestor |
| Relatórios › Financeiro › **Conferência do repasse** | "Executado sem regra" (botão "Gerar repasse"), "Finalizada sem procedimento", "Aguardando pagamento" | gestor |
| Consultório médico / odontológico › **Meu repasse** | as linhas do próprio profissional | médico / dentista |
| Configurações › Financeiro › **Regras de repasse** | todas as regras | Configuração da Clínica |
| Ajustes › Clínica › bloco **Repasse ao profissional** | momento padrão da empresa e avisos | administrador |
| Painel | cartão "Repasse do mês" (Gestão) e "Meu repasse do mês" (Profissional), sem cor de partida | gestor / profissional |

## Permissões

| Papel | Regras | Linhas |
|---|---|---|
| Médico / dentista | lê só as próprias | lê só as próprias |
| Gestor | lê todas | lê todas; gera o que faltou ("Gerar repasse"). A situação muda só pelo sistema |
| Configuração da Clínica | cria, edita e apaga; usa o assistente de cópia | lê |

- Todas as leituras respeitam a regra global de empresa.
- Mudar o momento do profissional exige poder escrever regras: a trava é do
  modelo.
- A geração das linhas roda com `sudo`, para não depender de quem finalizou
  a consulta.

## Dependências e instalação

- Depende só de `gz_clinica`.
- `auto_install: False`. Instale explicitamente: no deploy do upgrade, ele
  entra com `-i gz_clinica_repasse`.
- Com o `gz_rh_clts_pjs` instalado, a ponte `gz_clinica_repasse_rh`
  (`auto_install`) leva a produção liberada para o repasse mensal do RH.

## Configuração

1. **Ajustes › Clínica › Repasse ao profissional**: escolha "Quando liberar
   o repasse". Dois avisos podem aparecer:
   - **amarelo**: "recebido" com o faturamento da clínica desligado na
     unidade. Nesse caso, só o que não tem nada a receber é liberado: ligue
     o controle financeiro ou use "executado";
   - **vermelho**: o `gz_clinica_comissao` ainda está instalado. Dois
     cálculos sobre o mesmo atendimento levam a pagar em dobro: desinstale-o.
2. **Ficha do profissional › Repasse**: cadastre as regras. Com o
   procedimento vazio, a regra é geral. Se o profissional tiver momento
   próprio, ajuste-o aqui.
3. **Profissional novo com o mesmo combinado de um colega**: use "Copiar
   regras de outro profissional". O assistente copia as regras ativas.
4. **Regra cadastrada depois do atendimento**: vá em Conferência do repasse ›
   Executado sem regra e clique em "Gerar repasse".

## Para quem

- Gestor da clínica: conferência e relatórios.
- Quem tem a Configuração da Clínica: o combinado com cada profissional.
- Profissionais: "Meu repasse".

O pagamento e o fiscal (PJ, nota, retenções) continuam no RH
(`gz_rh_clts_pjs`), pela ponte `gz_clinica_repasse_rh`.

## Fora do escopo desta versão

- Taxa de cartão, rateio, glosa.
- Regra por convênio, por dia ou por sala.
- Fração paga em pagamento parcial.
- Bonificação CLT.
- Simulação do "mês passado".

## Testes

- `tests/test_repasse.py`
- `tests/test_repasse_acesso.py`
- `tests/test_repasse_integracao.py`
- `tests/test_painel_repasse.py`

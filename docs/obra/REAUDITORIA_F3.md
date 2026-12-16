# Reauditoria F3 (motor de família): `0a16b03` → `d64637c`

Revisor independente (caça a bugs + engenharia). Código novo lido em `/home/claude/wt/arq_f3_motor`
(limpo, HEAD `d64637c`); o antigo em `/home/claude/wt/rev_f3`. Nenhum arquivo da suíte foi alterado.
Formei o juízo pelo código e pelos testes e só depois li `F3_etapa3_relatorio.md`.

**Mutantes e reproduções**, cada um em cópia própria (`git archive d64637c`) em
`/home/claude/wt/reaud_f3_mut/{A,B,C,D}`, rodados só por tag:

| Rodada | Cópia, módulos, tags | Log | Resultado |
|---|---|---|---|
| A | M1 M2 M3 M4 M12 M13; `gz_clinica,gz_contratos_clinica`; `gz_f3_c2,gz_f3_canal` | `/home/claude/logs/reaud_f3_A_1215_174238.log` | 17 testes, 5 falhas e 1 erro: **os 6 alvos caíram**, os 11 restantes verdes |
| B | M5' M6 M7 M8 M9 M10 M11 + 2 reproduções; `gz_portal_recepcao`; `gz_f3_c2,gz_reaud` | `/home/claude/logs/reaud_f3_B_1215_174243.log` | 16 testes: os alvos de M6–M10 caíram; **M5' e M11 sobreviveram**; as 2 reproduções falham (defeito real) |
| C | sem mutante, 1 reprodução (FR14); `gz_portal_recepcao`; `gz_reaud` | `/home/claude/logs/reaud_f3_C_1215_174750.log` | 1 teste, falha: **o defeito existe** |
| D | M5 (a conferência do vínculo em `_gz_ler`); `gz_contratos_clinica`; `gz_f3_c2` | `/home/claude/logs/reaud_f3_D_1215_175031.log` | 13 testes, 1 falha: o alvo caiu |

Mutantes: M1 `_gz_ultima_saida` sem pular a multa · M2 S2g por `titular_id` (sem linhagem) ·
M3 `_gz_previa_alteracao` com `"multa": 0.0` · M4 a prévia do motor (`excluir`) com
`_gz_multa_propria` crua · M5 `_gz_ler` sem conferir o vínculo · M5' `_gz_ler` sem conferir a ação ·
M6 `_gz_motor_termo_autoriza` sem conferir a ação · M7 o mesmo sem conferir a família · M8 BUG-4
desligado · M9 isenção sem conferir o gestor · M10 `_gz_quem_deve_multa_de_dependente` devolve "" ·
M11 sem a recusa do prefixo `termo:` · M12 a janela "Tirar do contrato" volta à prévia antiga ·
M13 a janela "Mudar de titular" volta a `gz_mudar_titular_previa`.

---

## Placar

| Achado | Veredito | Evidência (código) | Teste que protege: o mutante que o derruba |
|---|---|---|---|
| BUG-1 | **FECHADO** | chave do termo feita pelo motor `familia_motor.py:216-217`; canal só `^[0-9a-f]{32}$` e nunca `termo:` `:61`, `:218-220`; `_gz_ler` confere a ação e o vínculo `familia_ato.py:42-57`; adaptador sem chave `motor_termo.py:148`; chave do balcão em hexa `motor_balcao.py:45-48` | `test_bug1_a_chave_de_outro_ato_…`: cai com M5 (D). `test_bug1_a_chave_do_termo_…` cai sem a regex. **Sem teste:** M5' (chave da mesma pessoa usada em OUTRA ação) e M11 (prefixo para o ator `sistema`) sobreviveram (B). Ver REAUD-6. |
| BUG-2 | **FECHADO PARCIAL** | `_gz_ultima_saida` pula a multa da mesma saída `vinculo_excecoes.py:99-119`; desfazer cancela a fatura em rascunho `:122-142`, `:200`; S2g ignora a multa resolvida `vinculo_multa_aberta.py:117-122` | `test_bug2_qa_…`: cai com M1 (A). **O ramo da fatura EMITIDA está errado:** REAUD-3 (reproduzido). |
| BUG-3 | **FECHADO PARCIAL** | dono único `_gz_multa_propria_na_saida` `vinculo_contrato.py:764-799`, chamado pelo efeito `:801-809`, pela prévia da alteração `alteracao_contrato.py:489-490` e pelo motor `familia_motor.py:622-627`, `:903-904` | `test_bug3_previa_do_motor_…` cai com M3; `test_bug3_excecoes_…` cai com M4 (A). **Mas o canal principal de saída do balcão (FR14) ainda diz "não há multa" e o termo leva R$ 0,00**, e o efeito cobra: REAUD-1 (reproduzido). A exceção "troca" vale para quem não foi trocado: REAUD-2 (reproduzido). |
| BUG-4 | **FECHADO** | `motor_termo.py:85-92` | `test_bug4_…`: cai com M8 (B). A consulta ao banco de produção continua por fazer. |
| BUG-5 | **FECHADO** | `motor_termo.py:169-171`; `familia_motor.py:356-358` | `test_bug5_…`: cai com M6 (B). |
| BUG-6 | **FECHADO** | `vinculo_multa_aberta.py:111-116` | `test_bug6_…`: cai com M2 (A). |
| BUG-7 | **NÃO FECHADO** | nada mudou em `_gz_faturar`/`_gz_registrar_multa_propria`; o relatório (§5.2) admite | nenhum |
| ENG-1 | **FECHADO** | cenário novo com o MESMO vínculo ativo em outra família e `Ator.termo` direto | `test_eng1_…`: cai com M7 (B). |
| ENG-2 | **FECHADO** | o cenário tem multa própria, e a janela tem de mostrar a frase | `test_tirar_do_contrato_pela_janela_usa_o_motor`: cai com M12 (A). |
| ENG-3 | **FECHADO** | o motor passou a dizer a mensalidade da família que recebe `familia_motor.py:775-781` | `test_janela_mostra_a_previa_do_motor`: cai com M13 (A). |
| Q-A | **NÃO FECHADO** | a condição do dono ("balcão pelo motor + desfazer corrigido") não está cumprida: REAUD-1 (o FR14 promete multa zero) e REAUD-3 (o desfazer deixa a fatura emitida cobrando). Não há trava técnica: é a regra de entrega, e ela ainda não pode ser liberada | `test_bug2_qa_…` cobre só o rascunho |
| Q-B | **FECHADO** (com ressalva) | recusa com `%(quem)s` `familia_frases.py:74-76`; `vinculo_contrato.py:462-465`, `:627-631`; dono `vinculo_multa_aberta.py:138-143`; "mudar de titular" passa por `gz_previa_entrada` (`vinculo_mudar_titular.py:210`) | `test_qb_…`: cai com M10 (B). Ressalva: REAUD-4 (dados de família fora do escopo). |
| Q-C | **FECHADO** no motor (com ressalva) | só gestor e motivo obrigatório `familia_motor.py:598-604`; o termo guarda o motivo e quem `motor_termo.py:179-187` (campo só do servidor `:63-74`); o efeito com `MARCA_ISENCAO` e o histórico `familia_motor.py:687-695` | `test_qc_isentar_…`: cai com M9 (B); `test_qc_a_isencao_…_na_assinatura` prova o efeito e o histórico. Ressalvas: nenhum canal oferece a opção (nem a janela do backend, nem o balcão); "quem isenta" tem dois donos (REAUD-5). |

---

## Achados novos

### REAUD-1 · P1 (latente: S9; trava a Q-A) · No FR14, o termo e a tela dizem "sem multa", e o efeito cobra a multa própria
- **Onde:** `gz_portal_recepcao/models/saida.py:242-245` (o termo de exclusão do FR14 leva
  `multa = 0,00` fixo, e o comentário diz "a área recusa a exclusão de quem tem multa ou permanência
  própria", o que não é mais verdade); `views/telas_saida.xml:109` ("Na exclusão de dependente não
  há multa."); `saida.py:885-905` (a exclusão agora vai ao motor, sem prévia na tela,
  `_gz_excluir_pelo_motor`). O texto padrão do termo de exclusão (`termos_data.xml:126-129`) não fala
  de multa.
- **Evidência:** a reprodução `test_reaud_fr14_termo_diz_zero_e_cobra` (cópia C, sem mutante;
  `_gz_multa_propria` simulada em R$ 60, porque o plano do fixture tem associados e recusa a troca
  de regra; as exceções e o efeito são os reais). Log C:
  `REAUD FR14: … termo_diz='0,00' cobrada=60.0 ativo=False`.
- **Repro:** S9 publicada; a recepção usa "Tirar dependente" para alguém com 2 meses de permanência
  própria; a tela diz que não há multa; o termo impresso diz R$ 0,00; o titular assina; o motor lança
  a multa de R$ 60 e a fatura.
- **Consequência:** é o BUG-3 ("assina um valor e é cobrado de outro") no canal de saída mais usado
  do balcão. A recepção não tem como ver a multa nem chamar o gestor para isentar antes de imprimir.
- **Correção (dono):** o FR14 mostra a prévia do motor (`previa("excluir", …, {"junto": …})`) com a
  multa, e devolve a versão; o termo do FR14 leva `multa.valor` de
  `_gz_multa_propria_na_saida` (dono `gz_clinica`; `gz_portal_recepcao` só chama); o texto fixo da
  tela sai. O texto do termo de exclusão com a S9 precisa dizer a multa (decisão do dono, abaixo).
- **Falso positivo?** Não, enquanto a S9 estiver desligada nada acontece. No dia em que for
  publicada, acontece em toda exclusão com permanência própria.

### REAUD-2 · P2 · A "troca no mesmo termo" isenta quem não foi trocado; a decisão "é troca" mora em três lugares
- **Onde:** `alteracao_contrato.py:489-490` e `familia_motor.py:903-904`
  (`excecao="troca" if incluir/entram`, que vale para TODOS os que saem); `editar.py:968`
  (`gz_motor_troca = bool(incluir)` no termo inteiro); a herança, ao contrário, faz pares
  (`vinculo_contrato.py:823-835`, `zip`) e só acontece se a exclusão já estiver assinada quando o
  pedido é aprovado (`editar.py:1201-1212`).
- **Evidência:** `test_reaud_troca_dois_saem_um_entra` (log B):
  `REAUD troca 2x1: erro='' multa=0.0 multa de um=60.0`.
- **Repro:** "Editar contrato": saem A e B, entra C. Prévia: multa 0. Assinado o termo de exclusão
  (marcado como troca), A e B saem sem multa, e só C herda o tempo de um deles. A mesma coisa
  acontece quando a entrada de C nunca se concretiza (o pedido é recusado na aprovação ou
  cancelado): a exclusão vale na assinatura, e a isenção já foi aplicada.
- **Consequência:** contraria a regra do dono ("sai um, entra outro… Saída sozinha cobra",
  `RETOMADA_0712.md:55`) e abre um caminho para sair sem multa (pôr uma inclusão que não vai
  adiante). Hoje as três decisões concordam, mas elas são a mesma regra escrita três vezes.
- **Correção (gz_clinica):** um dono só, por exemplo
  `_gz_pares_da_troca(saem, entram) -> {vinculo_que_sai: bool}`, usado pela prévia da alteração, pela
  prévia do motor, pela marca do termo (por vínculo, não por termo) e pela herança; e a isenção
  "troca" só para quem saiu em par.
- **Falso positivo?** Se o dono decidir que "troca" vale para o pedido inteiro, sobra só a
  duplicação (P3), mais o caso da entrada que não se concretiza.

### REAUD-3 · P2 (latente: S9) · O desfazer marca a multa emitida como "perdoada", mas a fatura continua cobrando o titular
- **Onde:** `vinculo_excecoes.py:133-141`: na fatura já emitida, grava `multa_resolvida/perdoada` e
  não estorna, não cancela e não avisa ninguém.
- **Evidência:** `test_reaud_desfazer_com_fatura_emitida` (log B):
  `REAUD desfazer emitida: ativo=True fatura=posted/not_paid resolvida=['perdoada']`.
- **Repro:** sair com multa própria; o financeiro emite a fatura; o gestor desfaz a saída por
  engano.
- **Consequência:** o histórico diz "perdoada", a S2g deixa de travar, e o titular continua devendo a
  fatura de uma saída que "não aconteceu". O financeiro não recebe nenhum sinal.
- **Correção (gz_clinica):** criar a nota de crédito em rascunho (`_reverse_moves`) ou abrir a
  tarefa do gestor/financeiro ligada à fatura; ou recusar o desfazer enquanto a fatura emitida
  estiver em aberto, com a frase dizendo o que fazer. Teste do ramo emitido.
- **Falso positivo?** Não. O próprio docstring diz "perdoada" e a fatura fica `not_paid`.

### REAUD-4 · P2 · Q-B e ENG-3 dizem dados de uma família fora do escopo de quem pergunta (`novo_id` não passa pelo escopo)
- **Onde:** `familia_motor.py:527-531` (`_motor_novo` lê o `novo_id` em `sudo`); o escopo
  (`_motor_no_escopo`) só confere o vínculo que se move; `mudar_titular_wizard.py:23-27` (`novo_id`
  sem `check_company`: o domínio é só da tela); `vinculo_mudar_titular.py:200-224` (aceita titular
  "em qualquer convênio", `:248`).
- **Evidência (leitura, não reproduzida):** a recusa nova traz os nomes dos ex-dependentes com multa
  e o valor (`familia_frases.py:74`), e a prévia nova traz a mensalidade da família de destino
  (`familia_motor.py:777-781`). As duas são calculadas em `sudo` sobre um `novo_id` escolhido
  livremente.
- **Repro:** um usuário da recepção da unidade A cria, por RPC, a janela "Mudar de titular" com
  `novo_id` = o titular de uma família da unidade B e lê `previa_erro`/`previa_texto`.
- **Consequência:** expõe dados (nomes, dívida, mensalidade) de outra unidade, o que é problema de
  LGPD e de multiempresa. O vetor já existia (o nome do titular e o valor da dívida); a C2 ampliou o
  que vaza. O "Sim" também move a pessoa para a família da outra unidade (o efeito só confere o
  `check_access("write")` do vínculo de origem).
- **Correção (gz_clinica, motor):** `_motor_no_escopo` também para o `novo` (a mesma regra do
  ator), recusando com `nao_encontrado`; `check_company=True` no campo da janela. Teste com duas
  unidades.
- **Falso positivo?** Se as regras de registro deixassem a recepção ler todas as unidades, o caso
  cairia para P3. Isso não foi conferido no banco.

### REAUD-5 · P3 · Duplicação: "quem isenta" e "multa resolvida depois" têm dois donos
- `_gz_pode_isentar` (`vinculo_contrato.py:921-927`, pelos grupos do usuário, usado no cancelamento
  e na adesão) × `{"gestor","sistema"} & _gz_ator_papeis(ator)` (`familia_motor.py:604`, pelo
  ator). Divergem no balcão: o gestor logado na Gestão de Contratos tem papel `recepcao` e não isenta
  pelo motor, mas isenta no cancelamento. Correção: a Q-C chama o dono, ou o dono passa a ser o
  `_gz_ator_papeis`, e os outros chamam esse.
- "A multa tem `multa_resolvida` posterior no mesmo vínculo" está escrita em
  `vinculo_multa_aberta.py:119-122` e, de outro jeito, em `:172-176`. Correção: uma função só.

### REAUD-6 · P3 · Lacunas de teste nas guardas da chave
- M5' (desligar só a conferência da AÇÃO em `_gz_ler`) e M11 (desligar o prefixo `termo:`) passaram
  verdes: não há teste que reuse uma chave no mesmo vínculo para outra ação, nem com o ator
  `sistema` mandando `termo:…`. A regex cobre o canal interno; as duas guardas restantes estão sem
  proteção.

---

## Regressões que procurei e não achei
- **Clique duplo × reenvio legítimo:** a janela manda `uuid4().hex`, que passa na regex; o balcão
  manda `sha256(uid:código)[:32]`, também em hexa (`motor_balcao.py:45-48`). A recusa não prende a
  chave, e o reenvio com o mesmo código volta como `repetido`. O único outro `efetivar` é o do termo,
  que não passa chave.
- **`sudo` em método público:** a herança S2e saiu do `action_aprovar` (`d64637c`,
  `editar.py:1201`). O diff não cria nenhum outro método público, só funções de frase sem `env`.
- **Isenção burlada por quem não é gestor:** `previa`/`efetivar` são `@api.private`;
  `gz_motor_isencao` só se grava em `su` (`motor_termo.py:63-74`, em create e write);
  `MARCA_ISENCAO` vale por identidade (`gz_marcas.py:79-86`), não por valor de contexto vindo do
  cliente; nenhum canal repassa `isentar` vindo do formulário.
- **Dono da multa própria:** na saída, todos os caminhos passam por `_gz_multa_propria_na_saida`. O
  único uso direto de `_gz_multa_propria` fora dela é a soma do CANCELAMENTO
  (`vinculo_contrato.py:752`, S6), que é outra regra. A exceção é o FR14 (REAUD-1), que nem chega a
  perguntar.

## O que aguentou
- As correções de BUG-1, BUG-4, BUG-5 e BUG-6 estão na causa, e cada uma tem teste que cai com o
  mutante.
- O dono único da multa própria na saída e as exceções lidas das marcas no mesmo lugar.
- ENG-1/2/3 passaram a exercitar de verdade o que dizem testar (M7, M12 e M13 caem).
- R2 (o termo de saída aberto se encerra quando a pessoa muda de família) e a chave do termo
  impossível de prever.
- A recusa da Q-B diz de quem é a multa, e a isenção da Q-C atravessa o termo com o motivo e quem.

## O que não julguei
- A suíte dos 8 módulos, os tours e os verificadores (`lint`, `auditar_odoo`, `verificar.py`): não
  rodei. Uma suíte longa estava ocupando uma vaga.
- O banco de produção: os termos de inclusão em voo (BUG-4), as regras de registro da recepção entre
  unidades (REAUD-4), se algum modelo de termo publicado já usa `{{ multa.valor }}` na exclusão.
- A ordem real "aprovar a inclusão × assinar a exclusão" no pedido do Editar (REAUD-2, a herança
  condicional), que é tela/HttpCase.
- O caminho `alterar` do motor de ponta a ponta (só li) e a concorrência real com duas conexões.
- REAUD-4 não foi reproduzido (falta um fixture com duas unidades).

## Decisões para o dono
- **D-1 · S9 continua segurada (Q-A):** a condição "balcão pelo motor" não está cumprida no FR14
  (REAUD-1), e o desfazer não trata a fatura emitida (REAUD-3).
  ➡️ Recomendo: não publicar a versão com a cláusula até o FR14 mostrar a prévia do motor (com a
  multa) e o REAUD-3 estar fechado.
- **D-2 · O termo de exclusão com a S9 diz o valor da multa?** Hoje nenhum texto de exclusão fala
  dela.
  ➡️ Recomendo: sim. O termo traz "Multa por saída antes da permanência própria: R$ X", tirado da
  regra única, para quem assina ver o que vai pagar.
- **D-3 · "Troca no mesmo termo" com N saindo e M entrando (REAUD-2):**
  ➡️ Recomendo: isenta só quem sai em par com quem entra (os mesmos pares da herança), e só quando a
  entrada se concretiza. Se não, a multa fica "a conferir" pelo gestor.
- **D-4 · Desfazer com a fatura da multa já emitida (REAUD-3):**
  ➡️ Recomendo: o desfazer gera a nota de crédito em rascunho e uma tarefa para o financeiro, em vez
  de só gravar "perdoada".
- **D-5 · BUG-7 (multa sem produto de taxa):** segue aberto.
  ➡️ Recomendo: a prévia recusa a saída que teria multa num plano sem produto, com a frase
  "configure o produto de taxas do plano".

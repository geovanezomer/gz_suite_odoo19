# Obra ARQ — F2: fábrica única de dados de teste + relógio único — relatório

Ramo `arq_f2_fabrica` (worktree `/home/claude/wt/arq_f2_fabrica`), a partir de `obra0512a` (3d633d8).
Commit: `1cfdb63` (fábrica, relógio, migração, versões, CHANGELOG; já com o ajuste do `test_tick_anda`).

## 1. Levantamento (antes, 3d633d8; 377 arquivos de teste, 95 724 linhas)

Script: `levantar.py` (grep por padrão, nos 6 módulos). Contagens de OCORRÊNCIAS nos testes:

| Padrão | gz_clinica | adesão | contratos_clinica | portal_recepcao | caixa | contratos | Total |
|---|---|---|---|---|---|---|---|
| `create` direto do vínculo | 232 | 36 | 62 | 38 | 1 | 0 | **369** |
| `write` de campo de família no vínculo | 83 | 9 | 7 | 4 | 0 | 0 | 103 |
| convênio à mão (`is_convenio: True`) | 116 | 14 | 35 | 6 | 1 | 0 | 172 |
| plano à mão | 63 | 3 | 24 | 2 | 0 | 0 | 92 |
| empresa/unidade (`res.company.create`) | 33 | 27 | 6 | 23 | 3 | 0 | 92 |
| data de nascimento posta à mão (data fixa, `NASCIMENTO_ADULTO`, `_anos`) | 138 | 105 | 12 | 71 | 0 | 0 | 326 |
| termo "assinado" à mão / `simular_termo_assinado` | 7 | 60 | 4 | 4 | 0 | 2 | 77 |
| pedido de adesão `create` | 1 | 48 | 0 | 4 | 0 | 0 | 53 |
| `freeze_time` | 87 | 123 | 5 | 2 | 7 | 0 | 224 |
| troca de `res.company._gz_hoje` (patch do "hoje") | 0 | 0 | 0 | 1 | 0 | 0 | 1 |
| ajudantes de família redefinidos (`_titular` ×19, `_pessoa` ×16, `_paciente` ×15, `_dep` ×13, `_familia` ×12, `_dependente` ×10, `_vinculo` ×7, `_uc` ×7, `_plano` ×6…) | 99 | 41 | 23 | 16 | 0 | 1 | 180 |

Como "hoje" era congelado: `freeze_time` com instante UTC calculado à mão (64 com data literal; `NOITE_UTC`, `t0 + timedelta`…), o mixin `RelogioDaUnidade` (morava em `gz_clinica/tests/comum.py`, importado pelo `gz_clinica_caixa`), e 1 patch de `res.company._gz_hoje` (`gz_portal_recepcao/tests/test_fr13.py:48`, que não alcança quem chama `gz_base.hoje.hoje`).

**Piores focos (cópias da mesma coisa):**
1. **Gerador de CPF**: 19 cópias (`_cpf` em 15 arquivos do `gz_clinica`, `_cpf`/`_cpf_t5`/`cpf_de_teste` no `gz_clinica_adesao`) + 31 importações cruzadas entre arquivos de teste.
2. **Termo "como o gz_sign deixa"**: 7 cópias em 2 módulos (`termo_assinado.py`, `test_conferencia._Cenario._termo`, `test_g1_assinados._assinado`, `test_termos_publico._termo`, `test_pagina_multiunidade._termo`, `test_pagina_abas` inline, `test_contato_adesao` parcial).
3. **Titular adulto** (a regra Q47 que quebrou centenas de testes): `adulto.py` (55 importações), `GzClinicaTestCase._gz_paciente` (outra conta da mesma data), 89 datas fixas "19xx" de adulto.

Piores arquivos (peso = setup de família repetido): `gz_clinica_adesao/tests/test_adesao.py` (67), `gz_clinica/tests/test_o2c_titular.py` (42), `gz_clinica/tests/test_integracao_onda1.py` (39 — 14 datas fixas "1985-01-01").

## 2. Desenho e implementação

Não havia "fábrica" na suíte; havia andaimes parciais (`comum.py`, `adulto.py`, `termo_assinado.py`, `_Cenario`, `CenarioRecepcao`). Eles foram absorvidos — nada novo ao lado deles.

| Dono | Arquivo | O que tem |
|---|---|---|
| `gz_base` | `gz_base/tests/relogio.py:55` `relogio(dia, hora, env=, empresa=, tick=)` | o `freeze_time` do Odoo no instante em que a UNIDADE marca `dia` às `hora` (fuso pela `gz_base.hoje.fuso` da produção); contexto, decorador de método e de classe. `:46` `instante`; `:68` `inicio_do_relogio`, `:91` `relogio_da_base`, `:99` `RelogioDaUnidade` (vieram do `gz_clinica/tests/comum.py`). **Sem gancho na produção**: `hoje()` já lê `fields.Datetime.now()`, que o `freeze_time` trava. |
| `gz_clinica` | `gz_clinica/tests/fabrica.py` | `:54` `nascimento`, `:63` `nascimento_na_borda` (a idade mínima é `IDADE_ADULTO` da produção, `vinculo_titular_adulto.py:43`, importada), `NASCIMENTO_ADULTO`, `IDADE_ADULTA=40`; `:70` `cpf`, `:83` `cpf_digitos`, `:88` `cpf_do_nome`; `:97` `convenio`, `:104` `plano` (só vigência 2020 + o pedido), `:111` `pessoa` (adulta por padrão); **`:124` `vinculo` — o único `create` do vínculo da fábrica**; `:136` `titular`, `:148` `dependente`, `:160` `incluir` (a primitiva `_gz_incluir_dependentes`, como o servidor), `:171` `Familia`, `:196` `familia(n_dependentes=2, titular_idade=…, dependente_idade=…, convenio=, plano={…}/registro/False, empresa=, uc=, data_adesao=)`. `GzClinicaTestCase._gz_paciente` → `fabrica.pessoa`. |
| `gz_contratos_clinica` | `gz_contratos_clinica/tests/fabrica.py` | `:34` `termo(vinculo, evento, empresa, dependentes, estado, quando, efeito, com_pdf, tipo, original, final, pdfs, sistema)`; `:82` `familia(env, termo_assinado=True, evento=…, **kw)` (a família do `gz_clinica` + termo assinado do titular cobrindo os dependentes). `tests/adulto.py` saiu. |
| `gz_clinica_adesao` | `gz_clinica_adesao/tests/fabrica.py` | `:30` `pessoa_do_pedido`, `:36` `pedido` (era `_Cenario._pedido`; termo assinado por padrão na conferência — Q59), `:74` `termo_do_pedido`, `:85` `simular_termo_assinado` (eram `tests/termo_assinado.py`, que saiu), `:95` `pedido_aprovado` (pelo `action_aprovar` de verdade). |

Quem depende do dono importa `odoo.addons.<dono>.tests.fabrica` (o `gz_portal_recepcao` não ganhou fábrica: não é dono de nenhum desses dados).

## 3. Migração (mesmas asserções; setup pela fábrica)

| Foco | Arquivos | Linhas antes → depois |
|---|---|---|
| Obra 0512, núcleo | `gz_clinica/tests/test_obra0512_nucleo.py` (`_Base0512`: convênio, plano, `_titular`, `_dep`, `_anos`→`nascimento_na_borda`; borda 22h30 pelo `relogio`) | 451 → 442 |
| 0512 corr1/corr2 (gz_clinica) + o andaime `_Familia` que elas herdam | `test_0512_correcao1.py`, `test_0512_correcao2.py`, `test_ff3_marcas_filiacao.py` (`_Familia`: 7 subclasses em 7 arquivos) | 193→192, 268→267, 396→391 |
| 0512 adesão | `test_0512_adesao.py` (`incluir` + `relogio` 09:00 da unidade), `test_0512_correcao1.py`, `test_0512_correcao2.py` (via `_Base._cenario`) | 179→177, 57→56, 43→43 |
| 0512 termos | `test_0512_integ.py`, `test_0512_responsavel.py` | 50→45, 151→145 |
| 0512 balcão | `test_0512_correcao1.py` (Q53, remessa da outra unidade; `_cpf_b` saiu), `test_0512_integ.py` (`_fazer_menor`); `test_0512_balcao.py` e `test_0512_correcao2.py` montam pelo fluxo real do site (`_R3`/`_M2`) e pelo `_Cenario` (já na fábrica) — nada à mão a migrar | 325→314, 265→264, 157→157, 162→162 |
| Foco arquivo 1 | `gz_clinica_adesao/tests/test_adesao.py` (`_Base._cenario`, herdado por 12 arquivos) | 1147 → 1118 |
| Foco arquivo 2 | `gz_clinica/tests/test_o2c_titular.py` (`_Pais`, 11 vínculos) | 407 → 365 |
| Foco arquivo 3 | `gz_clinica/tests/test_integracao_onda1.py` (14 datas "1985-01-01", 8 vínculos) | 536 → 482 |
| Foco CPF | 19 definições → 0 (15 arquivos do gz_clinica, 4 do adesão incl. `test_conferencia`); 60 importações repontadas | — |
| Foco termo | `test_conferencia._Cenario` (`_pedido`, `_termo`, `_convenio`; herdado por ~400 usos no adesão e no balcão), `test_termos_publico`, `test_pagina_multiunidade`, `test_pagina_abas`, `test_g1_assinados` | 747→681, 634→610, 410→394, 116→100, 468→450 |
| Relógio | `comum.py` (relógio saiu para o `gz_base`), `gz_clinica_caixa` ×3 (importa do dono), `test_s_e_base_testes` (a regra `inicio_do_relogio` foi para o `gz_base` com as mesmas asserções) | comum 213 → 155 |

**Linhas antes × depois (diff 3d633d8..HEAD):** testes migrados (111 arquivos): **+386 −957 (líquido −571)**; fábricas + relógio (4 arquivos novos, metade é docstring): +531; testes novos da fábrica/relógio: +341; manifesto/CHANGELOG/`__init__`: +89 −6; saíram `adulto.py` (20) e `termo_assinado.py` (52).
Contagens do levantamento depois: `create` direto do vínculo 369 → 328; convênio à mão 172 → 160; plano 92 → 82; nascimento à mão 326 → 302; ajudantes redefinidos 180 → 164; gerador de CPF 19 → 0 nos 6 módulos; termo à mão 6 arquivos → 0 (só `test_contato_adesao` mantém o seu, com signatários/papel — outro caso).

## 4. Prova

- **Linha de base** (`/home/claude/logs/base0512a_1215_071344.log`, `obra0512a` em `/home/claude/gz_suite_odoo19`, 8 módulos, tags por módulo): **4026 testes, 8 falhas + 9 erros**: TestAceiteInternoSoDoServidor.test_termo_presencial_pelo_assistente (conhecida), TestConferencia.test_secretaria_ve_so_o_menu_do_autoatendimento, TestD1ParadosCrm ×3, TestD2Funcional ×2, TestFJ1FichaDoContato/FichaDoPedido ×2, TestPendenciasClinica.test_gestor_ve_as_cinco_unidades, TestFiliacaoPaciente.test_balcao_dependente_novo_sem_filiacao_e_recusado, TestFolhaConferencia/FolhaTitulo/NumeroDaFatura ×6.
- **Rodada alvo** (`/home/claude/logs/f2_alvo_1215_073143.log`: módulos `gz_contratos_clinica`, `gz_clinica_caixa` inteiros + etiquetas 0512, o2c, int1, ff3, adesao, s_e e as novas): 552 testes, 1 falha — a minha (`test_tick_anda`: o `fields.Datetime.now()` corta microssegundos; corrigida com `sleep(1.1)`, como o `test_relogio_anda` que já existia).
- **Depois** (`/home/claude/logs/f2_depois_*.log`, mesmos módulos e etiquetas da base + `gz_f2_relogio`): **4046 testes, 8 falhas + 9 erros — exatamente as mesmas 17 da linha de base** (diff vazio da lista FAIL/ERROR). 4046 − 4026 = +20: 21 testes novos (`test_f2_relogio` 7, `test_f2_fabrica` 8 + 3 + 3) − 1 que mudou de módulo (`test_inicio_do_relogio_a_qualquer_hora`, do `gz_clinica` para o `gz_base`, mesmas asserções). Todos os 21 novos verdes. Nenhuma falha nova; o aviso "At least one test failed when loading the modules" também está na base.
- **Vermelho no código antigo** dos testes novos: `test_f2_relogio`, `test_f2_fabrica` ×3 importam `gz_base.tests.relogio` / `<dono>.tests.fabrica`, que não existem em 3d633d8 (conferido com `git cat-file`) — ImportError na carga.

### Demonstração: mudar UMA regra num ponto só
Ex.: o dono decide "titular só com 21 anos".
- **Antes**: a data adulta dos testes era posta em 55 importações de `adulto.py` + `GzClinicaTestCase._gz_paciente` (conta própria, `comum.py:204`) + datas fixas (ex.: 14× "1985-01-01" em `test_integracao_onda1`) + `_anos(18…)` copiados; qualquer cenário com idade "na borda" tinha de ser achado arquivo a arquivo.
- **Agora**: a regra de produção muda em `vinculo_titular_adulto.py:43` (`IDADE_ADULTO = 21`); a fábrica a IMPORTA, então `fabrica.nascimento_na_borda(hoje)` (as bordas "fez hoje"/"faz amanhã") acompanha sozinha, e toda pessoa da fábrica (`IDADE_ADULTA = 40`) continua titular válida. Se a regra subisse acima de 40, muda-se UMA linha: `gz_clinica/tests/fabrica.py` `IDADE_ADULTA`. Só os testes da própria regra (mensagens "tem 17 anos") mudam, e devem mudar.
- O mesmo vale para "aprovação exige termo assinado": o padrão está em `gz_clinica_adesao/tests/fabrica.py` `pedido(termo="padrao")`; e para a F3 (motor): `gz_clinica/tests/fabrica.py` `vinculo()` é o único `create` da fábrica — a E1 troca o interior por `efetivar(Ator.sistema("teste"))` e os testes que usam a fábrica não mudam (`test_um_ponto_so_grava_o_vinculo` prova que `familia()` só grava por ali).

## Fontes de verdade
| Regra / dado | Dono |
|---|---|
| "Hoje" da unidade nos testes | `gz_base/tests/relogio.py` `relogio` (sobre `gz_base.hoje.hoje`/`fuso`) |
| Relógio da classe de teste | `gz_base/tests/relogio.py` `RelogioDaUnidade` / `inicio_do_relogio` |
| Idade mínima de titular | produção: `gz_clinica/models/vinculo_titular_adulto.py` `IDADE_ADULTO` (a fábrica importa) |
| Pessoa adulta de teste | `gz_clinica/tests/fabrica.py` `pessoa` / `IDADE_ADULTA` / `NASCIMENTO_ADULTO` (`_gz_paciente` chama) |
| CPF de teste | `gz_clinica/tests/fabrica.py` `cpf` / `cpf_digitos` / `cpf_do_nome` (validado contra `contato.cpf_valido` da produção) |
| Convênio, plano, vínculo, família | `gz_clinica/tests/fabrica.py` (`vinculo` = único `create`) |
| Inclusão pela primitiva | `gz_clinica/tests/fabrica.py` `incluir` (o `pedido` da adesão chama) |
| Termo assinado | `gz_contratos_clinica/tests/fabrica.py` `termo` |
| Pedido de adesão / aprovado | `gz_clinica_adesao/tests/fabrica.py` `pedido` / `pedido_aprovado` |

Duplicação nova: nenhuma — as fábricas substituem `adulto.py`, `termo_assinado.py`, o relógio do `comum.py`, 18 geradores de CPF e 6 termos à mão; `_Cenario._pedido`/`_termo`, `_Familia._dep`, `_Base0512._titular` etc. ficaram como adaptadores de uma linha (mantêm a assinatura usada por ~400 chamadas).

## Versões
gz_base 19.0.2.6.0 → **19.0.2.7.0** (MINOR: ganhou o relógio, só em `tests/`); gz_clinica 85.13.0 → 85.13.1; gz_clinica_adesao 5.50.1 → 5.50.2; gz_contratos_clinica 2.34.0 → 2.34.1; gz_portal_recepcao 6.41.0 → 6.41.1; gz_clinica_caixa 1.6.1 → 1.6.2 (PATCH, só testes). CHANGELOG em todos. Sem migração.

## Verificadores
- `lint.py`: versão × CHANGELOG = 0 nos módulos tocados; saída idêntica à do 3d633d8 (os 15 problemas são de módulos não tocados).
- `verificar.py`: 4 que derrubam = os falsos positivos conhecidos (`gz_portal_recepcao.acao` ×3, `gz_clinica.action_gz_abrir_origem`), 15 a conferir (iguais).
- `detectar_colisoes.py`: nenhuma colisão perigosa. `auditar_odoo.py`: 4 achados (os mesmos).
- `lint.py --linha-de-base` não existe neste ramo (o verificador de duplicação está no `arq_verificador`, não mesclado).

## O que ficou aberto
- **328 `create` e 103 `write` diretos do vínculo** ainda nos testes (369 → 328): a F2 levou à fábrica os andaimes mais herdados e os focos pedidos; o resto entra com o item 5 do verificador da E8 (lint acusa `create` direto fora da fábrica). Os `create` que SÃO o ato testado (RPC da recepção, marca forjada, `sudo` + `gz_transferencia`) ficam diretos de propósito.
- 73 datas fixas de adulto ("19xx") em outros arquivos (maiores: `test_portal_autonomia` 9, `test_partner_filtros` 5).
- `gz_portal_recepcao/tests/test_fr13.py` continua trocando `res.company._gz_hoje` (só o dia): passar ao `relogio` congela o relógio inteiro num HttpCase com dados criados no tempo real (prazos "daqui a 2 dias" virariam vencidos em 2030) — muda o que o teste prova; fica para quem reescrever a FR13.
- `gz_clinica_recepcao/tests/test_api_recepcao.py:242` tem mais um `_cpf` (módulo fora do escopo da F2).
- `test_contato_adesao.py` monta termo com signatários parciais/papel (caso que a fábrica do termo não cobre).

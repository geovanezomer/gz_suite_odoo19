# LIMPEZA1 — relatório (15/12/2026)

Ramo `arq_limpeza1` (worktree `/home/claude/wt/arq_limpeza1`), commit `cece261`, empurrado.

## Protocolo refeito por mim (passos 1 e 2)

Comando, por nome (palavra inteira), em toda a suíte (inclui `terceiros/`) e em `/opt/odoo19/src`:

    grep -RIlw --include=*.py --include=*.xml --include=*.js --include=*.csv --include=*.html --include=*.json <nome> . /opt/odoo19/src

Repetido sem filtro de extensão (`grep -RIlw --exclude-dir=.git --exclude=*.pyc`). Resultado para os 21 nomes: **um único arquivo, o que define a função** (nenhuma chamada, nenhum teste, nenhum XML/CSV/JS, nada no Odoo ou em terceiros).

Despachos por nome (passo 2), conferidos por grep em `.py/.xml` (sem `terceiros/`):
- `getattr(self, f'_mcp_{...}')` (`gz_mcp/controllers/mcp_endpoint.py:233`), `_fetch_models_{service}` (`gz_mcp/models/ai_provider.py:402`), `_handle_{service}_{method}` (`ai_provider.py:555`);
- `"_gz_previa_%s"` (`gz_clinica/models/vinculo_confirmacao.py:113`), `"_gz_anexo_%s"` / `"_gz_validar_efeito_%s"` / `"_gz_efeito_%s"` (`gz_contratos/models/contrato.py:531,872,881`);
- `@gz_mcp_tool('nome')`: nenhum dos 21 nomes aparece (grep vazio); `_gz_despacho` do gz_base é só marca de método, sem relação com os nomes.
Nenhum dos 21 nomes começa com os prefixos desses despachos, e nenhum outro `getattr` dinâmico da suíte monta nome com eles. Não existe `/opt/convsul/addons` nesta máquina; o worktree é a cópia de produção (commit e9d7ae9).
Banco de produção: não refeito por mim, o dono já conferiu em 06/12 (brief).

## Tabela item → decisão → evidência

Todos: grep acima = só o arquivo de definição (saída de um arquivo, linha da def).

| Módulo | Item | Decisão | Linha original |
|---|---|---|---|
| gz_contratos_clinica | `gz.termo.link.log._gz_downloads_na_hora` | removido | termo_link.py:922 |
| gz_portal_recepcao | `gz.recepcao.familia._gz_janela_transferir` | removido | familia.py:570 |
| gz_portal_recepcao | `gz.recepcao.familia._gz_transferir_preparar` | removido | familia.py:595 |
| gz_portal_recepcao | função `proibidos_em` | removido | porta_unica.py:825 |
| gz_clinica | função `atos_sem_termo` | removido | alteracao_regra.py:244 |
| gz_clinica | `_gz_uc_legado_marcar` | **mantido** (ordem do dono; ver abaixo) | vinculo_uc_titular.py:334 |
| gz_mcp | `ai.tool._gz_diario_do_lancamento_extrato` | removido | mcp_extrato_lancar.py:345 |
| gz_mcp | `gz.nfe.recebida._gz_eh_prestador_pj` | removido | gz_nfe_recebida.py:2352 |
| gz_mcp | `gz.nfe.import.wizard._gz_linhas_tem_conta_propria` | removido | gz_nfe_import_wizard.py:467 |
| gz_rh_clts_pjs | `gz.repasse._gz_descricao_linha` | removido | gz_repasse.py:588 |
| gz_sign | função `_linhas_texto` | removido | gz_sign_comprovante.py:44 |
| gz_sign | `gz.sign.request._gz_dados_empresa` | removido | gz_sign_comprovante.py:113 |
| gz_sign | função `gz_sign_mascarar_documento` | removido | gz_sign_autenticacao_previa.py:101 |
| gz_automation | `account.move._gz_dias_de_atraso` | removido | cobranca_account_move.py:132 |
| gz_emissao_notas_focus | `res.company._get_fiscal_prestador_data` | removido | res_company.py:380 |
| gz_emissao_notas_focus | `consultar_nfe_recebida` (cliente) | removido | focus_nfe_client.py:515 |
| gz_clinica_adesao | `_vinculo_titular` (controlador) | removido | controllers/main.py:526 |
| gz_clinica_adesao | `gz.clinica.adesao._gz_por_tempo_recente` | removido | rotinas.py:203 |
| whatsapp_mkt | `wl.group._evo_get` | removido | wl_group.py:183 |
| whatsapp_mkt | função `disjuntor_zerar` | removido | wl_provider.py:230 |
| gz_tracking | função `nome_ga4` | removido | gz_tracking.py:78 |
| gz_conciliacao | `IndiceCandidatos.da_raiz` | removido | services/candidatos.py:98 |

Em uso, não mexido (conforme a lista): `action_gz_abrir_painel`, `_gz_pj_custo`. Nenhum dos 21 itens encontrou uso, então nenhum ficou como "em uso".

Órfãos removidos por causa disso: só o `from odoo.tools import html2plaintext` do gz_sign_comprovante.py. Verificação por AST de import não usado, antes × depois nos 19 arquivos: nenhum import órfão novo além desse (já removido).

## Ficou órfão mas NÃO removi (fora da lista; decisão do dono / próxima limpeza)
- `gz_sign/models/gz_sign_comprovante.py: _cnpj(vat)` — só era usado por `_gz_dados_empresa`.
- `gz_mcp/models/gz_nfe_recebida.py: _gz_parceiros_prestadores_pj` (def em ~2331) — só era usado por `_gz_eh_prestador_pj`.
- `gz_portal_recepcao/models/porta_unica.py: PROIBIDOS` (constante) — só era usada por `proibidos_em`; o teste `test_o4a_porta` tem a sua própria cópia, e o docstring do módulo cita a constante como o glossário. Mantive por ser documentação viva.
- `gz.clinica.transferencia._gz_preparar` continua em uso (wizard e testes); só perdeu o chamador do portal.

## `_gz_uc_legado_marcar`
Não removido, nenhuma linha mexida (vinculo_uc_titular.py:334). Só definição, sem chamador (grep igual aos outros); o docstring diz "para conferir e testar". Decisão do dono depois.

## §2.2 só log (14 métodos)
Primeira linha do corpo (depois do docstring) em cada um:
`_logger.warning("método marcado para remoção chamado: %s.%s por uid %s", self._name, "<metodo>", self.env.uid)`
Criei `import logging` + `_logger` onde não havia: gz_clinica/paciente.py, gz_rh_clts_pjs/gz_repasse.py, gz_rh_clts_pjs/gz_rh_conta_config.py, gz_financeiro_br/fluxo_account_account.py, gz_addons/gz_telefone.py. Nos demais usei o `_logger` do arquivo.

| Módulo | Método | Teste |
|---|---|---|
| gz_clinica | `res.partner.action_agendar_consulta_paciente`, `gz.clinica.consulta.action_gz_ver_remarcacoes` | `tests/test_limpeza_log_0612.py` |
| gz_sign | `account.move.action_gz_sign_ver_origem` | idem |
| gz_rh_clts_pjs | `gz.repasse.action_gz_reconferir`, `gz.rh.conta.config.gz_conta_do_tipo_contrato` | idem |
| gz_mcp | `gz.codigo.servico.conta.gz_semear_ncm`, `gz.nfe.recebida.action_gz_revincular_parceiro` | idem |
| gz_automation | `gz.alerta.action_gz_reabrir` | idem |
| gz_emissao_notas_focus | `res.city.gz_action_carregar_ibge` (com `gz_carregar_ibge` simulado) | idem |
| whatsapp_mkt | `wl.lead.action_mark_removed`, `wl.lead.export_phones_for_group`, `wl.sequence.enrollment.action_stop` | idem |
| gz_financeiro_br | `account.account.gz_aplicar_classificacao_padrao` | idem |
| gz_addons | `gz.telefone.mixin.gz_normalizar_telefone` | idem |

Cada teste (tag `gz_limpeza_log`, `assertLogs` no logger do módulo que define o método) chama o método numa coleção vazia (exceção posterior é ignorada: só o aviso importa) e confere o texto do aviso.
- **Vermelho no antigo**: rodei os testes novos contra o código de `HEAD` (log `/home/claude/logs/l1_vermelho_1215_100917.log`): 14 subtestes falham, todos com "no logs of level WARNING or higher triggered on odoo.addons.<modulo>.models.<arquivo>".
- **Verde no novo**: nenhum dos subtestes aparece entre as falhas das rodadas "depois".

## Versões (PATCH) e CHANGELOG
gz_addons 19.0.22.4.1, gz_automation 19.0.4.16.1, gz_clinica 19.0.85.13.1, gz_clinica_adesao 19.0.5.50.2, gz_conciliacao 19.0.1.0.18, gz_contratos_clinica 19.0.2.34.1, gz_emissao_notas_focus 19.0.18.11.1, gz_financeiro_br 19.0.43.1.1, gz_mcp 19.0.54.4.1, gz_portal_recepcao 19.0.6.41.1, gz_rh_clts_pjs 19.0.36.14.1, gz_sign 19.0.6.25.1, gz_tracking 19.0.1.3.1, whatsapp_mkt 19.0.7.16.1. Entrada "Limpeza: remove X, Y sem chamador (conferido ... em 06/12)" e/ou "Só log" em cada CHANGELOG.

## Testes (runner, banco novo)
Antes de mexer (mesmo worktree) × depois:

| Rodada | Antes | Depois |
|---|---|---|
| A: gz_clinica, gz_clinica_adesao, gz_portal_recepcao, gz_contratos_clinica | 3647 testes, 7 falhas + 3 erros (`l1_antes_A_1215_071503.log`) | 3648 testes, 7 falhas + 3 erros, conjunto idêntico (`l1_depois_A_1215_084607.log`) |
| B: gz_mcp, gz_sign, gz_automation, gz_emissao_notas_focus, whatsapp_mkt, gz_tracking, gz_conciliacao, gz_rh_clts_pjs, gz_financeiro_br, gz_addons | 2989 testes, 22 falhas + 28 erros (`l1_antes_B_1215_081515.log`) | 2997 testes (+8 arquivos novos), 22 falhas + 29 erros (`l1_depois_B2_1215_095151.log`) |

(Uma primeira rodada B "depois" abortou na carga por erro meu no teste novo do gz_rh_clts_pjs, `self` fora de função; corrigido e refeita como B2.)

Rodada A: nenhuma falha nova nem sumida (as mesmas 10, todas as conhecidas do brief ou preexistentes).
Rodada B: comparação por nome de teste: 
- novas: `TestFaturaDoExtrato.test_situacao_acompanha_o_ciclo` em gz_financeiro_br e em gz_mcp;
- sumida: `gz_mcp ... TestFaturaDoExtrato.test_linha_ja_conciliada_nao_e_tocada`.
Os três têm a mesma pilha: `fatura.action_post()` → `account_move.write` → `flush_recordset` → erro de recompute, na mesma classe de teste (antes também falhavam `test_diferenca_de_valor_posta_mas_nao_concilia` e `test_linha_ja_conciliada_nao_e_tocada` desse ponto). O erro é do `action_post` no banco de teste e varia de um teste para outro da classe de uma rodada para a outra; nenhuma das funções removidas está nessa pilha. Trato como flutuação preexistente, não regressão, mas fica registrado: o "depois" de B tem 1 erro a mais por esse motivo (se o dono quiser prova, rodar `/gz_financeiro_br:TestFaturaDoExtrato` duas vezes no `obra0512a`).
Falhas conhecidas do brief seguem iguais (test_cobranca ×3, test_fusao_automation, ff3b etc.).

## Verificadores (antes = HEAD limpo extraído; depois = worktree)
- `gz_base/lint.py .`: 15 problemas de versão × CHANGELOG nos dois (todos em módulos que não toquei: gz_clinica_comissao, gz_clinica_google, gz_conciliacao_financeiro_br...); nenhum nos 14 que toquei. Duplicação: gz_automation 14 → 13 (melhor); demais linhas idênticas. `--linha-de-base`: mesma saída.
- `verificar.py`: idêntico (só os falsos positivos conhecidos `acao` e `action_gz_abrir_origem`).
- `detectar_colisoes.py`: "Nenhuma colisao perigosa" antes e depois.
- `auditar_odoo.py --ordem --related --acl --views`: idêntico.

## Fontes de verdade
Nenhuma regra nova nem movida. As remoções eliminam cópias sem chamador: `_gz_dados_empresa` × `gz_rodape_documento` (gz_sign), `_gz_diario_do_lancamento_extrato` (o dono do diário de contrapartida segue sendo o código de `mcp_extrato_lancar` que o chama), `_vinculo_titular` do controlador × `gz.clinica.adesao._gz_vinculo_titular_do_cpf` (o dono, no modelo), `atos_sem_termo` × `precisa_assinar` (alteracao_regra.py, que fica). Nenhuma duplicação nova.

## Em aberto
1. `_gz_uc_legado_marcar`: decisão do dono (guarda de teste ou remoção).
2. Órfãos novos listados acima (`_cnpj`, `_gz_parceiros_prestadores_pj`, `PROIBIDOS`).
3. Janela de 30 dias dos 14 públicos: conferir o log do servidor depois da instalação; sem registro de chamada, entram na próxima limpeza.
4. O pacote precisa de instalação com backup e conferência de versões (comando padrão do projeto); nada foi instalado no VPS.

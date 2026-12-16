# CONC12 rodada 2 — reauditoria (N1 a N4)

Ramo `arq_conc12`, de `c023d75`. Versões: `gz_conciliacao` 19.0.1.2.0 -> **19.0.1.2.1**, `gz_conciliacao_mcp` 19.0.1.0.4 -> **19.0.1.0.5** (só teste). CHANGELOG nos dois.

## Achados

| Achado | Situação | Onde | Teste |
|---|---|---|---|
| N1 P2 Refazer de Completar vira autor | **FECHADO** | `services/versoes.py` `_gravar_versao(completar=)` grava `completar: True` no `rateio_json`; `refazer` passa `completar=e_completar(original)` | `test_conc12.TestConc12Rodada2.test_n1_refazer_completar_nao_torna_o_operador_autor`. c023d75: `False is not true: the redone version is still a Complete` |
| N2 P3 Desfazer Completar em legado vai pelo ciclo | **FECHADO** | `versoes.voltar_versao` passa `completar=e_completar(correcao)`; `_gravar_versao` força `no_lugar` e não recalcula o parceiro do banco | `test_n2_desfazer_completar_legado_grava_no_lugar`. c023d75: `'ciclo' != 'no_lugar'` |
| N3 P4 Dispensar fecha na recusa | **FECHADO** | `static/src/conciliar/painel_feita.js` `confirmarDispensa`: fecha só se `res.feitas.length` | hoot `CONC12 N3: a refused dismissal keeps the form open...` (e o teste de sucesso agora confere que fecha). c023d75: 49 passaram, 1 falhou (esse) |
| N4 P4 BUG-12 sem teste | **FECHADO** | guarda em `versoes.py` (`_gravar_versao`, aprendizado só se muda conta/produto/parceiro) | `test_bug12_aprendizado_so_quando_muda_conta_produto_ou_parceiro` |
| N4 P4 adaptador MCP sem teste | **FECHADO** | `gz_conciliacao_mcp/models/ai_tool_conciliacao.py` (`total=True`) | `test_contrato_mcp.TestDesconciliarLinhaCorrigidaMcp` (ferramenta de ponta a ponta: plano, token, aplicar; linha volta a Pendentes, fatura `not_paid`) |

Os dois testes do N4 são guardas: em c023d75 o código já está certo e eles passam. Provei o vermelho por mutação num worktree de c023d75 (`/home/claude/wt/arq_c12r2_vermelho`): `total=False` no adaptador e aprendizado sempre ligado. Resultado: **4 de 4 vermelhos** (N1, N2, BUG-12, MCP), log `/home/claude/logs/c12r2_vermelho_1215_125010.log`; hoot vermelho (N3) `c12r2_hoot_vermelho_1215_125319.log`.

Achado extra meu: `gz_addons` `test_padrao_migracao_pendente_casa_com_a_versao` exige a pasta da maior migração igual ao manifesto no mesmo MINOR. Renomeei `migrations/19.0.1.2.0` para `19.0.1.2.1` (idempotente: só preenche decisão sem `linha_data`). Como a 1.2.0 nunca foi instalada em produção, não perde nada.

## Testes (verde)
- `c12r2_final2_1215_130930.log` (pt_BR; gz_addons, gz_conciliacao, fechamento, mcp): 773 testes, 26 falhas + 1 erro. Nenhuma é nova. São os tours com pt_BR (9), 2 do módulo (`test_categorias_habituais_e_par`, `test_relatorio_do_mes`), os do MCP que já falhavam (7 + 1 erro) e os `gz_addons.test_padroes` (8) sobre código que não toquei (crons e views do `gz_conciliacao` e de outros módulos). Os 4 testes novos passam.
- Tela `SEM_PT=1` (`c12r2_tela_1215_132550.log`): 13 testes, 1 falha, só o tour 7. Hoot 50/50 (antes 49 + 1 novo).

## Verificadores
- `lint.py --linha-de-base`: 0 grupos novos no `gz_conciliacao` (restam 5, de `gz_clinica`/`gz_portal_recepcao`, fora deste ramo). `lint.py`: versão x CHANGELOG ok nos 2 módulos.
- `detectar_colisoes.py`: nenhuma colisão perigosa. `auditar_odoo.py --ordem --related --acl --views`: mesmos 4 achados de antes (nenhum em arquivo tocado). `verificar.py`: nada novo.

## Fontes de verdade
| Regra | Dono |
|---|---|
| Refazer/desfazer de Completar: marca, caminho no lugar, banco intocado | `versoes._gravar_versao(completar=)`, com `e_completar` como único detector |
| Aprendizado só quando muda conta/produto/parceiro | `versoes._gravar_versao` (inalterado, agora com teste) |
| Fechar o formulário de dispensa | `painel_feita.confirmarDispensa` olhando `feitas` do dono (`dispensar_completar`) |

## Aberto
ENG-11 (`gz_base` sem `depends`) e ENG-15 (busca da fila Completar) seguem como na rodada 1. As falhas de `gz_addons.test_padroes` e do MCP são anteriores a esta rodada.

# Obra ARQ · frente VERIF — verificador de duplicação (recriado)

Ramo `arq_verificador` (worktree `/home/claude/wt/arq_verificador`, base `obra0512a`), commit `64810a8`, empurrado.
`gz_base` 19.0.2.6.0 → **19.0.2.7.0** (MINOR; sem migração, sem tela, só biblioteca padrão). O ramo antigo
(`4a1d447`) não existe mais no repositório: reescrevi a partir da especificação (`ref/02_verificador_relatorio.md`).

## Item → arquivo:linha → teste
| Item | Onde | Teste (tag `gz_arq_dup`) |
|---|---|---|
| Funções idênticas/parecidas (AST normalizado: sem docstring, decoradores, nome da função, argumentos e locais → `v0…`; ≥ 8 linhas; ≥ 0,85 por palavras; só arquivos diferentes; fora `super()` e mesmo método no mesmo `_name`/`_inherit`) | `gz_base/lint.py` `funcoes_duplicadas`, `_normalizada`, `_candidatas` | `test_funcoes_copiadas_com_outros_nomes`, `test_mesmo_metodo_no_mesmo_modelo_nao_e_duplicacao` |
| Constantes (mesmo nome, valor igual; valor longo divergente ≥ 0,6 = "VALORES DIFERENTES"; valor curto diferente = ajuste local) e coleções/seleções (seleção vale pelas chaves; domínios fora) | `lint.py` `constantes_duplicadas`, `_colecoes_do_arquivo` | `test_constantes_e_selecoes_copiadas` |
| Textos de tela ≥ 25 caracteres (`_()`, `_lt()`, `self.env._()`, XML: `string/help/placeholder/confirm/title/aria-label`, texto de arch/QWeb, `<field name=name/subject/body_html…>`) | `lint.py` `textos_duplicados` | `test_textos_de_tela_repetidos` |
| Linha de base: `--linha-de-base [arq]` (sai 1 só com grupo NOVO ou grupo velho que ganhou cópia), `--gravar-linha-de-base`, `--duplicacao` (lista tudo, diz "atravessa módulos") | `lint.py` `_main`, `duplicacoes_novas`, `gravar/ler_linha_de_base`; base em `gz_base/duplicacao_base.txt` | `test_linha_de_base_so_acusa_o_novo` |
| Catraca no Odoo (suíte real × base) | `tests/test_arq_duplicacao.py` | `test_suite_sem_duplicacao_nova` |

Escopo: `modulos_da_suite` (só raiz; `terceiros/` fora), sem `tests/`, `migrations/`, `static/`, `__manifest__.py`.
Execução: ~26 s na suíte inteira (meta < 60 s). A execução padrão do `lint.py` não mudou.
Os testes novos não existiam em 19.0.2.6.0 (`lint.duplicacoes` e a base inexistentes), logo falhariam no código antigo.

## Prova que morde (cópia da suíte em `/tmp/claude-0/prova2`, fora do repositório)
```
== 1 limpo
duplicação nova: 0 grupo(s)          rc=0
== 2 plantado  (cópia de gz_mcp/models/ofx_parser.py:_normalizar_numero com outro nome de função/variáveis e sem docstring, em gz_portal_recepcao/models/_plantado.py)
DUPLICAÇÃO NOVA (fora da linha de base): 1 grupo(s)
  [1] funcao _normalizar_numero — idênticas  (atravessa módulos: gz_conciliacao, gz_mcp, gz_portal_recepcao)
        gz_conciliacao/importacao/ofx.py:66 _normalizar_numero (18 linhas)
        gz_mcp/models/ofx_parser.py:35 _normalizar_numero (19 linhas)
        gz_portal_recepcao/models/_plantado.py:11 copia_do_numero (13 linhas)
duplicação nova: 1 grupo(s)          rc=1
== 3 removido
duplicação nova: 0 grupo(s)          rc=0
```
Numa rodada anterior (por engano na pasta do worktree, já limpa) também acusaram: constante `DIAS_DESISTENCIA = 7`
(3ª cópia, aponta `gz_portal_recepcao/models/_plantado.py:1`) e texto `_()` repetido. `git status` do worktree limpo.
Mais uma cópia de dívida velha reprova (grupo cresceu).

## Número de grupos: 438 hoje × ~424 antes
Hoje: **438 grupos** = 32 funções, 56 constantes, 48 coleções, 302 textos. Antes: 424 = 25 / 54 / 35 / 310.
Não reproduzo o 424 exato por dois motivos: (1) o código antigo se perdeu e as heurísticas fina (corte de similaridade,
quais coleções contam, XML) foram refeitas da spec, então o corte difere por construção; (2) a pasta de produção tem
módulos a mais que o repositório antigo (gz_portal, gz_sign etc.), que entram na contagem. As diferenças maiores:
coleções 35→48 (conto toda lista/dicionário literal atribuído, não só as da lista antiga) e funções 25→32.
O que importa é a catraca: a base de hoje é a dívida aceita, e só o NOVO reprova.

## Verificadores
- `lint.py .` versão × CHANGELOG: gz_base sem problema (os 15 problemas de outros módulos já existiam, não são meus).
- `verificar.py`: 4 que derrubam + 15 a conferir (os falsos positivos conhecidos); `detectar_colisoes.py`: nenhuma colisão perigosa; `auditar_odoo.py --ordem --related --acl --views`: 4 achados (= base).

## Testes (runner, `gz_base`, log `/home/claude/logs/verif_gzbase_1215_072241.log`)
66 testes, **4 falhas, nenhuma nova**; os 6 do `gz_arq_dup` passam.
- `test_b3_catracas`: `test_datas_utc`, `test_excepts_sem_savepoint`, `test_versao_do_manifesto_igual_ao_changelog` (as catracas de módulos que o repositório antigo não tinha — conhecidas no brief).
- `test_gz_pendencias.test_o_ponto_conta_como_isolado_no_catalogo` (`0 != 1`): não está na lista do brief, mas **falha igual em `obra0512a` sem a minha mudança** (`/home/claude/logs/verif_base_ponto_1215_081623.log`, 1 teste, 1 falha): com só o `gz_base` instalado não existe implementador do ponto `_gz_pendencias`. Pré-existente, fora do meu escopo.
- Sem Odoo (stub), os 6 passam em ~28 s.

## Fontes de verdade
- Régua de duplicação: `gz_base/lint.py` (`duplicacoes`, `duplicacoes_novas`); dívida aceita: `gz_base/duplicacao_base.txt`. Nenhuma regra de negócio tocada.

## Em aberto
- Sugestão: acrescentar `python3 -I gz_base/lint.py . --linha-de-base` ao brief como verificador "sem piora". Cada frente que pagar dívida deve regravar a base no mesmo commit (`--gravar-linha-de-base`); mover/renomear arquivo com dívida acusa de propósito. Se duas frentes regravarem a base, haverá conflito de merge: regravar de novo após o merge.
- Regra numérica dentro de função (`idade >= 18`) e blocos QWeb estruturais ficam fora (como no desenho antigo).

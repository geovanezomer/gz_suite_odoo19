# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.2.8.0 — 2026-12-15 (obra ARQ, F2: o relógio único dos testes)

MINOR (só testes; nada muda em produção, sem migração).

- `tests/relogio.py` (módulo auxiliar, fora do `tests/__init__`): o jeito ÚNICO de fixar o "hoje" da
  unidade nos testes. `relogio(dia, hora, env=, empresa=, tick=)` é o `freeze_time` do Odoo no
  instante em que a unidade (o fuso dela, `gz_base.hoje.fuso`) marca `dia` às `hora` — gerenciador de
  contexto, decorador de método e de classe. O relógio da classe (`RelogioDaUnidade`,
  `inicio_do_relogio`, `relogio_da_base`, `HORA_DA_VIRADA`; F5.1 da obra 2811) veio do
  `gz_clinica/tests/comum.py` para cá: o relógio não é regra da clínica (o `gz_clinica_caixa` o
  importava pelo `gz_clinica`). Sem gancho no código de produção: `hoje()` lê `fields.Datetime.now()`,
  que o `freeze_time` trava.
- Testes: `test_f2_relogio.py` (etiqueta `gz_f2_relogio`): a borda das 23h30 da unidade, o fuso de cada
  unidade, o uso como decorador e o `tick`; o teste da regra `inicio_do_relogio` veio do `gz_clinica`
  com as mesmas asserções.

## 19.0.2.7.0 — 2026-12-15 (obra ARQ, item 7: verificador de duplicação)

MINOR. Acréscimo no `lint.py`; sem migração, sem tela, sem dependência nova (só `ast`/`difflib`).
- `lint.py --duplicacao`: lista os grupos de duplicação da suíte (só módulos da raiz, sem `tests/`):
  funções idênticas ou parecidas (≥ 0,85, corpo ≥ 8 linhas, normalizadas pelo AST: sem docstring,
  nome nem variáveis locais; fora `super()` e o mesmo método no mesmo modelo), constantes de mesmo
  nome com valor igual ou "VALORES DIFERENTES", coleções/seleções repetidas e textos de tela
  (`_()`, `self.env._()` e XML) ≥ 25 caracteres. Diz quando o grupo atravessa módulos.
- `lint.py --linha-de-base [arquivo]`: compara com `gz_base/duplicacao_base.txt` e SAI 1 só com
  duplicação NOVA (grupo novo, ou grupo velho que ganhou mais uma cópia); `--gravar-linha-de-base`
  regrava a base quando a dívida baixa.
- Teste `gz_arq_dup` (`tests/test_arq_duplicacao.py`), com a catraca `test_suite_sem_duplicacao_nova`.

## 19.0.2.6.0 — 2026-11-12 (pacote 0811r: B2 "O que falta configurar" + B3 engenharia)

**B2** — MINOR. Sem migração (modelo transitório novo; campos calculados não armazenados).
- `models/gz_pendencias.py`: ponto `res.company._gz_pendencias()` — o que falta configurar em
  cada unidade, com gravidade (impede/atrapalha), caminho e atalho. Cada módulo dono soma o seu
  pedaço com `_gz_pendencias_somar` (isola a falha e, se uma verificação quebra, a lista diz o
  que não deu para conferir). `_gz_pendencias_lista()` ordena pela sequência das verificações.
- Tela "O que falta configurar" (`gz.configuracao.pendencia`, transitória): Configurações ›
  Usuários e empresas; para as cinco unidades (agrupada por unidade, painel à esquerda para
  escolher uma) e "impede" antes de "atrapalha"; botão "Abrir" leva à tela onde se configura (a
  empresa abre no cadastro da unidade da linha). Faixa no topo do cadastro da empresa (só
  administrador) com o total, o que impede e "Ver o que falta".
- ACL: o modelo novo só para `base.group_system` (o gz_clinica dá ao gestor).
- `gz.extensao.registro`: `_gz_pendencias_somar` conta como isolante (`ISOLANTES`), como o
  `_gz_contribuir` que ele usa — o ponto novo não entra na lista "sem isolamento".
- Manifesto: a regra "nada de tela" passa a "a única tela é a lista de implantação".

**B3** — MINOR. Sem migração, sem modelo novo, sem tela.
- **ARQ-1 — `gz_base/hoje.py`: o "hoje" da unidade num lugar só.** `hoje(env, empresa)`,
  `agora(...)`, `fuso(...)` no fuso do parceiro da empresa (sem ele ou inválido: America/Sao_Paulo),
  nunca o UTC do servidor nem o fuso do usuário. `pytz`, como o resto do Odoo 19. O
  `res.company._gz_hoje/_gz_fuso` do gz_clinica passa a delegar a ele. Testes `test_b3_hoje.py`.
- **ARQ-2/ARQ-3 — `gz_base/lint.py` e as catracas.** Verificadores puros (sem Odoo; também
  `python3 -I gz_base/lint.py <suíte>`): `datas_utc`, `excepts_sem_savepoint`,
  `acoplamentos_escondidos`, `versao_x_changelog`, `modulos_da_suite` (trazidos do 20 e adaptados;
  o acoplamento é novo). `tests/test_b3_catracas.py` congela a contagem de hoje por módulo
  (`tests/catraca_b3.py`: 235 datas UTC, 111 `except` largos sem savepoint, 63 acoplamentos
  escondidos) — só deixa cair; módulo novo nasce em zero — e exige versão do manifesto = topo do
  CHANGELOG em todo módulo da suíte (zerado neste pacote).
- **ARQ-5 — `gz_base/bibliotecas.py`: a lista única de bibliotecas** (`DA_SUITE`, igual a
  `_deploy/requirements-gz.txt`). Ao subir o servidor (`gz.extensivel._register_hook`), um WARNING
  "GZ: A biblioteca Python ..." por biblioteca que falta a um módulo INSTALADO, com o comando. Os
  manifestos não mudam. Testes `test_b3_bibliotecas.py`.
- **ARQ-7 — `@gz_despacho`** (`models/gz_extensao.py`): marca o ponto de extensão em que o erro tem
  de subir; o catálogo (`gz.extensao.registro`) conta como tratado e mostra o tipo
  (`tipo: despacho|contribuicao`). Testes `test_b3_despacho.py`.
  A guarda `test_todo_ponto_esta_isolado` (vermelha desde antes do 0811p: 108 pontos sem
  isolamento) virou catraca: os 108 ficam em `tests/catraca_b3.PONTOS_SEM_ISOLAMENTO`; ponto NOVO
  sem `_gz_contribuir` nem `@gz_despacho` reprova. O aviso de biblioteca sai uma vez só (o gancho
  roda só no próprio `gz.extensivel`, não nos modelos que herdam o mixin).
- **UX-7 — tokens do visual teal numa fonte só**: `static/src/css/tokens_convsul.css` (claro, só
  variáveis — entra no backend do caixa e no layout da emissão rápida) e `tokens_convsul_escuro.css`
  (o escuro da Gestão). A Gestão de Contratos segue com o bloco no `area.css`, espelho conferido
  pelo teste (`test_b3_tokens.py`): o portão estático da Gestão lê os tokens de lá.

## 19.0.2.5.0 — 2026-11-11 (pacote 0811n, grupo C: Q9/ENG-05)

MINOR. Sem migração.
- `gz_base/dias_uteis.py`: dias úteis com os feriados nacionais brasileiros — a função única da
  suíte (decisão do dono Q9). Cálculo próprio (Páscoa por Meeus/Jones/Butcher), sem dependência
  Python. Calendário civil (padrão: feriados de lei, incluindo Consciência Negra — Lei 14.759/2023
  — e a Sexta-feira Santa) e bancário (`bancario=True`: + Carnaval, Cinzas, Corpus Christi, 31/12).
  `dia_util`, `motivo_nao_util`, `proximo_dia_util`, `somar_dias_uteis`, `dias_uteis_entre`,
  `feriados`. Usada pelo gz_clinica (prazo do falecimento), gz_clinica_adesao (resposta do gestor,
  resumo diário) e pelo gz_addons (`gz_dias_uteis`, que gz_mcp e gz_automation importam).

## 19.0.2.1.2 — estado em 29/08/2026

Primeira entrada. O `VERSIONAMENTO.md` §4 exige `CHANGELOG.md` por
módulo desde a Fase 0, e nenhum dos 24 módulos tinha o arquivo — a
auditoria de 29/08/2026 registrou isso como pendência.

O histórico anterior a esta data não é reconstituído: a versão instalada
no banco governa a execução de migrações, e inventar entradas passadas
daria a impressão de um registro que não existiu. A política vale **a
partir daqui**.

Sem alterações nesta data.

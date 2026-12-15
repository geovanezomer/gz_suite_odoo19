# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.1.3.0 — 2026-11-12 (pacote 0811r, grupo B1: Definições com o rápido à mostra e o avançado recolhido)

MINOR. Só VISTA: o campo escondido continua existindo e valendo (nó com `groups="base.group_no_one"` no lugar de sempre, nada movido — as âncoras das pontes ficam onde estão); nenhuma permissão muda, nada renomeado, sem migração. Fora do modo desenvolvedor, "Mostrar o avançado" reabre a mesma página com `?debug=1` (decisão Q10 de 12/11).
- Definições: ícone de prédio em "Quando liberar o repasse".
- UX-4: "Repasse liberado quando" (opcional) em "As cinco unidades lado a lado".

## 19.0.1.2.0 — 2026-10-22 (FW1: modo restrito do WhatsApp)

MINOR. FW1 — a rotina "Clínica: liberar repasse recebido" não tem mais `active` no XML: o `-u` não a
religa se ela foi desligada à mão. Sem mudança de comportamento na instalação nova.

## 19.0.1.1.0 — 2026-10-20 (pacote 2010a: a marca do `create` é a sentinela do servidor)

MINOR. Sem migração (nada gravado muda). Achado H2-M2 da auditoria de segurança 2010a
(`auditoria_adesao_1610a.md`).

- **`gz_repasse_item_criando` vale só com a sentinela do `gz_clinica`
  (`models/consulta_procedimento.py`, `gz_clinica/models/gz_marcas.py`).** A chave com que o
  `create` da linha de procedimento evita refazer o repasse a cada campo gravado era lida com
  `True`: o médico, mandando-a no contexto da RPC, mudava a quantidade da consulta finalizada sem o
  repasse acompanhar — 1 → 3 pelo caminho normal (R$ 150) e 3 → 1 com a chave deixava o
  procedimento em 1 e o repasse em R$ 150, que entrava no "Trazer produção". Agora o `create`
  marca com `MARCA` e o `write` confere com `gz_marca`: nada que o cliente mande vale. O fluxo
  normal (criar a linha, alterar a quantidade) não muda.
- Testes: `tests/test_fh3_repasse_sentinela.py` (`gz_up_fh3`).

## 19.0.1.0.0 — 2026-10-13 (módulo novo: repasse ao profissional)

Módulo novo, do upgrade clínico (tarefas T9 e B1). Decisões aplicadas:
D2, D9, D10, Q1, Q4, Q5, Q7 e Q8. O que o módulo faz e como configurar
está no `README.md`.

### O problema

A comissão da OCA (`gz_clinica_comissao`) não servia à clínica:

- só tinha regra por agente;
- só enxergava fatura, e o faturamento da clínica está desligado;
- não via o procedimento incluído no convênio.

E o procedimento do serviço nem virava linha na consulta finalizada. Isso
mudou no `gz_clinica` 19.0.84.0.0, com a linha automática.

### O que entra

- **`gz.clinica.repasse.regra`**: regra por profissional, geral ou por
  procedimento.
  - Valor fixo por item, ou percentual sobre o cobrado (antes do voucher)
    ou sobre a tabela.
  - Vigência com recusa de sobreposição.
  - Precedência: procedimento, depois a regra geral, depois nada.
- **`gz.clinica.repasse.linha`**: linha congelada por procedimento
  executado.
  - Copia a regra aplicada.
  - Situação: previsto, liberado, apurado ou cancelado.
  - O que muda depois de apurado vira linha de ajuste.
  - O `write` aceita só a situação e a apuração; o `unlink` é recusado no
    modelo.
  - Índice único parcial por linha de procedimento.
- **Gatilhos**:
  - a consulta vira finalizada;
  - uma linha é acrescentada a uma consulta finalizada;
  - uma linha é removida: cancela o pendente ou gera ajuste negativo do
    apurado.
- **Momento** por empresa (padrão "executado") e por profissional. No
  "recebido", a linha é liberada com a fatura do item `paid`/`in_payment`.
  A rotina de hora em hora `cron_gz_repasse_liberar` faz a liberação e a
  volta atrás.
- **Assistente** "Copiar regras de outro profissional"
  (`gz.clinica.repasse.copiar.wizard`).
- **Relatórios** em Relatórios › Financeiro:
  - REL-06 Repasses;
  - REL-07 Conferência do repasse: "Executado sem regra", com o botão
    "Gerar repasse"; "Finalizada sem procedimento"; "Aguardando pagamento".
- **"Meu repasse"** para médico e dentista.
- **Cartões do painel**: `repasse_previsto_mes` (Gestão) e
  `meu_repasse_previsto` (Profissional), sem `sudo`.
- **Bloco de Ajustes** "Repasse ao profissional", com dois alertas:
  - "recebido" sem faturamento ligado;
  - `gz_clinica_comissao` instalado.

### Acesso

- Médico e dentista leem só as próprias regras e linhas.
- O gestor lê tudo e gera o que faltou ("Gerar repasse"). A situação das
  linhas só muda pelo sistema (ver "Correções da auditoria final").
- Quem tem a Configuração da Clínica edita as regras.
- Regra global de empresa nos dois modelos.
- O momento do profissional só muda com permissão de escrever regras (trava
  no modelo).

### Mudanças que a equipe vai notar

- **Tudo zerado até alguém cadastrar regras**: sem regra, o repasse é
  R$ 0,00.
- Aba nova "Repasse" na ficha do profissional.
- Menus novos:
  - "Repasses" e "Conferência do repasse", em Relatórios › Financeiro;
  - "Meu repasse", nos consultórios;
  - "Regras de repasse", em Configurações › Financeiro.
- A comissão da OCA foi aposentada. A desinstalação do
  `gz_clinica_comissao` é uma etapa separada do deploy. Enquanto ele
  estiver instalado, Ajustes mostra um alerta vermelho.

### Correções da auditoria final (A-01, A-02, A-14 — 13/10/2026)

- **A-01 (dinheiro): o repasse acompanha a linha de procedimento.** Antes,
  a linha de repasse nascia na finalização e nunca mais mudava: regra fixa
  de R$ 50, quantidade 1 → 3 na consulta finalizada, repasse R$ 50.
  - Gatilho no `write` da linha de procedimento (`quantidade`,
    `procedimento_id`, `valor_particular`, `valor_associado`,
    `gz_valor_antes_voucher`, `consulta_id`) e da consulta
    (`profissional_id`, `data_hora`, `company_id`, `paciente_id`, e a
    finalização de novo depois da reabertura), só em consulta finalizada.
  - Pendente puro (nunca apurado) → cancela e gera de novo; apurado → ajuste
    pela diferença, pelo `_gz_repasse_acertar` que já existia. Idempotente;
    o índice único parcial continua valendo.
  - Mesmo procedimento e data: valem as condições copiadas na linha (D9) —
    regra editada ou arquivada depois não entra. Procedimento ou data novos:
    a regra vigente na data.
  - Profissional trocado (pela reabertura): zera para o anterior
    (cancelamento ou ajuste negativo, e a linha dele sai do procedimento) e
    gera a do novo.
  - A rotina do recebido acerta o apurado pelo devido de hoje, não pelo
    valor congelado: "fatura paga de novo" depois de a quantidade mudar
    devolvia o valor antigo.
  - O `create` da linha de procedimento gera uma vez, no fim (contexto
    interno `gz_repasse_item_criando`): o `gz_clinica` congela o preço
    gravando campo a campo, e cada gravação refaria o repasse.
  - "Executado sem regra" lista o procedimento sem linha normal **viva**
    (a cancelada pela troca de procedimento continua ligada a ele).
- **A-02 (dinheiro): máquina de estados no modelo.** Antes, o `write`
  aceitava qualquer transição. Agora a situação só muda por um caminho do
  sistema — chave de contexto `gz_repasse_caminho` **e** superusuário —, e
  cada caminho só faz a sua transição (`TRANSICOES`): rotina do recebido
  (previsto ↔ liberado), "Trazer produção" (liberado → apurado), soltar
  (apurado → liberado), gerador (previsto/liberado → cancelado). Apurado
  nunca vira cancelado; cancelado não volta. Gestor, importação e RPC são
  recusados mesmo mandando a chave.
- **A-14: soltar com ajuste pendente.** `_gz_repasse_apos_soltar()` (chamado
  pela ponte do RH) refaz a linha normal solta que tem ajuste pendente: o
  ajuste cai e a linha carrega o devido (prevista, se a fatura está em
  aberto). Antes, o ajuste negativo era pago sozinho enquanto a origem
  voltava a prevista.
- `test_repasse.py`: quatro testes da T9 gravavam a situação direto pelo
  ORM; passam a usar o caminho do sistema ou a fixture `apurar_por_sql`.

### Testes

- `test_repasse_correcoes.py` (17, etiqueta `gz_up_fix_repasse`): 13
  falham no código anterior à correção.
- `test_repasse.py` (23)
- `test_repasse_acesso.py` (11)
- `test_repasse_integracao.py` (3): consulta incluída com serviço que tem
  procedimento + regra fixa → finalizar gera a linha de repasse.
- `test_painel_repasse.py` (6)

# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

Primeira entrada deste arquivo. O histórico anterior a esta versão não é
reconstituído: é a mesma política dos outros módulos (`VERSIONAMENTO.md`
§4).

## 19.0.1.13.1 — 2026-12-15 (obra ARQ, F3 etapa 2: ODO-2)

PATCH (correção).

- `_gz_aplicar_efeito`: o erro de CONCORRÊNCIA no efeito (família ocupada, gravação de outro)
  sobe para o Odoo repetir a requisição, em vez de virar "efeito falhou" (a regra única
  `gz_sign.isolamento.gz_sign_concorrencia`).

## 19.0.1.13.0 — 2026-12-05 (obra 0512, correção 1 da revisão independente)

MINOR. Sem migração.

- Q58: `_gz_responsaveis_atividade` (novo) é a regra de quem recebe a tarefa do contrato ("Assinatura vencida", "Contrato assinado: efeito pendente"): UMA tarefa para CADA usuário devolvido. `_gz_responsavel_atividade` continua (um usuário só, para quem precisa) e passa a ser o primeiro dessa lista; as pontes estendem a lista.

## 19.0.1.12.0 — 2026-11-28 (obra 2811 "simplificar sem perder"; pacote 0811z10)

MINOR.

- Gancho novo `gz.contrato._gz_tipo_atividade()`, que dá o tipo da atividade de "Assinatura vencida" e "Contrato assinado: efeito pendente". O padrão continua "A fazer".
- A lista de contratos vazia explica o seletor de empresas.

## 19.0.1.11.0 — 2026-11-10 (obra 0811, entrega 4 / 0811d)

MINOR. Termo assinado em papel: o PDF do documento final sai COMPLETO (todas as páginas do termo) com a imagem do papel assinado no lugar da folha de assinatura, como última página; guardado em `papel_pdf` (campo novo) ao anexar; papel anexado antes é montado na hora. O arquivo original do papel continua guardado.

## 19.0.1.9.0 — 2026-10-24 (FR9: assinatura em papel, offline)

MINOR. Sem migração (campos novos opcionais; `assinatura_meio` nasce "eletronica" pelo padrão).

- **`gz.contrato._gz_assinar_em_papel(documento, nome_arquivo)`** (`@api.private`, só do servidor): o
  termo impresso e assinado à mão. Exige estado rascunho/gerado/em assinatura; aceita PDF, JPEG ou
  PNG até 15 MB; cancela o pedido aberto do gz_sign PELA ORIGEM (o link deixa de valer, sem aviso ao
  signatário, motivo "Assinado em papel (termo anexado)"); grava "assinado", a data da assinatura,
  `assinatura_meio = "papel"`, o documento (`papel_documento`, anexo), `papel_nome`/`papel_mimetype`,
  quem anexou (`papel_por_id`) e quando (`papel_em`); nota no histórico; o efeito pelo caminho normal.
- Campos novos no fluxo do servidor (`CAMPOS_DO_FLUXO`): a tela, o RPC e o `default_*` não os gravam.
- `_gz_documento_final()`: o documento que prova a assinatura (o papel ou o PDF final do gz_sign) —
  usado pelas pontes (verificação, arquivo diário, 2ª via, pacote).
- Formulário do contrato: meio da assinatura, o papel, quem e quando (só quando é papel).

## 19.0.1.8.0 — 2026-10-19 (entrega 1910a: quem assina pela empresa é a empresa do contrato)

MINOR. Migração `migrations/19.0.1.8.0/post-migrate.py`.

### O que muda para quem usa

- **"Quem assina pela empresa" é de cada empresa** (pedido do dono, 19/10/2026; revoga a decisão
  de 24/09/2026 de um representante só para as cinco). Na aba "Certificado Digital" do cadastro de
  cada empresa, o grupo "Quem assina pela empresa": representante legal e cargo. Em branco, quem
  assina é a própria empresa.
- Contratos de tipo que exige a assinatura da empresa: a Contratada é o representante DA EMPRESA
  DO CONTRATO (ou a própria empresa); `{{ representante.* }}` no texto, idem. Trocar a empresa de
  um contrato ainda não enviado troca também quem assina por ela.
- **Canal do encarregado de dados** (`{{ empresa.encarregado_contato }}`): o telefone do cadastro
  da empresa do contrato (sem telefone, o e-mail). Sem os dois, gerar o documento recusa com "A
  empresa <X> não tem telefone nem e-mail no cadastro (é o canal do encarregado de dados citado no
  contrato). Preencha em Empresas." Nada a configurar em Contratos.
- **Definições › Contratos** (só administrador): o bloco "Quem assina pela empresa" diz "Cada
  empresa assina com o próprio certificado digital", avisa em vermelho as empresas sem certificado
  válido ("Sem certificado: … — os documentos delas saem sem selo") e tem "Conferir as empresas":
  a lista "As cinco empresas" (certificado, válido até, telefone usado como canal do encarregado,
  representante e cargo; certificado só leitura, o resto editável em linha). O bloco "Proteção de
  dados" saiu (virou uma linha de ajuda).
- **Migração**: o representante global que era o contato de uma das empresas não é copiado (o
  padrão já é a própria empresa) — só o cargo vai para ela; se era uma pessoa, vai com o cargo
  para as empresas ativas sem representante (log: "revise empresa a empresa"). Contratos ainda não
  enviados cuja Contratada era o representante antigo e não é quem assina pela empresa deles:
  a parte troca e o contrato volta a rascunho. Enviados e assinados não mudam. Os parâmetros
  `gz_contratos.representante_id`, `representante_cargo` e `encarregado_contato` são apagados.

### Para quem programa

- `res.company`: `gz_contratos_representante_id`, `gz_contratos_representante_cargo`
  (`base.group_system`), `gz_contratos_encarregado_canal` (computado); ajudantes privados
  `_gz_contratos_quem_assina()` → `(contato, cargo)`, `_gz_contratos_canal_encarregado()`,
  `_gz_contratos_sem_certificado()` (em `sudo`: quem gera o contrato é a recepção).
- `gz.contrato._gz_vals_contratada()`, `_gz_trocar_contratada(antigo)`.
- Saíram: `gz.contrato.config.gz_representante()` e os três campos de `res.config.settings`
  (`gz_contratos_representante_id`, `_cargo`, `gz_contratos_encarregado_contato`).
- Ação `gz_contratos.action_gz_contratos_empresas` (grupo `base.group_system`), lista
  `view_company_list_gz_contratos_quem_assina`, herança `view_company_form_gz_contratos_quem_assina`
  sobre a aba do `gz_sign`.
- Testes: `tests/test_e1_quem_assina.py` (`gz_up_fe1`); `test_contratos.py`, `test_responsavel.py`
  e `test_rpc_privado.py` passam a definir o representante na empresa.

### Correções das auditorias da `e1` (rodada FE2, 19/10/2026; mesma versão)

- **E1-3**: nenhum contexto vindo do cliente desliga trava. `gz_contrato_interno` só vale com
  `sudo` (`_gz_interno()`/`_gz_e_interno()`); estado, PDF e efeito só em `sudo`. Vinda do RPC, a marca
  não levava mais um contrato em assinatura para outra empresa, não troca a empresa de um contrato
  gerado sem invalidar o PDF e não grava "assinado" com PDF fabricado. `action_cancelar` confere o
  acesso ao contrato e ao pedido antes do caminho interno.
- Varredura: `gz_publicando` (versão publicada) também só em `sudo` — o gerente não reescreve mais
  uma versão publicada pelo RPC; "Publicar" e "Nova versão" conferem o acesso antes.
- **E1-M1 (tela)**: Definições › Contratos mostra, ao lado do aviso de certificado, "Sem telefone nem
  e-mail no cadastro: <empresas>"; a lista "As cinco empresas" começa pela cidade (no celular os
  nomes se cortavam iguais) e tem a conferência do CNPJ do certificado (opcional).
- Ajuda do cargo: sem representante, `representante` é a própria empresa e o cargo sai como estiver.
- Testes: `tests/test_e2_interno.py` (`gz_up_fe1`).

### Correções da reauditoria da `e2` (rodada FE3, 19/10/2026; mesma versão)

- **E2-1**: os ganchos do `gz_sign` no contrato (`_gz_sign_concluido`, `_gz_sign_cancelado`,
  `_gz_sign_recusado`, `_gz_sign_vencido`) só valem para o pedido que é o `request_id` do contrato
  (`_gz_pedido_do_contrato`): um pedido avulso apontando para o contrato, ou o pedido antigo já
  substituído, não o marca "assinado"/"recusado", não o solta do pedido verdadeiro nem gera o aviso
  de vencido. (O `gz_sign` já não avisa a origem de um pedido que não é dela; aqui, a mesma regra no
  dono do contrato.)
- **E2-3 (regressão da FE2)**: levar um contrato para outra empresa, fora do `sudo`, só quem é da
  empresa de destino; a regra de empresa é conferida de novo depois de gravar. Antes, um usuário só
  da FOR deixava o contrato da FOR na ICA (a regravação interna em `sudo` não desfazia mais a troca).
- Tela "As cinco empresas": o "Válido até" de um certificado recusado não aparece; a Mensagem da
  validação (o motivo) fica ao lado.
- Testes: `tests/test_e3_origem.py` (`gz_up_fe1`).

### Ajuste da reauditoria da `e3` (rodada FE3b, 19/10/2026; mesma versão)

- **E3-1**: o contrato CRIADO fora do `sudo` é conferido (`_gz_conferir_criados`), não só o `vals`: o
  `default_pdf`, o `default_request_id` (e o resto do fluxo: estado, data, texto, efeito) do contexto —
  ou de um `ir.default` — ficavam gravados num rascunho; o `default_estado="assinado"` só caía por acaso.
  E a empresa do contrato criado tem de ser de quem cria.
- Testes: `tests/test_e3b_defaults.py` (`gz_up_fe1`).

## 19.0.1.7.0 — 2026-10-16 (upgrade do autoatendimento: atividade com dono de verdade)

MINOR. Sem migração.

### O que muda para quem usa

- **A atividade de "assinatura vencida" e de "efeito que falhou" vai a alguém que a vê.** No
  fluxo do site o termo nasce na sessão do visitante, e a atividade ia para o Usuário Público
  (arquivado, sem acesso interno): ninguém a recebia. Agora vai, nesta ordem, a quem criou o
  contrato (se for usuário interno e ativo), ao responsável do pedido de assinatura (mesma
  condição) ou ao administrador. O autoatendimento põe antes o responsável da unidade.
- Contratos criados por um usuário interno: **nada muda** (a atividade continua indo a ele).

### Para quem programa

- `gz.contrato._gz_responsavel_atividade()` — ponto de extensão (estender com `super()`). O
  `sudo` serve só para escolher a quem atribuir; a atividade é criada com o ambiente de quem chama.
- Testes: `tests/test_responsavel.py` (`gz_up_ad1c`).

### Correções da auditoria independente (onda a4, 16/10/2026; mesma versão)

- `gz_param`/`gz_representante` fora do RPC (liam parâmetros e o representante em `sudo` para
  qualquer usuário, até portal); "Gerar documento" e os efeitos conferem o acesso antes do `sudo`.
- Testes: `tests/test_rpc_privado.py` (`gz_up_ac3`).

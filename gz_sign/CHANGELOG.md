# Changelog

Formato conforme `VERSIONAMENTO.md`: `19.0.MAJOR.MINOR.PATCH`.
MAJOR é quebra de contrato; MINOR é acréscimo retrocompatível; PATCH é
correção sem efeito externo observável.

## 19.0.6.25.1 — 2026-12-15 (obra ARQ, limpeza 1)

PATCH. Sem migração, sem efeito externo observável.

- Limpeza: remove as funções `_linhas_texto` e `gz_sign_mascarar_documento`, `gz.sign.request._gz_dados_empresa`, o import `html2plaintext`, que ficou órfão sem chamador (conferido no código da suíte, no fonte do Odoo, nos terceiros e nos despachos por nome; e no banco de produção em 06/12).
- Só log: `account.move.action_gz_sign_ver_origem` passa a registrar `warning` ("método marcado para remoção chamado") a cada chamada, para a janela de 30 dias; nada mais muda. Teste `test_limpeza_log_0612`.

## 19.0.6.25.0 — 2026-11-28 (obra 2811 "simplificar sem perder"; pacote 0811z10)

MINOR.

- F4.2: validade, tentativas e envios do código e as margens do papel timbrado são constantes da suíte (10 min, 5, 10, 45 mm, 30 mm). O parâmetro gravado é ignorado, com aviso no log.
- F4.1: "Percorrer o documento", "Li o documento" e "Cópia assinada ao concluir" foram para o avançado.
- Pedidos de assinatura e Cofre explicam a lista vazia.
- Testes: `test_e1_4` confere a nota do vencimento só com o pyHanko.

## 19.0.6.24.0 — 2026-11-20 (pacote 0811z5: carimbo do tempo com o FreeTSA como primeira opção)

MINOR. Pedido do dono: "implementar o FREETSA e configurar o módulo, para que na aba certificado
digital da empresa, ele fique como primeira opcao".
- **Empresa › Certificado Digital › Carimbo do tempo** (`gz_sign_carimbo.py`): escolha
  `gz_tsa_servico` — "FreeTSA — gratuito (recomendado)" (padrão, primeira opção), "Outro servidor"
  (o endereço livre de antes, `gz_tsa_url`, agora exigido e só http/https) e "Sem carimbo do tempo".
  Botão "Testar carimbo do tempo" (só administrador): pede um carimbo de um hash fixo e confere a
  resposta (concedida, do nosso hash e do nosso número único, assinatura do servidor conferida com o
  certificado dele); resultado em "Último teste".
- **No selo**: até 2 tentativas (1,2 s entre elas), no mínimo 1,1 s entre pedidos ao mesmo servidor
  (política do FreeTSA: 1 por segundo por IP), disjuntor de 10 min depois de 2 falhas seguidas.
  Sem resposta, o documento sai selado SEM o carimbo, com nota no pedido — a assinatura nunca espera.
- **No pedido e na verificação pública**: `carimbo_tempo_em` e `carimbo_tempo_servidor`, lidos do
  próprio PDF selado; só o fluxo interno grava (entram em `_GZ_PROVA_FINAL`).
- Em teste automatizado nenhum servidor de fora é chamado (`_gz_tsa_rede_permitida`).
- **Migração 19.0.6.24.0**: empresas com endereço próprio → "Outro servidor"; as demais → FreeTSA
  (em produção, as cinco estavam vazias).
- Não muda: o selo continua sendo o e-CNPJ ICP-Brasil da empresa; o comprovante não cita o carimbo;
  sem validação de longo prazo (LTV) ainda.

## 19.0.6.23.0 — 2026-11-12 (pacote 0811r, grupo B1: Definições com o rápido à mostra e o avançado recolhido)

MINOR. Só VISTA: o campo escondido continua existindo e valendo (nó com `groups="base.group_no_one"` no lugar de sempre, nada movido — as âncoras das pontes ficam onde estão); nenhuma permissão muda, nada renomeado, sem migração. Fora do modo desenvolvedor, "Mostrar o avançado" reabre a mesma página com `?debug=1` (decisão Q10 de 12/11).
- Definições › Assinatura: 20 → 8 à mostra. À mostra: por e-mail, por WhatsApp, validade, lembretes (liga), exigir código, leitura (percorrer e "Li o documento"), cópia ao concluir. No avançado: mensagem do WhatsApp, ritmo dos lembretes, canais e limites do código, comprovante/timbrado, prazo para baixar, aviso a cada assinatura e modelos de e-mail. Setting "Avançado" com o atalho, só fora do modo desenvolvedor.

## 19.0.6.22.1 — 2026-11-11 (pacote 0811n, grupo C: UIX-04/05)

PATCH. Página de assinatura: todo campo com rótulo ligado (CPF/CNPJ, anexos, "digite seu nome",
código, motivo da recusa; o quadro de desenho com `aria-labelledby`); "Limpar" deixa de ser
`btn-sm` (~31 px) e passa a botão de 44 px.

## 19.0.6.22.0 — 2026-11-09 (obra 0811, lote N2a: o contato do signatário e a prova honesta)

### O que muda para quem usa
- **Troca do contato** (`gz.sign.signer._gz_trocar_contato`, chamado pela ponte da clínica quando o
  contato do cadastro muda): o link e o código que foram ao contato antigo deixam de valer; o
  signatário fica com o contato novo; a trilha ganha o ato "Contato do signatário atualizado" (sem
  o contato antigo nem o novo); com reenvio, o link novo vai ao contato novo. Quem já assinou ou
  recusou não muda.
- **A origem pode segurar a assinatura pelo link** (`_gz_link_valido` ouve o gancho opcional
  `_gz_sign_bloqueio(pedido, signatario)` da origem reconhecida): vale para a página e para a
  autenticação prévia; o link também não é entregue nem lembrado enquanto isso.
- **Quem não recebe mensagens** (`gz.sign.signer._gz_recebe_mensagens`, que a ponte da clínica
  responde pelo contato — falecimento informado): não recebe link, lembrete, aviso de cancelamento
  nem cópia, e o link dele não assina (texto neutro na página).
- **Prova honesta (Q12):** com o mesmo código pelos dois canais, a prova diz "Código enviado ao
  WhatsApp X e ao e-mail Y (aceito pelos provedores) e digitado pelo signatário" — no PDF, na trilha
  e na verificação pública ("Código enviado por WhatsApp e e-mail …"). Só as assinaturas novas
  (campo `prova_envio`); as de antes mantêm o texto da época. Rótulos: "Código digitado — enviado
  por", "WhatsApp/E-mail para onde o código foi", "Código confirmado em", ato "Código confirmado
  antes de assinar".

- **Revisão 1:** a troca também zera a LEITURA feita pelo link revogado (`visualizado` volta a
  `pendente`; "abriu", "baixou", "percorreu" e navegador zerados — a trilha guarda o que houve) e
  o que o código confirmou pelo contato antigo (`codigo_confirmado`, `confirmado_*`,
  `prova_envio`), como o "Reabrir"; o link que não sai vira o ato "Link não entregue" com o motivo
  para a equipe (sem dado da pessoa); o reenvio da troca roda isolado (a falha vira nota, a troca
  fica); o código também pergunta o bloqueio; a autenticação prévia feita ANTES da troca do contato
  não assina ("O contato de quem assina mudou depois deste código"), pelos dois canais — inclusive
  o código que foi ao e-mail antigo, que a conferência do e-mail da origem (FW2) deixava passar.

### Técnico
- Campo novo `gz.sign.signer.prova_envio` (evidência do fluxo, `_GZ_EVIDENCIA`); sem migração (as
  assinaturas antigas ficam com `False`, que é o texto da época). Ato novo `retido` na trilha;
  gancho opcional da origem `_gz_sign_bloqueio_equipe(pedido, signatario)` (o motivo da equipe).
- Teste novo: `tests/test_contato_signatario.py`; `test_fw2_codigo_canais` passa a exigir o texto Q12.

## 19.0.6.18.0 — 2026-10-22 (FW2: o código pelos dois canais)

MINOR. O código de confirmação vai SEMPRE pelo e-mail E pelo WhatsApp (o mesmo código).

### O que muda para quem usa
- **E-mail primeiro e na hora:** o e-mail do código sai pelo servidor de e-mail na hora, com espera
  curta (8 s, `gz_sign.codigo_smtp_timeout`); se não sair, fica na fila normal (a rotina tenta de
  novo) e o motivo vai para o registro. Depois o WhatsApp, com espera curta e o disjuntor do Whats MKT.
- **Assunto sem o código:** "Seu código de acesso Convsul"; o corpo tem o código, a validade e "Não
  compartilhe".
- **O aviso da tela diz o que aconteceu:** os dois saíram ("Enviamos o código para o seu WhatsApp
  ****5501 e para o seu e-mail m•••@gmail.com."), WhatsApp fora (o texto do dono: "O servidor de
  WhatsApp está indisponível ou sobrecarregado no momento, mas o código também foi enviado para o seu
  e-mail …"), só o WhatsApp, ou nenhum ("… toque em Tentar de novo").
- As caixas "Código por e-mail/WhatsApp" das Configurações da Assinatura saíram da tela: o código vai
  pelos dois canais que o signatário tiver.
- **A prova:** a trilha e o comprovante do PDF registram o resultado de cada canal ("Envio do código:
  WhatsApp ****5501: aceito pelo provedor; e-mail m•••@gmail.com: aceito pelo servidor de e-mail"),
  com celular e e-mail mascarados; a linha da identidade passa a mascarar os dois. WhatsApp que não
  aceitou → o celular não conta como confirmado.
- **Autenticação prévia:** aceita `codigo_whatsapp_email` (os dois canais) e `codigo_email` (só o
  e-mail: o celular não foi confirmado — o e-mail que recebeu o código precisa ser o da origem).
- Duas abas pedindo o código ao mesmo tempo mandam um só (a linha do signatário é travada). Os dois
  canais falharam: o código não vale, não gasta o teto e o "Tentar de novo" vale na hora.

### Técnico
- `gz.sign.codigo.canal` (`models/gz_sign_codigo_canais.py`): o e-mail na hora com a fila de reserva,
  o WhatsApp isolado e classificado, as máscaras, o aviso e a evidência — usado também pelo
  autoatendimento. `ir.mail_server._connect__` honra o contexto `gz_smtp_timeout` (só o servidor o põe).
- Campos novos (sem migração): `gz.sign.signer.codigo_canais`, `confirmado_canais`,
  `autenticacao_previa_email`, `autenticacao_previa_canais`; valores novos em
  `autenticacao_previa_metodo`.

## 19.0.6.17.0 — 2026-10-22 (FW1: modo restrito do WhatsApp)

MINOR. FW1 — o código de confirmação sai no modo restrito do WhatsApp (marca de código); "Enviar para
assinatura" e "Reenviar link" levam a marca de envio manual no botão; o link mandado por rotina
não vai pelo WhatsApp no restrito (o e-mail segue) e o registro diz o motivo. Sem migração.

## 19.0.6.16.0 — 2026-10-21 (pacote 2110b: a prévia do link do documento assinado)

MINOR (FN2: template nova `portal_previa_documento`). Sem migração.

### O que muda para quem usa

- **A prévia do link da cópia em PDF** (`/gz/sign/<token>/documento`, o link da mensagem "o termo
  … foi assinado agora") mostrava no cartão do WhatsApp **"Page Not Found | <site>"**. Agora o robô
  de prévia (WhatsApp, Facebook, Telegram, Slack, antivírus, agente vazio, HEAD — o mesmo critério da
  tela de assinatura) recebe uma página neutra, status 200, título **"Documento assinado — cópia em
  PDF"** e descrição "Abra o link no navegador para baixar a sua cópia." — sem consultar o link, sem
  nome, número do pedido ou empresa do documento, e **sem registrar nada na trilha**. Antes, o robô
  que buscava o link depois de gravado recebia o PDF e a trilha dizia "baixado" (evidência falsa:
  o robô não é a pessoa).
- A pessoa (navegador) continua recebendo o PDF exatamente como antes, com o "baixado" na trilha.
- **Prévia da tela de assinatura** (`/gz/sign/<token>`): título "Documento para assinatura" e
  descrição "Abra o link no navegador para ler e assinar." (antes: "Assinatura de documento").
- **Link do PDF que não serve** (inválido ou substituído, pedido cancelado, documento ausente):
  a página explicativa, status 404 como antes, título "Cópia do documento" — não mais a "Page Not
  Found" do site. **Link vencido** (410, FM1c): título "Cópia do documento" e "Não é possível
  baixar o documento".

### Causa (medida)

A fila do autoatendimento monta o texto na hora do envio — `_gz_link_termo_assinado` gera um token
NOVO (`_gz_gerar_token`, grava o hash) — e chama o provedor na MESMA transação; o commit vem depois.
O provedor do WhatsApp gera a prévia buscando o link nesse intervalo: o token ainda não existe para
outra transação → `request.not_found()` → "Page Not Found | <site>". Depois do commit a pessoa abre
e baixa normalmente (medido com os agentes reais antes e depois do commit — notas da FN2).

### Para quem programa

- `GzSignPortal.gz_sign_documento`: `_gz_robo()` antes de qualquer consulta →
  `gz_sign.portal_previa_documento` (template nova). Os `request.not_found()` da rota viraram
  `_gz_documento_indisponivel(motivo)` (`portal_indisponivel`, 404).
- `portal_indisponivel` aceita `titulo` (→ `additional_title`) e `cabecalho` (o `<h4>`); sem eles,
  o de sempre. `_gz_link_vencido` passa os dois.
- Títulos e metas pelo mecanismo do site: `additional_title` (`website.layout`), o `name` da template
  (vira `main_object` → `og:title`), `website_meta_description` (`<meta name="description">`) e o
  `og:description` pelo `head` do `web.layout`.
- `ROBOS` também reconhece o agente inteiro `node` (o `fetch` do Node.js, de provedores em Node).
  Vale para quem importa `GzSignPortal.ROBOS` (`gz_contratos_clinica`, `gz_clinica_adesao`).
- Testes: `tests/test_n2_previa_documento.py` (`gz_up_fn2`). Testes antigos que baixavam o PDF com
  o agente padrão do `requests` (que é robô) passam a mandar um agente de navegador.

### FN6 — o gancho da origem num savepoint; concorrência sobe para o retry

Mesma versão (o 2110b ainda não foi instalado), PATCH no comportamento. Sem migração, sem campo.

**O que muda para quem usa.** A assinatura não termina mais em erro ("current transaction is
aborted") quando o documento de origem (termo, contrato, vínculo) falha ao receber a conclusão:
a assinatura é gravada e, se a origem não registrou, o pedido ganha a nota "<origem> não registrou
a conclusão da assinatura deste pedido … Confira o documento de origem." Quando a falha é uma
disputa com outra gravação ao mesmo tempo, o Odoo repete a assinatura sozinho e a origem é
atualizada. O mesmo vale para o pedido de código por WhatsApp, a montagem do PDF assinado, o hash
da cotação no aceite do portal e a cópia de conclusão por e-mail.

**Causa (medida na FN5).** `_gz_avisar_origem` chamava o gancho da origem dentro de
`try/except Exception` sem savepoint: um erro de banco ali (serialização, trava, SQL, constraint)
era registrado e engolido, mas a transação ficava abortada — a consulta seguinte falhava e a
assinatura inteira se perdia. Os outros `try/except Exception` do caminho da pessoa tinham o mesmo
desenho.

**Para quem programa.**
- `gz_sign/isolamento.py` (novo): `gz_sign_isolado(cr, logger, mensagem, *args)` — o pendente de
  quem chama é gravado antes (fora da proteção); o trecho roda num savepoint; erro comum (inclusive
  de banco, e o erro que o trecho engoliu deixando a transação abortada: o `RELEASE` que falha
  também desfaz) é desfeito só no savepoint e vai ao log (`isolado.erro`); erro de concorrência —
  `odoo.service.model.PG_CONCURRENCY_EXCEPTIONS_TO_RETRY` + `odoo.exceptions.ConcurrencyError` (a
  lista do `retrying`) + `ReadOnlySqlTransaction` (o `_serve_db` repete com cursor de escrita), no
  erro ou na cadeia `__cause__`/`__context__` — sobe, com o savepoint desfeito.
- Usam a regra: `_gz_avisar_origem` (concluído, recusado, cancelado, vencido) +
  `_gz_registrar_origem_falhou` (a nota), `_gz_enviar_conclusao`, `_gz_montar_documento_assinado`
  (PDF), `res.company._gz_selar`, `_gz_registrar_sem_selo`, `_gz_whatsapp_enviar`,
  `sale.order._gz_sign_hash_documento`, a moldura e o timbrado do comprovante.
- Ficam como estavam (sem banco no trecho): o QR e a imagem da assinatura no PDF, o carimbo do
  tempo, a abertura do certificado, a máscara do log. As rotinas (`_cron_gz_sign_diario`, aviso de
  certificado) continuam isolando cada item no próprio savepoint.
- Testes: `tests/test_n6_isolamento.py` (`gz_up_fn6`).

## 19.0.6.15.0 — 2026-10-21 (pacote 2110a: assinatura com a autenticação do início do atendimento)

MINOR. Sem migração (campos novos vazios; nada gravado muda).

### O que muda para quem usa

- **Assinar sem um segundo código** quando a identidade já foi confirmada no início do atendimento
  (código no WhatsApp) e a assinatura acontece na mesma sessão, em até 30 minutos (decisão do dono,
  21/10/2026). Quem usa é o autoatendimento (`gz_clinica_adesao`); a página `/gz/sign/<token>` e
  todos os outros documentos continuam pedindo o código como sempre.
- **Comprovante do PDF** (página de trilha) desse signatário: "Identidade confirmada por código
  enviado ao WhatsApp ****NNNN em dd/mm/aaaa hh:mm:ss (horário de Brasília)", "Assinado na mesma
  sessão em … — IP …", o ato (marcou «Li e concordo» e tocou em «Assinar como <nome> (CPF
  ***.xxx.xxx-**)»), "Aparelho/navegador: …"; o hash do documento e o QR de verificação como
  sempre. O celular sai só mascarado (nem o "Tel.:" do cadastro aparece). Selo da empresa do pedido,
  cópia por e-mail e aviso à origem: os mesmos de hoje.
- **Trilha**: um ato novo, "Identidade confirmada antes de assinar" (o código conferido, quando,
  de qual registro e a referência da sessão), antes do "Assinado". A verificação pública mostra
  "Identidade confirmada por código (WhatsApp, no início do atendimento)".

### Para quem programa

- `gz.sign.request._gz_assinar_por_autenticacao_previa(signatario, evidencia)` — `@api.private`,
  só em `sudo` (fora dele, `AccessError`); `evidencia` = `{metodo: "codigo_whatsapp",
  destino_mascarado, autenticado_em (UTC), ip, user_agent, sessao_ref (hash), origem (registro)}`.
  Confere a janela (≤ 30 min, `JANELA_MINUTOS`), o signatário do pedido e o link válido
  (`_gz_link_valido`), que o pedido é o da origem e que a origem da evidência é o documento ou um
  registro ligado a ele por campo relacional gravado, e a identidade (CPF e celular da origem —
  gancho opcional `_gz_sign_identidade_autenticada()` → `{cpf, celular}`, senão os campos
  `cpf`/`documento`/`vat` e `celular`/`telefone`/`mobile`/`phone`). Recusa com `UserError` em
  palavras; `True` assinou, `False` outro clique já tinha decidido. Arquivo
  `models/gz_sign_autenticacao_previa.py`.
- Campos novos no signatário (evidência, só pelo processo): `autenticacao_previa_metodo`,
  `autenticacao_previa_em`, `autenticacao_previa_destino` (****NNNN), `autenticacao_previa_sessao`
  (`base.group_system`), `autenticacao_previa_origem` ("modelo,id"). Ato novo na trilha:
  `autenticado`.
- `gz.sign.signer._gz_linhas_autenticacao_previa()` (as linhas do comprovante) e
  `gz_texto_confirmacao()` com a frase nova para esse signatário.
- Testes: `tests/test_m1_autenticacao_previa.py` (`gz_up_fm1`).

### FM1c — o link de quem assinou baixa o documento só por um prazo (21/10/2026; mesma versão)

- **Corrigido (achado M2P-B2 da segurança)**: depois de assinado, `/gz/sign/<token>` e
  `/gz/sign/<token>/documento` serviam o documento SEM prazo — e o link vai pelo WhatsApp
  (encaminhável). Agora valem por "Prazo para baixar o documento assinado" (Configurações da
  Assinatura, `gz_sign.documento_assinado_dias`; padrão **30 dias contados da assinatura**; vazio ou
  zero = 30). Vencido: página neutra (HTTP 410) "Este link venceu. Peça uma nova cópia do documento à
  unidade." — sem nome, assunto, referência ou quem assinou. A verificação pública pelo código
  (`/gz/verificar`), a cópia anexada ao e-mail, a tela interna e o Cofre não mudam.
- Para quem programa: `gz.sign.signer._gz_documento_assinado_vencido()`; a rota `/documento` passou a
  `website=True` (a página neutra usa o layout do site). Testes: `tests/test_m1c_link_documento.py`.

### FM1b — a hora do comprovante no fuso da empresa (21/10/2026; mesma versão)

- **Corrigido**: o comprovante do PDF ("Assinado em"), a verificação pública ("Assinou em … (UTC)"), o
  e-mail de conclusão e o relatório do Cofre mostravam a hora GRAVADA (UTC) — 3 h à frente de Brasília,
  num documento jurídico. Agora no fuso da empresa do pedido (o do contato da empresa; sem ele,
  America/Sao_Paulo), sempre com o fuso escrito: "21/10/2026 08:41:12 (horário de Brasília, UTC-3)". O
  valor gravado continua em UTC; documentos já assinados não mudam (o PDF é o emitido).
- "O prazo para assinar terminou em dd/mm" diz o dia local (antes, o dia seguinte).
- Para quem programa: `gz.sign.request.gz_hora_local(momento, segundos=True)` (`@api.private`,
  `models/gz_sign_comprovante.py`) é o ponto único dessa hora. Testes: `tests/test_m1b_hora_local.py`.

## 19.0.6.14.0 — 2026-10-19 (entrega 1910a: cada empresa sela com o próprio certificado)

MINOR. Migração `migrations/19.0.6.14.0/post-migrate.py`.

### O que muda para quem usa

- **Cada empresa sela os documentos só com o PRÓPRIO certificado** — a do pedido de assinatura (nos
  termos da clínica, a empresa do convênio). Acabou o empréstimo do certificado de outra empresa
  com a mesma raiz de CNPJ (decisão de 28/09/2026, revogada pelo dono): em produção só a FOR tinha
  certificado, e os termos de MFU e IMB saíam selados com o e-CNPJ dela.
- **Sem certificado válido** (nenhum, inválido, vencido ou de outro CNPJ), o documento sai sem selo
  — a assinatura e o autoatendimento nunca travam — e fica registrado o porquê: nota no pedido
  ("Sem selo digital: <empresa> não tem certificado válido — Empresas › <empresa> › Certificado
  Digital") e UMA atividade "A fazer" por empresa por dia ao administrador.
- **Certificado vencido não sela**, mesmo com a situação ainda "Válido". Rotina diária nova
  ("Assinatura: aviso de vencimento do certificado digital"): 30 dias antes do fim da validade,
  UMA atividade ao administrador ("O certificado digital de <empresa> vence em dd/mm — renove e
  envie o novo"); no vencimento, a situação passa a "Vencido". Validar um certificado novo fecha
  os avisos daquela empresa.
- **"Validar certificado" recusa o e-CNPJ de outra empresa** (o CNPJ do certificado — nome
  alternativo ICP-Brasil ou fim do nome comum — tem de ser o do cadastro); a mesma conferência
  vale na hora do selo, para certificados validados antes desta versão.
- Aba "Certificado Digital": aviso em vermelho quando a empresa não sela; campo "Sela os
  documentos" (também na lista "As cinco empresas" do `gz_contratos`).
- **Documentos já assinados não mudam** (hash e código de verificação já entregues). A migração
  registra no log, por empresa, a situação do certificado e quantos assinados têm e não têm selo,
  e passa a "Vencido" o certificado "Válido" com a validade no passado.

### Para quem programa

- `res.company._gz_empresa_do_selo()` devolve a própria empresa (certificado válido) ou vazio —
  nunca outra. `_gz_certificado_valido()`, `_gz_selo_impedimento()` e `_gz_selar(pdf, motivo)`
  (`(pdf, selado, (tipo, texto))`); `gz_selar_pdf` (privado) continua com `(pdf, selado)`.
- `gz.sign.request._gz_registrar_sem_selo(tipo, texto)`: a nota e o aviso (isolados por savepoint).
- Avisos ao administrador: atividades SEM documento (`res.company` não tem atividades), por
  `res.company._gz_atividade_admin(resumo, nota, desde=None)`; `_cron_gz_cert_vencimento(limite=50)`.
- Campos novos: `gz_cert_vencimento_avisado_em` (`base.group_system`), `gz_cert_valido` (computado).
- `gz_sign_cnpj_do_certificado(cert)` (módulo `gz_sign_seguranca`).
- Testes: `tests/test_e1_selo_por_empresa.py` e `tests/test_selo_matriz.py` (sentido invertido),
  `gz_up_fe1`. O selo é conferido dentro do PDF com o pyHanko (titular do certificado e
  integridade); sem pyHanko no servidor de teste, o teste do selo pula, dizendo por quê.

### Correções das auditorias da `e1` (rodada FE2, 19/10/2026; mesma versão)

- **E1-1 (ALTO)**: a empresa do pedido de assinatura não muda depois do rascunho — nem em `sudo`
  ("Cancele o pedido e crie outro na empresa certa"); em rascunho, só para uma empresa de quem
  grava, com a regra de empresa conferida de novo depois de gravar; criar só em empresa do usuário.
  O selo confere que a empresa do pedido é a do documento de origem (gancho `_gz_sign_empresa()` ou
  `company_id` da origem): diferente → sem selo, nota e atividade. Antes, um usuário só da FOR
  trocava a empresa de um pedido enviado e obtinha um PDF qualquer selado com o e-CNPJ da ICA.
- **E1-2**: o pedido nasce na empresa DO DOCUMENTO (`gz.sign.servico._gz_empresa_da_origem`: o
  gancho opcional `_gz_sign_empresa()` da origem, depois o `company_id` dela, só então a ativa).
- **E1-4**: situação, titular, validade, mensagem e CNPJ do certificado só mudam pela validação
  (`write`/`create` recusam fora do `sudo`); trocar arquivo ou senha zera a situação até validar;
  o selo confere a validade lida do PRÓPRIO certificado.
- **E1-5**: regra fechada — o cadastro precisa de CNPJ de 14 dígitos e o certificado, do MESMO CNPJ
  (otherName ICP-Brasil 2.16.76.1.3.3 ou nome comum "NOME:CNPJ"); e-CPF ("Este é um e-CPF…") e
  certificado sem CNPJ reconhecível não validam nem selam. Campo novo `gz_cert_cnpj` (o CNPJ lido,
  na aba) e `gz_cert_conferencia` ("certificado do CNPJ X — confere / NÃO confere com o cadastro").
  A migração **revalida em `sudo`** cada empresa que já tem arquivo e senha e loga o resultado.
- **E1-6**: o aviso de vencimento não depende do texto: a chave é a empresa + a validade do
  certificado; o resumo leva o ano ("vence em dd/mm/aaaa").
- **Sem pyHanko**: além da nota em cada pedido, UMA atividade por dia ao administrador ("Selo
  digital desligado: o servidor não tem a biblioteca do selo").
- Contextos "internos" só valem em `sudo`: `gz_sign_juntando` e `gz_cancelado_pela_origem` vindos do
  RPC não preservam o documento antigo nem calam o aviso à origem.
- Tela: "Gz Cert Mensagem" → "Mensagem"; a aba mostra o CNPJ do certificado e se confere.
- Testes: `tests/test_e2_auditorias.py` (`gz_up_fe1`); `test_seguranca.py` passa a usar um e-CNPJ do
  CNPJ do cadastro; `test_selo_matriz.py`/`test_e1_selo_por_empresa.py` ajustados à regra fechada.

### Correções da reauditoria da `e2` (rodada FE3, 19/10/2026; mesma versão)

- **E2-1 (ALTO, anterior à 1910a)**: um pedido avulso criado pelo RPC apontava `res_model`/`res_id`
  para o documento de outra pessoa (o termo da ICA, o vínculo de um convênio da MFU) e, assinado ou
  cancelado, mexia nele ("assinado", "aceito", contrato solto do pedido verdadeiro). Agora:
  - apontar um pedido para um documento fora do `sudo` (criar ou gravar `res_model`/`res_id`, também
    por importação) exige poder ALTERAR esse documento; origem inexistente é recusada;
  - campo novo `gz_pela_origem` ("Criado pela origem"), gravado só pelo servidor: o pedido que nasce
    do fluxo da origem (`gz.sign.servico.gz_preparar`) ou de um `create` em `sudo` (espelho de ponto,
    assinatura nativa); trocar a origem tira a marca; a cópia não a leva;
  - a origem só recebe o efeito (`_gz_avisar_origem`: concluído, recusado, vencido, cancelado), só
    assume a entrega do link (`_gz_sign_entrega_propria`) e só muda o WhatsApp (`_gz_sign_whatsapp`)
    do pedido que é DELA — o que ela aponta (`request_id`, o contrato) ou, sem esse campo, o que tem a
    marca (`_gz_origem_reconhecida()`). O avulso que só aponta continua assinável e com a origem à
    vista (`origem_nome`), mas não toca nela.
  - Migração (no `post-migrate.py` desta versão): os pedidos que já existem com origem recebem a
    marca (o aceite, o consentimento e o espelho de ponto em andamento continuam avisando a origem);
    o log dá a contagem por modelo e lista os pedidos em aberto de origens sem `request_id`.
- **Ce2-B1**: a situação `invalido` passa a se chamar "Inválido" (era "Senha ou arquivo inválido",
  também para o certificado de outra empresa, o e-CPF, o sem CNPJ, o que ainda não vale); o motivo
  continua na Mensagem.
- **Ce2-B2**: "Confere com o cadastro" diz "senha errada: o certificado não abriu com a senha
  guardada" quando o arquivo nem abriu (dizia "sem CNPJ reconhecível"); vale também no log da
  revalidação da migração.
- **Ce2-B3**: `@api.depends` duplicado em `_compute_gz_cert_valido` (o de cima vencia e deixava o
  CNPJ fora): "Sela os documentos" recalcula quando o CNPJ muda.
- Testes: `tests/test_e3_origem.py` (`gz_up_fe1`).

### Ajuste da reauditoria da `e3` (rodada FE3b, 19/10/2026; mesma versão)

- **E3-1 (ALTO)**: as travas de `create` olhavam só o `vals`, e o Odoo acrescenta os `default_<campo>`
  do contexto e os `ir.default` (que todo usuário interno grava para si) depois delas. Por RPC, quem só
  tinha o grupo de assinatura criava, com `default_res_model`/`default_res_id`/`default_gz_pela_origem`,
  um pedido "da origem" para o vínculo de outra unidade e registrava o aceite. Agora o registro CRIADO
  é conferido de novo, fora do `sudo` (`_gz_conferir_criados`): no pedido, prova final e "assinado"
  (também dos signatários), a marca "criado pela origem", a escrita na origem e a empresa; no
  signatário (o `default_request_id` o punha num pedido enviado; o `default_state`/`default_token_hash`
  davam evidência), pedido em rascunho e nenhuma evidência; na empresa criada, a situação, o titular,
  a validade, a mensagem e o CNPJ do certificado.
- Testes: `tests/test_e3b_defaults.py` (`gz_up_fe1`).

## 19.0.6.13.0 — 2026-10-16 (upgrade do autoatendimento: "uma porta só" para o link)

MINOR. Sem migração. As versões entre 19.0.1.2.0 e 19.0.6.12.0 não estão neste arquivo (mesma
política de `VERSIONAMENTO.md` §4).

### O que muda para quem usa

- **Termo de um pedido do autoatendimento: o link de assinatura deixa de sair pelo `gz_sign`.**
  Quem entrega é o autoatendimento, na mensagem "recebemos… falta 1 passo: assinar", com o link
  pessoal do pedido e o rodapé da unidade. O token do `gz_sign` só nasce quando a pessoa clica em
  "Assinar" — antes, gerar o token no envio e outro no clique matava o link que acabara de chegar
  pelo WhatsApp. A trilha do pedido de assinatura registra "Link entregue pela origem (…)".
- **Lembrete diário de assinatura:** não vale para esses termos (o autoatendimento manda os
  dele, em hora local). Para todos os outros termos, nada muda.
- **Código de assinatura e aviso de cancelamento** de um termo de pedido aberto saem com o rodapé
  da unidade e passam pelo opt-out de divulgação (é mensagem do processo que a pessoa começou).
- **Páginas com token** (`/gz/sign/*`, `/gz/verificar/*`) respondem com
  `Referrer-Policy: no-referrer`: o endereço com o token não vai como `Referer` a fonte, imagem ou
  link externo.
- Contratos, RH e qualquer outra origem sem os ganchos: **comportamento de sempre**.

### Para quem programa

- `gz.sign.request._gz_origem()`: o registro de origem em `sudo`, ou `None` (sem origem, modelo
  ausente ou registro apagado). Ponto único de leitura para os ganchos.
- Gancho `_gz_sign_entrega_propria(pedido, signatarios, reenvio=False, lembrete=False)` no
  registro de origem: devolvendo **exatamente `True`**, o núcleo não gera token, não manda e-mail
  nem WhatsApp e não carimba `link_enviado_em`; num lembrete assumido, `lembretes_enviados` sobe
  igual (o teto continua valendo). Qualquer outro retorno: entrega como sempre.
- Gancho `_gz_sign_whatsapp(pedido, texto, origem) -> (texto, finalidade)`: o texto e a
  finalidade do `send_text_safe` (só repassada quando difere de "geral"). Erro no gancho **não** é
  engolido: aparece como defeito da origem.
- `controllers/main.py`: `_gz_sem_referer()` (cabeçalho futuro da resposta) nas rotas de
  assinatura, documento, recusa e verificação.
- Testes: `tests/test_entrega_origem.py` (`gz_up_ad1s`), `tests/test_referer.py` (`gz_up_inta1`).

### Correções da auditoria independente (onda a4, 16/10/2026; mesma versão)

- **O token não aparece mais no log de requisição do servidor**: `log_tokens.py` (filtro de
  `logging` com `registrar(prefixo, segmentos)`) mascara `/gz/sign/<token>` e `/gz/verificar/<código>`
  como `…/***`; os outros módulos registram os prefixos deles (`/gz/termos/`, `/adesao/r|k|documentos/`).
  O log do nginx é configuração do servidor (trecho no doc 04).
- Fora do RPC ou com conferência antes do `sudo`: leitura dos parâmetros, ajudantes da página por
  token, códigos de assinatura (`gz_enviar_codigo`/`gz_conferir_codigo`), selar PDF, API para
  outros módulos; botões reenviar, cancelar, reabrir, baixar o assinado e validar o certificado
  (este, só administrador). Antes, por RPC, qualquer usuário (até portal) lia configuração, gastava
  ou chutava o código de outra pessoa, selava um PDF qualquer com o e-CNPJ ou validava o certificado.
- Testes: `tests/test_rpc_privado.py` e de log (`gz_up_ac3`), `gz_up_inta4`.

---

## 19.0.1.2.0 — 2026-08-29 (parte A)

MINOR: a imutabilidade da trilha muda comportamento observável.

### Corrigido

- **`gz.sign.log` agora é imutável de verdade.** O docstring afirmava
  "nem para o administrador" e a defesa era só o ACL — que
  `base.group_system` ignora por definição. Ganhou `write`/`unlink` no
  modelo, e `request_id` passou de `cascade` para `restrict`: com
  cascade, apagar o pedido levava a trilha junto e a proteção do
  `unlink` nem era consultada.
- **O documento congela no envio.** O hash é calculado em
  `action_enviar` e conferido a cada assinatura, mas o `documento`
  continuava gravável — ou a assinatura legítima passava a ser recusada,
  ou alguém trocava os dois juntos.
- **Signatário que assinou ou recusou não se apaga.** `perm_unlink` do
  `group_gz_sign_user` foi para 0 no signer, e o modelo recusa
  independentemente do ACL.
- **O pedido fecha sob concorrência (M1).** Dois signatários assinando
  ao mesmo tempo — o caso do contrato de trabalho, em que empregado e
  empresa recebem o link juntos — deixavam o pedido `enviado` PARA
  SEMPRE com todos assinados. `pg_advisory_xact_lock` pelo id, pedido
  antes da leitura.
- **O link deixou de expirar um dia antes (M2).** `to_datetime` de um
  `Date` dá meia-noite UTC: "válido até 30/08" virava 29/08 21:00 em
  Brasília.
- **`res_model` e `res_id` ganharam índice.** O mixin busca por eles a
  cada abertura de ficha de empregado.

### Alterado

- **O manifesto parou de afirmar que a trilha da assinatura nativa
  existe.** `_gz_sign_registrar_nativa` não é chamado por nada, e o
  teste que "cobria" isso era um `hasattr` — verde sobre funcionalidade
  inexistente. O método continua disponível para automação; o que mudou
  é a documentação dizer a verdade, e o teste agora falha se alguém
  ligar sem resolver o descasamento entre `documento` (PNG) e
  `documento_hash` (hash de um PDF que não fica guardado).

### Migração

- `19.0.1.2.0/pre-migrate.py` — remove trilha órfã antes de a FK virar
  `restrict`. Sem isso a atualização abortaria com erro de chave, e a
  mensagem não apontaria a causa.

### Testes

- `tests/test_trilha_imutavel.py` — rodam como ADMINISTRADOR de
  propósito: testar imutabilidade com usuário comum não prova nada.
- `tests/test_prazo_do_link.py`.

---

## 19.0.1.1.2 — 2026-08-29

PATCH.

### Corrigido

- **O IP da trilha era escolhido por quem assina.** `_gz_ip` lia o
  primeiro elemento de `X-Forwarded-For`; o nginx apenas ANEXA o IP real
  ao fim da cadeia. Num log cujo propósito é valor probatório, isso é
  pior que não registrar: o sistema afirmava algo falso. Com
  `proxy_mode` — como o VPS roda — o `remote_addr` já é o IP correto.
- **`/gz/sign/<token>/documento` servia o PDF sem conferir a validade do
  link.** Termo de consentimento e contrato de trabalho continuavam
  baixáveis depois de o pedido ser cancelado. Quem já assinou mantém
  acesso: recusar seria tirar da pessoa o documento do próprio ato.

### Testes

- `tests/test_trilha_ip.py`.

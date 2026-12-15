# -*- coding: utf-8 -*-
"""Mensagens do autoatendimento: textos por unidade × momento e a fila de envio.

Fundação do upgrade do autoatendimento (onda a0, 15/10/2026; decisao_admin §2.3, §2.5, §2.9) e
infraestrutura da tarefa AD1M (onda a1): validação dos textos, computes, rodapé, `_gz_avisar`,
`_gz_enfileirar`, `_gz_processar`, `_gz_enviar`, `_gz_ainda_vale`, janela em hora local,
repetição e falha → aviso à recepção.

Regras (§2.9), que valem para quem chama:
* toda mensagem do PROCESSO ao associado termina com o rodapé do processo (1ª linha fixa, 2ª linha
  com a recepção DESTA unidade); a de CAPTAÇÃO, com a linha de SAIR. O rodapé não se edita;
* o texto é montado NO ENVIO (links gerados na hora): nada em claro na fila — o `contexto` que
  leva um link de acesso é recusado (`ValueError`);
* os códigos (`codigo`, `codigo_edicao`) e o convite do botão nunca entram na fila: saem na hora
  (`sincrono`), com o texto de `_gz_mensagem_texto`;
* nunca se envia dentro da transação de quem disparou o fato: `_gz_avisar` só registra (e chama
  a rotina); quem envia é `_cron_envios`, um item por vez, com commit entre um e outro;
* `send_text_safe` só aparece neste arquivo (despachante), em `adesao.py` (códigos) e em
  `convite.py` (botão do convite).

Contratos para a onda a2 (assinaturas fixas de §2.6):
* `pedido._gz_avisar(momento, chave=None, destinatario="solicitante", user=None, contexto=None,
  imediato=False)` → `gz.clinica.adesao.envio` (idempotente por pedido × chave × destinatário ×
  usuário; `chave` padrão = o momento). `destinatario="responsavel"` sem `user`: um envio por
  responsável da unidade. `contexto` só com dados do fato (motivo, observacao, pedidos — os
  campos de foto de `FOTOS` —, texto interno); `imediato=True` fura a janela;
* `pedido._gz_mensagem_texto(momento, contexto=None)` → o texto final, com o rodapé (os códigos:
  `contexto={"codigo": ..., "minutos": ...}`); `pedido._gz_mensagem_valores(momento, contexto)` →
  as variáveis; as de link são FUNÇÕES (o token nasce só se o texto usa a variável): formate
  sempre com `gz_adesao_formatar`;
* `res.company`: `_gz_adesao_mensagem(momento)`, `_gz_adesao_rodape(finalidade)`,
  `_gz_adesao_recepcao()`, `_gz_adesao_nome_unidade()`, `_gz_adesao_mensagens_garantir()`.

Onda c1 (FC3, 17/10/2026; auditoria funcional 1710b — A3, M10, B1, B3, B6): o WhatsApp da clínica
fora do ar não perde mensagem (espera sem gastar tentativa; a fila pausa e avisa o admin uma vez
pelo gancho `wl.conexao._wl_conexao_mudou` e retoma ao voltar); só "número sem WhatsApp" é final;
o motivo fica em palavras; "Reenviar mensagens não entregues" no pedido; a mensagem entregue
depois da que não chegou tira o aviso; a falha do número avisa pelo WhatsApp quem tem de ligar.

Entrega 1710c (FC5, reauditoria da c1 e auditoria de segurança da c1): a mensagem do fato
AUTOMÁTICO (`CONTEXTO_AUTOMATICO`, o encerramento dos 30 dias) espera a janela da unidade (N2) e
não sai se o CPF tem outro pedido aberto quando chega a hora (N10); o momento "troca_celular" e o
{nome} = "Olá" enquanto a troca de número da inclusão não foi confirmada (C1-1); a atividade
"WhatsApp da clínica desconectado" só com a queda que dura `CONEXAO_AVISO_MINUTOS`.

Entrega 2110b (FN3, `decisao_n3.md`): no funil curto o pedido é enviado na T4 e assinado na T5, com
a pessoa ainda na página — e a rotina, que roda logo depois de cada fato, mandava o "Falta 1 passo:
assinar" com ela na tela de assinar e o "em aprovação… ainda faltam as fotos" com ela tirando as
fotos. Agora: (1) a mensagem do passo que a pessoa ainda pode terminar NA PÁGINA espera
(`ESPERA_NA_PAGINA`, `pedido._gz_espera_na_pagina`) — no envio e no registro; (2) toda mensagem é
reconferida no envio contra o pedido de agora e, se não vale, é descartada com o motivo em
`erro` ("Descartada: já assinou.", `_gz_por_que_nao_vale`); (3) os fatos "assinou" e "enviou os
documentos" (`CAMPOS_DO_FATO`, no `write` do pedido) reconferem na hora as pendentes
(`pedido._gz_fila_reconferir`): descartam as que deixaram de valer e soltam as que esperavam.

Entrega 2110b (FN4, `decisao_n4.md`, textos depois de assinar): (1) quem escolheu "Levo na
recepção" lê no {faltam_frase} o que levar à recepção (`_gz_docs_frase_recepcao`), não "pelo
mesmo link"; (2) no "Enviar depois" sai UMA mensagem — o link das fotos; o "em aprovação" que
esperava a pessoa na tela das fotos é descartado ("já recebeu o link dos documentos"); (3) os
textos padrão de "Documentos que faltam" e "Documento pedido pela equipe" dizem o mesmo que o
alerta da tela (a liberação para agendar depende dos documentos); (4) "convênio" antes do nome só
quando o nome já não começa com "Convênio" (`com_convenio`, a regra do JS).

Entrega 2110b (FN5, `decisao_n5.md`): a assinatura (e a escolha da T6, as fotos, a captura) nunca
falha por causa da fila. A rotina e o fato gravavam a MESMA linha da fila ao mesmo tempo (a rotina
adiava o "recebido" que a assinatura descartava) e a transação da pessoa caía inteira ("could not
serialize access" → "current transaction is aborted"). Agora o que o fato faz nas linhas da fila
(`_gz_fila_reconferir`, o "imediato" do `_gz_enfileirar`) roda linha a linha num savepoint próprio,
com a linha travada SEM esperar (`FOR UPDATE SKIP LOCKED`, `_gz_mexer_sem_disputa`): a linha que a
rotina segura (ou gravou depois do início da transação) fica para DEPOIS DO COMMIT, num cursor
próprio (`cr.postcommit`, `_gz_reconferir_depois_do_commit`), e de novo para a reconferência do
envio. A rotina também não cai se a pessoa gravou a linha antes dela (`_gz_travar_linhas`).
A LINHA DO PEDIDO (a mesma corrida, medida também na 2110a): a rotina grava o pedido ao mandar uma
mensagem com o link pessoal (`acompanhar_tokens`). O fato da pessoa trava a linha do pedido no
começo (`_gz_travar_para_o_fato`: uma recusa vem antes de qualquer gravação e a RPC repete) e a
rotina não disputa o pedido que a pessoa está gravando (`_gz_enviar`: 1 minuto depois, sem gastar
tentativa).
"""
import logging
import re
import time
import unicodedata
from datetime import timedelta

import pytz
from psycopg2 import errors as pg_errors

from odoo import SUPERUSER_ID, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.orm.environments import Transaction
from odoo.tools import html_escape

from odoo.addons.whatsapp_mkt.models.wl_conexao import (
    FALHA_CONEXAO, FALHA_OUTRA, FALHA_SEM_WHATSAPP, classificar_falha, falha_detalhe,
    falha_em_palavras)
from odoo.addons.whatsapp_mkt.models.wl_provider import (
    MOTIVO_RESTRITO, STATUS_RESTRITO, modo_restrito)

from .adesao import CODIGO_VALIDADE_MIN, celular_do_cadastro
from .empresa import escolher_numero
from .higiene import juntar, primeiro_nome_seguro

_logger = logging.getLogger(__name__)

#: Valores aceitos por `whatsapp_mkt.send_text_safe(..., finalidade=)`. "processo" passa por cima
#: do opt-out de marketing; "geral" (o padrão) respeita — é a da CAPTAÇÃO (convite, "parou no meio").
FINALIDADE_PROCESSO = "processo"
FINALIDADE_GERAL = "geral"

RODAPE_PROCESSO = "Não responda: este é um canal apenas de comunicação do processo."
RODAPE_CAPTACAO = "Para não receber mais estas mensagens, responda SAIR."

ESTADOS_ENVIO = [
    ("pendente", "Pendente"),
    ("limitado", "Aguardando o limite da hora"),
    ("enviado", "Enviado"),
    ("falhou", "Não entregue"),
    ("bloqueado", "Bloqueado (pediu para sair)"),
    ("teste", "Modo teste"),
    ("desligado", "Momento desligado"),
    ("cancelado", "Cancelado (não vale mais)"),
    # FW1 (22/10/2026): automática com o WhatsApp em modo restrito — encerrada (não sai depois,
    # nem ao voltar ao Normal); a equipe reenvia à mão se precisar.
    ("restrito", "Não enviado (WhatsApp restrito)"),
]
#: estados em que a mensagem ainda vai sair
ESTADOS_ENVIO_ABERTOS = ("pendente", "limitado")

# Repetição (§2.5): `rate_limited` → limitado, +15 min, até 12 tentativas, depois falhou;
# `failed` → +5, +15, +60 min, depois falhou; `opted_out` → bloqueado (final);
# `skipped_test` → teste (final).
# Onda c1 (FC3, 17/10/2026; auditoria funcional 1710b, A3): o `failed` agora tem motivo
# (`whatsapp_mkt.wl_conexao.classificar_falha`). "Número sem WhatsApp" é final na hora (tentar de
# novo não adianta). WhatsApp DA CLÍNICA fora do ar (5xx, tempo esgotado, rede, sessão fechada) não
# é culpa do número e nunca vira "não entregue": a mensagem espera (+5, +15, +60, +60… min, sem
# gastar as tentativas) e sai quando ele volta. O resto, como antes.
LIMITADO_INTERVALO_MIN = 15
LIMITADO_TENTATIVAS_MAX = 12
FALHOU_INTERVALOS_MIN = (5, 15, 60)
#: a mesma mensagem falhou por conexão estas vezes (ou duas seguidas na mesma rodada): a fila marca
#: o WhatsApp como desconectado (`wl.conexao`) — pausa e aviso ao admin
CONEXAO_FALHAS_PARA_PAUSAR = 2
CONEXAO_SEGUIDAS_NA_RODADA = 2
#: o aviso ao admin, uma atividade por queda (o resumo identifica a atividade aberta)
CONEXAO_AVISO_RESUMO = "WhatsApp da clínica desconectado"
#: 1710c: a atividade ao admin só nasce com a queda que dura isto (minutos); reconexões passageiras
#: da Evolution não abrem nem fecham atividade. A fila pausa na hora, como antes.
CONEXAO_AVISO_MINUTOS = 10
#: no `contexto` do envio: a mensagem é de um fato AUTOMÁTICO (o encerramento do pedido parado,
#: rotinas.py) — se não chegar, não pede "Ligar" (ninguém precisa ligar) nem entra no "Reenviar"
CONTEXTO_AUTOMATICO = "automatico"
#: o que o botão "Reenviar mensagens não entregues" reenvia: as mensagens ao associado com o link
#: do pedido valem por uma só (a mais recente)
COM_LINK_PEDIDO = ("recebido", "em_aprovacao", "assinar", "assinar_lembrete", "termo_recusado",
                   "termo_vencido", "corrigido_recepcao", "devolvido")

#: FN3 (2110b): os momentos que ESPERAM enquanto a pessoa ainda pode terminar o passo na página do
#: funil curto — o "recebido" (falta assinar) com ela na T5, dentro da janela da confirmação do
#: celular (`funil_curto.JANELA_AUTENTICACAO_MIN`); o "em aprovação" do cadastro sem as fotos com
#: ela na T6, por `ESPERA_FOTOS_MIN` desde a T6 ou até ela escolher (agora, depois, recepção).
ESPERA_NA_PAGINA = ("recebido", "em_aprovacao")
ESPERA_FOTOS_MIN = 30
#: os momentos que os fatos "assinou" e "enviou os documentos" reconferem na hora
RECONFERIR_NO_FATO = ("recebido", "assinar", "assinar_lembrete", "resp_parado", "documentos_faltam",
                      "em_aprovacao")
#: os campos do pedido cuja gravação é um desses fatos (a assinatura completa, as fotos, a escolha
#: da tela das fotos, os documentos pendentes)
CAMPOS_DO_FATO = ("assinada_em", "docs_escolha", "documentos_pendentes", "foto_conta",
                  "foto_documento", "foto_documento_verso", "foto_selfie", "tipo_documento")
#: o prefixo do motivo de uma mensagem que não saiu porque não valia mais (campo `erro`)
DESCARTADA = "Descartada"
#: FN5 (2110b): os erros de concorrência do PostgreSQL — os mesmos que o Odoo repete na RPC
#: (`odoo.service.model.PG_CONCURRENCY_EXCEPTIONS_TO_RETRY`)
CONCORRENCIA = (pg_errors.LockNotAvailable, pg_errors.SerializationFailure,
                pg_errors.DeadlockDetected)
#: FN5: a chave, em `cr.postcommit.data`, das linhas da fila que a rotina segurava no fato
DEPOIS_DO_COMMIT = "gz_clinica_adesao.fila_em_disputa"
#: FN5: a mensagem do pedido que a pessoa está gravando agora espera este tanto (minutos)
ESPERA_PEDIDO_EM_USO_MIN = 1
#: N6-I1 (2110b): na rotina, o envio fica RESERVADO este tanto (minutos; `proxima_em`) enquanto o
#: provedor do WhatsApp responde — o pedido já foi gravado e solto (commit) antes da chamada. Se a
#: rotina cair no meio, a mensagem volta a valer depois da reserva (como antes, quando a queda
#: desfazia tudo).
RESERVA_ENVIO_MIN = 10
#: N6-I1: quantas vezes a rotina tenta de novo pegar o envio reservado (ou gravar no pedido depois
#: do provedor) quando um fato da pessoa está com a linha naquele instante, e a pausa (segundos)
VOLTAS_SEM_DISPUTA = 3
PAUSA_SEM_DISPUTA = 0.5
#: FN5: o fato da pessoa espera a rotina soltar a linha do pedido no máximo este tanto; passou,
#: a RPC do Odoo repete a requisição (LockNotAvailable)
ESPERA_TRAVA_PEDIDO = "5s"
#: FN4: a chave do link das fotos que sai na hora no "Enviar depois" (`funil_curto`)
CHAVE_DOCUMENTOS_DEPOIS = "documentos_faltam:depois"
#: FN4: o MESMO alerta da tela das fotos (`funil_curto._gz_docs_alerta`), nas mensagens de documentos
ALERTA_DOCUMENTOS = ("A liberação do seu cadastro para agendar consultas e exames depende do "
                     "recebimento destes documentos.")

#: Variáveis de todo momento do associado (§2.9). Nunca CPF, nascimento, UC, endereço, valor
#: pessoal ou dado de saúde.
VARIAVEIS_COMUNS = ("nome", "pedido", "tipo_pedido", "Tipo_pedido", "convenio", "unidade",
                    "prazo", "dependentes", "whatsapp_recepcao")

#: Momentos do ASSOCIADO, na ordem da tela. Chaves de cada momento:
#:   rotulo        — o nome na tela;
#:   finalidade    — FINALIDADE_PROCESSO (rodapé do processo; passa por cima do opt-out de
#:                   marketing) ou FINALIDADE_GERAL = captação (linha de SAIR; respeita o opt-out);
#:   sincrono      — sai na hora, fora da fila (códigos e o botão do convite);
#:   janela        — só sai na janela de horário local da unidade;
#:   ativo         — padrão do "ligado" ao semear a unidade;
#:   quando        — o gatilho, em palavras (campo `quando`);
#:   variaveis     — as específicas do momento (além das comuns);
#:   obrigatorias  — o texto é recusado sem elas;
#:   texto         — o padrão do WhatsApp;
#:   tela_titulo / tela_texto — só nos momentos com tela (o resto da tela vem do pedido).
MOMENTOS = {
    "codigo": {
        "rotulo": "Código para continuar",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": True, "janela": False, "ativo": True,
        "quando": "A pessoa pede o código na página (sai na hora: ela espera na tela).",
        "variaveis": ("codigo", "minutos"), "obrigatorias": ("codigo",),
        "texto": "*{codigo}* é o seu código Convsul.\n"
                 "Use-o na página para continuar o seu {tipo_pedido}. Vale por {minutos} minutos.\n"
                 "Não passe este código para ninguém. Se não foi você que pediu, ignore esta "
                 "mensagem.",
    },
    "codigo_edicao": {
        "rotulo": "Código para ver ou alterar o pedido",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": True, "janela": False, "ativo": True,
        "quando": "A pessoa pede o código para ver ou alterar o pedido já enviado (sai na hora).",
        "variaveis": ("codigo", "minutos"), "obrigatorias": ("codigo",),
        "texto": "*{codigo}* é o seu código Convsul para ver ou alterar o {tipo_pedido} nº "
                 "{pedido}. Vale por {minutos} minutos.\n"
                 "Não passe este código para ninguém. Se não foi você que pediu, ignore esta "
                 "mensagem.",
    },
    "recebido": {
        "rotulo": "Pedido recebido (falta assinar)",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": False, "ativo": True,
        "quando": "O pedido é enviado (ou alterado) e há termo a assinar.",
        "variaveis": ("link_pedido", "faltam", "faltam_frase", "validade"),
        "obrigatorias": ("link_pedido",),
        "texto": "{nome}, recebemos o seu {tipo_pedido} nº *{pedido}* ({convenio}).\n"
                 "Falta 1 passo: assinar o termo. Leva 1 minuto, pelo link abaixo, onde você "
                 "também acompanha o pedido e pode alterá-lo até a conferência:\n"
                 "{link_pedido}\n"
                 "{faltam_frase}",
        "tela_titulo": "Falta só assinar",
        "tela_texto": "{nome}, o seu {tipo_pedido} nº {pedido} está guardado. Para ir para "
                      "aprovação, falta a sua assinatura no termo.",
    },
    "em_aprovacao": {
        "rotulo": "Enviado para aprovação",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": False, "ativo": True,
        "quando": "Todos os termos foram assinados (ou o pedido foi enviado sem nada a assinar).",
        "variaveis": ("link_pedido", "faltam", "faltam_frase"), "obrigatorias": (),
        "texto": "{nome}, o seu {tipo_pedido} nº *{pedido}* foi enviado para aprovação.\n"
                 "A equipe da {unidade} confere {prazo} e avisa por aqui. Até a aprovação, o "
                 "convênio ainda não vale para agendar.\n"
                 "{faltam_frase}\n"
                 "Acompanhe pelo link:\n"
                 "{link_pedido}",
        # No cadastro novo o título fica "Pré-cadastro enviado para aprovação".
        "tela_titulo": "{Tipo_pedido} enviado para aprovação",
        "tela_texto": "Obrigado, {nome}! Recebemos o seu {tipo_pedido}. Agora a equipe da "
                      "{unidade} confere tudo ({prazo}) e avisa você pelo WhatsApp. Até a "
                      "aprovação, o convênio ainda não vale para agendar.",
    },
    # 1710c (FC5; auditoria de segurança da c1, C1-1): a inclusão feita com um celular que NÃO é o
    # do cadastro do titular (titular sem celular, ou "Não tenho mais esse número") não gera nem
    # oferece o termo antes de a equipe confirmar a troca de número ("Troca de celular
    # confirmada", cadastro.py). Esta é a mensagem do envio: sem o nome do cadastro ({nome} vale
    # "Olá" até a confirmação) — quem tem só o CPF de outra pessoa não fica sabendo de nada dela.
    "troca_celular": {
        "rotulo": "Celular novo: a recepção confirma antes do termo",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": False, "ativo": True,
        "quando": "O pedido de inclusão é enviado (ou alterado) com um celular que não é o do "
                  "cadastro do titular (sem celular no cadastro, ou \"Não tenho mais esse "
                  "número\"): o termo só sai depois que a equipe confirma a troca de número.",
        "variaveis": ("link_pedido",), "obrigatorias": (),
        "texto": "Olá! Recebemos o seu {tipo_pedido} nº *{pedido}* ({convenio}).\n"
                 "Como este celular ainda não está no cadastro, a recepção da {unidade} confirma "
                 "a troca de número com o titular antes de enviar o termo para assinar. Para "
                 "adiantar, fale com a recepção: {whatsapp_recepcao}.\n"
                 "Acompanhe pelo link:\n"
                 "{link_pedido}",
        "tela_titulo": "Recebemos o seu {tipo_pedido}",
        "tela_texto": "Como este celular ainda não está no cadastro, a recepção da {unidade} "
                      "confirma a troca de número com o titular antes de enviar o termo para "
                      "assinar. Confirmada a troca, o termo chega por WhatsApp neste celular.",
    },
    "assinar": {
        "rotulo": "Assinar o termo",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": False, "ativo": True,
        "quando": "Reenvio do termo (pela pessoa, pela recepção ou pela tela de Assinaturas) ou "
                  "termo novo.",
        "variaveis": ("link_pedido", "validade"), "obrigatorias": ("link_pedido",),
        "texto": "{nome}, o termo do seu {tipo_pedido} nº *{pedido}* está esperando a sua "
                 "assinatura. Assine pelo link abaixo:\n"
                 "{link_pedido}",
    },
    # FP1 (gancho H7 da Gestão de Contratos): os dois fatos da RECEPÇÃO sobre um pedido em
    # andamento — corrigiu os dados a pedido da pessoa (diz o que mudou, com a saída "Não pediu
    # esta correção?") ou devolveu para a própria pessoa corrigir pelo link. Semeados em toda
    # unidade na atualização (`_gz_adesao_mensagens_semear`, data/dados.xml).
    "corrigido_recepcao": {
        "rotulo": "Pedido corrigido pela recepção",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": False, "ativo": True,
        "quando": "A recepção corrige os dados de um pedido em andamento, a pedido da pessoa: diz o "
                  "que mudou, com o link para conferir (e assinar de novo, se for o caso).",
        "variaveis": ("campos", "link_pedido"), "obrigatorias": ("link_pedido",),
        "texto": "{nome}, a recepção da {unidade} corrigiu o seu {tipo_pedido} nº *{pedido}* "
                 "({campos}).\n"
                 "Confira pelo link abaixo; se houver termo novo, a assinatura é por lá:\n"
                 "{link_pedido}\n"
                 "Não pediu esta correção? Avise já a recepção: {whatsapp_recepcao}.",
    },
    "devolvido": {
        "rotulo": "Devolvido para a pessoa corrigir",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": False, "ativo": True,
        "quando": "A recepção devolve um pedido em andamento para a própria pessoa corrigir pelo "
                  "link, com o que precisa mudar.",
        "variaveis": ("motivo", "link_pedido"), "obrigatorias": ("link_pedido",),
        "texto": "{nome}, para seguir com o seu {tipo_pedido} nº *{pedido}*, a recepção da "
                 "{unidade} pediu uma correção: {motivo}\n"
                 "Corrija pelo link do seu pedido:\n"
                 "{link_pedido}",
    },
    "assinar_lembrete": {
        "rotulo": "Lembrete de assinatura",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": True, "ativo": True,
        "quando": "A cada intervalo de lembrete da unidade sem assinatura, até o máximo.",
        "variaveis": ("link_pedido", "validade"), "obrigatorias": ("link_pedido",),
        "texto": "{nome}, o seu {tipo_pedido} nº *{pedido}* está guardado, mas só vai para "
                 "aprovação depois da sua assinatura. Leva 1 minuto:\n"
                 "{link_pedido}",
    },
    # FM2 (2110a; condição jurídica 4 da decisão m): assinado na página com o código do início
    # (sem um segundo código), o PDF assinado vai NA HORA ao celular que confirmou o código, com a
    # saída "Não foi você?". O canal do processo não é atendido (rodapé "Não responda"): a saída é
    # a recepção da unidade.
    "termo_copia": {
        "rotulo": "Cópia do termo assinado",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": False, "ativo": True,
        "quando": "O termo é assinado na página com o código confirmado no início (sai na hora, "
                  "com o PDF assinado).",
        "variaveis": ("link_termo",), "obrigatorias": ("link_termo",),
        "texto": "{nome}, o termo do seu {tipo_pedido} nº *{pedido}* foi assinado agora, neste "
                 "celular. A sua cópia em PDF (o link vale por 30 dias):\n"
                 "{link_termo}\n"
                 "Não foi você? Avise já a recepção da {unidade}: {whatsapp_recepcao}.",
    },
    "documentos_faltam": {
        "rotulo": "Documentos que faltam",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": True, "ativo": True,
        "quando": "Cadastro novo sem as fotos, a cada intervalo da unidade, até o máximo.",
        "variaveis": ("link_documentos", "faltam", "validade_documentos"),
        "obrigatorias": ("link_documentos",),
        # FN4 (2110b): o que acontece sem os documentos = o alerta da tela das fotos.
        "texto": "{nome}, para o seu {tipo_pedido} nº *{pedido}* ainda precisamos de: "
                 "{faltam}.\n" + ALERTA_DOCUMENTOS + " Envie pelo link abaixo (vale até "
                 "{validade_documentos}):\n"
                 "{link_documentos}",
    },
    "documento_pedido": {
        "rotulo": "Documento pedido pela equipe",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": False, "ativo": True,
        "quando": "A equipe usa \"Pedir documento\".",
        "variaveis": ("link_documentos", "faltam", "observacao", "validade_documentos"),
        "obrigatorias": ("link_documentos",),
        "texto": "{nome}, para o seu {tipo_pedido} nº *{pedido}* precisamos de: "
                 "{faltam}. {observacao}\n" + ALERTA_DOCUMENTOS + " Envie pelo link abaixo (vale "
                 "até {validade_documentos}):\n"
                 "{link_documentos}",
    },
    "termo_recusado": {
        "rotulo": "Termo recusado",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": False, "ativo": True,
        "quando": "O titular recusa o termo.",
        "variaveis": ("link_pedido",), "obrigatorias": ("link_pedido",),
        "texto": "{nome}, registramos que o termo do seu {tipo_pedido} nº *{pedido}* não foi "
                 "assinado. Sem a assinatura, o pedido não segue. Se foi engano, abra o link e "
                 "peça um termo novo:\n"
                 "{link_pedido}",
    },
    "termo_vencido": {
        "rotulo": "Prazo de assinatura vencido",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": True, "ativo": True,
        "quando": "O prazo para assinar o termo termina.",
        "variaveis": ("link_pedido",), "obrigatorias": ("link_pedido",),
        "texto": "{nome}, o prazo para assinar o termo do seu {tipo_pedido} nº *{pedido}* "
                 "terminou. Para continuar, abra o link e peça um termo novo:\n"
                 "{link_pedido}",
    },
    "conferencia_atrasada": {
        "rotulo": "Ainda na conferência",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": True, "ativo": False,
        "quando": "24 horas depois do prazo de conferência, uma vez (desligado por padrão).",
        "variaveis": (), "obrigatorias": (),
        "texto": "{nome}, o seu {tipo_pedido} nº *{pedido}* continua na conferência da equipe "
                 "da {unidade}. Desculpe a demora. Não precisa fazer nada agora: avisamos por "
                 "aqui assim que terminar.",
    },
    "aprovado": {
        "rotulo": "Aprovado",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": False, "ativo": True,
        "quando": "A equipe aprova o pedido.",
        "variaveis": ("dependentes_frase",), "obrigatorias": (),
        "texto": "{nome}, o seu {tipo_pedido} nº *{pedido}* foi aprovado. {dependentes_frase}\n"
                 "Para agendar, fale com a recepção da {unidade}: {whatsapp_recepcao}.\n"
                 "Lembre-se: é um convênio de descontos, não um plano de saúde.",
    },
    "recusado": {
        "rotulo": "Não aprovado",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": False, "ativo": True,
        "quando": "A equipe recusa o pedido com motivo.",
        "variaveis": ("motivo",), "obrigatorias": ("motivo",),
        "texto": "{nome}, não conseguimos aprovar o seu {tipo_pedido} nº *{pedido}*.\n"
                 "Motivo: {motivo}\n"
                 "Para conversar ou mandar uma correção, fale com a recepção da {unidade}.",
    },
    # Integração da onda c1 (M1): também o encerramento AUTOMÁTICO do pedido sem assinatura
    # (`rotinas._cron_encerrar_sem_assinatura`) — o texto padrão diz só "foi encerrado" (dizia
    # "pela equipe"; a migração post-40 da 19.0.5.10.0 troca onde a unidade não editou) e o
    # {motivo} diz por quê.
    "cancelado": {
        "rotulo": "Pedido encerrado",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": False, "ativo": True,
        "quando": "A equipe encerra o pedido com motivo (desistência, duplicado; sai na hora), ou "
                  "ele se encerra sozinho depois dos dias sem assinatura da unidade (o motivo diz "
                  "o prazo; sai no horário das mensagens automáticas, e não sai se o CPF já tem "
                  "outro pedido em andamento).",
        "variaveis": ("motivo",), "obrigatorias": ("motivo",),
        "texto": "{nome}, o seu {tipo_pedido} nº *{pedido}* foi encerrado.\n"
                 "Motivo: {motivo}\n"
                 "Se quiser retomar, fale com a recepção da {unidade}.",
    },
    # ── Obra 0811 (lote N2b; PRD §5-A3 e A5): mensagens à PESSOA, ao contato ATUAL do cadastro
    #    (nunca ao celular de um pedido antigo — BUG-12), com ou sem pedido. `pessoa`: o envio
    #    nasce com `partner_id` e sem pedido (`_gz_avisar(momento, pessoa=…, empresa=…)`); as
    #    variáveis são as da pessoa (`VARIAVEIS_PESSOA`), nunca as de pedido.
    "protocolo_gestor": {
        "rotulo": "Protocolo do registro para o gestor",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": False, "ativo": True,
        "pessoa": True,
        "quando": "A recepção registra um pedido do associado para o gestor (cobrança, conta de luz "
                  "no nome de outra pessoa, multa, saída por engano ou outro assunto). Nunca em "
                  "falecimento nem em separação. A data da resposta é a do registro: 2 dias úteis "
                  "(1 na saída por engano).",
        "variaveis": ("data", "protocolo", "assunto", "data_resposta"),
        "obrigatorias": ("protocolo",),
        "texto": "{nome}, registramos o seu pedido na recepção da {unidade} hoje ({data}).\n"
                 "Protocolo nº *{protocolo}* · Assunto: {assunto}.\n"
                 "O gestor da unidade fala com você até {data_resposta}. Até lá, nada muda no seu "
                 "convênio e você não precisa fazer nada.\n"
                 "Se ninguém falar com você até essa data, procure a recepção com este número.",
    },
    # Correção 1 da obra 0512 (Q55, dono 05/12): o titular avisado por WhatsApp quando o PRÓPRIO
    # dependente adulto assina a saída (Q49 "Sair do convênio" e Q56 "Virar titular"). Sem dado
    # sensível: só o primeiro nome de quem saiu (`{dependente}`), sem motivo nem CPF.
    "saida_pelo_proprio": {
        "rotulo": "Aviso ao titular: o dependente assinou a própria saída",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": False, "ativo": True,
        "pessoa": True,
        "quando": "O dependente adulto assina a própria saída da família na recepção (\"Sair do "
                  "convênio\" ou \"Virar titular\"): o titular fica sabendo, sem precisar "
                  "concordar.",
        "variaveis": ("data", "dependente"),
        "obrigatorias": ("dependente",),
        "texto": "{nome}, {dependente} saiu do seu grupo familiar no {convenio} hoje ({data}), "
                 "a pedido próprio, com a assinatura dele(a) na recepção da {unidade}.\n"
                 "Você não precisa fazer nada. Dúvidas: {whatsapp_recepcao}.",
    },
    "segunda_via": {
        "rotulo": "Cópia de um termo (2ª via)",
        "finalidade": FINALIDADE_PROCESSO, "sincrono": False, "janela": False, "ativo": True,
        "pessoa": True,
        "quando": "A recepção usa \"Enviar ao associado\" num termo assinado (\"Contratos desta "
                  "família\"): a cópia vai ao contato ATUAL do cadastro de quem assinou, com um "
                  "link próprio que vale 30 dias a partir do envio (eletrônico ou papel).",
        "variaveis": ("termo", "data_assinatura", "link_termo"),
        "obrigatorias": ("link_termo",),
        # PRD §5-A5 (o {convenio} já diz "convênio …": `com_convenio`)
        "texto": "{nome}, aqui está a cópia do {termo} do seu {convenio}, assinado em "
                 "{data_assinatura}. É só uma cópia: não precisa assinar nada.\n"
                 "O link vale por 30 dias:\n"
                 "{link_termo}\n"
                 "Não pediu esta cópia? Avise a recepção da {unidade}: {whatsapp_recepcao}.",
    },
    # ── Captação (respeita SAIR; sem o rodapé do processo). Padrões = os textos atuais de
    #    `res.company.gz_adesao_texto_*` (empresa.py), que ficam obsoletos por uma versão.
    "retomada_inclusao": {
        "rotulo": "Parou no meio (inclusão)",
        "finalidade": FINALIDADE_GERAL, "sincrono": False, "janela": True, "ativo": True,
        "quando": "30 minutos depois de confirmar o código sem enviar a inclusão.",
        "variaveis": ("link_dependentes", "cidade", "valor_dependente"),
        "obrigatorias": ("link_dependentes",),
        "texto": "{nome}, falta pouco para incluir seus dependentes no {convenio}! Continue de "
                 "onde parou: {link_dependentes}",
    },
    "retomada_cadastro": {
        "rotulo": "Parou no meio (cadastro)",
        "finalidade": FINALIDADE_GERAL, "sincrono": False, "janela": True, "ativo": True,
        "quando": "30 minutos depois de confirmar o celular sem enviar o cadastro.",
        "variaveis": ("link",), "obrigatorias": ("link",),
        "texto": "{nome}, falta pouco para concluir o seu cadastro no convênio {convenio}! "
                 "Continue de onde parou: {link}",
    },
    "convite": {
        "rotulo": "Convite para incluir dependentes",
        "finalidade": FINALIDADE_GERAL, "sincrono": True, "janela": False, "ativo": True,
        "quando": "A recepção usa \"Enviar link de inclusão\" na ficha (sai na hora). Sem pedido: "
                  "as variáveis do pedido ficam vazias.",
        "variaveis": ("link_dependentes", "cidade", "valor_dependente"),
        "obrigatorias": ("link_dependentes",),
        "texto": "Oi, {nome}! Você pode incluir filhos, cônjuge e pais no seu convênio "
                 "{convenio} por {valor_dependente} por mês cada, direto na conta de luz. Leva "
                 "2 minutos: {link_dependentes}",
    },
}

#: Momentos da EQUIPE: texto interno fixo (`self.env._()`), sem rodapé, com o link do pedido;
#: sempre dentro da janela local da unidade.
MOMENTOS_EQUIPE = {
    "resp_conferir": {"rotulo": "Equipe: pedido para conferir", "janela": True},
    "resp_atrasada": {"rotulo": "Equipe: conferência atrasada", "janela": True},
    "resp_parado": {"rotulo": "Equipe: termo sem assinatura", "janela": True},
    "resp_ligar": {"rotulo": "Equipe: ligar para a família", "janela": True},
    "resp_resumo": {"rotulo": "Equipe: resumo diário", "janela": True},
}

MOMENTOS_CONFIGURAVEIS = [(chave, dados["rotulo"]) for chave, dados in MOMENTOS.items()]
MOMENTOS_TODOS = MOMENTOS_CONFIGURAVEIS + [
    (chave, dados["rotulo"]) for chave, dados in MOMENTOS_EQUIPE.items()]


#: momentos com tela (título e texto configuráveis); nos demais, os campos da tela ficam vazios
MOMENTOS_COM_TELA = tuple(chave for chave, dados in MOMENTOS.items() if "tela_titulo" in dados)
#: obra 0811 (N2b): os momentos à PESSOA (ao contato atual do cadastro, sem pedido)
MOMENTOS_PESSOA = tuple(chave for chave, dados in MOMENTOS.items() if dados.get("pessoa"))
#: as variáveis comuns dos momentos à pessoa (as de pedido não existem ali). {convenio} já vem com
#: "convênio" na frente quando o nome não começa por ele (`com_convenio`, FN4)
VARIAVEIS_PESSOA = ("nome", "convenio", "unidade", "whatsapp_recepcao")
#: o {assunto} do protocolo (PRD §5-A3). Falecimento e separação NUNCA mandam protocolo (O3, SEG-9)
ASSUNTOS_PROTOCOLO = {"cobranca": "cobrança", "conta_luz": "conta de luz no nome de outra pessoa",
                      "multa": "multa", "outro": "outro assunto",
                      # obra 0512 (Q50): resposta em 1 dia útil (o `responder_ate` do registro)
                      "saida_engano": "saída do convênio feita por engano"}
DIAS_DA_SEMANA = ("segunda-feira", "terça-feira", "quarta-feira", "quinta-feira", "sexta-feira",
                  "sábado", "domingo")
_ROTULOS = dict(MOMENTOS_TODOS)
#: o `source` de toda mensagem que sai pela fila (registro do teto no Whats MKT)
FONTE_FILA = "gz_clinica_adesao_fila"
#: estados em que o pedido ainda está em andamento (a assinar ou na conferência)
_ABERTOS = ("aguardando_assinatura", "pendente")
_ENCERRADOS = ("concluida", "cancelada")
#: link de ACESSO (com token) — nunca entra no `contexto` da fila
_LINK_DE_ACESSO = re.compile(r"/(?:adesao/(?:r|k|documentos|copia)|gz/sign|gz/termos)/",
                             re.IGNORECASE)
#: qualquer coisa entre chaves (a validação recusa o que não for variável do momento)
_ENTRE_CHAVES = re.compile(r"\{([^{}]*)\}")
_VARIAVEL = re.compile(r"\{(\w+)\}")
_LINHA_SO_VARIAVEL = re.compile(r"^\s*\{(\w+)\}\s*$")

def ja_diz_convenio(nome):
    """O nome do convênio já começa com "Convênio" (sem diferenciar maiúsculas nem acento)? A
    mesma regra do `jaDizConvenio` da página (FN1): "Convênio Coopera", "CONVENIO Coop" → sim."""
    simples = "".join(c for c in unicodedata.normalize("NFD", str(nome or ""))
                      if not "\u0300" <= c <= "\u036f").lower().strip()
    return bool(re.match(r"convenio(\s|$)", simples))


def com_convenio(nome, prefixo="convênio"):
    """"convênio Coopera" — ou só o nome, quando ele já começa com "Convênio" (FN4: nunca
    "convênio Convênio Coopera"). O ajudante ÚNICO do servidor (o `comConvenio` da página)."""
    nome = str(nome or "").strip()
    if not nome:
        return prefixo
    return nome if ja_diz_convenio(nome) else "%s %s" % (prefixo, nome)


#: Dados de EXEMPLO da prévia (nenhum dado de associado); unidade e WhatsApp são os reais.
EXEMPLO = {
    "nome": "Maria", "pedido": "AUT/2026/00049", "tipo_pedido": "pedido de inclusão",
    "Tipo_pedido": "Pedido de inclusão", "convenio": "Convênio Exemplo",
    "prazo": "amanhã até 10h", "dependentes": "João e Ana",
    "link_pedido": "https://exemplo/adesao/r/49/…", "link_documentos": "https://exemplo/adesao/documentos/49/…",
    "faltam": "a selfie",
    "faltam_frase": "Para a aprovação, ainda faltam: a selfie. Você pode enviar pelo mesmo link.",
    "validade": "30/10/2026", "validade_documentos": "23/10",
    "dependentes_frase": "João e Ana já estão no seu %s. " % com_convenio("Convênio Exemplo"),
    "motivo": "a foto da conta de luz saiu cortada", "observacao": "Tire a foto com a conta inteira.",
    "campos": "endereço e UC",
    "codigo": "123456", "minutos": str(CODIGO_VALIDADE_MIN), "link": "https://exemplo/adesao/r/49/…",
    "link_dependentes": "https://exemplo/adesao/k/…", "cidade": "Cocal do Sul",
    # obra 2811 (D2): a prévia troca este pelo preço do convênio da unidade
    # (`_gz_adesao_valor_previa`); este só vale sem convênio, e é fictício de propósito.
    "valor_dependente": "R$ XX,XX",
    # obra 0811 (N2b): os momentos à pessoa
    "data": "09/11", "protocolo": "GES/2026/00123", "assunto": "cobrança",
    "data_resposta": "quarta-feira, 11/11", "termo": "contrato de adesão",
    "data_assinatura": "05/11/2026", "link_termo": "https://exemplo/adesao/copia/…",
}


def gz_adesao_formatar(texto, valores):
    """Troca cada `{chave}` pelo valor — o contrato de §2.6: substituição literal, como
    `str.replace`, nunca `format_map` (que aceitaria `{x.__class__}`).

    * uma passada só: o valor inserido não é relido (um nome "{link_pedido}" não vira link);
    * chave fora de `valores` fica como está (a validação ao salvar recusa o que não existe);
    * valor chamável (sem argumentos) só é avaliado se o texto usa a chave — é assim que os
      links com token nascem só quando a mensagem os leva;
    * a linha que era só uma variável vazia some (ex.: `{faltam_frase}` sem nada a pedir).
    """
    valores = valores or {}
    prontos = {}

    def valor(chave):
        if chave not in prontos:
            bruto = valores[chave]
            if callable(bruto):
                bruto = bruto()
            prontos[chave] = "" if bruto is None or bruto is False else str(bruto)
        return prontos[chave]

    def trocar(achado):
        chave = achado.group(1)
        return valor(chave) if chave in valores else achado.group(0)

    linhas = []
    for linha in (texto or "").split("\n"):
        sozinha = _LINHA_SO_VARIAVEL.match(linha)
        if sozinha and sozinha.group(1) in valores and not valor(sozinha.group(1)):
            continue
        linhas.append(_VARIAVEL.sub(trocar, linha))
    return "\n".join(linhas)


def _data_iso(valor):
    """A data "AAAA-MM-DD" (texto, que a fila guarda em JSON) de `valor` (texto ou date);
    ValueError se não é uma data."""
    if not valor:
        raise ValueError("Data obrigatória (AAAA-MM-DD).")
    data = fields.Date.to_date(valor)
    if not data:
        raise ValueError("Data inválida: %r (AAAA-MM-DD)." % (valor,))
    return fields.Date.to_string(data)


def _limpar(texto):
    """Sem espaço no fim das linhas, sem três quebras seguidas, sem sobra nas pontas."""
    texto = "\n".join(linha.rstrip() for linha in (texto or "").split("\n")).strip()
    return re.sub(r"\n{3,}", "\n\n", texto)


#: "João", "João e Ana", "João, Ana e Bia" — o de `higiene.py` (o nome antigo continua: a tela
#: final e o funil curto o importam daqui)
_juntar = juntar


def _usa_janela(momento, contexto=None):
    """O momento só sai na janela de horário local da unidade? Pelo momento (`janela`) — ou,
    1710c (FC5, N2 da reauditoria c1), porque a mensagem é de um fato AUTOMÁTICO
    (`CONTEXTO_AUTOMATICO`: o pedido parado que a rotina de 30 dias encerrou). A rotina roda de
    hora em hora, também de madrugada: o fato espera a janela; o mesmo momento disparado pela
    equipe (encerrar pelo assistente) continua saindo na hora."""
    if (contexto or {}).get(CONTEXTO_AUTOMATICO):
        return True
    return bool((MOMENTOS.get(momento) or MOMENTOS_EQUIPE.get(momento) or {}).get("janela"))


def _fora_da_janela(empresa, momento, quando=None):
    """False se `quando` (UTC; padrão: agora) está no horário do momento nesta unidade; senão, o
    próximo início dele (UTC) — o `proxima_em`. O único lugar da fila que lê o horário da unidade:
    ao associado, a janela das mensagens automáticas (`res.company._gz_adesao_fora_da_janela`);
    à EQUIPE (`MOMENTOS_EQUIPE`), também o expediente do calendário da unidade
    (`res.company._gz_adesao_fora_do_expediente`, M8 da onda c1: no sábado, fica para segunda)."""
    if momento in MOMENTOS_EQUIPE:
        return empresa._gz_adesao_fora_do_expediente(quando)
    return empresa._gz_adesao_fora_da_janela(quando)


def _variaveis(momento, tela=False):
    """As variáveis que o texto do momento aceita. Na tela, nenhuma de link: mostrar a página
    não pode gerar token. Os momentos à pessoa (obra 0811) não têm as variáveis de pedido."""
    comuns = VARIAVEIS_PESSOA if momento in MOMENTOS_PESSOA else VARIAVEIS_COMUNS
    validas = comuns + tuple(MOMENTOS[momento]["variaveis"])
    if tela:
        validas = tuple(v for v in validas if not v.startswith("link"))
    return validas


def montar_rodape(env, finalidade, unidade, numero, horario):
    """O bloco que fecha a mensagem (já com a separação), §2.9.

    Processo: "—", a frase fixa do dono e a recepção DESTA unidade (sem horário, sem os
    parênteses; sem número, só o nome). Captação: a linha de SAIR."""
    if finalidade == FINALIDADE_GERAL:
        return "\n\n" + RODAPE_CAPTACAO
    if finalidade != FINALIDADE_PROCESSO:
        raise ValueError("Finalidade desconhecida: %r (aceitas: %s, %s)."
                         % (finalidade, FINALIDADE_PROCESSO, FINALIDADE_GERAL))
    if numero:
        contato = env._("Documentos e dúvidas: recepção %(u)s, WhatsApp %(n)s", u=unidade, n=numero)
        if horario:
            contato += " (%s)" % horario
    else:
        contato = env._("Documentos e dúvidas: recepção %(u)s", u=unidade)
    return "\n\n—\n%s\n%s." % (RODAPE_PROCESSO, contato)


class GzClinicaAdesaoMensagem(models.Model):
    _name = "gz.clinica.adesao.mensagem"
    _description = "Mensagem do autoatendimento"
    _order = "company_id, id"
    _rec_name = "momento"

    company_id = fields.Many2one(
        "res.company", "Unidade", required=True, index=True,
        default=lambda self: self.env.company,
        help="A unidade que manda esta mensagem (a do convênio do pedido).")
    momento = fields.Selection(
        MOMENTOS_CONFIGURAVEIS, "Momento", required=True,
        help="Quando a mensagem sai. O gatilho é fixo; aqui se escolhe só o texto e se ela sai.")
    ativo = fields.Boolean(
        "Ligado", default=True,
        help="Desligado: nada é enviado neste momento (o envio fica registrado como "
             "'desligado'). A tela continua aparecendo.")
    texto_whatsapp = fields.Text(
        "Texto do WhatsApp",
        help="Vazio: vale o texto padrão. Use as variáveis entre chaves, como {nome}; variável "
             "que não existe neste momento é recusada ao salvar. O rodapé entra sozinho e não "
             "se edita aqui.")
    tela_titulo = fields.Char(
        "Título da tela",
        help="Só nos momentos com tela: o título que a pessoa lê no fim do formulário ou depois "
             "de assinar. Vazio: o padrão.")
    tela_texto = fields.Text(
        "Texto da tela",
        help="Só nos momentos com tela: o texto abaixo do título. Número do pedido, prazo, o que "
             "falta e os botões vêm do pedido e não se editam.")
    quando = fields.Char(
        "Quando sai", compute="_compute_quando",
        help="O gatilho deste momento, em palavras.")
    variaveis_ajuda = fields.Char(
        "Variáveis", compute="_compute_variaveis_ajuda",
        help="As variáveis que este momento aceita.")
    previa = fields.Text(
        "Prévia", compute="_compute_previa",
        help="Como fica com dados de exemplo e o rodapé REAL desta unidade.")
    personalizado = fields.Boolean(
        "Personalizado", compute="_compute_personalizado", store=False,
        help="Marcado quando algum texto difere do padrão.")

    _momento_unico = models.Constraint(
        "unique(company_id, momento)", "Esta unidade já tem este momento configurado.")

    @api.depends("momento")
    def _compute_quando(self):
        for rec in self:
            rec.quando = (MOMENTOS.get(rec.momento) or {}).get("quando") or False

    @api.depends("momento")
    def _compute_variaveis_ajuda(self):
        for rec in self:
            dados = MOMENTOS.get(rec.momento)
            if not dados:
                rec.variaveis_ajuda = False
                continue
            texto = ", ".join("{%s}" % v for v in _variaveis(rec.momento))
            if dados["obrigatorias"]:
                texto += self.env._(" — obrigatória(s): %s",
                                    ", ".join("{%s}" % v for v in dados["obrigatorias"]))
            rec.variaveis_ajuda = texto

    @api.depends("momento", "ativo", "texto_whatsapp", "tela_titulo", "tela_texto", "company_id")
    def _compute_previa(self):
        for rec in self:
            dados = MOMENTOS.get(rec.momento)
            if not dados or not rec.company_id:
                rec.previa = False
                continue
            empresa = rec.company_id.sudo()
            recepcao = empresa._gz_adesao_recepcao()
            valores = dict(EXEMPLO, unidade=recepcao["nome"],
                           whatsapp_recepcao=recepcao["numero"]
                           or self.env._("pelo telefone da unidade"),
                           valor_dependente=empresa._gz_adesao_valor_previa())
            partes = []
            if not rec.ativo:
                partes.append(self.env._("(Desligado: nada é enviado neste momento.)"))
            corpo = _limpar(gz_adesao_formatar(rec.texto_whatsapp or dados["texto"], valores))
            partes.append(corpo + empresa._gz_adesao_rodape(dados["finalidade"]))
            if rec.momento in MOMENTOS_COM_TELA:
                partes.append(self.env._(
                    "Na tela:\n%(t)s\n%(x)s",
                    t=gz_adesao_formatar(rec.tela_titulo or dados["tela_titulo"], valores),
                    x=gz_adesao_formatar(rec.tela_texto or dados["tela_texto"], valores)))
            rec.previa = "\n\n".join(partes)

    @api.depends("momento", "texto_whatsapp", "tela_titulo", "tela_texto")
    def _compute_personalizado(self):
        for rec in self:
            dados = MOMENTOS.get(rec.momento) or {}
            rec.personalizado = any(
                (rec[campo] or "").strip()
                and (rec[campo] or "").strip() != (dados.get(chave) or "").strip()
                for campo, chave in (("texto_whatsapp", "texto"), ("tela_titulo", "tela_titulo"),
                                     ("tela_texto", "tela_texto")))

    @api.constrains("texto_whatsapp", "tela_titulo", "tela_texto")
    def _check_textos(self):
        for rec in self:
            rec._gz_validar_texto()

    def _gz_validar_texto(self):
        """Variável fora do momento, link na tela, tela em momento sem tela ou obrigatória
        ausente → ValidationError. Vazio é sempre válido (vale o padrão)."""
        for rec in self:
            dados = MOMENTOS.get(rec.momento)
            if not dados:
                continue
            for campo, tela in (("texto_whatsapp", False), ("tela_titulo", True),
                                ("tela_texto", True)):
                texto = rec[campo] or ""
                if not texto.strip():
                    continue
                if tela and rec.momento not in MOMENTOS_COM_TELA:
                    raise ValidationError(self.env._(
                        "O momento \"%s\" não tem tela: deixe o título e o texto da tela em "
                        "branco.", dados["rotulo"]))
                validas = _variaveis(rec.momento, tela=tela)
                for nome in _ENTRE_CHAVES.findall(texto):
                    if nome not in validas:
                        raise ValidationError(self.env._(
                            "Este texto usa {%(x)s}, que não existe neste momento. Variáveis "
                            "válidas: %(v)s.", x=nome, v=", ".join("{%s}" % v for v in validas)))
            texto = rec.texto_whatsapp or ""
            if texto.strip():
                for obrigatoria in dados["obrigatorias"]:
                    if "{%s}" % obrigatoria not in texto:
                        raise ValidationError(self.env._("Este texto precisa ter {%s}.", obrigatoria))
        return True

    def action_restaurar_padrao(self):
        """Volta os textos ao padrão do código (o ligado/desligado fica como está)."""
        self.write({"texto_whatsapp": False, "tela_titulo": False, "tela_texto": False})
        return True

    def action_comecar_do_padrao(self):
        """Copia o texto padrão para os campos vazios, para editar a partir dele."""
        for rec in self:
            dados = MOMENTOS[rec.momento]
            vals = {}
            if not (rec.texto_whatsapp or "").strip():
                vals["texto_whatsapp"] = dados["texto"]
            if rec.momento in MOMENTOS_COM_TELA:
                if not (rec.tela_titulo or "").strip():
                    vals["tela_titulo"] = dados["tela_titulo"]
                if not (rec.tela_texto or "").strip():
                    vals["tela_texto"] = dados["tela_texto"]
            if vals:
                rec.write(vals)
        return True


class GzClinicaAdesaoEnvio(models.Model):
    _name = "gz.clinica.adesao.envio"
    _description = "Mensagem do autoatendimento (registro de envio)"
    _order = "id desc"
    _rec_name = "momento"

    adesao_id = fields.Many2one(
        "gz.clinica.adesao", "Pedido", ondelete="cascade", index=True,
        help="O pedido. Vazio só no resumo diário aos responsáveis.")
    company_id = fields.Many2one(
        "res.company", "Unidade", required=True, index=True,
        help="A unidade (a do pedido; no resumo, a do resumo).")
    momento = fields.Selection(
        MOMENTOS_TODOS, "Momento", required=True, index=True,
        help="O fato que gerou a mensagem.")
    chave = fields.Char(
        "Chave", required=True,
        help="Identifica o fato: o mesmo fato não gera duas mensagens.")
    destinatario = fields.Selection(
        [("solicitante", "Associado"), ("responsavel", "Responsável da unidade")],
        "Para", required=True, default="solicitante",
        help="Para quem vai.")
    user_id = fields.Many2one(
        "res.users", "Responsável",
        help="O responsável, quando a mensagem é para a equipe.")
    contexto = fields.Json(
        "Dados do fato",
        help="Dados do fato (motivo, observação, documentos pedidos, texto interno). Nunca link "
             "com token.")
    estado = fields.Selection(
        ESTADOS_ENVIO, "Situação", required=True, default="pendente", index=True,
        help="Pendente e Limitado: ainda vai sair. Falhou: a recepção foi avisada para ligar.")
    tentativas = fields.Integer(
        "Tentativas", help="Quantas vezes o envio foi tentado.")
    tentativas_conexao = fields.Integer(
        "Tentativas com o WhatsApp fora",
        help="Das tentativas, quantas falharam porque o WhatsApp da clínica estava desconectado ou "
             "fora do ar. Não contam para desistir: a mensagem sai quando ele volta.")
    proxima_em = fields.Datetime(
        "Próxima tentativa", index=True,
        help="Quando a rotina tenta de novo (UTC). Fora da janela da unidade, o próximo início "
             "dela.")
    enviado_em = fields.Datetime(
        "Enviado em", help="Quando o provedor aceitou a mensagem.")
    erro = fields.Char(
        "Motivo", size=200,
        help="O motivo da última falha, em palavras — ou, na mensagem cancelada, por que ela não "
             "saiu (\"Descartada: já assinou.\").")
    manual = fields.Boolean(
        "Envio manual", readonly=True,
        help="Alguém da equipe pediu este envio (Reenviar). No modo restrito do WhatsApp só o "
             "envio manual sai; a mensagem automática fica \"Não enviado (WhatsApp restrito)\".")
    destino_final = fields.Char(
        "Número (final)", size=4,
        help="Os 4 últimos dígitos do número usado. O número inteiro sai do pedido na hora do "
             "envio.")
    # Obra 0811 (N2b): as mensagens à PESSOA (protocolo, 2ª via) vão ao contato ATUAL do cadastro
    # dela, sem pedido (`MOMENTOS_PESSOA`).
    partner_id = fields.Many2one(
        "res.partner", "Pessoa", readonly=True, index="btree_not_null", ondelete="set null",
        help="Nas mensagens à pessoa (protocolo, 2ª via): quem recebe, no celular do cadastro na "
             "hora do envio.")

    _fato_unico = models.UniqueIndex(
        "(COALESCE(adesao_id, 0), company_id, chave, destinatario, COALESCE(user_id, 0))",
        "Esta mensagem já foi registrada.")

    # ── Registrar (idempotente) ─────────────────────────────────────────
    @api.model
    def _gz_achar(self, adesao_id, company_id, chave, destinatario, user_id):
        """O registro do mesmo fato (os campos do índice único), se já existe."""
        return self.sudo().search([
            ("adesao_id", "=", adesao_id or False), ("company_id", "=", company_id),
            ("chave", "=", chave), ("destinatario", "=", destinatario),
            ("user_id", "=", user_id or False)], limit=1)

    @api.model
    def _gz_contexto_seguro(self, contexto):
        """Cópia do `contexto`, recusando (ValueError) link de acesso e chave de link/token: o
        link é gerado no envio e nunca fica gravado na fila (R2)."""
        contexto = dict(contexto or {})

        def conferir(chave, valor):
            nome = str(chave).lower()
            if "token" in nome or nome.startswith("link"):
                raise ValueError("Dados do fato com %r: link e token nunca entram na fila (são "
                                 "gerados na hora do envio)." % chave)
            if isinstance(valor, dict):
                for sub, item in valor.items():
                    conferir(sub, item)
            elif isinstance(valor, (list, tuple)):
                for item in valor:
                    conferir(chave, item)
            elif isinstance(valor, str) and _LINK_DE_ACESSO.search(valor):
                raise ValueError("Dados do fato (%s) com link de acesso: o link com token nunca "
                                 "entra na fila (é gerado na hora do envio)." % chave)

        for chave, valor in contexto.items():
            conferir(chave, valor)
        return contexto

    @api.model
    def _gz_enfileirar(self, company, momento, chave, destinatario="solicitante", adesao=None,
                       user=None, contexto=None, imediato=False, manual=False, pessoa=None):
        """Registra o fato na fila e devolve o envio — o mesmo, se o fato já foi registrado.

        Procura antes; cria sob savepoint; a violação do índice único (o mesmo fato gravado ao
        mesmo tempo por outra transação) é ignorada e vale o registro que já existe. Momento
        desligado na unidade: o envio nasce "desligado" (registrado, nada sai). Com janela e sem
        `imediato`, `proxima_em` é o próximo início da janela local da unidade. Não envia: chama
        a rotina.

        Obra 0811: o momento à PESSOA (`MOMENTOS_PESSOA`) exige `pessoa` (res.partner) e nasce
        SEM pedido — o destino é o celular do cadastro dela na hora do envio."""
        if momento not in _ROTULOS:
            raise ValueError("Momento desconhecido: %r." % momento)
        if (MOMENTOS.get(momento) or {}).get("sincrono"):
            raise ValueError("O momento %s sai na hora (código ou convite) e nunca entra na fila."
                             % momento)
        equipe = momento in MOMENTOS_EQUIPE
        da_pessoa = momento in MOMENTOS_PESSOA
        if equipe != (destinatario == "responsavel"):
            raise ValueError("O momento %s não é para %s." % (momento, destinatario))
        if equipe and not user:
            raise ValueError("Mensagem à equipe precisa do responsável (user).")
        if da_pessoa and (not pessoa or len(pessoa) != 1 or adesao):
            raise ValueError("O momento %s é para uma pessoa (pessoa), sem pedido." % momento)
        if not equipe and not da_pessoa and not adesao:
            raise ValueError("Mensagem ao associado precisa do pedido (adesao).")
        adesao = adesao.sudo() if adesao else self.env["gz.clinica.adesao"].sudo()
        empresa = company or (adesao and adesao._gz_empresa())
        if not empresa:
            raise ValueError("A mensagem precisa da unidade (company).")
        contexto = self._gz_contexto_seguro(contexto)
        if imediato:
            contexto["imediato"] = True
        agora = fields.Datetime.now()
        if da_pessoa:
            # revisão do N2b (Menor 7): sem pedido, o índice único não separa as pessoas — a
            # pessoa entra na chave (a mesma chave de duas pessoas não devolve o envio da outra)
            chave = "%s@%s" % (chave, pessoa.id)
        chaves = {"adesao_id": adesao.id or False, "company_id": empresa.id, "chave": chave,
                  "destinatario": destinatario, "user_id": user.id if user else False}
        existente = self._gz_achar(**chaves)
        if existente and manual and existente.estado == "restrito":
            # FW1: o envio pedido à mão (o mesmo fato que o modo restrito reteve) sai como manual.
            existente._gz_reabrir_como_manual()
        if existente:
            if imediato and existente.estado in ESTADOS_ENVIO_ABERTOS:
                # FN5: a linha pode estar com a rotina — nunca disputa nem derruba quem chamou.
                travou, furou = existente._gz_mexer_sem_disputa(
                    lambda envio: envio._gz_furar_espera())
                if not travou:
                    existente._gz_depois_do_commit(imediato=True)
                elif furou:
                    existente._gz_chamar_rotina()
            return existente
        estado = "pendente"
        if not equipe and not empresa._gz_adesao_mensagem(momento)["ativo"]:
            estado = "desligado"
        # FW1: só o envio pedido por alguém da equipe (Reenviar, Enviar) é manual — pelo ARGUMENTO
        # do código do servidor, nunca pelo contexto (que o cliente forja e que vazaria para os
        # avisos automáticos disparados na mesma chamada).
        manual = bool(manual)
        if estado == "pendente" and not manual and modo_restrito(self.env):
            # Modo restrito: registrada (o mesmo fato não gera outra) e encerrada já — nada sai,
            # nem depois, ao voltar ao Normal.
            estado = "restrito"
        proxima = agora
        if not imediato and _usa_janela(momento, contexto):
            proxima = _fora_da_janela(empresa, momento, agora) or agora
        if not imediato and not equipe and adesao:
            # FN3: a pessoa ainda está na página para terminar este passo — a mensagem espera.
            espera = adesao._gz_espera_na_pagina(momento, agora)
            if espera and espera > proxima:
                proxima = espera
        vals = dict(chaves, momento=momento, contexto=contexto or False, estado=estado,
                    proxima_em=proxima if estado == "pendente" else False, manual=manual,
                    partner_id=pessoa.id if da_pessoa else False)
        if estado == "restrito":
            vals["erro"] = MOTIVO_RESTRITO
        try:
            with self.env.cr.savepoint():
                envio = self.sudo().create(vals)
        except pg_errors.UniqueViolation:
            # O mesmo fato, gravado ao mesmo tempo por outra transação: vale o registro dela
            # (que pode nem estar visível nesta transação — então não há o que devolver).
            return self._gz_achar(**chaves)
        if envio.estado == "pendente" and envio.proxima_em <= agora:
            envio._gz_chamar_rotina()
        return envio

    def _gz_reabrir_como_manual(self):
        """FW1: a mensagem que o modo restrito reteve volta à fila como envio MANUAL (pedido
        explícito da equipe, pelo servidor) — sai agora, também no restrito."""
        for envio in self.sudo().filtered(lambda e: e.estado == "restrito"):
            envio.write({"manual": True, "estado": "pendente", "erro": False,
                         "proxima_em": fields.Datetime.now()})
            envio._gz_chamar_rotina()
        return True

    def _gz_chamar_rotina(self, quando=None):
        """A rotina da fila roda logo — ou em `quando` (mantém o xmlid antigo: os `_trigger()` de
        antes valem)."""
        rotina = self.env.ref("gz_clinica_adesao.cron_gz_clinica_adesao_avisos",
                              raise_if_not_found=False)
        if rotina:
            rotina.sudo()._trigger(quando)

    # ── Despachar ───────────────────────────────────────────────────────
    @api.model
    def _gz_processar(self, limite=200):
        """Tenta os envios vencidos (pendentes e limitados), no máximo `limite`, por unidade.

        Cada um isolado: savepoint por item (um que estoura não para os demais e fica com a
        tentativa registrada) e, dentro da rotina, commit a cada item
        (`ir.cron._commit_progress(1)`, só com `cron_id` no contexto): um erro adiante nunca
        desfaz — nem reenvia — o que já saiu.

        WhatsApp da clínica fora (onda c1, A3): com o WhatsApp marcado como desconectado
        (`wl.conexao`, pelo webhook ou pela própria fila), a rodada é uma SONDA — só a primeira
        mensagem que chega ao provedor; o resto espera sem gastar tentativas. Se a sonda sai, o
        WhatsApp voltou: o gancho retoma a fila e a rodada segue. Conectado, duas falhas de
        conexão seguidas (ou a mesma mensagem duas vezes) marcam o WhatsApp como desconectado e
        param a rodada — sem isso, com o provedor sem responder, cada mensagem esperaria o tempo
        esgotado do provedor."""
        Conexao = self.env["wl.conexao"].sudo()
        sonda = Conexao._wl_desconectado()
        agora = fields.Datetime.now()
        if sonda:
            # A queda que já dura `CONEXAO_AVISO_MINUTOS`: agora sim, o admin fica sabendo (1710c).
            self._gz_conexao_aviso_talvez(agora)
        # A consulta é SQL (por causa do SKIP LOCKED): o que o ORM ainda não gravou — um aviso
        # imediato que antecipou `proxima_em`, por exemplo — precisa ir antes ao banco.
        self.env["gz.clinica.adesao.envio"].flush_model()
        na_rotina = bool(self.env.context.get("cron_id"))
        lote = """
            SELECT id FROM gz_clinica_adesao_envio
             WHERE estado IN %s AND (proxima_em IS NULL OR proxima_em <= %s)
             ORDER BY company_id, proxima_em NULLS FIRST, id
             LIMIT %s
               FOR UPDATE SKIP LOCKED"""
        parametros = (ESTADOS_ENVIO_ABERTOS, agora, limite)
        linhas = self._gz_travar_linhas(lote, parametros)
        if linhas is None and na_rotina:
            # FN5: uma linha foi gravada por um fato (a assinatura) depois do início desta
            # transação. Com um commit a rotina enxerga o banco de agora e trava de novo.
            self.env["ir.cron"]._commit_progress(0)
            linhas = self._gz_travar_linhas(lote, parametros)
        if linhas is None:
            return 0                     # fica para a próxima rodada (a cada 5 min, ou o gatilho)
        envios = self.sudo().browse([linha[0] for linha in linhas])
        feitos = 0
        seguidas = 0
        parar = False
        for empresa in envios.company_id:
            if parar:
                break
            for envio in envios.filtered(lambda e, emp=empresa: e.company_id == emp):
                # Depois de um commit as travas se soltam: confere de novo, item a item.
                if not self._gz_travar_linhas("""
                    SELECT id FROM gz_clinica_adesao_envio
                     WHERE id = %s AND estado IN %s FOR UPDATE SKIP LOCKED""",
                                              (envio.id, ESTADOS_ENVIO_ABERTOS)):
                    continue
                envio.invalidate_recordset()
                antes = (envio.tentativas, envio.tentativas_conexao)
                item = envio.with_company(empresa).with_context(gz_conexao_seguidas=seguidas)
                try:
                    with self.env.cr.savepoint():
                        preparo = item._gz_preparar_envio()
                    if isinstance(preparo, dict) and na_rotina:
                        # N6-I1 (2110b): o que o texto gravou no pedido (o link pessoal) vai ao
                        # banco ANTES da chamada ao provedor — a linha do pedido fica livre para a
                        # pessoa enquanto o WhatsApp responde (até 30 s).
                        preparo = item._gz_reservar_e_soltar_o_pedido(preparo)
                    if isinstance(preparo, dict):
                        with self.env.cr.savepoint():
                            resultado = item._gz_mandar(preparo, registrar=not na_rotina)
                        if na_rotina:
                            item._gz_registrar_sem_disputa(resultado)
                except Exception as erro:  # noqa: BLE001 — isolado pelo savepoint
                    _logger.exception("GZ autoatendimento: o envio %s (%s) não pôde ser processado",
                                      envio.id, envio.momento)
                    with self.env.cr.savepoint():
                        envio._gz_resultado({"status": "failed", "error": str(erro),
                                             "interno": True})
                feitos += 1
                tentou = envio.tentativas > antes[0]
                if envio.tentativas_conexao > antes[1]:
                    # Falhou porque o WhatsApp da clínica não respondeu (`_gz_resultado` já marcou
                    # o desconectado, se for o caso): com ele fora, a rodada para aqui.
                    seguidas += 1
                    parar = Conexao._wl_desconectado()
                elif tentou:
                    seguidas = 0
                if na_rotina:
                    self.env["ir.cron"]._commit_progress(1)
                if sonda and tentou:
                    parar = True          # a sonda é uma só por rodada
                if parar:
                    break
        if sonda and not Conexao._wl_desconectado() and feitos < limite:
            # A sonda saiu: o WhatsApp voltou e o gancho já retomou a fila — segue a rodada.
            feitos += self._gz_processar(limite=limite - feitos)
        return feitos

    # ── FN5 (2110b): a linha da fila sem disputa entre a rotina e o fato ──
    @api.model
    def _gz_travar_linhas(self, consulta, parametros):
        """As linhas de `consulta` (um SELECT … FOR UPDATE SKIP LOCKED), num savepoint — ou None
        se o PostgreSQL recusa porque outra transação gravou uma delas depois do início desta
        (REPEATABLE READ: "could not serialize access"). A recusa desfaz só o savepoint e não vai
        para o log como erro de consulta. O que o ORM ainda não gravou vai ANTES, fora do
        savepoint: um erro ali é de quem chamou e segue para ele (nunca é engolido aqui)."""
        self.env.cr.flush()
        try:
            with self.env.cr.savepoint(flush=False):
                self.env.cr.execute(consulta, parametros, log_exceptions=False)
                return self.env.cr.fetchall()
        except CONCORRENCIA as erro:
            _logger.info("GZ autoatendimento: fila em disputa (%s); fica para depois",
                         type(erro).__name__)
            return None

    def _gz_mexer_sem_disputa(self, acao):
        """FN5: `acao(envio)` com a linha deste envio travada SEM esperar, num savepoint próprio —
        o que um fato (assinar, escolher na T6, mandar ou capturar as fotos) faz na fila nunca
        espera a rotina nem derruba a transação de quem chamou.

        Devolve (travou, o que `acao` devolveu). `travou` é False quando a rotina está com a linha
        (no meio do envio) ou a gravou depois do início desta transação: nada foi feito e quem
        chamou deixa para depois do commit (`_gz_depois_do_commit`). Outro erro também só desfaz
        o savepoint (e vai para o log): a rotina reconfere a mensagem no envio
        (`_gz_por_que_nao_vale`, `_gz_espera_na_pagina`)."""
        self.ensure_one()
        # O pendente de quem chamou (o próprio fato) vai antes, fora do savepoint: se falhar, o
        # erro é dele e segue para ele (a RPC repete) — nunca é engolido aqui.
        self.env.cr.flush()
        try:
            with self.env.cr.savepoint():
                if not self._gz_travar_linhas(
                        "SELECT id FROM gz_clinica_adesao_envio WHERE id = %s "
                        "FOR UPDATE SKIP LOCKED", (self.id,)):
                    return False, False
                self.invalidate_recordset()
                return True, acao(self.sudo())     # a saída do savepoint grava (flush) aqui dentro
        except CONCORRENCIA:
            return False, False
        except Exception:  # noqa: BLE001 — a fila nunca derruba o fato (FN5)
            _logger.exception("GZ autoatendimento: o envio %s não pôde ser reconferido no fato; "
                              "a rotina reconfere no envio", self.id)
            return True, False

    def _gz_furar_espera(self):
        """O envio sai já (reenvio, cópia): sem a espera da página e sem a janela."""
        self.ensure_one()
        if self.estado not in ESTADOS_ENVIO_ABERTOS:
            return False
        self.write({"proxima_em": fields.Datetime.now(),
                    "contexto": dict(self.contexto or {}, imediato=True)})
        return True

    def _gz_reconferir_no_fato(self, agora=None):
        """O fato aconteceu (FN3): descarta este envio se ele não vale mais, com o motivo, ou o
        solta se esperava a pessoa na página e não espera mais. "descartada", "solta" ou False.
        Chamado com a linha travada (`_gz_mexer_sem_disputa`)."""
        self.ensure_one()
        envio = self.sudo()
        agora = agora or fields.Datetime.now()
        if envio.estado not in ESTADOS_ENVIO_ABERTOS:
            return False
        motivo = envio._gz_por_que_nao_vale()
        if motivo:
            envio._gz_descartar(motivo)
            return "descartada"
        if envio.momento in ESPERA_NA_PAGINA and envio.adesao_id and envio.proxima_em \
                and envio.proxima_em > agora and not envio._gz_imediato() \
                and not envio.adesao_id._gz_espera_na_pagina(envio.momento, agora,
                                                             registrada_em=envio.create_date):
            envio.proxima_em = envio._gz_proxima(agora)
            return "solta"
        return False

    def _gz_reconferir_envios(self, depois_do_commit=False):
        """Reconfere estes envios (`_gz_reconferir_no_fato`), cada um sem disputa com a rotina.
        O que a rotina segura fica para depois do commit — e, na passada de depois do commit,
        para a reconferência do envio (sem outra volta: a rotina pode estar mandando)."""
        agora = fields.Datetime.now()
        soltas = disputadas = self.browse()
        for envio in self.sudo():
            travou, feito = envio._gz_mexer_sem_disputa(
                lambda e: e._gz_reconferir_no_fato(agora))
            if not travou:
                disputadas |= envio
            elif feito == "solta":
                soltas |= envio
        if disputadas and not depois_do_commit:
            disputadas._gz_depois_do_commit()
        elif disputadas:
            _logger.info("GZ autoatendimento: envio(s) %s com a rotina também depois do commit; "
                         "ela reconfere no envio", disputadas.ids)
        if soltas.filtered(lambda e: e.proxima_em and e.proxima_em <= agora):
            soltas[:1]._gz_chamar_rotina()
        return soltas

    def _gz_depois_do_commit(self, imediato=False):
        """Estes envios estavam com a rotina no fato: refeitos DEPOIS do commit de quem chamou
        (`cr.postcommit`), num cursor próprio e com o erro só no log. Um rollback de quem chamou
        descarta isto também (o Odoo limpa o `postcommit`)."""
        if not self:
            return
        cr = self.env.cr
        dados = cr.postcommit.data.get(DEPOIS_DO_COMMIT)
        if dados is None:
            dados = cr.postcommit.data[DEPOIS_DO_COMMIT] = {"reconferir": set(), "imediato": set()}
            registry = self.env.registry
            cr.postcommit.add(lambda: _gz_reconferir_depois_do_commit(registry, dados))
        dados["imediato" if imediato else "reconferir"].update(self.ids)

    def _gz_imediato(self):
        self.ensure_one()
        return bool((self.contexto or {}).get("imediato"))

    def _gz_rotulo(self):
        self.ensure_one()
        return _ROTULOS.get(self.momento, self.momento)

    def _gz_destino(self):
        """O número na hora do envio: o do pedido (`_gz_destino_whatsapp`), o do responsável ou,
        na mensagem à pessoa (obra 0811), o celular do cadastro dela — nunca o marcado como
        errado (item 13)."""
        self.ensure_one()
        if self.destinatario == "responsavel":
            return self.user_id.sudo().partner_id.phone or False
        if self.momento in MOMENTOS_PESSOA:
            # só CELULAR (re-revisão do N2b): com fixo no cadastro, nada sai — e o texto (com o
            # link da cópia) nem é montado
            pessoa = self.partner_id.sudo()
            if not pessoa or not celular_do_cadastro(pessoa.phone) \
                    or pessoa._gz_adesao_numero_errado():
                return False
            return pessoa.phone
        return self.adesao_id._gz_destino_whatsapp() if self.adesao_id else False

    def _gz_texto(self):
        """O texto, montado AGORA (links gerados na hora), com o rodapé da unidade."""
        self.ensure_one()
        contexto = {k: v for k, v in (self.contexto or {}).items() if k != "imediato"}
        if self.momento in MOMENTOS_PESSOA:
            return self.env["gz.clinica.adesao"].with_company(self.company_id)\
                ._gz_mensagem_texto_pessoa(self.momento, self.partner_id, self.company_id,
                                           contexto, envio=self)
        pedido = self.adesao_id.with_company(self.company_id)
        return pedido._gz_mensagem_texto(self.momento, contexto)

    def _gz_enviar(self):
        """Tenta UMA vez. Só a rotina chama (nunca a requisição de quem disparou o fato).

        Numa transação só (fora da rotina com commit; a rotina usa as partes:
        `_gz_preparar_envio` → `_gz_reservar_e_soltar_o_pedido` → `_gz_mandar`)."""
        preparo = self._gz_preparar_envio()
        if not isinstance(preparo, dict):
            return preparo
        return self._gz_mandar(preparo)["enviado"]

    def _gz_preparar_envio(self):
        """As conferências do envio e o texto, montado agora. Devolve o que mandar
        ({"destino", "texto", "argumentos"}) ou, quando não há o que mandar agora (descartada,
        desligada, esperando, sem número), o resultado (bool) — já gravado no envio."""
        self.ensure_one()
        envio = self.sudo()
        if envio.estado not in ESTADOS_ENVIO_ABERTOS:
            return False
        empresa = envio.company_id
        motivo = envio._gz_por_que_nao_vale()
        if motivo:
            envio._gz_descartar(motivo)
            return False
        if envio.destinatario == "solicitante" and not empresa._gz_adesao_mensagem(envio.momento)["ativo"]:
            envio.write({"estado": "desligado", "proxima_em": False})
            return False
        if not envio.manual and modo_restrito(self.env):
            # FW1: registrada antes do modo restrito e vencida agora — encerrada, sem chegar ao
            # provedor e sem gastar o teto.
            envio.write({"estado": "restrito", "proxima_em": False, "erro": MOTIVO_RESTRITO})
            return False
        if envio.destinatario == "solicitante" and envio.adesao_id and not envio._gz_imediato():
            # FN3: reconferido AGORA — a pessoa ainda pode terminar o passo na página?
            espera = envio.adesao_id._gz_espera_na_pagina(envio.momento,
                                                          registrada_em=envio.create_date)
            if espera:
                envio.proxima_em = espera
                return False
        if _usa_janela(envio.momento, envio.contexto) and not envio._gz_imediato():
            inicio = _fora_da_janela(empresa, envio.momento)
            if inicio:
                envio.proxima_em = inicio
                return False
        if envio.adesao_id and not envio._gz_travar_linhas(
                "SELECT id FROM gz_clinica_adesao WHERE id = %s FOR NO KEY UPDATE SKIP LOCKED",
                (envio.adesao_id.id,)):
            # FN5: o texto grava o pedido (o link pessoal nasce no envio, `acompanhar_tokens`) e a
            # pessoa está gravando o pedido AGORA (assinando, mandando as fotos) — ou gravou depois
            # do início desta transação. A rotina não disputa a linha: a mensagem espera 1 minuto,
            # sem gastar tentativa, e é reconferida com o pedido de depois.
            envio.proxima_em = fields.Datetime.now() + timedelta(minutes=ESPERA_PEDIDO_EM_USO_MIN)
            envio._gz_chamar_rotina(envio.proxima_em)
            return False
        destino = envio._gz_destino()
        if not destino:
            return envio._gz_resultado({"status": "sem_destino"})
        texto = envio._gz_texto()
        argumentos = {"source": "%s_%s" % (FONTE_FILA, envio.momento)}
        if envio.manual:
            argumentos["manual"] = True         # FW1: o Reenviar da equipe sai no modo restrito
        if envio.destinatario == "solicitante" \
                and MOMENTOS[envio.momento]["finalidade"] == FINALIDADE_PROCESSO:
            argumentos["finalidade"] = FINALIDADE_PROCESSO
        return {"destino": destino, "texto": texto, "argumentos": argumentos}

    def _gz_reservar_e_soltar_o_pedido(self, preparo):
        """N6-I1 (2110b), só na rotina (que pode fazer commit): o envio fica RESERVADO
        (`proxima_em` = agora + `RESERVA_ENVIO_MIN`), e o commit grava o que o texto gravou no
        pedido (o link pessoal, o token da cópia do termo) e SOLTA a linha do pedido antes da
        chamada ao provedor. Depois do commit a rotina trava de novo SÓ a linha do envio, e só se
        ela continua como foi reservada: um fato da pessoa que a descartou ou soltou nesse
        intervalo vale (nada sai agora; a rodada seguinte reconfere e manda o texto de então).
        Nunca duas: a reserva tira o envio da consulta da rotina, e a linha fica travada até o
        resultado. Devolve `preparo`, ou None quando não pegou o envio de volta."""
        self.ensure_one()
        envio = self.sudo()
        reserva = fields.Datetime.now() + timedelta(minutes=RESERVA_ENVIO_MIN)
        envio.write({"proxima_em": reserva})
        Cron = self.env["ir.cron"]
        Cron._commit_progress(0)                 # o pedido e a reserva no banco; travas soltas
        for volta in range(VOLTAS_SEM_DISPUTA):
            if volta:
                time.sleep(PAUSA_SEM_DISPUTA)
            linhas = self._gz_travar_linhas("""
                SELECT id FROM gz_clinica_adesao_envio
                 WHERE id = %s AND estado IN %s AND proxima_em = %s
                   FOR UPDATE SKIP LOCKED""", (envio.id, ESTADOS_ENVIO_ABERTOS, reserva))
            if linhas:
                envio.invalidate_recordset()
                return preparo
            if linhas is None:
                Cron._commit_progress(0)          # gravada depois do início desta transação
                continue
            # vazio: travada por um fato agora, ou já mudou (descartada, solta, reconferida)
            self.env.cr.execute("SELECT estado, proxima_em FROM gz_clinica_adesao_envio "
                                "WHERE id = %s", (envio.id,))
            atual = self.env.cr.fetchone()
            if not atual or atual[0] not in ESTADOS_ENVIO_ABERTOS or atual[1] != reserva:
                envio.invalidate_recordset()
                return None                       # o fato decidiu: a rodada seguinte reconfere
            Cron._commit_progress(0)
        envio.invalidate_recordset()
        _logger.info("GZ autoatendimento: o envio %s ficou com um fato da pessoa; sai depois da "
                     "reserva", envio.id)
        return None

    def _gz_mandar(self, preparo, registrar=True):
        """A chamada ao provedor e o resultado no envio. `registrar=False` (a rotina): a linha no
        chatter do pedido fica para `_gz_registrar_sem_disputa`, depois do commit do resultado.
        Devolve o `resultado` do provedor (com `"enviado"`: a mensagem saiu)."""
        self.ensure_one()
        envio = self.sudo()
        from odoo.addons.whatsapp_mkt.models.wl_provider import send_text_safe
        try:
            with self.env.cr.savepoint():
                resultado = send_text_safe(self.env, preparo["destino"], preparo["texto"],
                                           **preparo["argumentos"])
        except Exception as erro:  # noqa: BLE001 — vira tentativa falha, isolada pelo savepoint
            _logger.warning("GZ autoatendimento: o WhatsApp do envio %s falhou: %s", envio.id, erro)
            resultado = {"status": "failed", "error": str(erro)}
        resultado = dict(resultado or {})
        resultado["enviado"] = envio._gz_resultado(resultado, preparo["destino"],
                                                   registrar=registrar)
        if resultado["enviado"] and envio.momento == "segunda_via":
            # a cópia do termo vale só agora que a mensagem saiu (copia_termo.py)
            self.env["gz.clinica.adesao.copia"]._gz_ativar(envio)
        return resultado

    def _gz_registrar_sem_disputa(self, resultado):
        """N6-I1: na rotina, o resultado do envio vai ao banco (commit) ANTES de gravar no pedido
        (a linha no chatter, o aviso de não entregue): um fato da pessoa no mesmo pedido nunca
        desfaz o registro de uma mensagem que já saiu (seria mandada de novo). Gravar no pedido
        espera a pessoa só o tempo do fato dela; uma recusa de concorrência tenta de novo com o
        banco de agora (`VOLTAS_SEM_DISPUTA`); não dando, vai ao log."""
        self.ensure_one()
        envio = self.sudo()
        if envio.estado in ("enviado", "falhou") and not envio.adesao_id and envio.partner_id:
            return envio._gz_registrar_na_pessoa()     # obra 0811: sem pedido a disputar
        if envio.estado not in ("enviado", "falhou") or not envio.adesao_id:
            return False
        Cron = self.env["ir.cron"]
        Cron._commit_progress(0)
        for volta in range(VOLTAS_SEM_DISPUTA):
            try:
                with self.env.cr.savepoint():
                    envio._gz_registrar_no_pedido(resultado)
                return True
            except CONCORRENCIA:
                envio.invalidate_recordset()
                Cron._commit_progress(0)
                time.sleep(PAUSA_SEM_DISPUTA * (volta + 1))
            except Exception:  # noqa: BLE001 — a mensagem já saiu: o registro não a desfaz
                _logger.exception("GZ autoatendimento: o envio %s saiu, mas o registro no pedido "
                                  "falhou", envio.id)
                return False
        _logger.warning("GZ autoatendimento: o envio %s (%s) saiu, mas o registro no pedido %s "
                        "ficou em disputa", envio.id, envio.momento, envio.adesao_id.name)
        return False

    def _gz_proxima(self, quando):
        """`quando`, ou o próximo início da janela da unidade se cair fora dela."""
        self.ensure_one()
        if _usa_janela(self.momento, self.contexto) and not self._gz_imediato():
            return _fora_da_janela(self.company_id, self.momento, quando) or quando
        return quando

    def _gz_resultado(self, resultado, destino=None, registrar=True):
        """Aplica o retorno de `send_text_safe` (§2.5): `sent` → enviado; `rate_limited` →
        limitado, +15 min, até 12 tentativas; `failed` → +5, +15, +60 min; `opted_out` →
        bloqueado; `skipped_test` → teste; sem número → falhou. Falha definitiva de mensagem ao
        associado: `aviso_falhou`, atividade "Ligar" e notificação aos responsáveis.

        Onda c1 (A3, M10): o `failed` tem motivo (`classificar_falha`). Número sem WhatsApp →
        "não entregue" na hora. WhatsApp da clínica fora → nunca "não entregue": espera (+5, +15,
        +60, +60… min), conta à parte (`tentativas_conexao`, que não gasta as tentativas) e, na
        2ª falha seguida, marca o WhatsApp como desconectado (`wl.conexao`: pausa e aviso ao
        admin). O motivo fica em palavras, sem o JSON do provedor. A mensagem que sai com o
        WhatsApp marcado como desconectado mostra que ele voltou (o gancho retoma a fila)."""
        self.ensure_one()
        envio = self.sudo()
        resultado = resultado or {}
        status = resultado.get("status") or "failed"
        agora = fields.Datetime.now()
        tentativas = envio.tentativas + 1
        vals = {"tentativas": tentativas}
        digitos = re.sub(r"\D", "", destino or "")
        if digitos:
            vals["destino_final"] = digitos[-4:]
        #: tentativas que contam para desistir (as do WhatsApp fora não contam)
        contam = tentativas - envio.tentativas_conexao
        conexao_caiu = False
        if status == "sent":
            vals.update(estado="enviado", enviado_em=agora, erro=False, proxima_em=False)
        elif status == STATUS_RESTRITO:
            # FW1: o modo restrito reteve (final; não volta à fila).
            vals.update(estado="restrito", proxima_em=False, erro=MOTIVO_RESTRITO)
        elif status == "opted_out":
            vals.update(estado="bloqueado", proxima_em=False, erro=self.env._(
                "O número pediu para sair das mensagens (SAIR/PARAR)."))
        elif status == "skipped_test":
            vals.update(estado="teste", proxima_em=False, erro=self.env._(
                "Modo teste do WhatsApp sem número de teste: nada saiu."))
        elif status == "sem_destino":
            vals.update(estado="falhou", proxima_em=False, erro=self.env._(
                "O responsável não tem celular no contato.") if envio.destinatario == "responsavel"
                else self.env._("O cadastro não tem celular para o WhatsApp.") if envio.partner_id
                else self.env._("O pedido não tem celular para o WhatsApp."))
        elif status == "rate_limited":
            if contam >= LIMITADO_TENTATIVAS_MAX:
                vals.update(estado="falhou", proxima_em=False, erro=self.env._(
                    "O limite de mensagens por hora esteve cheio em %s tentativas seguidas.",
                    tentativas))
            else:
                vals.update(estado="limitado", erro=self.env._(
                    "Limite de mensagens da hora cheio: nova tentativa em %s minutos.",
                    LIMITADO_INTERVALO_MIN))
                vals["proxima_em"] = envio._gz_proxima(
                    agora + timedelta(minutes=LIMITADO_INTERVALO_MIN))
        else:
            bruto = (resultado.get("error") or "").strip()
            causa = FALHA_OUTRA if resultado.get("interno") else classificar_falha(bruto)
            if causa == FALHA_SEM_WHATSAPP:
                # Tentar de novo não adianta (M10): "não entregue" já, e a equipe liga.
                vals.update(estado="falhou", proxima_em=False,
                            erro=falha_em_palavras(self.env, bruto))
            elif causa == FALHA_CONEXAO:
                vezes = envio.tentativas_conexao + 1
                espera = FALHOU_INTERVALOS_MIN[min(vezes, len(FALHOU_INTERVALOS_MIN)) - 1]
                vals.update(estado="pendente", tentativas_conexao=vezes, erro=self.env._(
                    "WhatsApp da clínica desconectado ou fora do ar (%s): a mensagem sai sozinha "
                    "quando ele voltar.", falha_detalhe(self.env, bruto))[:200])
                vals["proxima_em"] = envio._gz_proxima(agora + timedelta(minutes=espera))
                seguidas = (self.env.context.get("gz_conexao_seguidas") or 0) + 1
                conexao_caiu = (seguidas >= CONEXAO_SEGUIDAS_NA_RODADA
                                or vezes >= CONEXAO_FALHAS_PARA_PAUSAR)
            else:
                motivo = envio._gz_erro_outro(bruto, interno=bool(resultado.get("interno")))
                if contam <= len(FALHOU_INTERVALOS_MIN):
                    vals.update(estado="pendente", erro=motivo)
                    vals["proxima_em"] = envio._gz_proxima(
                        agora + timedelta(minutes=FALHOU_INTERVALOS_MIN[contam - 1]))
                else:
                    vals.update(estado="falhou", proxima_em=False, erro=motivo)
            if not resultado.get("interno"):
                _logger.info("GZ autoatendimento: o WhatsApp do envio %s (%s) falhou (%s): %s",
                             envio.id, envio.momento, causa, bruto[:120])
        envio.write(vals)
        Conexao = self.env["wl.conexao"].sudo()
        if conexao_caiu:
            Conexao._wl_conexao_registrar(False, self.env._(
                "as mensagens do autoatendimento não saem (%s)",
                falha_detalhe(self.env, (resultado.get("error") or ""))), origem="envio")
        elif status == "sent" and Conexao._wl_desconectado():
            Conexao._wl_conexao_registrar(True, self.env._(
                "uma mensagem do autoatendimento saiu"), origem="envio")
        if registrar and envio.estado in ("enviado", "falhou") and envio.adesao_id:
            envio._gz_registrar_no_pedido(resultado)
        elif registrar and envio.estado in ("enviado", "falhou") and envio.partner_id:
            envio._gz_registrar_na_pessoa()
        return envio.estado == "enviado"

    def _gz_registrar_na_pessoa(self):
        """Obra 0811: a mensagem à pessoa (protocolo, 2ª via) entregue ou que não chegou fica no
        histórico do cadastro dela — só o rótulo (sem o texto, sem link e sem dígito do número:
        revisão do N2b, Menor 4; CD-2)."""
        self.ensure_one()
        pessoa = self.partner_id.sudo()
        if self.estado == "enviado":
            corpo = self.env._("WhatsApp: %s — enviado.", self._gz_rotulo())
        else:
            corpo = self.env._("WhatsApp não entregue: %(m)s — %(e)s",
                               m=self._gz_rotulo(), e=self.erro or "")
        pessoa.message_post(body=corpo, message_type="notification", subtype_xmlid="mail.mt_note",
                            author_id=self.env.ref("base.partner_root").id)
        return True

    def _gz_erro_outro(self, bruto, interno=False):
        """O motivo, em palavras, de uma falha que não é do número nem da conexão: a frase e, entre
        parênteses, o começo do erro sem o JSON do provedor."""
        detalhe = re.split(r"[{\[]", bruto or "", maxsplit=1)[0].strip().rstrip(":").strip()
        if interno:
            frase = self.env._("A mensagem não pôde ser montada")
        else:
            frase = falha_em_palavras(self.env, bruto).rstrip(".")
        texto = "%s (%s)." % (frase, detalhe[:120]) if detalhe else frase + "."
        return texto[:200]

    def _gz_registrar_no_pedido(self, resultado):
        """Uma linha no chatter por mensagem ENTREGUE ou DEFINITIVAMENTE falhada (nunca por
        tentativa). Falha ao associado: avisa a equipe para ligar.

        Onda c1: a mensagem ao associado ENTREGUE depois de uma que não chegou mostra que o
        WhatsApp chega à família — o aviso de não entregue sai e as tarefas "Ligar" se fecham
        (B1). A falha que é do NÚMERO (sem WhatsApp, sem celular) também manda o WhatsApp
        "ligar para a família" aos responsáveis (`resp_ligar`, B3). A mensagem de um fato
        automático (`CONTEXTO_AUTOMATICO`: o pedido parado que se encerrou sozinho) não pede
        ligação: só a linha no chatter."""
        self.ensure_one()
        pedido = self.adesao_id.sudo()
        raiz = self.env.ref("base.partner_root").id
        if self.destinatario == "responsavel":
            corpo = (self.env._("WhatsApp à equipe (%(u)s): %(m)s — enviado.",
                                u=self.user_id.name, m=self._gz_rotulo())
                     if self.estado == "enviado" else
                     self.env._("WhatsApp à equipe (%(u)s) não entregue: %(m)s — %(e)s",
                                u=self.user_id.name, m=self._gz_rotulo(), e=self.erro or ""))
            pedido.message_post(body=corpo, message_type="notification",
                                subtype_xmlid="mail.mt_note", author_id=raiz)
            return
        if self.estado == "enviado":
            # sem dígito do número (re-revisão do N2b; CD-2): o final fica no envio
            corpo = self.env._("WhatsApp ao associado: %s — enviado.", self._gz_rotulo())
            if resultado.get("optout"):
                corpo += " " + self.env._("O número tinha pedido para sair da divulgação; as "
                                          "mensagens do pedido continuam chegando.")
            pedido.message_post(body=corpo, message_type="notification",
                                subtype_xmlid="mail.mt_note", author_id=raiz)
            if pedido.aviso_falhou and self.id > max(pedido.envio_ids.filtered(
                    lambda e: e.destinatario == "solicitante" and e.estado == "falhou").ids or [0]):
                pedido._gz_aviso_falhou_limpar(self.env._(
                    "a mensagem \"%s\" chegou ao associado depois da que não chegou",
                    self._gz_rotulo()))
            return
        erro = (self.erro or "").rstrip(".")
        if (self.contexto or {}).get(CONTEXTO_AUTOMATICO):
            pedido.message_post(body=self.env._(
                "WhatsApp ao associado não entregue: %(m)s — %(e)s. O pedido já foi encerrado: "
                "ninguém precisa ligar.", m=self._gz_rotulo(), e=erro),
                message_type="notification", subtype_xmlid="mail.mt_note", author_id=raiz)
            return
        responsaveis = self.company_id._gz_adesao_responsaveis()
        corpo = self.env._("WhatsApp ao associado não entregue: %(m)s — %(e)s. A equipe foi "
                           "avisada para ligar.", m=self._gz_rotulo(), e=erro)
        pedido.aviso_falhou = True
        pedido.message_post(body=corpo, subject=self.env._("Aviso não entregue"),
                            message_type="notification", subtype_xmlid="mail.mt_comment",
                            partner_ids=responsaveis.partner_id.ids, author_id=raiz)
        tipo = self.env.ref("gz_clinica_adesao.atividade_conferir", raise_if_not_found=False)
        resumo = self.env._("Ligar: WhatsApp não entregue — %(m)s: %(e)s",
                            m=self._gz_rotulo(), e=erro)
        nota = corpo + " " + self.env._("Depois de falar com a família, use \"Já falei com a "
                                        "família\" no pedido.")
        for usuario in responsaveis:
            pedido.activity_schedule(
                activity_type_id=tipo.id if tipo else False, summary=resumo[:250],
                note=html_escape(nota), user_id=usuario.id,
                date_deadline=self.company_id._gz_hoje())
        if self._gz_falha_do_numero(resultado):
            # B3: quem tem de ligar fica sabendo também pelo WhatsApp (pela fila, na janela).
            pedido._gz_avisar("resp_ligar", chave="resp_ligar:%s" % self.id,
                              destinatario="responsavel", contexto={"motivo": self.env._(
                                  "A mensagem \"%(m)s\" não chegou: %(e)s.",
                                  m=self._gz_rotulo(), e=erro)})

    def _gz_falha_do_numero(self, resultado):
        """A falha definitiva é do NÚMERO do associado (não tem WhatsApp, ou o pedido não tem
        celular) — e não do WhatsApp da clínica, do teto da hora ou de um defeito."""
        resultado = resultado or {}
        if resultado.get("status") == "sem_destino":
            return True
        return (resultado.get("status") == "failed" and not resultado.get("interno")
                and classificar_falha(resultado.get("error")) == FALHA_SEM_WHATSAPP)

    # ── WhatsApp da clínica caiu / voltou (onda c1, A3) ───────────────────
    @api.model
    def _gz_conexao_mudou(self, conectado, desde=None, detalhe="", origem=""):
        """Gancho do Whats MKT (`wl.conexao._wl_conexao_mudou`, pela ponte whatsapp_mkt.py).

        Caiu: a fila já está pausada (`_gz_processar` vira sonda enquanto o WhatsApp estiver
        marcado como desconectado; nenhuma tentativa se gasta) e o admin recebe UMA atividade se
        a queda passar de `CONEXAO_AVISO_MINUTOS` (1710c). Voltou: as mensagens que esperavam por
        ele saem já (na janela de cada uma) e a atividade do admin, se abriu, se fecha com quantas
        foram retomadas. Devolve os envios retomados."""
        if conectado:
            retomados = self._gz_conexao_retomar()
            self._gz_conexao_aviso_fechar(retomados)
            return retomados
        # 1710c (FC5; INFO da auditoria de segurança da c1): a fila pausa já (é o estado do
        # Whats MKT), mas a atividade do admin só nasce se a queda durar
        # `CONEXAO_AVISO_MINUTOS` — a Evolution reconecta sozinha (428/515) e cada oscilação abria
        # e fechava uma atividade. Quem confere a duração é a rotina da fila (`_gz_processar`).
        self._gz_conexao_aviso_talvez()
        return self.browse()

    @api.model
    def _gz_conexao_aviso_talvez(self, agora=None):
        """Abre a atividade "WhatsApp da clínica desconectado" se o WhatsApp está marcado como
        desconectado há pelo menos `CONEXAO_AVISO_MINUTOS` (uma por queda: a que já está aberta
        basta). Devolve True quando abriu."""
        estado = self.env["wl.conexao"].sudo()._wl_conexao_estado()
        if estado["conectado"] is not False or not estado["desde"]:
            return False
        agora = agora or fields.Datetime.now()
        if estado["desde"] > agora - timedelta(minutes=CONEXAO_AVISO_MINUTOS):
            return False
        return self._gz_conexao_aviso_abrir(estado["desde"], estado["detalhe"])

    @api.model
    def _gz_conexao_retomar(self):
        """As mensagens pendentes que falharam pelo WhatsApp fora: `proxima_em` = agora (ou o
        próximo início da janela, se o momento tem janela) e a rotina roda logo."""
        agora = fields.Datetime.now()
        envios = self.sudo().search([("estado", "=", "pendente"), ("tentativas_conexao", ">", 0)],
                                    order="id", limit=5000)
        for envio in envios.filtered(lambda e: e.proxima_em and e.proxima_em > agora):
            envio.proxima_em = envio._gz_proxima(agora)
        if envios:
            envios[:1]._gz_chamar_rotina()
        return envios

    @api.model
    def _gz_conexao_admin(self):
        """Quem recebe o aviso de WhatsApp desconectado: o Administrador (o mesmo de quando a
        unidade não tem responsável); inativo, o primeiro administrador ativo."""
        admin = self.env.ref("base.user_admin", raise_if_not_found=False)
        if admin and admin.active:
            return admin
        return self.env["res.users"].sudo().search(
            [("all_group_ids", "in", self.env.ref("base.group_system").ids), ("share", "=", False)],
            order="id", limit=1)

    @api.model
    def _gz_conexao_atividades(self, admin):
        return self.env["mail.activity"].sudo().search([
            ("res_model", "=", "res.partner"), ("res_id", "=", admin.partner_id.id),
            ("user_id", "=", admin.id), ("summary", "=", CONEXAO_AVISO_RESUMO)])

    @api.model
    def _gz_conexao_aviso_abrir(self, desde=None, detalhe=""):
        """UMA atividade ao admin por queda (se já há uma aberta, nada)."""
        admin = self._gz_conexao_admin()
        if not admin or self._gz_conexao_atividades(admin):
            return False
        quando = fields.Datetime.to_datetime(desde or fields.Datetime.now())
        local = pytz.utc.localize(quando).astimezone(admin.company_id._gz_fuso())
        nota = self.env._(
            "Desde %(d)s o WhatsApp da clínica não envia (%(m)s). As mensagens do autoatendimento "
            "estão guardadas e saem sozinhas quando ele voltar — nenhuma se perde e nenhuma "
            "tentativa se gasta. Reconecte em Whats MKT › Configurações › Conectar / QR Code.",
            d=local.strftime("%d/%m %H:%M"), m=detalhe or self.env._("sem detalhe"))
        # FE3c: aviso do sistema (vem do webhook do WhatsApp, na requisição pública) — criado
        # como o OdooBot, não como o usuário público (o `/mail/data` lê quem criou a atividade).
        admin.partner_id.with_user(SUPERUSER_ID).activity_schedule(
            "mail.mail_activity_data_todo", summary=CONEXAO_AVISO_RESUMO,
            note=html_escape(nota), user_id=admin.id,
            date_deadline=admin.company_id._gz_hoje())
        return True

    @api.model
    def _gz_conexao_aviso_fechar(self, retomados):
        admin = self._gz_conexao_admin()
        atividades = self._gz_conexao_atividades(admin) if admin else self.env["mail.activity"]
        if atividades:
            atividades.action_feedback(feedback=self.env._(
                "O WhatsApp voltou: %s mensagem(ns) do autoatendimento retomada(s).",
                len(retomados)))
        return bool(atividades)

    def _gz_ainda_vale(self):
        """A mensagem ainda faz sentido AGORA? (§2.9) Não vale → o envio é cancelado."""
        self.ensure_one()
        return not self._gz_por_que_nao_vale()

    def _gz_por_que_nao_vale(self):
        """Por que a mensagem NÃO faz mais sentido agora, em palavras ("já assinou") — ou "" se
        ela ainda vale. A mesma regra de sempre do `_gz_ainda_vale` (§2.9), agora com o motivo
        (FN3): é ele que fica registrado na mensagem descartada.

        Obra 0811 (N2b), antes de tudo, na mensagem ao associado: a PESSOA que não recebe mais
        mensagens (falecimento informado, `_gz_recebe_mensagens`) e o NÚMERO marcado como errado
        pela recepção (item 13) — nada sai."""
        self.ensure_one()
        if self.destinatario == "solicitante":
            veto = self._gz_veto_do_destino()
            if veto:
                return veto
        if self.momento in MOMENTOS_PESSOA:
            return self._gz_por_que_nao_vale_pessoa()
        pedido = self.adesao_id.sudo()
        if not pedido:
            return ""
        _ = self.env._
        estado, momento = pedido.estado, self.momento
        aberto = estado in _ABERTOS
        if momento in ("recebido", "assinar", "assinar_lembrete", "resp_parado"):
            if not aberto:
                return _("o pedido não espera mais a assinatura")
            if not pedido._gz_termos().filtered(lambda c: c.estado != "assinado"):
                return _("já assinou")
            return ""
        if momento == "documentos_faltam":
            # FM2: quem escolheu "Levo na recepção" não recebe o lembrete de documentos.
            if estado in _ENCERRADOS:
                return _("o pedido foi encerrado")
            if pedido.docs_escolha == "recepcao":
                return _("vai levar os documentos na recepção")
            if not (pedido._gz_faltam_documentos() or pedido.documentos_pendentes):
                return _("já enviou os documentos")
            return ""
        if momento == "termo_copia":
            # FM2: a cópia do termo que ACABOU de ser assinado (o do contexto do envio).
            contrato = self.env["gz.contrato"].sudo().browse(
                (self.contexto or {}).get("contrato_id") or []).exists()
            return "" if contrato and contrato.estado == "assinado" else _(
                "o termo não está assinado")
        if momento == "documento_pedido":
            return _("o pedido foi encerrado") if estado in _ENCERRADOS else ""
        if momento in ("corrigido_recepcao", "devolvido"):
            # FP1 (H7): fatos da recepção sobre o pedido em andamento.
            return "" if aberto else _("o pedido não está mais em andamento")
        if momento == "resp_ligar":
            # Ligar enquanto o aviso estiver de pé (onda c1): resolvido, entregue depois ou
            # reenviado, não precisa mais.
            return "" if pedido.aviso_falhou else _("o aviso de não entregue já foi resolvido")
        if momento in ("termo_recusado", "termo_vencido"):
            if not aberto:
                return _("o pedido não espera mais a assinatura")
            return "" if pedido.termo_alerta else _("o termo já foi resolvido")
        if momento == "conferencia_atrasada":
            return "" if estado == "pendente" and pedido.atrasada else _(
                "a conferência não está mais atrasada")
        if momento == "em_aprovacao" and estado == "pendente" and self._gz_link_documentos_depois():
            # FN4: "Enviar depois" — o link das fotos saiu na hora e diz o que falta; este "em
            # aprovação… ainda faltam… pelo mesmo link" não sai junto (uma mensagem só).
            return _("já recebeu o link dos documentos")
        if momento in ("em_aprovacao", "resp_conferir", "resp_atrasada"):
            return "" if estado == "pendente" else _("o pedido não está mais na conferência")
        if momento == "troca_celular":
            # 1710c (C1-1): enquanto a equipe não confirmou a troca de número; confirmada, o que
            # vale é o "assinar" (ou o "em aprovação").
            return "" if aberto and pedido._gz_troca_a_confirmar() else _(
                "a troca de número já foi resolvida")
        if momento == "aprovado":
            return "" if estado == "concluida" else _("o pedido não está aprovado")
        if momento == "cancelado" and (self.contexto or {}).get(CONTEXTO_AUTOMATICO):
            # 1710c (N2/N10): o encerramento automático espera a janela. Se nesse meio-tempo o
            # mesmo CPF abriu outro pedido, "refaça quando quiser" não vale mais.
            if estado != "cancelada":
                return _("o pedido não está encerrado")
            return _("o CPF tem outro pedido em andamento") \
                if pedido._gz_outros_do_cpf(_ABERTOS) else ""
        if momento in ("recusado", "cancelado"):
            return "" if estado == "cancelada" else _("o pedido não está encerrado")
        if momento in ("retomada_inclusao", "retomada_cadastro"):
            return "" if estado == "identificada" else _("o pedido já seguiu")
        return ""

    def _gz_veto_do_destino(self):
        """Obra 0811 (N2b): a mensagem ao associado não sai para quem não recebe mais mensagens
        (`res.partner._gz_recebe_mensagens`: falecimento informado ou confirmado — por PESSOA,
        Q-B2) nem para o número marcado como errado pela recepção (item 13). "" se pode sair."""
        self.ensure_one()
        pedido = self.adesao_id.sudo()
        pessoas = self.partner_id.sudo() if self.momento in MOMENTOS_PESSOA \
            else (pedido.titular_id | pedido.cadastro_existente_id)
        for pessoa in pessoas:
            if not pessoa._gz_recebe_mensagens():
                return self.env._("as mensagens para esta pessoa estão suspensas")
        if self.momento in MOMENTOS_PESSOA:
            if pessoas and pessoas._gz_adesao_numero_errado():
                return self.env._("o celular do cadastro foi marcado como errado pela recepção")
            return ""
        if pedido and pedido._gz_numero_bloqueado():
            marca = pedido._gz_numero_errado_marca()
            return self.env._("número marcado como errado pela recepção em %s",
                              pedido._gz_hora_local(marca.numero_errado_em, "%d/%m"))
        return ""

    def _gz_por_que_nao_vale_pessoa(self):
        """As regras dos momentos à pessoa (obra 0811): a 2ª via só de termo assinado, com o
        documento que prova a assinatura (eletrônico ou papel, `_gz_documento_final`), só a quem é
        parte do termo e nunca na espera de 7 dias depois de uma troca de contato (SEG-16: o PDF
        tem os dados da família inteira)."""
        self.ensure_one()
        if self.momento != "segunda_via":
            return ""
        pessoa = self.partner_id.sudo()
        contrato = self.env["gz.contrato"].sudo().browse(
            (self.contexto or {}).get("contrato_id") or []).exists()
        if not contrato or contrato.estado != "assinado":
            return self.env._("o termo não está assinado")
        if not contrato._gz_adesao_e_parte(pessoa):
            return self.env._("a cópia vai só a quem é parte do termo")
        if pessoa._gz_contato_carencia_ate():
            return self.env._("o contato foi trocado há menos de 7 dias: entregue a cópia impressa")
        if not contrato._gz_documento_final():
            return self.env._("o termo não tem o documento assinado: confira o termo")
        return ""

    def _gz_link_documentos_depois(self):
        """FN4: esta mensagem foi registrada ANTES do link das fotos do "Enviar depois", que já
        saiu (ou vai sair) — e as fotos ainda faltam. O "em aprovação" de um fato posterior (uma
        alteração depois do link) não conta: é outra notícia."""
        self.ensure_one()
        pedido = self.adesao_id.sudo()
        if not pedido or pedido.tipo != "cadastro" or pedido.docs_escolha != "depois" \
                or not pedido._gz_fotos_faltando():
            return False
        return bool(self.sudo().search_count([
            ("adesao_id", "=", pedido.id), ("momento", "=", "documentos_faltam"),
            ("chave", "=", CHAVE_DOCUMENTOS_DEPOIS), ("id", ">", self.id),
            ("estado", "in", ESTADOS_ENVIO_ABERTOS + ("enviado",))], limit=1))

    def _gz_descartar(self, motivo):
        """Cancela a mensagem que não vale mais, com o motivo ("Descartada: já assinou.")."""
        self.sudo().write({"estado": "cancelado", "proxima_em": False,
                           "erro": ("%s: %s." % (self.env._(DESCARTADA), motivo))[:200]})
        return True


def _gz_reconferir_depois_do_commit(registry, dados):
    """FN5: a passada de depois do commit (`_gz_depois_do_commit`), num cursor próprio. O
    ambiente leva a transação do registro já carregado (sem procurar o registro pelo nome)."""
    try:
        with registry.cursor() as cr:
            cr.transaction = Transaction(registry)
            env = api.Environment(cr, SUPERUSER_ID, {})
            Envio = env["gz.clinica.adesao.envio"]
            for envio in Envio.browse(sorted(dados["imediato"])).exists():
                travou, furou = envio._gz_mexer_sem_disputa(lambda e: e._gz_furar_espera())
                if furou:
                    envio._gz_chamar_rotina()
                elif not travou:
                    _logger.info("GZ autoatendimento: o envio %s segue com a rotina", envio.id)
            Envio.browse(sorted(dados["reconferir"] - dados["imediato"])).exists() \
                ._gz_reconferir_envios(depois_do_commit=True)
    except Exception:  # noqa: BLE001 — o fato já foi gravado; a rotina reconfere no envio
        _logger.exception("GZ autoatendimento: a reconferência da fila depois do commit falhou")


class GzClinicaAdesaoMensagens(models.Model):
    _inherit = "gz.clinica.adesao"

    envio_ids = fields.One2many(
        "gz.clinica.adesao.envio", "adesao_id", "Mensagens",
        help="As mensagens deste pedido e a situação de cada uma.")
    aviso_falhou = fields.Boolean(
        "Aviso não entregue", readonly=True, index=True,
        help="Alguma mensagem ao associado não foi entregue: ligue para a família.")
    gz_wa_retida = fields.Boolean(
        "Mensagem automática retida", compute="_compute_gz_wa_retida",
        help="FW1: uma mensagem automática ao associado não saiu porque o WhatsApp está (ou "
             "estava) em modo restrito, e nenhuma mensagem saiu depois dela. Use Reenviar se "
             "precisar.")

    @api.depends("envio_ids.estado")
    def _compute_gz_wa_retida(self):
        for rec in self:
            ao_associado = rec.envio_ids.filtered(lambda e: e.destinatario == "solicitante")
            retidas = ao_associado.filtered(lambda e: e.estado == "restrito")
            depois = ao_associado.filtered(lambda e: e.estado == "enviado")
            rec.gz_wa_retida = bool(retidas) and max(retidas.ids) > max(depois.ids or [0])

    # ── Registrar o fato ────────────────────────────────────────────────
    def _gz_avisar(self, momento, chave=None, destinatario="solicitante", user=None,
                   contexto=None, imediato=False, manual=False, pessoa=None, empresa=None):
        """Registra a mensagem do fato na fila (idempotente) e devolve o envio. Não envia: a
        rotina envia, fora desta transação. À equipe sem `user`: um envio por responsável.

        Obra 0811 (N2b), os momentos à PESSOA (`MOMENTOS_PESSOA`: `protocolo_gestor`,
        `segunda_via`): ver `_gz_avisar_pessoa` — `pessoa` e `empresa` (padrão: o titular e a
        unidade deste pedido), com ou sem pedido."""
        if momento in MOMENTOS_PESSOA:
            return self._gz_avisar_pessoa(momento, chave=chave, pessoa=pessoa, empresa=empresa,
                                          contexto=contexto, imediato=imediato, manual=manual)
        self.ensure_one()
        registro = self.sudo()
        Envio = self.env["gz.clinica.adesao.envio"].sudo()
        empresa = registro._gz_empresa()
        chave = chave or momento
        if destinatario == "responsavel" and not user:
            envios = Envio
            for usuario in empresa._gz_adesao_responsaveis():
                envios |= Envio._gz_enfileirar(empresa, momento, chave, destinatario=destinatario,
                                               adesao=registro, user=usuario, contexto=contexto,
                                               imediato=imediato, manual=manual)
            return envios
        return Envio._gz_enfileirar(empresa, momento, chave, destinatario=destinatario,
                                    adesao=registro, user=user, contexto=contexto,
                                    imediato=imediato, manual=manual)

    # ── Obra 0811 (N2b): as mensagens à PESSOA (PRD §5-A3, A5) ─────────
    def _gz_avisar_pessoa(self, momento, chave=None, pessoa=None, empresa=None, contexto=None,
                          imediato=False, manual=False):
        """A mensagem à PESSOA — ao celular ATUAL do cadastro dela, na hora do envio (nunca ao
        de um pedido antigo, BUG-12) —, registrada na fila SEM pedido. Como chamar (a área):

            env["gz.clinica.adesao"]._gz_avisar(
                "protocolo_gestor", chave="protocolo_gestor:<protocolo>", pessoa=titular,
                empresa=unidade, manual=True, imediato=True,
                contexto={"protocolo": "GES/2026/00012", "assunto": "cobranca",
                          "resposta_ate": "2026-11-11"})
            env["gz.clinica.adesao"]._gz_avisar(
                "segunda_via", chave="segunda_via:<termo>:<n>", pessoa=quem_assinou,
                empresa=unidade, manual=True, imediato=True, contexto={"contrato_id": termo.id})

        Num pedido (`pedido._gz_avisar(...)`), `pessoa` e `empresa` têm padrão: o titular e a
        unidade dele (o envio continua sem pedido). `chave` é obrigatória (um fato = uma
        mensagem; a mesma chave devolve o envio que já existe). `contexto["data"]` (AAAA-MM-DD,
        opcional): o "hoje" do texto; padrão: hoje na unidade. Falecimento informado, número
        marcado como errado e (na 2ª via) a espera de 7 dias depois de uma troca de contato fazem
        a fila DESCARTAR a mensagem, com o motivo (`_gz_por_que_nao_vale`).

        Erro de quem chama (ValueError): sem pessoa, unidade ou chave; protocolo sem número, sem
        `resposta_ate` (AAAA-MM-DD) ou com `assunto` fora de `ASSUNTOS_PROTOCOLO` (falecimento e
        separação NUNCA mandam protocolo, O3/SEG-9); 2ª via sem `contrato_id` (int)."""
        if len(self) > 1:
            raise ValueError("Um pedido por vez.")
        pedido = self.sudo()
        pessoa = (pessoa or pedido.titular_id).sudo()
        empresa = empresa or (pedido._gz_empresa() if pedido else False)
        if not pessoa or len(pessoa) != 1:
            raise ValueError("A mensagem %s precisa da pessoa (pessoa)." % momento)
        if not empresa:
            raise ValueError("A mensagem %s precisa da unidade (empresa)." % momento)
        if not chave:
            raise ValueError("A mensagem %s precisa da chave do fato." % momento)
        contexto = dict(contexto or {})
        if momento == "protocolo_gestor":
            if not str(contexto.get("protocolo") or "").strip():
                raise ValueError("O protocolo precisa do número (protocolo).")
            if contexto.get("assunto") not in ASSUNTOS_PROTOCOLO:
                raise ValueError("Assunto do protocolo inválido: %r (aceitos: %s). Falecimento e "
                                 "separação não mandam protocolo." % (
                                     contexto.get("assunto"), ", ".join(ASSUNTOS_PROTOCOLO)))
            contexto["resposta_ate"] = _data_iso(contexto.get("resposta_ate"))
        elif momento == "segunda_via" and (not isinstance(contexto.get("contrato_id"), int)
                                           or isinstance(contexto.get("contrato_id"), bool)):
            raise ValueError("A 2ª via precisa do termo (contrato_id).")
        contexto["data"] = _data_iso(contexto["data"]) if contexto.get("data") \
            else fields.Date.to_string(empresa.sudo()._gz_hoje())
        return self.env["gz.clinica.adesao.envio"].sudo()._gz_enfileirar(
            empresa, momento, chave, pessoa=pessoa, contexto=contexto, imediato=imediato,
            manual=manual)

    @api.model
    def _gz_mensagem_texto_pessoa(self, momento, pessoa, empresa, contexto=None, envio=None):
        """O texto final de um momento à pessoa: o da unidade (ou o padrão), com as variáveis da
        pessoa e o rodapé do processo. `envio`: a mensagem da fila que leva o texto (a cópia do
        termo nasce ligada a ela e só vale quando ela sai)."""
        if momento not in MOMENTOS_PESSOA:
            raise ValueError("O momento %s não é para uma pessoa." % momento)
        empresa = empresa.sudo()
        texto = empresa._gz_adesao_mensagem(momento)["texto_whatsapp"]
        valores = self._gz_mensagem_valores_pessoa(momento, pessoa, empresa, contexto,
                                                   envio=envio)
        corpo = _limpar(gz_adesao_formatar(texto, valores))
        return corpo + empresa._gz_adesao_rodape(MOMENTOS[momento]["finalidade"])

    @api.model
    def _gz_mensagem_valores_pessoa(self, momento, pessoa, empresa, contexto=None, envio=None):
        """As variáveis dos momentos à pessoa: {nome} (só o primeiro), {convenio} (com
        "convênio" na frente quando precisa), {unidade}, {whatsapp_recepcao} e as do momento. O
        link da cópia é função: o token só nasce se o texto o usa. Nunca CPF, UC, endereço,
        valor pessoal, contato ou o assunto em palavras livres."""
        contexto = contexto or {}
        pessoa = pessoa.sudo()
        empresa = empresa.sudo()
        recepcao = empresa._gz_adesao_recepcao()
        fuso = empresa._gz_fuso()
        contrato = self.env["gz.contrato"].sudo().browse(contexto.get("contrato_id") or []).exists()
        convenio = contrato.vinculo_id.convenio_id if contrato and contrato.vinculo_id \
            else pessoa._gz_adesao_convenio_da_unidade(empresa)
        nome_convenio = convenio._gz_adesao_nome_publico() if convenio else ""
        hoje = fields.Date.to_date(contexto.get("data") or fields.Date.to_string(
            empresa._gz_hoje()))
        resposta = fields.Date.to_date(contexto["resposta_ate"]) \
            if contexto.get("resposta_ate") else False

        def local(momento_utc, formato):
            if not momento_utc:
                return ""
            return pytz.utc.localize(fields.Datetime.to_datetime(momento_utc)).astimezone(
                fuso).strftime(formato)

        return {
            "nome": (primeiro_nome_seguro(pessoa.name) or "").capitalize() or self.env._("Olá"),
            "convenio": com_convenio(nome_convenio),
            "unidade": recepcao["nome"],
            "whatsapp_recepcao": recepcao["numero"] or self.env._("pelo telefone da unidade"),
            "data": hoje.strftime("%d/%m"),
            "protocolo": str(contexto.get("protocolo") or "").strip(),
            "assunto": ASSUNTOS_PROTOCOLO.get(contexto.get("assunto"), ""),
            "data_resposta": "%s, %s" % (DIAS_DA_SEMANA[resposta.weekday()],
                                         resposta.strftime("%d/%m")) if resposta else "",
            "termo": contrato._gz_adesao_nome_da_copia() if contrato else "",
            # Q55 (correção 1 da obra 0512): só o primeiro nome de quem saiu
            "dependente": primeiro_nome_seguro(str(contexto.get("dependente") or "")) or "",
            "data_assinatura": local(contrato.data_assinatura, "%d/%m/%Y") if contrato else "",
            # revisão do N2b (Importante 5): o link PRÓPRIO da cópia, nascido no envio
            # (`copia_termo.py`) — 30 dias a partir de agora, eletrônico ou papel
            "link_termo": lambda: self.env["gz.clinica.adesao.copia"]._gz_criar(
                contrato, pessoa, empresa, envio=envio) if contrato else "",
        }

    # ── FN3 (2110b): a pessoa ainda está na página; os fatos reconferem a fila ──
    def _gz_espera_na_pagina(self, momento, agora=None, registrada_em=None):
        """Até quando a mensagem `momento` espera porque a pessoa ainda pode terminar ESTE passo
        na página do funil curto (UTC), ou False.

        * "recebido" (falta assinar): o pedido do funil curto (a página abriu "Revise e assine",
          marca `t5`) com termo a assinar, dentro da janela da confirmação do celular — enquanto
          ela vale, a pessoa assina na tela, sem link. Passou a janela sem assinar: o link vai.
        * "em_aprovacao" do cadastro sem as fotos: a tela das fotos abriu (marca `t6`) e a pessoa
          ainda não escolheu (agora, depois, recepção), por `ESPERA_FOTOS_MIN` desde a T6. A
          escolha ou as fotos soltam a mensagem (`_gz_fila_reconferir`), que sai com o pedido de
          agora (sem "ainda faltam" se as fotos chegaram).

        O pedido de antes da 2110a (sem as marcas do funil curto) nunca espera.

        FN4 (2110b; N-I1 da auditoria de segurança): a espera tem TETO — a data de referência no
        futuro (gravada à mão) vale como agora, e a mensagem nunca espera mais que o prazo do
        momento depois de `registrada_em` (quando entrou na fila; padrão: agora) nem depois de
        agora."""
        self.ensure_one()
        if momento not in ESPERA_NA_PAGINA:
            return False
        from .funil_curto import JANELA_AUTENTICACAO_MIN   # funil_curto importa este arquivo
        registro = self.sudo()
        agora = agora or fields.Datetime.now()
        marcas = registro.funil_marcas if isinstance(registro.funil_marcas, dict) else {}
        if momento == "recebido":
            if "t5" not in marcas or not registro.autenticado_em or registro.estado not in _ABERTOS \
                    or not registro._gz_termos_a_assinar():
                return False
            minutos = JANELA_AUTENTICACAO_MIN
            desde = registro.autenticado_em
        else:
            if registro.tipo != "cadastro" or registro.docs_escolha or not marcas.get("t6") \
                    or not registro._gz_fotos_faltando():
                return False
            try:
                desde = fields.Datetime.to_datetime(marcas["t6"])
            except (TypeError, ValueError):
                return False
            if not desde:
                return False
            minutos = ESPERA_FOTOS_MIN
        prazo = timedelta(minutes=minutos)
        registrada_em = min(registrada_em or agora, agora)
        ate = min(min(desde, agora) + prazo, registrada_em + prazo)
        return ate if ate > agora else False

    def _gz_travar_para_o_fato(self):
        """FN5 (2110b): o começo de um fato da pessoa na página (assinar, mandar as fotos,
        escolher na T6) — a linha do pedido fica com esta transação ANTES de qualquer gravação.

        A rotina grava a linha do pedido quando manda uma mensagem com o link pessoal
        (`acompanhar_tokens`). Se ela gravasse depois do início desta transação e antes da gravação
        da assinatura, o PostgreSQL recusaria a assinatura no meio ("could not serialize") — dentro
        do `gz_sign`, que segura o erro e deixa a transação perdida. Travando aqui, logo no começo:
        (a) se a rotina já gravou depois do início desta transação, a recusa vem AGORA, antes de
        qualquer coisa, e a RPC do Odoo repete a requisição inteira (`odoo.service.model.retrying`);
        (b) se a rotina está com a linha, espera ela terminar, no máximo `ESPERA_TRAVA_PEDIDO` (e a
        RPC repete); (c) depois daqui, a rotina não grava a linha (`_gz_enviar` a pula sem esperar e
        manda 1 minuto depois). `FOR NO KEY UPDATE` (a mesma trava do UPDATE): não segura quem só
        cria registros ligados ao pedido (mensagens da fila, notas)."""
        ids = tuple(self.ids)
        if not ids:
            return False
        cr = self.env.cr
        cr.execute("SET LOCAL lock_timeout = %s", (ESPERA_TRAVA_PEDIDO,))
        cr.execute("SELECT id FROM gz_clinica_adesao WHERE id IN %s FOR NO KEY UPDATE", (ids,),
                   log_exceptions=False)
        # (a recusa acima aborta a transação; a RPC a desfaz inteira, com o SET LOCAL junto)
        cr.execute("SET LOCAL lock_timeout = DEFAULT")
        return True

    def _gz_fila_reconferir(self):
        """Os fatos "assinou" e "enviou os documentos" (e a escolha da tela das fotos): as
        mensagens ainda na fila destes pedidos (`RECONFERIR_NO_FATO`) que deixaram de valer são
        descartadas agora, com o motivo; as que esperavam a pessoa na página e não esperam mais
        saem já (a rotina monta o texto com o pedido de agora)."""
        pedidos = self.sudo().filtered("id")
        if not pedidos:
            return True
        # FN5 (2110b): linha a linha, sem disputa com a rotina — a que ela segura fica para depois
        # do commit; o fato (a assinatura) nunca cai por causa da fila.
        self.env["gz.clinica.adesao.envio"].sudo().search([
            ("adesao_id", "in", pedidos.ids), ("estado", "in", ESTADOS_ENVIO_ABERTOS),
            ("momento", "in", RECONFERIR_NO_FATO)], order="id")._gz_reconferir_envios()
        return True

    def write(self, vals):
        res = super().write(vals)
        if any(campo in vals for campo in CAMPOS_DO_FATO):
            self._gz_fila_reconferir()
        return res

    @api.model
    def _cron_envios(self, limite=200):
        """Rotina "Autoatendimento: enviar mensagens (fila)", a cada 5 minutos.

        Primeiro o `_cron_avisos` legado (aviso_whatsapp/aviso_titular, que as tarefas AD2A e
        AD2E aposentam), depois a fila."""
        self._cron_avisos()
        return self.env["gz.clinica.adesao.envio"].sudo()._gz_processar(limite=limite)

    def action_gz_aviso_resolvido(self):
        """"Já falei com a família": tira a faixa de aviso não entregue (fica no chatter) e fecha
        as tarefas "Ligar" do pedido (onda c1, B1)."""
        self.check_access("write")
        for rec in self.sudo().filtered("aviso_falhou"):
            rec._gz_tarefas_ligar().action_feedback(feedback=self.env._(
                "%s falou com a família.", self.env.user.name))
            rec.aviso_falhou = False
            rec.message_post(body=self.env._("Aviso não entregue resolvido por %s (falou com a "
                                             "família).", self.env.user.name),
                             message_type="notification", subtype_xmlid="mail.mt_note",
                             author_id=self.env.user.partner_id.id)
        return True

    def _gz_tarefas_ligar(self):
        """As tarefas "Ligar: WhatsApp não entregue — …" abertas deste pedido."""
        self.ensure_one()
        return self.sudo().activity_ids.filtered(lambda a: (a.summary or "").startswith("Ligar"))

    def _gz_aviso_falhou_limpar(self, motivo):
        """O aviso de não entregue sai sozinho (`motivo`, em palavras): faixa, tarefas "Ligar" e
        a linha no chatter. Onda c1 (B1): antes ele só saía pelo "Já falei com a família"."""
        self.ensure_one()
        pedido = self.sudo()
        if not pedido.aviso_falhou:
            return False
        texto = self.env._("Aviso não entregue resolvido: %s.", motivo)
        pedido._gz_tarefas_ligar().action_feedback(feedback=texto)
        pedido.aviso_falhou = False
        pedido.message_post(body=texto, message_type="notification", subtype_xmlid="mail.mt_note",
                            author_id=self.env.ref("base.partner_root").id)
        return True

    def action_gz_reenviar_nao_entregues(self):
        """"Reenviar mensagens não entregues" (onda c1, A3): pela MESMA fila, com chave nova, as
        mensagens ao associado que não chegaram e ainda valem (a mais recente de cada momento; as
        que levam o link do pedido valem por uma só). Sai na hora (é um ato da equipe) e o aviso
        de não entregue sai — se falhar de novo, ele volta.

        Só quem pode ALTERAR o pedido (a regra por empresa barra o de outra unidade); conferido
        isso, a fila é gravada em `sudo` e o chatter registra quem reenviou."""
        self.check_access("write")
        usuario = self.env.user
        Envio = self.env["gz.clinica.adesao.envio"].sudo()
        for rec in self.sudo():
            # FW1: o Reenviar é envio MANUAL (sai no modo restrito) e também reenvia a mensagem
            # automática que o modo restrito reteve.
            falhas = rec.envio_ids.filtered(
                lambda e: e.destinatario == "solicitante" and e.estado in ("falhou", "restrito"))
            if not falhas:
                raise UserError(self.env._("Nenhuma mensagem deste pedido deixou de chegar."))
            abertos = rec.envio_ids.filtered(
                lambda e: e.destinatario == "solicitante" and e.estado in ESTADOS_ENVIO_ABERTOS)
            novos, vistos = Envio, set()
            for falha in falhas.sorted("id", reverse=True):
                grupo = "link" if falha.momento in COM_LINK_PEDIDO else falha.momento
                if grupo in vistos:
                    continue
                vistos.add(grupo)
                if (falha.contexto or {}).get(CONTEXTO_AUTOMATICO) or not falha._gz_ainda_vale():
                    continue
                if abertos.filtered(lambda e, f=falha: e.momento == f.momento
                                    or (f.momento in COM_LINK_PEDIDO
                                        and e.momento in COM_LINK_PEDIDO)):
                    continue        # já há uma na fila que leva o mesmo recado
                base = falha.chave.split(":reenvio:")[0]
                numero = len(rec.envio_ids.filtered(
                    lambda e, b=base: (e.chave or "").startswith(b + ":reenvio:"))) + 1
                contexto = {k: v for k, v in (falha.contexto or {}).items() if k != "imediato"}
                novos |= rec._gz_avisar(falha.momento, chave="%s:reenvio:%d" % (base, numero),
                                        contexto=contexto, imediato=True, manual=True)
            if not novos and not abertos:
                raise UserError(self.env._(
                    "As mensagens que não chegaram já não valem mais (o pedido andou). Se já "
                    "falou com a família, use \"Já falei com a família\"."))
            rotulos = ", ".join(novos.mapped(lambda e: e._gz_rotulo())) or self.env._(
                "nenhuma nova (as que valem já estão na fila)")
            rec._gz_tarefas_ligar().action_feedback(feedback=self.env._(
                "Reenviado por %s.", usuario.name))
            rec.aviso_falhou = False
            rec.message_post(body=self.env._(
                "Mensagens não entregues reenviadas por %(u)s: %(m)s. Se não chegarem de novo, o "
                "aviso volta.", u=usuario.name, m=rotulos),
                message_type="notification", subtype_xmlid="mail.mt_note",
                author_id=usuario.partner_id.id)
        return True

    # ── Montar o texto ──────────────────────────────────────────────────
    def _gz_destino_whatsapp(self):
        """O número do associado para as mensagens do pedido (`_gz_destino_whatsapp_bruto`) —
        False se ele foi marcado como errado pela recepção (item 13, obra 0811): nada sai para
        ele até o contato mudar."""
        self.ensure_one()
        numero = self._gz_destino_whatsapp_bruto()
        if numero and self._gz_numero_bloqueado():
            return False
        return numero

    def _gz_destino_whatsapp_bruto(self):
        """O número do pedido, sem olhar a marca de número errado.

        BUG-12 (obra 0811): no pedido de titular ATIVO, o celular ATUAL do cadastro
        (`_gz_celular_do_cadastro_atual`: a mesma regra dos códigos — nem na troca de celular a
        confirmar, nem com fixo no cadastro). Nos outros: o celular CONFIRMADO por código; sem
        ele, o do cadastro do titular."""
        self.ensure_one()
        registro = self.sudo()
        return registro._gz_celular_do_cadastro_atual() or registro._gz_celular_formatado() \
            or registro.titular_id.phone or False

    def _gz_hora_local(self, momento_utc, formato="%d/%m %H:%M"):
        """A hora no fuso da UNIDADE do pedido (`res.company._gz_fuso`), nunca a do usuário ou do
        servidor (A19: para o público e para a rotina o contexto não tem fuso)."""
        if not momento_utc:
            return ""
        momento = fields.Datetime.to_datetime(momento_utc)
        if momento.tzinfo is None:
            momento = momento.replace(tzinfo=pytz.utc)
        empresa = self[:1]._gz_empresa() if self else self.env.company
        return momento.astimezone(empresa._gz_fuso()).strftime(formato)

    def _gz_mensagem_valores(self, momento, contexto=None):
        """As variáveis do momento (§2.9). As de link são funções: o token só nasce se o texto
        usa a variável. Nunca CPF, nascimento, UC, endereço, valor pessoal ou dado de saúde."""
        self.ensure_one()
        registro = self.sudo()
        contexto = contexto or {}
        empresa = registro._gz_empresa()
        recepcao = empresa._gz_adesao_recepcao()
        convenio = registro.titular_vinculo_id.convenio_id or registro.convenio_id
        nome_convenio = convenio._gz_adesao_nome_publico() if convenio else ""
        cadastro = registro.tipo == "cadastro"
        tipo = self.env._("pré-cadastro") if cadastro else self.env._("pedido de inclusão")
        # 1710c (C1-1): a inclusão com troca de celular ainda não confirmada pela equipe não diz o
        # nome do cadastro — quem tem só o CPF do titular e o próprio celular não fica sabendo
        # quem é (o mesmo que o formulário já fazia). {nome} vale "Olá" até a confirmação.
        partes = [] if registro._gz_troca_a_confirmar() else (
            registro.t_nome or registro.titular_id.name or "").split()
        linhas = registro.dependente_ids.filtered(
            lambda l: l.situacao in ("novo", "aguardando", "conferencia", "incluido"))
        primeiros = [(l.nome or "").split()[0].capitalize() for l in linhas
                     if (l.nome or "").split()]
        aprovados = [(l.nome or "").split()[0].capitalize() for l in linhas
                     if (l.nome or "").split() and l.situacao in ("aguardando", "incluido")]
        fotos = dict(registro.FOTOS)
        pedidos = [c for c in (contexto.get("pedidos") or []) if c in fotos]
        if not pedidos and momento != "documento_pedido":
            pedidos = [c for c in registro._gz_docs_pedidos_lista() if c in fotos] \
                or (registro._gz_fotos_faltando() if cadastro else [])
        faltam = _juntar([fotos[c] for c in pedidos])
        # FN4: quem escolheu "Levo na recepção" lê o que levar (não "pelo mesmo link"); o pedido de
        # documento da equipe (com link) continua com a frase do link.
        na_recepcao = (cadastro and registro.docs_escolha == "recepcao" and pedidos
                       and not contexto.get("pedidos") and not registro._gz_docs_pedidos_lista())
        # O link de documentos e a data que a mensagem mostra ("vale até dd/mm", achado 9 da
        # auditoria de 16/10/2026) saem do MESMO instante: a data é o último dia do link, no
        # fuso da unidade (`_gz_docs_vence`).
        desde = fields.Datetime.now()

        def frase_dependentes():
            nomes = _juntar(aprovados)
            # Quem a EQUIPE tirou do pedido (A2 da onda c1, `conferencia.py`): "Davi ficou de
            # fora deste pedido: a recepção explica e ajuda a resolver." Só na mensagem "aprovado".
            fora = registro._gz_frase_fora_do_pedido() if momento == "aprovado" else ""
            if cadastro:
                frase = self.env._("Bem-vindo(a) ao %s! ", com_convenio(nome_convenio))
                if nomes:
                    frase += (self.env._("%s também estão na sua família. ", nomes)
                              if len(aprovados) > 1 else
                              self.env._("%s também está na sua família. ", nomes))
                return frase + fora
            if not nomes:
                return fora
            convenio_frase = com_convenio(nome_convenio)        # FN4: sem "convênio Convênio"
            return (self.env._("%(n)s já estão no seu %(c)s. ", n=nomes, c=convenio_frase)
                    if len(aprovados) > 1 else
                    self.env._("%(n)s já está no seu %(c)s. ", n=nomes, c=convenio_frase)
                    ) + fora

        def validade():
            pedido_assinatura = registro._gz_termo_para_assinar().request_id
            return pedido_assinatura.validade.strftime("%d/%m/%Y") \
                if pedido_assinatura and pedido_assinatura.validade else ""

        def link_dependentes():
            if registro.titular_vinculo_id:
                return self.env["gz.clinica.adesao.convite"]._gz_criar(
                    registro.titular_vinculo_id, origem="recuperacao", adesao=registro)[1]
            base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "")
            return "%s/adesao" % base.rstrip("/")

        return {
            "nome": partes[0].capitalize() if partes else self.env._("Olá"),
            "pedido": registro.name or "",
            "tipo_pedido": tipo,
            "Tipo_pedido": tipo[:1].upper() + tipo[1:],
            "convenio": nome_convenio,
            "unidade": recepcao["nome"],
            # FM2: sem os documentos do cadastro, a conferência não começa — sem horário.
            "prazo": lambda: registro._gz_conferencia_espera_fotos() or registro._gz_quando_confere(),
            "dependentes": _juntar(primeiros),
            "whatsapp_recepcao": recepcao["numero"] or self.env._("pelo telefone da unidade"),
            "link_pedido": registro._gz_link_acompanhar,
            "link_documentos": ((lambda: registro._gz_link_documentos(pedidos, desde=desde))
                                if pedidos else ""),
            "validade_documentos": ((lambda: registro._gz_hora_local(
                registro._gz_docs_vence(desde), "%d/%m")) if pedidos else ""),
            "faltam": faltam,
            "faltam_frase": (registro._gz_docs_frase_recepcao(pedidos) if na_recepcao else
                             self.env._("Para a aprovação, ainda faltam: %s. Você pode enviar pelo "
                                        "mesmo link.", faltam) if faltam else ""),
            "validade": validade,
            "dependentes_frase": frase_dependentes,
            "motivo": (contexto.get("motivo") or "").strip(),
            "observacao": (contexto.get("observacao") or "").strip(),
            # FP1 (H7): o que a recepção corrigiu, em palavras ("endereço e UC").
            "campos": (contexto.get("campos") or "").strip(),
            "codigo": contexto.get("codigo") or "",
            "minutos": contexto.get("minutos") or CODIGO_VALIDADE_MIN,
            "link": registro._gz_link_retomada,
            "link_dependentes": link_dependentes,
            # FM2: o PDF assinado (o link do signatário no gz_sign nasce no envio).
            "link_termo": lambda: registro._gz_link_termo_assinado(contexto.get("contrato_id")),
            "cidade": convenio.gz_adesao_cidade_id.display_name if convenio else "",
            "valor_dependente": self.env["res.partner"]._gz_adesao_valor(convenio) if convenio else "",
        }

    def _gz_mensagem_texto(self, momento, contexto=None):
        """O texto final do momento: o da unidade (ou o padrão) com as variáveis e o rodapé —
        do processo ou da captação. Para a equipe (`resp_*`), o texto interno, sem rodapé."""
        if momento in MOMENTOS_EQUIPE:
            return self._gz_mensagem_equipe(momento, contexto)
        if momento not in MOMENTOS:
            raise ValueError("Momento desconhecido: %r." % momento)
        if momento in MOMENTOS_PESSOA:
            raise ValueError("O momento %s é para uma pessoa: _gz_mensagem_texto_pessoa." % momento)
        self.ensure_one()
        empresa = self.sudo()._gz_empresa()
        texto = empresa._gz_adesao_mensagem(momento)["texto_whatsapp"]
        corpo = _limpar(gz_adesao_formatar(texto, self._gz_mensagem_valores(momento, contexto)))
        return corpo + empresa._gz_adesao_rodape(MOMENTOS[momento]["finalidade"])

    def _gz_mensagem_equipe(self, momento, contexto=None):
        """Texto interno aos responsáveis (fixo; `contexto["texto"]` o substitui), com o link do
        pedido no Odoo. Sem pedido (resumo diário): o link da lista."""
        contexto = contexto or {}
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        if not self:
            corpo = contexto.get("texto") or self.env._("Resumo do autoatendimento.")
            return "%s\n%s/odoo/clinica-autoatendimento" % (corpo, base)
        self.ensure_one()
        registro = self.sudo()
        corpo = contexto.get("texto")
        if not corpo:
            resumo = registro._gz_resumo()
            dados = {"t": self.env._("Pré-cadastro") if registro.tipo == "cadastro"
                     else self.env._("Pedido de inclusão"),
                     "p": registro.name or "", "n": registro.t_nome or resumo["titular"],
                     "c": resumo["convenio"]}
            if momento == "resp_conferir":
                corpo = self.env._("Para conferir: %(t)s %(p)s de %(n)s (%(c)s). Prazo: %(q)s.",
                                   q=registro._gz_hora_local(registro.prazo_em) or "—", **dados)
            elif momento == "resp_atrasada":
                corpo = self.env._("ATRASADA: %(t)s %(p)s de %(n)s (%(c)s) passou do prazo de "
                                   "conferência.", **dados)
            elif momento == "resp_parado":
                corpo = self.env._("Termo sem assinatura: %(t)s %(p)s de %(n)s (%(c)s), enviado em "
                                   "%(d)s. Ligue para a família, reenvie o termo ou encerre o "
                                   "pedido.", d=registro._gz_hora_local(
                                       registro.primeiro_envio_em or registro.enviada_em,
                                       "%d/%m") or "—", **dados)
            elif momento == "resp_ligar":
                corpo = self.env._("Ligar para a família: %(t)s %(p)s de %(n)s (%(c)s). %(m)s",
                                   m=(contexto.get("motivo") or "").strip(), **dados).strip()
            else:
                corpo = self.env._("Autoatendimento: %(t)s %(p)s de %(n)s (%(c)s).", **dados)
        return "%s\n%s" % (corpo, registro._gz_link())


class ResCompanyMensagens(models.Model):
    _inherit = "res.company"

    def _gz_adesao_valor_previa(self):
        """O {valor_dependente} da prévia das Mensagens ao associado (obra 2811, D2): o preço do
        convênio que esta unidade atende (`res.partner.valor_dependente`, a fonte única do preço),
        no mesmo formato da mensagem real (`_gz_adesao_valor`). Antes era "R$ 18,00" fixo, um
        preço que nenhuma unidade cobra. Sem convênio com preço, o exemplo fictício de `EXEMPLO`
        ("R$ XX,XX"), que ninguém confunde com um preço."""
        self.ensure_one()
        Parceiro = self.env["res.partner"].sudo()
        convenio = Parceiro.search([
            ("is_convenio", "=", True), ("convenio_company_id", "=", self.id),
            ("valor_dependente", ">", 0)], order="gz_adesao_ativo desc, id", limit=1)
        return Parceiro._gz_adesao_valor(convenio) if convenio else EXEMPLO["valor_dependente"]

    def _gz_adesao_mensagem(self, momento):
        """A configuração do momento nesta unidade: {"ativo", "texto_whatsapp", "tela_titulo",
        "tela_texto"} — o registro, ou o padrão do código (texto vazio = padrão). Não grava."""
        self.ensure_one()
        if momento not in MOMENTOS:
            raise ValueError("Momento desconhecido: %r." % momento)
        dados = MOMENTOS[momento]
        registro = self.env["gz.clinica.adesao.mensagem"].sudo().search(
            [("company_id", "=", self.id), ("momento", "=", momento)], limit=1)
        tela = momento in MOMENTOS_COM_TELA

        def texto(campo, chave):
            proprio = registro[campo] if registro else False
            return proprio if (proprio or "").strip() else (dados.get(chave) or False)

        return {
            "ativo": registro.ativo if registro else dados["ativo"],
            "texto_whatsapp": texto("texto_whatsapp", "texto"),
            "tela_titulo": texto("tela_titulo", "tela_titulo") if tela else False,
            "tela_texto": texto("tela_texto", "tela_texto") if tela else False,
        }

    def _gz_adesao_mensagens_garantir(self):
        """Cria, nestas unidades, os momentos que faltam (ligados conforme o padrão do código, com
        os textos vazios = padrão). Devolve todas as mensagens delas."""
        Mensagem = self.env["gz.clinica.adesao.mensagem"].sudo()
        if not self:
            return Mensagem
        existentes = Mensagem.search([("company_id", "in", self.ids)])
        tem = {(m.company_id.id, m.momento) for m in existentes}
        novas = [{"company_id": empresa.id, "momento": momento, "ativo": dados["ativo"]}
                 for empresa in self for momento, dados in MOMENTOS.items()
                 if (empresa.id, momento) not in tem]
        if novas:
            existentes |= Mensagem.create(novas)
        return existentes

    @api.model
    def _gz_adesao_mensagens_semear(self):
        """Na instalação e em toda atualização (data/dados.xml): as mensagens de toda unidade."""
        self.sudo().search([])._gz_adesao_mensagens_garantir()
        return True

    def _gz_adesao_rodape(self, finalidade=FINALIDADE_PROCESSO):
        """O rodapé desta unidade, já com a separação: processo (frase fixa + recepção DESTA
        unidade) ou captação ("geral": a linha de SAIR)."""
        self.ensure_one()
        recepcao = self._gz_adesao_recepcao()
        return montar_rodape(self.env, finalidade, recepcao["nome"], recepcao["numero"],
                             recepcao["horario"])


class ResConfigSettingsMensagens(models.TransientModel):
    _inherit = "res.config.settings"

    gz_adesao_rodape_previa = fields.Text(
        "Rodapé das mensagens", compute="_compute_gz_adesao_rodape_previa",
        help="Como termina toda mensagem do processo nesta unidade. Não se edita: é montado do "
             "nome da unidade, do WhatsApp e do horário da recepção acima.")

    @api.depends("company_id", "gz_adesao_nome_unidade", "gz_adesao_whatsapp_recepcao",
                 "gz_adesao_whatsapp_suporte", "gz_adesao_recepcao_horario")
    def _compute_gz_adesao_rodape_previa(self):
        for rec in self:
            numero = escolher_numero(rec.gz_adesao_whatsapp_recepcao,
                                     rec.gz_adesao_whatsapp_suporte, rec.company_id.phone)[0]
            unidade = (rec.gz_adesao_nome_unidade or "").strip() or rec.company_id.name or ""
            horario = (rec.gz_adesao_recepcao_horario or "").strip().rstrip(".")
            rec.gz_adesao_rodape_previa = montar_rodape(
                self.env, FINALIDADE_PROCESSO, unidade, numero, horario).strip()

    def action_gz_adesao_mensagens(self):
        """"Mensagens ao associado →": as da unidade ATIVA, garantindo um registro por momento."""
        self.ensure_one()
        empresa = self.company_id or self.env.company
        empresa._gz_adesao_mensagens_garantir()
        acao = self.env["ir.actions.act_window"]._for_xml_id(
            "gz_clinica_adesao.action_gz_adesao_mensagens")
        acao.update({
            "name": self.env._("Mensagens ao associado — %s", empresa._gz_adesao_nome_unidade()),
            "domain": [("company_id", "=", empresa.id)],
            "context": {"default_company_id": empresa.id},
        })
        return acao

import hmac
import logging
import json
from odoo import http, fields as odoo_fields
from odoo.exceptions import ConcurrencyError
from odoo.http import request, Response
from odoo.service.model import PG_CONCURRENCY_EXCEPTIONS_TO_RETRY

from ..models.wl_consent import PALAVRAS_SAIDA_PADRAO

_logger = logging.getLogger(__name__)

# ── Conflito de concorrência (pacote 0811p, WPP-2; porte do `gz_base/isolado.py` do Odoo 20) ───
# O webhook respondia 200 a QUALQUER erro, inclusive o "could not serialize" de quando a rotina da
# fila escreve na mesma consulta: a resposta do paciente se perdia em silêncio, e o `retrying()` do
# Odoo — que repete a requisição inteira até 5 vezes (`odoo/service/model.py`, chamado em
# `odoo/http.py`) — nunca disparava, porque a exceção não subia. O conflito agora SOBE; o resto
# continua 200 (a Meta desliga o webhook depois de muitas falhas, e erro nosso não é do provedor).
#: o que o `retrying()` do Odoo 19 repete
ERROS_PARA_REPETIR = tuple(PG_CONCURRENCY_EXCEPTIONS_TO_RETRY) + (ConcurrencyError,)


def concorrencia(erro):
    """O erro de concorrência em `erro` ou na cadeia dele (`__cause__`/`__context__`), ou None."""
    vistos, pendentes = set(), [erro]
    while pendentes:
        atual = pendentes.pop(0)
        if atual is None or id(atual) in vistos:
            continue
        if isinstance(atual, ERROS_PARA_REPETIR):
            return atual
        vistos.add(id(atual))
        pendentes.extend((atual.__cause__, atual.__context__))
    return None


def sobe_se_concorrencia(erro):
    """Primeira linha do `except` amplo de um webhook: relança o conflito de concorrência (o Odoo
    repete a requisição); qualquer outro erro segue para o `except`."""
    repetir = concorrencia(erro)
    if repetir is not None:
        raise repetir


#: o servidor do JID que é telefone (`5548...@s.whatsapp.net`); `@lid`, `@g.us` e outros não são
SERVIDORES_DE_TELEFONE = ("s.whatsapp.net", "c.us")


class WlWebhookController(http.Controller):
    """
    Recebe eventos da Evolution API em tempo real via webhook.

    Configurar na Evolution API (o "Criar Instância" das Configurações faz isto
    sozinho, `wl_config._setup_evolution_webhook`):
    POST /webhook/set/<instance>
    {
        "url": "https://seuodoo.com/wl/webhook/evolution?token=...",
        "events": ["MESSAGES_UPSERT", "MESSAGES_UPDATE", "GROUP_PARTICIPANTS_UPDATE",
                   "CONNECTION_UPDATE", "QRCODE_UPDATED"]
    }
    Sem CONNECTION_UPDATE, ninguém sabe pelo webhook que o WhatsApp caiu (quem
    envia ainda percebe pela falha: `wl.conexao`).
    """

    @http.route('/wl/webhook/evolution', type='http', auth='public',
                methods=['POST'], csrf=False)
    def evolution_webhook(self, **kwargs):
        # ── Portão: FECHADO por padrão ────────────────────────────────
        #
        # A versão anterior aceitava TUDO quando não havia token
        # configurado, "para não travar quem está configurando pela
        # primeira vez". O efeito real era outro: base recém-instalada,
        # ou base em que alguém apagou o parâmetro, ficava com a rota
        # aberta para a internet — e esta rota registra opt-out, cria
        # lead e altera estado de campanha a partir do payload.
        #
        # O parâmetro é criado sozinho em `_setup_evolution_webhook`, e a
        # migração 19.0.7.1.0 o gera para quem já roda. Não há mais o
        # cenário legítimo de "ainda não existe token".
        #
        # `compare_digest` e não `!=`: comparação comum vaza o número de
        # caracteres corretos pelo tempo de resposta. É a mesma regra que
        # `gz_emissao_notas_focus` e o `api_v1` já seguem nesta casa.
        expected_token = request.env['ir.config_parameter'].sudo().get_param(
            'wl.webhook_secret', ''
        )
        if not expected_token:
            _logger.error(
                'WL Webhook: `wl.webhook_secret` não está configurado — '
                'TODAS as requisições serão recusadas. Rode "Criar '
                'Instância" ou defina o parâmetro à mão.')
            return Response('Forbidden', status=403)

        # O token vem na query string porque é o que a Evolution API
        # aceita: o `webhook/set` dela não permite cabeçalho próprio.
        # Query string vaza em log de acesso e em log de proxy — por
        # isso o valor é rotacionável e nunca aparece em log NOSSO.
        recebido = kwargs.get('token') or ''
        if not hmac.compare_digest(str(recebido), str(expected_token)):
            _logger.warning(
                'WL Webhook: requisição rejeitada — token inválido ou ausente.')
            return Response('Forbidden', status=403)

        try:
            raw_body = request.httprequest.get_data()
            body = json.loads(raw_body.decode('utf-8'))
            event = body.get('event', '')
            data  = body.get('data', {})

            # Loga o TIPO do evento, nunca o conteúdo.
            #
            # A versão anterior despejava o payload bruto de
            # `messages.upsert` em nível INFO, sob a etiqueta
            # "DIAGNÓSTICO TEMPORÁRIO" — e o payload traz o TEXTO da
            # mensagem do paciente e o número dele. Log de servidor é
            # lido por quem opera a máquina, vai para backup e sai da
            # base sem passar por nenhuma das proteções que o resto do
            # sistema aplica a dado pessoal.
            #
            # O tamanho e as chaves de primeiro nível bastam para
            # diagnosticar formato — que era o propósito declarado.
            _logger.info(
                'WL Webhook: evento %s (%s bytes, chaves: %s)',
                event, len(raw_body),
                ','.join(sorted(body.keys())) if isinstance(body, dict) else '?')
            if _logger.isEnabledFor(logging.DEBUG):
                # Em DEBUG, e só nele: quem liga DEBUG em produção está
                # tomando uma decisão consciente sobre isso.
                _logger.debug('WL Webhook: estrutura de %s → %s', event,
                              json.dumps(body)[:2000])

            # Evolution API v2.3+ pode usar tanto uppercase quanto lowercase nos eventos
            event_upper = event.upper().replace('.', '_')

            # Savepoint (WPP-2): um erro de banco que não é conflito desfaz só o evento, e a
            # transação segue utilizável para o 200.
            with request.env.cr.savepoint():
                if event_upper == 'MESSAGES_UPSERT':
                    # data pode ser lista (v2.3+) ou dict (v2.2.x)
                    if isinstance(data, list):
                        for item in data:
                            self._handle_message(item)
                    else:
                        self._handle_message(data)
                elif event_upper == 'MESSAGES_UPDATE':
                    # Confirmação de entrega/leitura (ACK) — atualiza campanhas
                    if isinstance(data, list):
                        for item in data:
                            self._handle_message_ack(item)
                    else:
                        self._handle_message_ack(data)
                elif event_upper == 'GROUP_PARTICIPANTS_UPDATE':
                    self._handle_participants_update(data)
                elif event_upper == 'CONNECTION_UPDATE':
                    self._handle_connection_update(data)
                elif event_upper == 'QRCODE_UPDATED':
                    self._handle_qrcode_updated(data)
                else:
                    # Loga eventos desconhecidos para diagnóstico
                    _logger.info('WL Webhook: evento não tratado → %s', event)

        except Exception as e:
            # WPP-2: conflito de concorrência sobe (o Odoo repete a requisição); o resto, 200.
            sobe_se_concorrencia(e)
            _logger.error('WL Webhook: erro ao processar evento: %s', str(e), exc_info=True)

        return request.make_json_response({'status': 'ok'}, status=200)

    # ── Mensagens recebidas ────────────────────────────────────────────────
    @staticmethod
    def _evo_remetente(data):
        """O CELULAR de quem mandou a mensagem individual, ou "" quando a Evolution não o informou.

        Pacote 0811p, WPP-1 (porte do `_evo_identity` do Odoo 20): desde a migração do WhatsApp
        para LID, o `remoteJid` pode chegar como `xxxx@lid` — um identificador, não um telefone. O
        celular, quando a Evolution o conhece, vem em `remoteJidAlt` ou `senderPn` (na `key` ou no
        topo do evento). Antes cortava-se no "@" e os dígitos do LID viravam "telefone": o "PARAR"
        ficava gravado no LID (o paciente continuava recebendo no celular), a resposta "Confirmo"
        não achava a consulta e nascia um contato com o LID no lugar do número.

        Telefone é só o JID `@s.whatsapp.net`/`@c.us` (ou só dígitos, o formato antigo que a rota
        sempre aceitou). Uma função só: a rota da clínica (`gz_clinica_whatsapp`) usa esta."""
        if not isinstance(data, dict):
            return ""
        key = data.get('key') or {}
        candidatos = (key.get('remoteJid'), key.get('remoteJidAlt'), data.get('remoteJidAlt'),
                      key.get('senderPn'), data.get('senderPn'))
        for jid in candidatos:
            if not jid or not isinstance(jid, str):
                continue
            usuario, arroba, servidor = jid.partition('@')
            if arroba and servidor not in SERVIDORES_DE_TELEFONE:
                continue                     # @lid, @g.us, @broadcast: não é telefone
            telefone = usuario.split(':')[0]  # "5548...:12@s.whatsapp.net" (aparelho)
            if telefone.isdigit():
                return telefone
        return ""

    def _handle_direct_message(self, data):
        """Trata mensagem individual (não-grupo) recebida.

        Dois propósitos:
        1. Detectar palavras-chave de opt-out digitadas em resposta a
           uma campanha.
        2. Se configurado, criar automaticamente uma oportunidade no
           CRM quando a mensagem vier de um número desconhecido.

        Não espelha no Discuss (isso é exclusivo de mensagens de grupo).
        """
        message = data.get('message', {})
        key = data.get('key', {})

        if key.get('fromMe'):
            return

        # WPP-1: o celular, nunca o LID. Sem celular, nada é gravado (opt-out, contato, CRM).
        sender_phone = self._evo_remetente(data)
        if not sender_phone:
            if key.get('remoteJid'):
                _logger.info('WL Webhook: mensagem sem o telefone do remetente (só o LID) — '
                             'ignorada.')
            return

        text = (
            message.get('conversation')
            or message.get('extendedTextMessage', {}).get('text')
            or ''
        ).strip()
        if not text:
            return

        env = request.env
        env['wl.lead'].sudo().touch_inbound(sender_phone)

        if self._e_pedido_de_saida(env, text):
            self._register_opt_out(env, sender_phone)
            return

        # Resposta a uma régua tem prioridade sobre criar lead: quem
        # respondeu "SIM" à confirmação de consulta não é contato novo,
        # e virar oportunidade de CRM seria ruído para o comercial.
        if self._rotear_resposta_de_regua(env, sender_phone, text):
            return

        self._maybe_create_crm_lead(env, sender_phone, text)

    @staticmethod
    def _rotear_resposta_de_regua(env, telefone, texto):
        """Entrega a resposta ao registro que a régua abordou.

        Sem isto, a régua manda "responda SIM para confirmar" e a
        resposta cai no vazio — a recepção continua ligando para quem já
        confirmou, e a pesquisa de satisfação vira uma pergunta que
        ninguém lê. O ciclo só fecha quando a resposta volta ao
        registro.

        Plugável: o webhook não conhece consulta nem NPS. Ele encontra o
        envio pendente, chama o handler que a régua declarou, e o
        domínio interpreta. Se o gz_automation não estiver instalado, o
        modelo não existe e nada acontece.

        Só o envio MAIS RECENTE ainda sem resposta. Paciente com duas
        consultas na semana responde uma vez; casar com a abordagem mais
        nova é a leitura certa.
        """
        Envio = env.get("gz.regua.envio")
        if Envio is None:
            return False

        Lead = env["wl.lead"]
        normalizado = Lead.normalize_phone(telefone)
        if not normalizado:
            return False

        envio = Envio.sudo().search([
            ("phone", "in", (telefone, normalizado)),
            ("state", "=", "enviado"),
            ("regua_id.aguarda_resposta", "=", True),
        ], order="create_date desc", limit=1)
        if not envio:
            return False

        registro = env.get(envio.res_model)
        if registro is None:
            return False
        alvo = registro.sudo().browse(envio.res_id).exists()
        if not alvo:
            return False

        tratou = False
        for metodo, fonte in (("gz_registrar_confirmacao", "consulta_proxima"),
                              ("gz_registrar_nps", "consulta_finalizada")):
            if fonte in (envio.regua_id.fonte or "") and hasattr(alvo, metodo):
                tratou = getattr(alvo, metodo)(texto)
                break

        # Registra a resposta mesmo quando não foi interpretada: "talvez"
        # ou uma dúvida também são informação, e alguém precisa ver.
        envio.registrar_resposta(texto)
        return tratou

    @staticmethod
    def _e_pedido_de_saida(env, texto):
        """Reconhece pedido de descadastro com tolerância.

        A versão anterior comparava por IGUALDADE exata contra a lista
        de palavras-chave. Na prática as pessoas não escrevem "PARAR" e
        nada mais — escrevem "parar!", "quero parar", "para de mandar
        msg", "SAIR POR FAVOR". Nenhuma delas era reconhecida, e o
        cliente que pediu para sair continuava recebendo.

        Isso importa mais do que parece: a métrica que a Meta usa para
        derrubar um número não é volume, é TAXA DE BLOQUEIO. Quem pede
        para sair e continua recebendo bloqueia — e cada bloqueio conta
        contra a qualidade do número. Opt-out que não funciona é o
        caminho mais curto para perder o canal.

        A comparação agora: normaliza acento e pontuação, e procura a
        palavra-chave como PALAVRA INTEIRA em qualquer posição do texto.
        Palavra inteira, e não substring, para "separar" ou "disparar"
        não dispararem o opt-out por conterem "parar".

        Limite deliberado: mensagens com mais de 60 caracteres não são
        avaliadas. Pedido de saída é curto; texto longo que menciona
        "cancelar" costuma ser sobre o pedido do cliente, não sobre a
        lista de transmissão.

        CANCELAR e REMOVER saíram da lista padrão em 19.0.7.10.0 (decisão
        do dono D4, 15/10/2026): mesmo curtas, "quero cancelar" e "remover
        meu filho" são conversa de um pedido do autoatendimento, e viravam
        opt-out global. O padrão mora em `wl_consent.PALAVRAS_SAIDA_PADRAO`,
        o mesmo da tela de Configurações.
        """
        import re
        import unicodedata

        if not texto or len(texto) > 60:
            return False

        bruto = env['ir.config_parameter'].sudo().get_param(
            'wl.opt_out_keywords', PALAVRAS_SAIDA_PADRAO)

        def normaliza(valor):
            sem_acento = ''.join(
                c for c in unicodedata.normalize('NFD', valor)
                if unicodedata.category(c) != 'Mn')
            return re.sub(r'[^A-Z0-9 ]+', ' ', sem_acento.upper())

        alvo = normaliza(texto)
        palavras = set(alvo.split())
        for chave in bruto.split(','):
            chave = normaliza(chave).strip()
            if not chave:
                continue
            if ' ' in chave:                 # chave com mais de uma palavra
                if chave in alvo:
                    return True
            elif chave in palavras:          # palavra inteira
                return True
        return False

    def _register_opt_out(self, env, sender_phone):
        env['wl.consent'].sudo().set_state(
            sender_phone, 'opted_out', source='Palavra-chave no WhatsApp'
        )
        _logger.info('WL Webhook: opt-out registrado via palavra-chave → %s', sender_phone)
        self._responder_opt_out(env, sender_phone)

    @staticmethod
    def _responder_opt_out(env, telefone):
        """A resposta automática ao "PARAR" (`wl.opt_out_auto_reply`), pela porta segura.

        Pacote 0811p, WPP-4: saía por `get_provider().send_text` direto — furava o MODO TESTE (em
        homologação ia ao número real do paciente), o teto por hora e o log. Agora sai por
        `send_text_safe`, que aplica o modo restrito (não sai: é automática), o modo teste, o teto
        e o log (`source="wl_optout"`). Finalidade "processo": a pessoa acabou de pedir para sair —
        a confirmação é do processo que ela começou, e o opt-out recém-gravado não a bloqueia
        (como a resposta direta de antes). Uma função só para as duas rotas (Evolution e Meta).

        Em savepoint: a falha da resposta não desfaz o opt-out já gravado; o conflito de
        concorrência sobe (WPP-2)."""
        resposta = env['ir.config_parameter'].sudo().get_param('wl.opt_out_auto_reply', '')
        if not resposta:
            return
        from ..models.wl_provider import FINALIDADE_PROCESSO, send_text_safe
        try:
            with env.cr.savepoint():
                resultado = send_text_safe(env, telefone, resposta, source='wl_optout',
                                           finalidade=FINALIDADE_PROCESSO)
        except Exception as exc:  # noqa: BLE001 — a resposta não derruba o opt-out
            sobe_se_concorrencia(exc)
            _logger.warning('WL Webhook: falha ao responder o opt-out: %s', exc)
            return
        _logger.info('WL Webhook: resposta ao opt-out → %s', resultado.get('status'))

    def _maybe_create_crm_lead(self, env, sender_phone, text):
        """Cria uma oportunidade no CRM se: (1) a funcionalidade está
        habilitada em Configurações, (2) o módulo CRM está instalado
        neste banco, e (3) o telefone não corresponde a nenhum contato
        ou lead do WhatsApp já conhecido."""
        auto_create = env['ir.config_parameter'].sudo().get_param(
            'wl.auto_create_crm_lead', 'False'
        ) == 'True'
        if not auto_create:
            return

        # Verificação defensiva: só tenta usar crm.lead se o módulo
        # CRM estiver de fato instalado — não é dependência obrigatória
        # do Whats MKT.
        try:
            CrmLead = env['crm.lead']
        except KeyError:
            return

        normalized = env['wl.lead'].normalize_phone(sender_phone)
        if not normalized:
            return

        known_partner = env['res.partner'].sudo().search([
            ('phone', '=', normalized),
        ], limit=1)
        if known_partner:
            return

        known_lead = env['wl.lead'].sudo().search([
            ('phone', '=', normalized),
        ], limit=1)
        if known_lead:
            return

        existing_crm_lead = CrmLead.sudo().search([
            ('phone', '=', normalized),
        ], limit=1)
        if existing_crm_lead:
            return

        new_crm_lead = CrmLead.sudo().create({
            'name': 'WhatsApp — %s' % normalized,
            'phone': normalized,
            'description': text[:500],
            'type': 'lead',
        })
        env['wl.lead'].sudo().create({
            'name': normalized,
            'phone': normalized,
            'crm_lead_id': new_crm_lead.id,
            'state': 'active',
        })
        _logger.info(
            'WL Webhook: lead de CRM criado e vinculado automaticamente → %s',
            normalized,
        )

    def _handle_message(self, data):
        """
        Espelha mensagens do grupo WhatsApp no canal do Discuss.
        """
        message = data.get('message', {})
        key     = data.get('key', {})

        # Só processa mensagens de grupo a partir daqui — mensagens
        # diretas (individuais) são tratadas separadamente logo abaixo,
        # principalmente para detectar palavras-chave de opt-out.
        remote_jid = key.get('remoteJid', '')
        if not remote_jid.endswith('@g.us'):
            self._handle_direct_message(data)
            return

        # Ignora mensagens enviadas pelo próprio bot (evita loop)
        if key.get('fromMe'):
            _logger.info('WL Webhook: ignorando mensagem própria → fromMe=True')
            return

        group_jid    = remote_jid
        # Evolution v2.3+ usa @lid nos participantes de grupo — normaliza qualquer formato
        sender_jid   = data.get('participant', '') or key.get('participant', '')
        # Remove qualquer sufixo de JID: @s.whatsapp.net, @c.us, @lid
        sender_phone = sender_jid.split('@')[0] if '@' in sender_jid else sender_jid
        push_name    = data.get('pushName') or sender_phone

        _logger.info(
            'WL Webhook: mensagem de grupo → group=%s sender_jid=%s sender_phone=%s pushName=%s',
            group_jid, sender_jid, sender_phone, push_name
        )
        if sender_phone:
            request.env['wl.lead'].sudo().touch_inbound(sender_phone)

        # Extrai texto da mensagem (suporta texto simples e extended)
        text = (
            message.get('conversation')
            or message.get('extendedTextMessage', {}).get('text')
            or '[Mídia]'
        )

        # Busca o grupo cadastrado no Odoo
        wl_group = request.env['wl.group'].sudo().search([
            ('whatsapp_group_id', '=', group_jid)
        ], limit=1)

        if not wl_group:
            _logger.info('WL Webhook: grupo não gerenciado neste Odoo → %s', group_jid)
            return  # Grupo não gerenciado por este lançamento

        # Garante que o canal do Discuss existe
        channel = wl_group.sudo()._get_or_create_discuss_channel()

        # Busca ou cria parceiro para o remetente (pelo número, ignorando sufixo @lid)
        partner = request.env['res.partner'].sudo().search([
            ('phone', '=', sender_phone)
        ], limit=1)
        if not partner:
            partner = request.env['res.partner'].sudo().create({
                'name':  push_name,
                'phone': sender_phone,
            })
            _logger.info('WL Webhook: parceiro criado → %s (%s)', push_name, sender_phone)

        # Posta a mensagem no canal do Discuss
        # Flag wl_from_whatsapp=True evita que o override reenvie ao WhatsApp (loop)
        channel.sudo().with_context(wl_from_whatsapp=True).message_post(
            body=text,
            author_id=partner.id,
            message_type='comment',
            subtype_xmlid='mail.mt_comment',
        )

        _logger.info(
            'WL Webhook: mensagem postada no Discuss → canal=%s texto="%s" autor=%s',
            channel.name, text[:60], push_name
        )

        # Atualiza lead se existir
        lead = request.env['wl.lead'].sudo().search([
            ('phone', '=', sender_phone),
            ('group_id', '=', wl_group.id),
        ], limit=1)
        if lead and lead.name in ('Desconhecido', 'Lead via link', sender_phone):
            lead.sudo().write({'name': push_name})

    # ── ACK de mensagem — atualiza status de campanhas ──────────────────
    def _handle_message_ack(self, data):
        """Trata evento MESSAGES_UPDATE (confirmação de entrega/leitura).

        A Evolution API envia o status numérico do WhatsApp:
          1 = enviado (pending/server ack)
          2 = entregue ao dispositivo (delivery ack)
          3 = lido (read ack)
        Localiza o destinatário de campanha pelo ID da mensagem
        (provider_message_id) e atualiza seu estado, sem nunca
        retroceder um estado já mais avançado (ex: não volta de
        'read' para 'delivered' se um evento chegar fora de ordem).
        """
        try:
            key_id = (data.get('keyId') or data.get('key', {}).get('id') or '')
            status = data.get('status')
            if not key_id or status is None:
                return

            # Mapa de status numérico → nome do nosso campo de estado
            status_map = {2: 'delivered', 3: 'read', 4: 'read'}
            new_state = status_map.get(int(status)) if str(status).isdigit() else (
                {'DELIVERY_ACK': 'delivered', 'READ': 'read'}.get(str(status).upper())
            )
            if not new_state:
                return

            # Ordem de progresso, para não retroceder o estado
            rank = {'pending': 0, 'sent': 1, 'delivered': 2, 'read': 3, 'failed': -1}

            recipient = request.env['wl.campaign.recipient'].sudo().search([
                ('provider_message_id', '=', key_id),
            ], limit=1)
            if not recipient:
                return

            if rank.get(new_state, 0) > rank.get(recipient.state, 0):
                recipient.write({'state': new_state})
                _logger.info(
                    'WL Webhook: destinatário %s → %s (mensagem %s)',
                    recipient.id, new_state, key_id,
                )
        except Exception as e:
            sobe_se_concorrencia(e)        # WPP-2: o conflito sobe para o Odoo repetir
            _logger.error('WL Webhook: erro ao processar ACK: %s', str(e), exc_info=True)

    # ── Participantes — entrada e saída ────────────────────────────────────
    def _handle_participants_update(self, data):
        """
        Atualiza leads quando alguém entra ou sai do grupo.
        """
        group_jid = data.get('id', '')
        action    = data.get('action', '')  # 'add', 'remove', 'promote', 'demote'
        participants = data.get('participants', [])

        wl_group = request.env['wl.group'].sudo().search([
            ('whatsapp_group_id', '=', group_jid)
        ], limit=1)

        if not wl_group:
            return

        for participant_jid in participants:
            phone = participant_jid.replace('@s.whatsapp.net', '').replace('@c.us', '')

            if action == 'add':
                # Busca lead existente (pode ter sido criado pelo redirect)
                lead = request.env['wl.lead'].sudo().search([
                    ('phone', '=', phone),
                    ('group_id', '=', wl_group.id),
                ], limit=1)

                if lead:
                    # Atualiza o lead pendente
                    if lead.phone == 'pendente':
                        lead.sudo().write({
                            'phone':     phone,
                            'state':     'active',
                            'joined_at': odoo_fields.Datetime.now(),
                        })
                else:
                    # Cria novo lead (entrou pelo link direto sem passar pelo redirect)
                    request.env['wl.lead'].sudo().create({
                        'phone':     phone,
                        'name':      phone,
                        'group_id':  wl_group.id,
                        'state':     'active',
                        'joined_at': odoo_fields.Datetime.now(),
                    })

                wl_group.sudo()._recompute_state()

            elif action == 'remove':
                lead = request.env['wl.lead'].sudo().search([
                    ('phone', '=', phone),
                    ('group_id', '=', wl_group.id),
                    ('state', '=', 'active'),
                ], limit=1)
                if lead:
                    lead.sudo().action_mark_exited()

    # ── Estado da conexão WhatsApp ─────────────────────────────────────────
    def _handle_connection_update(self, data):
        """
        Mudança no estado da conexão WhatsApp da instância (`connection.update`).
        Estados possíveis: open (conectado), close (desconectado), connecting.

        Onda c1 (FC3, 17/10/2026; auditoria funcional 1710b, A3): além do log, o
        estado vai para `wl.conexao`, que chama o gancho `_wl_conexao_mudou` só
        na troca (caiu ↔ voltou) — quem depende do WhatsApp (a fila do
        autoatendimento) pausa, avisa e retoma. Antes o aviso ficava só no log:
        a fila gastava as tentativas com o WhatsApp fora e dava as mensagens
        por perdidas, sem ninguém saber por quê.

        O código do motivo vem em `statusReason` (Evolution v2); o formato
        antigo do Baileys (`lastDisconnect.error.output.statusCode`) continua
        valendo.
        """
        if not isinstance(data, dict):
            return
        state = data.get('state', '')
        instance = data.get('instance', '')
        _logger.info('WL Evolution [%s]: conexão WhatsApp → %s', instance, state)

        reason = data.get('statusReason')
        if reason in (None, ''):
            ultimo = data.get('lastDisconnect') or {}
            reason = (((ultimo.get('error') or {}).get('output') or {}).get('statusCode', '')
                      if isinstance(ultimo, dict) else '')
        if state == 'open':
            _logger.info('WL Evolution [%s]: WhatsApp conectado com sucesso!', instance)
        elif state == 'close':
            _logger.warning('WL Evolution [%s]: WhatsApp desconectado. Código: %s', instance, reason)
        request.env['wl.conexao'].sudo()._wl_conexao_evento(state, instancia=instance,
                                                            codigo=reason)

    def _handle_qrcode_updated(self, data):
        """
        Loga quando um novo QR Code é gerado (após expirar).
        O usuário precisa ir em '📱 Conectar / QR Code' para obter o novo QR.
        """
        instance = data.get('instance', '')
        _logger.info('WL Evolution [%s]: novo QR Code gerado — acesse Configurações para escanear.', instance)

    # ── Webhook de saída — Discuss → WhatsApp ──────────────────────────────
    # Quando alguém responde no Discuss, a mensagem vai para o WhatsApp
    # Isso é feito via override do message_post no wl_group
    # Ver: wl_group.py → action_send_message_to_group

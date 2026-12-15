# Copyright (C) 2025 Geovane Zomer
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# Camada de provedor: abstrai o envio de mensagens WhatsApp atrás de uma
# interface única, independente de usar a Evolution API (self-hosted) ou
# a API oficial da Meta (WhatsApp Cloud API). Qualquer parte do sistema
# que precise mandar uma mensagem — campanha em massa, disparo unitário,
# lembrete automático de outro módulo — usa `WlProvider.send()` e não
# precisa saber qual provedor está configurado.

import base64
import calendar
import logging
import mimetypes
import threading
import time

import requests
from urllib3.exceptions import ConnectTimeoutError, NewConnectionError

from odoo import _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 15
#: FW2 (22/10/2026): o CÓDIGO de validação não espera o provedor — conectar em até 2 s e a resposta
#: em até 3 s (no máximo ~5 s ao todo). Passou disso, o envio conta como falha e abre o disjuntor.
TIMEOUT_CODIGO = (2, 3)


class WlProviderError(Exception):
    """Erro de envio reportado pelo provedor (Evolution ou Meta).

    `uncertain` (pacote 0811p, WPP-3; porte do `providers.py` do Odoo 20): o pedido de ENVIO pode
    ter chegado ao provedor e a resposta se perdeu (tempo de leitura esgotado, conexão caída no
    meio, 5xx). Repetir sozinho pode mandar a mensagem duas vezes: quem tem fila marca falha
    "confira antes de reenviar". `code`: o status HTTP, quando houve resposta."""

    def __init__(self, message="", code=None, uncertain=False):
        super().__init__(message)
        self.code = code
        self.uncertain = bool(uncertain)


#: o sufixo do erro de ENVIO que pode ter saído (o texto do erro vai à tela da fila)
TALVEZ_SAIU = "a mensagem pode ter sido entregue; confira antes de reenviar."


def nada_saiu(exc):
    """True quando a exceção de rede prova que o pedido NÃO saiu: a conexão nem abriu (tempo de
    CONEXÃO, recusa, DNS, TLS, URL inválida). Tempo de LEITURA esgotado, conexão derrubada no meio
    ou corpo truncado: o pedido saiu e a resposta se perdeu — indefinido."""
    if isinstance(exc, requests.exceptions.ConnectTimeout):
        return True
    if isinstance(exc, (requests.exceptions.ReadTimeout,
                        requests.exceptions.ChunkedEncodingError)):
        return False
    if isinstance(exc, (requests.exceptions.SSLError, requests.exceptions.InvalidURL,
                        requests.exceptions.MissingSchema, requests.exceptions.InvalidSchema)):
        return True
    if isinstance(exc, requests.exceptions.ConnectionError):
        causa = exc.args[0] if exc.args else None
        causa = getattr(causa, "reason", causa)
        return isinstance(causa, (NewConnectionError, ConnectTimeoutError))
    return False


def _erro_de_rede(exc, quem):
    """A exceção de rede de um ENVIO traduzida: `uncertain` quando o pedido pode ter saído.
    O texto mantém o erro original (o `classificar_falha` do disjuntor lê "timed out", "max retries
    exceeded"...) e, no indefinido, diz "resposta perdida" (também lido como falha de conexão)."""
    if nada_saiu(exc):
        return WlProviderError(_("%(quem)s inacessível: %(erro)s") % {"quem": quem, "erro": exc})
    return WlProviderError(
        _("%(quem)s: resposta perdida (%(tipo)s: %(erro)s) — %(aviso)s") % {
            "quem": quem, "tipo": type(exc).__name__, "erro": exc, "aviso": TALVEZ_SAIU},
        uncertain=True)


def _post_envio(quem, url, timeout, **kwargs):
    """`requests.post` de um ENVIO de mensagem: erro de rede vira `WlProviderError` (com
    `uncertain` quando a mensagem pode ter saído). Antes subia o `requests` cru, e a fila da clínica
    contava como tentativa e REENVIAVA (lembrete em dobro, FIX-9)."""
    try:
        return requests.post(url, timeout=timeout, **kwargs)
    except requests.exceptions.RequestException as exc:
        raise _erro_de_rede(exc, quem) from exc


def _recusa_do_envio(texto, status):
    """O erro de um ENVIO que o provedor respondeu com status de erro: 5xx pode ter saído (o
    servidor caiu depois de repassar ao WhatsApp); 4xx é recusa — nada saiu."""
    if status >= 500:
        return WlProviderError("%s — %s" % (texto, TALVEZ_SAIU), code=status, uncertain=True)
    return WlProviderError(texto, code=status)


# ── Modo de envio (FW1, 22/10/2026) ─────────────────────────────────────
# O número da Convsul estava sendo BLOQUEADO pelo volume. Decisão do dono: "1 SELECT BOX nas
# configurações: PARAR TODAS AS COMUNICAÇÕES E RESTRINGIR ... AO CÓDIGO DE VALIDAÇÃO DA
# ASSINATURA ... SÓ MANUAIS." Uma chave global (vale para as 5 empresas), lida AQUI — a camada
# por onde todo WhatsApp da suíte sai — e, pelos poucos módulos que não dependem do Whats MKT,
# pela mesma chave (`PARAM_MODO_ENVIO`).
#
# Restrito: só sai (a) o CÓDIGO de validação/acesso (marca `gz_wa_codigo` no contexto, ou
# `codigo=True` no `send_text_safe`) e (b) o envio MANUAL — um humano clicou num botão de
# enviar/reenviar (marca `gz_wa_manual`, ou `manual=True`). "Manual" nunca é deduzido de haver
# requisição HTTP: o site público também dispara envios automáticos. Todo o resto (rotinas,
# lembretes, campanhas, sequências, respostas automáticas, mensagens por mudança de estado)
# não chega ao provedor: `send_text_safe` devolve `"restrito"` e o provedor recusa com
# `WlModoRestrito` quem o chamar direto sem a marca. Teto por hora, opt-out e modo teste
# continuam valendo para o que sai.
PARAM_MODO_ENVIO = "gz_whatsapp.modo_envio"
MODO_NORMAL = "normal"
MODO_RESTRITO = "restrito"
MODOS_ENVIO = [
    (MODO_NORMAL, "Normal"),
    (MODO_RESTRITO, "Restrito: só o código de validação da assinatura e envios manuais"),
]
CTX_MANUAL = "gz_wa_manual"
CTX_CODIGO = "gz_wa_codigo"
#: o status de `send_text_safe` para o que o modo restrito reteve
STATUS_RESTRITO = "restrito"
#: o motivo gravado no item que não saiu (texto puro: traduz-se no uso)
MOTIVO_RESTRITO = "Não enviado — WhatsApp em modo restrito."


class WlModoRestrito(WlProviderError):
    """O provedor recusou: WhatsApp em modo restrito e o envio não é código nem manual.
    Nunca é falha do número nem da conexão — quem tem fila encerra o item, sem repetir."""


def modo_envio(env):
    """"normal" ou "restrito". Chave ausente ou valor desconhecido = restrito (o lado seguro:
    a decisão do dono é o restrito, e um erro de digitação não volta a derrubar o número)."""
    valor = (env["ir.config_parameter"].sudo().get_param(PARAM_MODO_ENVIO) or "").strip()
    return MODO_NORMAL if valor == MODO_NORMAL else MODO_RESTRITO


def modo_restrito(env):
    return modo_envio(env) == MODO_RESTRITO


def marca_do_contexto(env):
    """A marca `gz_wa_manual`/`gz_wa_codigo` do contexto vale? Só para USUÁRIO INTERNO
    (base.group_user): o contexto vem do cliente no `call_kw`, e um portal/público poderia forjá-la
    (segurança FW1-I1). Serve ao botão do backend (`context` no XML); o código do servidor sinaliza
    por ARGUMENTO (`manual=True`/`codigo=True`), que nenhum cliente alcança."""
    contexto = env.context
    if not (contexto.get(CTX_MANUAL) or contexto.get(CTX_CODIGO)):
        return False
    usuario = env.user
    return bool(usuario) and usuario._is_internal()


def envio_permitido(env, manual=False, codigo=False):
    """O envio pode sair agora? Normal: sempre. Restrito: só o código e o manual — pelos
    argumentos (do servidor) ou pela marca do contexto de um usuário interno."""
    if not modo_restrito(env):
        return True
    return bool(manual or codigo or marca_do_contexto(env))


# ── Disjuntor do código (FW2, 22/10/2026) ───────────────────────────────
# A Evolution estava caindo e sobrecarregada, e o código de validação esperava 15 s por envio que
# não ia sair. Decisão do dono: "WhatsApp indisponível" por N minutos (parâmetro, padrão 5) depois
# de uma falha de conexão, de um tempo esgotado ou da instância avisar que desconectou — sem novas
# tentativas nesse intervalo. Vale para o envio do CÓDIGO (`send_text_safe(..., codigo=True)`): o
# e-mail leva o mesmo código e a pessoa segue.
#
# O estado fica na MEMÓRIA do processo, por banco (não no banco de dados): gravá-lo na transação
# da página faria duas pessoas pedindo código ao mesmo tempo disputarem a mesma linha e o Odoo
# repetir a requisição inteira — mandando o e-mail de novo. Cada processo do Odoo aprende sozinho
# (no máximo uma espera de ~5 s por processo a cada N minutos). O estado que já existe no banco —
# a instância DESCONECTADA avisada pelo webhook (`wl.conexao`) — também abre o disjuntor, uma vez
# por aviso: passado o intervalo, uma tentativa sonda o provedor; deu certo, o processo volta a
# tentar até o próximo aviso.
PARAM_DISJUNTOR_MIN = "gz_whatsapp.disjuntor_minutos"
DISJUNTOR_MIN_PADRAO = 5
#: a marca no retorno de `send_text_safe` do código que nem foi tentado (disjuntor aberto):
#: `{"status": "failed", "indisponivel": True, ...}`
STATUS_INDISPONIVEL = "indisponivel"
_DISJUNTOR = {}
_DISJUNTOR_TRAVA = threading.Lock()


def disjuntor_minutos(env):
    """Os minutos de "WhatsApp indisponível" depois de uma falha (mínimo 1; vazio ou inválido: 5)."""
    valor = env["ir.config_parameter"].sudo().get_param(PARAM_DISJUNTOR_MIN, "")
    try:
        return max(int(valor), 1) if str(valor).strip() else DISJUNTOR_MIN_PADRAO
    except (TypeError, ValueError):
        return DISJUNTOR_MIN_PADRAO


def _disjuntor_chave(env):
    """O banco — e, rodando os testes, o teste da vez (o estado de um teste não vaza para outro)."""
    from odoo.modules import module as _modulo
    teste = _modulo.current_test
    if teste and not isinstance(teste, bool) and hasattr(teste, "id"):
        return "%s|%s" % (env.cr.dbname, teste.id())
    return env.cr.dbname


def _disjuntor_estado(env):
    return _DISJUNTOR.setdefault(_disjuntor_chave(env), {"ate": 0.0, "motivo": "", "ok_em": 0.0,
                                                          "aviso_visto": 0.0})


def disjuntor_abrir(env, motivo=""):
    """Abre o disjuntor deste banco por `disjuntor_minutos` (a partir de agora)."""
    with _DISJUNTOR_TRAVA:
        estado = _disjuntor_estado(env)
        estado["ate"] = time.time() + disjuntor_minutos(env) * 60
        estado["motivo"] = (motivo or "")[:160]
    _logger.warning("WhatsApp do código indisponível por %s min (%s).", disjuntor_minutos(env),
                    motivo or "falha de conexão")


def disjuntor_fechar(env):
    """O provedor aceitou um envio: o disjuntor fecha e o aviso de desconexão já lido não vale."""
    with _DISJUNTOR_TRAVA:
        estado = _disjuntor_estado(env)
        estado["ate"] = 0.0
        estado["motivo"] = ""
        estado["ok_em"] = time.time()


def disjuntor_zerar(env=None):
    """Esquece o estado (os testes começam do zero)."""
    with _DISJUNTOR_TRAVA:
        if env is None:
            _DISJUNTOR.clear()
        else:
            _DISJUNTOR.pop(_disjuntor_chave(env), None)


def whatsapp_indisponivel(env):
    """`(True, motivo)` quando o código NÃO deve ir ao provedor agora: o disjuntor está aberto, ou a
    instância foi avisada desconectada (webhook) depois do último envio que deu certo e esse aviso
    ainda não abriu o disjuntor. Senão `(False, "")`."""
    agora = time.time()
    with _DISJUNTOR_TRAVA:
        estado = dict(_disjuntor_estado(env))
    if estado["ate"] > agora:
        return True, estado["motivo"]
    if "wl.conexao" not in env:
        return False, ""
    conexao = env["wl.conexao"].sudo()._wl_conexao_estado()
    if conexao.get("conectado") is not False or not conexao.get("desde"):
        return False, ""
    # `desde` é UTC sem fuso (como o banco guarda): conta como UTC.
    desde_ts = float(calendar.timegm(conexao["desde"].timetuple()))
    if desde_ts <= estado["ok_em"] or desde_ts == estado["aviso_visto"]:
        return False, ""                 # já sondou depois deste aviso (ou ele é antigo)
    with _DISJUNTOR_TRAVA:
        _disjuntor_estado(env)["aviso_visto"] = desde_ts
    disjuntor_abrir(env, "a instância do WhatsApp está desconectada")
    return True, "a instância do WhatsApp está desconectada"


class BaseWlProvider:
    """Interface comum que todo provedor de envio deve implementar."""

    def __init__(self, env, liberado=False, timeout=None):
        self.env = env
        #: FW1: o servidor liberou ESTE provedor para o código/envio manual (argumento de
        #: `get_provider`, nunca do contexto do cliente)
        self.liberado = bool(liberado)
        #: FW2: o tempo de espera do envio de texto (o código usa `TIMEOUT_CODIGO`)
        self.timeout = timeout or DEFAULT_TIMEOUT

    def _wl_conferir_modo(self):
        """FW1: no modo restrito, só o envio liberado (código ou manual) chega ao provedor.
        A última barreira — quem chama direto (`get_provider().send_text`) sem liberar recebe
        `WlModoRestrito` e nada sai."""
        if not envio_permitido(self.env, manual=self.liberado):
            raise WlModoRestrito(MOTIVO_RESTRITO)

    def send_text(self, to, text):
        """Envia mensagem de texto simples. Retorna dict com pelo menos
        a chave 'provider_message_id' em caso de sucesso."""
        raise NotImplementedError

    def send_interactive_buttons(self, to, body_text, buttons):
        """Envia uma mensagem com até 3 botões de resposta rápida.
        `buttons`: lista de dicts [{'id': 'sim', 'title': 'Sim'}, ...].

        Implementação PADRÃO (usada pela Evolution): WhatsApp pessoal
        via bibliotecas não-oficiais tem suporte instável e mutante a
        botões nativos — em vez de arriscar uma feature que pode
        simplesmente parar de funcionar num update do WhatsApp,
        simula a mesma intenção com uma lista numerada em texto puro,
        que sempre funciona em qualquer cliente. A Meta Cloud API
        sobrescreve este método com o formato nativo oficial."""
        lines = [body_text, ""]
        for i, button in enumerate(buttons[:3], start=1):
            lines.append(f"{i}) {button.get('title', '')}")
        lines.append("")
        lines.append("Responda com o número da opção.")
        return self.send_text(to, "\n".join(lines))

    def send_media(self, to, attachment, caption=""):
        """Envia um anexo (ir.attachment) com legenda opcional.
        `attachment` é um recordset ir.attachment de um único registro."""
        raise NotImplementedError

    def check_connection(self):
        """Verifica se a conexão com o provedor está saudável.
        Retorna (bool_conectado, mensagem_legivel)."""
        raise NotImplementedError

    def fetch_groups(self):
        """Lista os grupos de WhatsApp aos quais o número conectado
        pertence. Retorna lista de dicts: [{id, name, participant_count}].
        Nem todo provedor suporta grupos (ex: Meta Cloud API oficial)."""
        raise NotImplementedError

    def fetch_group_participants(self, group_whatsapp_id):
        """Lista os telefones dos participantes de um grupo específico,
        direto do WhatsApp (não depende de registros já existentes no
        Odoo). Retorna lista de telefones normalizados."""
        raise NotImplementedError

    def create_group(self, name, participant_phones=None):
        """Cria um novo grupo de WhatsApp. Retorna dict:
        {id: <jid>, invite_link: <url ou None>}.
        Nem todo provedor suporta grupos (ex: Meta Cloud API oficial)."""
        raise NotImplementedError


class EvolutionProvider(BaseWlProvider):
    """Provedor via Evolution API (self-hosted, Baileys)."""

    def __init__(self, env, liberado=False, timeout=None):
        super().__init__(env, liberado=liberado, timeout=timeout)
        ICP = env["ir.config_parameter"].sudo()
        self.base_url = ICP.get_param("wl.evolution_url", "").rstrip("/")
        self.api_key = ICP.get_param("wl.evolution_key", "")
        self.instance = ICP.get_param("wl.evolution_instance", "")

    def _headers(self):
        return {"apikey": self.api_key, "Content-Type": "application/json"}

    def _require_config(self):
        if not all([self.base_url, self.api_key, self.instance]):
            raise WlProviderError(
                _("Evolution API não configurada. Preencha URL, API Key e "
                  "instância em Whats MKT ▸ Configurações.")
            )

    def send_text(self, to, text):
        self._wl_conferir_modo()
        self._require_config()
        url = f"{self.base_url}/message/sendText/{self.instance}"
        resp = _post_envio(
            "Evolution API", url, headers=self._headers(),
            json={"number": to, "text": text},
            timeout=self.timeout,
        )
        if resp.status_code not in (200, 201):
            raise _recusa_do_envio(
                _("Evolution API recusou o envio (%(code)s): %(body)s") % {
                    "code": resp.status_code, "body": resp.text[:300],
                }, resp.status_code)
        data = resp.json() if resp.content else {}
        return {"provider_message_id": data.get("key", {}).get("id", "")}

    def send_media(self, to, attachment, caption=""):
        self._wl_conferir_modo()
        self._require_config()
        mimetype = attachment.mimetype or mimetypes.guess_type(
            attachment.name or ""
        )[0] or "application/octet-stream"

        if mimetype.startswith("image/"):
            media_type = "image"
        elif mimetype.startswith("video/"):
            media_type = "video"
        elif mimetype.startswith("audio/"):
            media_type = "audio"
        else:
            media_type = "document"

        url = f"{self.base_url}/message/sendMedia/{self.instance}"
        payload = {
            "number": to,
            "mediatype": media_type,
            "mimetype": mimetype,
            "media": (attachment.datas or b"").decode()
            if isinstance(attachment.datas, bytes) else attachment.datas,
            "fileName": attachment.name or "arquivo",
        }
        if caption:
            payload["caption"] = caption

        resp = _post_envio(
            "Evolution API", url, headers=self._headers(), json=payload,
            timeout=DEFAULT_TIMEOUT * 2,
        )
        if resp.status_code not in (200, 201):
            raise _recusa_do_envio(
                _("Evolution API recusou o envio de mídia (%(code)s): %(body)s") % {
                    "code": resp.status_code, "body": resp.text[:300],
                }, resp.status_code)
        data = resp.json() if resp.content else {}
        return {"provider_message_id": data.get("key", {}).get("id", "")}

    def check_connection(self):
        self._require_config()
        try:
            resp = requests.get(
                f"{self.base_url}/instance/fetchInstances",
                headers=self._headers(), timeout=10,
            )
            resp.raise_for_status()
            raw = resp.json()
            if isinstance(raw, dict):
                raw = [raw]
            names = {
                (i.get("name") or i.get("instanceName") or ""): i for i in raw
            }
            info = names.get(self.instance)
            if not info:
                return False, _("Instância '%s' não encontrada.") % self.instance
            connected = info.get("connectionStatus") == "open"
            profile = info.get("profileName", "")
            if connected:
                return True, _("Conectado%s") % (f" ({profile})" if profile else "")
            return False, _("Instância desconectada.")
        except Exception as exc:  # noqa: BLE001 — reporta qualquer falha ao usuário
            return False, str(exc)

    def fetch_groups(self):
        """Lista todos os grupos de WhatsApp do número conectado à
        instância, direto da Evolution API."""
        self._require_config()
        resp = requests.get(
            f"{self.base_url}/group/fetchAllGroups/{self.instance}",
            headers=self._headers(),
            params={"getParticipants": "false"},
            timeout=DEFAULT_TIMEOUT * 2,
        )
        if resp.status_code not in (200, 201):
            raise WlProviderError(
                _("Não foi possível buscar os grupos (%(code)s): %(body)s") % {
                    "code": resp.status_code, "body": resp.text[:300],
                }
            )
        raw = resp.json() if resp.content else []
        if isinstance(raw, dict):
            raw = raw.get("groups") or raw.get("data") or []

        groups = []
        for item in raw:
            group_id = item.get("id") or item.get("jid") or ""
            if not group_id:
                continue
            groups.append({
                "id": group_id,
                "name": item.get("subject") or item.get("name") or group_id,
                "participant_count": (
                    item.get("size")
                    or len(item.get("participants") or [])
                    or 0
                ),
            })
        return groups

    def fetch_group_participants(self, group_whatsapp_id):
        """Lista os telefones dos participantes de um grupo, direto do
        WhatsApp — não depende de leads já existentes no Odoo."""
        self._require_config()
        resp = requests.get(
            f"{self.base_url}/group/participants/{self.instance}",
            headers=self._headers(),
            params={"groupJid": group_whatsapp_id},
            timeout=DEFAULT_TIMEOUT * 2,
        )
        if resp.status_code not in (200, 201):
            raise WlProviderError(
                _("Não foi possível buscar os participantes do grupo "
                  "(%(code)s): %(body)s") % {
                    "code": resp.status_code, "body": resp.text[:300],
                }
            )
        raw = resp.json() if resp.content else {}
        participants = raw.get("participants") if isinstance(raw, dict) else raw
        phones = []
        for p in (participants or []):
            jid = p.get("id") or p.get("jid") or ""
            phone = jid.split("@")[0].split(":")[0]
            if phone:
                phones.append(phone)
        return phones

    def create_group(self, name, participant_phones=None):
        """Cria um grupo novo. O WhatsApp exige pelo menos 1 participante
        na criação (não dá pra criar grupo vazio) — se nenhum telefone
        for passado, usa o número de teste configurado em Configurações
        como participante inicial (garantia de que a criação nunca
        falha por falta de participante)."""
        self._require_config()

        participants = list(participant_phones or [])
        if not participants:
            fallback = self.env["ir.config_parameter"].sudo().get_param("wl.test_phone", "")
            if fallback:
                participants = [fallback]

        resp = requests.post(
            f"{self.base_url}/group/create/{self.instance}",
            headers=self._headers(),
            json={"subject": name, "participants": participants},
            timeout=DEFAULT_TIMEOUT * 2,
        )
        if resp.status_code not in (200, 201):
            raise WlProviderError(
                _("Não foi possível criar o grupo (%(code)s): %(body)s") % {
                    "code": resp.status_code, "body": resp.text[:300],
                }
            )
        raw = resp.json() if resp.content else {}
        group_id = raw.get("id") or (raw.get("group") or {}).get("id") or ""
        if not group_id:
            raise WlProviderError(
                _("O grupo pode ter sido criado, mas a Evolution API não "
                  "devolveu o ID dele. Verifique manualmente.")
            )

        invite_link = None
        try:
            invite_resp = requests.get(
                f"{self.base_url}/group/inviteCode/{self.instance}",
                headers=self._headers(),
                params={"groupJid": group_id},
                timeout=DEFAULT_TIMEOUT,
            )
            if invite_resp.status_code in (200, 201):
                invite_data = invite_resp.json() if invite_resp.content else {}
                code = invite_data.get("inviteCode") or invite_data.get("code")
                if code:
                    invite_link = f"https://chat.whatsapp.com/{code}"
        except Exception as exc:  # noqa: BLE001 — grupo já foi criado, link é secundário
            _logger.warning("Whats MKT: grupo criado mas falha ao buscar link: %s", str(exc))

        return {"id": group_id, "invite_link": invite_link}


class MetaProvider(BaseWlProvider):
    """Provedor via Meta WhatsApp Cloud API (oficial).

    Documentação: https://developers.facebook.com/docs/whatsapp/cloud-api
    Diferenças importantes frente à Evolution:
      - Autenticação: Bearer token (access_token de app da Meta)
      - Endpoint fixo: graph.facebook.com/{versao}/{phone_number_id}/messages
      - Números não em conversa ativa há mais de 24h só podem receber
        mensagens de "template" pré-aprovado pela Meta — mensagens de texto
        livre (session messages) só funcionam dentro dessa janela.
      - Mídia: precisa de upload prévio (endpoint /media) para obter um
        media_id, depois referenciado na mensagem.
    """

    GRAPH_HOST = "https://graph.facebook.com"

    def __init__(self, env, liberado=False, timeout=None):
        super().__init__(env, liberado=liberado, timeout=timeout)   # FW1: a barreira lê o modo
        ICP = env["ir.config_parameter"].sudo()
        self.access_token = ICP.get_param("wl.meta_access_token", "")
        self.phone_number_id = ICP.get_param("wl.meta_phone_number_id", "")
        self.api_version = ICP.get_param("wl.meta_api_version", "v20.0")

    def _headers(self):
        return {
            "Authorization": f"Bearer {self.access_token}",
            "Content-Type": "application/json",
        }

    def _require_config(self):
        if not all([self.access_token, self.phone_number_id]):
            raise WlProviderError(
                _("Meta Cloud API não configurada. Preencha o Token de "
                  "Acesso e o Phone Number ID em Whats MKT ▸ Configurações.")
            )

    def _messages_url(self):
        return (f"{self.GRAPH_HOST}/{self.api_version}/"
                f"{self.phone_number_id}/messages")

    @staticmethod
    def _normalize_number(to):
        """A Meta exige o número sem '+' e sem sufixos tipo @s.whatsapp.net."""
        return (to or "").replace("+", "").split("@")[0]

    def send_text(self, to, text):
        self._wl_conferir_modo()
        self._require_config()
        payload = {
            "messaging_product": "whatsapp",
            "to": self._normalize_number(to),
            "type": "text",
            "text": {"body": text, "preview_url": True},
        }
        resp = _post_envio(
            "Meta Cloud API", self._messages_url(), headers=self._headers(),
            json=payload, timeout=self.timeout,
        )
        return self._handle_response(resp)

    def send_template(self, to, template_name, language="pt_BR", body_params=None):
        """Envia um template pré-aprovado pela Meta — único formato de
        mensagem permitido fora da janela de 24h após a última mensagem
        do cliente. `body_params`: lista de strings para preencher as
        variáveis {{1}}, {{2}}... do corpo do template, se houver."""
        self._wl_conferir_modo()
        self._require_config()
        components = []
        if body_params:
            components.append({
                "type": "body",
                "parameters": [{"type": "text", "text": str(p)} for p in body_params],
            })
        payload = {
            "messaging_product": "whatsapp",
            "to": self._normalize_number(to),
            "type": "template",
            "template": {
                "name": template_name,
                "language": {"code": language},
                "components": components,
            },
        }
        resp = _post_envio(
            "Meta Cloud API", self._messages_url(), headers=self._headers(),
            json=payload, timeout=DEFAULT_TIMEOUT,
        )
        return self._handle_response(resp)

    def send_interactive_buttons(self, to, body_text, buttons):
        """Formato nativo oficial da Meta — até 3 botões de resposta
        rápida. Diferente da Evolution, aqui é uma API estável e
        documentada, então usamos o recurso de verdade em vez do
        fallback em texto da classe base."""
        self._wl_conferir_modo()
        self._require_config()
        action_buttons = [
            {
                "type": "reply",
                "reply": {
                    "id": str(b.get("id", i))[:256],
                    "title": str(b.get("title", ""))[:20],  # limite da Meta
                },
            }
            for i, b in enumerate(buttons[:3], start=1)
        ]
        payload = {
            "messaging_product": "whatsapp",
            "to": self._normalize_number(to),
            "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": body_text},
                "action": {"buttons": action_buttons},
            },
        }
        resp = _post_envio(
            "Meta Cloud API", self._messages_url(), headers=self._headers(),
            json=payload, timeout=DEFAULT_TIMEOUT,
        )
        return self._handle_response(resp)

    def send_media(self, to, attachment, caption=""):
        self._wl_conferir_modo()
        self._require_config()
        media_id = self._upload_media(attachment)
        mimetype = attachment.mimetype or ""
        if mimetype.startswith("image/"):
            media_key, media_type = "image", "image"
        elif mimetype.startswith("video/"):
            media_key, media_type = "video", "video"
        elif mimetype.startswith("audio/"):
            media_key, media_type = "audio", "audio"
        else:
            media_key, media_type = "document", "document"

        media_obj = {"id": media_id}
        if caption and media_type in ("image", "video", "document"):
            media_obj["caption"] = caption
        if media_type == "document":
            media_obj["filename"] = attachment.name or "arquivo"

        payload = {
            "messaging_product": "whatsapp",
            "to": self._normalize_number(to),
            "type": media_type,
            media_key: media_obj,
        }
        resp = _post_envio(
            "Meta Cloud API", self._messages_url(), headers=self._headers(),
            json=payload, timeout=DEFAULT_TIMEOUT * 2,
        )
        return self._handle_response(resp)

    def _upload_media(self, attachment):
        """Faz upload do binário e devolve o media_id da Meta."""
        url = f"{self.GRAPH_HOST}/{self.api_version}/{self.phone_number_id}/media"
        raw = attachment.datas
        content = base64.b64decode(raw) if raw else b""
        mimetype = attachment.mimetype or "application/octet-stream"
        files = {
            "file": (attachment.name or "arquivo", content, mimetype),
        }
        data = {"messaging_product": "whatsapp", "type": mimetype}
        resp = requests.post(
            url,
            headers={"Authorization": f"Bearer {self.access_token}"},
            data=data, files=files, timeout=DEFAULT_TIMEOUT * 2,
        )
        if resp.status_code not in (200, 201):
            raise WlProviderError(
                _("Meta recusou o upload de mídia (%(code)s): %(body)s") % {
                    "code": resp.status_code, "body": resp.text[:300],
                }
            )
        return resp.json().get("id", "")

    def _handle_response(self, resp):
        if resp.status_code not in (200, 201):
            raise _recusa_do_envio(
                _("Meta Cloud API recusou o envio (%(code)s): %(body)s") % {
                    "code": resp.status_code, "body": resp.text[:300],
                }, resp.status_code)
        data = resp.json() if resp.content else {}
        msg_id = ""
        if data.get("messages"):
            msg_id = data["messages"][0].get("id", "")
        return {"provider_message_id": msg_id}

    def check_connection(self):
        self._require_config()
        try:
            url = f"{self.GRAPH_HOST}/{self.api_version}/{self.phone_number_id}"
            resp = requests.get(
                url, headers=self._headers(),
                params={"fields": "verified_name,display_phone_number"},
                timeout=10,
            )
            resp.raise_for_status()
            data = resp.json()
            name = data.get("verified_name") or data.get("display_phone_number", "")
            return True, _("Conectado (%s)") % name
        except Exception as exc:  # noqa: BLE001
            return False, str(exc)

    def fetch_groups(self):
        raise WlProviderError(
            _("A API oficial da Meta (WhatsApp Business Platform) não "
              "oferece suporte a grupos de WhatsApp — isso só é possível "
              "usando a Evolution API (self-hosted). Troque o provedor "
              "em Configurações para usar grupos.")
        )

    def fetch_group_participants(self, group_whatsapp_id):
        raise WlProviderError(
            _("A API oficial da Meta (WhatsApp Business Platform) não "
              "oferece suporte a grupos de WhatsApp.")
        )

    def create_group(self, name, participant_phones=None):
        raise WlProviderError(
            _("A API oficial da Meta (WhatsApp Business Platform) não "
              "oferece suporte a grupos de WhatsApp — o Funil de "
              "Distribuição de Grupos só funciona com Evolution API.")
        )


def is_test_mode(env):
    """Modo teste do WhatsApp: toda mensagem vai para `wl.test_phone`."""
    flag = env["ir.config_parameter"].sudo().get_param("wl.test_mode", "False")
    return str(flag).lower() in ("true", "1")


#: Finalidades aceitas por `send_text_safe` (decisão do dono D4, 15/10/2026: "separar processo de
#: marketing"). Qualquer outro valor é erro de programação (ValueError), nunca "geral" em silêncio.
FINALIDADE_GERAL = "geral"
FINALIDADE_PROCESSO = "processo"
FINALIDADES = (FINALIDADE_GERAL, FINALIDADE_PROCESSO)


def send_text_safe(env, phone, text, source="generic", finalidade=FINALIDADE_GERAL,
                   manual=False, codigo=False):
    """Envio unitário CIVILIZADO — o contrato completo num só lugar.

    Todo módulo que envia mensagem avulsa (fora de campanha/fila
    própria) deve chamar isto, nunca `get_provider().send_text()`
    direto. O que este helper garante, na ordem:

    1. OPT-OUT (`wl.consent`): telefone que pediu para não receber
       não recebe — nem cobrança, nem lembrete, nem nada. O bloqueio
       do número começa com gente marcando "spam".
       EXCEÇÃO: ``finalidade="processo"`` (abaixo) não é bloqueada.
    2. MODO TESTE: o provider NÃO desvia sozinho (decisão antiga —
       o desvio é do chamador). Aqui o desvio vira responsabilidade
       do helper: `wl.test_mode` ligado → envia para
       `wl.test_phone` com prefixo identificando o destino real.
    3. TETO GLOBAL (`wl.rate.limiter.consume_budget`): reserva 1 do
       orçamento por hora ANTES de enviar, sob advisory lock. É a
       proteção anti-bloqueio — campanha, clínica e RH dividem o
       mesmo teto porque o número é um só.
    4. LOG: a reserva já registra em `wl.send.log` com o `source` —
       "quem consumiu o teto" tem resposta.
    5. FALHA devolve o orçamento (`release_budget`).

    FINALIDADE (``finalidade``):
      "geral"     — padrão; o comportamento de sempre para TODOS os
                    chamadores que não dizem nada: campanhas, régua
                    clínica, cobrança, RH. Opt-out bloqueia.
      "processo"  — mensagem de um processo que a PRÓPRIA pessoa
                    começou e espera (o código pedido na tela, o termo a
                    assinar, a aprovação do pedido). O opt-out é de
                    DIVULGAÇÃO e não bloqueia; modo teste, teto e log
                    continuam valendo. Quando passou por cima de um
                    opt-out, o retorno ganha ``"optout": True`` — o
                    chamador decide se avisa alguém. Não use para
                    convite, retomada ou qualquer mensagem que a pessoa
                    não pediu: essas são "geral".
      Outro valor → ``ValueError``.

    Retorna um dict com `status`:
      "sent"          — foi (em teste, foi para o número de teste)
      "opted_out"     — consentimento nega; não enviado (só "geral")
      "rate_limited"  — teto da hora cheio; TENTE DE NOVO DEPOIS
                        (não marque o passo como concluído!). Com
                        ``"ocupado": True``: um lote (a fila da clínica, uma
                        campanha) segura a trava do teto há mais de
                        `ESPERA_TRAVA_AVULSO` s (pacote 0811n, BUG-04).
      "skipped_test"  — modo teste sem wl.test_phone configurado
      "failed"        — provider falhou; orçamento devolvido
    e, só com "processo" para um número em opt-out, ``"optout": True``.
      "failed" com ``"indisponivel": True`` — FW2: só com ``codigo=True``:
                        o disjuntor está aberto (falha de conexão, tempo
                        esgotado ou instância desconectada há menos de N
                        minutos) — nem foi tentado, nada do teto gasto. O
                        código vai ao e-mail. Também quando um lote segura a
                        trava do teto (BUG-04): o código não espera o lote.
      "restrito"      — FW1: WhatsApp em modo restrito e o envio não é
                        código (``codigo=True``) nem manual
                        (``manual=True``, ou as marcas `gz_wa_codigo` /
                        `gz_wa_manual` do contexto). Nada saiu, nada do
                        teto foi gasto. É FINAL: não tente de novo depois
                        (voltar ao Normal não pode soltar o acumulado).

    QUANDO **NÃO** USAR: se o seu módulo tem fila própria e envia
    em lote (como `gz_clinica_whatsapp`), use `consume_budget(N)`
    UMA vez para o lote e faça o laço — N reservas individuais
    seriam N advisory locks para o mesmo trabalho, e você perderia
    o controle de retry por mensagem. Este helper é para o envio
    avulso: uma cobrança, um aviso, uma confirmação.

    História (07/09/2026): a cobrança de nota PJ do RH nasceu
    chamando send_text cru — sem consent, sem teto, sem log. Numa
    manhã de fechamento, 30 cobranças do RH somadas a uma campanha
    ativa passariam por cima do teto por hora sem que nada contasse.
    Este helper existe para que o próximo módulo não repita isso.
    """
    if finalidade not in FINALIDADES:
        raise ValueError(
            "send_text_safe: finalidade %r desconhecida (aceitas: %s)."
            % (finalidade, ", ".join(FINALIDADES)))
    ICP = env["ir.config_parameter"].sudo()

    # 0. Modo restrito (FW1): antes de tudo — nem opt-out, nem teto, nem provedor.
    if not envio_permitido(env, manual=manual, codigo=codigo):
        _logger.info("send_text_safe(%s): retido — WhatsApp em modo restrito (final %s).",
                     source, str(phone)[-4:])
        return {"status": STATUS_RESTRITO, "phone": phone}
    liberado = modo_restrito(env)              # chegou aqui no restrito: é código ou manual
    ICP = env["ir.config_parameter"].sudo()

    # 0b. Disjuntor do código (FW2): WhatsApp indisponível há pouco → nem tenta (o e-mail leva o
    # mesmo código). Nada do teto é gasto.
    if codigo:
        fora, motivo = whatsapp_indisponivel(env)
        if fora:
            _logger.info("send_text_safe(%s): código não tentado — WhatsApp indisponível (%s).",
                         source, motivo)
            # "failed" (quem não conhece o disjuntor trata como a falha de sempre) com a marca
            # `indisponivel` — o código do gz_sign/autoatendimento a lê para o aviso da tela.
            return {"status": "failed", STATUS_INDISPONIVEL: True, "phone": phone,
                    "error": "WhatsApp indisponível agora (%s)" % (motivo or "falhou há pouco")}

    # 1. Opt-out primeiro: nem gasta orçamento com quem disse não — salvo
    # a mensagem do processo que a própria pessoa começou (D4).
    extra = {}
    if env["wl.consent"].is_blocked(phone):
        if finalidade != FINALIDADE_PROCESSO:
            return {"status": "opted_out", "phone": phone}
        extra["optout"] = True
        _logger.info("send_text_safe(%s): mensagem de processo para número "
                     "em opt-out de divulgação (final %s).",
                     source, str(phone)[-4:])

    # 2. Modo teste — wl.test_mode manda; o param legado da clínica
    # vale como fallback para não exigir reconfiguração.
    is_test = is_test_mode(env)
    Lead = env["wl.lead"]
    destino, corpo = Lead.normalize_phone(phone) or phone, text
    if is_test:
        destino = ICP.get_param("wl.test_phone", "")
        if not destino:
            return {"status": "skipped_test", "phone": phone, **extra}
        destino = Lead.normalize_phone(destino) or destino
        corpo = "[TESTE p/ %s] %s" % (phone, text)

    # 3. Teto global: 1 mensagem, com o source de quem pede. A trava é esperada só um pouco
    # (BUG-04): o lote da fila da clínica ou de uma campanha a segura enquanto envia, e o código
    # pedido no balcão ou o "Enviar" da recepção não pode esperar o lote inteiro.
    from .wl_rate_limiter import ESPERA_TRAVA_AVULSO
    limitador = env["wl.rate.limiter"]
    reservadas = limitador.consume_budget(1, source=source, espera_max=ESPERA_TRAVA_AVULSO)
    if reservadas is None:
        if codigo:
            return {"status": "failed", STATUS_INDISPONIVEL: True, "phone": phone,
                    "error": "WhatsApp ocupado com um lote de mensagens agora", **extra}
        return {"status": "rate_limited", "ocupado": True, "phone": phone, **extra}
    if not reservadas:
        return {"status": "rate_limited", "phone": phone, **extra}

    # 4/5. Envia; falha devolve o orçamento. O código (FW2) espera no máximo ~5 s, e a falha de
    # conexão (rede, tempo esgotado, 5xx, sessão/instância) abre o disjuntor.
    try:
        get_provider(env, liberado=liberado,
                     timeout=TIMEOUT_CODIGO if codigo else None).send_text(destino, corpo)
    except Exception as exc:  # noqa: BLE001
        limitador.release_budget(1, source=source)
        _logger.warning("send_text_safe(%s) falhou p/ %s: %s",
                        source, phone, exc)
        if codigo:
            from .wl_conexao import FALHA_CONEXAO, classificar_falha
            if classificar_falha(str(exc)) == FALHA_CONEXAO:
                disjuntor_abrir(env, str(exc)[:160])
        return {"status": "failed", "phone": phone, "error": str(exc)[:120],
                **extra}
    if codigo:
        disjuntor_fechar(env)
    return {"status": "sent", "phone": phone, "test_mode": is_test, **extra}


def get_provider(env, liberado=False, timeout=None):
    """Fábrica: devolve a instância do provedor configurado (Evolution
    ou Meta), pronta para uso. Ponto único de entrada — todo código que
    for enviar mensagem deve chamar esta função, nunca instanciar o
    provedor diretamente.

    FW1: `liberado=True` — o código do SERVIDOR diz que este envio é o código de validação ou um
    envio manual (um clique de Enviar/Reenviar): sai também no modo restrito. Nunca derive de
    parâmetro vindo do cliente.

    FW2: `timeout` — o tempo de espera do `send_text` (o código usa `TIMEOUT_CODIGO`)."""
    ICP = env["ir.config_parameter"].sudo()
    provider_type = ICP.get_param("wl.provider_type", "evolution")
    if provider_type == "meta":
        return MetaProvider(env, liberado=liberado, timeout=timeout)
    return EvolutionProvider(env, liberado=liberado, timeout=timeout)

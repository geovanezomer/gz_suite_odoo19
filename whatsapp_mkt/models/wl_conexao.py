# -*- coding: utf-8 -*-
"""Conexão do WhatsApp da clínica: o estado e o gancho para quem depende dele.

Onda c1 (FC3, 17/10/2026; auditoria funcional da entrega 1710b, achado A3). A Evolution avisa pelo
webhook (`connection.update`, `data.state` = "open" | "connecting" | "close") quando a sessão do
WhatsApp cai ou volta; antes esse aviso só ia para o log (`wl_webhook._handle_connection_update`), e
quem dependia do WhatsApp — a fila do autoatendimento — gastava as tentativas, dava a mensagem por
perdida e ninguém sabia por quê.

Aqui fica só o que é do Whats MKT, sem saber de quem escuta:

* `_wl_conexao_evento(estado, instancia, codigo)` — o que o webhook recebeu. "open" = conectado;
  "close" (e "refused") = desconectado; "connecting" e o resto não mudam nada (a Evolution passa
  por "connecting" a cada reconexão). Aviso de OUTRA instância (não a das Configurações) é
  ignorado;
* `_wl_conexao_registrar(conectado, detalhe, origem)` — grava o estado (`ir.config_parameter`:
  `wl.conexao_estado`, `wl.conexao_desde`, `wl.conexao_detalhe`, `wl.conexao_origem`) e, SÓ NA
  TROCA, chama o gancho. Quem envia também pode registrar (origem "envio"): o envio que não sai
  porque o provedor não responde, ou o que sai depois de uma queda — o webhook pode não chegar
  (a Evolution fora do ar não avisa nada);
* `_wl_conexao_mudou(conectado, desde, detalhe, origem)` — o GANCHO. Padrão: nada. Quem depende
  do WhatsApp estende com `super()` (o autoatendimento pausa e retoma a fila e avisa o admin).
  Chamado sob savepoint: erro de quem escuta fica no log e não desfaz o estado nem derruba o
  webhook;
* `_wl_desconectado()` — o WhatsApp está marcado como desconectado;
* `classificar_falha(erro)` — o motivo de um envio que falhou (o texto de `send_text_safe`):
  `FALHA_SEM_WHATSAPP` (o número não tem WhatsApp: tentar de novo não adianta),
  `FALHA_CONEXAO` (o WhatsApp da clínica — provedor, sessão, rede, configuração — não respondeu:
  não é culpa do número e vale tentar depois) ou `FALHA_OUTRA`; `falha_em_palavras(env, erro)` e
  `falha_detalhe(env, erro)`, as frases para quem opera;
* `numero_sem_whatsapp(resultado)` e `telefone_fixo(numero)` — o número não tem WhatsApp (pelo
  retorno do envio, ou antes de enviar: fixo). Integração da onda c1: a fonte ÚNICA dessas duas
  regras — o autoatendimento (código, convite, fila) e a aba dos parados só chamam.

Sem tabela (AbstractModel): o estado é um só por banco (a instância da Evolution é uma só, nas
Configurações do Whats MKT) e não pede ACL. Nada aqui é chamável por RPC (todos os métodos
começam com "_").
"""
import logging
import re

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

PARAM_ESTADO = "wl.conexao_estado"
PARAM_DESDE = "wl.conexao_desde"
PARAM_DETALHE = "wl.conexao_detalhe"
PARAM_ORIGEM = "wl.conexao_origem"
CONECTADO = "conectado"
DESCONECTADO = "desconectado"

#: `data.state` do `connection.update` da Evolution (v2: "open" | "connecting" | "close")
EVOLUTION_ABERTO = ("open",)
EVOLUTION_FECHADO = ("close", "refused")
#: Baileys `DisconnectReason.loggedOut`: o aparelho saiu da sessão — só o QR Code resolve
CODIGO_SAIU_DA_SESSAO = 401

FALHA_SEM_WHATSAPP = "sem_whatsapp"
FALHA_CONEXAO = "conexao"
FALHA_OUTRA = "outra"

#: "Evolution API recusou o envio (500): …" / "Meta Cloud API recusou o envio (401): …"
_HTTP = re.compile(r"\b(evolution|meta)\b[^()]{0,60}\((\d{3})\)", re.IGNORECASE)
#: o 400 da Evolution para número fora do WhatsApp: `{"message": [{"jid": …, "exists": false, …}]}`
#: (o texto chega cortado em 120 caracteres pelo `send_text_safe`: o "exists" pode ter ficado de fora)
_SEM_WHATSAPP = re.compile(r"[\"']?exists[\"']?\s*:\s*false", re.IGNORECASE)
_JID = re.compile(r"[\"']jid[\"']|@s\.whatsapp\.net", re.IGNORECASE)
#: o provedor não respondeu (rede, tempo esgotado, sessão fechada, sem configuração)
_REDE = re.compile(
    r"max retries exceeded|timed out|timeout|connection (?:refused|aborted|reset|closed|error)|"
    r"failed to establish|name or service not known|temporary failure in name resolution|"
    r"remote ?end closed|remotedisconnected|newconnectionerror|connecttimeout|readtimeout|"
    r"sslerror|bad gateway|service unavailable|gateway time-?out|"
    # o envio indefinido do provedor (`wl_provider._erro_de_rede`, pacote 0811p WPP-3)
    r"resposta perdida|"
    r"n[ãa]o configurad[ao]|not configured", re.IGNORECASE)
#: HTTP que não é culpa do número: chave/sessão/instância (401, 403, 404), tempo (408), teto do
#: provedor (429) e todo 5xx
_HTTP_CONEXAO = (401, 403, 404, 408, 429)


def classificar_falha(erro):
    """O motivo de um envio que falhou, pelo texto do erro (o `error` de `send_text_safe`).

    `FALHA_SEM_WHATSAPP`: o número não tem WhatsApp (a Evolution responde 400 com `exists: false`).
    `FALHA_CONEXAO`: o WhatsApp da clínica não respondeu — 5xx, 401/403/404/408/429, rede, tempo
    esgotado, provedor sem configuração. `FALHA_OUTRA`: o resto (inclusive erro vazio)."""
    texto = str(erro or "")
    if _SEM_WHATSAPP.search(texto):
        return FALHA_SEM_WHATSAPP
    achado = _HTTP.search(texto)
    if achado:
        provedor, codigo = achado.group(1).lower(), int(achado.group(2))
        if codigo == 400 and provedor == "evolution" and _JID.search(texto):
            return FALHA_SEM_WHATSAPP
        if codigo >= 500 or codigo in _HTTP_CONEXAO:
            return FALHA_CONEXAO
        return FALHA_OUTRA
    if _REDE.search(texto):
        return FALHA_CONEXAO
    return FALHA_OUTRA


def numero_sem_whatsapp(resultado):
    """O envio (o dicionário de `send_text_safe`) falhou porque o NÚMERO não tem WhatsApp — e não
    porque o WhatsApp da clínica está fora do ar? Tentar de novo não adianta: a saída é outro
    número ou ligar. A regra é a de `classificar_falha` (o 400 da Evolution só conta com `jid` ou
    `exists: false`; integração da onda c1: a fonte única para o autoatendimento e a página)."""
    resultado = resultado or {}
    return resultado.get("status") == "failed" and \
        classificar_falha(resultado.get("error")) == FALHA_SEM_WHATSAPP


def telefone_fixo(numero):
    """Telefone FIXO do Brasil (não tem WhatsApp)? DDD + 8 dígitos com o 1º dígito local de 2 a 5,
    como digitado ou normalizado (com ou sem 55, e o 00 do internacional, na frente). Celular tem
    9 dígitos começando por 9 — ou 8 começando por 6 a 9, quando gravado sem o nono dígito, e esse
    o WhatsApp entrega. A fonte única (integração da onda c1) do código, do convite e da aba dos
    parados."""
    digitos = re.sub(r"\D", "", str(numero or ""))
    if digitos.startswith("00"):
        digitos = digitos[2:]
    if digitos.startswith("55") and len(digitos) in (12, 13):
        digitos = digitos[2:]
    return len(digitos) == 10 and digitos[2] in "2345"


def falha_detalhe(env, erro):
    """O porquê curto de uma falha de CONEXÃO, em palavras: "erro 500 no provedor", "sem
    configuração", "sem conexão com o provedor" (nunca o JSON do provedor)."""
    texto = str(erro or "")
    achado = _HTTP.search(texto)
    if achado:
        return env._("erro %s no provedor", achado.group(2))
    if re.search(r"configurad|configured", texto, re.IGNORECASE):
        return env._("sem configuração")
    return env._("sem conexão com o provedor")


def falha_em_palavras(env, erro):
    """A frase de um envio que falhou, para a recepção e o admin (nunca o JSON do provedor)."""
    motivo = classificar_falha(erro)
    if motivo == FALHA_SEM_WHATSAPP:
        return env._("Este número não tem WhatsApp.")
    if motivo == FALHA_CONEXAO:
        return env._("O WhatsApp da clínica não respondeu (%s).", falha_detalhe(env, erro))
    return env._("O WhatsApp não aceitou a mensagem.")


class WlConexao(models.AbstractModel):
    _name = "wl.conexao"
    _description = "Conexão do WhatsApp (estado e aviso a quem depende dele)"

    # ── Ler ─────────────────────────────────────────────────────────────
    @api.model
    def _wl_conexao_estado(self):
        """{"conectado": True | False | None (nunca avisado), "desde": datetime | False,
        "detalhe": str, "origem": str}."""
        ICP = self.env["ir.config_parameter"].sudo()
        estado = ICP.get_param(PARAM_ESTADO, "")
        desde = ICP.get_param(PARAM_DESDE, "")
        return {
            "conectado": {CONECTADO: True, DESCONECTADO: False}.get(estado),
            "desde": fields.Datetime.to_datetime(desde) if desde else False,
            "detalhe": ICP.get_param(PARAM_DETALHE, ""),
            "origem": ICP.get_param(PARAM_ORIGEM, ""),
        }

    @api.model
    def _wl_desconectado(self):
        """O WhatsApp está marcado como desconectado (pelo webhook ou por quem envia)."""
        return self.env["ir.config_parameter"].sudo().get_param(PARAM_ESTADO, "") == DESCONECTADO

    # ── Registrar ───────────────────────────────────────────────────────
    @api.model
    def _wl_conexao_evento(self, estado, instancia=None, codigo=None):
        """O `connection.update` da Evolution. Devolve True quando o estado MUDOU (o gancho foi
        chamado). "connecting" e estados desconhecidos não mudam nada; aviso de outra instância
        (não a das Configurações) também não."""
        estado = str(estado or "").strip().lower()
        configurada = self.env["ir.config_parameter"].sudo().get_param("wl.evolution_instance", "")
        if instancia and configurada and str(instancia) != configurada:
            _logger.info("wl.conexao: aviso de outra instância (%s), ignorado.", instancia)
            return False
        if estado in EVOLUTION_ABERTO:
            return self._wl_conexao_registrar(
                True, self.env._("a Evolution avisou que o WhatsApp conectou"), origem="webhook")
        if estado in EVOLUTION_FECHADO:
            if str(codigo or "") == str(CODIGO_SAIU_DA_SESSAO):
                detalhe = self.env._("a Evolution avisou que o WhatsApp desconectou: o aparelho "
                                     "saiu da sessão (código 401) — é preciso ler o QR Code de novo")
            elif codigo not in (None, "", 200, "200"):
                detalhe = self.env._("a Evolution avisou que o WhatsApp desconectou (código %s)",
                                     codigo)
            else:
                detalhe = self.env._("a Evolution avisou que o WhatsApp desconectou")
            return self._wl_conexao_registrar(False, detalhe, origem="webhook")
        return False

    @api.model
    def _wl_conexao_registrar(self, conectado, detalhe="", origem="webhook"):
        """Grava o estado e, só na TROCA (conectado ↔ desconectado), chama o gancho
        `_wl_conexao_mudou` sob savepoint. Devolve True quando mudou."""
        conectado = bool(conectado)
        atual = self._wl_conexao_estado()
        if atual["conectado"] is conectado:
            return False
        if atual["conectado"] is None and conectado:
            # Nunca avisado e agora "conectado": é o normal — grava, sem gancho (nada a retomar).
            self._wl_conexao_gravar(conectado, detalhe, origem)
            return False
        desde = self._wl_conexao_gravar(conectado, detalhe, origem)
        _logger.warning("wl.conexao: WhatsApp %s (%s; origem %s).",
                        "conectado" if conectado else "DESCONECTADO", detalhe or "-", origem)
        try:
            with self.env.cr.savepoint():
                self._wl_conexao_mudou(conectado, desde, detalhe or "", origem)
        except Exception:  # noqa: BLE001 — savepoint acima; o estado já valeu
            _logger.exception("wl.conexao: quem escuta a troca de conexão falhou (origem %s); o "
                              "estado foi registrado.", origem)
        return True

    @api.model
    def _wl_conexao_gravar(self, conectado, detalhe, origem):
        ICP = self.env["ir.config_parameter"].sudo()
        desde = fields.Datetime.now()
        ICP.set_param(PARAM_ESTADO, CONECTADO if conectado else DESCONECTADO)
        ICP.set_param(PARAM_DESDE, fields.Datetime.to_string(desde))
        ICP.set_param(PARAM_DETALHE, (detalhe or "")[:250])
        ICP.set_param(PARAM_ORIGEM, origem or "")
        return desde

    # ── Gancho ──────────────────────────────────────────────────────────
    @api.model
    def _wl_conexao_mudou(self, conectado, desde, detalhe, origem):
        """Gancho: o WhatsApp da clínica acabou de CAIR (`conectado=False`) ou de VOLTAR (`True`),
        desde `desde` (UTC), pelo motivo `detalhe` (em palavras), avisado por `origem` ("webhook"
        ou "envio").

        Padrão: nada. Quem depende do WhatsApp estende com `super()` — o autoatendimento do
        convênio pausa a fila, avisa o admin uma vez e retoma ao voltar. Chamado só na troca, já
        sob savepoint (`_wl_conexao_registrar`); não devolve nada."""
        return None

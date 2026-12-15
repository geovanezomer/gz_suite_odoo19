# Copyright (C) 2025 GZ Consultoria
# License LGPL-3 or later (http://www.gnu.org/licenses/lgpl.html)
#
# API REST/JSON para a extensão Chrome de recepção.
#
# Todos os endpoints usam type="jsonrpc" — o Odoo automaticamente:
#   - Deserializa o corpo da requisição para dict Python
#   - Serializa a resposta como JSON-RPC (envelopa em {"result": ...})
#   - Aplica CSRF? NÃO em endpoints json (é o comportamento nativo)
#   - Aplica auth="user" — 401 se não houver sessão válida
#
# CORS/cookie: como a extensão roda em web.whatsapp.com e chama
# odoo.gzx.com.br, o navegador só envia o cookie de sessão do Odoo se:
#   1. O manifest.json da extensão declarar host_permissions para o Odoo
#   2. O cookie tiver SameSite=None; Secure — que é o padrão do Odoo
#      quando proxy_mode=True e HTTPS.
#
# Contrato de erros: todos os endpoints devolvem
#   { "ok": True, "data": {...} }              em sucesso
#   { "ok": False, "error": "mensagem" }       em falha esperada
#
# A extensão trata esses dois casos. Erros inesperados (500) o Odoo
# devolve no envelope padrão json-rpc {"error": {...}} — a extensão
# também trata e mostra "erro interno, contate suporte".
#
# Toda escrita roda dentro de `cr.savepoint()`: o `create` insere a linha
# ANTES da constraint recusar, e a rota que captura o erro e responde
# normalmente confirmava a transação com a consulta recusada dentro.
#
# ── Contrato 1.1.0 (upgrade clínico, onda 2, tarefa A3 — 12/10/2026) ──
# Formato do envelope e nomes das rotas e dos parâmetros antigos: iguais.
# O que mudou (tudo compatível com a extensão em campo):
#   * free_slots — grade ÚNICA da clínica (a mesma do portal, do app e do
#     MCP: feriado, sala, limpeza, passo de 30 min), horas no fuso da
#     EMPRESA do profissional (o do navegador não entra). Novo parâmetro
#     opcional `tipo_consulta_id`; sem `duracao_minutos`, a duração é a do
#     serviço (ou do serviço padrão do profissional), não 30 fixo.
#   * schedule_consulta — grava a origem `gz_canal='whatsapp'`; `data_hora`
#     aceita o formato que free_slots devolve ('AAAA-MM-DDTHH:MM:SS') e o
#     `toISOString()` do JavaScript ('...Z', com milissegundos ou
#     deslocamento) — antes o 'T' derrubava a rota com erro interno;
#     `duracao_minutos` opcional (padrão: a do serviço); `tipo_visita`
#     conferido contra TIPOS_AGENDAMENTO ("encaixe" = is_encaixe).
#   * reschedule_consulta — devolve a consulta AGENDADA: a própria, ou a
#     NOVA quando a origem é falta/cancelada (`remarcada_de_id` aponta a
#     origem). Novo parâmetro opcional `motivo_tipo` (paciente, clinica,
#     profissional, outro; padrão paciente).
#   * cancel_consulta — pela porta única `gz_cancelar(..., canal='whatsapp')`;
#     aceita os 6 motivos de MOTIVOS_CANCELAMENTO (os 4 códigos antigos
#     continuam); novo parâmetro opcional `quem` (só no "outro").
#   * cancel_reasons — a mesma lista que cancel_consulta aceita.
#   * form_options — `tipos_visita` vem de TIPOS_AGENDAMENTO (sem
#     "encaixe": a extensão tem a própria caixa, com o motivo).
#   * Serialização — `cpf` = `vat` (onde a suíte guarda o CPF); a consulta
#     ganha `gz_canal`, `remarcada_de_id` e `cancelamento_motivo`.
#   * search_partners — CPF casa pelos dígitos (o `vat` vem formatado).
#   * update_partner — opt-in do WhatsApp carimbado com a origem
#     "Extensão da recepção (WhatsApp)".
#
# ── V4 (09/11/2026, conselho V3, BUG-05) — compatível, sem mudar a versão ──
#   * update_partner — no TITULAR (contato protegido, `gz_contato_protegido`
#     do gz_clinica) o celular e o e-mail que MUDAM saem da gravação: o resto
#     (nome, endereço, opt-in…) é salvo, e `data.aviso` diz para usar o
#     "Atualizar contato". Antes a trava do núcleo recusava o `write` inteiro e
#     o endereço digitado se perdia. `data.aviso` é "" quando não há o que dizer.

import functools
import logging
from datetime import datetime, timedelta, timezone

from odoo import _, fields, http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request

from odoo.addons.gz_clinica.models.consulta_fluxo import MOTIVOS_LEGADOS
from odoo.addons.gz_clinica.models.contato import chave_celular, email_normalizado
from odoo.addons.gz_clinica.models.consulta_reagendamento import (
    MOTIVOS_REAGENDAMENTO,
)
from odoo.addons.gz_clinica.models.gz_selecoes import (
    MOTIVOS_CANCELAMENTO, TIPOS_AGENDAMENTO,
)

_logger = logging.getLogger(__name__)

#: Versão do contrato devolvida em /version (ver o histórico acima).
API_VERSION = "1.1.0"

#: Porta de entrada desta API (`gz_canal` da consulta e canal do
#: cancelamento): a recepção atendendo pelo WhatsApp Web.
CANAL_EXTENSAO = "whatsapp"

#: BUG-05 (V4): o que a extensão diz quando o celular/e-mail do titular ficou de fora.
TEXTO_CONTATO_DE_TITULAR = (
    "Os outros dados foram salvos. Celular e e-mail de titular não mudam por aqui: "
    "use o \"Atualizar contato\".")

#: Caracteres que a recepção digita junto de um CPF ou telefone.
_SEPARADORES_NUMERO = frozenset(" .-()+/")


# ═══════════════════════════════════════════════════════════════════
# Helpers
# ═══════════════════════════════════════════════════════════════════

def _ok(data=None):
    return {"ok": True, "data": data or {}}


def _err(message, code=None):
    payload = {"ok": False, "error": str(message)}
    if code:
        payload["code"] = code
    return payload


def _contato_de_titular_que_muda(partner, vals):
    """BUG-05 (V4): os campos de contato (`phone`, `email`) de `vals` que a
    trava do núcleo recusaria — o contato é protegido (titular) e o valor
    MUDA de fato, com a mesma comparação da trava (o mesmo celular noutro
    formato e o mesmo e-mail noutra caixa não mudam)."""
    if not ({"phone", "email"} & set(vals)) or not partner.gz_contato_protegido:
        return []
    mudam = []
    if "phone" in vals and chave_celular(vals["phone"] or "") != chave_celular(
            partner.phone or ""):
        mudam.append("phone")
    if "email" in vals and email_normalizado(vals["email"]) != email_normalizado(
            partner.email):
        mudam.append("email")
    return mudam


def _so_equipe_interna(rota):
    """FP1 (gancho H9 da Gestão de Contratos): toda rota desta API é da EQUIPE INTERNA.

    `auth="user"` aceita qualquer usuário logado — o portal também (o paciente em `/my` e, com a
    Gestão de Contratos, a recepcionista de usuário portal). A ACL barrava parte das leituras, mas
    não as rotas que leem ou escrevem em `sudo` (o envio de WhatsApp, por exemplo). Primeira coisa
    de cada rota, antes de ler qualquer parâmetro: usuário interno, senão a recusa no envelope da
    API. Abaixo do `@http.route`, com `functools.wraps` (o Odoo lê a assinatura da rota pelo
    `__wrapped__`)."""
    @functools.wraps(rota)
    def so_interno(self, *args, **kwargs):
        if not request.env.user._is_internal():
            return _err(_("Esta API é só da equipe interna da clínica."), code="forbidden")
        return rota(self, *args, **kwargs)
    so_interno._gz_so_interno = True          # o teste confere que nenhuma rota ficou sem
    return so_interno


def _iso_utc(dt):
    """Converte datetime naive do Odoo (que É UTC) em ISO 8601 COM o
    sufixo Z.

    Por que importa: o Odoo armazena datetimes em UTC mas sem tzinfo.
    O `.isoformat()` puro gera "2026-08-03T18:30:00" — string sem
    marcador de fuso. O `new Date(...)` do JavaScript interpreta string
    assim como horário LOCAL, não UTC. Resultado: no Brasil (UTC-3) a
    consulta aparecia 3h adiantada na extensão.

    Com o "Z" explícito, o JS entende que é UTC e converte pro fuso do
    navegador corretamente na hora de exibir.
    """
    if not dt:
        return None
    return dt.strftime("%Y-%m-%dT%H:%M:%S") + "Z"


def _utc_ingenuo(valor):
    """Data e hora vindas da extensão → datetime UTC ingênuo (o que o Odoo
    grava), ou None se não for uma data e hora.

    Aceita 'AAAA-MM-DD HH:MM:SS' (formato do Odoo), 'AAAA-MM-DDTHH:MM:SS'
    (o que `free_slots` devolve) e o `toISOString()` do JavaScript ('Z',
    milissegundos) ou um deslocamento ('-03:00'), convertido para UTC.
    Sem fuso, o valor JÁ é UTC (contrato da API).

    O campo Datetime do Odoo só conhece o primeiro formato: o 'T' chegava
    ao `create` e estourava `ValueError` — erro interno na extensão, para
    o horário que a própria API tinha oferecido.
    """
    if not isinstance(valor, str) or len(valor.strip()) <= 10:
        return None  # só a data não é horário de consulta
    texto = valor.strip()
    if texto[-1] in "Zz":
        texto = texto[:-1] + "+00:00"
    try:
        instante = datetime.fromisoformat(texto)
    except ValueError:
        return None
    if instante.tzinfo is not None:
        instante = instante.astimezone(timezone.utc).replace(tzinfo=None)
    return instante.replace(microsecond=0)


def _partners_por_cpf(env, digitos, limite):
    """Pessoas cujo CPF (`vat`) tem estes 11 dígitos.

    O CPF da suíte mora em `vat` e o l10n_br o grava FORMATADO
    (123.456.789-09); a recepção digita só os números. `ilike` não casa
    um com o outro: compara-se pelos dígitos, com a mesma expressão do
    índice funcional e da unicidade do CPF (`paciente.py`) e do totem.

    O SQL só acha os ids; o `search` sobre eles aplica as regras de acesso
    de quem pergunta (empresa, arquivados).
    """
    env.cr.execute(
        """
        SELECT id FROM res_partner
         WHERE vat IS NOT NULL
           AND regexp_replace(vat, '\\D', '', 'g') = %s
         LIMIT 50
        """,
        (digitos,),
    )
    ids = [linha[0] for linha in env.cr.fetchall()]
    if not ids:
        return env["res.partner"]
    return env["res.partner"].search(
        [("id", "in", ids)], limit=limite, order="name asc")


def _motivos_cancelamento_aceitos():
    """Códigos que `cancel_consulta` aceita: os de MOTIVOS_CANCELAMENTO e
    os antigos que `gz_cancelar` ainda traduz (MOTIVOS_LEGADOS)."""
    return set(dict(MOTIVOS_CANCELAMENTO)) | set(MOTIVOS_LEGADOS)


def _boost_por_agenda(env, partner_id, agora=None):
    """{categoria: pontos} pela agenda do paciente — "hoje" e "amanhã" no
    dia da FILIAL (`env.company`).

    Contava o dia UTC: a partir das 21h em Brasília, a consulta das 22h de
    hoje caía em "amanhã" e a das 10h de amanhã em "hoje". `agora` (UTC
    ingênuo) existe para o teste fixar o relógio.
    """
    Consulta = env["gz.clinica.consulta"]
    empresa = env.company
    agora = agora or fields.Datetime.now()
    hoje = Consulta._gz_local(agora, company=empresa).date()
    inicio_hoje, inicio_amanha, inicio_depois = (
        Consulta._gz_para_utc(hoje + timedelta(days=n), 0.0, company=empresa)
        for n in (0, 1, 2))
    paciente = int(partner_id)

    hoje_qtd = Consulta.search_count([
        ("paciente_id", "=", paciente),
        ("data_hora", ">=", inicio_hoje),
        ("data_hora", "<", inicio_amanha),
        ("estado", "in", ("agendada", "sala_espera")),
    ])
    amanha_qtd = Consulta.search_count([
        ("paciente_id", "=", paciente),
        ("data_hora", ">=", inicio_amanha),
        ("data_hora", "<", inicio_depois),
        ("estado", "=", "agendada"),
    ])
    futura_qualquer = Consulta.search_count([
        ("paciente_id", "=", paciente),
        ("data_hora", ">=", agora),
        ("estado", "=", "agendada"),
    ])

    boost = {}
    if hoje_qtd:
        boost.update({"confirmacao": 1000, "orientacao": 800, "lembrete": 700})
    elif amanha_qtd:
        boost.update({"lembrete": 900, "confirmacao": 700})
    elif not futura_qualquer:
        boost.update({"saudacao": 500, "outro": 300})
    return boost


def _serialize_partner(partner):
    """Formato canônico do paciente devolvido pra extensão.

    Só campos que a UI precisa mostrar. Cortar aqui reduz payload e evita
    vazamento acidental de campos sensíveis se um dia alguém adicionar
    algo novo em res.partner — a UI vê o que a gente exporta, ponto.
    """
    if not partner or not partner.exists():
        return None

    # ── Convênio ativo ───────────────────────────────────────────────
    # Um paciente pode ter vários convênios cadastrados; mostramos o
    # ativo mais recente (o _order do modelo já é "ativo desc, id desc").
    convenio_info = None
    if "convenio_ids" in partner._fields:
        conv = partner.convenio_ids.filtered(lambda c: c.ativo)[:1]
        if conv:
            convenio_info = {
                "linha_id": conv.id,
                "convenio_id": conv.convenio_id.id if conv.convenio_id else None,
                "convenio_nome": conv.convenio_id.name if conv.convenio_id else "",
                "is_cooperativa": bool(conv.convenio_is_cooperativa),
                "numero_identificacao": conv.numero_identificacao or "",
                # Rótulo já resolvido no servidor — evita a extensão ter
                # que replicar a regra de negócio "cooperativa usa UC,
                # resto usa carteirinha".
                "numero_label": (
                    "Número da UC" if conv.convenio_is_cooperativa
                    else "Número da Carteirinha"
                ),
                "tipo_titularidade": conv.tipo_titularidade or "",
                # `nome_titular` NUNCA existiu no vínculo (auditoria
                # 22/09/2026): a leitura levantava AttributeError para
                # todo paciente com convênio ativo, e a busca, o painel e
                # a edição da extensão quebravam justamente para os
                # associados. O titular é o `titular_id` do vínculo.
                "nome_titular": conv.titular_id.name or "",
                "data_validade": (
                    conv.data_validade.isoformat() if conv.data_validade else None
                ),
            }

    # ── Endereço completo, montado em uma linha ─────────────────────
    partes_endereco = [
        partner.street or "",
        partner.street2 or "",
        partner.city or "",
        partner.state_id.name if partner.state_id else "",
        partner.zip or "",
    ]
    endereco_completo = " · ".join(p for p in partes_endereco if p)

    return {
        "id": partner.id,
        "name": partner.name or "",
        "phone": partner.phone or "",
        "email": partner.email or "",
        # O CPF da suíte mora em `vat` (formatado pelo l10n_br). O
        # `l10n_br_cnpj_cpf` lido antes por `getattr` não existe em modelo
        # nenhum da base: o default escondia o nome (auditoria da A3).
        "cpf": partner.vat or "",
        "wa_opt_in": partner.gz_wa_opt_in if "gz_wa_opt_in" in partner._fields else False,
        "wa_clinical_opt_in": partner.gz_wa_clinical_opt_in if "gz_wa_clinical_opt_in" in partner._fields else False,

        # ── Dados clínicos/cadastrais adicionais ────────────────────
        "data_nascimento": (
            partner.data_nascimento.isoformat()
            if "data_nascimento" in partner._fields and partner.data_nascimento
            else None
        ),
        "idade": (
            partner.idade or ""
            if "idade" in partner._fields else ""
        ),
        "convenio": convenio_info,

        # Endereço: campos individuais (pra edição) + string montada
        # (pra exibição). A UI usa a montada em modo leitura e os
        # individuais no formulário de edição.
        "endereco_completo": endereco_completo,
        "street": partner.street or "",
        "street2": partner.street2 or "",
        "zip": partner.zip or "",
        "city": partner.city or "",
        "state_id": partner.state_id.id if partner.state_id else None,
        "state_nome": partner.state_id.name if partner.state_id else "",
    }


def _serialize_consulta(c):
    return {
        "id": c.id,
        "name": c.name or "",
        "paciente_id": c.paciente_id.id if c.paciente_id else None,
        "paciente_nome": c.paciente_id.name if c.paciente_id else "",
        "data_hora": _iso_utc(c.data_hora),
        "duracao_minutos": c.duracao_minutos or 0,
        "profissional_id": c.profissional_id.id if c.profissional_id else None,
        "profissional_nome": c.profissional_id.name if c.profissional_id else "",
        "consultorio_id": c.consultorio_id.id if c.consultorio_id else None,
        "consultorio_nome": c.consultorio_id.name if c.consultorio_id else "",
        "tipo_consulta_id": c.tipo_consulta_id.id if c.tipo_consulta_id else None,
        "tipo_consulta_nome": c.tipo_consulta_id.name if c.tipo_consulta_id else "",
        "convenio_id": c.convenio_id.id if c.convenio_id else None,
        "convenio_nome": c.convenio_id.name if c.convenio_id else "",
        "tipo_visita": c.tipo_visita or "",
        "estado": c.estado or "",
        "company_id": c.company_id.id if c.company_id else None,
        # Contrato 1.1.0: origem, elo da remarcação (a consulta nova de
        # uma falta/cancelada aponta a original) e motivo do cancelamento.
        "gz_canal": c.gz_canal or "",
        "remarcada_de_id": c.gz_remarcada_de_id.id or None,
        "cancelamento_motivo": c.gz_cancelamento_motivo or "",
    }


def _serialize_activity(a):
    return {
        "id": a.id,
        "summary": a.summary or "",
        "note": (a.note or "").replace("<p>", "").replace("</p>", "")[:200],
        "date_deadline": a.date_deadline.isoformat() if a.date_deadline else None,
        "user_id": a.user_id.id if a.user_id else None,
        "user_name": a.user_id.name if a.user_id else "",
        "activity_type": a.activity_type_id.name if a.activity_type_id else "",
        "state": a.state or "",
    }


def _get_partner_by_phone(env, phone):
    """Acha res.partner pelo telefone usando a MESMA normalização do
    Whats MKT (wl.lead.normalize_phone). Isso garante que 5548999991234,
    (48) 99999-1234, +55 48 9 9999-1234 e 48 99999 1234 achem o mesmo
    paciente — mesma lógica dos lembretes automáticos e do CRM.

    Estratégia:
      1. Normaliza o telefone recebido
      2. Faz search em phone aplicando MESMA normalização via SQL
         (indice btree em versões normalizadas seria ideal, mas overkill
         pra 3 recepcionistas)
    """
    if not phone:
        return env["res.partner"]

    normalized = env["wl.lead"].normalize_phone(phone) or ""
    if not normalized:
        return env["res.partner"]

    # Como não temos coluna normalizada indexada, buscamos os candidatos
    # por sufixo (últimos 8 dígitos são únicos no Brasil na prática) e
    # filtramos em Python. Se o volume de contatos crescer muito
    # (>10k pacientes), pode valer criar índice funcional.
    suffix = normalized[-8:]
    if not suffix:
        return env["res.partner"]

    # Odoo 19 removeu o campo `mobile` de res.partner — só existe
    # `phone`. Manter referência a mobile levanta
    # "'res.partner' object has no attribute 'mobile'".
    Partner = env["res.partner"]
    candidatos = Partner.search([
        ("phone", "ilike", suffix),
    ], limit=50)

    for p in candidatos:
        if p.phone and env["wl.lead"].normalize_phone(p.phone) == normalized:
            return p
    return env["res.partner"]


# ═══════════════════════════════════════════════════════════════════
# Endpoints
# ═══════════════════════════════════════════════════════════════════

class RecepcaoApiController(http.Controller):

    # ── Sanity check — usado pela extensão para saber se está logada ─
    @http.route(
        "/recepcao/api/version", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def version(self, **_kw):
        """Retorna a versão da API e dados do usuário logado. A extensão
        chama isso no startup para confirmar sessão válida e mostrar o
        nome da recepcionista no cabeçalho do painel."""
        user = request.env.user
        return _ok({
            "api_version": API_VERSION,
            "user_id": user.id,
            "user_name": user.name,
            "company_id": user.company_id.id,
            "company_name": user.company_id.name,
        })

    # ── Buscar paciente pelo telefone (o "cabeçalho" da conversa) ────
    @http.route(
        "/recepcao/api/lookup_partner", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def lookup_partner(self, phone=None, **_kw):
        """Recebe o telefone do chat aberto no WhatsApp Web (extraído
        pela extensão via DOM) e devolve o paciente correspondente, ou
        null se não estiver cadastrado."""
        if not phone:
            return _err(_("Telefone não informado."))

        partner = _get_partner_by_phone(request.env, phone)
        if not partner:
            return _ok({"found": False, "partner": None})

        return _ok({
            "found": True,
            "partner": _serialize_partner(partner),
        })

    # ── Busca livre de paciente por nome/CPF/telefone ────────────────
    @http.route(
        "/recepcao/api/search_partners", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def search_partners(self, query=None, limit=15, **_kw):
        """Busca livre para autocomplete: recepcionista digita nome,
        pedaço do nome, CPF (com ou sem pontos) ou telefone (qualquer
        formato) e recebe pacientes candidatos.

        Casos de uso:
        1. Identificação manual: WhatsApp mostra "Zé Silva" — recepção
           digita "Zé Silva" ou o CPF e escolhe qual dos pacientes da
           base é. Da próxima vez, a extensão já sabe automaticamente
           (armazena mapping local).
        2. Agendar pra terceiro: contato no WhatsApp é o pai, mas a
           consulta é da filha. Recepção busca a filha e agenda pra ela.

        Estratégia:
        - Se a query só tem dígitos e separadores (espaço . - ( ) + /):
          * 11 dígitos: CPF primeiro, comparando os DÍGITOS do `vat` (o
            l10n_br grava o CPF formatado; quem digita manda só números,
            ou com pontos e traço — os dois casam);
          * 10+ dígitos (ou CPF que não achou ninguém): telefone, com a
            mesma normalização do wl.lead
        - Caso contrário, procura em name (e em vat, se houver dígito)
          via ilike
        Limita a 15 resultados por padrão para não sobrecarregar a UI.
        """
        query = (query or "").strip()
        if len(query) < 2:
            return _ok({"partners": []})

        Partner = request.env["res.partner"]
        limit = max(1, min(int(limit or 15), 50))

        digits_only = "".join(c for c in query if c.isdigit())
        so_numero = bool(digits_only) and all(
            c.isdigit() or c in _SEPARADORES_NUMERO for c in query)
        if so_numero and len(digits_only) >= 10:
            # A busca puramente numérica pode ser CPF (11 dígitos) ou
            # telefone (10-13). Testamos os dois — pacientes com CPF
            # não têm 12+ dígitos, então o overlap é pequeno.
            if len(digits_only) == 11:
                # 11 dígitos ambíguos: pode ser CPF ou celular BR.
                # Testa como CPF primeiro; se não achar, cai pra telefone.
                cpf_hits = _partners_por_cpf(
                    request.env, digits_only, limit)
                if cpf_hits:
                    return _ok({"partners": [_serialize_partner(p) for p in cpf_hits]})

            # Não achou por CPF (ou não tem 11 dígitos): busca por telefone
            suffix = digits_only[-8:]
            candidatos = Partner.search([
                ("phone", "ilike", suffix),
            ], limit=limit * 2)  # busca mais candidatos, filtramos abaixo
            normalized = request.env["wl.lead"].normalize_phone(digits_only) or digits_only
            matches = []
            for p in candidatos:
                if p.phone and request.env["wl.lead"].normalize_phone(p.phone) == normalized:
                    matches.append(p)
            return _ok({"partners": [_serialize_partner(p) for p in matches[:limit]]})

        # Query textual: busca por nome (ilike) OU CPF formatado com pontos
        # A regra de negócio "res.partner só pacientes" NÃO é aplicada
        # aqui porque nem toda base de vocês marca is_paciente. Se
        # amanhã quiser filtrar, é adicionar ("is_paciente", "=", True)
        # ao domínio.
        domain = [("name", "ilike", query)]
        if digits_only:
            # Se tem dígito, também tenta como pedaço de CPF (`vat`)
            domain = ["|", ("name", "ilike", query), ("vat", "ilike", query)]

        results = Partner.search(domain, limit=limit, order="name asc")
        return _ok({"partners": [_serialize_partner(p) for p in results]})

    # ── Dashboard agregado — UMA chamada, pacote completo ────────────
    @http.route(
        "/recepcao/api/partner_dashboard", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def partner_dashboard(self, partner_id=None, **_kw):
        """Devolve num único JSON:
          - dados do paciente
          - próxima consulta (agendada)
          - últimas 5 consultas (histórico)
          - tarefas abertas no paciente
          - plano de tratamento ativo (se houver)
          - alertas críticos (alergias, medicações)

        Motivo de ser um único endpoint: latência da UI. Ao trocar de
        conversa a recepcionista quer ver TUDO instantaneamente, não uma
        chamada por seção com "carregando..." em cada uma.
        """
        if not partner_id:
            return _err(_("partner_id não informado."))

        Partner = request.env["res.partner"]
        partner = Partner.browse(int(partner_id))
        if not partner.exists():
            return _err(_("Paciente não encontrado."), code="not_found")

        # try/except em torno das leituras — se o usuário não tem
        # permissão em algum modelo (ACL do grupo), devolvemos o que der
        # em vez de crashar tudo. Mais robusto pra UI.
        try:
            Consulta = request.env["gz.clinica.consulta"]
            now = fields.Datetime.now()

            proxima = Consulta.search([
                ("paciente_id", "=", partner.id),
                ("estado", "in", ("agendada", "sala_espera",
                                  "aguardando_triagem", "em_triagem",
                                  "aguardando_medico")),
                ("data_hora", ">=", now),
            ], limit=1, order="data_hora asc")

            # TODAS as futuras — a extensão lista com botões de
            # reagendar/cancelar em cada uma. Limite de 20 é folga
            # generosa: paciente com mais de 20 consultas futuras
            # marcadas é caso patológico de agenda, não uso normal.
            futuras = Consulta.search([
                ("paciente_id", "=", partner.id),
                ("estado", "in", ("agendada", "sala_espera",
                                  "aguardando_triagem", "em_triagem",
                                  "aguardando_medico")),
                ("data_hora", ">=", now),
            ], limit=20, order="data_hora asc")

            historico = Consulta.search([
                ("paciente_id", "=", partner.id),
                ("estado", "in", ("finalizada", "cancelada", "falta")),
            ], limit=5, order="data_hora desc")
        except AccessError:
            _logger.warning(
                "recepcao/partner_dashboard: sem permissão em gz.clinica.consulta "
                "para user %s", request.env.user.id,
            )
            proxima = request.env["gz.clinica.consulta"]
            futuras = proxima
            historico = proxima

        try:
            Activity = request.env["mail.activity"]
            tarefas = Activity.search([
                ("res_model", "=", "res.partner"),
                ("res_id", "=", partner.id),
            ], order="date_deadline asc")
        except AccessError:
            tarefas = request.env["mail.activity"]

        # Plano de tratamento e info clínica críticas (só leitura)
        plano_ativo = None
        try:
            Plano = request.env["gz.clinica.plano.tratamento"]
            plano = Plano.search([
                ("paciente_id", "=", partner.id),
                ("estado", "in", ("aprovado", "em_execucao")),
            ], limit=1, order="write_date desc")
            if plano:
                plano_ativo = {
                    "id": plano.id,
                    "estado": plano.estado,
                    "descricao": (plano.name or "")[:100],
                }
        except (AccessError, KeyError):
            pass  # módulo pode não estar instalado ou usuário sem acesso

        # Alertas críticos: pegar da última consulta que tenha info
        alertas = {"alergias": "", "medicacoes": ""}
        # Campos da própria consulta (`consulta.py`, related do paciente):
        # leitura direta, sem `getattr` com default escondendo o nome.
        for c in historico:
            if not alertas["alergias"] and c.paciente_alergias:
                alertas["alergias"] = c.paciente_alergias[:200]
            if not alertas["medicacoes"] and c.paciente_medicacoes:
                alertas["medicacoes"] = c.paciente_medicacoes[:200]
            if alertas["alergias"] and alertas["medicacoes"]:
                break

        return _ok({
            "partner": _serialize_partner(partner),
            "proxima_consulta": _serialize_consulta(proxima) if proxima else None,
            "consultas_futuras": [_serialize_consulta(c) for c in futuras],
            "historico": [_serialize_consulta(c) for c in historico],
            "tarefas_abertas": [_serialize_activity(a) for a in tarefas],
            "plano_tratamento": plano_ativo,
            "alertas": alertas,
        })

    # ── Opções para os formulários da extensão ──────────────────────
    @http.route(
        "/recepcao/api/form_options", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def form_options(self, **_kw):
        """Devolve todas as listas que os <select> do formulário de
        agendamento precisam, numa chamada só.

        A extensão chama isso UMA vez ao abrir (não a cada agendamento)
        e guarda em memória — essas listas mudam raramente (cadastrar
        um profissional novo é evento de semanas, não de minutos).

        Inclui `duracao_padrao` em tipos_consulta para que a extensão
        possa pré-preencher a duração quando a recepção escolhe o tipo,
        replicando o comportamento do formulário nativo do Odoo.
        """
        company = request.env.company

        Employee = request.env["hr.employee"]
        profissionais = Employee.search([
            ("is_profissional_saude", "=", True),
        ], order="name asc")

        TipoConsulta = request.env["gz.clinica.tipo.consulta"]
        tipos = TipoConsulta.search([], order="name asc")

        Consultorio = request.env["gz.clinica.consultorio"]
        consultorios = Consultorio.search([], order="name asc")

        # Convênios são res.partner com is_convenio=True — mesmo domínio
        # que o campo convenio_id da consulta usa.
        Partner = request.env["res.partner"]
        convenios = Partner.search([
            ("is_convenio", "=", True),
            ("is_company", "=", True),
        ], order="name asc")

        return _ok({
            "profissionais": [
                {
                    "id": p.id,
                    "name": p.name,
                    "especialidade": (
                        p.especialidade_id.name
                        if "especialidade_id" in p._fields and p.especialidade_id
                        else ""
                    ),
                }
                for p in profissionais
            ],
            "tipos_consulta": [
                {
                    "id": t.id,
                    "name": t.name,
                    "duracao_padrao": int(t.duracao_padrao or 30),
                }
                for t in tipos
            ],
            "consultorios": [
                {"id": c.id, "name": c.name} for c in consultorios
            ],
            "convenios": [
                {"id": c.id, "name": c.name} for c in convenios
            ],
            # A lista única (`gz_selecoes`), sem "encaixe": a extensão
            # marca o encaixe pela própria caixa, que exige o motivo.
            "tipos_visita": [
                {"value": valor, "label": rotulo}
                for valor, rotulo in TIPOS_AGENDAMENTO
                if valor != "encaixe"
            ],
            "company_id": company.id,
            "company_name": company.name,
        })

    @http.route(
        "/recepcao/api/update_partner", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def update_partner(self, partner_id=None, **kwargs):
        """Atualiza dados cadastrais do paciente.

        SEGURANÇA — allowlist explícita
        --------------------------------
        Só os campos listados em CAMPOS_EDITAVEIS podem ser alterados.
        Qualquer outro campo enviado é IGNORADO silenciosamente, não
        levanta erro. Motivo: se um dia alguém (ou um bug) mandar
        `{"partner_id": 1, "is_company": true}` ou um campo contábil,
        a extensão não vira um vetor de escrita arbitrária em
        res.partner — que é o modelo mais interconectado do Odoo.

        A allowlist é a única fonte da verdade sobre o que a recepção
        pode editar. Ampliar exige mudar código aqui, o que aparece em
        code review.

        CONVÊNIO
        --------
        Campos de convênio vivem em gz.clinica.paciente.convenio (linha
        separada), não em res.partner. São tratados à parte, no bloco
        abaixo, e só atualizam a linha ATIVA — criar/remover convênio
        continua sendo operação do Odoo, não da extensão.
        """
        if not partner_id:
            return _err(_("partner_id não informado."))

        CAMPOS_EDITAVEIS = {
            "name", "phone", "email",
            "street", "street2", "zip", "city", "state_id",
            "data_nascimento",
            "gz_wa_opt_in", "gz_wa_clinical_opt_in",
        }

        Partner = request.env["res.partner"]
        partner = Partner.browse(int(partner_id))
        if not partner.exists():
            return _err(_("Paciente não encontrado."), code="not_found")

        vals = {}
        for campo, valor in kwargs.items():
            if campo not in CAMPOS_EDITAVEIS:
                continue
            if campo not in partner._fields:
                continue  # campo não existe nesta instalação
            if campo == "state_id":
                vals[campo] = int(valor) if valor else False
            elif campo == "data_nascimento":
                vals[campo] = valor or False
            else:
                vals[campo] = valor

        # BUG-05 (V4): o celular/e-mail do titular só muda pelo "Atualizar
        # contato" (trava do núcleo); sai da gravação, e o resto é salvo.
        aviso = ""
        fora = _contato_de_titular_que_muda(partner, vals)
        if fora:
            for campo in fora:
                vals.pop(campo)
            aviso = _(TEXTO_CONTATO_DE_TITULAR)

        try:
            with request.env.cr.savepoint():
                if vals:
                    # Opt-in ligado por aqui leva a origem no carimbo
                    # (`gz_clinica_whatsapp`, `_gz_carimbo_opt_in`): sem
                    # o contexto, ficava "Cadastro do paciente".
                    partner.with_context(
                        gz_wa_opt_in_source=_("Extensão da recepção (WhatsApp)"),
                    ).write(vals)

                # ── Convênio (linha separada) ───────────────────────
                conv_vals = {}
                if "convenio_numero_identificacao" in kwargs:
                    conv_vals["numero_identificacao"] = (
                        kwargs["convenio_numero_identificacao"] or ""
                    )
                if "convenio_tipo_titularidade" in kwargs:
                    conv_vals["tipo_titularidade"] = (
                        kwargs["convenio_tipo_titularidade"] or "titular"
                    )
                # `convenio_nome_titular` é IGNORADO: o titular é uma
                # pessoa (`titular_id`), não um texto — e o campo gravado
                # aqui não existia. Mudar a família de alguém passa pelo
                # cadastro, onde as regras do plano (trocas, quarentena)
                # se aplicam.

                if conv_vals and "convenio_ids" in partner._fields:
                    linha_ativa = partner.convenio_ids.filtered(lambda c: c.ativo)[:1]
                    if linha_ativa:
                        linha_ativa.write(conv_vals)

            # Devolve o paciente já atualizado — a extensão substitui o
            # estado local sem precisar de outra chamada.
            partner.invalidate_recordset()
            return _ok({"partner": _serialize_partner(partner), "aviso": aviso})

        except (UserError, ValidationError) as exc:
            return _err(str(exc))
        except AccessError:
            return _err(
                _("Sem permissão para editar dados do paciente."),
                code="forbidden",
            )

    @http.route(
        "/recepcao/api/states", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def states(self, country_code="BR", **_kw):
        """Lista de estados para o <select> de endereço."""
        States = request.env["res.country.state"]
        domain = []
        if country_code:
            domain.append(("country_id.code", "=", country_code))
        estados = States.search(domain, order="name asc")
        return _ok({
            "states": [{"id": s.id, "name": s.name, "code": s.code} for s in estados],
        })

    @http.route(
        "/recepcao/api/free_slots", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def free_slots(self, profissional_id=None, data=None,
                   duracao_minutos=None, tipo_consulta_id=None, **_kw):
        """Horários livres de um profissional numa data.

        Existe para a recepção NÃO descobrir o horário certo por
        tentativa e erro. Sem isso, a validação de agenda só diz
        "não pode" — a recepcionista testa 3 ou 4 horários até acertar,
        com o paciente esperando no telefone.

        A grade é a ÚNICA da clínica (`gz.clinica.consulta.
        gz_horarios_disponiveis`, pelo adaptador `hr.employee.
        gz_horarios_livres`): a mesma do portal, do app e do MCP, e que
        descarta exatamente o que o salvamento recusa — dia fechado
        (feriado, recesso), ausência, consulta do profissional, sala
        ocupada contando a limpeza —, com passo de 30 minutos.

        Duração da vaga: `duracao_minutos` quando informada; senão a do
        serviço (`tipo_consulta_id`); senão a do serviço padrão do
        profissional — a mesma cascata da consulta criada sem duração
        (`_gz_duracao_padrao`), para a vaga oferecida caber na consulta
        que será gravada.

        Horas no fuso da EMPRESA do profissional, nunca no do navegador:
        os slots vão em UTC (o formato que schedule_consulta espera) com o
        rótulo local pronto para exibir. Sem vaga, `motivo` explica.
        """
        if not (profissional_id and data):
            return _err(_("Campos obrigatórios: profissional_id, data."))
        prof = request.env["hr.employee"].browse(int(profissional_id)).exists()
        if not prof:
            return _err(_("Profissional não encontrado."), code="not_found")
        try:
            dia = fields.Date.to_date(data)
        except (TypeError, ValueError):
            dia = None
        if not dia:
            return _err(_("Data inválida. Use o formato AAAA-MM-DD."))

        duracao = int(duracao_minutos or 0)
        if not duracao:
            Tipo = request.env["gz.clinica.tipo.consulta"]
            tipo = (Tipo.browse(int(tipo_consulta_id)).exists()
                    if tipo_consulta_id else Tipo)
            duracao = request.env["gz.clinica.consulta"]._gz_duracao_padrao(
                prof, tipo)
        return _ok(prof.gz_horarios_livres(dia, duracao))

    # ── Ações de escrita (só o que o grupo pode) ─────────────────────

    @http.route(
        "/recepcao/api/schedule_consulta", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def schedule_consulta(self, partner_id=None, data_hora=None,
                          profissional_id=None, tipo_consulta_id=None,
                          tipo_visita="consulta", duracao_minutos=None,
                          consultorio_id=None, convenio_id=None,
                          is_encaixe=False, encaixe_motivo=None, **_kw):
        """Cria nova consulta. A ACL do grupo garante que só quem tem
        write em gz.clinica.consulta consegue.

        `tipo_consulta_id` (o serviço) é obrigatório nesta API. A extensão
        preenche esse select com os dados de /form_options. Sem
        `duracao_minutos`, a consulta leva a duração do serviço.

        `data_hora` chega em UTC: o `data_hora` de um slot de /free_slots
        ("2026-08-05T17:30:00"), o formato do Odoo ("2026-08-05 17:30:00")
        ou o `toISOString()` do navegador ("2026-08-05T17:30:00.000Z").

        A consulta nasce com a origem "WhatsApp (extensão)"
        (`gz_canal='whatsapp'`, pelo contexto que `_default_gz_canal` lê).
        Convênio e carteirinha, quando não informados, o modelo preenche
        pelo vínculo do paciente na data.

        ENCAIXE
        -------
        Quando a clínica ativa "Validar agenda do profissional", o
        agendamento fora da disponibilidade semanal é recusado. Para
        urgências, a recepção marca `is_encaixe=True` + motivo (ou manda
        `tipo_visita="encaixe"`, que é o mesmo).

        O encaixe NÃO contorna: profissional ausente (férias/licença),
        horário já ocupado pelo mesmo profissional, ou consultório
        ocupado. Essas continuam bloqueando — são erros operacionais,
        não rigidez de agenda.
        """
        faltando = [
            campo for campo, valor in (
                ("partner_id", partner_id),
                ("data_hora", data_hora),
                ("profissional_id", profissional_id),
                ("tipo_consulta_id", tipo_consulta_id),
            ) if not valor
        ]
        if faltando:
            return _err(_(
                "Campos obrigatórios ausentes: %s."
            ) % ", ".join(faltando))

        inicio = _utc_ingenuo(data_hora)
        if not inicio:
            return _err(_(
                "Data e hora inválidas: %s. Use o horário de /free_slots "
                "(AAAA-MM-DDTHH:MM:SS, em UTC)."
            ) % data_hora)

        tipo_visita = tipo_visita or "consulta"
        if tipo_visita not in dict(TIPOS_AGENDAMENTO):
            return _err(_(
                "Tipo de agendamento inválido: %(tipo)s. Use um destes: "
                "%(lista)s."
            ) % {"tipo": tipo_visita,
                 "lista": ", ".join(dict(TIPOS_AGENDAMENTO))})
        if tipo_visita == "encaixe":
            is_encaixe = True

        if is_encaixe and not (encaixe_motivo or "").strip():
            return _err(_(
                "Informe o motivo do encaixe — ele fica registrado para "
                "o gestor analisar a agenda."
            ))

        vals = {
            "paciente_id": int(partner_id),
            "data_hora": inicio,
            "profissional_id": int(profissional_id),
            "tipo_consulta_id": int(tipo_consulta_id),
            "tipo_visita": tipo_visita,
        }
        # Opcionais — só manda se veio preenchido, senão deixa o
        # default/compute do modelo agir (duração do serviço, convênio
        # do paciente na data, empresa do profissional).
        if duracao_minutos:
            vals["duracao_minutos"] = int(duracao_minutos)
        if consultorio_id:
            vals["consultorio_id"] = int(consultorio_id)
        if convenio_id:
            vals["convenio_id"] = int(convenio_id)
        if is_encaixe:
            vals["is_encaixe"] = True
            vals["encaixe_motivo"] = encaixe_motivo.strip()

        try:
            with request.env.cr.savepoint():
                consulta = request.env["gz.clinica.consulta"].with_context(
                    gz_canal=CANAL_EXTENSAO).create(vals)
            return _ok({"consulta": _serialize_consulta(consulta)})
        except (UserError, ValidationError) as exc:
            # A mensagem do modelo já explica o motivo e sugere o
            # encaixe quando cabível — repassamos íntegra pra UI.
            return _err(str(exc))
        except AccessError:
            return _err(_("Sem permissão para criar consultas."), code="forbidden")

    @http.route(
        "/recepcao/api/reschedule_consulta", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def reschedule_consulta(self, consulta_id=None, nova_data_hora=None,
                            motivo=None, is_encaixe=None,
                            encaixe_motivo=None, motivo_tipo="paciente",
                            **_kw):
        """Reagenda pela regra única do modelo (`gz_remarcar`): estados
        permitidos, contador, motivo estruturado, histórico na consulta e
        no paciente — a mesma do assistente "Reagendar" e do app.

        Devolve a consulta AGENDADA. Consulta agendada é remarcada no
        próprio registro; falta e cancelada são fatos (D15): nasce uma
        consulta NOVA, ligada pela `remarcada_de_id`, e é ELA que volta.
        Antes a rota devolvia a original, e a extensão mostrava a
        cancelada no horário velho. A nova leva a origem "WhatsApp".

        `motivo` é o detalhe em texto; `motivo_tipo` (paciente, clinica,
        profissional, outro; padrão paciente) é o que o relatório agrupa.

        ENCAIXE
        -------
        A validação de agenda também roda no reagendamento — mover uma
        consulta para fora da disponibilidade do profissional é recusado
        do mesmo jeito que criar. Por isso `is_encaixe` também é aceito
        aqui: sem ele, remarcar uma urgência para o fim do expediente
        seria impossível pela extensão.

        O encaixe vai como parâmetro de `gz_remarcar` (`encaixe_motivo`),
        que o grava na MESMA escrita da data — a validação da agenda lê o
        encaixe nela — e, na falta ou cancelada, só na consulta NOVA: a
        original é fato e continua do tipo que era. Tudo num savepoint:
        recusada a remarcação, nada fica gravado pela metade.
        """
        if not all([consulta_id, nova_data_hora, motivo]):
            return _err(_(
                "Campos obrigatórios: consulta_id, nova_data_hora, motivo."
            ))

        nova_data = _utc_ingenuo(nova_data_hora)
        if not nova_data:
            return _err(_(
                "Data e hora inválidas: %s. Use AAAA-MM-DDTHH:MM:SS, em UTC."
            ) % nova_data_hora)

        motivo_tipo = motivo_tipo or "paciente"
        if motivo_tipo not in dict(MOTIVOS_REAGENDAMENTO):
            return _err(_(
                "Origem da remarcação inválida: %(tipo)s. Use um destes: "
                "%(lista)s."
            ) % {"tipo": motivo_tipo,
                 "lista": ", ".join(dict(MOTIVOS_REAGENDAMENTO))})

        if is_encaixe and not (encaixe_motivo or "").strip():
            return _err(_("Informe o motivo do encaixe."))

        try:
            consulta = request.env["gz.clinica.consulta"].browse(int(consulta_id))
            if not consulta.exists():
                return _err(_("Consulta não encontrada."), code="not_found")
            with request.env.cr.savepoint():
                agendada = consulta.with_context(
                    gz_canal=CANAL_EXTENSAO).gz_remarcar(
                        nova_data, motivo_tipo=motivo_tipo,
                        observacao=motivo,
                        encaixe_motivo=(encaixe_motivo.strip()
                                        if is_encaixe else None))
            return _ok({"consulta": _serialize_consulta(agendada)})
        except (UserError, ValidationError) as exc:
            return _err(str(exc))
        except AccessError:
            return _err(_("Sem permissão para reagendar."), code="forbidden")

    @http.route(
        "/recepcao/api/cancel_consulta", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def cancel_consulta(self, consulta_id=None, motivo=None,
                        observacao=None, quem=None, **_kw):
        """Cancela pela porta única do modelo:
        `gz_cancelar(motivo, observacao, canal='whatsapp', quem)`.

        ATENÇÃO ao contrato: `motivo` é um CÓDIGO, NÃO texto livre — um
        dos de MOTIVOS_CANCELAMENTO (`gz_clinica/models/gz_selecoes.py`,
        a mesma lista que /cancel_reasons devolve):
          - paciente_desmarcou, paciente_resolveu, profissional_ausente,
            clinica_desmarcou, erro_agendamento, outro.
        Os quatro códigos antigos da extensão (paciente_desmarcou,
        clinica_desmarcou, erro_agendamento, outro) continuam aceitos.
        Texto livre vai em `observacao`. `quem` (paciente, clinica,
        profissional) só vale no "outro"; nos demais motivos vem do
        próprio motivo, e no "outro" sem `quem` o canal WhatsApp diz
        "paciente".

        Essa distinção existe de propósito no gz_clinica: motivos
        categorizados permitem ao gestor analisar causas (ex: excesso
        de "clinica_desmarcou" indica problema de agenda). Texto livre
        não é agregável.
        """
        if not consulta_id:
            return _err(_("Campo obrigatório: consulta_id."))

        if motivo not in _motivos_cancelamento_aceitos():
            return _err(_(
                "Motivo inválido. Use um destes: %s."
            ) % ", ".join(dict(MOTIVOS_CANCELAMENTO)))

        try:
            consulta = request.env["gz.clinica.consulta"].browse(int(consulta_id))
            if not consulta.exists():
                return _err(_("Consulta não encontrada."), code="not_found")
            with request.env.cr.savepoint():
                consulta.gz_cancelar(
                    motivo, observacao=observacao or None,
                    canal=CANAL_EXTENSAO, quem=quem or None)
            consulta.invalidate_recordset()
            return _ok({"consulta": _serialize_consulta(consulta)})
        except (UserError, ValidationError) as exc:
            return _err(str(exc))
        except AccessError:
            return _err(_("Sem permissão para cancelar."), code="forbidden")

    @http.route(
        "/recepcao/api/checkin_consulta", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def checkin_consulta(self, consulta_id=None, observacao=None, **_kw):
        """Registra a chegada do paciente (check-in).

        Delega para action_fazer_checkin() do próprio gz.clinica.consulta,
        que muda o estado para 'sala_espera', carimba hora_checkin e
        posta no chatter do paciente. Não replicamos essa lógica aqui —
        se o fluxo mudar no gz_clinica (ex: passar a entrar direto na
        fila de triagem), a extensão acompanha sozinha.

        Só funciona em consultas no estado 'agendada' — o próprio método
        valida isso e levanta UserError, que devolvemos como erro
        amigável.
        """
        if not consulta_id:
            return _err(_("Campo obrigatório: consulta_id."))

        try:
            consulta = request.env["gz.clinica.consulta"].browse(int(consulta_id))
            if not consulta.exists():
                return _err(_("Consulta não encontrada."), code="not_found")
            with request.env.cr.savepoint():
                consulta.action_fazer_checkin(observacao=observacao or False)
            consulta.invalidate_recordset()
            return _ok({"consulta": _serialize_consulta(consulta)})
        except (UserError, ValidationError) as exc:
            return _err(str(exc))
        except AccessError:
            return _err(_("Sem permissão para fazer check-in."), code="forbidden")

    @http.route(
        "/recepcao/api/cancel_reasons", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def cancel_reasons(self, **_kw):
        """Devolve as opções válidas de motivo de cancelamento: a lista
        única MOTIVOS_CANCELAMENTO (`gz_selecoes`), a MESMA que
        /cancel_consulta confere — se o gz_clinica acrescentar ou tirar um
        motivo, a extensão acompanha sozinha, sem novo deploy, e o que a
        lista oferece é sempre aceito no cancelamento.
        """
        return _ok({
            "motivos": [
                {"value": value, "label": label}
                for value, label in MOTIVOS_CANCELAMENTO
            ],
        })

    @http.route(
        "/recepcao/api/create_activity", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def create_activity(self, partner_id=None, summary=None, note=None,
                        date_deadline=None, user_id=None, **_kw):
        """Cria mail.activity (tarefa) no paciente. Usa o padrão do
        Odoo — a atividade aparece no chatter do paciente e na caixa
        de "Atividades pendentes" do usuário responsável."""
        if not all([partner_id, summary]):
            return _err(_("Campos obrigatórios: partner_id, summary."))

        try:
            activity_type = request.env.ref(
                "mail.mail_activity_data_todo", raise_if_not_found=False,
            )
            with request.env.cr.savepoint():
                act = request.env["mail.activity"].create({
                    "res_model_id": request.env["ir.model"]._get("res.partner").id,
                    "res_id": int(partner_id),
                    "summary": summary,
                    "note": note or "",
                    # Prazo padrão: hoje NA FILIAL (`Date.today()` é o dia
                    # UTC, que depois das 21h já é amanhã).
                    "date_deadline": date_deadline or request.env.company._gz_hoje(),
                    "user_id": int(user_id) if user_id else request.env.user.id,
                    "activity_type_id": activity_type.id if activity_type else False,
                })
            return _ok({"activity": _serialize_activity(act)})
        except (UserError, ValidationError) as exc:
            return _err(str(exc))
        except AccessError:
            return _err(_("Sem permissão para criar tarefas."), code="forbidden")

    # ── Templates e envio ────────────────────────────────────────────

    @http.route(
        "/recepcao/api/list_templates", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def list_templates(self, partner_id=None, **_kw):
        """Lista templates ativos da filial do usuário, ordenados por
        relevância contextual quando partner_id é fornecido.

        Ranking simples (sem IA):
          - Se o paciente tem consulta hoje → 'confirmacao' e 'lembrete' sobem
          - Se tem consulta amanhã          → 'lembrete' sobe
          - Se não tem consulta futura      → 'saudacao', 'outro' sobem
        Isso já é 90% do que uma "IA de sugestão" faria em produção
        pequena. Se depois quiser LLM, pluggável.
        """
        Template = request.env["gz.recepcao.template"]
        templates = Template.search([
            ("active", "=", True),
            ("company_id", "=", request.env.company.id),
        ])

        boost = self._compute_boost(partner_id) if partner_id else {}

        # Devolve com "score" — a extensão ordena localmente por score
        # depois de aplicar filtros de busca do usuário.
        result = []
        for t in templates:
            result.append({
                "id": t.id,
                "name": t.name,
                "categoria": t.categoria,
                "body_preview": (t.body or "")[:80],
                "score": boost.get(t.categoria, 0) + (100 - t.sequence),
            })

        # Ordena por score desc já do lado do servidor — a extensão
        # pode reordenar de novo se quiser, mas o padrão fica bom.
        result.sort(key=lambda x: x["score"], reverse=True)
        return _ok({"templates": result})

    def _compute_boost(self, partner_id):
        """Retorna dict {categoria: boost_score} baseado no contexto —
        "hoje" e "amanhã" no dia da filial (`_boost_por_agenda`)."""
        return _boost_por_agenda(request.env, partner_id)

    @http.route(
        "/recepcao/api/send_template", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def send_template(self, partner_id=None, template_id=None,
                      custom_body=None, **_kw):
        """Envia template para o paciente via pipeline do gz_clinica_whatsapp.

        Fluxo:
          1. Verifica cooldown (evita clique duplo acidental)
          2. Renderiza corpo (ou usa custom_body se recepcionista editou)
          3. Cria gz.clinica.whatsapp.message state='queued' com
             scheduled_at=now — o cron _cron_dispatch pega no próximo
             ciclo (padrão a cada 10min, ou "Rodar agora" nas configs)
             e aplica opt-out, teto por hora, retry.

        Retorna message_id — a extensão pode fazer polling em
        get_message_status pra saber quando saiu de fato (mas o
        recomendado é ser fire-and-forget: mostra "Enviado à fila ✓" e
        pronto, o cron entrega em minutos).

        Alternativa considerada e descartada: enviar SÍNCRONO (chamar
        provider.send_text direto). Descartada porque quebra a rate
        limit centralizada e faz a UI travar 2s esperando resposta da
        Evolution API. O modo assíncrono é melhor UX e mais robusto.
        """
        if not all([partner_id, template_id]):
            return _err(_("Campos obrigatórios: partner_id, template_id."))

        Template = request.env["gz.recepcao.template"]
        Partner = request.env["res.partner"]
        Message = request.env["gz.clinica.whatsapp.message"]

        template = Template.browse(int(template_id))
        partner = Partner.browse(int(partner_id))
        if not (template.exists() and partner.exists()):
            return _err(_("Template ou paciente não encontrado."))

        # Cooldown: evita clique duplo acidental
        if template.cooldown_minutes:
            since = fields.Datetime.now() - timedelta(
                minutes=template.cooldown_minutes,
            )
            recent = Message.search_count([
                ("partner_id", "=", partner.id),
                ("body", "=like", (template.body or "")[:50] + "%"),
                ("create_date", ">=", since),
                ("state", "in", ("queued", "sent")),
            ])
            if recent:
                return _err(_(
                    "Este template já foi enviado a este paciente nos "
                    "últimos %s minutos. Aguarde ou escolha outro."
                ) % template.cooldown_minutes)

        # Renderiza (ou usa o texto editado pela recepcionista)
        body = custom_body.strip() if custom_body else template.render_for_partner(partner)
        if not body:
            return _err(_("Corpo da mensagem ficou vazio."))

        # Resolve telefone — mesma normalização usada em todo o sistema
        raw_phone = partner.phone
        if not raw_phone:
            return _err(_("Paciente não tem telefone cadastrado."))
        phone = request.env["wl.lead"].normalize_phone(raw_phone)
        if not phone:
            return _err(_("Telefone do paciente é inválido."))

        # A mensagem precisa de uma "consulta" — o gz_clinica_whatsapp
        # foi desenhado assumindo que toda mensagem é sobre uma consulta.
        # Para templates manuais fora de consulta, usamos a próxima
        # consulta futura como âncora; se não houver, usamos a última
        # consulta finalizada. Se não houver nenhuma, o envio é rejeitado
        # (esse paciente nunca consultou aqui — envio manual pela ext.
        # nem faz sentido nesse caso).
        Consulta = request.env["gz.clinica.consulta"]
        consulta_ancora = Consulta.search([
            ("paciente_id", "=", partner.id),
            ("estado", "in", ("agendada", "sala_espera", "aguardando_triagem",
                              "em_triagem", "aguardando_medico")),
            ("data_hora", ">=", fields.Datetime.now()),
        ], limit=1, order="data_hora asc")
        if not consulta_ancora:
            consulta_ancora = Consulta.search([
                ("paciente_id", "=", partner.id),
            ], limit=1, order="data_hora desc")

        if not consulta_ancora:
            return _err(_(
                "Paciente sem consultas na base — não é possível ancorar "
                "o envio. Crie uma consulta primeiro."
            ))

        # Cria a mensagem no outbox — precisa de uma regra? Não, o
        # message model aceita rule_id opcional em envios manuais.
        # MAS o gz_clinica_whatsapp atual tem rule_id como required.
        # Solução: usar/criar uma regra "sentinela" para envios manuais.
        rule = self._get_or_create_manual_rule()

        try:
            with request.env.cr.savepoint():
                msg = Message.create({
                    "rule_id": rule.id,
                    "consulta_id": consulta_ancora.id,
                    "partner_id": partner.id,
                    "phone": phone,
                    "body": body,
                    "scheduled_at": fields.Datetime.now(),
                    "state": "queued",
                    # FW1: a recepcionista clicou em Enviar — envio manual (sai também no modo
                    # restrito do WhatsApp; o automático da fila, não).
                    "manual": True,
                })
        except Exception as exc:
            _logger.exception("recepcao/send_template: falha ao criar msg")
            return _err(_("Falha ao enfileirar: %s") % str(exc)[:200])

        return _ok({
            "message_id": msg.id,
            "status": "queued",
            "message": _(
                "Mensagem enfileirada. Ela sai automaticamente em até 10 minutos "
                "(ou clique em 'Rodar agora' em Configurações → Frequência dos Crons "
                "para enviar imediatamente)."
            ),
        })

    def _get_or_create_manual_rule(self):
        """Devolve (criando se preciso) uma regra sentinela usada por
        envios manuais da extensão. É apenas um "envelope" para não
        violar a required rule_id do modelo — ela nunca dispara sozinha
        (trigger_estado inválido de propósito).

        Idempotente: chama várias vezes, cria só uma vez.
        """
        Rule = request.env["gz.clinica.whatsapp.rule"].sudo()
        rule = Rule.search([
            ("name", "=", "[Manual — Recepção Extensão]"),
            ("company_id", "=", request.env.company.id),
        ], limit=1)
        if rule:
            return rule
        return Rule.create({
            "name": "[Manual — Recepção Extensão]",
            "active": False,  # nunca dispara automaticamente
            "trigger_mode": "evento",
            "trigger_estado": "agendada",  # placeholder — active=False mata
            "body": "(envio manual da extensão)",
            "requires_opt_in": True,
            "recipient_type": "paciente",
            "company_id": request.env.company.id,
        })

    @http.route(
        "/recepcao/api/message_status", type="jsonrpc", auth="user",
        methods=["POST"], csrf=False,
    )
    @_so_equipe_interna
    def message_status(self, message_id=None, **_kw):
        """Consulta o estado de uma mensagem enfileirada.
        Usado para atualizar o badge "Enviando…" → "Enviado" na UI."""
        if not message_id:
            return _err(_("message_id não informado."))

        msg = request.env["gz.clinica.whatsapp.message"].browse(int(message_id))
        if not msg.exists():
            return _err(_("Mensagem não encontrada."), code="not_found")

        return _ok({
            "message_id": msg.id,
            "state": msg.state,
            "sent_at": _iso_utc(msg.sent_at),
            "skip_reason": msg.skip_reason or "",
            "error": (msg.error or "")[:200],
        })

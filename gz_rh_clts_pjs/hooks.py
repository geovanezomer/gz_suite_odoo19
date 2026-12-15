# -*- coding: utf-8 -*-
"""Libera os modelos de RH ao MCP, quando o gz_mcp estiver instalado.

A contabilidade calcula a folha e o assistente lança o resultado em
`gz.rh.folha` pelo MCP. Sem regra em `ai.tool.access` o gateway
recusa a escrita em silêncio — o allow-list ignora modelo ausente sem
avisar (lição registrada na memória do projeto). Por isso a semente é
aqui, no hook, e não num XML que o gz_mcp poderia não ter carregado.

Mesmo padrão do gz_mcp_clinica: idempotente, o que existe manda.
Guard em vez de dependência — este módulo não precisa do gz_mcp.
"""
import logging

_logger = logging.getLogger(__name__)

# (modelo, ler, criar, editar, excluir)
#
# Folha e ocorrência recebem escrita: são os dados que a contabilidade
# envia todo mês. Repasse recebe só edição: o assistente confere e
# marca, mas o valor apurado é do RH. Ponto e saúde ocupacional só
# leitura — a origem é o Secullum e o RH, não o assistente.
# Nada recebe exclusão.
_ACESSOS = [
    ("gz.rh.folha",          True, True,  True,  False),
    ("gz.rh.folha.acrescimo", True, True,  True,  False),
    ("gz.rh.folha.desconto",  True, True,  True,  False),
    ("gz.rh.conta.config",    True, True,  True,  False),
    ("gz.repasse.acrescimo",  True, True,  True,  False),
    ("gz.repasse.desconto",   True, True,  True,  False),
    ("gz.rh.ocorrencia",     True, True,  True,  False),
    ("gz.repasse",           True, False, True,  False),
    ("gz.ponto.fechamento",  True, False, False, False),
    ("gz.ponto.dia",         True, False, False, False),
    ("gz.rh.aso",            True, False, False, False),
    ("gz.rh.ferias",         True, False, False, False),
    ("gz.rh.vacina",         True, False, False, False),
    # Valores por unidade (04/12/2026): a carga inicial e os reajustes
    # podem vir pelo assistente, com prévia. Sem exclusão.
    ("gz.pj.valor",          True, True,  True,  False),
]


def post_init_hook(env):
    gz_semear_acessos_mcp(env)
    # Carga inicial de contas por finalidade.
    if "gz.rh.conta.config" in env:
        env["gz.rh.conta.config"]._gz_semear_contas()

    gz_semear_reguas_rh(env)


def gz_semear_acessos_mcp(env, nomes=None):
    """Cria a regra do MCP de cada modelo do RH que ainda não tem uma.

    `nomes` restringe a alguns modelos — a migração de uma versão nova
    semeia só o modelo que a versão trouxe. O que já existe manda: a regra
    editada pelo administrador nunca é sobrescrita.
    """
    if "ai.tool.access" not in env:
        _logger.info("GZ RH: gz_mcp ausente, allow-list não semeado.")
        return []
    Acesso = env["ai.tool.access"].sudo()
    Modelo = env["ir.model"].sudo()
    criados, mantidos = [], []
    for nome, ler, criar, editar, excluir in _ACESSOS:
        if nomes is not None and nome not in nomes:
            continue
        modelo = Modelo.search([("model", "=", nome)], limit=1)
        if not modelo:
            _logger.warning("GZ RH: modelo %s não encontrado no ir_model.", nome)
            continue
        if Acesso.with_context(active_test=False).search(
                [("model_id", "=", modelo.id)], limit=1):
            mantidos.append(nome)
            continue
        Acesso.create({
            "model_id": modelo.id,
            "allow_read": ler, "allow_create": criar,
            "allow_update": editar, "allow_delete": excluir,
        })
        criados.append(nome)
    _logger.info("GZ RH: allow-list MCP — %s criado(s), %s mantido(s).",
                 len(criados), len(mantidos))
    return criados


# Réguas prontas do RH. O motor (gz_automation) cuida de criar uma
# por empresa, desligada e sem duplicar; aqui fica só o conteúdo —
# que é o que o RH sabe e o motor não.
_REGUAS_RH = [
    # ---- Cobrança da nota fiscal do PJ: três degraus ----
    {
        "fonte": "rh.repasse_sem_nota",
        "name": "Cobrança de nota PJ (1 - aviso)",
        "offset_horas": 0,
        "janela_horas": 24,
        "canal": "whatsapp",
        "hora_inicio": 9.0, "hora_fim": 18.0, "dias_uteis": True,
        "corpo": "Olá {nome}! O seu repasse de {competencia} fechou "
                 "em R$ {valor}. Por favor, emita a NFS-e contra "
                 "{tomador} (CNPJ {cnpj}) para liberarmos o "
                 "pagamento. Obrigado!",
    },
    {
        "fonte": "rh.repasse_sem_nota",
        "name": "Cobrança de nota PJ (2 - lembrete)",
        "offset_horas": 120,
        "janela_horas": 24,
        "canal": "whatsapp",
        "hora_inicio": 9.0, "hora_fim": 18.0, "dias_uteis": True,
        "corpo": "Olá {nome}! Lembrete: ainda não recebemos a NFS-e "
                 "do repasse de {competencia} (R$ {valor}). O "
                 "pagamento fica retido até a nota chegar.",
    },
    {
        "fonte": "rh.repasse_sem_nota",
        "name": "Cobrança de nota PJ (3 - ligar)",
        "offset_horas": 240,
        "janela_horas": 48,
        "canal": "atividade",
        "hora_inicio": 8.0, "hora_fim": 18.0, "dias_uteis": True,
        "corpo": "Duas cobranças automáticas sem resposta: a nota de "
                 "{competencia} do repasse de R$ {valor} não chegou. "
                 "Ligar para o prestador.",
    },
    # ---- Espelho de ponto aguardando assinatura: dois degraus ----
    # Sem espelho assinado não há prova do ponto, e o mês não fecha
    # direito. Cobrar dois dias depois do fechamento dá tempo de a
    # pessoa ver o e-mail do gz_sign primeiro.
    {
        "fonte": "rh.espelho_sem_assinatura",
        "name": "Espelho de ponto (1 - lembrete de assinatura)",
        "offset_horas": 48,
        "janela_horas": 24,
        "canal": "whatsapp",
        "hora_inicio": 9.0, "hora_fim": 18.0, "dias_uteis": True,
        "corpo": "Olá {nome}! O seu espelho de ponto de "
                 "{competencia} está aguardando assinatura. Confira "
                 "e assine pelo link que enviamos por e-mail.",
    },
    {
        "fonte": "rh.espelho_sem_assinatura",
        "name": "Espelho de ponto (2 - falar com a pessoa)",
        "offset_horas": 168,
        "janela_horas": 48,
        "canal": "atividade",
        "hora_inicio": 8.0, "hora_fim": 18.0, "dias_uteis": True,
        "corpo": "Espelho de ponto de {competencia} sem assinatura há "
                 "uma semana. Procurar a pessoa: sem a assinatura não "
                 "há prova do ponto apurado.",
    },
]


def gz_semear_reguas_rh(env):
    """Entrega as réguas do RH ao semeador do motor.

    O RH não sabe (nem precisa saber) criar régua por empresa, evitar
    duplicata ou decidir que nasce desligada — isso é do motor. Aqui
    só se diz QUAIS réguas o RH oferece prontas.
    """
    if "gz.regua" not in env:
        _logger.info("GZ RH: gz_automation ausente — réguas não "
                     "semeadas.")
        return
    env["gz.regua"].sudo().gz_semear(
        _REGUAS_RH, origem="gz_rh_clts_pjs")

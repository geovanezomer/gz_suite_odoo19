# -*- coding: utf-8 -*-
"""Máquina de estados da consulta.

Por que existe
--------------
São nove estados e dez ações que os mudam. Seis validavam a origem, cada
uma do seu jeito; quatro não validavam nada.

O efeito prático das que não validavam:

* ``action_marcar_falta`` — duas linhas, sem verificação. Dava para
  marcar falta de paciente que já tinha sido atendido, e o prontuário
  ficava com um atendimento realizado marcado como ausência.
* ``action_reabrir`` — idem, e pior: devolvia para "agendada" uma consulta
  **finalizada**, que o próprio ``action_confirmar_cancelamento`` declara
  imutável por CFM 1.821/2007.
* ``action_concluir_triagem`` — aceitava qualquer origem, então uma
  consulta ainda na sala de espera podia pular para "aguardando médico"
  sem passar pela triagem.

Declarar em vez de espalhar
---------------------------
O mapa abaixo é a única fonte de verdade sobre o que pode ir para onde. As
ações passam a chamar ``_gz_mudar_estado``, que valida contra ele.

A vantagem não é evitar repetição — é que a regra fica **legível num
lugar só**. Com a validação espalhada por dez métodos, ninguém consegue
responder "de onde dá para chegar em cancelada?" sem ler o arquivo
inteiro.

Mesma técnica do mapa ``REPARENTAR`` no gz_financeiro_br, e pelo mesmo
motivo.

O que é irreversível
--------------------
``finalizada`` não sai para lugar nenhum. Registro de atendimento
concluído é imutável — correção se faz por novo registro, não por
alteração do anterior. É exigência do CFM 1.821/2007, e o código já
afirmava isso numa ação e desmentia em outra.

Falta só depois do horário (upgrade clínico, 12/10/2026)
-------------------------------------------------------
Além da origem, ``falta`` exige que o horário marcado já tenha chegado.
Antes dele o paciente ainda pode chegar — e quem avisou que não vem
cancelou (``gz_cancelar``), não faltou. ``pode_marcar_falta`` responde a
mesma pergunta sem exceção, para o botão.
"""
from odoo import fields
from odoo.exceptions import UserError
from odoo.tools.translate import LazyTranslate

# Constantes de módulo com tradução PREGUIÇOSA: `_()` aqui, na importação,
# não tem ambiente nem idioma (o Odoo registra um aviso com a pilha a cada
# carga). Quem mostra a mensagem traduz com `consulta.env._(...)`.
_lt = LazyTranslate(__name__)

# Destino -> origens permitidas.
#
# Lido assim: para chegar em X, é preciso estar em uma destas.
TRANSICOES = {
    "sala_espera": ("agendada",),
    "aguardando_triagem": ("sala_espera", "aguardando_triagem"),
    "em_triagem": ("aguardando_triagem",),
    "aguardando_medico": ("em_triagem", "sala_espera", "aguardando_triagem"),
    "em_atendimento": ("aguardando_medico", "sala_espera"),
    "finalizada": ("em_atendimento",),
    # Cancelar e marcar falta valem de qualquer ponto ANTES do atendimento
    # começar. Depois de iniciado, o que houve foi atendimento — encerrar
    # como falta apagaria o que foi feito.
    "cancelada": ("agendada", "sala_espera", "aguardando_triagem",
                  "em_triagem", "aguardando_medico"),
    "falta": ("agendada", "sala_espera", "aguardando_triagem"),
    # Reabrir só o que nunca foi atendido. "finalizada" fica de fora de
    # propósito — ver docstring do módulo.
    "agendada": ("cancelada", "falta"),
}

# Mensagem específica por destino: "transição inválida" não ajuda quem
# está com o paciente na frente. A frase precisa dizer o que fazer.
EXPLICACAO = {
    "sala_espera": _lt(
        "O check-in só vale para consulta agendada."),
    "aguardando_triagem": _lt(
        "O paciente precisa ter feito check-in para ser chamado à triagem."),
    "em_triagem": _lt(
        "A triagem só começa depois de o paciente ser chamado."),
    "aguardando_medico": _lt(
        "A triagem precisa estar em andamento para ser concluída."),
    "em_atendimento": _lt(
        "O paciente precisa estar aguardando atendimento para ser chamado."),
    "finalizada": _lt(
        "Só é possível finalizar um atendimento em andamento."),
    "cancelada": _lt(
        "Consulta com atendimento iniciado não pode ser cancelada — "
        "registre o desfecho pelo encerramento do atendimento."),
    "falta": _lt(
        "Falta só se marca em paciente que não chegou a ser atendido."),
    "agendada": _lt(
        "Só é possível reabrir consulta cancelada ou marcada como falta."),
}

# Mensagem para um PAR (destino, origem), quando a do destino engana.
#
# "Consulta com atendimento iniciado não pode ser cancelada" é verdade
# para quem está no consultório, e mentira para quem faltou: o paciente
# nem chegou. Quem tenta trocar uma falta por cancelamento (o paciente
# avisou depois, ou o profissional não veio) precisa saber o caminho.
EXPLICACAO_ORIGEM = {
    ("cancelada", "falta"): _lt(
        "A consulta já está marcada como falta. Para trocar por "
        "cancelamento (o paciente avisou, ou o profissional não veio), "
        "use Reabrir e depois Cancelar com o motivo."),
}

# Estado sem saída. Separado do mapa porque a razão é jurídica, não de
# fluxo, e a mensagem precisa dizer isso.
IMUTAVEIS = ("finalizada",)

# Retrocesso: desfazer um passo dado por engano.
#
# Mapa PRÓPRIO, e não uma entrada no TRANSICOES, porque descreve outra
# coisa. O fluxo normal diz "de onde se chega aqui"; o retrocesso diz "o
# que desfaz o último passo". Misturar os dois faria o TRANSICOES aceitar
# caminhos que não são fluxo — por exemplo, "aguardando_medico" passaria a
# aceitar origem "em_atendimento", o que como avanço não faz sentido.
#
# "finalizada" fica de fora: é imutável, e o próprio IMUTAVEIS já barra.
RETROCESSO = {
    "em_atendimento": "aguardando_medico",
    "aguardando_medico": "em_triagem",
    "em_triagem": "aguardando_triagem",
    "aguardando_triagem": "sala_espera",
    "sala_espera": "agendada",
}


def rotulo(consulta, estado):
    """Nome do estado como aparece na tela."""
    return dict(
        consulta._fields["estado"].selection
    ).get(estado, estado)


def anterior(consulta):
    """Estado que desfaz o passo atual, ou vazio se não há retrocesso."""
    if consulta.estado in IMUTAVEIS:
        raise UserError(consulta.env._(
            "A consulta %(nome)s já foi finalizada e não pode voltar de "
            "etapa.\n\n"
            "Registro de atendimento concluído é imutável (CFM 1.821/2007). "
            "Se houve engano, o caminho é registrar nova consulta."
        ) % {"nome": consulta.name or consulta.id})
    destino = RETROCESSO.get(consulta.estado)
    if not destino:
        raise UserError(consulta.env._(
            "Não há etapa anterior a \"%(estado)s\".\n\n"
            "Consulta cancelada ou com falta se recupera pelo botão "
            "Reabrir, não pelo retrocesso."
        ) % {"estado": rotulo(consulta, consulta.estado)})
    return destino


def validar(consulta, destino):
    """A consulta pode ir para ``destino``?

    Levanta ``UserError`` com explicação quando não pode. Silenciosa
    quando pode.
    """
    origem = consulta.estado

    if origem in IMUTAVEIS:
        raise UserError(consulta.env._(
            "A consulta %(nome)s já foi finalizada e não pode mais mudar "
            "de situação.\n\n"
            "Registro de atendimento concluído é imutável (CFM 1.821/2007 "
            "e LGPD) — correção se faz por novo registro, não alterando o "
            "anterior."
        ) % {"nome": consulta.name or consulta.id})

    permitidas = TRANSICOES.get(destino)
    if permitidas is None:
        raise UserError(consulta.env._(
            "Estado de destino desconhecido: %s.") % destino)

    if origem == destino:
        # Repetir a ação não é erro — é duplo clique, ou dois usuários na
        # mesma tela. Recusar com mensagem de erro assustaria sem motivo.
        return False

    if origem not in permitidas:
        raise UserError(consulta.env._(
            "%(explicacao)s\n\n"
            "A consulta %(nome)s está em \"%(origem)s\" e a operação exige "
            "que esteja em: %(permitidas)s."
        ) % {
            "explicacao": consulta.env._(
                EXPLICACAO_ORIGEM.get((destino, origem))
                or EXPLICACAO.get(destino)
                or _lt("Esta operação não é possível a partir da situação "
                       "atual.")),
            "nome": consulta.name or consulta.id,
            "origem": rotulo(consulta, origem),
            "permitidas": ", ".join(
                '"%s"' % rotulo(consulta, e) for e in permitidas),
        })

    # Falta só DEPOIS do horário. Antes dele o paciente ainda pode chegar —
    # e quem avisou que não vem cancelou, não faltou. A regra mora aqui, e
    # não no botão: a tela esconde, o modelo recusa (API, MCP, extensão).
    if destino == "falta" and _antes_do_horario(consulta):
        raise UserError(consulta.env._(
            "Falta só se marca depois do horário da consulta "
            "(%(hora)s).\n\n"
            "Se o paciente avisou que não vem, cancele com o motivo: a "
            "falta pesa no limite do plano e no indicador de faltas."
        ) % {"hora": consulta._gz_local(consulta.data_hora).strftime(
            "%d/%m/%Y %H:%M")})
    return True


def _antes_do_horario(consulta):
    """O horário marcado ainda não chegou?"""
    return bool(consulta.data_hora) and \
        consulta.data_hora > fields.Datetime.now()


def pode_marcar_falta(consulta):
    """A falta é possível agora? (mesma regra do `validar`, sem exceção).

    Alimenta o botão "Marcar falta": aparece só onde o clique funciona.
    """
    return (consulta.estado in TRANSICOES["falta"]
            and not _antes_do_horario(consulta))

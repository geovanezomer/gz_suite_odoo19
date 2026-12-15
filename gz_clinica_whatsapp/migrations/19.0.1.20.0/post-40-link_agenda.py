# -*- coding: utf-8 -*-
"""Réguas semeadas de confirmação e lembrete passam a levar `{link_agenda}`.

Auditoria A-05 (13/10/2026). Decisão 4 do dono: o paciente recebe "link
Google + .ics com UID fixo na confirmação do WhatsApp". O placeholder
existia, mas nenhuma mensagem semeada o usava. A instalação nova já semeia
o texto com a linha `{link_agenda}` (`data/rule_demo_data.xml`); os
registros são `noupdate`, por isso o `-u` não muda o texto de quem já os
tinha — esta migração muda.

Só toca as duas réguas semeadas (`rule_confirmacao_agendamento` e
`rule_lembrete_d1`) e só quando o corpo ainda é EXATAMENTE o de fábrica da
v83 (`ANTIGO`): mensagem editada pela clínica fica como está. O texto novo é
o mesmo da instalação nova (a linha `{link_agenda}` logo depois do
endereço). Idempotente: depois de trocado, o corpo já não casa com o antigo.

A confirmação H-2 (com botões) fica de fora de propósito: duas horas antes
da consulta não há o que salvar na agenda, e o corpo da mensagem com botões
é limitado.
"""
import logging

_logger = logging.getLogger(__name__)

#: Linha do endereço depois da qual entra `{link_agenda}`, por régua.
ANCORA = {
    "rule_confirmacao_agendamento": "\U0001f4cd Endereço: {endereco}\n",
    "rule_lembrete_d1": "\U0001f4cd {endereco}\n",
}

#: Corpo de fábrica da v83 (`git show baseline:.../rule_demo_data.xml`),
#: caractere por caractere — inclusive o "zero width joiner" do emoji.
ANTIGO = {
    "rule_confirmacao_agendamento": (
        "Olá {primeiro_nome}! \U0001f60a\n\n"
        "Sua consulta foi agendada com sucesso:\n\n"
        "\U0001f4c5 Data: {data}\n"
        "\U0001f550 Horário: {hora}\n"
        "\U0001f468‍⚕️ Profissional: {profissional}\n"
        "\U0001f4cd Endereço: {endereco}\n\n"
        "Chegue com 15 minutos de antecedência para o check-in.\n\n"
        "Caso precise remarcar, entre em contato conosco.\n\n"
        "{clinica}"),
    "rule_lembrete_d1": (
        "Olá {primeiro_nome}! \U0001f44b\n\n"
        "Lembrete: você tem consulta *amanhã*:\n\n"
        "\U0001f4c5 {data} às {hora}\n"
        "\U0001f468‍⚕️ {profissional}\n"
        "\U0001f4cd {endereco}\n\n"
        "Chegue com 15 min de antecedência.\n"
        "Caso não possa comparecer, avise-nos para liberar o horário para "
        "outro paciente.\n\n"
        "{clinica}"),
}


def novo_texto(xmlid):
    """O corpo de fábrica com a linha `{link_agenda}` depois do endereço."""
    ancora = ANCORA[xmlid]
    return ANTIGO[xmlid].replace(ancora, ancora + "{link_agenda}\n", 1)


def migrate(cr, version):
    trocadas = 0
    for xmlid, antigo in ANTIGO.items():
        cr.execute("""
            UPDATE gz_clinica_whatsapp_rule r
               SET body = %s
              FROM ir_model_data d
             WHERE d.module = 'gz_clinica_whatsapp'
               AND d.model = 'gz.clinica.whatsapp.rule'
               AND d.name = %s
               AND d.res_id = r.id
               AND r.body = %s
        """, (novo_texto(xmlid), xmlid, antigo))
        trocadas += cr.rowcount
    _logger.info(
        "gz_clinica_whatsapp 19.0.1.20.0: %s régua(s) semeada(s) com o texto "
        "de fábrica ganharam {link_agenda} (Google + .ics)", trocadas)

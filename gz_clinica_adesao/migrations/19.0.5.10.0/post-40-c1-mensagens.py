# -*- coding: utf-8 -*-
"""19.0.5.10.0 — textos padrão das mensagens ao associado (onda c1, 17/10/2026; auditoria funcional
da entrega 1710b).

* B6 (FC3) — "responde por aqui" → "avisa por aqui" na mensagem "Enviado para aprovação". O padrão
  dizia "A equipe da {unidade} confere {prazo} e responde por aqui", e o rodapé da mesma mensagem
  diz "Não responda: este é um canal apenas de comunicação do processo". O padrão novo diz "e avisa
  por aqui" (`mensagens.MOMENTOS["em_aprovacao"]["texto"]`).
* M1 (integração INTC1) — "foi encerrado pela equipe" → "foi encerrado" na mensagem do momento
  "cancelado": desde esta versão o pedido sem assinatura também se encerra SOZINHO
  (`_cron_encerrar_sem_assinatura`), e "pela equipe" seria falso; o motivo continua explicando
  (o prazo, ou o motivo da equipe) (`mensagens.MOMENTOS["cancelado"]["texto"]`).

Troca SÓ onde o texto gravado ainda é o padrão antigo (igual, ignorando espaços nas pontas) — o
que fica gravado quando a unidade usou "Começar do texto padrão" e não mudou nada. O texto que a
unidade editou fica como está, e o vazio também (vazio já é "o padrão", que agora é o novo).
Idempotente: depois da troca, ninguém tem mais o texto antigo.
"""
import logging

from odoo import SUPERUSER_ID, api

from odoo.addons.gz_clinica_adesao.models.mensagens import MOMENTOS

_logger = logging.getLogger("odoo.addons.gz_clinica_adesao.migracao")

#: o padrão até a 1710b, como o "Começar do texto padrão" o gravava (B6)
TEXTO_ANTIGO = ("{nome}, o seu {tipo_pedido} nº *{pedido}* foi enviado para aprovação.\n"
                "A equipe da {unidade} confere {prazo} e responde por aqui. Até a aprovação, o "
                "convênio ainda não vale para agendar.\n"
                "{faltam_frase}\n"
                "Acompanhe pelo link:\n"
                "{link_pedido}")
#: o padrão do momento "cancelado" até a 1710b (M1, INTC1)
TEXTO_CANCELADO_ANTIGO = ("{nome}, o seu {tipo_pedido} nº *{pedido}* foi encerrado pela equipe.\n"
                          "Motivo: {motivo}\n"
                          "Se quiser retomar, fale com a recepção da {unidade}.")
#: momento → (texto antigo, achado)
TEXTOS_ANTIGOS = {
    "em_aprovacao": (TEXTO_ANTIGO, "B6: \"responde por aqui\" → \"avisa por aqui\""),
    "cancelado": (TEXTO_CANCELADO_ANTIGO, "M1: \"encerrado pela equipe\" → \"encerrado\""),
}


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    Mensagem = env["gz.clinica.adesao.mensagem"].with_context(active_test=False)
    for momento, (antigo, achado) in TEXTOS_ANTIGOS.items():
        novo = MOMENTOS[momento]["texto"]
        mensagens = Mensagem.search([("momento", "=", momento), ("texto_whatsapp", "!=", False)])
        antigas = mensagens.filtered(lambda m, a=antigo: (m.texto_whatsapp or "").strip() == a.strip())
        if antigas:
            antigas.write({"texto_whatsapp": novo})
        _logger.info(
            "GZ Autoatendimento 19.0.5.10.0 (onda c1, %s): %s unidade(s) com o texto padrão antigo "
            "passaram ao novo; %s com texto próprio ficaram como estavam.", achado, len(antigas),
            len(mensagens - antigas))

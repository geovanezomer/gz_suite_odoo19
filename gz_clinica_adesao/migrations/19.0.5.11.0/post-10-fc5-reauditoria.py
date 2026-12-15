# -*- coding: utf-8 -*-
"""19.0.5.11.0 — entrega 1710c (FC5; reauditoria funcional e auditoria de segurança da c1).

* N9 — o "aviso não entregue" (`aviso_falhou`) de pedido ABERTO cuja mensagem SEGUINTE ao
  associado já foi entregue: desde a c1 a entrega posterior apaga o aviso e fecha as tarefas
  "Ligar" (B1, `mensagens._gz_registrar_no_pedido`), mas só dali para frente — os de antes
  continuavam na lista, no filtro e no resumo. Aqui, a mesma regra (o envio ao associado
  ENTREGUE com id maior que o da última falha) para os que já estão na base, pelo mesmo caminho
  (`_gz_aviso_falhou_limpar`: faixa, tarefas "Ligar" e a linha no chatter). Nenhuma mensagem.
* C1-1 — a inclusão com troca de celular ainda não confirmada pela equipe não tem termo antes da
  confirmação ("Troca de celular confirmada"). Os pedidos já abertos nessa situação: o termo AINDA
  NÃO ASSINADO é cancelado (o link para de valer) e o pedido volta à conferência para a equipe
  confirmar a troca — sem mensagem a ninguém, com a nota no histórico. O que já foi assinado não
  muda (o Aprovar pede a confirmação da troca antes, como para todo pedido nessa situação).

Idempotente: depois de rodar, nenhum pedido aberto tem o aviso com uma entrega posterior, e
nenhuma troca a confirmar tem termo a assinar.
"""
import logging

from odoo import SUPERUSER_ID, api, fields

_logger = logging.getLogger("odoo.addons.gz_clinica_adesao.migracao")


def _avisos_ja_resolvidos(env):
    pedidos = env["gz.clinica.adesao"].search(
        [("aviso_falhou", "=", True), ("estado", "not in", ("concluida", "cancelada"))])
    limpos = 0
    for pedido in pedidos:
        ao_associado = pedido.envio_ids.filtered(lambda e: e.destinatario == "solicitante")
        falhas = ao_associado.filtered(lambda e: e.estado == "falhou")
        if not falhas:
            continue          # aviso de antes da fila (sem envio falhado): fica para a equipe
        entregue = ao_associado.filtered(
            lambda e, ultima=max(falhas.ids): e.estado == "enviado" and e.id > ultima)
        if not entregue:
            continue
        rotulo = entregue.sorted("id")[:1]._gz_rotulo()
        if pedido._gz_aviso_falhou_limpar(env._(
                "a mensagem \"%s\" chegou ao associado depois da que não chegou (atualização "
                "19.0.5.11.0)", rotulo)):
            limpos += 1
    _logger.info("GZ Autoatendimento 19.0.5.11.0 (N9): aviso não entregue resolvido em %s "
                 "pedido(s) aberto(s) cuja mensagem seguinte já tinha chegado.", limpos)


def _trocas_sem_termo(env):
    agora = fields.Datetime.now()
    pedidos = env["gz.clinica.adesao"].search([
        ("tipo", "=", "inclusao"), ("troca_celular", "=", True),
        ("troca_confirmada_em", "=", False),
        ("estado", "in", ("aguardando_assinatura", "pendente"))])
    voltaram = []
    for pedido in pedidos.filtered(lambda p: p._gz_troca_a_confirmar()):
        a_assinar = pedido._gz_termos().filtered(lambda c: c.estado != "assinado")
        if not a_assinar:
            continue          # sem termo a assinar (ou tudo assinado): nada muda aqui
        for contrato in a_assinar:
            try:
                with env.cr.savepoint():
                    contrato.envio_pendente = False
                    contrato.action_cancelar()
            except Exception:  # noqa: BLE001 — isolado pelo savepoint; o log diz qual
                _logger.exception("GZ Autoatendimento 19.0.5.11.0 (C1-1): o termo %s de %s não "
                                  "foi cancelado", contrato.name, pedido.name)
        pedido.write({"estado": "pendente", "enviada_em": agora,
                      "prazo_em": pedido._gz_prazo(agora), "atrasada": False,
                      "escalada_em": False})
        pedido.message_post(
            body=env._(
                "Atualização 19.0.5.11.0: o pedido foi feito com um celular que não é o do "
                "cadastro do titular, e o termo ainda não tinha sido assinado — o termo (%s) foi "
                "cancelado. Confirme a troca de número com o titular e use \"Troca de celular "
                "confirmada\": o termo novo vai para ele assinar. Ninguém foi avisado pelo "
                "WhatsApp.", ", ".join(a_assinar.mapped("display_name"))),
            message_type="notification", subtype_xmlid="mail.mt_note",
            author_id=env.ref("base.partner_root").id)
        voltaram.append(pedido.name)
    _logger.info("GZ Autoatendimento 19.0.5.11.0 (C1-1): %s pedido(s) de inclusão com troca de "
                 "celular voltaram a esperar a confirmação da troca (termo não assinado "
                 "cancelado, sem mensagem): %s", len(voltaram), ", ".join(voltaram) or "nenhum")


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    _avisos_ja_resolvidos(env)
    _trocas_sem_termo(env)

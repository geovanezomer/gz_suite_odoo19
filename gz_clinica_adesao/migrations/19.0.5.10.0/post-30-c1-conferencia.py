# -*- coding: utf-8 -*-
"""19.0.5.10.0 — conferência (onda c1, FC2; auditoria funcional de 17/10/2026).

* B1 — o "aviso não entregue" (`aviso_falhou`) de pedido JÁ terminado (aprovado ou encerrado)
  ficava para sempre na lista, no filtro "Aviso não entregue" e no resumo diário. Desde esta
  versão, aprovar e encerrar o apagam (`conferencia.py`); aqui, os pedidos terminados ANTES. Fica
  onde o que não chegou foi a própria mensagem do fim (aprovado, não aprovado, encerrado): a
  família ainda não sabe, e a tarefa "Ligar" continua valendo.
* A4 — a conferência vale para as unidades marcadas na secretária (pode ser mais de uma), e quem é
  da conferência e responsável de uma unidade precisa tê-la nas Empresas permitidas. Configuração
  que já está incoerente (a secretária posta como responsável de outra unidade sem tê-la: S15) NÃO
  é corrigida aqui — empresa de usuário é permissão, e permissão é do dono, na tela: vai para o
  log com o caminho, e a regra a recusa na próxima vez que alguém salvar o usuário ou a unidade.

Idempotente: depois de rodar, nenhum pedido terminado tem o aviso sem uma mensagem do fim não
entregue; o log de A4 só lista.
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger("odoo.addons.gz_clinica_adesao.migracao")

#: as mensagens do FIM do pedido: se uma delas não chegou, o aviso continua
MOMENTOS_DO_FIM = ("aprovado", "recusado", "cancelado")


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    terminados = env["gz.clinica.adesao"].search(
        [("aviso_falhou", "=", True), ("estado", "in", ("concluida", "cancelada"))])
    com_fim_nao_entregue = env["gz.clinica.adesao.envio"].search([
        ("adesao_id", "in", terminados.ids), ("destinatario", "=", "solicitante"),
        ("momento", "in", MOMENTOS_DO_FIM), ("estado", "=", "falhou")]).adesao_id
    apagar = terminados - com_fim_nao_entregue
    if apagar:
        apagar.write({"aviso_falhou": False})
    _logger.info(
        "GZ Autoatendimento 19.0.5.10.0 (c1, B1): aviso não entregue apagado em %s pedido(s) já "
        "terminado(s); mantido em %s (a mensagem do fim não chegou à família).",
        len(apagar), len(com_fim_nao_entregue))

    grupo = env.ref("gz_clinica_adesao.group_conferencia", raise_if_not_found=False)
    if not grupo:
        return
    incoerentes = 0
    for empresa in env["res.company"].search([("gz_adesao_responsavel_ids", "!=", False)]):
        for usuario in empresa.gz_adesao_responsavel_ids.filtered(
                lambda u, e=empresa: u.active and grupo in u.all_group_ids
                and e not in u.company_ids):
            incoerentes += 1
            _logger.warning(
                "GZ Autoatendimento 19.0.5.10.0 (c1, A4): %s é responsável pelo autoatendimento "
                "de %s, mas não tem a unidade em Empresas permitidas — abre o aviso e toma "
                "\"acesso negado\". Na tela: marque a unidade nas Empresas permitidas do usuário "
                "(Definições → Usuários e empresas → Usuários) ou tire-o dos Responsáveis da "
                "unidade (Definições → Contratos → Autoatendimento do convênio — avisos para a "
                "equipe).", usuario.login, empresa.name)
    _logger.info("GZ Autoatendimento 19.0.5.10.0 (c1, A4): %s responsável(is) da conferência "
                 "sem a unidade nas Empresas permitidas (nada foi mudado).", incoerentes)

# -*- coding: utf-8 -*-
"""19.0.5.10.0 — texto padrão do WhatsApp da aba "Contratos parados" neutro (PAR2, entrega 1710b).

O padrão da 19.0.5.9.0 dizia "concluir o seu cadastro" também para o pedido de INCLUSÃO de
dependente, de quem já é associado (INFO da auditoria da par1). O padrão novo diz "concluir o seu
pedido" (`pagina_parados.TEXTO_WHATSAPP_PARADOS`).

Troca SÓ onde o texto gravado ainda é o padrão antigo (igual, ignorando espaços nas pontas): o
texto que a unidade editou nas Definições fica como está, e o vazio também (vazio já é "o padrão",
que agora é o novo). Vindo da 19.0.5.8.0 (sem a coluna), o Odoo já cria o campo com o padrão novo
e aqui não há o que trocar. Idempotente: depois da troca, ninguém tem mais o texto antigo.
"""
import logging

from odoo import SUPERUSER_ID, api

from odoo.addons.gz_clinica_adesao.models.pagina_parados import TEXTO_WHATSAPP_PARADOS

_logger = logging.getLogger("odoo.addons.gz_clinica_adesao.migracao")

#: o padrão da 19.0.5.9.0, como foi gravado nas empresas na instalação
TEXTO_ANTIGO = ("Olá {nome}, aqui é da {unidade}. Estou aqui para ajudar você a concluir o seu "
                "cadastro.")


def migrate(cr, version):
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    empresas = env["res.company"].with_context(active_test=False).search(
        [("gz_adesao_whatsapp_parados_texto", "!=", False)])
    antigas = empresas.filtered(
        lambda e: (e.gz_adesao_whatsapp_parados_texto or "").strip() == TEXTO_ANTIGO)
    editadas = empresas.filtered(lambda e: (e.gz_adesao_whatsapp_parados_texto or "").strip()
                                 not in (TEXTO_ANTIGO, TEXTO_WHATSAPP_PARADOS.strip()))
    if antigas:
        antigas.write({"gz_adesao_whatsapp_parados_texto": TEXTO_WHATSAPP_PARADOS})
    _logger.info(
        "GZ Autoatendimento 19.0.5.10.0 (PAR2): WhatsApp dos contratos parados — %s unidade(s) "
        "com o padrão antigo passaram ao padrão novo (\"concluir o seu pedido\"); %s com texto "
        "editado ficaram como estavam; %s já estavam no padrão novo.",
        len(antigas), len(editadas), len(empresas - antigas - editadas))

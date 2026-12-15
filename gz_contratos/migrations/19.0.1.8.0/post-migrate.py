# -*- coding: utf-8 -*-
"""Quem assina pela empresa passa a ser a empresa do contrato (19/10/2026, entrega 1910a).

Até a 19.0.1.7.0: um representante legal e um "Contato do Encarregado" para as cinco empresas
(parâmetros do sistema). Agora: campos de cada empresa e o telefone do cadastro dela.

1. Representante global (`gz_contratos.representante_id` + `representante_cargo`):
   * aponta para o contato de uma das empresas (o `partner_id` dela, ou um contato de empresa com
     o MESMO CNPJ): nada a copiar — o padrão já é a própria empresa; só o cargo vai para ela;
   * aponta para uma pessoa: representante e cargo vão para as empresas ativas que ainda não têm
     representante, e o log pede "revise empresa a empresa";
   * outro contato de empresa (sem empresa nossa com esse CNPJ): nada a copiar (log).
2. Contratos ainda NÃO enviados (rascunho/gerado) de tipo que exige a assinatura da empresa, cuja
   Contratada é o representante antigo e não é quem assina pela empresa deles: a parte troca e o
   contrato volta a rascunho (o PDF muda). Enviados, assinados, recusados, cancelados: não mexe.
3. Os três parâmetros são apagados (o do encarregado vira o telefone do cadastro de cada empresa;
   o valor antigo fica no log).
"""
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)
CHAVES = ("gz_contratos.representante_id", "gz_contratos.representante_cargo",
          "gz_contratos.encarregado_contato")


def _digitos(texto):
    return "".join(c for c in (texto or "") if c.isdigit())


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})
    icp = env["ir.config_parameter"].sudo()
    rid_txt = icp.get_param("gz_contratos.representante_id") or ""
    cargo = (icp.get_param("gz_contratos.representante_cargo") or "").strip()
    encarregado = icp.get_param("gz_contratos.encarregado_contato") or ""
    try:
        rid = int(rid_txt or 0)
    except ValueError:
        rid = 0
    antigo = env["res.partner"].with_context(active_test=False).browse(rid).exists()
    Empresa = env["res.company"].with_context(active_test=False)
    ativas = env["res.company"].search([])

    if antigo:
        dona = Empresa.search([("partner_id", "=", antigo.id)], limit=1)
        if not dona and antigo.is_company and len(_digitos(antigo.vat)) == 14:
            dona = Empresa.search([]).filtered(
                lambda e: _digitos(e.vat) == _digitos(antigo.vat))[:1]
        if dona:
            if cargo and not dona.gz_contratos_representante_cargo:
                dona.gz_contratos_representante_cargo = cargo
            _logger.info(
                "GZ Contratos 19.0.1.8.0: o representante global era o contato da empresa %s "
                "(%s): nada a copiar (quem assina por cada empresa é ela mesma); cargo \"%s\" "
                "levado para %s.", dona.name, antigo.display_name, cargo, dona.name)
        elif antigo.is_company:
            _logger.warning(
                "GZ Contratos 19.0.1.8.0: o representante global era o contato de empresa \"%s\" "
                "(id %s), que não é o cadastro de nenhuma das empresas: nada copiado. Quem assina "
                "por cada empresa é ela mesma — revise empresa a empresa em Definições › "
                "Contratos › Conferir as empresas.", antigo.display_name, antigo.id)
        else:
            alvo = ativas.filtered(lambda e: not e.gz_contratos_representante_id)
            for empresa in alvo:
                empresa.write({"gz_contratos_representante_id": antigo.id,
                               "gz_contratos_representante_cargo":
                                   empresa.gz_contratos_representante_cargo or cargo or False})
            _logger.warning(
                "GZ Contratos 19.0.1.8.0: o representante global (%s, cargo \"%s\") foi copiado "
                "para %s empresa(s): %s. Revise empresa a empresa em Definições › Contratos › "
                "Conferir as empresas.", antigo.display_name, cargo, len(alvo),
                ", ".join(alvo.mapped("name")))
        contratos = env["gz.contrato"].search([
            ("estado", "in", ("rascunho", "gerado")), ("tipo_id.empresa_assina", "=", True),
            ("parte_ids.papel", "=", "contratada"), ("parte_ids.partner_id", "=", antigo.id)])
        trocados = contratos._gz_trocar_contratada(antigo)
        for contrato in trocados:
            contrato.message_post(body=(
                "Quem assina pela empresa passou a ser o de %s (cada empresa assina por si). "
                "O documento precisa ser gerado de novo.") % contrato.company_id.name)
        _logger.info("GZ Contratos 19.0.1.8.0: %s contrato(s) não enviado(s) com a Contratada "
                     "trocada para quem assina pela empresa deles: %s.", len(trocados),
                     ", ".join(trocados.mapped("name")) or "-")
    if encarregado:
        _logger.info(
            "GZ Contratos 19.0.1.8.0: o \"Contato do Encarregado\" global (%s) saiu; o canal "
            "citado nos contratos passa a ser o telefone do cadastro de cada empresa.",
            encarregado)
    sem_canal = ativas.filtered(lambda e: not e._gz_contratos_canal_encarregado())
    if sem_canal:
        _logger.warning(
            "GZ Contratos 19.0.1.8.0: empresa(s) sem telefone nem e-mail no cadastro — o "
            "contrato que cita o canal do encarregado não será gerado até preencher: %s.",
            ", ".join(sem_canal.mapped("name")))
    icp.search([("key", "in", CHAVES)]).unlink()

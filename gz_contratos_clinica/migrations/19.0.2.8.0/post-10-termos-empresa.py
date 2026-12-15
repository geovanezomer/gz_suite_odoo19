# -*- coding: utf-8 -*-
"""19.0.2.8.0 — termos fora da unidade do convênio: SÓ REGISTRA (achado A3, decisão 5 do coordenador).

Até a 19.0.2.7.0 o termo nascia em `titular.company_id or env.company`. No site, `env.company` é a
empresa do website: o termo de inclusão de um convênio da MFU nascia na FOR, com a razão social e o
CNPJ da FOR no texto, no pedido de assinatura e nos avisos. A causa está corrigida em
`models/termos.py` (`_gz_termo_criar`: a unidade do convênio vem primeiro).

Os termos que já existem NÃO são regravados: o assinado é inviolável (o PDF e o hash citam a outra
empresa) e o que está em assinatura exigiria cancelar e reenviar — a migração não manda mensagem a
ninguém. Cada termo não cancelado com `company_id` diferente da filial do convênio do titular ganha
UMA nota interna no chatter (sem notificar ninguém) e uma linha no log. O destino é decisão do dono e
do jurídico. Convênio válido em todas (sem filial): não há empresa "certa" a comparar; fica de fora.

Idempotente: o termo que já tem a nota (marca `REFERENCIA` no texto) não ganha outra.
"""
import logging

from markupsafe import Markup

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

# Marca (só ASCII) no texto da nota: é por ela que a 2ª execução reconhece o termo já registrado.
REFERENCIA = "ref. A3-19.0.2.8.0"

NOTA = Markup(
    "<p><b>Empresa do termo diferente da unidade do convênio.</b> Este termo está em "
    "<b>%(empresa)s</b>, mas o convênio <b>%(convenio)s</b> é atendido por <b>%(unidade)s</b>. "
    "O texto do termo (razão social e CNPJ), o pedido de assinatura e os avisos usam o nome de "
    "%(empresa)s.</p>"
    "<p>Nada foi alterado pela atualização (situação: %(estado)s): termo assinado não se reescreve, "
    "e trocar a empresa de um termo em assinatura exigiria cancelar e reenviar. O que fazer com ele "
    "(manter, ou cancelar e enviar um termo novo pela unidade certa) é decisão do dono e do "
    "jurídico. Os termos novos já nascem na unidade do convênio.</p>"
    "<p><small>(%(ref)s)</small></p>")


def _termos_fora_da_unidade(cr):
    """Ids dos termos não cancelados cuja empresa difere da filial do convênio do titular."""
    cr.execute("""
        SELECT c.id
          FROM gz_contrato c
          JOIN gz_clinica_paciente_convenio v ON v.id = c.vinculo_id
          JOIN res_partner conv ON conv.id = v.convenio_id
         WHERE conv.convenio_company_id IS NOT NULL
           AND c.company_id <> conv.convenio_company_id
           AND c.estado <> 'cancelado'
         ORDER BY c.id
    """)
    return [linha[0] for linha in cr.fetchall()]


def _ja_registrados(cr, ids):
    cr.execute("""
        SELECT DISTINCT res_id
          FROM mail_message
         WHERE model = 'gz.contrato' AND res_id = ANY(%s) AND body LIKE %s
    """, (ids, "%" + REFERENCIA + "%"))
    return {linha[0] for linha in cr.fetchall()}


def migrate(cr, version):
    ids = _termos_fora_da_unidade(cr)
    if not ids:
        _logger.info("GZ Termos 19.0.2.8.0 (A3): nenhum termo fora da unidade do convênio.")
        return
    ja = _ja_registrados(cr, ids)
    env = api.Environment(cr, SUPERUSER_ID, {})
    termos = env["gz.contrato"].browse([i for i in ids if i not in ja])
    estados = dict(env["gz.contrato"]._fields["estado"]._description_selection(env))
    corpos = {}
    for termo in termos:
        unidade = termo.vinculo_id.convenio_id.convenio_company_id
        corpos[termo.id] = NOTA % {
            "empresa": termo.company_id.name, "convenio": termo.vinculo_id.convenio_id.name,
            "unidade": unidade.name, "estado": estados.get(termo.estado, termo.estado),
            "ref": REFERENCIA}
        # Sem dado pessoal no log: número do termo, situação e empresas.
        _logger.warning(
            "GZ Termos 19.0.2.8.0 (A3): %s (id %s, %s) está na empresa %s (id %s); a unidade do "
            "convênio é %s (id %s). Só registrado: nota no chatter, empresa intocada.",
            termo.name, termo.id, termo.estado, termo.company_id.name, termo.company_id.id,
            unidade.name, unidade.id)
    if corpos:
        termos._message_log_batch(corpos, message_type="comment")
    (_logger.warning if corpos else _logger.info)(
        "GZ Termos 19.0.2.8.0 (A3): %s termo(s) fora da unidade do convênio registrado(s) agora, "
        "%s já registrado(s) antes. Nenhum company_id regravado; o destino é decisão do dono.",
        len(corpos), len(ja))

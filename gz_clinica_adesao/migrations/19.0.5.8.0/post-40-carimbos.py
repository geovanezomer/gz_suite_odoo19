# -*- coding: utf-8 -*-
"""19.0.5.8.0 — carimbos estáveis do funil (F6) e o caminho certo nos e-mails de aviso (A14).
Dona: AD2A (decisao_admin §4.4, §4.7 checagem `carimbos`).

1. `primeiro_envio_em`, nos pedidos já enviados que ainda não o têm: o MENOR entre `aceite_em` e
   `enviada_em` (gravados juntos no 1º envio; a assinatura regrava o `enviada_em`, e cada
   alteração pelo associado regrava os dois) e a 1ª entrada em "Aguardando assinatura" ou
   "Pendente de conferência" no histórico do pedido (tracking de `estado`), que guarda o 1º envio
   de quem alterou o pedido depois.
2. `assinada_em`, nos pedidos que chegaram à conferência e ainda não o têm: a data da ÚLTIMA
   assinatura, quando todos os termos que valem para o pedido (o principal e os complementares,
   sem os cancelados, recusados ou dispensados) estão assinados. Sem termo, ou com termo por
   assinar, fica vazio.
3. Os 3 templates de aviso por e-mail (`noupdate`: são do usuário) trocam a linha "onde se
   configura" — o caminho "Configurações → Clínica → Autoatendimento" não existe desde
   03/10/2026 — SÓ onde o trecho antigo está intacto, em cada idioma gravado. Texto editado fica
   como está.

Nada é enviado. Idempotente: só preenche o que está vazio e só troca o trecho antigo.
"""
import json
import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger("odoo.addons.gz_clinica_adesao.migracao")

TRECHO_ANTIGO = "Configurações → Clínica → Autoatendimento → Avisar por e-mail."
TRECHO_NOVO = ("Definições → Contratos → Autoatendimento do convênio — avisos para a equipe → "
               "Avisar por e-mail.")
TEMPLATES = ("mail_template_aviso_enviada", "mail_template_aviso_assinado",
             "mail_template_aviso_atrasada")
#: estados do pedido em que ele já entrou na conferência
NA_CONFERENCIA = ("pendente", "concluida", "cancelada")


def _primeiro_envio(cr, rotulos):
    cr.execute("""
        UPDATE gz_clinica_adesao a
           SET primeiro_envio_em = LEAST(a.aceite_em, a.enviada_em, (
                   SELECT min(m.date)
                     FROM mail_message m
                     JOIN mail_tracking_value v ON v.mail_message_id = m.id
                     JOIN ir_model_fields f ON f.id = v.field_id
                    WHERE m.model = 'gz.clinica.adesao' AND m.res_id = a.id
                      AND f.model = 'gz.clinica.adesao' AND f.name = 'estado'
                      AND v.new_value_char IN %s))
         WHERE a.primeiro_envio_em IS NULL AND a.enviada_em IS NOT NULL""", (rotulos,))
    return cr.rowcount


def _assinada(cr, termo_fora):
    cr.execute("""
        WITH termos AS (
            SELECT a.id AS adesao_id, c.id AS contrato_id, c.estado, c.data_assinatura
              FROM gz_clinica_adesao a
              JOIN gz_contrato c ON c.id = a.contrato_id
            UNION
            SELECT r.adesao_id, c.id, c.estado, c.data_assinatura
              FROM gz_clinica_adesao_termo_rel r
              JOIN gz_contrato c ON c.id = r.contrato_id
        ), validos AS (
            SELECT adesao_id, bool_and(estado = 'assinado') AS todos,
                   max(data_assinatura) AS ultima
              FROM termos
             WHERE estado NOT IN %s
             GROUP BY adesao_id
        )
        UPDATE gz_clinica_adesao a
           SET assinada_em = v.ultima
          FROM validos v
         WHERE v.adesao_id = a.id AND a.assinada_em IS NULL AND a.estado IN %s
           AND v.todos AND v.ultima IS NOT NULL""", (termo_fora, NA_CONFERENCIA))
    return cr.rowcount


def _caminho_dos_templates(cr):
    cr.execute("""
        SELECT t.id, d.name, t.body_html
          FROM mail_template t
          JOIN ir_model_data d ON d.res_id = t.id AND d.model = 'mail.template'
         WHERE d.module = 'gz_clinica_adesao' AND d.name IN %s""", (TEMPLATES,))
    trocados = 0
    for template_id, nome, corpo in cr.fetchall():
        if not isinstance(corpo, dict):
            continue
        novo = {lang: valor.replace(TRECHO_ANTIGO, TRECHO_NOVO) if isinstance(valor, str) else valor
                for lang, valor in corpo.items()}
        if novo == corpo:
            _logger.info("Autoatendimento: template %s sem o caminho antigo intacto; fica como "
                         "está.", nome)
            continue
        cr.execute("UPDATE mail_template SET body_html = %s::jsonb WHERE id = %s",
                   (json.dumps(novo), template_id))
        trocados += 1
    return trocados


def migrate(cr, version):
    if not version:
        return
    from odoo.addons.gz_clinica_adesao.models.adesao import TERMO_FORA

    env = api.Environment(cr, SUPERUSER_ID, {})
    env.flush_all()
    # Os rótulos que o histórico grava (tracking de seleção guarda o rótulo, não a chave).
    estados = dict(env["gz.clinica.adesao"]._fields["estado"].selection)
    rotulos = (estados["aguardando_assinatura"], estados["pendente"])
    envios = _primeiro_envio(cr, rotulos)
    assinaturas = _assinada(cr, TERMO_FORA)
    templates = _caminho_dos_templates(cr)
    env.invalidate_all()
    _logger.info("Autoatendimento: carimbos — %s primeiro(s) envio(s), %s entrada(s) na aprovação; "
                 "%s template(s) de aviso com o caminho corrigido.", envios, assinaturas, templates)

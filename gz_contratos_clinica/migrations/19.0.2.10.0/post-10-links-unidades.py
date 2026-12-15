# -*- coding: utf-8 -*-
"""19.0.2.10.0 — link dos termos com várias unidades (PAR2, entrega 1710b).

Até a 19.0.2.9.0 o link tinha UMA unidade (`gz_termo_link.company_id`, coluna obrigatória). Agora
são várias (`company_ids`, tabela `gz_termo_link_company_rel`), e `company_id` virou só leitura de
compatibilidade, sem coluna. Aqui:

1. cada link existente fica com a unidade que tinha (uma linha na tabela nova por link);
2. confere que nenhum link ficou sem a sua unidade — se faltar, PARA o `-u` (o endereço já
   entregue não pode abrir sem unidade, nem com outra);
3. apaga a coluna antiga: o valor já está na tabela nova, e uma coluna parada com a unidade de
   ontem seria um segundo lugar dizendo outra coisa (quem lesse o banco veria a unidade errada
   depois de alguém tirar ou incluir unidade na tela).

Os links continuam com o mesmo endereço, validade e registro de acesso: nada muda para quem já
tem o link. Idempotente: sem a coluna antiga (já migrado), só registra e sai. A unidade gravada
no registro de acesso (`gz_termo_link_log.company_id`) não muda: com uma unidade por link, ela
já era a unidade do ato.
"""
import logging

_logger = logging.getLogger(__name__)


def _tem_coluna_antiga(cr):
    cr.execute("""
        SELECT 1
          FROM information_schema.columns
         WHERE table_schema = current_schema()
           AND table_name = 'gz_termo_link' AND column_name = 'company_id'
    """)
    return bool(cr.fetchone())


def migrate(cr, version):
    if not version:
        return
    if not _tem_coluna_antiga(cr):
        _logger.info("GZ Termos 19.0.2.10.0 (PAR2): links já com várias unidades; nada a migrar.")
        return
    cr.execute("SELECT count(*) FROM gz_termo_link WHERE company_id IS NOT NULL")
    total = cr.fetchone()[0]
    cr.execute("""
        INSERT INTO gz_termo_link_company_rel (link_id, company_id)
        SELECT id, company_id FROM gz_termo_link WHERE company_id IS NOT NULL
        ON CONFLICT DO NOTHING
    """)
    copiados = cr.rowcount
    cr.execute("""
        SELECT l.id
          FROM gz_termo_link l
         WHERE NOT EXISTS (SELECT 1 FROM gz_termo_link_company_rel r WHERE r.link_id = l.id)
            OR (l.company_id IS NOT NULL AND NOT EXISTS (
                    SELECT 1 FROM gz_termo_link_company_rel r
                     WHERE r.link_id = l.id AND r.company_id = l.company_id))
         ORDER BY l.id
    """)
    faltando = [linha[0] for linha in cr.fetchall()]
    if faltando:
        raise RuntimeError(
            "GZ Termos 19.0.2.10.0 (PAR2): link(s) %s sem a unidade de antes na tabela nova; a "
            "atualização para aqui (nada foi apagado)." % faltando)
    cr.execute("ALTER TABLE gz_termo_link DROP COLUMN company_id")
    _logger.info(
        "GZ Termos 19.0.2.10.0 (PAR2): %s link(s) com a unidade preservada (%s linha(s) novas na "
        "tabela de unidades); coluna antiga gz_termo_link.company_id removida.", total, copiados)

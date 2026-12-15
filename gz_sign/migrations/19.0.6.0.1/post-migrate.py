# -*- coding: utf-8 -*-


def migrate(cr, version):
    cr.execute("""
        UPDATE gz_sign_request r
           SET enviado_em = COALESCE(
               (SELECT min(l.create_date) FROM gz_sign_log l
                 WHERE l.request_id = r.id AND l.acao = 'enviado'),
               r.write_date)
         WHERE r.enviado_em IS NULL
           AND r.state IN ('enviado', 'assinado', 'recusado', 'vencido')
    """)
    cr.execute("""
        UPDATE gz_sign_signer s
           SET link_enviado_em = r.enviado_em
          FROM gz_sign_request r
         WHERE s.request_id = r.id AND s.link_enviado_em IS NULL
           AND s.token_hash IS NOT NULL AND r.state = 'enviado'
    """)

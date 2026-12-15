# -*- coding: utf-8 -*-
"""Reprocessa número, série e CNPJ do emitente das notas já sincronizadas.

Duas correções na leitura do resumo da Focus, ambas invisíveis até alguém
abrir a tela:

* O CNPJ do emitente vem em ``documento_emitente``. A lista de variantes
  tentava ``cnpj_emitente``, ``cnpj`` e ``emitente_cnpj`` — nenhuma delas
  existe no retorno. O campo ficava vazio e, sem CNPJ, o parceiro nunca era
  encontrado.
* Número e série **não vêm** no resumo, em nome nenhum. Ficavam vazios, e a
  tela mostrava "NF-e ?/?" — sem como localizar a nota pelo número que o
  fornecedor cita ao telefone.

Os dados estão todos na chave de acesso, que já foi gravada, e o resumo
bruto está em ``dados_json``. Então nada precisa ser rebuscado na Focus:
dá para recompor tudo localmente.
"""
import json
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return

    cr.execute("""
        SELECT id, chave, dados_json
          FROM gz_nfe_recebida
         WHERE chave IS NOT NULL
           AND (numero IS NULL OR serie IS NULL OR emitente_cnpj IS NULL
                OR numero = '' OR serie = '' OR emitente_cnpj = '')
    """)
    pendentes = cr.fetchall()
    if not pendentes:
        return

    corrigidas = 0
    for rec_id, chave, dados_json in pendentes:
        chave = ''.join(c for c in (chave or '') if c.isdigit())
        if len(chave) != 44:
            continue
        try:
            # Posições fixas do Manual de Orientação do Contribuinte:
            # cUF(2) AAMM(4) CNPJ(14) mod(2) série(3) nNF(9) ...
            cnpj = chave[6:20]
            serie = str(int(chave[22:25]))
            numero = str(int(chave[25:34]))
        except ValueError:
            continue

        # Se o JSON trouxer o CNPJ, ele tem precedência sobre a chave —
        # são iguais em nota válida, mas o resumo é o dado explícito.
        if dados_json:
            try:
                resumo = json.loads(dados_json)
                doc = ''.join(
                    c for c in (resumo.get('documento_emitente') or '')
                    if c.isdigit())
                if doc:
                    cnpj = doc
            except (ValueError, TypeError):
                pass

        cr.execute("""
            UPDATE gz_nfe_recebida
               SET numero = COALESCE(NULLIF(numero, ''), %s),
                   serie = COALESCE(NULLIF(serie, ''), %s),
                   emitente_cnpj = COALESCE(NULLIF(emitente_cnpj, ''), %s)
             WHERE id = %s
        """, (numero, serie, cnpj, rec_id))
        corrigidas += 1

    # partner_id é compute armazenado com depends em emitente_cnpj. Como
    # gravamos por SQL cru, o ORM não ficou sabendo e o campo continuaria
    # vazio. Marcamos para recomputo explicitamente.
    cr.execute("""
        UPDATE gz_nfe_recebida SET partner_id = NULL
         WHERE emitente_cnpj IS NOT NULL AND emitente_cnpj <> ''
    """)
    from odoo import api, SUPERUSER_ID
    env = api.Environment(cr, SUPERUSER_ID, {})
    notas = env['gz.nfe.recebida'].search(
        [('emitente_cnpj', '!=', False)])
    notas.modified(['emitente_cnpj'])
    notas.flush_recordset(['partner_id'])
    vinculadas = len(notas.filtered('partner_id'))

    _logger.info(
        'GZ NF-e recebidas: %s de %s nota(s) tiveram número, série e CNPJ '
        'recompostos a partir da chave de acesso. %s ficaram vinculadas a '
        'um parceiro cadastrado.',
        corrigidas, len(pendentes), vinculadas)

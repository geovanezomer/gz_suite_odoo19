# -*- coding: utf-8 -*-
"""Obra 0512 (frente NÚCLEO): as telas que saem ANTES da carga dos dados.

* `res_config_settings_view_form_gz_saida_dependente` — a chave D4a (Q49 do dono): a tela herda as
  Definições e cita o campo `gz_saida_dependente_pelo_proprio`, que sai do modelo. Se ficasse no
  banco até o fim da atualização, a próxima tela que herda as Definições (de qualquer módulo) seria
  validada junto com ela e a atualização pararia em "campo não existe".
* `view_gz_remessa_desativar_wizard` — o assistente "Desativar convênio" da remessa (Q51), cujo
  modelo sai.

SQL puro (a pré-migração roda antes do registro carregar o módulo). O modelo do assistente, o
acesso dele e a rotina da idade máxima saem pelo próprio Odoo no fim da atualização (os registros
deixam de existir nos dados do módulo) e, a rotina, também pela pós-migração. Idempotente; loga.
Nada de dado de produção: só telas.
"""
import logging

_logger = logging.getLogger(__name__)

TELAS = ("res_config_settings_view_form_gz_saida_dependente", "view_gz_remessa_desativar_wizard")


def apagar_telas(cr):
    """Apaga as telas de `TELAS` (e o xmlid delas); devolve os nomes apagados."""
    apagadas = []
    for nome in TELAS:
        cr.execute("SELECT id, res_id FROM ir_model_data WHERE module = 'gz_clinica' AND name = %s "
                   "AND model = 'ir.ui.view'", (nome,))
        linha = cr.fetchone()
        if not linha:
            continue
        xmlid, tela = linha
        # as telas que herdam desta (nenhuma na suíte) iriam junto: o `inherit_id` é cascade
        cr.execute("DELETE FROM ir_ui_view WHERE id = %s", (tela,))
        cr.execute("DELETE FROM ir_model_data WHERE id = %s", (xmlid,))
        apagadas.append(nome)
        _logger.info("gz_clinica (obra 0512): tela %s removida antes da carga.", nome)
    return apagadas


def migrate(cr, version):
    if not version:
        return
    apagar_telas(cr)

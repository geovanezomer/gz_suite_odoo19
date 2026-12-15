# -*- coding: utf-8 -*-
"""Remove do banco a view órfã de res.config.settings.

O QUE ACONTECEU (09/09/2026)
============================
A auditoria de 08/09 encontrou `views/res_config_settings_views.xml`
no disco e FORA do manifesto — código morto, substituído pelo wizard
`gz.rh.ponto.config`. Apaguei o arquivo.

Apagar o arquivo NÃO apaga o registro `ir.ui.view` do banco. E a view
gravada declarava campos `gz_pontoweb_*` sobre `res.config.settings`,
quando eles vivem no WIZARD. Enquanto o arquivo era carregado, o Odoo
recriava a view a cada upgrade e ninguém percebia; removido o arquivo,
o registro ficou órfão no banco — e como toda view que herda
`res.config.settings` é validada em conjunto, ela passou a derrubar a
tela de configuração INTEIRA, inclusive a de módulos que ninguém
tocou.

O sintoma foi enganoso: o erro apontava para o arquivo do `gz_mcp`,
depois para o do `gz_addons` — nenhum dos dois tinha defeito. Eram só
os que estavam sendo carregados quando a cadeia era validada.

A LIÇÃO
=======
Remover XML do manifesto exige apagar os registros que ele criou. É
o mesmo caso das migrações duplicadas do `gz_clinica`: o `tar` não
apaga do disco, e o `-u` não apaga do banco.

`pre-migrate` e não `post`: a view precisa sair ANTES de o Odoo tentar
validar a tela de configuração deste upgrade.
"""
import logging

_logger = logging.getLogger(__name__)


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        DELETE FROM ir_ui_view
         WHERE id IN (
               SELECT res_id FROM ir_model_data
                WHERE module = 'gz_rh_clts_pjs'
                  AND model = 'ir.ui.view'
                  AND name = 'view_gz_rh_config_settings')
    """)
    apagadas = cr.rowcount
    cr.execute("""
        DELETE FROM ir_model_data
         WHERE module = 'gz_rh_clts_pjs'
           AND model = 'ir.ui.view'
           AND name = 'view_gz_rh_config_settings'
    """)
    # A ação que abria a view também ficou órfã. Menu ou botão que
    # aponte para ação inexistente dá erro no clique — e o arquivo
    # declarava as duas.
    cr.execute("""
        DELETE FROM ir_act_window
         WHERE id IN (
               SELECT res_id FROM ir_model_data
                WHERE module = 'gz_rh_clts_pjs'
                  AND model = 'ir.actions.act_window'
                  AND name = 'action_gz_rh_config_settings')
    """)
    cr.execute("""
        DELETE FROM ir_model_data
         WHERE module = 'gz_rh_clts_pjs'
           AND model = 'ir.actions.act_window'
           AND name = 'action_gz_rh_config_settings'
    """)

    if apagadas:
        _logger.info(
            "GZ RH: view órfã 'view_gz_rh_config_settings' removida — "
            "declarava campos do wizard sobre res.config.settings e "
            "derrubava a tela de configuração inteira.")

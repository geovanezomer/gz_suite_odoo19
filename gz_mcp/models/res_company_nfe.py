# -*- coding: utf-8 -*-
"""Cursor de sincronização das NF-e recebidas, por empresa."""
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    gz_nfse_recebida_versao = fields.Integer(
        string='Cursor de sincronização (NFS-e recebidas)',
        default=0,
        help='Maior "versao" já lida da Focus para as NOTAS DE SERVIÇO.\n\n'
             'Cursor separado do de NF-e por necessidade: as duas séries '
             'são numeradas independentemente, e um cursor único faria o '
             'documento mais numeroso esconder o outro — sincronizar 200 '
             'NF-e levaria o cursor a 200, e as NFS-e de versão 1 a 199 '
             'nunca mais apareceriam.\n\n'
             'Zere este campo se apagar as notas e quiser reimportar: sem '
             'isso a Focus responde corretamente que não há nada novo.',
    )

    gz_nfe_recebida_versao = fields.Integer(
        string='Cursor de sincronização (NF-e recebidas)',
        default=0,
        help='Maior "versao" já lida da Focus para este CNPJ. A consulta '
             'seguinte pede apenas documentos com versão maior, o que evita '
             'reprocessar o histórico inteiro a cada sincronização.\n\n'
             'Zere este campo se apagar as notas e quiser reimportar.',
    )

    def gz_recuperar_historico_empresa(self):
        """Botão: recupera o histórico de notas recebidas desta empresa.

        Existe além do "zere o campo na mão" porque a recuperação não é
        só zerar: ela varre até 50 páginas de uma vez e informa, no fim,
        se ainda falta — enquanto a sincronização de rotina para em 5
        páginas em silêncio.

        Quem zerava o cursor pela ficha e rodava o botão de sincronizar
        ficava com o histórico entrando a 500 notas por execução, sem
        nada dizendo quantas ainda faltavam.
        """
        self.ensure_one()
        return self.env['gz.nfe.recebida'].with_company(
            self).action_gz_recuperar_historico()


class ResConfigSettingsNfe(models.TransientModel):
    _inherit = 'res.config.settings'

    gz_nfe_sync_intervalo = fields.Integer(
        string='Intervalo de sincronização (horas)',
        config_parameter='gz_nfe.sync_intervalo',
        default=4,
        help='De quanto em quanto tempo o Odoo consulta a Focus por novas '
             'notas de entrada.\n\n'
             'Consultar de minuto em minuto não adianta: a Receita atualiza '
             'em ciclos, e cada chamada consome cota do plano da Focus. '
             'Entre 1 e 6 horas costuma ser o equilíbrio.',
    )
    gz_nfe_sync_ativo = fields.Boolean(
        string='Sincronizar automaticamente',
        help='Liga ou desliga o agendador de sincronização das notas de '
             'entrada.',
    )

    def get_values(self):
        """O estado vem do agendador: é ele que liga e desliga de fato."""
        res = super().get_values()
        cron = self.env.ref('gz_mcp.cron_gz_nfe_sincronizar',
                            raise_if_not_found=False)
        res['gz_nfe_sync_ativo'] = bool(cron and cron.sudo().active)
        return res

    def set_values(self):
        """Reflete a configuração no agendador de verdade.

        Guardar o intervalo num parâmetro sem mexer no ir.cron faria a
        tela mentir: mostraria 4 horas enquanto o agendador continuaria
        no valor antigo.
        """
        super().set_values()
        cron = self.env.ref('gz_mcp.cron_gz_nfe_sincronizar',
                            raise_if_not_found=False)
        if not cron:
            return
        horas = max(1, int(self.gz_nfe_sync_intervalo or 4))
        cron.sudo().write({
            'interval_number': horas,
            'interval_type': 'hours',
            'active': bool(self.gz_nfe_sync_ativo),
        })

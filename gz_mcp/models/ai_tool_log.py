# -*- coding: utf-8 -*-
##############################################################################
#
#    Cybrosys Technologies Pvt. Ltd.
#
#    Copyright (C) 2026-TODAY Cybrosys Technologies(<https://www.cybrosys.com>)
#    Author: Cybrosys Technologies (odoo@cybrosys.com)
#
#    You can modify it under the terms of the GNU LESSER
#    GENERAL PUBLIC LICENSE (LGPL v3), Version 3.
#
#    This program is distributed in the hope that it will be useful,
#    but WITHOUT ANY WARRANTY; without even the implied warranty of
#    MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
#    GNU LESSER GENERAL PUBLIC LICENSE (LGPL v3) for more details.
#
#    You should have received a copy of the GNU LESSER GENERAL PUBLIC LICENSE
#    (LGPL v3) along with this program.
#    If not, see <http://www.gnu.org/licenses/>.
#
##############################################################################
import logging

from odoo import api, fields, models
from odoo.addons.gz_base.rotulo import gz_rotulo


_logger = logging.getLogger(__name__)

class AiToolLog(models.Model):
    """Immutable execution log record written after every tool invocation."""

    _name = 'ai.tool.log'
    _description = 'AI Tool Execution Log'
    _order = 'timestamp desc'

    display_name = fields.Char(compute='_compute_display_name')
    tool_id = fields.Many2one('ai.tool', string='Tool', ondelete='cascade')
    user_id = fields.Many2one('res.users', string='Executed By')
    # `index=True` em timestamp e status.
    #
    # Esta tabela SÓ CRESCE: uma linha por chamada de ferramenta, e
    # nada a limpa. E é filtrada por `timestamp >=` em sete lugares,
    # quase sempre junto com `status` — o painel calcula chamadas de
    # hoje, taxa de erro e tempo médio a cada abertura.
    #
    # Sem índice, cada um desses números faz varredura completa. Com
    # dez mil registros ninguém nota; com um milhão, o painel demora
    # segundos e o operador acha que o sistema travou.
    #
    # O `_order = 'timestamp desc'` acima torna o índice ainda mais
    # necessário: toda listagem ordena por esse campo, e ordenação sem
    # índice obriga o Postgres a classificar a tabela inteira.
    timestamp = fields.Datetime(
        default=fields.Datetime.now, string='Execution Time', index=True)
    execution_time_ms = fields.Float(string='Duration (ms)')
    status = fields.Selection([
        ('success', 'Success'),
        ('error', 'Error'),
    ], string='Status', index=True)
    input_params = fields.Text(string='Input Parameters')
    result_preview = fields.Text(
        string='Result Preview',
        help='First 500 characters of the successful response.',
    )
    provider_name = fields.Char(string='Provider Used')
    model_used = fields.Char(string='Model Used')
    client_name = fields.Char(string='Client Name')
    source = fields.Selection([
        ('mcp', 'MCP Client'),
        ('rpc', 'Direct RPC'),
        ('bot', 'Bot (Generic)'),
        ('telegram', 'Telegram Bot'),
        ('whatsapp', 'WhatsApp Bot'),
        ('discord', 'Discord Bot'),
        ('web', 'Web Chat'),
    ], string='Source', default='mcp')
    call_label = fields.Char(string='Action')
    error_message = fields.Text(string='Error Message')
    error_traceback = fields.Text(
        string='Full Traceback',
        help='Complete Python traceback for debugging.',
    )

    @api.depends('tool_id.name', 'timestamp')
    def _compute_display_name(self) -> None:
        """Display name combining tool name and execution timestamp (Odoo 19)."""
        for rec in self:
            # Hora no fuso do usuário, sem "False" (26/09/2026).
            rec.display_name = gz_rotulo(rec, ['tool_id', 'timestamp'])

    # ------------------------------------------------------------------
    # Expurgo
    # ------------------------------------------------------------------
    @api.model
    def _gz_expurgar(self, dias=None, limite=5000):
        """Apaga log antigo. Chamado por cron diário.

        A tabela recebe uma linha por chamada de ferramenta e nada a
        limpava — crescimento sem teto, num modelo cujo valor é
        justamente o passado RECENTE. Log de seis meses atrás não
        responde nenhuma pergunta que alguém faça: o painel olha o dia,
        a auditoria olha semanas.

        Índice acelera a consulta, mas não impede a tabela de crescer.
        As duas coisas são necessárias, e por motivos diferentes.

        `limite` por execução, e não tudo de uma vez: um `unlink` de
        centenas de milhares de linhas segura lock e pode estourar o
        tempo do cron. Cinco mil por dia esvazia qualquer atraso em
        poucas noites, e cada execução termina.
        """
        dias = dias or int(self.env['ir.config_parameter'].sudo().get_param(
            'gz_mcp.log_retencao_dias', 90))
        if dias <= 0:
            return 0  # 0 desliga o expurgo, para quem precisa guardar tudo

        corte = fields.Datetime.subtract(fields.Datetime.now(), days=dias)
        antigos = self.sudo().search(
            [('timestamp', '<', corte)], order='timestamp', limit=limite)
        if not antigos:
            return 0

        quantos = len(antigos)
        antigos.unlink()
        _logger.info(
            'GZ MCP: %s registros de log anteriores a %s foram apagados.',
            quantos, corte)
        return quantos

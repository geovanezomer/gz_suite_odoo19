# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import api, fields, models


class EventEvent(models.Model):
    """Extensão do modelo de eventos: URL do grupo WhatsApp + visibilidade
    condicional do campo event_url, ambos controlados pelas personalizações
    de eventos (GZ) em Configurações > Geral.

    Quando `whatsapp_group_url` está preenchida, ela substitui/complementa o
    botão 'Participar online' na página de confirmação de inscrição,
    exibindo um botão verde 'Entrar no Grupo de WhatsApp' que direciona o
    participante ao grupo.
    """

    _inherit = 'event.event'

    # URL do grupo de WhatsApp vinculado ao evento
    whatsapp_group_url = fields.Char(
        string='URL do Grupo de WhatsApp',
        help=(
            'Link de convite do grupo WhatsApp (ex: https://chat.whatsapp.com/...). '
            'Quando preenchido e a personalização "Botão Entrar no Grupo de '
            'WhatsApp" estiver ativa (Configurações > Geral), será exibido '
            'como botão verde na página de confirmação de inscrição.'
        ),
    )

    # Se ativo, redireciona automaticamente para o grupo após 3 segundos
    whatsapp_auto_redirect = fields.Boolean(
        string='Redirecionar para WhatsApp',
        default=False,
        help=(
            'Se ativado, a página de confirmação de inscrição redireciona '
            'automaticamente para o grupo de WhatsApp após 3 segundos. '
            'Requer que a URL do Grupo de WhatsApp esteja preenchida e que '
            'a personalização correspondente esteja ativa em Configurações.'
        ),
    )

    # Campo técnico (não armazenado): reflete a personalização "URL do
    # evento sempre visível". Usado apenas para controlar a visibilidade do
    # campo event_url no formulário, sem precisar editar XML/fazer upgrade
    # toda vez que a preferência mudar.
    gz_show_event_url_field = fields.Boolean(
        string='Exibir campo URL do evento (GZ)',
        compute='_compute_gz_show_event_url_field',
        help='Campo técnico interno — não editar diretamente.',
    )

    # Se ativo, simplifica o checkout de e-commerce (website_sale) para
    # este evento: exibe apenas nome, e-mail, telefone e CPF, ocultando
    # os campos de endereço (rua, CEP, cidade, estado, país), que não têm
    # função real para eventos puramente online (sem entrega/frete).
    gz_simplify_checkout = fields.Boolean(
        string='Simplificar Checkout',
        default=False,
        help=(
            'Simplifica o checkout para eventos puramente on-line, '
            'deixando apenas os campos nome, email, telefone e CPF. '
            'Use apenas em eventos sem nenhum item físico associado '
            '(sem envio de material, brindes, etc.), já que os campos '
            'de endereço ficam ocultos no checkout.'
        ),
    )

    @api.model
    def _get_gz_event_config(self):
        return self.env['gz.event.config'].sudo()

    def _compute_gz_show_event_url_field(self):
        enabled = self._get_gz_event_config().is_enabled('event_url_always_visible')
        for event in self:
            event.gz_show_event_url_field = enabled

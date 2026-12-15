# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    """Configurações consolidadas GZ: WhatsApp + Branding."""

    _inherit = "res.config.settings"

    # ── WhatsApp ─────────────────────────────────────────────────────
    whatsapp_message = fields.Text(
        string="Modelo de mensagem WhatsApp",
        related="company_id.whatsapp_message",
        readonly=False,
        help="Texto padrão usado ao enviar mensagens via WhatsApp "
             "em faturas e pedidos de venda.",
    )

    # ── Branding ─────────────────────────────────────────────────────
    gz_hide_powered_by_odoo = fields.Boolean(
        string='Ocultar "Powered by Odoo"',
        config_parameter="gz_addons.hide_powered_by",
        help="Remove o 'Powered by Odoo' de quatro lugares: tela de "
             "login, rodapé do sistema, portal do cliente e e-mails "
             "automáticos.\n\n"
             "O link de descadastro nos e-mails é preservado — é boa "
             "prática e não tem relação com a marca.\n\n"
             "Não afeta relatórios em PDF: neles o rodapé vem do campo "
             "'Rodapé de relatórios' da empresa, logo abaixo.",
    )
    gz_footer_custom_text = fields.Char(
        string="Texto personalizado no rodapé",
        config_parameter="gz_addons.footer_custom_text",
        help="Exibido no lugar de 'Powered by Odoo', nos mesmos quatro "
             "lugares. Preenchido, vale mesmo com a opção acima "
             "desmarcada — substituir é mais útil que apenas remover.\n\n"
             "Exemplo: Powered by GZ Consultoria",
    )
    gz_footer_custom_link = fields.Char(
        string="Link do texto personalizado",
        config_parameter="gz_addons.footer_custom_link",
        help="Opcional. Se preenchido, o texto acima vira um link "
             "clicável.\n\n"
             "Exemplo: https://www.gzconsultoria.com.br/",
    )
    # Html, não Text: o campo do Odoo é Html, e related exige tipo
    # idêntico. O valor gravado confirma — vem com tags <p>.
    gz_report_footer = fields.Html(
        related="company_id.report_footer", readonly=False,
        string="Rodapé de relatórios",
        help="Aparece no rodapé de todo PDF gerado pelo sistema.\n\n"
             "Este campo é do Odoo, não nosso: o web.external_layout já "
             "o utiliza. Vazio, o Odoo imprime o texto padrão dele — "
             "então preencher é o que faz o debranding dos relatórios, "
             "sem precisar de código.",
    )

    # ── Eventos (personalizações GZ) ────────────────────────────────
    gz_event_customizations_enabled = fields.Boolean(
        string="Ativar personalizações de Eventos (GZ)",

        help="Chave mestre: desligar aqui desativa TODAS as personalizações "
             "de eventos abaixo de uma vez, sem precisar desmarcar item por "
             "item.",
    )
    gz_event_sidebar_no_sticky = fields.Boolean(
        string="Sidebar rola com o conteúdo (desktop)",

        help="Quando ativo, a barra lateral do evento (local, organizador, "
             "compartilhar) rola normalmente junto com a página, em vez de "
             "ficar fixa no topo durante a rolagem.",
    )
    gz_event_mobile_fixed_cta = fields.Boolean(
        string="Botão de inscrição fixo no rodapé (mobile)",

        help="No celular, mantém o botão de inscrição sempre visível, fixo "
             "no rodapé da tela durante a rolagem.",
    )
    gz_event_modal_cta = fields.Boolean(
        string="Botão de inscrição abre modal direto",

        help="O botão de inscrição abre o formulário de inscrição em uma "
             "janela modal, sem sair da página do evento.",
    )
    gz_event_url_always_visible = fields.Boolean(
        string='Campo "URL do evento" sempre visível',

        help="Exibe o campo de URL do evento online no formulário de "
             "evento mesmo quando um endereço físico já foi informado.",
    )
    gz_event_whatsapp_button_enabled = fields.Boolean(
        string='Botão "Entrar no Grupo de WhatsApp"',

        help="Exibe o botão de WhatsApp (e permite o redirecionamento "
             "automático configurado por evento) na página de confirmação "
             "de inscrição, quando o evento tiver uma URL de grupo "
             "preenchida.",
    )
    gz_event_online_text_pt = fields.Boolean(
        string='Traduzir "Online event" para "Evento online"',

        help="Corrige o texto exibido em inglês na página do evento quando "
             "não há localização física cadastrada.",
    )

    #: Opções que nascem LIGADAS: gravadas como "True"/"False" explícitos.
    #: Com config_parameter, desmarcar apagava o parâmetro, e o leitor
    #: (ausente = ligado) e a tela voltavam a mostrar ligado.
    _GZ_EVENTOS = {
        "gz_event_customizations_enabled": "gz_addons.event_customizations_enabled",
        "gz_event_sidebar_no_sticky": "gz_addons.event_sidebar_no_sticky",
        "gz_event_mobile_fixed_cta": "gz_addons.event_mobile_fixed_cta",
        "gz_event_modal_cta": "gz_addons.event_modal_cta",
        "gz_event_url_always_visible": "gz_addons.event_url_always_visible",
        "gz_event_whatsapp_button_enabled": "gz_addons.event_whatsapp_button_enabled",
        "gz_event_online_text_pt": "gz_addons.event_online_text_pt",
    }

    def get_values(self):
        res = super().get_values()
        icp = self.env["ir.config_parameter"].sudo()
        for campo, chave in self._GZ_EVENTOS.items():
            res[campo] = icp.get_param(chave, "True") == "True"
        return res

    def set_values(self):
        super().set_values()
        icp = self.env["ir.config_parameter"].sudo()
        for campo, chave in self._GZ_EVENTOS.items():
            icp.set_param(chave, "True" if self[campo] else "False")

# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Configurações de debranding acessíveis de dentro dos e-mails.

O problema que isto resolve
---------------------------
Os templates de debranding liam a configuração com
``env['ir.config_parameter']``. A escolha foi consciente e está
documentada em debranding_mail_templates.xml: em e-mail não há
``request``, porque e-mail sai de cron.

Só que ``env`` também não existe ali. O layout
``mail.mail_notification_light`` é renderizado num contexto QWeb
reduzido, sem ``env`` — e o resultado era::

    KeyError: 'env'
    QWebError: Error while rendering the template

O sintoma apareceu longe da causa: **falha ao alterar a senha de um
usuário**. O e-mail de redefinição usa justamente o layout `light`, e a
exceção subia pelo wizard change.password.wizard, sem nenhuma menção a
debranding. Quem visse o erro não associaria a uma personalização de
rodapé.

O template nativo do Odoo não usa ``env`` em nenhum ponto — verificado
no fonte da 19.0. Era o sinal de que aquele contexto não o oferece.

A solução
---------
``company`` ESTÁ disponível no contexto de ambos os layouts, porque é o
que desenha as cores e o cabeçalho. Expondo os parâmetros como campos
computados de res.company, o template lê ``company.gz_footer_texto`` e
funciona nos dois — sem env, sem request, sem contexto especial.

Campos computados e não armazenados: a fonte da verdade continua sendo
o ir.config_parameter, que é onde a tela de Configurações escreve. Se
fossem armazenados, mudar a configuração deixaria as empresas
desatualizadas até alguém recomputar.
"""
from odoo import api, fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    gz_footer_texto = fields.Char(
        string="Texto do rodapé de e-mail",
        compute="_compute_gz_debranding",
        help="Espelha o parâmetro gz_addons.footer_custom_text para que "
             "os templates de e-mail possam lê-lo — eles não têm acesso "
             "a env nem a request.",
    )
    gz_footer_link = fields.Char(
        string="Link do rodapé de e-mail",
        compute="_compute_gz_debranding",
    )
    gz_ocultar_powered_by = fields.Boolean(
        string="Ocultar 'Powered by Odoo'",
        compute="_compute_gz_debranding",
    )

    def _compute_gz_debranding(self):
        """Lê os três parâmetros numa passada só.

        sudo() porque quem recebe e-mail de redefinição de senha
        normalmente não tem permissão de leitura em ir.config_parameter
        — e o rodapé não pode depender do nível de acesso de quem lê a
        mensagem.
        """
        param = self.env["ir.config_parameter"].sudo()
        texto = param.get_param("gz_addons.footer_custom_text") or ""
        link = param.get_param("gz_addons.footer_custom_link") or ""
        ocultar = param.get_param("gz_addons.hide_powered_by") in (
            "True", "true", "1")
        for company in self:
            company.gz_footer_texto = texto
            company.gz_footer_link = link
            company.gz_ocultar_powered_by = ocultar

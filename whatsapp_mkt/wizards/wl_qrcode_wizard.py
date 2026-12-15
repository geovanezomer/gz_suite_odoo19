from odoo import models, fields


class WlQrcodeWizard(models.TransientModel):
    """Wizard temporário para exibir o QR Code de conexão do WhatsApp."""
    _name = 'wl.qrcode.wizard'
    _description = 'QR Code WhatsApp'

    # Nome da instância Evolution API
    instance_name = fields.Char(string='Instância', readonly=True)

    # Imagem do QR Code em base64
    qr_image = fields.Binary(string='QR Code', readonly=True)

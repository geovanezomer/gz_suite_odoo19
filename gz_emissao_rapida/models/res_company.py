# -*- coding: utf-8 -*-
"""
Configuração da emissão rápida por empresa.

Formas de pagamento e diários são configuráveis porque o destino do
dinheiro varia: espécie vai para o caixa, cartão normalmente cai numa
conta transitória (o dinheiro só chega em D+30, então lançar direto no
banco distorceria o saldo), PIX vai para o banco na hora.
"""
from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    gz_emissao_produto_id = fields.Many2one(
        "product.product",
        string="Serviço padrão (emissão rápida)",
        domain="[('type', '=', 'service')]",
        help="Produto usado nas notas da tela de emissão rápida. A descrição "
             "digitada pelo operador é acrescentada à do produto, para que a "
             "nota diga o que de fato foi prestado.")

    gz_emissao_diario_dinheiro_id = fields.Many2one(
        "account.journal", string="Diário — Dinheiro",
        domain="[('type', 'in', ('cash', 'bank'))]")
    gz_emissao_diario_cartao_id = fields.Many2one(
        "account.journal", string="Diário — Cartão",
        domain="[('type', 'in', ('cash', 'bank'))]",
        help="Cartão costuma cair em D+30. Apontar para uma conta "
             "transitória de 'cartões a receber' evita inflar o saldo "
             "bancário com dinheiro que ainda não chegou.")
    gz_emissao_diario_pix_id = fields.Many2one(
        "account.journal", string="Diário — PIX",
        domain="[('type', 'in', ('cash', 'bank'))]")

    gz_emissao_valor_maximo = fields.Monetary(
        string="Valor máximo por nota",
        currency_field="currency_id",
        default=500.0,
        help="Teto para a tela pública. A emissão rápida é feita sem login, "
             "por link compartilhado — limitar o valor reduz o estrago de um "
             "erro de digitação ou de um link que vazou.\n\n"
             "Zero desativa o limite.")
    gz_emissao_msg_limite = fields.Text(
        string="Mensagem ao exceder o limite",
        default="Valor excede o limite de emissão permitido para este canal. "
                "Contate o departamento financeiro — a emissão deve ser "
                "feita por lá.",
        help="Texto exibido ao operador quando o valor passa do teto. "
             "Vale orientar para onde ir, não apenas negar.")

    gz_emissao_whatsapp_ativo = fields.Boolean(
        string="Enviar por WhatsApp",
        help="Exige a Evolution API acessível a partir deste Odoo. "
             "Desligado, a tela não oferece a opção ao operador.")
    gz_emissao_whatsapp_url = fields.Char(
        string="URL da Evolution API")
    gz_emissao_whatsapp_token = fields.Char(
        string="Token da Evolution API")
    gz_emissao_whatsapp_instancia = fields.Char(
        string="Instância")

    def gz_emissao_diario(self, forma):
        """Diário correspondente à forma de pagamento escolhida."""
        self.ensure_one()
        return {
            "dinheiro": self.gz_emissao_diario_dinheiro_id,
            "cartao": self.gz_emissao_diario_cartao_id,
            "pix": self.gz_emissao_diario_pix_id,
        }.get(forma) or self.gz_emissao_diario_dinheiro_id

    def gz_emissao_formas_disponiveis(self):
        """Formas que têm diário configurado.

        Oferecer uma forma sem diário produziria erro no meio do
        atendimento — melhor não mostrar o botão.
        """
        self.ensure_one()
        formas = []
        for chave, rotulo, diario in (
            ("dinheiro", "Dinheiro", self.gz_emissao_diario_dinheiro_id),
            ("cartao", "Cartão", self.gz_emissao_diario_cartao_id),
            ("pix", "PIX", self.gz_emissao_diario_pix_id),
        ):
            if diario:
                formas.append({"chave": chave, "rotulo": rotulo})
        return formas

    def gz_emissao_validar_valor(self, valor):
        """Confere o valor contra o teto configurado.

        Devolve a mensagem de recusa, ou None se estiver dentro do limite.
        Limite zero (ou vazio) significa sem teto.
        """
        self.ensure_one()
        teto = self.gz_emissao_valor_maximo or 0.0
        if teto <= 0 or (valor or 0.0) <= teto:
            return None
        return self.gz_emissao_msg_limite or (
            "Valor excede o limite de emissão permitido para este canal."
        )

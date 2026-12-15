# -*- coding: utf-8 -*-
"""O código do cliente no Asaas é POR CONTA (por provedor), não por contato.

Defeito de 29/09/2026: o contato guardava UM código de cliente e o
reaproveitava em qualquer conta do Asaas. Na base gzcon os contatos são
compartilhados entre as empresas, e cada empresa tem a sua conta: quem já
tinha sido cliente do Asaas da Convsul levava esse código para a loja da
DUDA, onde ele não existe — "Asaas (400): Customer inválido ou não
informado". Aqui, cada par contato + provedor tem o seu código.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError


def cliente_invalido(erro):
    """O Asaas recusou o cliente (não existe nesta conta, foi excluído...)."""
    texto = str(erro).lower()
    return "customer" in texto and any(
        p in texto for p in ("inválido", "invalido", "invalid", "não informado", "nao informado"))


class AsaasClienteConta(models.Model):
    _name = "payment.asaas.cliente.conta"
    _description = "Código do cliente em cada conta do Asaas"
    _rec_name = "customer_id"

    partner_id = fields.Many2one("res.partner", required=True, ondelete="cascade", index=True)
    provider_id = fields.Many2one("payment.provider", required=True, ondelete="cascade", index=True)
    customer_id = fields.Char("Código do cliente no Asaas", required=True, index=True)

    _par_unico = models.Constraint("unique(partner_id, provider_id)",
                                   "O contato já tem um código de cliente nesta conta do Asaas.")


class ResPartnerClienteConta(models.Model):
    _inherit = "res.partner"

    asaas_cliente_conta_ids = fields.One2many("payment.asaas.cliente.conta", "partner_id",
                                              string="Códigos do cliente por conta do Asaas")

    def _asaas_get_or_create_customer(self, provider, ignorar_legado=False):
        """O código do cliente NESTA conta do Asaas (provedor).

        O código antigo do contato (`asaas_customer_id`) só é aproveitado
        depois de o Asaas confirmar que ele existe nesta conta."""
        self.ensure_one()
        Conta = self.env["payment.asaas.cliente.conta"].sudo()
        registro = Conta.search([("partner_id", "=", self.id), ("provider_id", "=", provider.id)],
                                limit=1)
        if registro:
            return registro.customer_id
        cliente = provider._get_asaas_client()
        codigo = False
        legado = self.asaas_customer_id
        if legado and not ignorar_legado:
            # Primeiro o código antigo, conferido NESTA conta — antes de
            # exigir CPF: há contatos com código e sem CPF, que o fluxo
            # antigo aceitava.
            try:
                dado = cliente.get_customer(legado)
                if isinstance(dado, dict) and dado.get("id") and not dado.get("deleted"):
                    codigo = dado["id"]
            except UserError:
                codigo = False          # não existe nesta conta: segue pelo CPF
        if not codigo and not self.vat:
            raise UserError(_("Cliente '%s' precisa de CPF/CNPJ para criar cobrança no Asaas.")
                            % self.display_name)
        if not codigo:
            existente = cliente.find_customer_by_cpfcnpj("".join(c for c in self.vat if c.isdigit()))
            if isinstance(existente, dict) and existente.get("id") and not existente.get("deleted"):
                codigo = existente["id"]
        if not codigo:
            codigo = cliente.create_customer(self._asaas_build_payload())["id"]
        Conta.create({"partner_id": self.id, "provider_id": provider.id, "customer_id": codigo})
        if not self.asaas_customer_id:
            self.sudo().asaas_customer_id = codigo      # compatibilidade
        return codigo

    def _asaas_esquecer_cliente(self, provider):
        """O Asaas recusou o código: descarta, para refazer na próxima vez."""
        self.env["payment.asaas.cliente.conta"].sudo().search(
            [("partner_id", "in", self.ids), ("provider_id", "=", provider.id)]).unlink()

    @api.model
    def _asaas_por_cliente(self, customer_id, provider=None):
        """O contato de um código de cliente (avisos do Asaas)."""
        if not customer_id:
            return self.browse()
        dominio = [("customer_id", "=", customer_id)]
        if provider:
            dominio.append(("provider_id", "=", provider.id))
        registro = self.env["payment.asaas.cliente.conta"].sudo().search(dominio, limit=1)
        if registro:
            return registro.partner_id
        return self.sudo().search([("asaas_customer_id", "=", customer_id)], limit=1)

# -*- coding: utf-8 -*-
from odoo import fields, models


class Procedimento(models.Model):
    _name = "gz.clinica.procedimento"
    _description = "Procedimento Clínico/Odontológico"
    _order = "name"

    name = fields.Char("Procedimento", required=True, help="Nome do procedimento. O preço vem do produto e das regras do convênio.")
    codigo_tuss = fields.Char("Código TUSS/CBHPM", help="Código TUSS ou CBHPM, quando houver.")
    tipo = fields.Selection(
        [("medico", "Médico"), ("odontologico", "Odontológico")],
        string="Tipo",
        default="medico", help="Médico ou odontológico.")
    # O PREÇO VIVE NO PRODUTO, não aqui.
    #
    # `valor` foi removido. Um campo de preço no procedimento seria uma
    # segunda fonte de verdade sobre quanto custa — e o produto já
    # resolve melhor:
    #
    #   * lista de preços por convênio, sem código nosso;
    #   * imposto, que a NFS-e já lê pelo `product_id.type`;
    #   * `standard_price`, que dá margem por procedimento;
    #   * categoria, que agrupa para as regras de comissão.
    #
    # `list_price` é o preço de tabela; o preço praticado sai da
    # pricelist do convênio no momento da venda.
    valor = fields.Float(
        "Preço de tabela", related="product_id.list_price", readonly=True,
        help="Vem do produto. Para alterar, edite o produto — assim o "
             "preço, o imposto e a categoria ficam num lugar só.")
    currency_id = fields.Many2one(
        "res.currency",
        default=lambda self: self.env.company.currency_id,
        required=True,
    )
    product_id = fields.Many2one(
        "product.product",
        string="Produto/Serviço", required=True, ondelete="restrict",
        domain=[("type", "=", "service")],
        help="O serviço que será faturado. Carrega preço, imposto e "
             "categoria — a categoria é o que permite uma regra de "
             "comissão valer para todos os exames de um tipo, em vez "
             "de uma regra por procedimento.")
    #: Procedimentos invasivos ou de maior porte pedem liberação.
    #:
    #: Decidido em 30/08/2026. O campo fica no PROCEDIMENTO, não na
    #: consulta: a exigência é do ato, não do atendimento. Marcado uma
    #: vez no cadastro, vale para todos os pacientes e todos os
    #: profissionais — e ninguém precisa lembrar.
    #:
    #: A alternativa que existia era `gz_convenio_conferir`, um Boolean
    #: na consulta, sem solicitação, análise, aprovador nem data. É o
    #: antipadrão que a especificação mestra descreve em §36.
    exige_autorizacao = fields.Boolean(
        string="Exige autorização do supervisor",
        help="Marque em procedimentos invasivos ou de maior porte. "
             "Quando marcado, executar exige liberação registrada de "
             "quem tem o papel de supervisor.")

    descricao = fields.Text("Descrição", help="Descrição do procedimento.")
    active = fields.Boolean("Ativo", default=True)

    def _get_import_templates(self):
        return [{
            "label": "Baixar modelo para Procedimentos",
            "template": "/gz_clinica/static/src/import_templates/modelo_import_procedimentos.xlsx",
        }]

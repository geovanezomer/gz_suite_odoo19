# -*- coding: utf-8 -*-
"""Contatos e vínculos que a secretária da unidade enxerga (AC5, onda a4, 16/10/2026).

Achado 3 da auditoria independente de 16/10/2026: o usuário mínimo da conferência
(`group_conferencia`, decisão D1) é um usuário INTERNO, e todo interno lê `res.partner` sem empresa
(regra global do núcleo, `base.res_partner_rule`) — CPF incluído — e os vínculos de convênio de
todas as unidades. As regras de GRUPO de `security/regras.xml` limitam a secretária ao que a
conferência da unidade dela precisa; este campo diz QUEM é "da unidade".

Regras de grupo se somam por OU entre os grupos do usuário que têm regra no modelo
(`odoo/addons/base/models/ir_rule.py`, `_compute_domain`): por isso as mesmas regras dão acesso
completo a quem também tem papel da clínica (recepção, enfermagem, médico, dentista, gestor) ou é
admin. Só esses: um papel de fora da clínica (Criação de contatos, vendas...) no padrão de usuário
novo abriria tudo à secretária sem ninguém notar.
"""
from odoo import fields, models
from odoo.fields import Domain


def _subselect(model, campo, dominio):
    """`('id', 'in', <subconsulta>)` com os valores de `campo` dos registros de `model` que casam
    com `dominio` — tudo em SQL, sem regra de acesso (quem chama é a regra, avaliada em `sudo`)."""
    query = model._search(Domain(campo, "!=", False) & Domain(dominio), active_test=False,
                          bypass_access=True)
    return Domain("id", "in", query.subselect(model._field_to_sql(query.table, campo, query)))


class ResPartnerConferencia(models.Model):
    _inherit = "res.partner"

    gz_conferencia_empresa_ids = fields.Many2many(
        "res.company", string="Unidades da conferência",
        compute="_compute_gz_conferencia_empresa_ids",
        search="_search_gz_conferencia_empresa_ids", groups="base.group_system",
        help="Unidades em que esta pessoa aparece para a conferência do autoatendimento: titular "
             "ou dependente de um pedido da unidade, pessoa de um vínculo de convênio atendido pela "
             "unidade, ou o próprio contato da empresa. A secretária (Conferência da unidade) só "
             "enxerga, além da equipe interna e dos convênios da unidade, os contatos daqui.")

    def _gz_conferencia_dominios(self, empresas):
        """Os quatro caminhos de "pessoa da unidade" para as empresas `empresas` (ids).

        * titular de pedido do autoatendimento da unidade (ou sem unidade, como a regra do pedido);
        * pessoa de uma linha de dependente desses pedidos;
        * paciente ou titular de vínculo cujo convênio a unidade atende (`convenio_company_id`) —
          convênio "válido em todas" (sem unidade) não entra, ou a secretária veria todo mundo;
        * o contato da própria empresa.
        """
        env = self.env
        pedidos = ["|", ("company_id", "=", False), ("company_id", "in", empresas)]
        linhas = ["|", ("adesao_id.company_id", "=", False),
                  ("adesao_id.company_id", "in", empresas)]
        vinculos = [("convenio_id.convenio_company_id", "in", empresas)]
        return [
            _subselect(env["gz.clinica.adesao"], "titular_id", pedidos),
            _subselect(env["gz.clinica.adesao.dependente"], "partner_id", linhas),
            _subselect(env["gz.clinica.paciente.convenio"], "paciente_id", vinculos),
            _subselect(env["gz.clinica.paciente.convenio"], "titular_id", vinculos),
            _subselect(env["res.company"], "partner_id", [("id", "in", empresas)]),
        ]

    def _search_gz_conferencia_empresa_ids(self, operator, value):
        if operator != "in":
            return NotImplemented
        empresas = [v for v in value if isinstance(v, int) and v]
        if not empresas:
            return Domain.FALSE
        return Domain.OR(self._gz_conferencia_dominios(empresas))

    def _compute_gz_conferencia_empresa_ids(self):
        """Para quem lê o campo (só o admin): os mesmos caminhos da busca, uma consulta por
        caminho para o conjunto, distribuída em memória. Pedido sem unidade não aparece aqui
        (não há empresa a mostrar); na busca ele vale para todas, como a regra do pedido."""
        ids = [i for i in self.ids if isinstance(i, int)]
        por_parceiro = {}

        def juntar(parceiro, empresa):
            if parceiro and empresa:
                por_parceiro.setdefault(parceiro.id, set()).add(empresa.id)

        if ids:
            env = self.env(su=True)
            pedidos = env["gz.clinica.adesao"].with_context(active_test=False).search(
                [("titular_id", "in", ids), ("company_id", "!=", False)])
            linhas = env["gz.clinica.adesao.dependente"].search(
                [("partner_id", "in", ids), ("adesao_id.company_id", "!=", False)])
            vinculos = env["gz.clinica.paciente.convenio"].with_context(active_test=False).search(
                ["|", ("paciente_id", "in", ids), ("titular_id", "in", ids),
                 ("convenio_id.convenio_company_id", "!=", False)])
            empresas = env["res.company"].with_context(active_test=False).search(
                [("partner_id", "in", ids)])
            for pedido in pedidos:
                juntar(pedido.titular_id, pedido.company_id)
            for linha in linhas:
                juntar(linha.partner_id, linha.adesao_id.company_id)
            for vinculo in vinculos:
                unidade = vinculo.convenio_id.convenio_company_id
                juntar(vinculo.paciente_id, unidade)
                juntar(vinculo.titular_id, unidade)
            for empresa in empresas:
                juntar(empresa.partner_id, empresa)
        for parceiro in self:
            parceiro.gz_conferencia_empresa_ids = [
                (6, 0, sorted(por_parceiro.get(parceiro._origin.id or parceiro.id, ())))]

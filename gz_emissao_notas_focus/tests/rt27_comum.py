# -*- coding: utf-8 -*-
"""Base comum dos testes RT27 (grupo A): uma empresa do lucro real "como a GPR", na base de teste.

Impostos montados como estão na produção (conferido em 02/10/2026 e na FAT/2026/00005):

* ISS 3% percentual, INCLUÍDO no preço, que soma à base dos seguintes, em DUAS pernas
  (+100% a recolher, −100% de dedução da receita): a receita sai bruta e o ISS fica em dedução;
* PIS 0,65%, COFINS 3%, CSLL 1% e IRRF 1,5% retidos, percentuais NEGATIVOS fora do preço,
  identificados pelo campo técnico `gz_nfse_tributo`.

Com 29.494,19: ISS 884,83, retenções 1.371,48 + 442,41, total da fatura 27.680,30 — os números
da NFS-e 14 da GPR. Não importa nada novo do módulo: a mesma base roda contra a versão antiga
(prova dos testes vermelhos).
"""
from datetime import date

from odoo.tests import TransactionCase


class Rt27Comum(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Move = cls.env["account.move"]
        cls.empresa = cls.env.company
        brasil = cls.env.ref("base.br")
        cls.sc = cls.env.ref("base.state_br_sc", raise_if_not_found=False)
        cls.cidade = cls._cidade_com_ibge()
        cls.empresa.write({
            "country_id": brasil.id,
            "vat": "11222333000181",
            "l10n_br_city_ibge_code": cls.cidade.ibge_code if cls.cidade else "4211207",
            "l10n_br_tax_regime": "real",
            "l10n_br_inscricao_municipal": "123456",
            "l10n_br_fiscal_send_inscricao_municipal": False,
        })
        cls.perfil = cls.env.ref("gz_emissao_notas_focus.perfil_servicos_clinicos_pf")
        cls.diario = cls.env["account.journal"].search(
            [("type", "=", "sale"), ("company_id", "=", cls.empresa.id)], limit=1)
        cls.cliente = cls.env["res.partner"].create({
            "name": "Cooperativa RT27", "is_company": True, "vat": "11444777000161",
            "street": "Rua das Flores", "zip": "88700000",
            "city": cls.cidade.name if cls.cidade else "Morro da Fumaça",
            "state_id": cls.cidade.state_id.id if cls.cidade else (cls.sc.id if cls.sc else False),
            "city_id": cls.cidade.id if cls.cidade else False,
        })
        cls.produto = cls.env["product.product"].create({
            "name": "Administração de convênio", "default_code": "RECN", "type": "service"})
        Conta = cls.env["account.account"]
        cls.conta_iss = Conta.create({"name": "ISS a recolher (RT27)", "code": "201010998",
                                      "account_type": "liability_current"})
        cls.conta_deducao = Conta.create({"name": "(-) ISS (RT27)", "code": "301010998",
                                          "account_type": "income"})
        cls.iss = cls._imposto("ISS 3% (RT27)", 3.0, "iss", incluido=True,
                               pernas=((100, cls.conta_iss), (-100, cls.conta_deducao)))
        cls.pis_ret = cls._imposto("PIS retido (RT27)", -0.65, "pis_ret")
        cls.cofins_ret = cls._imposto("COFINS retida (RT27)", -3.0, "cofins_ret")
        cls.csll_ret = cls._imposto("CSLL retida (RT27)", -1.0, "csll_ret")
        cls.irrf_ret = cls._imposto("IRRF retido (RT27)", -1.5, "irrf_ret")
        cls.retencoes = cls.pis_ret | cls.cofins_ret | cls.csll_ret | cls.irrf_ret

    @classmethod
    def _cidade_com_ibge(cls):
        """O município da base (com l10n_br) ou um criado — a base de teste não traz IBGE."""
        City = cls.env["res.city"]
        if cls.sc:
            for c in City.search([("state_id", "=", cls.sc.id), ("ibge_code", "!=", False)]):
                return c
        return City.create({"name": "Morro da Fumaça", "ibge_code": "4211207",
                            "state_id": cls.sc.id, "country_id": cls.sc.country_id.id})

    @classmethod
    def _imposto(cls, nome, percentual, tributo, tipo="percent", incluido=False, pernas=None):
        vals = {
            "name": nome, "amount": percentual, "amount_type": tipo, "type_tax_use": "sale",
            "company_id": cls.empresa.id, "gz_nfse_tributo": tributo,
            "price_include_override": "tax_included" if incluido else "tax_excluded",
            "include_base_amount": incluido,
        }
        if pernas:
            linhas = [(5, 0, 0), (0, 0, {"repartition_type": "base"})] + [
                (0, 0, {"repartition_type": "tax", "factor_percent": fator,
                        "account_id": conta.id}) for fator, conta in pernas]
            vals["invoice_repartition_line_ids"] = linhas
            vals["refund_repartition_line_ids"] = [l if l[0] == 5 else (0, 0, dict(l[2]))
                                                   for l in linhas]
        return cls.env["account.tax"].create(vals)

    def _fatura(self, valor=29494.19, impostos=None, data=date(2026, 12, 10), perfil=True,
                linhas=None, **extra):
        impostos = (self.iss | self.retencoes) if impostos is None else impostos
        vals = {
            "move_type": "out_invoice", "partner_id": self.cliente.id,
            "journal_id": self.diario.id, "invoice_date": data,
            "invoice_line_ids": linhas or [(0, 0, {
                "product_id": self.produto.id, "name": "[RECN] Administração de convênio",
                "quantity": 1, "price_unit": valor, "tax_ids": [(6, 0, impostos.ids)]})],
        }
        if perfil:
            vals["l10n_br_fiscal_profile_id"] = self.perfil.id
        vals.update(extra)
        return self.Move.create(vals)


class Rt27Botao(Rt27Comum):
    """Base do grupo B (E8–E12): a mesma empresa "como a GPR", com a vigência 2027 ativa (CBS
    10,40%, como o dono vai configurar em 02/01) e as contas que já existem na produção, como o
    plano ``l10n_br`` as deixou (nome en do padrão + rótulo pt): .17 e .18 a pagar; .09/.10 a
    recuperar com os rótulos pt TROCADOS do padrão 19.0. A .19, a .20 e a .11 não existem: o
    botão cria (fase 1, contas alinhadas ao padrão). Nada de id de produção: tudo criado aqui."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.vigencia_2027 = cls.env.ref("gz_emissao_notas_focus.aliquota_ibscbs_2027")
        cls.vigencia_2027.write({"cbs": 10.40, "active": True})
        cls.classificacao = cls.env.ref("gz_emissao_notas_focus.class_trib_200029")
        cls.empresa.gz_classificacao_tributaria_id = cls.classificacao
        cls.conta_17 = cls._conta_padrao("2.01.01.09.17", "CBS Payable – Current",
                                         "CBS a pagar – corrente", "liability_current")
        cls.conta_18 = cls._conta_padrao("2.01.01.09.18", "IBS Payable – Current",
                                         "IBS a pagar – corrente", "liability_current")
        cls.conta_09 = cls._conta_padrao("1.01.02.03.09", "IS Specific to Recover - Credit",
                                         "CBS a Recuperar", "asset_current")
        cls.conta_10 = cls._conta_padrao("1.01.02.03.10", "CBS to Recover - Credit",
                                         "IBS a Recuperar", "asset_current")

    @classmethod
    def _conta_padrao(cls, codigo, nome_en, nome_pt, tipo, empresa=None):
        """Conta como a do plano ``l10n_br``: nome en + rótulo pt (se o pt estiver ativo),
        ``reconcile`` como na produção (as existentes estão marcadas)."""
        Conta = cls.env["account.account"].with_context(lang="en_US")
        if empresa:
            Conta = Conta.with_company(empresa)
        conta = Conta.create({"name": nome_en, "code": codigo, "account_type": tipo,
                              "reconcile": True,
                              **({"company_ids": [(6, 0, empresa.ids)]} if empresa else {})})
        if cls.env["res.lang"]._get_code("pt_BR"):
            conta.with_context(lang="pt_BR").name = nome_pt
        else:
            conta.name = nome_pt
        return conta

    @classmethod
    def _pt(cls, conta):
        """O rótulo pt (ou o único, sem o pt ativo)."""
        return conta.with_context(lang=cls.env["res.lang"]._get_code("pt_BR") or "en_US").name

    @classmethod
    def _ligar(cls, empresa=None):
        empresa = empresa or cls.empresa
        empresa.write({"gz_rt_ativo": True})
        return empresa

    @classmethod
    def _rt_impostos(cls, empresa=None):
        empresa = empresa or cls.empresa
        return empresa.gz_rt_tax_cbs_id | empresa.gz_rt_tax_ibs_uf_id | empresa.gz_rt_tax_ibs_mun_id

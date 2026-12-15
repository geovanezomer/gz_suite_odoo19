# -*- coding: utf-8 -*-
"""B2 (0811r) — a ferramenta `configuracao_pendente` devolve o MESMO depois da extração.

A regra saiu do gz_mcp (gateway) para os módulos donos (gz_emissao_notas_focus, gz_financeiro_br,
gz_clinica, gz_addons), somada no ponto `res.company._gz_pendencias()` do gz_base; a ferramenta só
chama o ponto. Este teste guarda, CONGELADA, a implementação de antes (cópia literal do
`mcp_configuracao.py` em 94b7be8) como oráculo e compara a saída inteira — mesmas chaves, mesma
ordem, mesmos textos — numa base real, numa empresa nova (onde quase toda verificação dispara) e
depois de provocar as verificações uma a uma.

O oráculo é só de teste: quando alguém mudar uma verificação DE PROPÓSITO, ajuste o oráculo junto
(ou apague este arquivo) — a regra continua morando no módulo dono.
"""
import json

from odoo import _
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


class _Antigo:
    """A ferramenta como era (gz_mcp 19.0.54.3.0), sem o decorador."""

    def __init__(self, env):
        self.env = env

    def gz_configuracao_pendente(self, params=None):
        """Responde 'o que falta para operar?'.

        Cada verificação nasceu de um problema real — não de uma lista
        teórica do que seria bom ter. É a diferença entre um relatório
        que a pessoa lê e um que ela aprende a ignorar.
        """
        params = params or {}

        # CONSOLIDADO: a pergunta de implantação quase nunca é sobre uma
        # empresa — é "o grupo inteiro está pronto?". Rodar cinco vezes
        # e comparar à mão é onde o item some. Aqui cada empresa é
        # verificada isoladamente e o retorno traz a quebra.
        if params.get("consolidado") or params.get("company_ids"):
            alvos = (self.env["res.company"].browse(params["company_ids"])
                     if params.get("company_ids")
                     else self.env.user.company_ids)
            por_empresa, total, impedem = [], 0, 0
            for c in alvos:
                r = self.gz_configuracao_pendente({"company_id": c.id})
                por_empresa.append(r)
                total += r["total"]
                impedem += r["impedem_operar"]
            prontas = [r["empresa"] for r in por_empresa
                       if not r["impedem_operar"]]
            return {
                "consolidado": True,
                "empresas": len(alvos),
                "total": total,
                "impedem_operar": impedem,
                "prontas_para_operar": prontas,
                "por_empresa": por_empresa,
                "resumo": _(
                    "%(p)s de %(e)s empresa(s) prontas para operar. "
                    "%(t)s pendência(s) no grupo, %(i)s impedem."
                ) % {"p": len(prontas), "e": len(alvos),
                     "t": total, "i": impedem},
            }

        empresa = (self.env["res.company"].browse(params["company_id"])
                   if params.get("company_id") else self.env.company)
        pendencias = []

        def anotar(area, o_que, onde, gravidade="impede"):
            pendencias.append({
                "area": area, "o_que": o_que,
                "onde": onde, "gravidade": gravidade,
            })

        # ── Empresa
        if not empresa.vat:
            anotar("Empresa", "CNPJ não informado",
                   "Configurações → Empresas")
        if not empresa.country_id:
            anotar("Empresa", "País não informado",
                   "Configurações → Empresas")

        if not empresa.street or not empresa.zip:
            anotar("Empresa", "Endereço incompleto — a NFS-e exige "
                   "logradouro e CEP do prestador",
                   "Configurações → Empresas")

        # ── Fiscal (emissão de NFS-e)
        #
        # Este bloco nasceu de um levantamento em que QUATRO das cinco
        # empresas não tinham token da Focus — e nada no sistema dizia
        # isso. A nota só falharia na hora de emitir, no balcão.
        Company = self.env["res.company"]
        if "l10n_br_fiscal_api_token" in Company._fields:
            if not empresa.l10n_br_fiscal_api_token:
                anotar("Fiscal",
                       "Sem token da Focus NFe — esta empresa NÃO emite "
                       "nota. O token é por CNPJ, pegue no painel da "
                       "Focus",
                       "Configurações → Empresas → Token API Focus NFe")
            # 26/09/2026: a pergunta certa é "o aviso está REGISTRADO na
            # Focus?", e não "existe token?". O token sozinho não fazia a
            # Focus avisar, e o campo nem aparecia em tela nenhuma.
            registrado = getattr(empresa.sudo(), "l10n_br_focus_gatilho_id",
                                 None)
            if not registrado:
                anotar("Fiscal",
                       "Aviso da Focus não registrado — a nota é emitida, "
                       "mas a autorização só chega pela consulta periódica, "
                       "com atraso de até um ciclo",
                       "Configurações → NF Focus → Registrar aviso na Focus "
                       "(com a empresa ativa)", "atrapalha")
        if ("l10n_br_inscricao_municipal" in Company._fields
                and not empresa.l10n_br_inscricao_municipal):
            anotar("Fiscal",
                   "Sem inscrição municipal — a maioria das prefeituras "
                   "recusa a NFS-e sem ela",
                   "Configurações → Empresas")

        # ── Contábil
        Diario = self.env["account.journal"].sudo()
        for tipo, rotulo, gravidade in (
                ("bank", "banco", "impede"),
                ("sale", "venda (faturamento)", "impede"),
                ("purchase", "compra", "impede"),
                ("cash", "caixa (dinheiro)", "atrapalha")):
            if not Diario.search_count([("company_id", "=", empresa.id),
                                        ("type", "=", tipo)]):
                anotar("Financeiro", "Nenhum diário de %s" % rotulo,
                       "Faturamento → Configuração → Diários", gravidade)

        # Diário apontando para conta ARQUIVADA.
        #
        # Aconteceu de verdade nesta base: os diários de venda e compra
        # vinham do template genérico do Odoo e apontavam para receita
        # de REVENDA DE MERCADORIAS e custo de FABRICAÇÃO PRÓPRIA —
        # contas arquivadas ao enxugar o plano. A primeira fatura
        # falharia, e a mensagem do Odoo não diria o porquê.
        mortos = Diario.search([
            ("company_id", "=", empresa.id),
            ("type", "in", ("sale", "purchase")),
        ]).filtered(
            lambda j: j.default_account_id and not j.default_account_id.active)
        for j in mortos:
            anotar("Financeiro",
                   "Diário %s aponta para conta arquivada (%s) — a "
                   "fatura vai falhar" % (
                       j.name, j.default_account_id.display_name),
                   "Faturamento → Configuração → Diários")

        # Diário SEM conta padrão (26/09/2026). A correção antiga das contas
        # arquivadas foi ESVAZIAR a conta do diário — e a verificação acima
        # só olhava conta arquivada. Sem conta padrão, toda linha lançada
        # sem produto e sem conta é recusada pelo banco.
        for j in Diario.search([
                ("company_id", "=", empresa.id),
                ("type", "in", ("sale", "purchase")),
                ("default_account_id", "=", False)]):
            anotar("Financeiro",
                   "Diário %s sem conta padrão — linha lançada sem produto "
                   "e sem conta é recusada" % j.name,
                   "Faturamento → Configuração → Diários",
                   "atrapalha")

        # Categoria de produto com conta ARQUIVADA ou SEM conta, NESTA
        # empresa (a conta da categoria é por empresa). Produto sem conta
        # própria herda a da categoria: arquivada, a fatura falha; vazia,
        # a linha fica sem conta.
        Categoria = self.env["product.category"].sudo().with_company(empresa)
        # A categoria PADRÃO (onde todo produto novo nasce) é verificada
        # mesmo sem produtos: na IÇA e na GPR ela estava sem conta e a
        # verificação calava, porque ainda não havia produto (26/09/2026).
        padrao = self.env.ref("product.product_category_all",
                              raise_if_not_found=False)
        for cat in Categoria.search([]):
            for campo, rotulo in (
                    ("property_account_income_categ_id", "receita"),
                    ("property_account_expense_categ_id", "despesa")):
                if campo not in cat._fields:
                    continue
                conta = cat[campo]
                if conta and not conta.active:
                    anotar("Financeiro",
                           "Categoria %s: conta de %s arquivada (%s) — "
                           "produto sem conta própria não fatura" % (
                               cat.complete_name, rotulo, conta.display_name),
                           "Inventário/Faturamento → Configuração → "
                           "Categorias de produtos")
                elif not conta and (cat.product_count or cat == padrao):
                    anotar("Financeiro",
                           "Categoria %s sem conta de %s, e com produtos" % (
                               cat.complete_name, rotulo),
                           "Inventário/Faturamento → Configuração → "
                           "Categorias de produtos", "atrapalha")

        Conta = self.env["account.account"].sudo()
        if not Conta.search_count([("company_ids", "in", [empresa.id]),
                                   ("account_type", "=", "asset_cash")]):
            anotar("Financeiro",
                   "Nenhuma conta de caixa/banco própria — o Odoo não "
                   "permite compartilhá-las entre empresas",
                   "Faturamento → Configuração → Plano de contas")

        # ── Faturamento: produto é o que vira linha de nota
        #
        # `gz.clinica.procedimento` EXIGE `product_id`, e a nota precisa
        # de linha. Sem produto de serviço, os dois lados travam — e a
        # verificação abaixo é a que dá o diagnóstico certo em vez de um
        # erro de campo obrigatório na tela.
        Produto = self.env["product.template"].sudo()
        servicos = Produto.search([
            ("type", "=", "service"), ("sale_ok", "=", True),
            ("company_id", "in", (empresa.id, False)),
        ])
        if not servicos:
            anotar("Faturamento",
                   "Nenhum produto de serviço — sem produto não há "
                   "linha de fatura, e sem linha não há nota",
                   "Vendas → Produtos")
        else:
            sem_receita = servicos.filtered(
                lambda p: not p.property_account_income_id
                and not p.categ_id.property_account_income_categ_id)
            if sem_receita:
                anotar("Faturamento",
                       "%s produto(s) de serviço sem conta de receita — "
                       "o lançamento cai na conta padrão do diário e a "
                       "DRE mistura tudo" % len(sem_receita),
                       "Vendas → Produtos → Contabilidade", "atrapalha")
            sem_imposto = servicos.filtered(lambda p: not p.taxes_id)
            if sem_imposto:
                anotar("Faturamento",
                       "%s produto(s) de serviço sem imposto de venda — "
                       "a nota sai sem destaque" % len(sem_imposto),
                       "Vendas → Produtos → Geral", "atrapalha")

        Imposto = self.env["account.tax"].sudo()
        impostos_venda = Imposto.search([
            ("company_id", "=", empresa.id), ("type_tax_use", "=", "sale"),
        ])
        if not impostos_venda:
            anotar("Fiscal", "Nenhum imposto de venda configurado",
                   "Faturamento → Configuração → Impostos")
        else:
            sem_conta = impostos_venda.filtered(
                lambda t: t.amount and not any(
                    l.account_id for l in t.invoice_repartition_line_ids
                    if l.repartition_type == "tax"))
            if sem_conta:
                anotar("Fiscal",
                       "%s imposto(s) com alíquota mas SEM conta de "
                       "recolhimento — o Odoo calcula o valor e não "
                       "sabe onde lançar" % len(sem_conta),
                       "Faturamento → Configuração → Impostos → "
                       "Distribuição")

        # ── Clínica
        if "gz.clinica.procedimento" in self.env:
            Proc = self.env["gz.clinica.procedimento"].sudo()
            # SEM filtro de empresa, de propósito: o procedimento é
            # CATÁLOGO COMPARTILHADO — não tem `company_id`. A versão
            # anterior filtrava por ele e a ferramenta inteira morria
            # com "Invalid field gz.clinica.procedimento.company_id",
            # justamente na hora em que serve para algo: a implantação.
            sem_produto = Proc.search_count([
                ("product_id", "=", False),
            ])
            if sem_produto:
                anotar("Clínica",
                       "%s procedimento(s) sem produto — não faturam"
                       % sem_produto,
                       "Clínica → Configuração → Procedimentos")
            if not Proc.search_count([]):
                anotar("Clínica", "Nenhum procedimento cadastrado",
                       "Clínica → Configuração → Procedimentos")

        if "gz.clinica.especialidade" in self.env:
            if not self.env["gz.clinica.especialidade"].sudo().search_count([]):
                anotar("Clínica", "Nenhuma especialidade cadastrada",
                       "Clínica → Configuração → Especialidades",
                       "atrapalha")

        # ── Profissionais
        Emp = self.env["hr.employee"].sudo()
        if not Emp.search_count([("is_profissional_saude", "=", True)]):
            anotar("Profissionais", "Nenhum profissional de saúde",
                   "Funcionários")
        pj_sem_empresa = Emp.search_count([
            ("gz_vinculo", "=", "pj"),
            ("gz_pj_partner_id", "=", False),
        ]) if "gz_vinculo" in Emp._fields else 0
        if pj_sem_empresa:
            anotar("Profissionais",
                   "%s profissional(is) PJ sem empresa — a comissão "
                   "apura mas não há para quem pagar" % pj_sem_empresa,
                   "Funcionários → aba Trabalho")

        # ── Comissão
        if "commission" in self.env:
            if not self.env["commission"].sudo().search_count([]):
                anotar("Comissão", "Nenhum tipo de comissão",
                       "Faturamento → Comissões → Configuração",
                       "atrapalha")
            agentes = self.env["res.partner"].sudo().search_count(
                [("agent", "=", True)])
            if not agentes:
                anotar("Comissão", "Nenhum representante marcado",
                       "Faturamento → Comissões → Representantes",
                       "atrapalha")

        # ── Programa de indicação
        if "gz_referral_ativo" in self.env["res.company"]._fields:
            if empresa.gz_referral_ativo:
                Recompensa = self.env["gz.clinica.recompensa"].sudo()
                if not Recompensa.search_count([]):
                    anotar("Indicações",
                           "Programa ligado e catálogo de recompensas "
                           "VAZIO — o paciente não tem o que trocar",
                           "Clínica → Configuração → Catálogo")

        impedem = [p for p in pendencias if p["gravidade"] == "impede"]
        atrapalham = [p for p in pendencias if p["gravidade"] != "impede"]
        return {
            "empresa": empresa.display_name,
            "total": len(pendencias),
            "impedem_operar": len(impedem),
            # Separadas na resposta, e não só marcadas: lista corrida de
            # quinze itens com um campo `gravidade` no meio é lista que
            # se lê na diagonal. O que impede precisa estar sozinho.
            "impedem": impedem,
            "atrapalham": atrapalham,
            "pendencias": pendencias,
            "resumo": (
                _("Nada pendente — a base está configurada.")
                if not pendencias else
                _("%(t)s pendência(s), %(i)s impedem operar.")
                % {"t": len(pendencias), "i": len(impedem)}
            ),
        }



@tagged("post_install", "-at_install", "gz_config_pendente")
class TestConfiguracaoPendenteMesmaSaida(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.tool = cls.env["ai.tool"].search(
            [("name", "=", "configuracao_pendente")], limit=1)

    def _comparar(self, params):
        antes = _Antigo(self.env).gz_configuracao_pendente(dict(params))
        depois = self.tool.gz_configuracao_pendente(dict(params))
        # json.dumps sem sort_keys: a ORDEM das chaves e das pendências conta.
        self.assertEqual(
            json.dumps(depois, ensure_ascii=False, default=str, indent=1),
            json.dumps(antes, ensure_ascii=False, default=str, indent=1))
        return depois

    def test_mesma_saida_na_empresa_ativa(self):
        self._comparar({"company_id": self.company.id})
        self._comparar({})

    def test_mesma_saida_no_consolidado(self):
        self._comparar({"consolidado": True})
        self._comparar({"company_ids": [self.company.id]})

    def test_mesma_saida_numa_empresa_nova(self):
        """Empresa sem nada configurado: quase toda verificação dispara."""
        nova = self.env["res.company"].create({"name": "Unidade nova (teste B2)"})
        self.env.user.company_ids |= nova
        res = self._comparar({"company_id": nova.id})
        self.assertTrue(res["impedem_operar"], "empresa vazia tem de ter o que impede")
        self._comparar({"consolidado": True})

    def test_mesma_saida_com_as_verificacoes_provocadas(self):
        c = self.company.sudo()
        c.write({"vat": False, "street": False, "l10n_br_fiscal_api_token": False,
                 "l10n_br_focus_gatilho_id": False, "l10n_br_inscricao_municipal": False})
        diario = self.env["account.journal"].create({
            "name": "Compras sem conta (B2)", "code": "CB2X",
            "type": "purchase", "company_id": self.company.id})
        diario.default_account_id = False
        conta = self.env["account.account"].create({
            "name": "Receita arquivada (B2)", "code": "9.99.98.01",
            "account_type": "income", "company_ids": [(6, 0, [self.company.id])]})
        self.env["product.category"].with_company(self.company).create(
            {"name": "Categoria morta (B2)", "property_account_income_categ_id": conta.id})
        conta.active = False
        grupo = self.env["account.tax.group"].sudo().create(
            {"name": "Grupo B2", "company_id": self.company.id})
        self.env["account.tax"].sudo().create({
            "name": "Imposto B2 sem conta", "amount": 5.0, "amount_type": "percent",
            "type_tax_use": "sale", "company_id": self.company.id, "tax_group_id": grupo.id})
        self.env["product.template"].sudo().create(
            {"name": "Serviço B2 sem imposto", "type": "service", "sale_ok": True, "taxes_id": False})
        if "gz.clinica.procedimento" in self.env:
            self.env["gz.clinica.procedimento"].sudo().search([]).write({"active": False})
        if "gz_referral_ativo" in self.env["res.company"]._fields:
            c.gz_referral_ativo = True
            self.env["gz.clinica.recompensa"].sudo().search([]).unlink()
        pj = self.env.ref("gz_addons.contract_type_pj", raise_if_not_found=False)
        if pj:
            self.env["hr.employee"].sudo().create({
                "name": "PJ sem empresa (B2)", "contract_type_id": pj.id,
                "company_id": self.company.id})
        res = self._comparar({"company_id": self.company.id})
        textos = " ".join(p["o_que"] for p in res["pendencias"])
        for trecho in ("CNPJ", "Focus", "Compras sem conta (B2)", "Categoria morta (B2)",
                       "conta de recolhimento"):
            self.assertIn(trecho, textos)
        self._comparar({"consolidado": True})


@tagged("post_install", "-at_install", "gz_config_pendente")
class TestConfiguracaoPendenteChamaOPonto(TransactionCase):
    """O gz_mcp é só gateway: a ferramenta lê o ponto `res.company._gz_pendencias()` (o mesmo
    da tela) e não guarda regra própria."""

    def test_a_ferramenta_le_o_ponto_da_empresa(self):
        from unittest.mock import patch
        falso = [{"chave": "x.y", "area": "Teste", "texto": "Item só do ponto",
                  "onde": "Lugar → Certo", "gravidade": "atrapalha", "acao": None,
                  "sequencia": 1}]
        tool = self.env["ai.tool"].search([("name", "=", "configuracao_pendente")], limit=1)
        with patch.object(self.env.registry["res.company"], "_gz_pendencias",
                          lambda rec: list(falso)):
            res = tool.gz_configuracao_pendente({"company_id": self.env.company.id})
        self.assertEqual(res["pendencias"], [{"area": "Teste", "o_que": "Item só do ponto",
                                              "onde": "Lugar → Certo",
                                              "gravidade": "atrapalha"}])
        self.assertEqual(res["impedem_operar"], 0)

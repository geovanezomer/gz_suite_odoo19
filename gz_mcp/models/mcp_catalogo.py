# -*- coding: utf-8 -*-
"""Catálogo: produto de serviço e vínculo com procedimento clínico.

**Por que estas ferramentas existem.** Um levantamento da base mostrou
ZERO produtos de serviço nas cinco empresas — e sem produto não há
linha de fatura, sem linha não há nota. Ao mesmo tempo,
`gz.clinica.procedimento` EXIGE `product_id` (o `valor` é um related de
`list_price`), então cadastrar procedimento esbarra na mesma falta.

Dava para usar `create_record` genérico. Não daria certo: produto de
clínica precisa de conta de receita, imposto da empresa e categoria —
e errar qualquer um só aparece no balancete do mês seguinte.
"""
import logging

from odoo import _, models
from odoo.exceptions import UserError

from .ai_tool_core import gz_mcp_tool

_logger = logging.getLogger(__name__)


class AiToolCatalogo(models.Model):
    _inherit = "ai.tool"

    # ------------------------------------------------------------------
    @gz_mcp_tool("produto_criar")
    def _gz_produto_criar(self, params):
        """Cria produto de SERVIÇO pronto para faturar e emitir NFS-e.

        Preenche o que o `create_record` genérico deixaria em branco:

        * `type=service` — produto estocável numa clínica é erro de
          cadastro que trava a fatura pedindo movimento de estoque;
        * conta de receita, da categoria ou explícita;
        * imposto de venda da empresa — sem ele a nota sai sem destaque;
        * `taxes_id` filtrado por `company_id`: imposto de outra empresa
          no produto faz o Odoo recusar a fatura.
        """
        Produto = self._gz_env("product.template", "create")
        empresa = self._gz_company()

        nome = (params.get("nome") or "").strip()
        if not nome:
            raise UserError(_("Informe o nome do produto."))

        preco = float(params.get("preco") or 0.0)

        vals = {
            "name": nome,
            "type": "service",
            "sale_ok": True,
            "purchase_ok": bool(params.get("comprar")),
            "list_price": preco,
            "invoice_policy": "order",
        }
        if params.get("codigo"):
            vals["default_code"] = params["codigo"]
        if params.get("descricao"):
            vals["description_sale"] = params["descricao"]

        # Categoria: agrupa a regra de comissão e traz a conta padrão.
        if params.get("categoria_id"):
            vals["categ_id"] = int(params["categoria_id"])

        # Conta de receita explícita vence a da categoria.
        if params.get("conta_receita_id"):
            vals["property_account_income_id"] = int(
                params["conta_receita_id"])

        # Imposto: sem indicação, usa os de venda ATIVOS da empresa.
        if params.get("imposto_ids"):
            impostos = [int(i) for i in params["imposto_ids"]]
        else:
            impostos = self._gz_env("account.tax", "read").search([
                ("company_id", "=", empresa.id),
                ("type_tax_use", "=", "sale"),
                ("active", "=", True),
            ]).ids
        if impostos:
            vals["taxes_id"] = [(6, 0, impostos)]

        produto = Produto.with_company(empresa).create(vals)

        avisos = []
        if not impostos:
            avisos.append(_(
                "Nenhum imposto de venda ativo em %s — a nota sairá sem "
                "destaque.") % empresa.name)
        if not (produto.property_account_income_id
                or produto.categ_id.property_account_income_categ_id):
            avisos.append(_(
                "Sem conta de receita: o lançamento vai cair na conta "
                "padrão do diário e a DRE mistura tudo."))

        return {
            "sucesso": True,
            "product_template_id": produto.id,
            "product_id": produto.product_variant_id.id,
            "nome": produto.name,
            "preco": float(produto.list_price),
            "empresa": empresa.name,
            "impostos": produto.taxes_id.mapped("name"),
            "conta_receita": (
                produto.property_account_income_id.display_name
                or produto.categ_id.property_account_income_categ_id
                .display_name or ""),
            "avisos": avisos,
        }

    # ------------------------------------------------------------------
    @gz_mcp_tool("procedimento_vincular")
    def _gz_procedimento_vincular(self, params):
        """Liga um procedimento clínico a um produto — criando-o se preciso.

        O procedimento é CATÁLOGO COMPARTILHADO: não tem `company_id`.
        O produto é que carrega preço, conta e imposto, e é por empresa
        quando se define conta ou imposto próprios.

        Com `criar_produto=true`, cria o produto com o nome do
        procedimento e o preço informado, e já vincula — que é o caminho
        de quem está cadastrando a tabela pela primeira vez.
        """
        if "gz.clinica.procedimento" not in self.env:
            raise UserError(_("O módulo clínico não está instalado."))

        Proc = self._gz_env("gz.clinica.procedimento", "update")
        proc = Proc.browse(int(params["procedimento_id"])).exists()
        if not proc:
            raise UserError(_("Procedimento não encontrado."))

        if params.get("product_id"):
            produto_id = int(params["product_id"])
        elif params.get("criar_produto"):
            criado = self._gz_produto_criar({
                "nome": params.get("nome") or proc.name,
                "preco": params.get("preco"),
                "categoria_id": params.get("categoria_id"),
                "conta_receita_id": params.get("conta_receita_id"),
                "codigo": params.get("codigo") or proc.codigo_tuss,
                "descricao": proc.descricao,
            })
            produto_id = criado["product_id"]
        else:
            raise UserError(_(
                "Informe product_id de um produto existente, ou "
                "criar_produto=true para criar um novo."))

        proc.sudo().product_id = produto_id
        return {
            "sucesso": True,
            "procedimento_id": proc.id,
            "procedimento": proc.name,
            "product_id": produto_id,
            "produto": proc.product_id.display_name,
            "preco": float(proc.valor or 0.0),
            "mensagem": _("Procedimento vinculado. O preço passa a vir "
                          "do produto."),
        }

    # ------------------------------------------------------------------
    @gz_mcp_tool("produtos_conferir")
    def _gz_produtos_conferir(self, params):
        """O que impede um produto de virar nota fiscal.

        Três defeitos, em ordem de consequência:

        1. **sem conta de receita** — o lançamento cai na conta padrão
           do diário e a DRE mistura tudo;
        2. **sem imposto de venda** — a nota sai sem destaque;
        3. **imposto de OUTRA empresa** — o Odoo recusa a fatura, e a
           mensagem não diz o motivo.

        E, do lado clínico, quais procedimentos ainda não têm produto.
        """
        empresa = self._gz_company()
        Produto = self._gz_env("product.template", "read")

        produtos = Produto.search([
            ("type", "=", "service"),
            ("sale_ok", "=", True),
            ("company_id", "in", (empresa.id, False)),
        ])

        sem_conta, sem_imposto, imposto_alheio = [], [], []
        for p in produtos:
            if not (p.property_account_income_id
                    or p.categ_id.property_account_income_categ_id):
                sem_conta.append({"id": p.id, "nome": p.name})
            if not p.taxes_id:
                sem_imposto.append({"id": p.id, "nome": p.name})
            else:
                alheios = p.taxes_id.filtered(
                    lambda t: t.company_id and t.company_id != empresa)
                if alheios:
                    imposto_alheio.append({
                        "id": p.id, "nome": p.name,
                        "impostos": alheios.mapped("name"),
                        "de": alheios.mapped("company_id.name"),
                    })

        resultado = {
            "sucesso": True,
            "empresa": empresa.name,
            "produtos_de_servico": len(produtos),
            "sem_conta_de_receita": sem_conta,
            "sem_imposto_de_venda": sem_imposto,
            "com_imposto_de_outra_empresa": imposto_alheio,
        }

        if "gz.clinica.procedimento" in self.env:
            Proc = self._gz_env("gz.clinica.procedimento", "read")
            # SEM filtro de empresa: procedimento é catálogo compartilhado.
            orfaos = Proc.search([("product_id", "=", False)])
            resultado["procedimentos_sem_produto"] = [
                {"id": p.id, "nome": p.name} for p in orfaos[:50]]
            resultado["total_procedimentos_sem_produto"] = len(orfaos)

        problemas = (len(sem_conta) + len(sem_imposto)
                     + len(imposto_alheio)
                     + resultado.get("total_procedimentos_sem_produto", 0))
        resultado["problemas"] = problemas
        resultado["resumo"] = (
            _("%s produto(s) de serviço, nenhum problema.") % len(produtos)
            if not problemas else
            _("%s produto(s) de serviço e %s pendência(s) a resolver "
              "antes de faturar.") % (len(produtos), problemas))
        return resultado

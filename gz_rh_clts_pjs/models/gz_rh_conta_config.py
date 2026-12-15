# -*- coding: utf-8 -*-
"""Contas contábeis da folha — configuração simplificada.

Duas contas bastam para o dia a dia:
  1. Salário líquido CLT → onde cai a fatura do funcionário
  2. Serviços PJ → onde cai a fatura do prestador (nota recebida)

As demais contas (INSS, FGTS, IRRF) vêm pelas GUIAS, que já têm
caminho próprio no MCP (guia_lancar) e não passam por aqui.

Benefícios (VT, VR, alimentação) têm suas próprias contas, que
o administrador pode configurar aqui se quiser separar na DRE.
Sem configuração, usam a mesma conta de salários.
"""
import logging
from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)

_FINALIDADES = [
    ("salario_liquido", "Salário líquido CLT"),
    ("servico_pj", "Serviços PJ (terceirizados)"),
    ("vale_transporte", "Vale-transporte (empresa)"),
    ("vale_refeicao", "Vale-refeição / Alimentação"),
    ("ferias", "Férias e 1/3 constitucional"),
    ("decimo_terceiro", "13º salário"),
    ("outros_gastos_pessoal", "Outros gastos com pessoal"),
    ("irrf_retido_pj", "IRRF retido PJ"),
    ("iss_retido_pj", "ISS retido PJ"),
    ("inss_retido_pj", "INSS retido PJ"),
    ("pis_cofins_csll_pj", "PIS/COFINS/CSLL retido PJ"),
    # ── FOLHA CLT: rubrica → conta (20/09/2026) ───────────────────
    #
    # Até aqui todos os descontos da folha caíam na conta de
    # SALÁRIOS, a crédito. O raciocínio original está no comentário
    # do `action_gz_gerar_titulo`: evitar dupla contagem quando a
    # guia chegasse.
    #
    # O risco era real, mas a solução errava o alvo. Retenção do
    # empregado não reduz despesa — é obrigação da empresa perante
    # terceiro. Creditando a despesa, a conta 833 ficava
    # subavaliada e o passivo previdenciário não existia no balanço.
    #
    # A cadeia correta, verificada no `guia_lancar` do gz_mcp:
    #   folha  CREDITA 479 (cria a obrigação)
    #   guia   DEBITA  479 (baixa a obrigação ao recolher)
    # O `guia_lancar` usa `in_receipt` com valor positivo, que
    # DEBITA. Não há dupla contagem.
    ("salario_bruto", "Folha: proventos (salário, HE, DSR, adicional)"),
    ("bonus_gratificacao", "Folha: bônus e gratificações"),
    ("inss_retido_clt", "Folha: INSS retido do empregado"),
    ("irrf_retido_clt", "Folha: IRRF retido do empregado"),
    ("consignado_clt", "Folha: consignado, sindical e vales"),
    ("fgts_despesa", "Folha: FGTS — despesa (encargo patronal)"),
    ("fgts_recolher", "Folha: FGTS a recolher (passivo)"),
    # A conta a pagar DO EMPREGADO. O `in_invoice` usa a conta do
    # parceiro, e o contato herdava a de fornecedor — por isso o
    # líquido creditava 486. Precisa ser `liability_payable` e
    # conciliável, senão o core recusa a contrapartida.
    ("salario_a_pagar", "Folha: salários a pagar (conta do empregado)"),
]


class GzRhContaConfig(models.Model):
    _name = "gz.rh.conta.config"
    _description = "Contas contábeis da folha"
    _order = "sequence, finalidade"
    _rec_name = "display_name"

    finalidade = fields.Selection(
        _FINALIDADES, string="Finalidade", required=True, index=True)
    account_id = fields.Many2one(
        "account.account", string="Conta contábil", required=True)
    sequence = fields.Integer(default=10)
    display_name = fields.Char(compute="_compute_display_name")

    _finalidade_unica = models.Constraint(
        "unique(finalidade)",
        "Já existe configuração para esta finalidade.",
    )

    @api.depends("finalidade")
    def _compute_display_name(self):
        mapa = dict(_FINALIDADES)
        for r in self:
            r.display_name = mapa.get(r.finalidade, r.finalidade or "?")

    @api.model
    def gz_conta_da_finalidade(self, finalidade, reserva=True):
        """Devolve a conta configurada. Reserva: salario_liquido.

        `reserva=False` para finalidades que NÃO são despesa (26/09/2026):
        "salário a pagar" caía na reserva — uma conta de DESPESA — e o
        título da folha a gravava como conta a pagar do empregado."""
        config = self.sudo().search([
            ("finalidade", "=", finalidade)], limit=1)
        if config:
            return config.account_id
        if not reserva:
            return False
        # Fallback: se não tem config específica, usa salário
        if finalidade != "salario_liquido":
            config = self.sudo().search([
                ("finalidade", "=", "salario_liquido")], limit=1)
            return config.account_id if config else False
        return False

    @api.model
    def gz_conta_do_tipo_contrato(self, employee):
        """CLT → salario_liquido, PJ → servico_pj."""
        _logger.warning("método marcado para remoção chamado: %s.%s por uid %s", self._name, "gz_conta_do_tipo_contrato", self.env.uid)
        vinculo = getattr(employee, "gz_vinculo", "clt")
        if vinculo == "pj":
            return self.gz_conta_da_finalidade("servico_pj")
        return self.gz_conta_da_finalidade("salario_liquido")

    @api.model
    def _gz_semear_contas(self):
        """Carga inicial. Idempotente."""
        MAPA = {
            "salario_liquido": "3.01.01.07.01.02",
            "servico_pj": "3.01.01.07.01.04",
            "vale_transporte": "3.01.01.07.01.03",
            "vale_refeicao": "3.01.01.07.01.13",
            "ferias": "3.01.01.07.01.26",
            "decimo_terceiro": "3.01.01.07.01.27",
            "outros_gastos_pessoal": "3.01.01.07.01.03",
            "irrf_retido_pj": "3.01.01.07.01.16",
            "iss_retido_pj": "3.01.01.07.01.16",
            "inss_retido_pj": "3.01.01.07.01.05",
            "pis_cofins_csll_pj": "3.01.01.07.01.16",
        }
        Conta = self.env["account.account"].sudo()
        criados = 0
        seq = 10
        for finalidade, _rotulo in _FINALIDADES:
            if self.sudo().search_count([
                    ("finalidade", "=", finalidade)]):
                seq += 10
                continue
            codigo = MAPA.get(finalidade)
            conta = Conta.search([("code", "=", codigo)], limit=1)
            if not conta:
                seq += 10
                continue
            self.sudo().create({
                "finalidade": finalidade,
                "account_id": conta.id,
                "sequence": seq,
            })
            criados += 1
            seq += 10

        import logging
        logging.getLogger(__name__).info(
            "GZ RH contas: %s configuração(ões) criada(s).", criados)

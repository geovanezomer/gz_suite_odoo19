# -*- coding: utf-8 -*-
"""Campos brasileiros no funcionário.

O QUE NÃO ESTÁ AQUI, E POR QUÊ
==============================
Salário, cargo, tipo de contrato, admissão e jornada. Tudo isso o Odoo
19 já traz dentro do funcionário — `contract_wage`, `job_id`,
`contract_type_id`, `contract_date_start`, `resource_calendar_id`.

Duplicar produziria duas verdades sobre o mesmo fato, e a pior parte é
que ninguém saberia qual está certa quando divergissem.

O QUE ESTÁ
==========
O que o Brasil exige e o Odoo não tem: documentos do eSocial,
dependentes que afetam INSS e IRRF, adicionais de insalubridade e
periculosidade, e os benefícios que descontam em folha.
"""
import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)


class HrEmployee(models.Model):
    _inherit = "hr.employee"

    # Tradução do rótulo nativo que aparece em inglês.
    # O campo é do módulo `hr`; alterar o `string` aqui é mais seguro
    # que xpath, porque o xpath depende da estrutura da view e a
    # tradução depende do pacote de idioma estar completo.
    # Traduzido: o rótulo nativo "Pay Category" confundia.
    # NÃO usar groups="base.group_no_one" — esconde do fields_get
    # mas a view nativa ainda referencia, e o JS crasheia.
    structure_type_id = fields.Many2one(string="Categoria salarial")

    # ---- Documentos ---------------------------------------------------
    gz_pis = fields.Char(
        string="PIS/PASEP", size=14, tracking=True,
        help="Obrigatório para eSocial e FGTS. Onze dígitos.", groups="hr.group_hr_user")
    gz_ctps = fields.Char(string="CTPS", help="Número e série.", groups="hr.group_hr_user")
    gz_ctps_uf = fields.Char(string="UF da CTPS", size=2, groups="hr.group_hr_user")

    gz_cbo = fields.Char(
        string="CBO", size=10,
        help="Classificação Brasileira de Ocupações. Ex: 2251-25 "
             "(Médico clínico). Obrigatório para eSocial e CAGED.", groups="hr.group_hr_user")

    gz_categoria_esocial = fields.Selection(
        [("101", "101 — Empregado geral"),
         ("102", "102 — Empregado doméstico"),
         ("103", "103 — Trabalhador rural"),
         ("104", "104 — Empregado aprendiz"),
         ("105", "105 — Empregado com deficiência"),
         ("721", "721 — Diretor não empregado com FGTS"),
         ("722", "722 — Diretor não empregado sem FGTS"),
         ("731", "731 — Cooperado"),
         ("771", "771 — Contribuinte individual"),
         ("781", "781 — Membro de conselho")],
        string="Categoria eSocial",
        help="Define como o trabalhador é declarado. Errar aqui gera "
             "inconsistência no eSocial que só aparece no fechamento.", groups="hr.group_hr_user")

    # ---- Dependentes ---------------------------------------------------
    #
    # Dois números DIFERENTES, e é por isso que são dois campos.
    #
    # Dependente de IR reduz a base do imposto de renda. Dependente de
    # salário-família é filho até 14 anos, com regra e valor próprios.
    # A mesma pessoa pode contar num e não no outro — filho de 16 anos
    # é dependente de IR e não gera salário-família.
    gz_dependentes_ir = fields.Integer(
        string="Dependentes de IR",
        help="Reduzem a base do imposto de renda.", groups="hr.group_hr_user")
    gz_dependentes_sf = fields.Integer(
        string="Dependentes de salário-família",
        help="Filhos até 14 anos, ou inválidos de qualquer idade. "
             "Regra e valor diferentes do dependente de IR.", groups="hr.group_hr_user")

    # ---- Adicionais ----------------------------------------------------
    gz_insalubridade = fields.Selection(
        [("0", "Não há"), ("10", "10% — grau mínimo"),
         ("20", "20% — grau médio"), ("40", "40% — grau máximo")],
        string="Insalubridade", default="0",
        help="Comum em clínica: contato com agentes biológicos. O "
             "percentual incide sobre o salário mínimo, não sobre o "
             "salário do funcionário — engano frequente.", groups="hr.group_hr_user")
    gz_periculosidade = fields.Boolean(
        string="Periculosidade (30%)",
        help="Incide sobre o salário-base. Insalubridade e "
             "periculosidade NÃO se acumulam: o trabalhador escolhe a "
             "mais vantajosa.", groups="hr.group_hr_user")

    # ---- Benefícios que descontam --------------------------------------
    gz_vale_transporte = fields.Boolean(string="Recebe vale-transporte", groups="hr.group_hr_user")
    gz_vt_valor = fields.Monetary(
        string="Valor do VT", currency_field="gz_currency_id",
        help="O desconto é o menor entre 6% do salário e o custo real.", groups="hr.group_hr_user")
    gz_vale_refeicao = fields.Boolean(string="Recebe vale-refeição", groups="hr.group_hr_user")
    gz_vr_valor = fields.Monetary(
        string="Valor do VR", currency_field="gz_currency_id", groups="hr.group_hr_user")
    gz_valor_extra = fields.Monetary(
        string="Valor extra",
        help="Soma ao líquido sem desconto. Ajuda de custo, "
             "gratificação pontual, bônus informal.", groups="hr.group_hr_user")
    gz_vr_desconto = fields.Monetary(
        string="Desconto do VR", currency_field="gz_currency_id",
        help="A parte que o funcionário paga.", groups="hr.group_hr_user")

    # ---- Dados bancários para pagamento --------------------------
    # O nativo `bank_account_ids` usa `res.partner.bank` com widget
    # complexo. Para uma clínica de 5 funcionários, campos diretos
    # são mais práticos — e cobrem PIX, que o nativo não tem.
    gz_banco_nome = fields.Char(
        string="Banco",
        help="Nome do banco. Ex: Santander, Bradesco, Inter.", groups="hr.group_hr_user")
    gz_banco_codigo = fields.Char(
        string="Número do banco", size=5,
        help="Código do banco. Ex: 033 (Santander), 237 (Bradesco).", groups="hr.group_hr_user")
    gz_agencia = fields.Char(
        string="Agência", size=10, groups="hr.group_hr_user")
    gz_conta = fields.Char(
        string="Conta", size=20,
        help="Número com dígito. Ex: 12345-6.", groups="hr.group_hr_user")
    gz_pix = fields.Char(
        string="Chave PIX",
        help="CPF, e-mail, telefone ou chave aleatória.", groups="hr.group_hr_user")

    # Rótulo próprio: sem `string`, o related herda "Currency" do
    # campo original — e o Odoo avisa que dois campos do mesmo modelo
    # têm o mesmo rótulo. Era o `company_currency_id` que veio na
    # fusão dos dois módulos, agora removido.
    gz_currency_id = fields.Many2one(
        related="company_id.currency_id", readonly=True,
        string="Moeda da empresa")

    # ==================================================================
    # REPASSE A PJ — vindo do antigo gz_repasse_pj
    # ==================================================================
    #
    # Unido porque os dois módulos herdavam o MESMO formulário de
    # funcionário com a mesma âncora `//notebook`. Dois módulos
    # disputando a mesma âncora fazem a ordem das abas depender da
    # ordem de carga — e ninguém percebe até a tela mudar sozinha.


    gz_modelo_repasse = fields.Selection(
        [("mensal", "Valor fixo mensal"),
         ("mensal_beneficio", "Mensal + benefício"),
         ("fixo", "Por atendimento"),
         ("fixo_variavel", "Por turno + por atendimento")],
        string="Modelo de repasse",
        help="MENSAL: valor fechado, não depende de produção. É o caso "
             "de quem presta serviço à empresa e não à agenda — "
             "financeiro, contabilidade, TI.\n\n"
             "MENSAL + BENEFÍCIO: o fixo mais uma parcela de natureza "
             "diferente — aluguel de veículo, ajuda de custo. Separada "
             "porque pode ter tratamento fiscal próprio.\n\n"
             "POR ATENDIMENTO: paga o que aconteceu, e a clínica limita "
             "a exposição pelo número de vagas que abre.\n\n"
             "POR TURNO + ATENDIMENTO: paga também a disponibilidade, "
             "mesmo que o turno tenha rendido pouco.", groups="hr.group_hr_user")

    # Os quatro valores. Cada modelo usa os seus; a view esconde o
    # resto para ninguém preencher onde não conta.
    gz_valor_mensal = fields.Monetary(
        string="Valor mensal",
        currency_field="gz_currency_id",
        help="Valor fechado do mês, independente de produção.", groups="hr.group_hr_user")
    gz_valor_beneficio = fields.Monetary(
        string="Valor do benefício",
        currency_field="gz_currency_id",
        help="A parcela de natureza diferente do serviço — aluguel de "
             "veículo, ajuda de custo. Vira LINHA PRÓPRIA na fatura, e "
             "não soma no serviço: a natureza é outra, e misturar "
             "esconde do resultado o que é benefício.", groups="hr.group_hr_user")
    gz_descricao_beneficio = fields.Char(
        string="A que se refere o benefício",
        help="'Aluguel de veículo', 'ajuda de custo de combustível'. "
             "Vai na linha da fatura — sem isso, daqui a seis meses "
             "ninguém sabe o que era.", groups="hr.group_hr_user")
    gz_valor_consulta = fields.Monetary(
        string="Valor por atendimento",
        currency_field="gz_currency_id", groups="hr.group_hr_user")
    gz_valor_turno = fields.Monetary(
        string="Valor por turno",
        currency_field="gz_currency_id",
        help="Só no modelo por turno + atendimento.", groups="hr.group_hr_user")

    gz_produto_repasse_id = fields.Many2one(
        "product.product", string="Serviço da fatura de repasse",
        domain="[('type', '=', 'service')]",
        help="O produto que carrega as retenções (IRRF, PIS/COFINS/CSLL, "
             "INSS quando há cessão, ISS). Explícito porque adivinhar "
             "pelo cargo decidiria retenção de INSS por texto livre — "
             "e retenção errada é dinheiro a menos para o prestador.", groups="hr.group_hr_user")

    # Sem domínio (upgrade clínico B1, 12/10/2026). O antigo
    # `[('agent', '=', True)]` filtrava pela marca de representante da
    # comissão OCA, que o `gz_addons` só põe na PJ (`_gz_sincronizar_agente`)
    # e que sai de uso com o `gz_clinica_comissao`: a pessoa física — o
    # outro arranjo que a ajuda abaixo promete — nunca aparecia no seletor.
    gz_agente_repasse_id = fields.Many2one(
        "res.partner", string="Recebe o repasse como",
        help="Contra quem a fatura de repasse é emitida: a PJ do "
             "profissional ou ele como pessoa física.\n\n"
             "Os dois arranjos existem na clínica. Em branco: usa "
             "a PJ se houver, senão a pessoa física.", groups="hr.group_hr_user")

    gz_origem_quantidade = fields.Selection(
        [("manual", "Informe manual"),
         ("clinica", "Contar no módulo clínico"),
         ("agenda", "Contar na agenda")],
        string="Como contar", default="manual",
        help="MANUAL é o padrão: o controle hoje é planilha, e quem "
             "apura digita a quantidade conferida.\n\n"
             "As outras duas contam sozinhas quando o módulo clínico "
             "estiver em produção. A escolha é POR PROFISSIONAL — a "
             "migração acontece um a um, sem parar nada.", groups="hr.group_hr_user")



    gz_repasse_ids = fields.One2many(
        "gz.repasse", "employee_id", string="Repasses")
    gz_repasse_count = fields.Integer(compute="_compute_gz_repasse_count")

    @api.depends("gz_repasse_ids")
    def _compute_gz_repasse_count(self):
        for e in self:
            e.gz_repasse_count = len(e.gz_repasse_ids)

    @api.constrains("gz_modelo_repasse", "gz_valor_turno",
                    "gz_valor_mensal", "gz_valor_beneficio")
    def _check_modelo_repasse(self):
        """Modelo sem o valor que ele exige apura ERRADO, não vazio.

        O total sai a menos, o número parece razoável, e ninguém
        percebe — que é o pior tipo de defeito num valor a pagar.
        """
        for e in self:
            m = e.gz_modelo_repasse
            if m == "fixo_variavel" and not e.gz_valor_turno:
                raise ValidationError(_(
                    "O modelo 'por turno + atendimento' precisa do "
                    "valor do turno."))
            if m in ("mensal", "mensal_beneficio") and not e.gz_valor_mensal:
                raise ValidationError(_(
                    "O modelo mensal precisa do valor mensal."))
            if m == "mensal_beneficio" and not e.gz_valor_beneficio:
                raise ValidationError(_(
                    "O modelo 'mensal + benefício' precisa do valor do "
                    "benefício.\n\n"
                    "Se não há benefício, use 'Valor fixo mensal'."))

    def action_gz_ver_repasses(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Repasses de %s") % self.name,
            "res_model": "gz.repasse",
            "view_mode": "list,form",
            "domain": [("employee_id", "=", self.id)],
            "context": {"default_employee_id": self.id},
        }

    gz_ocorrencia_ids = fields.One2many(
        "gz.rh.ocorrencia", "employee_id", string="Ocorrências")
    gz_aso_ids = fields.One2many(
        "gz.rh.aso", "employee_id", string="ASOs")
    gz_ferias_ids = fields.One2many(
        "gz.rh.ferias", "employee_id", string="Férias")
    gz_vacina_ids = fields.One2many(
        "gz.rh.vacina", "employee_id", string="Vacinas")

    # ------------------------------------------------------------------
    @api.constrains("gz_pis")
    def _check_gz_pis(self):
        """Formato inválido bloqueia; ausência não.

        Mesma regra do CPF que já existe aqui: PIS ERRADO é erro de
        digitação e não deve entrar; PIS AUSENTE é estado normal de
        quem foi cadastrado antes de o RH ter o documento.
        """
        for e in self:
            if not e.gz_pis:
                continue
            digitos = re.sub(r"\D", "", e.gz_pis)
            if len(digitos) != 11:
                raise ValidationError(_(
                    "PIS/PASEP deve ter 11 dígitos. Informado: %s"
                ) % len(digitos))
            # Dígito verificador, peso 3-2-9-8-7-6-5-4-3-2
            pesos = [3, 2, 9, 8, 7, 6, 5, 4, 3, 2]
            soma = sum(int(d) * p for d, p in zip(digitos[:10], pesos))
            resto = soma % 11
            dv = 0 if resto < 2 else 11 - resto
            if dv != int(digitos[10]):
                raise ValidationError(_(
                    "PIS/PASEP inválido: o dígito verificador não "
                    "confere. Confira a digitação."))

    @api.constrains("gz_insalubridade", "gz_periculosidade")
    def _check_adicionais(self):
        """Os dois não se acumulam — a lei manda escolher um.

        Marcar ambos não é erro de digitação: é cálculo a mais na folha
        que ninguém contesta, porque o valor "parece" que tem os dois.
        """
        for e in self:
            if e.gz_periculosidade and e.gz_insalubridade not in ("0", False):
                raise ValidationError(_(
                    "Insalubridade e periculosidade não se acumulam.\n\n"
                    "O trabalhador escolhe a mais vantajosa "
                    "(Súmula 364 do TST). Deixe apenas uma marcada."))

    # ==================================================================
    # DESLIGAMENTO + FÉRIAS AUTOMÁTICAS
    # ==================================================================
    # ORDEM DE HERANÇA: gz_addons.hr_employee.write chama super() que
    # chega aqui. Funciona porque gz_rh_clts_pjs depende de gz_addons,
    # e o Odoo carrega na ordem do grafo. Se alguém inverter o depends
    # ou criar módulo intermediário, a cadeia pode quebrar em silêncio.
    # Verificar com `python3 scripts/detectar_colisoes.py` antes de
    # qualquer refactor que toque hr.employee.
    def write(self, vals):
        res = super().write(vals)
        # Arquivar o funcionário desativa o acesso ao sistema.
        #
        # Sem isso, ex-funcionário com `active=False` no RH mantém
        # `user_id` ativo — e o acesso ao portal, ao backend, ou ao
        # app continua funcionando até alguém lembrar de desativar à
        # mão. Numa clínica de cinco funcionários, a chance de alguém
        # lembrar é zero.
        if "active" in vals and not vals["active"]:
            for emp in self:
                if emp.user_id and emp.user_id.active:
                    emp.user_id.sudo().active = False
                    _logger.info(
                        "GZ RH: usuário %s desativado junto com o "
                        "funcionário %s.", emp.user_id.login, emp.name)
        # Geração automática de períodos de férias quando a data de
        # admissão é preenchida.
        # Os DOIS campos disparam: `gz_data_admissao` é o que a tela
        # oferece hoje; `contract_date_start` continua valendo para
        # quem for preenchido por import ou por outro módulo.
        if any(vals.get(k) for k in
               ("contract_date_start", "gz_data_admissao")):
            Ferias = self.env.get("gz.rh.ferias")
            if Ferias is not None:
                for emp in self:
                    Ferias.gz_gerar_periodos(emp.id)
        return res

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        # Gera períodos de férias na admissão.
        Ferias = self.env.get("gz.rh.ferias")
        if Ferias is not None:
            for emp in recs:
                if emp.gz_data_admissao or emp.contract_date_start:
                    Ferias.gz_gerar_periodos(emp.id)
        return recs

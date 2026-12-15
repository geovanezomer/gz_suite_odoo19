# -*- coding: utf-8 -*-
"""A apuração mensal do repasse — o que substitui a planilha.

O QUE ELA GUARDA QUE A PLANILHA NÃO GUARDA
==========================================
Quem apurou, quando, com que critério, e a partir de qual número. A
planilha tem o valor; não tem a origem dele.

Quando alguém perguntar daqui a seis meses por que o Dr. Igor recebeu
R$ 8.160 em setembro, a resposta está no registro: 48 atendimentos e
12 turnos, informados manualmente por Geovane em 05/10, conferidos
contra a planilha da recepção.

A FATURA
========
A apuração confirmada gera fatura de FORNECEDOR contra a empresa do
prestador (`gz_pj_partner_id`), com o serviço PJ que carrega as
retenções — IRRF, PIS/COFINS/CSLL, INSS quando há cessão, e ISS.

Isso é o que faz o líquido bater com o PIX do extrato: o valor apurado
é o BRUTO, e a fatura calcula o que sai.
"""
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

# Constante do gz_addons — importar quebraria se gz_addons não estiver
# instalado (não está no depends direto). Redeclarada aqui com o mesmo
# valor para o cron.
GZ_TETO_CRON = 500


# Tipos de acréscimo/desconto para PJ.
_TIPOS_ACRESCIMO_PJ = [
    ("plantao_extra", "Plantão extra"),
    ("sobreaviso", "Sobreaviso"),
    ("bonus", "Bônus / Gratificação"),
    ("ajuste", "Ajuste de valor"),
    ("outro_acrescimo", "Outro acréscimo"),
]

_TIPOS_DESCONTO_PJ = [
    ("irrf", "IRRF retido (1,5%)"),
    ("inss", "INSS retido (11%)"),
    ("iss", "ISS retido"),
    ("csll", "CSLL retido (1%)"),
    ("pis", "PIS retido (0,65%)"),
    ("cofins", "COFINS retido (3%)"),
    ("glosa", "Glosa"),
    ("adiantamento", "Adiantamento"),
    ("outro_desconto", "Outro desconto"),
]



class GzRepasse(models.Model):
    _name = "gz.repasse"
    _description = "Repasse a prestador PJ"
    _order = "competencia desc, employee_id"
    _inherit = ["mail.thread"]
    _rec_name = "display_name"

    employee_id = fields.Many2one(
        "hr.employee", string="Profissional", required=True,
        domain="[('gz_vinculo', '=', 'pj')]",
        tracking=True)
    partner_id = fields.Many2one(
        "res.partner", string="Empresa (PJ)",
        compute="_compute_partner_id", store=True, readonly=False,
        help="Quem emite a nota. Vem do cadastro do profissional e "
             "pode ser trocada aqui quando o arranjo do mês for outro.")
    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True,
        default=lambda s: s.env.company)
    currency_id = fields.Many2one(
        related="company_id.currency_id", readonly=True)

    competencia = fields.Date(
        string="Competência", required=True,
        default=lambda s: fields.Date.today().replace(day=1),
        tracking=True,
        help="O MÊS do serviço, não o do pagamento. É o que põe o "
             "custo no período certo — pagar em outubro o trabalho de "
             "setembro não move a competência.")

    # COPIADOS, não related. Related com store=True mantém o depends
    # vivo: trocar o modelo do profissional em outubro recomputaria
    # `valor_total` de setembro — inclusive do repasse já faturado.
    # Era exatamente o que o docstring do `_onchange_employee_id` dizia
    # evitar, e que o `related` traía.
    modelo = fields.Selection(
        [("mensal", "Valor fixo mensal"),
         ("mensal_beneficio", "Mensal + benefício"),
         ("fixo", "Por atendimento"),
         ("fixo_variavel", "Por turno + por atendimento")],
        string="Modelo", readonly=True, copy=False)
    origem = fields.Selection(
        [("manual", "Informe manual"),
         ("clinica", "Contar no módulo clínico"),
         ("agenda", "Contar na agenda")],
        string="Como foi contado", default="manual")

    qtd_atendimentos = fields.Integer(string="Atendimentos", tracking=True)
    qtd_turnos = fields.Integer(string="Turnos", tracking=True)
    valor_consulta = fields.Monetary(string="Valor por atendimento")
    valor_turno = fields.Monetary(string="Valor por turno")
    valor_mensal = fields.Monetary(string="Valor mensal", tracking=True)
    valor_beneficio = fields.Monetary(string="Benefício", tracking=True)
    descricao_beneficio = fields.Char(string="A que se refere")

    valor_atendimentos = fields.Monetary(
        compute="_compute_valores", store=True)
    valor_turnos = fields.Monetary(compute="_compute_valores", store=True)
    valor_total = fields.Monetary(
        compute="_compute_valores", store=True, tracking=True,
        string="Total bruto",
        help="BRUTO. A fatura aplica as retenções por cima, e o líquido "
             "é o que sai do banco.")

    # Linhas de acréscimo/desconto para conferência.
    acrescimo_ids = fields.One2many(
        "gz.repasse.acrescimo", "repasse_id", string="Acréscimos",
        copy=True)
    desconto_ids = fields.One2many(
        "gz.repasse.desconto", "repasse_id", string="Descontos",
        copy=True)
    total_acrescimos = fields.Monetary(
        compute="_compute_totais_pj", store=True,
        string="Total acréscimos")
    total_descontos = fields.Monetary(
        compute="_compute_totais_pj", store=True,
        string="Total descontos")
    valor_liquido = fields.Monetary(
        compute="_compute_totais_pj", store=True,
        string="Líquido",
        help="Valor bruto + acréscimos − descontos. "
             "É o que o prestador recebe no banco.")

    cargo = fields.Char(
        related="employee_id.job_title", string="Cargo", readonly=True)

    observacao = fields.Char(
        string="Observação",
        help="De onde veio o número. 'Conferido com a planilha da "
             "recepção' vale mais que campo vazio quando alguém "
             "perguntar daqui a seis meses.")

    gz_duplicado = fields.Boolean(
        compute="_compute_gz_duplicado",
        help="Existe outro lançamento do mesmo profissional neste mês.")
    gz_duplicado_msg = fields.Char(
        compute="_compute_gz_duplicado")

    @api.depends("employee_id", "competencia")
    @api.depends("valor_total", "valor_beneficio",
                 "acrescimo_ids.valor", "desconto_ids.valor")
    def _compute_totais_pj(self):
        for r in self:
            r.total_acrescimos = (
                sum(r.acrescimo_ids.mapped("valor"))
                + (r.valor_beneficio or 0))
            r.total_descontos = sum(r.desconto_ids.mapped("valor"))
            r.valor_liquido = (
                (r.valor_total or 0)
                + r.total_acrescimos
                - r.total_descontos)

    def _compute_gz_duplicado(self):
        """Alerta de duplicidade. Uma busca para o lote."""
        # Conta quantos registros existem por (employee, competencia)
        alvo = self.filtered(lambda r: r.employee_id and r.competencia)
        contagem = {}
        if alvo:
            todos = self.search_read([
                ("employee_id", "in", alvo.mapped("employee_id").ids),
                ("competencia", "in", list(set(
                    r.competencia for r in alvo))),
            ], ["employee_id", "competencia"], order="id")
            for t in todos:
                chave = (t["employee_id"][0], str(t["competencia"]))
                contagem[chave] = contagem.get(chave, 0) + 1

        for r in self:
            if not r.employee_id or not r.competencia:
                r.gz_duplicado = False
                r.gz_duplicado_msg = ""
                continue
            chave = (r.employee_id.id, str(r.competencia))
            total = contagem.get(chave, 0)
            outros = max(total - 1, 0)
            r.gz_duplicado = bool(outros)
            r.gz_duplicado_msg = _(
                "Atenção: existe(m) %s outro(s) lançamento(s) para "
                "%s neste mês.") % (outros, r.employee_id.name) if outros else ""

    data_pagamento = fields.Date(
        string="Data de pagamento",
        help="Preenchido manualmente quando o pagamento for feito.")

    state = fields.Selection(
        [("rascunho", "Rascunho"),
         ("apurado", "Apurado"),
         ("conferido", "Conferido")],
        default="rascunho", tracking=True, string="Situação")

    # Dados da nota fiscal — preenchidos pelo compute.
    gz_nfe_numero = fields.Char(
        string="Nº da NFS-e", compute="_compute_gz_nota_status",
        store=True)
    gz_nfe_valor = fields.Monetary(
        string="Valor da NF", compute="_compute_gz_nota_status",
        store=True, currency_field="currency_id")
    gz_nfe_liquido = fields.Monetary(
        string="Líquido da NF", compute="_compute_gz_nota_status",
        store=True, currency_field="currency_id",
        help="Valor líquido informado na NFS-e (bruto − retenções). "
             "Deve bater com o líquido apurado aqui.")
    gz_nfe_diferenca = fields.Monetary(
        string="Diferença", compute="_compute_gz_nota_status",
        store=True, currency_field="currency_id")

    # Status da nota e convergência.
    gz_nota_status = fields.Selection(
        [("pendente", "Pendente"),
         ("recebida", "Recebida")],
        string="Status nota", compute="_compute_gz_nota_status",
        store=True)
    gz_valor_status = fields.Selection(
        # "ausente" no lugar de "ausente" (08/09/2026): o CLT ganhou
        # o mesmo trio de badges ao confrontar o holerite da
        # contabilidade, e a simetria é o que faz o operador aprender
        # uma tela e saber usar a outra.
        #
        #   verde    convergente — o documento externo bate ao centavo
        #   vermelho divergente  — bate errado, e o badge diz o quanto
        #   preto    ausente     — o documento ainda não chegou
        #
        # No PJ o documento é a NF-e da Focus; no CLT, o PDF da
        # Domínio. Conceito idêntico, fonte diferente.
        [("convergente", "Convergente"),
         ("divergente", "Divergente"),
         ("ausente", "Ausente")],
        string="Valor apurado", compute="_compute_gz_nota_status",
        store=True)

    display_name = fields.Char(compute="_compute_display_name")

    # ------------------------------------------------------------------
    # TRAVA DE ESCRITA — campos de valor e estrutura bloqueados fora de
    # rascunho. O formulário escondia os botões, mas o modelo não
    # impedia: um write via API, import, ou ação em lote alterava o
    # valor de repasse já faturado em silêncio.
    # ------------------------------------------------------------------
    _CAMPOS_TRAVADOS = {
        "qtd_atendimentos", "qtd_turnos", "valor_consulta", "valor_turno",
        "valor_mensal", "valor_beneficio", "employee_id", "competencia",
        "modelo",
    }

    def write(self, vals):
        if self._CAMPOS_TRAVADOS & vals.keys():
            travados = self.filtered(lambda r: r.state != "rascunho")
            if travados:
                raise UserError(_(
                    "Repasse apurado ou faturado não aceita alteração de "
                    "valores. Reabra antes."))
        return super().write(vals)

    # ------------------------------------------------------------------
    @api.depends("employee_id")
    def _compute_partner_id(self):
        """Quem emite a nota: "Recebe o repasse como" → a PJ → o contato.

        Os três campos são lidos direto. `gz_agente_repasse_id` é do
        próprio RH (`hr_employee.py`) e `work_contact_id` é do `hr`: a
        guarda `in e._fields` que havia aqui nunca era falsa, e o
        comentário dela ("vem do gz_clinica_comissao") escondia que o
        campo é nosso (upgrade clínico B1, 12/10/2026).
        """
        for r in self:
            e = r.employee_id
            r.partner_id = (e.gz_agente_repasse_id or e.gz_pj_partner_id
                            or e.work_contact_id)

    @api.depends("qtd_atendimentos", "qtd_turnos", "valor_consulta",
                 "valor_turno", "valor_mensal", "valor_beneficio", "modelo")
    def _compute_valores(self):
        """Cada modelo soma só o que lhe cabe.

        As guardas por modelo existem porque um campo preenchido onde
        não conta pagaria a mais — e o número pareceria razoável. Quem
        troca o modelo de um profissional no meio do ano deixa valores
        antigos para trás, e sem isto eles voltariam a somar.
        """
        for r in self:
            produtivo = r.modelo in ("fixo", "fixo_variavel")
            r.valor_atendimentos = (r.qtd_atendimentos * r.valor_consulta
                                    if produtivo else 0.0)
            r.valor_turnos = (r.qtd_turnos * r.valor_turno
                              if r.modelo == "fixo_variavel" else 0.0)
            mensal = (r.valor_mensal
                      if r.modelo in ("mensal", "mensal_beneficio") else 0.0)
            beneficio = (r.valor_beneficio
                         if r.modelo == "mensal_beneficio" else 0.0)
            r.valor_total = round(
                r.valor_atendimentos + r.valor_turnos + mensal + beneficio, 2)

    @api.depends("employee_id", "competencia")
    def _compute_display_name(self):
        for r in self:
            r.display_name = "%s · %s" % (
                r.employee_id.name or "?",
                r.competencia.strftime("%m/%Y") if r.competencia else "?")

    @api.onchange("employee_id")
    def _onchange_employee_id(self):
        """Traz os valores do cadastro, editáveis aqui.

        Copiados e não `related`: o valor do contrato pode mudar, e a
        apuração de setembro tem que continuar mostrando o que valia em
        setembro. Related reescreveria a história.
        """
        for r in self:
            if r.employee_id:
                e = r.employee_id
                r.valor_consulta = e.gz_valor_consulta
                r.valor_turno = e.gz_valor_turno
                r.valor_mensal = e.gz_valor_mensal
                r.valor_beneficio = e.gz_valor_beneficio
                r.descricao_beneficio = e.gz_descricao_beneficio
                r.modelo = e.gz_modelo_repasse
                r.origem = e.gz_origem_quantidade or "manual"

    @api.model_create_multi
    def create(self, vals_list):
        """Copia modelo e origem do funcionário quando não informados.

        O onchange copia no formulário; o create copia via API e lote.
        Sem isso, repasse criado por import ou cron ficaria sem modelo,
        e `valor_total` sairia zero.
        """
        for vals in vals_list:
            emp_id = vals.get("employee_id")
            if not emp_id:
                continue
            emp = self.env["hr.employee"].browse(emp_id)
            # "Como foi contado" vem do cadastro em TODA criação. Ficava
            # dentro do bloco de baixo, que só roda sem `modelo` — e o
            # botão "Adicionar contratos ativos" manda o modelo: o repasse
            # de quem conta na clínica nascia "Informe manual".
            vals.setdefault("origem", emp.gz_origem_quantidade or "manual")
            if not vals.get("modelo"):
                vals.setdefault("modelo", emp.gz_modelo_repasse)
                vals.setdefault("valor_consulta", emp.gz_valor_consulta)
                vals.setdefault("valor_turno", emp.gz_valor_turno)
                vals.setdefault("valor_mensal", emp.gz_valor_mensal)
                vals.setdefault("valor_beneficio", emp.gz_valor_beneficio)
                vals.setdefault("descricao_beneficio",
                                emp.gz_descricao_beneficio)
        return super().create(vals_list)

    # ------------------------------------------------------------------
    def _gz_total_apuravel(self):
        """O valor que precisa existir para a apuração fechar: o bruto.

        Gancho para quem traz valor por outro caminho. A ponte da clínica
        (`gz_clinica_repasse_rh`) soma a produção, que entra como
        acréscimo: sem isso, o profissional que só recebe pela produção da
        clínica nunca apuraria ("O total está zerado").
        """
        self.ensure_one()
        return self.valor_total

    def action_apurar(self):
        """Fecha a contagem. Depois disso, só faturar ou reabrir."""
        for r in self:
            if not r._gz_total_apuravel():
                raise UserError(_(
                    "O total está zerado.\n\n"
                    "Informe a quantidade de atendimentos%(t)s e "
                    "confira os valores unitários."
                ) % {"t": _(" e turnos")
                     if r.modelo == "fixo_variavel" else ""})
            if not r.partner_id:
                raise UserError(_(
                    "%s não tem empresa (PJ) informada.\n\n"
                    "Sem ela não há contra quem emitir a fatura. "
                    "Preencha no cadastro do profissional, na aba "
                    "Trabalho.") % r.employee_id.name)
            r.state = "apurado"
        # A nota pode ter chegado ANTES do apurar — auto-confere
        # também neste caminho, não só quando a nota chega depois.
        if hasattr(self, "_gz_auto_conferir_se_exato"):
            self._gz_auto_conferir_se_exato()
        return True

    def action_voltar_rascunho(self):
        """Retorna ao rascunho para reapuração."""
        for r in self:
            r.state = "rascunho"
        return True

    def action_conferir(self):
        """Marca como conferido. O RH só confere — a fatura vem da nota."""
        for r in self:
            if r.state != "apurado":
                raise UserError(_("Apure antes de conferir."))
            r.state = "conferido"
            r.message_post(body=_("Conferido por %s.") % self.env.user.name)
        return True


    # ------------------------------------------------------------------
    def _gz_descricao_linha(self):
        """A memória de cálculo na própria fatura.

        Sem isto, a fatura diz só "Serviço médico R$ 8.160" e a conta
        de como se chegou lá fica noutro lugar. Na linha, ela viaja
        junto com o documento.
        """
        self.ensure_one()
        partes = [_("Repasse %(mes)s — %(nome)s") % {
            "mes": self.competencia.strftime("%m/%Y"),
            "nome": self.employee_id.name}]
        if self.modelo in ("mensal", "mensal_beneficio"):
            partes.append(_("Valor mensal contratado"))
        if self.qtd_atendimentos and self.modelo in ("fixo", "fixo_variavel"):
            partes.append(_("%(q)s atendimento(s) × R$ %(v).2f") % {
                "q": self.qtd_atendimentos, "v": self.valor_consulta})
        if self.valor_turnos:
            partes.append(_("%(q)s turno(s) × R$ %(v).2f") % {
                "q": self.qtd_turnos, "v": self.valor_turno})
        if self.observacao:
            partes.append(self.observacao)
        return "\n".join(partes)

    @api.depends("partner_id", "competencia", "valor_total", "company_id",
                 "acrescimo_ids.valor", "acrescimo_ids.tipo")
    def _compute_gz_nota_status(self):
        """Status da nota e convergência com o valor apurado.

        A nota que casa é a AUTORIZADA do mesmo parceiro no mês da
        competência (+14 dias de margem). Canceladas ficam de fora.

        O apurado é `_gz_total_apuravel()` — o mesmo número que o
        "Apurar" exige —, não só `valor_total`: com a ponte da clínica, a
        produção entra como acréscimo e faz parte do que a NF cobra; a
        comparação só com o bruto do RH dava "divergente" a toda nota
        certa (integrador da onda 2, pedido da B1). Por isso os acréscimos
        estão no `depends`.
        """
        for r in self:
            r.gz_nota_status = "pendente"
            r.gz_valor_status = "ausente"
            r.gz_nfe_numero = ""
            r.gz_nfe_valor = 0.0
            r.gz_nfe_liquido = 0.0
            r.gz_nfe_diferenca = 0.0

        if "gz.nfe.recebida" not in self.env:
            return
        alvo = self.filtered(lambda r: r.partner_id and r.competencia)
        if not alvo:
            return

        janelas = {}
        for r in alvo:
            ini = r.competencia.replace(day=1)
            fim = ini + relativedelta(days=self.env["gz.rh.config"]
                                      .gz_get("gz_rh.pj_nota_janela_dias"))
            janelas[r.id] = (ini, fim)

        Nfe = self.env["gz.nfe.recebida"].sudo()
        dominio = [
            ("partner_id", "in", alvo.mapped("partner_id").ids),
            ("company_id", "in", alvo.mapped("company_id").ids),
            ("data_emissao", ">=", min(j[0] for j in janelas.values())),
            ("data_emissao", "<=", max(j[1] for j in janelas.values())),
            ("situacao_tipo", "=", "autorizada"),
        ]

        por_chave = {}
        for n in Nfe.search(dominio, order="data_emissao"):
            por_chave.setdefault(
                (n.partner_id.id, n.company_id.id), []).append(n)

        for r in alvo:
            ini, fim = janelas[r.id]
            candidatas = por_chave.get(
                (r.partner_id.id, r.company_id.id), [])
            notas = Nfe.browse([
                n.id for n in candidatas
                if n.data_emissao and ini <= n.data_emissao <= fim])
            if not notas:
                continue

            r.gz_nota_status = "recebida"
            r.gz_nfe_numero = ", ".join(
                n.numero or "?" for n in notas[:3])
            r.gz_nfe_valor = sum(notas.mapped("valor_total"))
            # Líquido da nota: se a nota informa, usa; senão, é o bruto.
            r.gz_nfe_liquido = sum(
                (n.valor_liquido if n.valor_liquido else n.valor_total)
                for n in notas)
            # Conferência pelo BRUTO: apurado × valor da nota. As
            # retenções são conferidas em separado (líquido × líquido)
            # pela aba de descontos — o RH lança o que a nota reteve.
            r.gz_nfe_diferenca = round(
                r._gz_total_apuravel() - r.gz_nfe_valor, 2)
            r.gz_valor_status = (
                "convergente" if abs(r.gz_nfe_diferenca) <= 0.01
                else "divergente")


    def action_gz_adicionar_contratos_ativos(self):
        """Cria o fechamento do mês para todos os PJ ativos.

        Nasceu de uma observação simples: abrir a competência exigia
        criar um registro por prestador, à mão, todo mês — e a lista
        começa VAZIA, então não havia de onde clicar.

        SEM `@api.model`, e a razão custou um erro em produção
        (08/09/2026):

            TypeError: action_gz_adicionar_contratos_ativos() takes 1
            positional argument but 2 were given

        Botão de lista SEMPRE manda os ids selecionados como primeiro
        argumento. Um método comum passa por `call_kw_multi`, que
        consome os ids e monta o recordset; um `@api.model` passa por
        `call_kw_model`, que os repassa como posicional — e o método
        não os espera.

        `self` aqui pode vir VAZIO (nada selecionado, que é o caso
        normal deste botão), e isso não é problema: o método não lê
        registro nenhum de `self`, só usa `self.env`, `self.search` e
        `self.create`, que funcionam em recordset vazio.

        Também não usa `ensure_one`, ao contrário do equivalente do
        CLT (`action_gz_gerar_mes`): aquele exige um registro já
        aberto, o que serve no formulário e não serve num botão que
        precisa agir com a lista em branco.

        A COMPETÊNCIA vem do contexto da lista quando o operador
        agrupou por mês; sem ela, é o mês corrente. Nunca inventa mês
        passado: reabrir competência fechada por engano é o tipo de
        coisa que só se descobre no fechamento seguinte.

        Cada repasse nasce com o modelo e os valores DO CADASTRO do
        profissional — que é onde o arranjo dele vive. O ajuste fino
        continua manual, um a um, como deve ser: o sistema propõe o
        que já sabe, não decide o que não sabe.
        """
        ctx = self.env.context
        comp = ctx.get("default_competencia") or ctx.get("competencia")
        if comp:
            comp = fields.Date.to_date(comp)
        else:
            comp = fields.Date.context_today(self).replace(day=1)
        comp = comp.replace(day=1)

        # TODAS AS EMPRESAS DO SELETOR, não só a ativa (09/09/2026).
        # A lista mostra o que a regra de registro permite, que segue
        # o seletor. Ver 18 prestadores e receber os 5 da empresa
        # ativa é o pior tipo de resultado: o número sai plausível, e
        # a falta só aparece quando alguém não recebe.
        #
        # Mesma correção feita no botão irmão dos CLTs. Comportamentos
        # diferentes em telas irmãs custam mais que o defeito.
        empresas = self.env.companies
        pjs = self.env["hr.employee"].search([
            ("gz_vinculo", "=", "pj"),
            ("company_id", "in", empresas.ids),
            ("active", "=", True),
        ])
        if not pjs:
            raise UserError(_(
                "Nenhum prestador PJ ativo em %s.\n\n"
                "Confira o vínculo no cadastro dos profissionais, ou "
                "ligue outras empresas no seletor.")
                % ", ".join(empresas.mapped("display_name")))

        # Quem já tem fechamento nesta competência fica de fora — o
        # botão pode ser clicado duas vezes, e duplicar repasse é
        # pagar duas vezes.
        ja_tem = set(self.search([
            ("employee_id", "in", pjs.ids),
            ("competencia", ">=", comp),
            ("competencia", "<", comp + relativedelta(months=1)),
        ]).mapped("employee_id").ids)

        criados, sem_modelo = 0, []
        for emp in pjs:
            if emp.id in ja_tem:
                continue
            modelo = emp.gz_modelo_repasse
            if not modelo:
                # Sem modelo definido, o repasse nasceria sem saber
                # como calcular. Criar assim mesmo daria um registro
                # zerado que alguém teria de descobrir e corrigir —
                # melhor nomear quem falta.
                sem_modelo.append(emp.display_name)
                continue
            self.create({
                "employee_id": emp.id,
                "competencia": comp,
                # A empresa é a DO PROFISSIONAL, não a ativa: gerar
                # repasse de quem atende na MFU dentro da FOR
                # misturaria as contabilidades.
                "company_id": emp.company_id.id,
                "modelo": modelo,
                "valor_mensal": emp.gz_valor_mensal or 0.0,
                "valor_consulta": emp.gz_valor_consulta or 0.0,
                "valor_turno": emp.gz_valor_turno or 0.0,
                "valor_beneficio": emp.gz_valor_beneficio or 0.0,
                "descricao_beneficio": emp.gz_descricao_beneficio or "",
            })
            criados += 1

        msg = _("%(c)s fechamento(s) criado(s) para %(m)s.") % {
            "c": criados, "m": comp.strftime("%m/%Y")}
        if ja_tem:
            msg += _(" %s já existia(m).") % len(ja_tem)
        if sem_modelo:
            msg += _("\n\nSem modelo de repasse no cadastro, ficaram "
                     "de fora: %s.") % ", ".join(sem_modelo[:8])
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Contratos PJ ativos"),
                "message": msg,
                "type": "warning" if sem_modelo else "success",
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    def action_gz_reconferir(self):
        """Recalcula a busca de notas das linhas selecionadas.

        AUDITORIA 07/09/2026: chamava `_compute_gz_nfe`, nome ANTIGO
        do método — que não existe mais. O botão levantava
        AttributeError e o operador via a tela quebrar sem saber por
        quê.

        O mesmo defeito foi corrigido no cron em 06/09, três linhas
        abaixo daqui, e ESTE ficou para trás: o comentário de lá
        documenta a correção e dá a impressão de que o problema
        acabou. Corrigir uma ocorrência e deixar a irmã é como o
        defeito sobrevive.

        Achado pelo verificador de chamadas internas, escrito hoje
        depois de um argumento inexistente derrubar a base.
        """
        self._compute_gz_nota_status()
        return True

    @api.model
    def _cron_gz_conferir_notas(self, meses=3):
        """Reconfere as notas dos últimos meses, uma vez por dia.

        Três meses e não todos: nota de competência antiga que aparece
        agora é exceção, e varrer o histórico inteiro todo dia custa
        sem trazer informação nova.
        """
        limite = fields.Date.subtract(
            fields.Date.context_today(self), months=meses)
        repasses = self.sudo().search([
            ("competencia", ">=", limite),
        ], limit=GZ_TETO_CRON)
        # Bug corrigido em 06/09/2026: chamava _compute_gz_nfe, nome
        # antigo do método — AttributeError toda madrugada, e a
        # conferência nunca atualizava sozinha.
        repasses._compute_gz_nota_status()
        return True

    @api.model
    def gz_reconferir_por_nota(self, partner_id, company_id, data_emissao):
        """Chamado pelo gz_mcp quando uma NFS-e chega ou muda de estado.

        Recalcula só os repasses daquele parceiro na janela da nota —
        o badge muda na hora, sem esperar o cron das 06:00.
        """
        if not partner_id or not data_emissao:
            return 0
        ini = data_emissao.replace(day=1) - relativedelta(months=1)
        fim = data_emissao.replace(day=1) + relativedelta(months=1)
        alvo = self.sudo().search([
            ("partner_id", "=", partner_id),
            ("company_id", "=", company_id),
            ("competencia", ">=", ini),
            ("competencia", "<=", fim),
        ])
        if alvo:
            alvo._compute_gz_nota_status()
            # Melhoria #2: convergente ao centavo confere sozinho.
            if hasattr(alvo, "_gz_auto_conferir_se_exato"):
                alvo._gz_auto_conferir_se_exato()
        return len(alvo)

class GzRepasseAcrescimo(models.Model):
    _name = "gz.repasse.acrescimo"
    _description = "Acréscimo PJ"
    _order = "tipo"

    repasse_id = fields.Many2one(
        "gz.repasse", required=True, ondelete="cascade", index=True)
    tipo = fields.Selection(
        _TIPOS_ACRESCIMO_PJ, string="Tipo", required=True,
        default="plantao_extra")
    descricao = fields.Char(string="Descrição")
    valor = fields.Monetary(
        string="Valor", required=True, currency_field="currency_id")
    currency_id = fields.Many2one(related="repasse_id.currency_id")


class GzRepasseDesconto(models.Model):
    _name = "gz.repasse.desconto"
    _description = "Desconto / Retenção PJ"
    _order = "tipo"

    repasse_id = fields.Many2one(
        "gz.repasse", required=True, ondelete="cascade", index=True)
    tipo = fields.Selection(
        _TIPOS_DESCONTO_PJ, string="Tipo", required=True,
        default="irrf")
    descricao = fields.Char(string="Descrição")
    valor = fields.Monetary(
        string="Valor", required=True, currency_field="currency_id")
    currency_id = fields.Many2one(related="repasse_id.currency_id")

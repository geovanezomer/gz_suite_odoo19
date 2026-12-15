# -*- coding: utf-8 -*-
"""Fechamento da Folha CLT — espelho de holerite com linhas.

A contabilidade calcula a folha e manda os números. O RH cadastra aqui:
salário bruto (vem do contrato, editável), acréscimos (horas extras,
DSR, férias, 13º, bônus...), descontos (INSS, IRRF, VT, faltas...) e
benefícios (puxados do cadastro). O líquido é calculado.

NÃO É FOLHA DE PAGAMENTO CONTÁBIL. A folha contábil é da contabilidade.
Isto é o espelho de conferência — o equivalente CLT do repasse PJ.
"""
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


# ------------------------------------------------------------------
# Tipos padronizados — quem preenche escolhe; quem lê agrupa.
# ------------------------------------------------------------------
_TIPOS_ACRESCIMO = [
    ("horas_extras_50", "Horas extras 50%"),
    ("horas_extras_100", "Horas extras 100%"),
    ("adicional_noturno", "Adicional noturno"),
    ("dsr", "DSR (Descanso Semanal Remunerado)"),
    ("ferias", "Férias"),
    ("terco_ferias", "1/3 constitucional de férias"),
    ("decimo_terceiro", "13º salário"),
    ("decimo_adiant", "Adiantamento do 13º"),
    ("bonus", "Bônus / Gratificação"),
    ("comissao", "Comissão"),
    ("insalubridade", "Insalubridade"),
    ("periculosidade", "Periculosidade"),
    ("salario_familia", "Salário-família"),
    ("retroativo", "Diferença retroativa"),
    ("outro_acrescimo", "Outro acréscimo"),
]

_TIPOS_DESCONTO = [
    ("inss", "INSS empregado"),
    ("irrf", "IRRF"),
    # FGTS NÃO é desconto do empregado — é despesa da empresa,
    # paga via GFIP. Estava aqui por engano e duplicaria quando
    # a guia chegasse.
    # ("fgts", "FGTS"),  ← removido em 06/09/2026
    ("vt_desconto", "Vale-transporte (6%)"),
    ("vr_desconto", "Vale-refeição"),
    ("falta", "Faltas / Atrasos"),
    ("adiantamento", "Adiantamento salarial"),
    ("emprestimo", "Empréstimo consignado"),
    ("pensao", "Pensão alimentícia"),
    ("plano_saude", "Plano de saúde"),
    ("seguro_vida", "Seguro de vida"),
    # Genérico, para o que vem do holerite e não tem tipo próprio
    # (09/09/2026). Sem ele, uma rubrica desconhecida não teria onde
    # cair — e o ajuste pelo holerite chegaria a um líquido diferente
    # do documento, que é justamente o que ele existe para evitar.
    ("outro_desconto", "Outro desconto"),
    ("sindicato", "Contribuição sindical"),
    ("dano", "Dano / Ressarcimento"),
    ("outro_desconto", "Outro desconto"),
]


class GzRhFolha(models.Model):
    _name = "gz.rh.folha"
    _description = "Fechamento da Folha CLT"
    _order = "competencia desc, employee_id"
    _inherit = ["mail.thread"]
    _rec_name = "display_name"

    employee_id = fields.Many2one(
        "hr.employee", string="Profissional", required=True,
        domain="[('gz_vinculo', '=', 'clt')]",
        tracking=True, index=True)
    company_id = fields.Many2one(
        string="Empresa",
        related="employee_id.company_id", store=True, index=True)
    currency_id = fields.Many2one(
        related="company_id.currency_id", readonly=True)

    competencia = fields.Date(
        string="Competência", required=True,
        default=lambda s: fields.Date.today().replace(day=1),
        tracking=True)

    # Dados que vêm do cadastro.
    cargo = fields.Char(
        related="employee_id.job_title", string="Cargo", readonly=True)

    # ------------------------------------------------------------------
    # BRUTO: pré-preenchido do contrato, editável.
    # ------------------------------------------------------------------
    salario_bruto = fields.Monetary(
        string="Salário bruto", tracking=True,
        help="Vem do contrato ao gerar. A contabilidade edita se "
             "houver proporcionalidade (admissão/demissão no mês).")

    # ------------------------------------------------------------------
    # LINHAS: acréscimos e descontos.
    # ------------------------------------------------------------------
    acrescimo_ids = fields.One2many(
        "gz.rh.folha.acrescimo", "folha_id", string="Acréscimos",
        copy=True)
    desconto_ids = fields.One2many(
        "gz.rh.folha.desconto", "folha_id", string="Descontos",
        copy=True)

    total_acrescimos = fields.Monetary(
        compute="_compute_totais", store=True, string="Total acréscimos")
    total_descontos = fields.Monetary(
        compute="_compute_totais", store=True, string="Total descontos")

    # ------------------------------------------------------------------
    # BENEFÍCIOS: puxados do cadastro.
    # ------------------------------------------------------------------
    beneficio_vt = fields.Monetary(
        string="Vale-transporte (empresa)")
    beneficio_vr = fields.Monetary(
        string="Vale-refeição (empresa)")
    beneficio_extra = fields.Monetary(
        string="Valor extra",
        help="Acrescenta ao líquido sem desconto: bônus informal, "
             "ajuda de custo, gratificação pontual. Aparece no "
             "título a pagar junto do líquido.")
    total_beneficios = fields.Monetary(
        compute="_compute_totais", store=True, string="Total benefícios")

    # ------------------------------------------------------------------
    # LÍQUIDO: bruto + acréscimos - descontos + benefícios.
    # ------------------------------------------------------------------
    salario_liquido = fields.Monetary(
        compute="_compute_totais", store=True, string="Salário líquido",
        help="Bruto + acréscimos − descontos + benefícios (VT empresa "
             "+ VR empresa + valor extra). É o que sai do banco.")

    observacao = fields.Char(
        string="Observação",
        help="'Admissão dia 15', 'férias parcial', 'rescisão'.")

    # Situação.
    situacao = fields.Selection(
        [("pendente", "Pendente"),
         ("ok", "Conferida"),
         ("diverge", "Divergente"),
         ("ferias", "Férias"),
         ("afastado", "Afastado")],
        string="Situação", default="pendente", tracking=True,
        compute="_compute_situacao_pelo_holerite",
        store=True, readonly=False,
        help="Enquanto não há holerite importado, é preenchida à mão. "
             "Chegando o holerite da contabilidade, ele passa a "
             "conduzir: convergente vira Conferida, divergente vira "
             "Divergente. Férias e Afastado NUNCA são sobrescritos — "
             "são decisões de quem conhece o caso.")

    @api.depends("gz_holerite_ids", "gz_holerite_ids.situacao")
    def _compute_situacao_pelo_holerite(self):
        """O holerite conduz a conferência quando existe.

        POR QUE (09/09/2026): a coluna "Situação" ficava sempre em
        Pendente mesmo com o holerite já classificado. Eram dois
        campos: a conferência manual da folha e o badge do holerite,
        lado a lado dizendo coisas diferentes sobre o mesmo mês.

        Conferir à mão fazia sentido quando não havia documento para
        comparar. Havendo, a conferência é o resultado da comparação —
        e mantê-la manual é pedir que alguém copie a informação de uma
        coluna para a outra, tarefa que ninguém faz por muito tempo.

        `store=True, readonly=False`: é campo calculado EDITÁVEL. Sem
        holerite, o operador preenche como sempre; a fórmula só age
        quando há o que comparar.

        FÉRIAS e AFASTADO nunca são tocados. São classificações que a
        pessoa deu conhecendo o caso, e o holerite não sabe distinguir
        um afastamento de uma divergência de valor — só vê números.
        """
        for f in self:
            if f.situacao in ("ferias", "afastado"):
                continue
            estado = f.gz_holerite_situacao
            if estado == "convergente":
                f.situacao = "ok"
            elif estado in ("divergente", "nao_interpretado"):
                f.situacao = "diverge"
            elif not f.gz_holerite_id and not f.situacao:
                f.situacao = "pendente"

    gz_igual_anterior = fields.Boolean(
        compute="_compute_gz_igual_anterior",
        string="Igual ao mês anterior",
        help="Bruto, acréscimos e descontos batem com a folha do mês "
             "anterior (±R$0,01). Candidata à conferência em lote.")

    def _compute_gz_igual_anterior(self):
        for f in self:
            f.gz_igual_anterior = False
            if not (f.employee_id and f.competencia):
                continue
            ant = self.search([
                ("employee_id", "=", f.employee_id.id),
                ("competencia", "=",
                 f.competencia.replace(day=1) - relativedelta(months=1)),
            ], limit=1)
            if not ant:
                continue
            def resumo(x):
                return (round(x.salario_bruto, 2),
                        round(x.total_acrescimos, 2),
                        round(x.total_descontos, 2))
            f.gz_igual_anterior = resumo(f) == resumo(ant)

    def action_gz_conferir_iguais(self):
        """Confere em LOTE só o que é idêntico ao mês anterior.

        O humano continua no loop: ele vê o filtro, seleciona,
        decide. A decisão fácil (folha repetida do salário fixo)
        custa um clique; qualquer centavo diferente fica de fora.
        """
        elegiveis = self.filtered(
            lambda f: f.situacao == "pendente" and f.gz_igual_anterior)
        elegiveis.write({"situacao": "ok"})
        fora = len(self) - len(elegiveis)
        msg = _("%s folha(s) conferida(s) em lote.") % len(elegiveis)
        if fora:
            msg += _(" %s ficaram de fora (diferentes do mês "
                     "anterior ou não-pendentes).") % fora
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {"title": _("Conferência em lote"),
                       "message": msg,
                       "type": "success" if elegiveis else "warning"},
        }

    gz_conferido = fields.Boolean(
        string="Conferido", tracking=True, copy=False,
        help="Consequência da Situação: liga sozinho quando a folha "
             "é marcada como Conferida, desliga quando sai dela.")

    def write(self, vals):
        """A SITUAÇÃO comanda a conferência — 07/09/2026.

        Antes, o toggle Conferido e a Situação viviam separados: dava
        para ligar o toggle com a folha Pendente, e o título saía sem
        conferência real. Agora marcar Conferida liga o toggle e
        carimba quem/quando; sair de Conferida desliga.
        """
        res = super().write(vals)
        if "situacao" in vals:
            if vals["situacao"] == "ok":
                super().write({
                    "gz_conferido": True,
                    "gz_conferido_por": self.env.user.id,
                    "gz_conferido_em": fields.Datetime.now(),
                })
                self._gz_movimentar_banco()
            else:
                super().write({"gz_conferido": False,
                               "gz_conferido_por": False,
                               "gz_conferido_em": False})
                # Folha que DEIXOU de ser conferida não pode manter
                # efeito no banco — senão o débito de uma extra
                # "paga" numa folha ainda em conferência ficaria.
                self.env["gz.banco.horas.mov"].sudo().search([
                    ("folha_id", "in", self.ids),
                    ("origem", "in",
                     ("pago_folha", "falta_descontada"))]).unlink()
        return res
    gz_conferido_por = fields.Many2one(
        "res.users", string="Conferido por", readonly=True, copy=False)
    gz_conferido_em = fields.Datetime(
        string="Conferido em", readonly=True, copy=False)

    # Título a pagar.
    move_id = fields.Many2one(
        "account.move", string="Título", readonly=True, copy=False,
        ondelete="set null")
    move_state = fields.Selection(
        related="move_id.state", string="Situação do título")
    payment_state = fields.Selection(
        related="move_id.payment_state", string="Pagamento")

    numero = fields.Char(
        string="Número", readonly=True, copy=False, index=True,
        help="Sequencial do holerite. ROL/AAAA/0001.")

    display_name = fields.Char(compute="_compute_display_name")

    _folha_unica = models.Constraint(
        "unique(employee_id, competencia, company_id)",
        "Já existe registro deste funcionário nesta competência.",
    )

    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("numero"):
                vals["numero"] = self.env["ir.sequence"].next_by_code(
                    "gz.rh.folha") or "/"
            # Competência é sempre o 1º do mês. Sem isto, 01/09 e 15/09
            # passariam pela constraint unique como competências
            # diferentes, e o mesmo funcionário teria dois fechamentos
            # no mesmo mês — que é exatamente o que a constraint existe
            # para impedir.
            if vals.get("competencia"):
                comp = fields.Date.to_date(vals["competencia"])
                vals["competencia"] = comp.replace(day=1)
        folhas = super().create(vals_list)
        # SINCRONIZA O HOLERITE (09/09/2026). Aqui e não num `create`
        # próprio: dois `create` na mesma classe e o segundo apaga o
        # primeiro em silêncio — este gera o número da folha e
        # normaliza a competência, e some sem erro nenhum.
        #
        # `@api.depends` não alcança a EXISTÊNCIA de outro registro:
        # o holerite que já estava importado não sabe que a folha
        # nasceu, e ficaria sem vínculo para sempre.
        folhas._gz_adotar_holerites_orfaos()
        return folhas

    @api.onchange("competencia")
    def _onchange_competencia(self):
        """Normaliza para o 1º do mês também na tela."""
        if self.competencia:
            self.competencia = self.competencia.replace(day=1)

    def _gz_dados_do_cadastro(self, emp):
        """Salário e benefícios do funcionário, lidos com sudo.

        `wage` no hr.version nativo tem groups="hr.group_hr_manager".
        Quem é só hr_user (a ACL da folha permite) lendo `emp.wage`
        direto recebe False em silêncio — e a folha nascia com bruto
        zero sem ninguém saber por quê. O sudo aqui é legítimo: o
        usuário JÁ tem permissão de criar a folha; o salário é dado
        de entrada dela, não vazamento.
        """
        e = emp.sudo()
        return {
            "salario_bruto": e.wage or 0.0,
            "beneficio_vt": round(e.gz_vt_valor, 2)
            if e.gz_vale_transporte else 0.0,
            "beneficio_vr": round(e.gz_vr_valor, 2)
            if e.gz_vale_refeicao else 0.0,
            "beneficio_extra": e.gz_valor_extra or 0.0,
        }

    @api.onchange("employee_id")
    def _onchange_employee_id(self):
        """Puxa salário e benefícios do cadastro ao selecionar."""
        emp = self.employee_id
        if not emp:
            return
        self.update(self._gz_dados_do_cadastro(emp))

    @api.depends("employee_id", "competencia")
    def _compute_display_name(self):
        for f in self:
            f.display_name = "%s · %s · %s" % (
                f.numero or "?",
                f.employee_id.name or "?",
                f.competencia.strftime("%m/%Y") if f.competencia else "?")

    @api.depends(
        "salario_bruto",
        "acrescimo_ids.valor", "desconto_ids.valor",
        "beneficio_vt", "beneficio_vr", "beneficio_extra")
    def _compute_totais(self):
        for f in self:
            f.total_acrescimos = sum(f.acrescimo_ids.mapped("valor"))
            f.total_descontos = sum(f.desconto_ids.mapped("valor"))
            f.total_beneficios = (
                (f.beneficio_vt or 0) + (f.beneficio_vr or 0)
                + (f.beneficio_extra or 0))
            f.salario_liquido = (
                (f.salario_bruto or 0)
                + f.total_acrescimos
                - f.total_descontos
                + f.total_beneficios)

    # ------------------------------------------------------------------
    def _gz_movimentar_banco(self):
        """Reflete a folha CONFERIDA no banco de horas — 07/09/2026.

        Regra de ouro (art. 59 CLT): a mesma hora não pode ser punida
        ou premiada duas vezes.
          - Extra PAGA na folha (acréscimo HE com horas) → débito no
            banco: o crédito foi convertido em dinheiro.
          - Falta DESCONTADA na folha (desconto falta com horas) →
            crédito de neutralização: o débito da apuração já foi
            cobrado em dinheiro.
        Idempotente: reconferir não duplica (apaga e recria os
        movimentos desta folha).
        """
        Mov = self.env["gz.banco.horas.mov"].sudo()
        for f in self:
            # Só os movimentos QUE ESTE MÉTODO cria. O registro de
            # "compensacao" é decisão à parte (botão próprio) e
            # sobrevive ao reconferir — apagá-lo sumiria com a prova
            # de que a falta foi coberta pelo banco.
            Mov.search([("folha_id", "=", f.id),
                        ("origem", "in",
                         ("pago_folha", "falta_descontada"))]).unlink()
            comp = f.competencia.replace(day=1)
            for a in f.acrescimo_ids:
                if a.tipo in ("horas_extras_50", "horas_extras_100") \
                        and a.horas > 0:
                    Mov.create({
                        "employee_id": f.employee_id.id,
                        "competencia": comp,
                        "data": fields.Date.context_today(f),
                        "horas": -a.horas,
                        "origem": "pago_folha",
                        "folha_id": f.id,
                        "observacao": _("Pagas na folha %s")
                        % comp.strftime("%m/%Y"),
                    })
            for d in f.desconto_ids:
                if d.tipo == "falta" and d.horas > 0:
                    Mov.create({
                        "employee_id": f.employee_id.id,
                        "competencia": comp,
                        "data": fields.Date.context_today(f),
                        "horas": d.horas,
                        "origem": "falta_descontada",
                        "folha_id": f.id,
                        "observacao": _("Falta descontada em folha — "
                                        "banco neutralizado"),
                    })

    def action_gz_compensar_falta_banco(self):
        """Falta coberta pelo BANCO: o débito da apuração fica (é a
        compensação), a folha NÃO desconta. Documenta e avisa quem
        fala com a contabilidade."""
        self.ensure_one()
        ponto = self.env["gz.ponto.fechamento"].search([
            ("employee_id", "=", self.employee_id.id),
            ("competencia", "=", self.competencia.replace(day=1)),
        ], limit=1)
        faltas_h = ponto.horas_faltantes if ponto else 0.0
        if faltas_h <= 0:
            raise UserError(_(
                "O ponto de %s não tem faltas/atrasos para compensar.")
                % self.competencia.strftime("%m/%Y"))
        descontos_falta = self.desconto_ids.filtered(
            lambda d: d.tipo == "falta")
        if descontos_falta:
            raise UserError(_(
                "Esta folha JÁ desconta falta em dinheiro. Remova o "
                "desconto antes de compensar pelo banco — as duas "
                "coisas juntas são punição dupla."))
        self.env["gz.banco.horas.mov"].sudo().create({
            "employee_id": self.employee_id.id,
            "competencia": self.competencia.replace(day=1),
            "data": fields.Date.context_today(self),
            "horas": 0.0,
            "origem": "compensacao",
            "folha_id": self.id,
            "observacao": _("%.2fh de falta/atraso cobertas pelo "
                            "banco — folha sem desconto") % faltas_h,
        })
        self.message_post(body=_(
            "Falta/atraso de %.2fh COMPENSADOS pelo banco de horas. "
            "Informe a contabilidade para NÃO descontar em folha.")
            % faltas_h)
        return True

    def action_gz_conferir(self):
        """Marca como Conferida — o write cuida do toggle e carimbo.

        Divergente/Férias/Afastado não passam por aqui em silêncio:
        marcar conferida uma folha divergente é decisão, não clique.
        """
        travadas = self.filtered(
            lambda f: f.situacao in ("diverge", "ferias", "afastado"))
        if travadas:
            raise UserError(_(
                "%s está(ão) como Divergente/Férias/Afastado. Ajuste "
                "a Situação no formulário se a conferência realmente "
                "resolveu — marcar em lote não passa por cima.")
                % ", ".join(travadas.mapped("display_name")[:5]))
        self.write({"situacao": "ok"})
        return True

    def _gz_narracao_pagamento(self):
        """Dados bancários do funcionário, nas observações da fatura.

        Quem paga abre a fatura e precisa da chave PIX ali — sair para
        o cadastro do funcionário a cada pagamento é o tipo de ida e
        volta que faz alguém copiar a chave para um bloco de notas, e
        aí a informação passa a viver fora do sistema.

        Os dados vêm dos NOSSOS campos (aba Remuneração), que são os
        únicos que restaram: as "Contas bancárias" nativas foram
        escondidas do formulário para não haver dois lugares dizendo
        onde a pessoa recebe. Ter dois é pior que ter um errado —
        ninguém sabe qual vale.

        Sem `sudo` os campos bancários não são legíveis por quem não é
        do RH; a fatura é gerada pelo RH, mas quem paga é o financeiro
        e vai LER a narração, não os campos.
        """
        self.ensure_one()
        emp = self.employee_id.sudo()
        linhas = []
        if emp.gz_pix:
            linhas.append(_("Chave PIX: %s") % emp.gz_pix)
        banco = " ".join(x for x in (emp.gz_banco_codigo,
                                     emp.gz_banco_nome) if x)
        if banco:
            conta = []
            if emp.gz_agencia:
                conta.append(_("ag. %s") % emp.gz_agencia)
            if emp.gz_conta:
                conta.append(_("c/c %s") % emp.gz_conta)
            linhas.append("%s%s" % (
                banco, (" — " + ", ".join(conta)) if conta else ""))
        if not linhas:
            # Dizer que falta é mais útil que deixar em branco: quem
            # for pagar descobre agora, não na hora da transferência.
            return _("Sem dados bancários no cadastro do funcionário.")
        return "\n".join(linhas)

    # ── O HOLERITE, VISTO DA FOLHA ────────────────────────────────
    #
    # One2many INVERSO de um Many2one real (09/09/2026, terceira
    # tentativa e a certa).
    #
    # As duas anteriores calculavam o vínculo dos dois lados. A
    # primeira tinha regras assimétricas; a segunda esbarrou no fato
    # de `@api.depends` não alcançar a EXISTÊNCIA de outro registro —
    # criar um holerite não mexe em nenhum campo da folha, então o
    # compute nunca disparava. Consertei chamando o compute à mão, e
    # isso é frágil: campo computado é readonly por padrão.
    #
    # Com o One2many, o Odoo rastreia sozinho. Quando um holerite
    # nasce, muda de folha ou morre, o `folha_id` dele muda — e o
    # ORM invalida `gz_holerite_ids` e tudo que dele depende. É o
    # mecanismo que já existia e eu não estava usando.
    gz_holerite_ids = fields.One2many(
        "gz.holerite.importado", "folha_id", string="Holerites")
    gz_holerite_id = fields.Many2one(
        "gz.holerite.importado", string="Holerite",
        compute="_compute_gz_holerite", store=True,
        help="O holerite que a contabilidade emitiu para esta "
             "competência.")
    gz_holerite_situacao = fields.Selection(
        related="gz_holerite_id.situacao", store=True,
        string="Conferência com o holerite")
    gz_holerite_diferenca = fields.Monetary(
        related="gz_holerite_id.diferenca", store=True,
        string="Diferença do holerite")
    gz_holerite_explicacao = fields.Char(
        related="gz_holerite_id.explicacao",
        string="O que diverge")

    @api.depends("gz_holerite_ids")
    def _compute_gz_holerite(self):
        """O vigente, quando há mais de um.

        Reimportar apaga e recria, mas um resto pode sobrar de uma
        importação interrompida. O mais recente é o que vale.
        """
        for f in self:
            f.gz_holerite_id = f.gz_holerite_ids[:1]

    def action_gz_ajustar_pelo_holerite(self):
        """Traz os valores do holerite para as folhas DIVERGENTES.

        Serve para uma linha ou para a seleção inteira: o operador
        marca as que quiser e ajusta de uma vez. Botão que só existe
        na outra tela é botão que ninguém usa.

        AGE SÓ NAS DIVERGENTES, e isso é deliberado. Selecionar o mês
        todo e clicar é o gesto natural; se o método mexesse nas
        convergentes, reescreveria valores já conferidos por um
        arredondamento de centavo. As verdes são deixadas em paz e a
        notificação diz quantas.

        As sem holerite também não barram o lote — são apenas
        contadas. Antes, uma pessoa sem holerite fazia o botão recusar
        a seleção inteira, e o operador tinha de descobrir quem era,
        desmarcar e repetir.
        """
        divergentes = self.filtered(
            lambda f: f.gz_holerite_situacao == "divergente")
        sem_holerite = self.filtered(lambda f: not f.gz_holerite_id)
        convergentes = self.filtered(
            lambda f: f.gz_holerite_situacao == "convergente")

        if not divergentes:
            if sem_holerite and not convergentes:
                raise UserError(_(
                    "Sem holerite importado para: %s.\n\nImporte o PDF "
                    "da contabilidade em Ocorrências → Importar "
                    "Holerites.")
                    % ", ".join(sem_holerite.mapped(
                        "employee_id.name")[:10]))
            raise UserError(_(
                "Nenhuma folha divergente na seleção. Não há o que "
                "ajustar."))

        divergentes.mapped(
            "gz_holerite_id").action_gz_trazer_do_holerite()

        msg = _("%s folha(s) ajustada(s) pelo holerite.") % len(
            divergentes)
        if convergentes:
            msg += _(" %s já convergia(m) e não foi(ram) tocada(s).") \
                % len(convergentes)
        if sem_holerite:
            msg += _("\n\nSem holerite importado: %s.") % ", ".join(
                sem_holerite.mapped("employee_id.name")[:8])
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Ajuste pelo holerite"),
                "message": msg,
                "type": "warning" if sem_holerite else "success",
                "next": {"type": "ir.actions.act_window_close"},
            },
        }

    def _gz_adotar_holerites_orfaos(self):
        """Liga os holerites que chegaram ANTES desta folha existir.

        O vínculo é escrito em dois lugares, ambos explícitos: o
        wizard ao importar, e aqui. Uma escrita simples num Many2one
        real — sem compute, sem gatilho, sem invalidação manual.

        É o seu fluxo invertido: você fecha a folha em 01/set e
        importa dias depois, mas quem importar primeiro precisa que a
        folha o encontre ao nascer.
        """
        Holerite = self.env.get("gz.holerite.importado")
        if Holerite is None:
            return
        chaves = [(f.employee_id.id, f.competencia) for f in self
                  if f.employee_id and f.competencia]
        if not chaves:
            return
        orfaos = Holerite.sudo().search([
            ("folha_id", "=", False),
            ("employee_id", "in", [k[0] for k in chaves]),
            ("competencia", "in", [k[1] for k in chaves]),
        ])
        por_chave = {(f.employee_id.id, f.competencia): f.id
                     for f in self}
        for h in orfaos:
            alvo = por_chave.get((h.employee_id.id, h.competencia))
            if alvo:
                h.folha_id = alvo


    def _gz_aplicar_rubricas(self, holerite):
        """Distribui as rubricas do holerite nas abas da folha.

        POR QUE ISTO E NÃO UM BRUTO DE ENCAIXE (09/09/2026)
        ===================================================
        A primeira versão calculava um `salario_bruto` que fizesse o
        líquido bater. Funcionava e era inútil: as abas ficavam
        vazias, e quem abrisse a folha via um número certo sem saber
        de onde vinha. A conferência com a contabilidade é rubrica a
        rubrica — sem elas, não há o que conferir.

        Agora o BRUTO é apenas o código 1 (horas normais), e cada
        outra rubrica vira uma linha de acréscimo ou desconto. O
        líquido bate POR CONSTRUÇÃO, não por subtração.

        OS BENEFÍCIOS SÃO ZERADOS
        =========================
        VT, VR e valor extra pagos em dinheiro NÃO integram o líquido
        da folha — são pagos por fora. Se ficassem, o líquido daria
        diferente do holerite e o badge voltaria a vermelho logo após
        o ajuste.

        Zerá-los aqui não os apaga da vida: o valor que estava vai
        para o chatter, com o nome, para quem precisar pagar em
        dinheiro saber quanto era.

        O QUE NÃO MAPEIA NÃO É DESCARTADO
        =================================
        Cai em "outro acréscimo" ou "outro desconto" com a descrição
        original do holerite. Descartar faria o líquido divergir — o
        oposto do que este método existe para fazer.
        """
        self.ensure_one()
        mapa = holerite.GZ_RUBRICA_TIPO

        # O que estava antes sai: reajustar tem de dar o mesmo
        # resultado de ajustar pela primeira vez.
        self.acrescimo_ids.unlink()
        self.desconto_ids.unlink()

        bruto = 0.0
        acrescimos, descontos = [], []
        for r in holerite.rubrica_ids:
            codigo = (r.codigo or "").strip()
            desc = r.descricao or ""
            if codigo == "1":
                # Horas normais é o salário base, não um acréscimo.
                bruto += r.vencimento or 0.0
                continue
            if r.vencimento:
                acrescimos.append((0, 0, {
                    "tipo": mapa.get(codigo, "outro_acrescimo"),
                    "valor": r.vencimento,
                    "descricao": desc,
                    "horas": r.referencia or 0.0,
                }))
            if r.desconto:
                descontos.append((0, 0, {
                    "tipo": mapa.get(codigo, "outro_desconto"),
                    "valor": r.desconto,
                    "descricao": desc,
                }))

        beneficios_antes = {
            _("Vale-transporte"): self.beneficio_vt or 0.0,
            _("Vale-refeição"): self.beneficio_vr or 0.0,
            _("Valor extra"): self.beneficio_extra or 0.0,
        }
        self.write({
            "salario_bruto": bruto,
            "acrescimo_ids": acrescimos,
            "desconto_ids": descontos,
            # Pagos por fora — não entram no líquido da folha.
            "beneficio_vt": 0.0,
            "beneficio_vr": 0.0,
            "beneficio_extra": 0.0,
        })
        return {k: v for k, v in beneficios_antes.items() if v}

    def action_gz_importar_holerite(self):
        """Traz o holerite para o chatter DESTA folha.

        O documento já vem no momento da importação, mas some de vista
        conforme o chatter cresce — e quem confere semanas depois não
        vai rolar a conversa toda atrás dele.

        Traz o mesmo conteúdo da importação: as rubricas linha a
        linha, os totais e a PÁGINA em PDF recortada do arquivo da
        contabilidade. É o documento contra o qual a conferência é
        feita; tê-lo à mão na tela onde se decide é o ponto.
        """
        self.ensure_one()
        if not self.gz_holerite_id:
            raise UserError(_(
                "Sem holerite importado para %(n)s em %(c)s.\n\n"
                "Importe o PDF da contabilidade em Ocorrências → "
                "Importar Holerites.") % {
                    "n": self.employee_id.name,
                    "c": (self.competencia.strftime("%m/%Y")
                          if self.competencia else "")})
        h = self.gz_holerite_id
        anexo = h._gz_anexo_pagina(None)
        self.message_post(
            body=h._gz_texto_chatter(),
            attachment_ids=[anexo.id] if anexo else None)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Holerite"),
                "message": (_("Holerite trazido para o chatter.")
                            if anexo else _(
                                "Holerite trazido para o chatter — o "
                                "PDF não estava guardado; reimporte o "
                                "arquivo se precisar do documento.")),
                "type": "success" if anexo else "warning",
            },
        }

    def action_gz_ver_holerite(self):
        self.ensure_one()
        if not self.gz_holerite_id:
            raise UserError(_("Sem holerite importado nesta folha."))
        return {
            "type": "ir.actions.act_window",
            "res_model": "gz.holerite.importado",
            "res_id": self.gz_holerite_id.id,
            "view_mode": "form",
        }

    def _gz_exigir_holerite_convergente(self):
        """Trava: nenhuma fatura sai com holerite divergente.

        Mesma regra que o repasse PJ já aplica ("repasse divergente
        não aceito segura a fatura"), agora do lado CLT. A simetria é
        deliberada: o operador aprende a regra uma vez e ela vale nos
        dois fluxos.

        Quatro estados barram, por motivos diferentes:

        * **divergente** — o valor do sistema não é o que a
          contabilidade calculou. Faturar aqui é pagar um número que
          ninguém confirmou.
        * **ausente** — não há holerite. Faturar é pagar sem
          documento.
        * **não interpretado** — o parser errou. Não sabemos se
          converge, e "não sei" não autoriza pagamento.
        * **sem holerite para aquela folha** — a pessoa não apareceu
          no arquivo.

        A trava é SILENCIOSA quando a competência não tem holerite
        algum: quem ainda não adotou o fluxo continua faturando como
        antes. Barrar retroativamente travaria o mês de quem nunca
        importou nada — e uma trava que impede o trabalho de quem não
        pediu por ela é abandonada na primeira urgência.
        """
        Holerite = self.env.get("gz.holerite.importado")
        if Holerite is None:
            return True
        comps = [f.competencia for f in self if f.competencia]
        if not comps:
            return True
        # POR EMPRESA (06/10/2026). Antes, a pergunta "esta competência
        # tem holerite?" olhava todas as empresas visíveis: com as cinco
        # marcadas no seletor, o holerite de agosto importado na FOR
        # barrava a fatura da folha de agosto da GPR, que nunca importou
        # nada — exatamente quem esta trava promete deixar em paz.
        adotaram = {
            (h.company_id.id, h.competencia)
            for h in Holerite.sudo().search([
                ("competencia", "in", comps),
                ("company_id", "in", self.mapped("company_id").ids)])}
        alvo = self.filtered(
            lambda f: (f.company_id.id, f.competencia) in adotaram)
        if not alvo:
            return True

        # Usa o campo `gz_holerite_id`, que já é calculado e
        # armazenado (09/09/2026). Antes era uma busca aqui — e a
        # busca continuaria certa, mas duas fontes para a mesma
        # pergunta divergem: bastaria a folha mostrar verde na lista e
        # a trava dizer vermelho para ninguém mais confiar em nenhuma
        # das duas.
        problemas = []
        for f in alvo:
            h = f.gz_holerite_id
            nome = f.employee_id.name
            if not h:
                problemas.append(_("%s — sem holerite no arquivo") % nome)
            elif h.situacao == "divergente":
                problemas.append(_("%(n)s — divergente em %(v)s") % {
                    "n": nome, "v": "%.2f" % abs(h.diferenca)})
            elif h.situacao == "nao_interpretado":
                problemas.append(
                    _("%s — holerite não interpretado") % nome)
            elif h.situacao == "ausente":
                problemas.append(_("%s — holerite ausente") % nome)
        if problemas:
            raise UserError(_(
                "Não é possível gerar fatura enquanto houver "
                "divergência com o holerite da contabilidade:\n\n%s\n\n"
                "Ajuste a folha até o badge ficar verde, ou use "
                "'Trazer valores do holerite' na tela de holerites "
                "importados.") % "\n".join(problemas[:15]))
        return True

    def _gz_garantir_conta_salarios(self, parceiro):
        """O líquido credita 477, não 486 Fornecedores.

        O `in_invoice` usa a conta a pagar DO PARCEIRO — por isso o
        defeito não estava no módulo, e sim no cadastro: o contato do
        empregado herdava a conta padrão de fornecedor.

        Empregado não é fornecedor. Salário a pagar é obrigação
        trabalhista, e misturá-lo ao contas a pagar de fornecedores
        impede ler qualquer das duas posições.

        A `477` foi marcada como `liability_payable` e conciliável em
        20/09/2026 — sem isso o core recusa, porque a contrapartida
        de um `in_invoice` carrega `date_maturity` e exige conta
        payable. Não é classificação fiscal: `account_type` é flag de
        comportamento do Odoo, e a ECD lê o CÓDIGO da conta.

        Grava por EMPRESA (`property_account_payable_id` é campo por
        empresa) e só quando a conta configurada existe — sem ela,
        deixa como está e não inventa.
        """
        self.ensure_one()
        Config = self.env["gz.rh.conta.config"]
        conta = Config.gz_conta_da_finalidade("salario_a_pagar",
                                              reserva=False)
        # Só conta do tipo A PAGAR serve de contrapartida: qualquer outra
        # faz o Odoo recusar o título ("... e vice-versa") e deixa o
        # cadastro do empregado com uma conta errada (26/09/2026).
        if not conta or conta.account_type != "liability_payable":
            return
        atual = parceiro.with_company(
            self.company_id).property_account_payable_id
        if atual == conta:
            return
        parceiro.with_company(self.company_id).write({
            "property_account_payable_id": conta.id})

    def _gz_linhas_fgts(self, linhas, Config, comp):
        """Acrescenta o par de FGTS às linhas da fatura.

        Débito na conta de despesa, crédito na de passivo, mesmo
        valor: o total da fatura não muda e o líquido ao empregado
        fica intacto.

        A BASE é o bruto mais os acréscimos que integram a
        remuneração — não o líquido, e não os benefícios pagos por
        fora. Férias e 13º têm recolhimento próprio e ficam de fora
        aqui: incluí-los dobraria o FGTS quando a guia daquelas
        verbas chegasse.

        Sem conta configurada, NÃO lança e avisa. Lançar num lugar
        qualquer é pior que não lançar: some na conciliação e
        ninguém procura.
        """
        self.ensure_one()
        conta_desp = Config.gz_conta_da_finalidade("fgts_despesa")
        conta_pass = Config.gz_conta_da_finalidade("fgts_recolher")
        if not (conta_desp and conta_pass):
            self.message_post(body=_(
                "<b>FGTS não lançado.</b> Configure as contas de "
                "despesa e de recolhimento em Configuração → Contas "
                "da folha. O encargo patronal de 8%% é devido em "
                "qualquer regime, inclusive no Simples."))
            return

        aliquota = self.env["gz.rh.config"].gz_get("gz_rh.fgts_aliquota")
        base = (self.salario_bruto or 0.0) + sum(
            a.valor for a in self.acrescimo_ids
            if a.tipo not in ("ferias", "terco_ferias",
                              "decimo_terceiro", "decimo_adiant"))
        valor = round(base * (aliquota or 8.0) / 100.0, 2)
        if valor <= 0:
            return

        linhas.append((0, 0, {
            "name": _("FGTS %(a).0f%% sobre %(b)s · %(c)s") % {
                "a": aliquota or 8.0, "b": "%.2f" % base, "c": comp},
            "quantity": 1,
            "price_unit": valor,
            "account_id": conta_desp.id,
            "tax_ids": [(5, 0, 0)],
        }))
        linhas.append((0, 0, {
            "name": _("(-) FGTS a recolher · %s") % comp,
            "quantity": 1,
            "price_unit": -valor,
            "account_id": conta_pass.id,
            "tax_ids": [(5, 0, 0)],
        }))

    @staticmethod
    def _gz_quinto_dia_util(competencia):
        """5º dia útil do mês seguinte à competência.

        A CLT art. 459 §1º manda pagar até o 5º DIA ÚTIL, não o dia
        5 corrido. Num mês que começa em sábado a diferença é de dois
        dias — e o título vencia antes de a folha poder ser paga.

        Sábado e domingo saem. Feriado NÃO é tratado: exigiria
        calendário municipal por empresa, e o erro de um feriado
        adianta o vencimento em um dia, o que é conservador. Se vier
        a importar, o `resource.calendar` da empresa é o caminho.
        """
        from datetime import timedelta
        # REGRA LEGAL (26/09/2026): Instrução Normativa MTb nº 1/1989 —
        # na contagem do 5º dia útil o SÁBADO ENTRA; saem o domingo e o
        # feriado. A versão anterior tirava o sábado e não tirava feriado:
        # em setembro/2026 vencia em 07/09 (feriado nacional), dois dias
        # DEPOIS do prazo legal (05/09) — salário em atraso.
        # Feriados nacionais FIXOS; os móveis (Sexta-feira Santa, Corpus
        # Christi) e os municipais ficam de fora — se caírem na contagem,
        # o vencimento antecipa um dia, o lado seguro.
        fixos = {(1, 1), (4, 21), (5, 1), (9, 7), (10, 12), (11, 2),
                 (11, 15), (11, 20), (12, 25)}
        dia = competencia.replace(day=1) + relativedelta(months=1)
        uteis = 0
        while True:
            if dia.weekday() < 6 and (dia.month, dia.day) not in fixos:
                uteis += 1
                if uteis == 5:
                    return dia
            dia += timedelta(days=1)

    def action_gz_gerar_titulo(self):
        """Fatura de fornecedor com UMA LINHA POR RUBRICA.

        Cada item da folha vira uma linha na fatura, classificado na
        conta contábil de `gz.rh.conta.config`. O financeiro recebe
        a fatura em rascunho e vê:

          Salário bruto              3.01.01.07.01.02   R$ 3.200,00
          Horas extras 50%           3.01.01.07.01.02   R$   200,00
          (-) INSS empregado         3.01.01.07.01.02   R$  -400,00
          (-) IRRF                   3.01.01.07.01.02   R$  -150,00
          VT empresa                 3.01.01.07.01.03   R$   100,00
          VR empresa                 3.01.01.07.01.13   R$   100,00
          ─────────────────────────────────────────────────────────
          TOTAL (líquido)                               R$ 3.050,00

        Descontos entram como linha negativa — o total da fatura é
        o líquido, que é o que sai do banco. O financeiro confere,
        lança, paga. A conciliação com o extrato fecha o ciclo.
        """
        Config = self.env["gz.rh.conta.config"]
        # ANTES de qualquer coisa: o holerite confirma o valor?
        # Vem primeiro de propósito — não faz sentido montar linhas de
        # fatura para um número que a contabilidade não confirmou.
        self._gz_exigir_holerite_convergente()
        gerados = self.env["account.move"]

        # Mapa tipo de acréscimo/desconto → finalidade do config
        # Acréscimo → finalidade do config. Usa a conta de salários
        # por padrão; férias e 13º têm conta própria se configurada.
        MAPA_ACRESCIMO = {
            # Proventos → 833, remuneração fixa e seus adicionais
            "horas_extras_50": "salario_bruto",
            "horas_extras_100": "salario_bruto",
            "adicional_noturno": "salario_bruto",
            "dsr": "salario_bruto",
            "insalubridade": "salario_bruto",
            "periculosidade": "salario_bruto",
            "salario_familia": "salario_bruto",
            "retroativo": "salario_bruto",
            # Provisões com conta própria
            "ferias": "ferias",
            "terco_ferias": "ferias",
            "decimo_terceiro": "decimo_terceiro",
            "decimo_adiant": "decimo_terceiro",
            # Bônus e variáveis → 834. A 833 é remuneração fixa; o
            # Fator R soma as duas, então separar não muda o índice
            # e melhora a leitura da DRE.
            "bonus": "bonus_gratificacao",
            "comissao": "bonus_gratificacao",
            "outro_acrescimo": "bonus_gratificacao",
        }
        # ROTEAMENTO POR NATUREZA (20/09/2026).
        #
        # Até aqui TODOS os descontos creditavam a conta de salários.
        # O raciocínio era evitar dupla contagem quando a guia
        # chegasse — risco real, alvo errado.
        #
        # Retenção do empregado NÃO reduz despesa: é obrigação da
        # empresa perante terceiro. Creditando a despesa, a 833 ficava
        # subavaliada em R$ 11.469,98 na competência 08/2026, e o
        # passivo previdenciário não existia no balanço.
        #
        # A cadeia correta, verificada no `guia_lancar` do gz_mcp:
        #   folha  CREDITA 479 → cria a obrigação
        #   guia   DEBITA  479 → baixa ao recolher
        # O `guia_lancar` usa `in_receipt` com valor positivo, que
        # DEBITA. A dupla contagem não acontece.
        #
        # FALTA E ATRASO É EXCEÇÃO, e deliberada: não é retenção, é
        # redução REAL de despesa — a hora não trabalhada não virou
        # obrigação com ninguém. Continua creditando a conta de
        # salários. Quem corrigir "todos os descontos" de uma vez
        # quebra isto sem perceber.
        MAPA_DESCONTO = {
            # Retenções → passivo
            "inss": "inss_retido_clt",
            "irrf": "irrf_retido_clt",
            "emprestimo": "consignado_clt",
            "pensao": "consignado_clt",
            "sindicato": "consignado_clt",
            "plano_saude": "consignado_clt",
            "seguro_vida": "consignado_clt",
            "vt_desconto": "consignado_clt",
            "vr_desconto": "consignado_clt",
            "adiantamento": "consignado_clt",
            "outro_desconto": "consignado_clt",
            # Redução de despesa → continua na conta de salários
            "falta": "salario_bruto",
        }

        for f in self:
            if f.move_id:
                raise UserError(_(
                    "%s já tem o título %s.") % (
                        f.display_name, f.move_id.display_name))
            if f.situacao != "ok":
                rotulo = dict(f._fields["situacao"].selection).get(
                    f.situacao, f.situacao)
                raise UserError(_(
                    "%(f)s está com situação \"%(s)s\" — título só "
                    "sai de folha CONFERIDA.\n\n"
                    "Pendente: ainda não foi conferida com a folha da "
                    "contabilidade.\n"
                    "Divergente: os valores não bateram — corrija "
                    "antes.\n"
                    "Férias/Afastado: a verba desse mês vem em "
                    "documento próprio da contabilidade, não na folha "
                    "mensal.") % {"f": f.display_name, "s": rotulo})
            if f.salario_liquido <= 0:
                raise UserError(_(
                    "%s está com líquido zero ou negativo.")
                    % f.display_name)
            parceiro = f.employee_id.work_contact_id
            if parceiro:
                f._gz_garantir_conta_salarios(parceiro)
            if not parceiro:
                raise UserError(_(
                    "%s não tem contato vinculado. Abra e salve "
                    "o cadastro do funcionário.") % f.employee_id.name)

            comp = f.competencia.strftime("%m/%Y")
            linhas = []

            # 1. Salário bruto
            conta_sal = Config.gz_conta_da_finalidade("salario_bruto")
            linhas.append((0, 0, {
                "name": _("Salário bruto · %s") % comp,
                "quantity": 1,
                "price_unit": f.salario_bruto,
                "tax_ids": [(5, 0, 0)],
                **({"account_id": conta_sal.id} if conta_sal else {}),
            }))

            # 2. Acréscimos (linhas positivas)
            mapa_tipos_acr = dict(_TIPOS_ACRESCIMO)
            for acr in f.acrescimo_ids:
                finalidade = MAPA_ACRESCIMO.get(acr.tipo, "outros_gastos_pessoal")
                conta = Config.gz_conta_da_finalidade(finalidade)
                linhas.append((0, 0, {
                    "name": _("%s · %s") % (
                        mapa_tipos_acr.get(acr.tipo, acr.tipo), comp),
                    "quantity": 1,
                    "price_unit": acr.valor,
                    "tax_ids": [(5, 0, 0)],
                    **({"account_id": conta.id} if conta else {}),
                }))

            # 3. Descontos (linhas NEGATIVAS)
            mapa_tipos_desc = dict(_TIPOS_DESCONTO)
            for desc in f.desconto_ids:
                finalidade = MAPA_DESCONTO.get(desc.tipo, "outros_gastos_pessoal")
                conta = Config.gz_conta_da_finalidade(finalidade)
                linhas.append((0, 0, {
                    "name": _("(-) %s · %s") % (
                        mapa_tipos_desc.get(desc.tipo, desc.tipo), comp),
                    "quantity": 1,
                    "price_unit": -desc.valor,
                    "tax_ids": [(5, 0, 0)],
                    **({"account_id": conta.id} if conta else {}),
                }))

            # 4. Benefícios
            if f.beneficio_vt:
                conta = Config.gz_conta_da_finalidade("vale_transporte")
                linhas.append((0, 0, {
                    "name": _("VT empresa · %s") % comp,
                    "quantity": 1,
                    "price_unit": f.beneficio_vt,
                    "tax_ids": [(5, 0, 0)],
                    **({"account_id": conta.id} if conta else {}),
                }))
            if f.beneficio_vr:
                conta = Config.gz_conta_da_finalidade("vale_refeicao")
                linhas.append((0, 0, {
                    "name": _("VR empresa · %s") % comp,
                    "quantity": 1,
                    "price_unit": f.beneficio_vr,
                    "tax_ids": [(5, 0, 0)],
                    **({"account_id": conta.id} if conta else {}),
                }))
            if f.beneficio_extra:
                conta = Config.gz_conta_da_finalidade("outros_gastos_pessoal")
                linhas.append((0, 0, {
                    "name": _("Valor extra · %s") % comp,
                    "quantity": 1,
                    "price_unit": f.beneficio_extra,
                    "tax_ids": [(5, 0, 0)],
                    **({"account_id": conta.id} if conta else {}),
                }))

            # FGTS PATRONAL (20/09/2026).
            #
            # Único dos quatro defeitos que não se corrige
            # reclassificando: o lançamento simplesmente NÃO EXISTIA.
            # MFU e IMB seguiam sem encargo patronal no balanço; só a
            # FOR tinha, por lançamento manual.
            #
            # 8% são devidos em QUALQUER regime, inclusive no Simples
            # (Lei 8.036/90 art. 15) — o Simples dispensa a cota
            # patronal do INSS, nunca o FGTS.
            #
            # Entra na MESMA fatura, como par débito/crédito que se
            # anula no total: a despesa aumenta, o passivo aparece, e
            # o líquido a pagar ao empregado não muda. Fatura
            # separada exigiria conciliar dois documentos para uma
            # folha só.
            f._gz_linhas_fgts(linhas, Config, comp)

            fim_mes = (f.competencia.replace(day=1)
                       + relativedelta(months=1, days=-1))
            # 5º DIA ÚTIL, não dia 5 corrido (20/09/2026). A CLT
            # art. 459 §1º fala em dia útil; num mês que começa em
            # fim de semana a diferença é de dois dias, e o título
            # vencia antes de a folha poder ser paga.
            venc = f._gz_quinto_dia_util(f.competencia)
            vals_move = {
                    "move_type": "in_invoice",
                    "partner_id": parceiro.id,
                    "invoice_date": fim_mes,
                    "date": fim_mes,
                    "invoice_date_due": venc,
                    # Rótulo pedido pela operação (08/09/2026): quem
                    # abre o extrato ou a lista de contas a pagar
                    # precisa saber, sem clicar, que é salário, de
                    # quem e de qual mês.
                    "ref": _("PGTO SALARIO %(n)s - REF. %(c)s") % {
                        "n": f.employee_id.name, "c": comp},
                    "narration": f._gz_narracao_pagamento(),
                    "invoice_line_ids": linhas,
                }
            # O NÚMERO DA FATURA É O DA FOLHA (09/09/2026).
            #
            # `name` é o número do lançamento — o que aparece na lista
            # de contas a pagar e no extrato. Sem ele, o Odoo pega o
            # próximo da sequência do diário e a fatura fica com um
            # número que não existe em lugar nenhum do RH.
            #
            # Usando o mesmo "ROL/2026/0067", quem vê a fatura acha a
            # folha e vice-versa, sem tabela de correspondência.
            #
            # A sequência já garante unicidade por ano, que é o que o
            # `account.move` exige por diário e empresa.
            numero = f.numero
            if not numero or numero == "/":
                # Folha antiga sem número, ou sequência que falhou.
                # Pedimos um agora em vez de deixar a fatura sair sem
                # número: `account.move` aceitaria e o financeiro
                # ficaria com um lançamento que ninguém acha pelo RH.
                numero = self.env["ir.sequence"].next_by_code(
                    "gz.rh.folha")
                if numero:
                    f.numero = numero
            if numero and numero != "/":
                vals_move["name"] = numero

            # SEM `l10n_latam_document_number` (09/09/2026).
            #
            # O campo é do documento FISCAL, e o `l10n_br` prefixa o
            # valor com o tipo do documento: a folha "ROL/2026/0001"
            # aparecia como "NFe ROL/2026/0001" na fatura.
            #
            # Folha de salário NÃO é nota fiscal. O rótulo não era só
            # feio: dava a entender que existe um documento fiscal por
            # trás do pagamento, e não existe — a contrapartida do
            # salário é o holerite, não uma NF-e.
            #
            # O número da folha continua rastreável: vai no `ref`, que
            # é campo livre e onde a operação já procura ("PGTO
            # SALARIO <nome> - REF. <mês>").
            move = self.env["account.move"].with_company(
                f.company_id).create(vals_move)
            f.move_id = move.id
            f.message_post(body=_(
                "Título <b>%s</b> · %s linha(s) · líquido R$ %.2f.")
                % (move.display_name, len(linhas), f.salario_liquido))
            gerados |= move

        if len(gerados) == 1:
            return {"type": "ir.actions.act_window",
                    "res_model": "account.move",
                    "res_id": gerados.id, "view_mode": "form"}
        return {"type": "ir.actions.act_window",
                "name": _("Títulos da folha"),
                "res_model": "account.move",
                "view_mode": "list,form",
                "domain": [("id", "in", gerados.ids)]}



    def action_gz_adicionar_clts_ativos(self):
        """Cria a folha do mês para todos os CLT ativos, DA LISTA.

        Irmão do `action_gz_adicionar_contratos_ativos` do PJ, e pela
        mesma razão: o `action_gz_gerar_mes` abaixo exige um registro
        já aberto (`ensure_one`), o que serve no formulário e não num
        botão de lista — a lista começa VAZIA, que é o estado em que o
        mês nasce.

        SEM `@api.model`: botão de view sempre manda os ids
        selecionados como primeiro argumento posicional, e um
        `@api.model` os repassa a um método que não os espera. Custou
        um erro em produção no botão equivalente do PJ.

        `self` pode vir vazio e não é problema: o método não lê
        registro nenhum dele — delega ao motor, que usa `self.search`
        e `self.create`, ambos válidos em recordset vazio.

        A COMPETÊNCIA vem do agrupamento quando o operador agrupou por
        mês; sem ele, é o mês corrente. Nunca mês passado: reabrir
        competência fechada por engano é o tipo de coisa que só se
        descobre no fechamento seguinte.
        """
        ctx = self.env.context
        comp = ctx.get("default_competencia") or ctx.get("competencia")
        if comp:
            comp = fields.Date.to_date(comp)
        else:
            # MÊS ANTERIOR, não o corrente (20/09/2026).
            #
            # O ciclo é: competência AGOSTO → contabilidade entrega
            # 02/09 → PIX no 5º dia útil de setembro. Quem clica em
            # setembro quer a folha de AGOSTO.
            #
            # O padrão anterior era o mês corrente, e foi ele que
            # deslocou todo o exercício em um mês: setembro recebeu a
            # folha de agosto e não teria a de setembro. Qualquer
            # leitura mensal de resultado lia o mês anterior.
            #
            # O agrupamento da tela continua tendo precedência: quem
            # agrupou por mês e clicou quer aquele mês.
            comp = (fields.Date.context_today(self).replace(day=1)
                    - relativedelta(months=1))
        return self._gz_gerar_mes(comp.replace(day=1),
                                  self.env.company.id)

    def action_gz_gerar_mes(self):
        """Cria um registro por CLT ativo, a partir de um registro."""
        self.ensure_one()
        return self._gz_gerar_mes(
            self.competencia, self.company_id.id or self.env.company.id)

    def _gz_gerar_mes(self, comp, empresa):
        """O motor, chamado pelas duas portas.

        Extraído em 08/09/2026 para o botão da lista poder reusá-lo
        sem `ensure_one`. A alternativa seria `self.new()` — descartada
        porque não é usada em lugar nenhum desta suíte e a v19 mudou o
        tratamento de registros virtuais. Reusar o caminho que já roda
        há meses custa menos que apostar numa API não exercitada aqui.
        """
        # TODAS AS EMPRESAS DO SELETOR, não só a ativa (09/09/2026).
        #
        # `empresa` recebia `self.env.company.id` — uma só. Mas a
        # LISTA mostra o que a regra de registro permite, que segue o
        # seletor de empresas: com FOR, MFU e IMB ligadas, a tela
        # exibe 22 CLTs e o botão criaria os 5 da ativa.
        #
        # Ver 22 e receber 5 é o pior tipo de resultado: o número sai
        # plausível, a notificação diz "5 registros criados", e a
        # falta só aparece quando alguém não recebe.
        #
        # `env.companies` é o conjunto do seletor; `env.company` é a
        # ativa. A regra que vale aqui é: o botão gera o que a tela
        # mostra.
        empresas = self.env.companies.ids or [empresa]
        clts = self.env["hr.employee"].search([
            ("gz_vinculo", "=", "clt"),
            ("company_id", "in", empresas),
            ("active", "=", True),
        ])
        if not clts:
            raise UserError(_(
                "Nenhum CLT ativo nas empresas selecionadas.\n\n"
                "Confira o vínculo no cadastro dos funcionários, ou "
                "ligue outras empresas no seletor."))

        existentes = set(self.search([
            ("employee_id", "in", clts.ids),
            ("competencia", "=", comp),
        ]).mapped("employee_id").ids)

        # Uma chamada de `create` com a lista inteira, não N chamadas
        # (09/09/2026). Com 22 a diferença é pequena; o padrão é que
        # importa, e `create` em laço é o começo de todo problema de
        # escala nesta base.
        #
        # Bug corrigido em 06/09/2026: gravava em salario_liquido, que
        # é COMPUTED — o valor era descartado e o bruto ficava zero em
        # todo registro gerado pelo botão.
        lote = []
        for emp in clts:
            if emp.id in existentes:
                continue
            vals = {
                "employee_id": emp.id,
                "competencia": comp,
                # A empresa é a DO FUNCIONÁRIO, não a ativa: gerar
                # folha de gente da MFU dentro da FOR misturaria as
                # contabilidades.
                "company_id": emp.company_id.id,
            }
            vals.update(self._gz_dados_do_cadastro(emp))
            lote.append(vals)
        criadas = self.create(lote) if lote else self.browse()

        por_empresa = {}
        for f in criadas:
            nome = f.company_id.display_name
            por_empresa[nome] = por_empresa.get(nome, 0) + 1
        detalhe = " · ".join("%s: %s" % (n, q)
                             for n, q in sorted(por_empresa.items()))
        msg = _("%(c)s folha(s) criada(s) para %(m)s.") % {
            "c": len(criadas), "m": comp.strftime("%m/%Y")}
        if detalhe:
            msg += "\n" + detalhe
        if existentes:
            msg += _("\n%s já existia(m).") % len(existentes)
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Fechamento da Folha"),
                "message": msg,
                "type": "success",
                "next": {"type": "ir.actions.act_window_close"},
            },
        }


class GzRhFolhaAcrescimo(models.Model):
    _name = "gz.rh.folha.acrescimo"
    _description = "Acréscimo na folha CLT"
    _order = "tipo"

    folha_id = fields.Many2one(
        "gz.rh.folha", required=True, ondelete="cascade", index=True)
    tipo = fields.Selection(
        _TIPOS_ACRESCIMO, string="Tipo", required=True,
        default="horas_extras_50")
    horas = fields.Float(
        string="Horas",
        help="Para extras: quantidade de horas pagas. Ao conferir a "
             "folha, essas horas SAEM do banco — pagar e manter o "
             "crédito seria pagar duas vezes.")
    descricao = fields.Char(
        string="Descrição",
        help="Detalhe quando o tipo for 'Outro'.")
    valor = fields.Monetary(
        string="Valor", required=True,
        currency_field="currency_id")
    currency_id = fields.Many2one(
        related="folha_id.currency_id")


class GzRhFolhaDesconto(models.Model):
    _name = "gz.rh.folha.desconto"
    _description = "Desconto na folha CLT"
    _order = "tipo"

    folha_id = fields.Many2one(
        "gz.rh.folha", required=True, ondelete="cascade", index=True)
    tipo = fields.Selection(
        _TIPOS_DESCONTO, string="Tipo", required=True,
        default="inss")
    horas = fields.Float(
        string="Horas",
        help="Para falta/atraso: horas descontadas. Ao conferir, o "
             "banco recebe um crédito igual — a falta descontada em "
             "dinheiro NÃO pode também deixar o banco negativo "
             "(dupla punição).")
    descricao = fields.Char(
        string="Descrição",
        help="Detalhe quando o tipo for 'Outro'.")
    valor = fields.Monetary(
        string="Valor", required=True,
        currency_field="currency_id")
    currency_id = fields.Many2one(
        related="folha_id.currency_id")

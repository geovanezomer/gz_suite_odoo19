# -*- coding: utf-8 -*-
"""Plano comercial do convênio — adesão, permanência, dependentes e prazos.

POR QUE EXISTE (22/09/2026)
===========================
O convênio tinha mensalidade e valor por dependente, e mais nada. Uma
família cadastrava pai, mãe e filho e, dois meses depois, trocava o filho
pela avó com tratamento pendente: a avó usava tudo no dia seguinte, pelo
mesmo preço, e podia ser trocada de novo no mês seguinte.

A REGRA CENTRAL
===============
**Incluir pagando é sempre livre. O que se limita é a SUBSTITUIÇÃO.** Quem
entra na família é quem o titular autoriza a cobrar na conta de energia —
parentesco não importa. Uma inclusão é TROCA quando acontece depois de
uma exclusão no período; inclusão sem exclusão é família crescendo, e a
mensalidade cresce junto.

O QUE É CONGELADO
=================
O plano fica gravado no vínculo na adesão. Mudar o plano cria uma VERSÃO
nova, que vale para as adesões seguintes: quem aderiu com permanência de
12 meses não passa a ter 24 porque a regra mudou — é o mesmo princípio
do preço congelado no atendimento, e é o que o CDC exige.

VOCABULÁRIO
===========
"Carência" é termo da lei de planos de saúde (Lei 9.656/98). Este produto
é convênio de DESCONTO: o que há é um PRAZO PARA USO DO DESCONTO. Durante
o prazo a pessoa é atendida normalmente, pelo preço particular — o prazo
muda o preço, não o acesso.
"""
from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from .gz_marcas import gz_marca

#: Campos que definem o CONTRATO. Mudá-los num plano já usado mudaria a
#: regra de quem aderiu com a anterior — por isso exigem versão nova.
CAMPOS_CONTRATUAIS = {
    "convenio_id", "taxa_adesao", "taxa_inclusao_dependente",
    "cobrar_taxas_em", "permanencia_meses", "multa_modelo",
    "multa_percentual", "multa_valor_fixo", "dependentes_max",
    "trocas_max", "trocas_periodo_meses", "quarentena_reinclusao_dias",
    "prazo_ids",
    "teto_incluidos_mes", "teto_procedimento_ids",
    "consultas_futuras_max", "faltas_max", "faltas_periodo_dias",
}


#: Q9: o texto-padrão do produto (parecer jurídico D4, o mesmo número do 20) — AVISO, não trava
PERMANENCIA_PADRAO_MAXIMA = 12
MULTA_PADRAO_TETO = 20.0


class GzClinicaPlanoComercial(models.Model):
    _name = "gz.clinica.plano.comercial"
    _description = "Plano comercial do convênio"
    _order = "convenio_id, vigencia_inicio desc, id desc"

    name = fields.Char(string="Plano", required=True, help="Nome que a recepção vê ao escolher o plano (ex.: Família 12 meses).")
    convenio_id = fields.Many2one(
        "res.partner", string="Convênio", required=True, index=True,
        ondelete="cascade", domain=[("is_convenio", "=", True)], help="Convênio ao qual o plano pertence. Um convênio pode ter várias versões de plano.")
    vigencia_inicio = fields.Date(
        string="Vale para adesões a partir de", required=True,
        default=fields.Date.context_today, help="Adesões a partir desta data usam este plano. Quem aderiu antes continua no plano que aceitou.")
    active = fields.Boolean(default=True)
    currency_id = fields.Many2one(
        "res.currency", default=lambda s: s.env.company.currency_id)

    # ── Adesão ──────────────────────────────────────────────────────
    # Dono, 28/11/2026 01:39: "taxa de adesão e taxa de inclusão de dependente = 0 em todos os
    # planos e unidades" (obra 2811). O padrão é 0 e a migração `post-taxas_zero.py` zerou os
    # planos que existiam. Os campos continuam configuráveis por plano ("Nova versão"); com 0, as
    # telas dizem "inclusão sem taxa" (`_gz_frase_inclusao`) e o termo de adesão não mostra a linha.
    taxa_adesao = fields.Monetary(
        string="Taxa de adesão (titular)", default=0.0,
        help="Cobrada uma vez, na adesão do titular. Zero (o padrão) = sem taxa.")
    taxa_inclusao_dependente = fields.Monetary(
        string="Taxa de inclusão por dependente", default=0.0,
        help="Cobrada a cada dependente incluído — inclusive na troca. Zero (o padrão) = sem taxa.")
    cobrar_taxas_em = fields.Selection([
        ("conta_energia", "Na conta de energia (informar à cooperativa)"),
        ("recepcao", "Na recepção (gera fatura)"),
    ], string="Cobrar taxas e multa", default="conta_energia",
        required=True,
        help="A MULTA nunca vai na conta de energia: o associado pode "
             "cancelar direto com a distribuidora, e a cobrança da multa "
             "precisa ser separada. Sempre gera fatura quando houver "
             "produto configurado.")
    produto_taxa_id = fields.Many2one(
        "product.product", string="Produto das taxas e multa",
        domain=[("type", "=", "service")],
        help="Serviço usado nas faturas de taxa e de multa. Sem ele, o "
             "valor fica só no histórico do contrato.")

    # ── Permanência mínima ─────────────────────────────────────────
    permanencia_meses = fields.Integer(
        string="Permanência mínima (meses)",
        help="Zero = sem permanência. Contada do início do contrato da "
             "família, que sobrevive à transferência de titularidade.")
    multa_modelo = fields.Selection([
        ("nenhuma", "Sem multa"),
        ("proporcional", "Proporcional aos meses restantes"),
        ("fixa", "Valor fixo"),
    ], string="Saída antes do prazo", default="nenhuma", required=True, help="O que acontece quando a família sai antes da permanência mínima. Proporcional: mensalidade × meses restantes.")
    multa_percentual = fields.Float(
        string="% das mensalidades restantes", default=100.0,
        help="Multa = mensalidade da família × meses restantes × este %.")
    multa_valor_fixo = fields.Monetary(string="Multa fixa", help="Valor único cobrado na saída antecipada, qualquer que seja o tempo restante.")

    # ── Dependentes ────────────────────────────────────────────────
    dependentes_max = fields.Integer(
        string="Máximo de dependentes", help="Zero = sem limite.")
    trocas_max = fields.Integer(
        string="Trocas permitidas", default=1,
        help="Substituições (excluir um e incluir outro) no período.")
    trocas_periodo_meses = fields.Integer(
        string="Período das trocas (meses)", default=12, help="Janela em que as trocas são contadas (ex.: 12 = no máximo N trocas a cada 12 meses).")
    # Dono, 24/11/2026 19:09: "não podemos colocar ninguém em quarentena" — o padrão passou de 180
    # para 0 (a migração 19.0.85.7.0/post-quarentena_zero.py zerou os planos que existiam). O campo
    # continua configurável; o que segura o vaivém sem deixar ninguém de fora são as trocas, a
    # permanência e a multa (a taxa de inclusão também é 0 desde 28/11/2026, obra 2811).
    quarentena_reinclusao_dias = fields.Integer(
        string="Quarentena para reincluir (dias)", default=0,
        help="Quem saiu da família só volta depois deste prazo. Zero (o padrão) = sem quarentena: "
             "a pessoa volta na hora, contando como substituição (e com a taxa de inclusão, se o "
             "plano tiver uma).")
    # Obra 0512 (regra do dependente, dono 05/12/2026): "idade máxima do dependente" e "ao atingir
    # a idade" saíram — dependente é qualquer um que o titular inclua, de qualquer idade, e nunca
    # sai sozinho. O Odoo APAGA as colunas no fim da atualização (RA-7/REV-3: `_process_end` →
    # `_drop_column`); a migração 19.0.85.9.0 loga antes o que havia (os 6 planos tinham 0).

    # ── Limites de uso (22/09/2026) ────────────────────────────────
    teto_incluidos_mes = fields.Integer(
        string="Teto de incluídos por mês",
        help="Quantos procedimentos 'incluídos' cada pessoa usa por mês "
             "sem custo. Acima do teto, o procedimento sai pelo preço "
             "particular — o atendimento não é bloqueado. Zero = sem teto.")
    teto_procedimento_ids = fields.Many2many(
        "gz.clinica.procedimento", "gz_plano_teto_procedimento_rel",
        "plano_id", "procedimento_id", string="Procedimentos do teto",
        help="Quais incluídos contam no teto. Vazio = todos os incluídos.")
    consultas_futuras_max = fields.Integer(
        string="Consultas futuras por pessoa",
        help="Quantas consultas marcadas ao mesmo tempo a pessoa pode ter "
             "pelo portal ou app. A recepção pode marcar além, vendo o "
             "aviso. Zero = sem limite.")
    faltas_max = fields.Integer(
        string="Faltas toleradas",
        help="Com este número de faltas no período, o agendamento pelo "
             "portal e app fica suspenso; a recepção continua marcando. "
             "Zero = sem controle de faltas.")
    faltas_periodo_dias = fields.Integer(
        string="Período das faltas (dias)", default=90,
        help="Janela em que as faltas são contadas.")

    # ── Prazo para uso do desconto ────────────────────────────────
    prazo_ids = fields.One2many(
        "gz.clinica.plano.prazo", "plano_id",
        string="Prazos para uso do desconto", help="Dias após a adesão de CADA pessoa até o desconto valer. Durante o prazo ela é atendida pelo preço particular.")

    vinculo_ids = fields.One2many(
        "gz.clinica.paciente.convenio", "plano_id", string="Vínculos", help="Pessoas que aderiram com este plano. Com vínculos, as regras ficam congeladas.")
    vinculo_count = fields.Integer(compute="_compute_vinculo_count", help="Quantas pessoas aderiram com este plano.")

    @api.depends("vinculo_ids")
    def _compute_vinculo_count(self):
        for plano in self:
            plano.vinculo_count = len(plano.vinculo_ids)

    # Q9 (dono, 12/11 07:51; no 20 é trava, `_check_permanencia_e_multa`, parecer jurídico D4):
    # acima do texto-padrão do produto — permanência de até 12 meses, multa de até 20% das
    # mensalidades que faltam — o plano GRAVA e mostra o aviso. A decisão é do advogado da casa,
    # não do sistema.
    gz_aviso_juridico = fields.Char(
        "Aviso jurídico", compute="_compute_gz_aviso_juridico",
        help="Aparece quando a permanência ou a multa passam do texto-padrão do produto. Não "
             "impede gravar: confira com o advogado.")

    @api.depends("permanencia_meses", "multa_modelo", "multa_percentual")
    def _compute_gz_aviso_juridico(self):
        for plano in self:
            partes = []
            if (plano.permanencia_meses or 0) > PERMANENCIA_PADRAO_MAXIMA:
                partes.append(_("permanência de %(n)s meses (o texto-padrão vai até %(max)s "
                                "meses)") % {"n": plano.permanencia_meses,
                                             "max": PERMANENCIA_PADRAO_MAXIMA})
            if plano.multa_modelo == "proporcional" and plano.permanencia_meses and \
                    (plano.multa_percentual or 0.0) > MULTA_PADRAO_TETO:
                partes.append(_("multa de %(p)s%% das mensalidades que faltam (o texto-padrão vai "
                                "até %(max)s%%)") % {"p": "%g" % plano.multa_percentual,
                                                    "max": "%g" % MULTA_PADRAO_TETO})
            plano.gz_aviso_juridico = (_("Acima do texto-padrão do produto: %s. Confira com o "
                                         "advogado antes de usar.") % "; ".join(partes)
                                       if partes else False)

    @api.constrains("permanencia_meses", "trocas_max", "dependentes_max",
                    "quarentena_reinclusao_dias", "multa_percentual", "trocas_periodo_meses",
                    "teto_incluidos_mes", "consultas_futuras_max",
                    "faltas_max", "faltas_periodo_dias")
    def _check_nao_negativos(self):
        for plano in self:
            if min(plano.permanencia_meses, plano.trocas_max,
                   plano.dependentes_max, plano.quarentena_reinclusao_dias,
                   plano.multa_percentual,
                   plano.trocas_periodo_meses, plano.teto_incluidos_mes,
                   plano.consultas_futuras_max, plano.faltas_max,
                   plano.faltas_periodo_dias) < 0:
                raise ValidationError(_(
                    "Os limites do plano não podem ser negativos."))

    def write(self, vals):
        if CAMPOS_CONTRATUAIS & set(vals) and not gz_marca(
                self.env, "gz_plano_sem_versao"):
            usados = self.filtered("vinculo_ids")
            if usados:
                raise UserError(_(
                    "O plano %s já tem associados. Mudar a regra mudaria "
                    "o contrato de quem aderiu com ela.\n\nUse \"Nova "
                    "versão\": ela vale para as próximas adesões, e quem "
                    "já aderiu continua na regra que aceitou."
                ) % usados[0].name)
        return super().write(vals)

    def unlink(self):
        if self.filtered("vinculo_ids"):
            raise UserError(_(
                "Plano com associados não se exclui — arquive-o. Os "
                "vínculos guardam a regra que aceitaram."))
        return super().unlink()

    def action_nova_versao(self):
        """Copia o plano como versão nova, vigente a partir de hoje."""
        self.ensure_one()
        nova = self.copy({
            "name": _("%s (nova versão)") % self.name,
            "vigencia_inicio": fields.Date.context_today(self),
            "teto_procedimento_ids": [(6, 0, self.teto_procedimento_ids.ids)],
            "prazo_ids": [(0, 0, {
                "dias": p.dias, "aplica_todos": p.aplica_todos,
                "procedimento_ids": [(6, 0, p.procedimento_ids.ids)],
                "descricao": p.descricao,
            }) for p in self.prazo_ids],
        })
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name, "res_id": nova.id,
            "view_mode": "form", "target": "current",
        }

    @api.private
    @api.model
    def gz_vigente(self, convenio, data=None):
        """O plano que vale para uma adesão nesta data."""
        if not convenio:
            return self.browse()
        return self.sudo().search([
            ("convenio_id", "=", convenio.id),
            ("vigencia_inicio", "<=", data or fields.Date.context_today(
                self)),
        ], order="vigencia_inicio desc, id desc", limit=1)

    def gz_dias_prazo(self, procedimento):
        """Maior prazo que se aplica a este procedimento (0 = nenhum)."""
        self.ensure_one()
        dias = [p.dias for p in self.prazo_ids
                if p.aplica_todos or procedimento in p.procedimento_ids]
        return max(dias or [0])


class GzClinicaPlanoPrazo(models.Model):
    _name = "gz.clinica.plano.prazo"
    _description = "Prazo para uso do desconto"
    _order = "dias"

    plano_id = fields.Many2one(
        "gz.clinica.plano.comercial", required=True, ondelete="cascade", help="Plano ao qual o prazo pertence.")
    descricao = fields.Char(string="Descrição", help="Nome do prazo para a recepção (ex.: Exames, Odontologia).")
    dias = fields.Integer(string="Dias após a adesão", required=True, help="Dias contados da adesão da pessoa. Quem entra por troca começa do zero.")
    aplica_todos = fields.Boolean(
        string="Todos os procedimentos",
        help="Vale para qualquer procedimento, além dos listados.")
    procedimento_ids = fields.Many2many(
        "gz.clinica.procedimento", "gz_plano_prazo_procedimento_rel",
        "prazo_id", "procedimento_id", string="Procedimentos", help="Procedimentos sujeitos a este prazo. Vale o maior prazo entre os que se aplicam.")

    @api.constrains("dias")
    def _check_dias(self):
        for prazo in self:
            if prazo.dias < 0:
                raise ValidationError(_("O prazo não pode ser negativo."))

    def _gz_conferir_congelado(self, planos):
        if planos.filtered("vinculo_ids") and \
                not gz_marca(self.env, "gz_plano_sem_versao"):
            raise UserError(_(
                "Este prazo pertence a um plano com associados. Crie uma "
                "nova versão do plano para mudar a regra."))

    @api.model_create_multi
    def create(self, vals_list):
        # Criar ou apagar prazo direto (API, importação) contornava o
        # congelamento que o `write` do plano garante.
        self._gz_conferir_congelado(self.env["gz.clinica.plano.comercial"]
                                    .browse([v["plano_id"] for v in vals_list
                                             if v.get("plano_id")]))
        return super().create(vals_list)

    def write(self, vals):
        self._gz_conferir_congelado(self.mapped("plano_id"))
        return super().write(vals)

    def unlink(self):
        self._gz_conferir_congelado(self.mapped("plano_id"))
        return super().unlink()


class GzClinicaVinculoEvento(models.Model):
    """Histórico do contrato — IMUTÁVEL.

    É o que permite contar trocas e quarentena, e provar a regra numa
    discussão com o associado. `write`/`unlink` bloqueados no MODELO:
    ACL não alcança o administrador (mesma lição do acesso.log).
    """
    _name = "gz.clinica.vinculo.evento"
    _description = "Evento do contrato do convênio"
    _order = "data desc, id desc"

    vinculo_id = fields.Many2one(
        "gz.clinica.paciente.convenio", required=True, index=True,
        ondelete="restrict", help="Vínculo do convênio ao qual o evento se refere.")
    paciente_id = fields.Many2one("res.partner", index=True, required=True,
                                  ondelete="restrict", help="Pessoa afetada pelo evento.")
    titular_id = fields.Many2one("res.partner", string="Titular",
                                 index=True, help="Titular da família no momento do evento — é por ele que as trocas são contadas.")
    convenio_id = fields.Many2one("res.partner", string="Convênio", help="Convênio do vínculo.")
    plano_id = fields.Many2one("gz.clinica.plano.comercial", help="Plano em vigor para o vínculo no momento do evento.")
    tipo = fields.Selection([
        ("adesao", "Adesão"),
        ("inclusao", "Inclusão de dependente"),
        ("exclusao", "Exclusão de dependente"),
        ("transferencia", "Transferência de titularidade"),
        ("reajuste", "Reajuste"),
        ("cancelamento", "Cancelamento"),
        ("multa", "Multa por saída antecipada"),
        # a idade máxima saiu na obra 0512; os dois tipos ficam para o histórico (e o relatório de
        # saídas do balcão ainda os lê)
        ("aviso_idade", "Aviso de idade máxima"),
        ("saida_idade", "Saída por idade máxima"),
        ("aceite", "Aceite do contrato"),
        # FR3 (22/10/2026, D-R4): o termo aditivo assinado mudou dados do titular ou dos
        # dependentes (`gz_aplicar_aditivo`, models/aditivo.py). Permanência e multa não mudam.
        ("aditivo", "Aditivo ao contrato"),
        # Obra 2011, onda 3, O3B (25/11/2026; PLANO_O3 §2, C10): o dado do cadastro que muda SEM
        # termo (D2: endereço, sexo, grafia do nome). O tipo nasce no Tempo 1; quem o grava é o
        # Tempo 3 (`_gz_aplicar_dados_livres` e a ficha do parceiro). O antes/depois vai em
        # `gz_mudancas`.
        ("correcao", "Dado do cadastro corrigido (sem termo)"),
    ], required=True, index=True, help="O que aconteceu no contrato. Exclusão seguida de inclusão no período conta como troca.")
    eh_troca = fields.Boolean(
        string="Troca", help="Inclusão que substituiu uma exclusão.")
    # CLI-2 (pacote 0811p, 12/11/2026; o mesmo nome do 20): a exclusão que a família não escolheu
    # (mudar de titular, sair para ter o próprio contrato, sair a pedido próprio) não conta como troca.
    gz_sem_troca = fields.Boolean(
        string="Não conta como troca", readonly=True,
        help="Saída que a família não escolheu (o dependente mudou de titular, saiu para ter o "
             "próprio contrato ou a pedido próprio): não gasta a troca de dependente.")
    data = fields.Datetime(default=fields.Datetime.now, required=True,
                           index=True, help="Quando o evento foi registrado. Base das contagens de troca e quarentena.")
    usuario_id = fields.Many2one(
        "res.users", default=lambda s: s.env.uid, string="Por", help="Quem registrou o evento.")
    motivo = fields.Text( help="Por que aconteceu — informado por quem fez ou pela regra que disparou.")
    valor = fields.Monetary( help="Taxa ou multa associada ao evento, quando houver.")
    currency_id = fields.Many2one(
        "res.currency", default=lambda s: s.env.company.currency_id)
    fatura_id = fields.Many2one("account.move", string="Fatura", help="Fatura gerada pela taxa ou multa, quando o plano cobra na recepção.")
    # O3B (onda 3, C10): o que mudou no cadastro, campo a campo — a base da trava cumulativa de
    # identidade (2 ou mais de nome/nascimento/CPF em 12 meses = outra pessoa, Tempo 3). Lista de
    # {"paciente_id", "campo", "antes", "depois"}, gravada no `create` (o `write` do evento continua
    # bloqueado) dos eventos "aditivo" e "correcao". LGPD (risco 5 do plano): antes/depois de dado
    # pessoal, legível só pelo administrador da clínica e pelo do sistema; os valores ficam
    # inteiros (a política da suíte: nunca mascarar com asterisco no sistema — quem não pode ver,
    # não vê o campo). O aditivo assinado antes deste campo não o tem: o histórico começa no deploy.
    gz_mudancas = fields.Json(
        string="O que mudou (antes → depois)", readonly=True,
        groups="gz_clinica.group_gestor,base.group_system",
        help="Cada dado do cadastro que este evento mudou, com o valor de antes e o de depois.")

    def write(self, vals):
        # O3B: o antes/depois nasce no `create` e não muda NUNCA — nem pelo caminho de sistema
        # (a marca `gz_evento_sistema` não reescreve a prova do que mudou).
        if not gz_marca(self.env, "gz_evento_sistema") or "gz_mudancas" in vals:
            raise UserError(_(
                "O histórico do contrato não se altera — registre um "
                "evento novo."))
        return super().write(vals)

    def unlink(self):
        raise UserError(_("O histórico do contrato não se apaga."))

# -*- coding: utf-8 -*-
"""
Plano de Tratamento com orçamento por procedimento.

Fluxo real de clínica odontológica:
  1. Dentista examina → preenche odontograma
  2. A partir dos dentes com problema, monta o plano de tratamento
  3. Cada item tem procedimento, dente, quantidade e valor
  4. Paciente recebe o orçamento impresso e decide
  5. Conforme executa, marca cada item como concluído

Aplica-se também à medicina (procedimentos ambulatoriais), por isso
o modelo não é exclusivo de odontologia.
"""
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Domain
from odoo.tools import SQL

from .gz_rastro import registrar_na_ficha

#: Estados de consulta que já não vão acontecer: não contam como "consulta
#: futura" do tratamento.
ESTADOS_ENCERRADOS = ("finalizada", "cancelada", "falta")
#: Estados do plano em que há tratamento a fazer (e sessão a agendar).
ESTADOS_EM_TRATAMENTO = ("aprovado", "em_execucao")


class PlanoTratamento(models.Model):
    _name = "gz.clinica.plano.tratamento"
    _description = "Plano de Tratamento"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "data desc, id desc"

    name = fields.Char("Número", default="Novo", copy=False, readonly=True, help="Número do plano de tratamento.")

    paciente_id = fields.Many2one(
        "res.partner", string="Paciente", required=True,
        domain=[("is_paciente", "=", True)], tracking=True, help="Paciente do plano.")
    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta de Origem",
        help="Consulta em que este plano foi elaborado.",
    )
    odontograma_id = fields.Many2one(
        "gz.clinica.odontograma", string="Odontograma",
        help="Odontograma que embasou este plano — permite ao paciente "
             "ver o mapa junto com o orçamento.",
    )
    profissional_id = fields.Many2one(
        "hr.employee", string="Profissional Responsável",
        domain=[("is_profissional_saude", "=", True)], tracking=True, help="Profissional responsável pelo plano.")
    company_id = fields.Many2one(
        "res.company", string="Filial", required=True,
        default=lambda self: self.env.company,
        help="Unidade em que o plano foi feito.",
    )

    data = fields.Date("Data do Plano", default=fields.Date.context_today, help="Data do plano.")
    validade = fields.Date(
        "Válido até",
        help="Data limite para o paciente aceitar o orçamento nas "
             "condições apresentadas.",
    )

    financeiro_habilitado = fields.Boolean(
        related="company_id.gz_habilitar_financeiro",
        string="Financeiro Habilitado",
    )

    estado = fields.Selection(
        [
            ("rascunho", "Rascunho"),
            ("apresentado", "Apresentado ao Paciente"),
            ("aprovado", "Aprovado"),
            ("em_execucao", "Em Execução"),
            ("concluido", "Concluído"),
            ("recusado", "Recusado"),
        ],
        string="Status", default="rascunho", tracking=True, help="Rascunho, apresentado, aprovado, em execução, concluído ou recusado.")

    # Upgrade clínico (R3, REL-15): gravadas em `action_apresentar`,
    # `action_aprovar` e `action_recusar` — é o que dá a conversão do
    # orçamento por período (de apresentação) e o tempo até a decisão.
    # Voltar a rascunho desfaz as três: o plano deixou de estar
    # apresentado. Planos anteriores ao upgrade: ver
    # `_gz_preencher_datas_do_historico`.
    data_apresentacao = fields.Datetime(
        string="Apresentado em", readonly=True, copy=False,
        help="Quando o plano foi apresentado ao paciente.")
    data_decisao = fields.Datetime(
        string="Decidido em", readonly=True, copy=False,
        help="Quando o paciente aprovou ou recusou o plano.")
    motivo_recusa = fields.Char(
        string="Motivo da recusa", readonly=True, copy=False,
        help="O que o paciente disse ao recusar o plano.")
    gz_tem_consulta_futura = fields.Boolean(
        string="Tem consulta marcada", compute="_compute_gz_tem_consulta_futura",
        search="_search_gz_tem_consulta_futura",
        help="Há consulta do paciente de hoje em diante com o profissional "
             "do plano, ou uma sessão de procedimento com qualquer "
             "profissional. Canceladas, faltas e as de dias anteriores não "
             "contam. A mesma regra do motivo \"Tratamento sem "
             "agendamento\" dos Contatos a fazer.")

    linha_ids = fields.One2many(
        "gz.clinica.plano.tratamento.linha", "plano_id", string="Procedimentos", help="Procedimentos propostos, com preço do convênio quando houver.")

    observacoes = fields.Text(
        "Observações",
        help="Orientações ao paciente, sequência recomendada de execução, "
             "condições de pagamento.",
    )

    currency_id = fields.Many2one(
        "res.currency", default=lambda self: self.env.company.currency_id,
        required=True, help="Moeda dos valores do plano.",
    )

    # ── Totais ──
    valor_total = fields.Monetary(
        "Valor Total", compute="_compute_totais", store=True, help="Soma dos procedimentos.")
    valor_desconto = fields.Monetary("Desconto", tracking=True, help="Desconto concedido sobre o total.")
    valor_final = fields.Monetary(
        "Valor Final", compute="_compute_totais", store=True, help="Total menos o desconto — o valor apresentado ao paciente.")
    valor_executado = fields.Monetary(
        "Já Executado", compute="_compute_totais", store=True, help="Valor dos procedimentos já feitos.")
    valor_pendente = fields.Monetary(
        "A Executar", compute="_compute_totais", store=True, help="Valor que ainda falta executar.")

    total_procedimentos = fields.Integer(
        compute="_compute_totais", store=True, help="Quantidade de procedimentos do plano.")
    total_concluidos = fields.Integer(
        compute="_compute_totais", store=True, help="Procedimentos já executados.")
    percentual_concluido = fields.Float(
        "% Concluído", compute="_compute_totais", store=True, help="Quanto do plano já foi feito.")

    @api.depends("linha_ids", "linha_ids.valor_total",
                 "linha_ids.executado", "valor_desconto")
    def _compute_totais(self):
        for rec in self:
            total = sum(rec.linha_ids.mapped("valor_total"))
            executado = sum(
                rec.linha_ids.filtered("executado").mapped("valor_total")
            )
            rec.valor_total = total
            rec.valor_final = total - (rec.valor_desconto or 0.0)
            rec.valor_executado = executado
            rec.valor_pendente = total - executado
            rec.total_procedimentos = len(rec.linha_ids)
            rec.total_concluidos = len(rec.linha_ids.filtered("executado"))
            rec.percentual_concluido = (
                (rec.total_concluidos / rec.total_procedimentos * 100)
                if rec.total_procedimentos else 0.0
            )

    # ══════════════════════════════════════════════════════════
    # Consulta futura do tratamento (REL-15, "Aprovados sem consulta
    # futura"; Contatos a fazer pode usar a mesma regra)
    # ══════════════════════════════════════════════════════════

    @api.model
    def _gz_sql_consulta_do_tratamento(self, plano, desde):
        """Predicado SQL (`EXISTS`): o paciente do plano tem consulta EM
        ABERTO, de `desde` em diante, que serve ao tratamento — com o
        profissional do plano, ou do tipo "Sessão de procedimento" com
        qualquer profissional.

        FONTE ÚNICA de "tratamento aprovado sem consulta futura"
        (integrador da onda 2): o filtro "Aprovados sem consulta futura" do
        REL-15 (`gz_tem_consulta_futura`, abaixo) e o motivo "tratamento"
        dos Contatos a fazer (`contato_pendente.py`, R2) chamam este
        predicado. Antes os Contatos escondiam o plano de quem tinha
        QUALQUER consulta marcada (uma consulta médica sumia com o
        tratamento dentário parado da lista), enquanto o relatório o
        mostrava — a recepção e o gestor viam números diferentes.

        A comparação é entre colunas das duas tabelas (o profissional da
        consulta = o do plano): um domínio não a expressa, por isso SQL.

        :param plano: alias da tabela de planos na consulta de quem chama.
        :param desde: início da janela (UTC) — `SQL` com a coluna de quem
            chama (o início do dia local de cada filial) ou um valor.
        """
        return SQL(
            """EXISTS (
                   SELECT 1 FROM %(consultas)s f
                    WHERE f.paciente_id = %(paciente)s
                      AND f.data_hora >= %(desde)s
                      AND f.estado NOT IN %(encerrados)s
                      AND (f.profissional_id = %(profissional)s
                           OR f.tipo_visita = %(sessao)s))""",
            consultas=SQL.identifier(self.env["gz.clinica.consulta"]._table),
            paciente=SQL.identifier(plano, "paciente_id"),
            profissional=SQL.identifier(plano, "profissional_id"),
            desde=desde, encerrados=ESTADOS_ENCERRADOS, sessao="sessao")

    def _gz_sql_planos_com_consulta_futura(self, ids=None):
        """SELECT dos planos cujo paciente tem consulta, de HOJE em diante,
        que serve ao tratamento (`_gz_sql_consulta_do_tratamento`).

        "Hoje" é o início do dia local da filial do plano — o mesmo marco
        dos Contatos a fazer: a sessão desta manhã que ainda está aberta
        (paciente na cadeira, falta ainda não marcada) conta como marcada.
        As datas saem do Python, por filial (`_gz_hoje`, `_gz_para_utc`),
        numa tabela `VALUES`; o SQL não recalcula fuso.
        Devolve só ids de plano — as regras de acesso do plano continuam
        valendo na busca que o usa.
        """
        Consulta = self.env["gz.clinica.consulta"]
        Consulta.flush_model(["paciente_id", "profissional_id", "data_hora",
                              "estado", "tipo_visita"])
        self.flush_model(["paciente_id", "profissional_id", "company_id"])
        inicio_do_dia = SQL(", ").join(
            SQL("(%s, %s::timestamp)", empresa.id, Consulta._gz_para_utc(
                empresa._gz_hoje(), 0.0, company=empresa))
            for empresa in self.env["res.company"].sudo().search([]))
        filtro = SQL("AND p.id IN %s", tuple(ids)) if ids else SQL()
        return SQL(
            """SELECT p.id FROM %(planos)s p
                 JOIN (VALUES %(inicio_do_dia)s) AS e(company_id, hoje_ini)
                   ON e.company_id = p.company_id
                WHERE %(com_consulta)s
                %(filtro)s""",
            planos=SQL.identifier(self._table), inicio_do_dia=inicio_do_dia,
            com_consulta=self._gz_sql_consulta_do_tratamento(
                "p", SQL("e.hoje_ini")),
            filtro=filtro)

    def _compute_gz_tem_consulta_futura(self):
        ids = [i for i in self.ids if i]
        com = set()
        if ids:
            com = {linha[0] for linha in self.env.execute_query(
                self._gz_sql_planos_com_consulta_futura(ids))}
        for rec in self:
            rec.gz_tem_consulta_futura = rec.id in com

    def _search_gz_tem_consulta_futura(self, operator, value):
        """`= True`/`= False` chegam aqui como `in`; `!=` o Odoo resolve
        negando este domínio."""
        if operator != "in":
            return NotImplemented
        valores = set(value)
        if valores >= {True, False}:
            return Domain.TRUE
        com = Domain("id", "in", self._gz_sql_planos_com_consulta_futura())
        if True in valores:
            return com
        if False in valores:
            return ~com
        return Domain.FALSE

    # ══════════════════════════════════════════════════════════
    # Sequência
    # ══════════════════════════════════════════════════════════

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("name", "Novo") == "Novo":
                company = self.env["res.company"].browse(
                    vals.get("company_id") or self.env.company.id
                )
                vals["name"] = company.gz_gerar_codigo_documento(
                    "gz.clinica.plano.tratamento", "PLA"
                )
        return super().create(vals_list)

    # ══════════════════════════════════════════════════════════
    # Ações de fluxo
    # ══════════════════════════════════════════════════════════

    def action_voltar_consulta(self):
        """Volta pra tela da consulta de origem."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Consulta"),
            "res_model": "gz.clinica.consulta",
            "res_id": self.consulta_id.id,
            "view_mode": "form",
            "target": "current",
        }

    def _gz_nota_no_paciente(self, corpo):
        """Registro no histórico clínico do paciente (nota interna)."""
        # Sem exigir "Criação de contatos" do profissional (OBS-1, 2010b): depois da gravação do
        # plano (o acesso conferido é o dela).
        registrar_na_ficha(self, self.paciente_id, corpo)

    def _gz_exigir_estado(self, estados, mensagem):
        """Transição só a partir de `estados`. Os botões já se escondem
        fora deles; a guarda vale para quem chama o método direto (API,
        assistente) e protege as datas da decisão."""
        fora = self.filtered(lambda r: r.estado not in estados)
        if fora:
            raise UserError(mensagem % {"planos": ", ".join(fora.mapped(
                "name"))})

    def action_apresentar(self):
        self._gz_exigir_estado(("rascunho",), self.env._(
            "Só um plano em rascunho pode ser apresentado ao paciente "
            "(%(planos)s). Volte-o a rascunho para apresentar de novo."))
        agora = fields.Datetime.now()
        for rec in self:
            if not rec.linha_ids:
                raise UserError(_(
                    "Adicione ao menos um procedimento antes de apresentar "
                    "o plano ao paciente."
                ))
            rec.write({"estado": "apresentado", "data_apresentacao": agora,
                       "data_decisao": False, "motivo_recusa": False})
            # Markup % (...) escapa os valores; o modelo é texto fixo.
            rec._gz_nota_no_paciente(Markup(self.env._(
                "📋 <b>Plano de tratamento apresentado</b> — %(n)s "
                "(%(qtd)s procedimento(s), total %(v)s)")) % {
                    "n": rec.name, "qtd": rec.total_procedimentos,
                    "v": "R$ {:,.2f}".format(rec.valor_final)})

    def action_aprovar(self):
        self._gz_exigir_estado(("apresentado",), self.env._(
            "Só um plano apresentado ao paciente pode ser aprovado "
            "(%(planos)s)."))
        agora = fields.Datetime.now()
        for rec in self:
            rec.write({"estado": "aprovado", "data_decisao": agora,
                       "motivo_recusa": False})
            rec._gz_nota_no_paciente(Markup(self.env._(
                "✅ <b>Plano de tratamento aprovado</b> — %s")) % rec.name)

    def action_iniciar_execucao(self):
        for rec in self:
            if rec.estado not in ("aprovado", "em_execucao"):
                raise UserError(_(
                    "O plano precisa estar aprovado para iniciar a execução."
                ))
            rec.estado = "em_execucao"

    def action_concluir(self):
        for rec in self:
            pendentes = rec.linha_ids.filtered(lambda l: not l.executado)
            if pendentes:
                raise UserError(_(
                    "Ainda há %(qtd)s procedimento(s) não executado(s). "
                    "Marque todos como concluídos ou remova os que não "
                    "serão feitos.", qtd=len(pendentes),
                ))
            rec.estado = "concluido"
            registrar_na_ficha(rec, rec.paciente_id, Markup(
                _("🎉 <b>Tratamento concluído</b> — %s", rec.name)))

    def action_recusar(self, motivo=None):
        """Registra a recusa do paciente.

        :param motivo: o que o paciente disse (opcional). O botão da tela
            não pergunta: o campo "Motivo da recusa" abre para edição no
            plano recusado.
        """
        self._gz_exigir_estado(("apresentado",), self.env._(
            "Só um plano apresentado ao paciente pode ser recusado "
            "(%(planos)s)."))
        agora = fields.Datetime.now()
        motivo = (motivo or "").strip() or False
        for rec in self:
            rec.write({"estado": "recusado", "data_decisao": agora,
                       "motivo_recusa": motivo})
            corpo = Markup(self.env._(
                "❌ <b>Plano de tratamento recusado</b> — %s")) % rec.name
            if motivo:
                corpo += Markup("<br/>%s %s") % (self.env._("Motivo:"), motivo)
            rec._gz_nota_no_paciente(corpo)

    def action_voltar_rascunho(self):
        for rec in self:
            if rec.estado in ("em_execucao", "concluido"):
                raise UserError(_(
                    "Não é possível voltar a rascunho um plano que já está "
                    "em execução ou concluído."
                ))
            # Deixou de estar apresentado: a apresentação e a decisão
            # valem de novo quando for reapresentado.
            rec.write({"estado": "rascunho", "data_apresentacao": False,
                       "data_decisao": False, "motivo_recusa": False})

    def action_gz_agendar_sessao(self):
        """Abre a consulta NOVA do tratamento: tipo "Sessão de
        procedimento", com o paciente e o profissional do plano. O serviço
        e a duração seguem o padrão do profissional, como em toda marcação.
        """
        self.ensure_one()
        if self.estado not in ESTADOS_EM_TRATAMENTO:
            raise UserError(self.env._(
                "Só plano aprovado ou em execução agenda sessão. Este está "
                "como %s.") % dict(self._fields["estado"].selection).get(
                    self.estado, self.estado))
        contexto = {
            "default_paciente_id": self.paciente_id.id,
            "default_tipo_visita": "sessao",
        }
        if self.profissional_id:
            contexto["default_profissional_id"] = self.profissional_id.id
        return {
            "type": "ir.actions.act_window",
            "name": self.env._("Agendar sessão"),
            "res_model": "gz.clinica.consulta",
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "current",
            "context": contexto,
        }

    @api.model
    def _gz_preencher_datas_do_historico(self):
        """Datas de apresentação e decisão dos planos anteriores ao
        upgrade, a partir do histórico do estado (tracking).

        Para o pós-upgrade (quem chama é a migração): só preenche o que
        está vazio. A data de apresentação é a da ÚLTIMA passagem para
        "Apresentado"; a da decisão, a da última para "Aprovado" ou
        "Recusado". Plano apresentado sem histórico fica com a data do
        plano (meio-dia UTC) — sem ela, o filtro de período o esconderia;
        a decisão sem histórico fica vazia (não se sabe quando foi).

        O tracking grava o RÓTULO do estado (`mail_tracking_value.py`): os
        rótulos vêm da própria seleção, sem tradução (D18).

        :returns: ``(apresentacoes, decisoes)`` preenchidas.
        """
        self.flush_model(["estado", "data_apresentacao", "data_decisao",
                          "data"])
        rotulos = dict(self._fields["estado"].selection)
        historico = SQL(
            """SELECT m.res_id AS plano_id, m.date AS quando,
                      v.new_value_char AS para
                 FROM mail_tracking_value v
                 JOIN mail_message m ON m.id = v.mail_message_id
                 JOIN ir_model_fields f ON f.id = v.field_id
                WHERE m.model = %(modelo)s AND f.model = %(modelo)s
                  AND f.name = 'estado'""",
            modelo=self._name)
        tabela = SQL.identifier(self._table)
        self.env.cr.execute(SQL(
            """UPDATE %(tabela)s p SET data_apresentacao = h.quando
                 FROM (SELECT plano_id, max(quando) AS quando
                         FROM (%(historico)s) t
                        WHERE para = %(apresentado)s
                        GROUP BY plano_id) h
                WHERE h.plano_id = p.id AND p.data_apresentacao IS NULL
                  AND p.estado != 'rascunho'""",
            tabela=tabela, historico=historico,
            apresentado=rotulos["apresentado"]))
        apresentacoes = self.env.cr.rowcount
        self.env.cr.execute(SQL(
            """UPDATE %(tabela)s SET data_apresentacao =
                      data + INTERVAL '12 hours'
                WHERE data_apresentacao IS NULL AND estado != 'rascunho'
                  AND data IS NOT NULL""", tabela=tabela))
        apresentacoes += self.env.cr.rowcount
        self.env.cr.execute(SQL(
            """UPDATE %(tabela)s p SET data_decisao = h.quando
                 FROM (SELECT plano_id, max(quando) AS quando
                         FROM (%(historico)s) t
                        WHERE para IN %(decisoes)s
                        GROUP BY plano_id) h
                WHERE h.plano_id = p.id AND p.data_decisao IS NULL
                  AND p.estado IN %(decididos)s""",
            tabela=tabela, historico=historico,
            decisoes=(rotulos["aprovado"], rotulos["recusado"]),
            decididos=("aprovado", "em_execucao", "concluido", "recusado")))
        decisoes = self.env.cr.rowcount
        self.invalidate_model(["data_apresentacao", "data_decisao"])
        return apresentacoes, decisoes

    def action_gerar_do_odontograma(self):
        """Cria linhas de tratamento automaticamente a partir dos dentes
        com problema no odontograma vinculado. Poupa o dentista de
        redigitar dente por dente — ele só ajusta procedimento e valor."""
        self.ensure_one()
        if not self.odontograma_id:
            raise UserError(_(
                "Vincule um odontograma a este plano para gerar os "
                "procedimentos automaticamente."
            ))

        # Condições que geram necessidade de tratamento
        condicoes_tratamento = {
            "cariado":   "Restauração",
            "extrair":   "Exodontia",
            "fraturado": "Restauração / Reconstrução",
        }

        dentes_problema = self.odontograma_id.dente_ids.filtered(
            lambda d: d.condicao in condicoes_tratamento
        )
        if not dentes_problema:
            raise UserError(_(
                "Nenhum dente com necessidade de tratamento foi encontrado "
                "no odontograma (cariado, fraturado ou extração indicada)."
            ))

        ja_incluidos = self.linha_ids.mapped("dente_numero")
        novas = []
        for dente in dentes_problema:
            if dente.numero in ja_incluidos:
                continue
            faces = []
            if dente.face_vestibular:
                faces.append("V")
            if dente.face_lingual:
                faces.append("L")
            if dente.face_mesial:
                faces.append("M")
            if dente.face_distal:
                faces.append("D")
            if dente.face_oclusal:
                faces.append("O")
            descricao = condicoes_tratamento[dente.condicao]
            if faces:
                descricao += f" — faces {''.join(faces)}"
            novas.append({
                "plano_id": self.id,
                "dente_numero": dente.numero,
                "descricao": descricao,
                "quantidade": 1,
            })

        if not novas:
            raise UserError(_(
                "Todos os dentes com necessidade de tratamento já estão "
                "no plano."
            ))
        self.env["gz.clinica.plano.tratamento.linha"].create(novas)
        self.message_post(
            body=Markup(_("🦷 %s procedimento(s) gerado(s) a partir do odontograma. "
                   "Revise e informe os valores.", len(novas))),
            message_type="comment",
            subtype_xmlid="mail.mt_note",
        )

    def unlink(self):
        for rec in self:
            if rec.estado in ("em_execucao", "concluido"):
                raise UserError(_(
                    "Não é possível excluir um plano em execução ou "
                    "concluído — use 'Recusado' ou arquive o registro."
                ))
        return super().unlink()


class PlanoTratamentoLinha(models.Model):
    _name = "gz.clinica.plano.tratamento.linha"
    _description = "Procedimento do Plano de Tratamento"
    _order = "sequencia, id"

    plano_id = fields.Many2one(
        "gz.clinica.plano.tratamento", required=True,
        ondelete="cascade", index=True,
    )
    sequencia = fields.Integer("Ordem", default=10, help="Ordem de execução sugerida.")

    procedimento_id = fields.Many2one(
        "gz.clinica.procedimento", string="Procedimento", help="Procedimento proposto. O preço vem do convênio do paciente.")
    descricao = fields.Char("Descrição", required=True, help="Detalhe do procedimento (ex.: dente e face).")
    dente_numero = fields.Integer(
        "Dente (FDI)",
        help="Número do dente na notação FDI. Deixe vazio para "
             "procedimentos que não são específicos de um dente.",
    )
    regiao = fields.Char(
        "Região / Observação",
        help="Ex: arcada superior, quadrante 1, região anterior...",
    )

    quantidade = fields.Float("Qtd", default=1.0, help="Quantas vezes o procedimento será feito.")
    valor_unitario = fields.Monetary("Valor Unitário", help="Preço por unidade para este paciente.")
    valor_total = fields.Monetary(
        "Total", compute="_compute_valor_total", store=True, help="Quantidade × valor unitário.")
    currency_id = fields.Many2one(
        related="plano_id.currency_id", store=True, readonly=True,
    )

    executado = fields.Boolean("Executado", default=False, help="O procedimento já foi feito.")
    data_execucao = fields.Date("Data da Execução", help="Quando foi feito.")
    consulta_execucao_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta da Execução",
        help="Consulta em que este procedimento foi realizado.",
    )

    @api.depends("quantidade", "valor_unitario")
    def _compute_valor_total(self):
        for rec in self:
            rec.valor_total = (rec.quantidade or 0.0) * (rec.valor_unitario or 0.0)

    @api.onchange("procedimento_id")
    def _onchange_procedimento_id(self):
        """Preenche descrição e valor — o dentista pode sobrescrever.

        O preço vem da LISTA DO PACIENTE quando ele tem uma, e do preço
        de tabela quando não tem.

        Isso importa: paciente de convênio tem preço diferente do
        particular, e usar sempre o de tabela faria o plano de
        tratamento mostrar um valor que a fatura não vai cobrar — com
        o paciente vendo o número errado antes de aprovar.
        """
        if not self.procedimento_id:
            return
        self.descricao = self.procedimento_id.name
        if self.valor_unitario:
            return

        produto = self.procedimento_id.product_id
        paciente = self.plano_id.paciente_id
        lista = paciente.property_product_pricelist if paciente else False
        if produto and lista:
            self.valor_unitario = lista._get_product_price(produto, 1.0)
        elif produto:
            self.valor_unitario = produto.list_price

    @api.onchange("executado")
    def _onchange_executado(self):
        """Ao marcar como executado, preenche a data automaticamente."""
        if self.executado and not self.data_execucao:
            self.data_execucao = fields.Date.context_today(self)

    def write(self, vals):
        """Registra execução de procedimentos no chatter do plano."""
        # Detectar mudança no campo 'executado'
        if "executado" in vals:
            pre_executados = {rec.id: rec.executado for rec in self}

        result = super().write(vals)

        if "executado" in vals:
            for rec in self:
                era = pre_executados.get(rec.id, False)
                agora = rec.executado
                if era != agora and rec.plano_id:
                    # f-string com HTML vai escapada para o chatter.
                    # Markup.format escapa os argumentos, não o template.
                    modelo = ("✅ <b>Procedimento executado</b> — Dente {}: {}"
                              if agora else
                              "↩ <b>Procedimento revertido</b> — Dente {}: {}")
                    corpo = Markup(modelo).format(
                        rec.dente_numero or "—", rec.descricao or "")
                    rec.plano_id.message_post(
                        body=corpo,
                        message_type="comment",
                        subtype_xmlid="mail.mt_note",
                    )
                    if rec.plano_id.paciente_id:
                        registrar_na_ficha(rec, rec.plano_id.paciente_id, Markup(
                            "{}<br/><small>Plano: {}</small>").format(corpo, rec.plano_id.name))
        return result

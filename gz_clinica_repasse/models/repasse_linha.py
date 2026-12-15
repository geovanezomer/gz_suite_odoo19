# -*- coding: utf-8 -*-
"""Linha de repasse — congelada por procedimento executado (tarefa T9).

Copia a regra aplicada (modo, percentual, valor fixo, base) no momento da
geração: a regra mudar depois não muda o que já foi gerado (D9). O que muda
depois de APURADO vira linha de ajuste, apontando para a de origem — nunca
se edita o passado.

Ciclo da linha normal:

* **previsto** → aguardando o momento (no recebido: a fatura do item ser
  paga);
* **liberado** → pode entrar na apuração do RH (`gz.repasse`, pela ponte
  `gz_clinica_repasse_rh`);
* **apurado** → entrou num repasse; daqui só sai por ajuste;
* **cancelado** → não vale (linha de procedimento removida ou refeita antes
  da apuração). Não volta.

A trava fica no MODELO, como em `gz.clinica.acesso.log`: ACL não alcança o
administrador, e linha que o administrador edita não prova nada.

Máquina de estados (auditoria A-02, 13/10/2026)
-----------------------------------------------
A situação só muda por um CAMINHO do sistema, e cada caminho só faz as
transições dele (`TRANSICOES`):

* rotina do recebido (`conferencia`): previsto ↔ liberado;
* "Trazer produção" da ponte do RH (`apuracao`): liberado → apurado;
* repasse do RH reaberto ou apagado (`soltar`): apurado → liberado;
* gerador (`gerador`: procedimento alterado ou removido, acerto que
  substitui um ajuste pendente): previsto/liberado → cancelado.

Apurado nunca vira cancelado (o que muda depois de apurado é ajuste) e
cancelado não volta. O caminho é a chave de contexto `CTX_CAMINHO` E o
superusuário: o contexto o cliente manda pelo RPC, o `sudo` só o código do
servidor dá — gestor, importação e RPC (até do administrador) são recusados.

O repasse acompanha o procedimento (auditoria A-01)
---------------------------------------------------
Alterar a linha de procedimento de consulta finalizada (quantidade,
procedimento, valores da base, profissional da consulta) REFAZ o repasse
(`_gz_repasse_refazer`): pendente puro é cancelado e gerado de novo;
o que entrou num repasse recebe ajuste pela diferença.
"""
import logging

import pytz

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare

from .repasse_regra import BASES_PERCENTUAL, MODOS

_logger = logging.getLogger(__name__)

MOMENTOS = [("executado", "Executado"), ("recebido", "Recebido")]
TIPOS_LINHA = [("normal", "Normal"), ("ajuste", "Ajuste")]
ESTADOS = [("previsto", "Previsto"), ("liberado", "Liberado"),
           ("apurado", "Apurado"), ("cancelado", "Cancelado")]
#: Estados em que a linha ainda não entrou em repasse nenhum.
PENDENTES = ("previsto", "liberado")
#: `payment_state` de fatura quitada (Q4). Parcial não libera.
FATURA_PAGA = ("paid", "in_payment")

#: Chave de contexto dos caminhos do sistema que mudam a linha (A-02). Só
#: vale com superusuário: ver `_gz_caminho`.
CTX_CAMINHO = "gz_repasse_caminho"
#: Rotina do recebido: previsto ↔ liberado conforme a fatura do item.
CAMINHO_CONFERENCIA = "conferencia"
#: "Trazer produção" da ponte do RH: liberado → apurado.
CAMINHO_APURACAO = "apuracao"
#: Repasse do RH reaberto ou apagado: apurado → liberado.
CAMINHO_SOLTAR = "soltar"
#: Procedimento alterado ou removido, e o acerto: → cancelado.
CAMINHO_GERADOR = "gerador"
CAMINHOS = (CAMINHO_CONFERENCIA, CAMINHO_APURACAO, CAMINHO_SOLTAR,
            CAMINHO_GERADOR)
#: (de, para) → o único caminho que faz a transição. Fora daqui, recusado.
TRANSICOES = {
    ("previsto", "liberado"): CAMINHO_CONFERENCIA,
    ("liberado", "previsto"): CAMINHO_CONFERENCIA,
    ("liberado", "apurado"): CAMINHO_APURACAO,
    ("apurado", "liberado"): CAMINHO_SOLTAR,
    ("previsto", "cancelado"): CAMINHO_GERADOR,
    ("liberado", "cancelado"): CAMINHO_GERADOR,
}
#: Campos da linha normal que o gerador refaz: diferença em qualquer um faz
#: a linha pendente ser refeita (`_gz_repasse_difere`).
CAMPOS_EXECUCAO = (
    "company_id", "profissional_id", "consulta_id", "procedimento_id",
    "paciente_id", "data_execucao", "competencia", "quantidade",
    "valor_tabela", "valor_cobrado", "regra_id", "modo", "percentual",
    "valor_fixo", "base_percentual", "momento", "valor_base",
    "valor_repasse")


class GzClinicaRepasseLinha(models.Model):
    _name = "gz.clinica.repasse.linha"
    _description = "Linha de repasse ao profissional"
    _order = "competencia desc, profissional_id, id desc"

    #: O que o `write` aceita depois de criada a linha. Ponte que precise
    #: gravar algo estende `_gz_campos_gravaveis()` — é o que a ponte do RH
    #: (`gz_clinica_repasse_rh`, B1) faz com o `gz_repasse_id`, que ela
    #: declara: o campo não é deste módulo e não é citado aqui (integrador
    #: da onda 2). `consulta_procedimento_id` só é gravado pelo gerador, para
    #: soltar do procedimento a linha do profissional anterior (A-01).
    _GZ_CAMPOS_GRAVAVEIS = frozenset({"estado", "apurado_em", "apuracao_ref",
                                      "consulta_procedimento_id"})
    #: O que cada caminho do sistema grava (A-02). A ponte do RH estende
    #: `_gz_campos_do_caminho()` com o `gz_repasse_id`.
    _GZ_CAMPOS_POR_CAMINHO = {
        CAMINHO_CONFERENCIA: frozenset({"estado"}),
        CAMINHO_APURACAO: frozenset({"estado", "apurado_em", "apuracao_ref"}),
        CAMINHO_SOLTAR: frozenset({"estado", "apurado_em", "apuracao_ref"}),
        CAMINHO_GERADOR: frozenset({"estado", "consulta_procedimento_id"}),
    }

    company_id = fields.Many2one(
        "res.company", string="Unidade", index=True, required=True,
        help="Empresa da consulta que gerou o repasse.")
    profissional_id = fields.Many2one(
        "hr.employee", string="Profissional", index=True, required=True,
        help="Quem recebe.")
    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta", index="btree_not_null",
        help="Consulta em que o procedimento foi executado.")
    consulta_procedimento_id = fields.Many2one(
        "gz.clinica.consulta.procedimento", string="Linha do procedimento",
        ondelete="set null", index=True,
        help="Linha de procedimento da consulta que gerou este repasse. "
             "Vazia se a linha foi apagada depois.")
    procedimento_id = fields.Many2one(
        "gz.clinica.procedimento", string="Procedimento",
        help="O que foi executado.")
    paciente_id = fields.Many2one(
        "res.partner", string="Paciente",
        help="Quem foi atendido.")
    data_execucao = fields.Date(
        string="Executado em",
        help="Data local do atendimento.")
    competencia = fields.Date(
        string="Competência", required=True,
        help="Mês do repasse (sempre o dia 1). Linha normal: o mês da "
             "execução. Ajuste: o mês em que foi gerado.")
    quantidade = fields.Float(
        string="Quantidade", aggregator="sum",
        help="Quantos itens foram executados.")
    valor_tabela = fields.Monetary(
        string="Valor de tabela", currency_field="currency_id",
        aggregator="sum",
        help="Preço particular × quantidade, congelado.")
    valor_cobrado = fields.Monetary(
        string="Valor cobrado", currency_field="currency_id",
        aggregator="sum",
        help="Valor cobrado do paciente antes do voucher (× quantidade), "
             "congelado.")
    regra_id = fields.Many2one(
        "gz.clinica.repasse.regra", string="Regra aplicada",
        ondelete="set null",
        help="Regra que deu o valor. As condições dela ficam copiadas "
             "abaixo: mudar a regra depois não muda esta linha.")
    modo = fields.Selection(
        MODOS, string="Como calculou",
        help="Cópia do modo da regra no momento da geração.")
    percentual = fields.Float(
        string="Percentual aplicado", digits=(5, 2), aggregator=None,
        help="Cópia do percentual da regra no momento da geração.")
    valor_fixo = fields.Monetary(
        string="Valor por item aplicado", currency_field="currency_id",
        aggregator=None,
        help="Cópia do valor fixo da regra no momento da geração.")
    base_percentual = fields.Selection(
        BASES_PERCENTUAL, string="Base aplicada",
        help="Cópia da base do percentual no momento da geração.")
    momento = fields.Selection(
        MOMENTOS, string="Momento",
        help="Executado: liberado na execução. Recebido: liberado quando a "
             "fatura do item é paga (ou na execução, se não há nada a "
             "receber).")
    valor_base = fields.Monetary(
        string="Base", currency_field="currency_id", aggregator="sum",
        help="Valor sobre o qual o percentual incidiu. Zero no valor fixo, "
             "que é valor por item × quantidade.")
    valor_repasse = fields.Monetary(
        string="Repasse", currency_field="currency_id", aggregator="sum",
        help="Quanto cabe ao profissional por esta linha. Negativo no "
             "ajuste que devolve o que já foi apurado.")
    tipo_linha = fields.Selection(
        TIPOS_LINHA, string="Tipo de linha", default="normal", required=True,
        help="Normal: gerada pela execução. Ajuste: correção de algo que "
             "mudou depois de apurado.")
    linha_origem_id = fields.Many2one(
        "gz.clinica.repasse.linha", string="Linha de origem",
        index="btree_not_null",
        help="Linha que este ajuste corrige.")
    ajuste_ids = fields.One2many(
        "gz.clinica.repasse.linha", "linha_origem_id", string="Ajustes",
        help="Ajustes que corrigem esta linha depois de apurada.")
    valor_liquido = fields.Monetary(
        string="Repasse após ajustes", currency_field="currency_id",
        compute="_compute_valor_liquido", store=True, aggregator=None,
        help="O repasse desta linha somado aos ajustes que a corrigem (os "
             "cancelados não contam). Zero quando tudo foi devolvido.")
    motivo = fields.Char(
        string="Motivo do ajuste",
        help="Por que o ajuste foi gerado.")
    estado = fields.Selection(
        ESTADOS, string="Situação", default="previsto", required=True,
        index=True,
        help="Previsto: aguardando o momento. Liberado: pode ser apurado. "
             "Apurado: entrou num repasse do RH. Cancelado: não vale.")
    apurado_em = fields.Datetime(
        string="Apurado em",
        help="Quando a linha entrou num repasse.")
    apuracao_ref = fields.Char(
        string="Referência da apuração",
        help="Identificação do repasse em que a linha foi apurada.")
    currency_id = fields.Many2one(
        "res.currency", string="Moeda", required=True,
        help="Moeda dos valores da linha (a da empresa).")

    _uma_por_procedimento = models.UniqueIndex(
        "(consulta_procedimento_id) WHERE consulta_procedimento_id IS NOT NULL"
        " AND tipo_linha = 'normal' AND estado != 'cancelado'",
        "Esta linha de procedimento já gerou repasse.")
    _profissional_competencia = models.Index("(profissional_id, competencia)")

    # ------------------------------------------------------------------
    @api.depends("valor_repasse", "ajuste_ids.valor_repasse",
                 "ajuste_ids.estado")
    def _compute_valor_liquido(self):
        for rec in self:
            rec.valor_liquido = rec.valor_repasse + sum(
                ajuste.valor_repasse for ajuste in rec.ajuste_ids
                if ajuste.estado != "cancelado")

    @api.depends("profissional_id", "procedimento_id", "competencia",
                 "tipo_linha")
    def _compute_display_name(self):
        for rec in self:
            partes = [rec.profissional_id.name or "",
                      rec.procedimento_id.name or ""]
            if rec.competencia:
                partes.append(rec.competencia.strftime("%m/%Y"))
            if rec.tipo_linha == "ajuste":
                partes.append(self.env._("ajuste"))
            rec.display_name = " — ".join(p for p in partes if p)

    # ------------------------------------------------------------------
    # Trava: a linha é congelada
    # ------------------------------------------------------------------
    def _gz_campos_gravaveis(self):
        """Campos que o `write` aceita. Ponte que precisar de outro estende."""
        return self._GZ_CAMPOS_GRAVAVEIS

    def write(self, vals):
        recusados = set(vals) - set(self._gz_campos_gravaveis())
        if recusados:
            raise UserError(self.env._(
                "A linha de repasse é congelada: o valor é o da regra no dia "
                "da execução. Para corrigir o que já foi apurado, o sistema "
                "gera um ajuste. Campos recusados: %(campos)s",
                campos=", ".join(sorted(recusados))))
        self._gz_conferir_caminho(vals)
        return super().write(vals)

    # ------------------------------------------------------------------
    # Máquina de estados (A-02): só pelos caminhos do sistema
    # ------------------------------------------------------------------
    def _gz_caminho(self):
        """O caminho do sistema em curso (`CAMINHOS`), ou None.

        Exige o superusuário além da chave de contexto: o contexto o
        cliente manda pelo RPC (`call_kw`), o `sudo` só o código do servidor
        dá. Gestor, importação e RPC — até do administrador, que não é
        superusuário — ficam de fora mesmo mandando a chave.
        """
        caminho = self.env.context.get(CTX_CAMINHO)
        return caminho if self.env.su and caminho in CAMINHOS else None

    def _gz_pelo_caminho(self, caminho):
        """Estas linhas prontas para o caminho do sistema `caminho`."""
        return self.sudo().with_context(**{CTX_CAMINHO: caminho})

    def _gz_campos_do_caminho(self, caminho):
        """Campos que o caminho grava. Ponte que grave outro estende."""
        return self._GZ_CAMPOS_POR_CAMINHO.get(caminho, frozenset())

    def _gz_conferir_caminho(self, vals):
        """Recusa o `write` fora dos caminhos do sistema (A-02)."""
        if not self or not vals:
            return
        caminho = self._gz_caminho()
        if not caminho:
            raise UserError(self.env._(
                "A linha de repasse só muda pelo próprio sistema: a rotina "
                "do recebido libera (ou devolve a previsto quando a fatura "
                "deixa de estar paga), o \"Trazer produção\" do repasse do "
                "RH apura, voltar o repasse do RH ao rascunho solta, e "
                "alterar ou remover o procedimento na consulta refaz a linha "
                "ou gera ajuste. Nem a tela, nem a importação, nem o RPC "
                "mudam a situação à mão — mudar à mão pagaria em dobro ou "
                "deixaria de pagar sem rastro."))
        fora = set(vals) - set(self._gz_campos_do_caminho(caminho))
        if fora:
            raise UserError(self.env._(
                "O caminho \"%(caminho)s\" do repasse não grava: %(campos)s.",
                caminho=caminho, campos=", ".join(sorted(fora))))
        if "estado" in vals:
            self._gz_conferir_transicoes(vals, caminho)

    def _gz_conferir_transicoes(self, vals, caminho):
        """Cada linha só faz a transição que o caminho pode (`TRANSICOES`).

        Ponte que exija mais (o RH: apurado só com o repasse) estende.
        """
        destino = vals["estado"]
        rotulos = dict(ESTADOS)
        for rec in self:
            if rec.estado == destino:
                continue
            if rec.estado == "cancelado":
                raise UserError(self.env._(
                    "Linha de repasse cancelada não volta a valer. Se o item "
                    "foi executado de novo, a nova linha nasce dele."))
            if TRANSICOES.get((rec.estado, destino)) != caminho:
                raise UserError(self.env._(
                    "A linha de repasse %(linha)s não passa de \"%(de)s\" "
                    "para \"%(para)s\" por este caminho (%(caminho)s). "
                    "Apurada só volta a liberada quando o repasse do RH é "
                    "reaberto, e o que muda depois de apurado vira ajuste — "
                    "nunca cancelamento.",
                    linha=rec.display_name, de=rotulos.get(rec.estado),
                    para=rotulos.get(destino), caminho=caminho))

    @api.ondelete(at_uninstall=False)
    def _unlink_nunca(self):
        raise UserError(self.env._(
            "Linha de repasse não se exclui: ela é o rastro do que foi "
            "devido ao profissional. Remova a linha do procedimento na "
            "consulta — o repasse previsto é cancelado e o apurado volta "
            "por ajuste."))

    # ------------------------------------------------------------------
    # Ajuste e momento
    # ------------------------------------------------------------------
    @api.model
    def _gz_competencia_hoje(self, company):
        """Dia 1 do mês de hoje, no fuso da empresa."""
        hoje = pytz.UTC.localize(fields.Datetime.now()).astimezone(
            company._gz_fuso()).date()
        return hoje.replace(day=1)

    def _gz_vals_ajuste(self, valor, motivo):
        """Valores de um ajuste desta linha (normal), na competência atual.

        Nasce liberado: corrige o que já foi apurado e entra na próxima
        apuração — ajuste negativo é saldo a compensar, nunca desconto
        retroativo.
        """
        self.ensure_one()
        return {
            "company_id": self.company_id.id,
            "profissional_id": self.profissional_id.id,
            "consulta_id": self.consulta_id.id,
            "consulta_procedimento_id": self.consulta_procedimento_id.id,
            "procedimento_id": self.procedimento_id.id,
            "paciente_id": self.paciente_id.id,
            "data_execucao": self.data_execucao,
            "competencia": self._gz_competencia_hoje(self.company_id),
            "quantidade": 0.0,
            "regra_id": self.regra_id.id,
            "modo": self.modo,
            "percentual": self.percentual,
            "valor_fixo": self.valor_fixo,
            "base_percentual": self.base_percentual,
            "momento": self.momento,
            "valor_repasse": valor,
            "tipo_linha": "ajuste",
            "linha_origem_id": self.id,
            "motivo": motivo,
            "estado": "liberado",
            "currency_id": self.currency_id.id,
        }

    def _gz_repasse_acertar(self, devido, motivo):
        """Deixa a linha apurada valendo `devido`, por ajuste.

        Devido hoje − o que já foi apurado (a linha e os ajustes apurados).
        Ajuste pendente (ainda não apurado) é cancelado antes: assim há no
        máximo um pendente por linha, e um pagamento desfeito e refeito no
        mesmo mês não deixa rastro nenhum na apuração.

        :returns: o ajuste criado, ou vazio quando já estava certo.
        """
        self.ensure_one()
        moeda = self.currency_id
        ajustes = self.ajuste_ids.filtered(lambda a: a.estado != "cancelado")
        pendentes = ajustes.filtered(lambda a: a.estado in PENDENTES)
        apurado = self.valor_repasse + sum(
            (ajustes - pendentes).mapped("valor_repasse"))
        if moeda.is_zero(devido - apurado - sum(
                pendentes.mapped("valor_repasse"))):
            return self.browse()
        if pendentes:
            pendentes._gz_pelo_caminho(CAMINHO_GERADOR).write(
                {"estado": "cancelado"})
        diferenca = moeda.round(devido - apurado)
        if moeda.is_zero(diferenca):
            return self.browse()
        return self.sudo().create(self._gz_vals_ajuste(diferenca, motivo))

    # ------------------------------------------------------------------
    # O repasse acompanha a linha de procedimento (A-01, A-14)
    # ------------------------------------------------------------------
    def _gz_repasse_pendente_puro(self):
        """Nunca entrou num repasse, nem por um ajuste: pode ser refeita."""
        self.ensure_one()
        return self.estado in PENDENTES and not self.ajuste_ids.filtered(
            lambda a: a.estado == "apurado")

    def _gz_repasse_difere(self, vals):
        """A linha congelada é diferente do que o gerador daria hoje?

        Compara `CAMPOS_EXECUCAO` — quem, o quê, quando, quanto e as
        condições copiadas. A situação fica de fora: quem cuida dela é a
        rotina do recebido.
        """
        self.ensure_one()
        for nome in CAMPOS_EXECUCAO:
            campo = self._fields[nome]
            atual, novo = self[nome], vals.get(nome)
            if campo.type == "many2one":
                if (atual.id or False) != (novo or False):
                    return True
            elif campo.type in ("float", "monetary"):
                if float_compare(atual or 0.0, novo or 0.0,
                                 precision_digits=6):
                    return True
            elif (atual or False) != (novo or False):
                return True
        return False

    def _gz_repasse_motivo(self, item):
        """Por que a linha normal foi refeita: o motivo do ajuste."""
        self.ensure_one()
        if not item:
            return self.env._("Procedimento removido do atendimento")
        consulta = item.consulta_id
        partes = []
        if consulta.profissional_id != self.profissional_id:
            partes.append(self.env._(
                "atendimento passou de %(de)s para %(para)s",
                de=self.profissional_id.name or "-",
                para=consulta.profissional_id.name or "-"))
        if item.procedimento_id != self.procedimento_id:
            partes.append(self.env._(
                "procedimento trocado: %(de)s → %(para)s",
                de=self.procedimento_id.name or "-",
                para=item.procedimento_id.name or "-"))
        if float_compare(item.quantidade or 0.0, self.quantidade or 0.0,
                         precision_digits=6):
            partes.append(self.env._(
                "quantidade %(de)s → %(para)s",
                de="%g" % (self.quantidade or 0.0),
                para="%g" % (item.quantidade or 0.0)))
        if not partes:
            partes.append(self.env._("valores da base alterados"))
        return self.env._(
            "Procedimento alterado depois da execução: %(o_que)s",
            o_que="; ".join(partes))

    def _gz_repasse_refazer(self, motivo=None, encerrar=False):
        """Leva cada linha NORMAL ao que o procedimento diz hoje (A-01).

        O devido hoje é `consulta.procedimento._gz_repasse_vals_para()`:
        as condições copiadas na linha (D9) aplicadas à quantidade e aos
        valores atuais; a regra vigente na data, se o procedimento ou a
        data mudaram; nada, se o profissional (ou a empresa) mudou, se não
        há regra ou se `encerrar` (o procedimento está saindo).

        * **Pendente puro** (nunca entrou num repasse): os ajustes
          pendentes caem e a linha é cancelada e gerada de novo — ou fica,
          se nada mudou;
        * **entrou num repasse** (ela ou um ajuste): o passado não se
          edita — ajuste pela diferença (`_gz_repasse_acertar`);
        * **profissional trocado**: a linha do anterior fica zerada para
          ele (cancelada, ou ajuste negativo, e solta do procedimento); a do
          novo nasce pelo gerador, no fim.

        Idempotente: a segunda chamada não acha diferença.

        :returns: as linhas normais criadas.
        """
        Linha = self.env["gz.clinica.repasse.linha"].sudo()
        criadas = Linha.browse()
        itens = self.env["gz.clinica.consulta.procedimento"].sudo()
        for linha in self.sudo():
            if linha.tipo_linha != "normal" or linha.estado == "cancelado":
                continue
            item = linha.consulta_procedimento_id
            razao = motivo or linha._gz_repasse_motivo(item)
            vals = None
            if item and not encerrar:
                itens |= item
                vals = item._gz_repasse_vals_para(linha)
            dono_mudou = bool(item) and not encerrar and (
                item.consulta_id.profissional_id != linha.profissional_id
                or item.consulta_id.company_id != linha.company_id)
            if linha._gz_repasse_pendente_puro():
                pendentes = linha.ajuste_ids.filtered(
                    lambda a: a.estado in PENDENTES)
                if vals and not linha._gz_repasse_difere(vals):
                    # Nada mudou na execução; sobram só ajustes de uma
                    # apuração que deixou de existir (A-14): caem, e a
                    # linha carrega o devido.
                    if pendentes:
                        pendentes._gz_pelo_caminho(CAMINHO_GERADOR).write(
                            {"estado": "cancelado"})
                        linha._gz_repasse_conferir()
                    continue
                (linha | pendentes)._gz_pelo_caminho(CAMINHO_GERADOR).write(
                    {"estado": "cancelado"})
                if vals:
                    # O índice único parcial vê o banco: o cancelamento
                    # precisa estar lá antes da linha nova.
                    linha.flush_recordset(["estado"])
                    criadas |= Linha.create(vals)
                continue
            devido = item._gz_repasse_devido(linha) if vals else 0.0
            linha._gz_repasse_acertar(devido, razao)
            if dono_mudou:
                # A linha e os ajustes são do profissional anterior: saem do
                # procedimento, que passa a gerar a do novo (o índice único
                # admite uma normal viva por procedimento).
                (linha | linha.ajuste_ids)._gz_pelo_caminho(
                    CAMINHO_GERADOR).write({"consulta_procedimento_id": False})
        if itens:
            criadas |= itens.exists()._gz_repasse_gerar()
        return criadas

    def _gz_repasse_apos_soltar(self):
        """A-14: a linha normal solta (o repasse do RH foi reaberto ou
        apagado) que tem ajuste pendente é refeita.

        O ajuste pendente corrigia uma apuração que deixou de existir: sem
        isto ele seria pago sozinho no próximo "Trazer produção" enquanto a
        origem, no recebido, voltava a prevista. A regra: a linha solta é
        conferida de novo contra o procedimento (`_gz_repasse_refazer`) —
        sem nada apurado, os ajustes pendentes caem e ela carrega o devido
        (refeita se mudou, cancelada se o procedimento saiu, prevista se a
        fatura está em aberto); com ajuste apurado em outro repasse, o
        pendente é recalculado pela diferença.
        """
        normais = self.filtered(
            lambda l: l.tipo_linha == "normal" and l.estado != "cancelado"
            and l.ajuste_ids.filtered(lambda a: a.estado in PENDENTES))
        return normais._gz_repasse_refazer(
            self.env._("Repasse do RH reaberto: ajuste refeito"))

    def _gz_repasse_conferir(self):
        """Recebido: libera o que foi quitado e devolve o que deixou de ser.

        * previsto e quitado → liberado;
        * liberado e não quitado → previsto (pagamento desfeito, fatura
          estornada);
        * apurado → ajuste pela diferença entre o devido e o apurado. O
          devido é o do procedimento HOJE (`_gz_repasse_devido`), não o valor
          congelado da linha: a quantidade pode ter mudado depois (A-01).

        "Quitado" é `consulta.procedimento._gz_repasse_item_quitado()`:
        nada a receber, ou a fatura do item paga.
        """
        for linha in self:
            item = linha.consulta_procedimento_id
            if (linha.tipo_linha != "normal" or linha.momento != "recebido"
                    or not item or linha.estado == "cancelado"):
                continue
            quitado = item._gz_repasse_item_quitado()
            caminho = linha._gz_pelo_caminho(CAMINHO_CONFERENCIA)
            if linha.estado == "previsto" and quitado:
                caminho.estado = "liberado"
            elif linha.estado == "liberado" and not quitado:
                caminho.estado = "previsto"
            elif linha.estado == "apurado":
                linha._gz_repasse_acertar(
                    item._gz_repasse_devido(linha),
                    self.env._("Fatura paga de novo") if quitado
                    else self.env._("Fatura do item deixou de estar paga"))

    # ------------------------------------------------------------------
    # Rotina
    # ------------------------------------------------------------------
    @api.model
    def _gz_dominios_conferencia(self, empresa):
        """Os quatro casos em que a rotina age, já filtrados no banco.

        Só entra o que muda de situação: o que continua esperando o
        pagamento fica fora — senão o teto da rotina se encheria sempre das
        mesmas linhas e as novas nunca seriam vistas.
        """
        base = [("company_id", "=", empresa.id),
                ("tipo_linha", "=", "normal"),
                ("momento", "=", "recebido"),
                ("consulta_procedimento_id", "!=", False)]
        quitado = [
            "|", "|",
            ("consulta_procedimento_id.total", "<=", 0),
            ("consulta_procedimento_id.fatura_id.payment_state", "in",
             FATURA_PAGA),
            ("consulta_procedimento_id.plano_linha_id.plano_id.fatura_id"
             ".payment_state", "in", FATURA_PAGA),
        ]
        nao_quitado = [
            ("consulta_procedimento_id.total", ">", 0),
            ("consulta_procedimento_id.fatura_id", "not any",
             [("payment_state", "in", FATURA_PAGA)]),
            ("consulta_procedimento_id.plano_linha_id", "not any",
             [("plano_id.fatura_id.payment_state", "in", FATURA_PAGA)]),
        ]
        return [
            base + [("estado", "=", "previsto")] + quitado,
            base + [("estado", "=", "liberado")] + nao_quitado,
            base + [("estado", "=", "apurado"),
                    ("valor_liquido", "!=", 0)] + nao_quitado,
            base + [("estado", "=", "apurado"), ("valor_liquido", "=", 0),
                    ("valor_repasse", "!=", 0)] + quitado,
        ]

    @api.model
    def _cron_gz_repasse_liberar(self, limite=500):
        """Previsto → liberado quando a fatura do item é paga; fatura
        revertida → liberado volta a previsto, apurado gera ajuste.

        Laço por empresa, teto `limite` e savepoint por linha: uma linha com
        problema não aborta as demais. O que sobrar entra na rodada
        seguinte, porque os domínios continuam casando com ela.

        :returns: quantas linhas foram conferidas.
        """
        feitas = 0
        Linha = self.sudo()
        for empresa in self.env["res.company"].sudo().search([], limit=50):
            for dominio in self._gz_dominios_conferencia(empresa):
                if feitas >= limite:
                    return feitas
                linhas = Linha.search(dominio, limit=limite - feitas,
                                      order="id")
                for linha in linhas:
                    try:
                        with self.env.cr.savepoint():
                            linha._gz_repasse_conferir()
                        feitas += 1
                    except Exception:  # noqa: BLE001 — uma não derruba as demais
                        _logger.exception(
                            "Repasse: conferência do recebido falhou na "
                            "linha %s", linha.id)
        return feitas

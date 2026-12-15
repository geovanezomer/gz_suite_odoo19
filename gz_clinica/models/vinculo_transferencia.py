# -*- coding: utf-8 -*-
"""Transferência de titularidade inteira (obra 2011, onda 2, tarefa O2B — C5, SEG-4, BUG-05, D7, S6).

**O que estava errado (C5).** A recepção transferia sozinha; o motivo era texto livre; o titular
antigo saía sem multa e o aceite do novo voltava a "pendente" DEPOIS do fato (sem aceite, sem multa:
o novo cancelava em seguida sem pagar nada); a UC continuava no vínculo de quem saiu; e o contador de
trocas e a quarentena ZERAVAM, porque os eventos são contados por `titular_id` e o novo titular não
tinha nenhum. Era a fuga da multa e do limite de trocas.

**O modelo adotado (cessão da posição contratual).** O contrato da família CONTINUA: mesma
permanência (`data_inicio_contrato`), mesmo plano, mesmas trocas e quarentena. O titular antigo não
paga multa porque a obrigação NÃO se extingue: o novo titular a assume, e assina ANTES (o termo
assinado é a prova do aceite dele, registrado na mesma gravação da transferência). Quem passa a
responder pela família responde pela permanência que falta: se o novo cancelar antes do fim, paga a
multa do plano — e a transferência não reabre os 7 dias da desistência (o contrato não é novo).

**A regra (no modelo; a tela só chama):**
* só o gestor da clínica ou o administrador do sistema conclui (`_gz_pode_transferir`; `env.su`
  NÃO conta — o balcão roda em `sudo` com o usuário da recepção);
* motivo tipificado: óbito (com a certidão), separação (com a declaração), "outro" com o texto do
  gestor; sem o anexo exigido, recusa;
* o termo assinado pelo novo titular é obrigatório;
* a recepção (backend ou balcão) PREPARA (`gz.clinica.transferencia`, "a conferir", o padrão V4 da
  multa) e o gestor conclui no Odoo;
* trocas e quarentena contam pela LINHAGEM da família (`_gz_dominio_eventos_familia`): os eventos de
  cada titular, desde que recebeu a família até a entregar. O evento "transferencia" guarda o titular
  anterior (`gz_titular_anterior_id`) — é o elo da linhagem.
"""
import base64
import binascii

from dateutil.relativedelta import relativedelta
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain

from .gestor_caixa import TIPO_GESTOR
from .gz_marcas import MARCA, gz_marca

#: os motivos tipificados (D7): código, rótulo, o anexo exigido (ou None)
MOTIVOS_TRANSFERENCIA = [
    ("obito", "Óbito do titular"),
    ("separacao", "Separação"),
    ("outro", "Outro motivo (só o gestor, com o texto)"),
]
PROVA_EXIGIDA = {"obito": "a certidão de óbito", "separacao": "a declaração de separação"}
#: o texto do "outro": uma frase de verdade, não "ok"
OUTRO_MINIMO = 15
#: a linhagem não passa disto (defesa contra dado circular)
LINHAGEM_MAX = 20
#: a marca do servidor que grava o pedido de transferência (só `_gz_preparar` e a decisão do gestor)
MARCA_PEDIDO = "gz_transferencia_pedido"
TEXTO_SO_GESTOR = ("Transferir a titularidade é do gestor da unidade (ou do administrador). A "
                   "recepção prepara (\"Enviar ao gestor\") e o gestor confere e conclui.")
RESUMO_ATIVIDADE = "Conferir a transferência de titularidade"


def _b64_valido(valor):
    """O anexo veio de verdade (base64 de algum conteúdo)?"""
    if not valor:
        return False
    try:
        return bool(base64.b64decode(valor, validate=False))
    except (binascii.Error, TypeError, ValueError):
        return False


class GzVinculoEventoTransferencia(models.Model):
    _inherit = "gz.clinica.vinculo.evento"

    gz_titular_anterior_id = fields.Many2one(
        "res.partner", "Titular anterior (transferência)", readonly=True,
        index="btree_not_null", ondelete="restrict",
        help="Na transferência de titularidade: quem era o titular antes. É o elo que mantém as "
             "trocas e a quarentena da família contando depois da transferência.")
    gz_motivo_transferencia = fields.Selection(
        MOTIVOS_TRANSFERENCIA, "Motivo da transferência", readonly=True)


class PacienteConvenioTransferencia(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    # ------------------------------------------------------------------
    # Quem transfere
    # ------------------------------------------------------------------
    @api.model
    def _gz_pode_transferir(self):
        """O gestor da clínica ou o administrador do sistema. `env.su` NÃO conta (o balcão chama
        em `sudo` com o usuário da recepção) — o mesmo critério da isenção de multa (D7)."""
        usuario = self.env.user
        return usuario.has_group("gz_clinica.group_gestor") \
            or usuario.has_group("base.group_system")

    @api.model
    def _gz_exigir_gestor_transferencia(self):
        if not self._gz_pode_transferir():
            raise AccessError(_(TEXTO_SO_GESTOR))

    # ------------------------------------------------------------------
    # A conferência (a mesma no preparo e na conclusão)
    # ------------------------------------------------------------------
    @api.private
    def _gz_conferir_transferencia(self, novo, antigo_fica, motivo_tipo, motivo, prova,
                                   termo_novo, gestor=True):
        """Recusa (`UserError`/`AccessError`) o que não pode ser transferido; devolve o texto do
        motivo para o histórico. `gestor=False`: o preparo da recepção (o "outro" é só do gestor)."""
        self.ensure_one()
        vinculo = self.sudo()
        novo = novo.sudo()
        if vinculo.tipo_titularidade != "titular" or not vinculo.ativo:
            raise UserError(_("Transferência parte do titular atual, com o contrato ativo."))
        if not novo or novo.titular_id != vinculo.paciente_id or not novo.ativo \
                or novo.tipo_titularidade != "dependente" \
                or novo.convenio_id != vinculo.convenio_id:
            raise UserError(_("%s não é dependente ativo desta família.")
                            % (novo.paciente_id.name or _("A pessoa escolhida")))
        if antigo_fica not in ("sai", "dependente"):
            raise UserError(_("Diga se o titular atual sai do convênio ou continua como "
                              "dependente."))
        motivos = dict(MOTIVOS_TRANSFERENCIA)
        if motivo_tipo not in motivos:
            raise UserError(_("Escolha o motivo da transferência: óbito, separação ou outro."))
        # Q47 (obra 0512): o novo titular é ADULTO — conferido aqui, antes de qualquer gravação (a
        # transferência grava pelo caminho de sistema, que a trava do `write` não alcança)
        self._gz_conferir_novo_titular_adulto(novo, motivo_tipo)
        texto =" ".join((motivo or "").split()) if isinstance(motivo, str) else ""
        if motivo_tipo == "outro":
            if not gestor:
                raise AccessError(_("O motivo \"outro\" é só do gestor. A recepção prepara a "
                                    "transferência por óbito ou separação."))
            if len(texto) < OUTRO_MINIMO:
                raise UserError(_("No motivo \"outro\", o gestor escreve por que transfere (pelo "
                                  "menos %s letras).") % OUTRO_MINIMO)
        elif not _b64_valido(prova):
            raise UserError(_("Sem %(p)s anexada, a transferência por %(m)s não é feita.") % {
                "p": PROVA_EXIGIDA[motivo_tipo], "m": motivos[motivo_tipo].lower()})
        if motivo_tipo == "obito" and antigo_fica != "sai":
            raise UserError(_("No óbito, o titular sai do convênio."))
        if not _b64_valido(termo_novo):
            raise UserError(_(
                "%s assina ANTES: anexe o termo de adesão assinado por ele (o novo titular "
                "assume a permanência e a multa do contrato da família).")
                % novo.paciente_id.name)
        # ninguém com falecimento passa a responder pelo contrato (nem fica nele)
        self._gz_recusar_se_falecido(novo.paciente_id)
        if antigo_fica == "dependente":
            self._gz_recusar_se_falecido(vinculo.paciente_id)
        rotulo = motivos[motivo_tipo].split(" (")[0]
        return "%s%s" % (rotulo, (": %s" % texto) if texto else "")

    def _gz_conferir_novo_titular_adulto(self, novo, motivo_tipo):
        """Q47: recusa o novo titular que não é adulto (`_gz_exigir_titular_adulto`). No óbito em
        que NENHUM dependente ativo da família é adulto, a recusa aponta o caminho que existe:
        "Cancelar por falecimento (sem multa)"."""
        self.ensure_one()
        vinculo = self.sudo()
        empresa = vinculo._gz_empresa_da_regra()
        try:
            self._gz_exigir_titular_adulto(novo.sudo().paciente_id, empresa)
        except UserError as recusa:
            if motivo_tipo != "obito":
                raise
            familia = self._gz_vinculos_familia(vinculo.paciente_id, vinculo.convenio_id).sudo()
            if any(self._gz_e_adulto(pessoa, empresa) for pessoa in familia.paciente_id):
                raise
            raise UserError("%s\n\n%s" % (recusa.args[0], _(
                "Nenhum dependente desta família é adulto: a família não passa a ninguém. Com o "
                "falecimento confirmado pelo gestor, use \"Cancelar por falecimento (sem multa)\" "
                "na aba Convênio do titular."))) from None

    # ------------------------------------------------------------------
    # S6: o que vai acontecer (calculado no servidor)
    # ------------------------------------------------------------------
    @api.private
    def gz_transferencia_previa(self, novo, antigo_fica="sai"):
        """S6 (§7b): as frases de "o que vai acontecer", sem gravar nada. {"frases", "texto"}."""
        self.ensure_one()
        vinculo = self.sudo()
        novo = novo.sudo()
        antigo = vinculo.paciente_id.name or ""
        nome_novo = novo.paciente_id.name or _("o novo titular")
        frases = [_("%s deixa de ser titular") % antigo
                  + (_(" e sai do convênio (a saída não gasta troca)") if antigo_fica != "dependente"
                     else _(" e continua como dependente"))]
        frases.append(_("%s assina antes (o termo assinado vai anexado)") % nome_novo)
        uc = vinculo.uc_id.numero or vinculo.numero_identificacao or ""
        frases.append((_("a conta de luz (UC %s) passa para o nome dele") % uc) if uc
                      else _("a conta de luz passa para o nome dele"))
        # dono, 24/11 19:09: a quarentena vai a zero nos planos — só se fala dela se o plano a tiver
        if vinculo.plano_id.quarentena_reinclusao_dias:
            frases.append(_("as trocas e a quarentena continuam contando (não zeram)"))
        else:
            frases.append(_("as trocas continuam contando (não zeram)"))
        irmaos = self.search_count([
            ("titular_id", "=", vinculo.paciente_id.id), ("convenio_id", "=", vinculo.convenio_id.id),
            ("ativo", "=", True), ("id", "not in", (novo | vinculo).ids)]) if novo else 0
        if irmaos:
            frases.append(_("%(n)s dependente(s) passam para %(p)s") % {"n": irmaos, "p": nome_novo})
        if vinculo.gz_permanencia_ate:
            frases.append(_("a permanência continua até %s (não recomeça)")
                          % vinculo.gz_permanencia_ate.strftime("%d/%m/%Y"))
        plano = vinculo.plano_id
        if plano and plano.trocas_max:
            agora = fields.Datetime.now()
            do_contrato = self._gz_depois_do_inicio(self._gz_inicio_contrato_familia(
                vinculo.paciente_id.id, vinculo.convenio_id.id))
            _exclusoes, trocas = self._gz_trocas_no_periodo(
                plano, vinculo.paciente_id, vinculo.convenio_id, do_contrato, agora)
            frases.append(_("vagas de substituição: restam %(r)s de %(m)s no período") % {
                "r": max(0, plano.trocas_max - trocas), "m": plano.trocas_max})
        return {"frases": frases, "texto": " · ".join(frases)}

    # ------------------------------------------------------------------
    # A linhagem da família (BUG-05: trocas e quarentena não zeram)
    # ------------------------------------------------------------------
    @api.model
    def _gz_segmentos_familia(self, titular, convenio):
        """[(titular_id, desde_id, ate_id)] — o titular atual e, pela transferência, os que vieram
        antes. Cada um conta os próprios eventos desde que RECEBEU a família (0: desde sempre)
        até a ENTREGAR (0: até hoje)."""
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        segmentos, vistos, fila = [], set(), [(titular.id, 0)]
        while fila and len(vistos) < LINHAGEM_MAX:
            pessoa, ate = fila.pop(0)
            if not pessoa or pessoa in vistos:
                continue
            vistos.add(pessoa)
            dominio = [("tipo", "=", "transferencia"), ("titular_id", "=", pessoa),
                       ("convenio_id", "=", convenio.id), ("gz_titular_anterior_id", "!=", False)]
            if ate:
                dominio.append(("id", "<=", ate))
            entradas = Evento.search(dominio, order="id")
            segmentos.append((pessoa, entradas[:1].id or 0, ate))
            cortes = {}
            for entrada in entradas:
                cortes[entrada.gz_titular_anterior_id.id] = entrada.id
            fila.extend(cortes.items())
        return segmentos

    @api.model
    def _gz_dominio_eventos_familia(self, titular, convenio):
        """O domínio dos eventos da FAMÍLIA (a linhagem), no lugar de `titular_id = titular`."""
        partes = []
        for pessoa, desde, ate in self._gz_segmentos_familia(titular, convenio):
            parte = Domain("titular_id", "=", pessoa)
            if desde:
                parte &= Domain("id", ">=", desde)
            if ate:
                parte &= Domain("id", "<=", ate)
            partes.append(parte)
        return Domain.OR(partes) if partes else Domain("titular_id", "=", titular.id)

    @api.model
    def _gz_inicio_contrato_familia(self, titular_id, convenio_id):
        """BUG-05: o novo titular de uma transferência não tem adesão própria — o início do
        contrato é a ÚLTIMA adesão da linhagem (o evento, com o desempate por id), não a data."""
        inicio = super()._gz_inicio_contrato_familia(titular_id, convenio_id)
        if isinstance(inicio, models.BaseModel) or not titular_id or not convenio_id:
            return inicio
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        convenio = self.env["res.partner"].browse(convenio_id)
        anteriores = [pessoa for pessoa, _desde, _ate in self._gz_segmentos_familia(
            self.env["res.partner"].browse(titular_id), convenio) if pessoa != titular_id]
        if not anteriores:
            return inicio
        # o vínculo de cada titular anterior: o evento "transferencia" dele mesmo
        vinculos = Evento.search([
            ("tipo", "=", "transferencia"), ("convenio_id", "=", convenio_id),
            ("paciente_id", "in", anteriores), ("gz_titular_anterior_id", "in", anteriores),
        ]).filtered(lambda e: e.paciente_id == e.gz_titular_anterior_id).vinculo_id
        adesao = Evento.search([("vinculo_id", "in", vinculos.ids), ("tipo", "=", "adesao")],
                               order="id desc", limit=1) if vinculos else Evento
        return adesao or inicio

    def _gz_recebeu_por_transferencia(self):
        """O evento da transferência pela qual ESTE vínculo (titular) recebeu a família, depois da
        última adesão dele — ou vazio. O contrato é o da família: os 7 dias não reabrem."""
        self.ensure_one()
        if self.tipo_titularidade != "titular":
            return self.env["gz.clinica.vinculo.evento"]
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        entrada = Evento.search([
            ("vinculo_id", "=", self.id), ("tipo", "=", "transferencia"),
            ("titular_id", "=", self.paciente_id.id), ("gz_titular_anterior_id", "!=", False),
        ], order="id desc", limit=1)
        if not entrada:
            return entrada
        if Evento.search_count([("vinculo_id", "=", self.id), ("tipo", "=", "adesao"),
                                ("id", ">", entrada.id)], limit=1):
            return Evento.browse()
        return entrada

    def _gz_janela_desistencia(self, dia):
        """SEG-4: quem recebe a família por transferência não ganha os 7 dias de um contrato novo
        (a adesão dele como dependente pode ser de ontem): a janela é a do contrato da família."""
        self.ensure_one()
        if self.sudo()._gz_recebeu_por_transferencia():
            inicio = self.sudo().data_inicio_contrato
            prazo = (inicio + relativedelta(days=7)) if inicio else False
            dia = fields.Date.to_date(dia) if dia else False
            return {"prazo": prazo, "dentro": bool(prazo and dia and dia <= prazo)}
        return super()._gz_janela_desistencia(dia)

    # ------------------------------------------------------------------
    # As provas e o aviso à cooperativa
    # ------------------------------------------------------------------
    @api.private
    def _gz_transferencia_anexar(self, conteudo, nome, descricao):
        """O anexo solto do vínculo (sem `res_field`): não se troca nem se apaga
        (`prontuario_inviolavel.py`)."""
        self.ensure_one()
        if not conteudo:
            return self.env["ir.attachment"]
        return self.env["ir.attachment"].sudo().create({
            "name": nome, "res_model": self._name, "res_id": self.id, "type": "binary",
            "datas": conteudo, "description": descricao})

    @api.private
    def _gz_transferencia_avisar_cooperativa(self, antigo):
        """A conta de luz passa para o nome do novo titular: a nova autorização de débito é com a
        cooperativa (o aviso é manual — decisão 7 do dono; J6 ao advogado)."""
        self.ensure_one()
        vinculo = self.sudo()
        uc = vinculo.uc_id.numero or vinculo.numero_identificacao or ""
        empresa = vinculo.convenio_id.convenio_company_id or self.env.company
        nota = _("Transferência de titularidade: a conta de luz%(uc)s passa para o nome de "
                 "%(novo)s (antes, %(antigo)s). Avise a cooperativa %(coop)s e colha a nova "
                 "autorização de débito em nome do novo titular.") % {
            "uc": (" (UC %s)" % uc) if uc else "", "novo": vinculo.paciente_id.name,
            "antigo": antigo.name, "coop": vinculo.convenio_id.name}
        for responsavel in empresa._gz_contato_responsaveis():
            vinculo.paciente_id.activity_schedule(
                TIPO_GESTOR, user_id=responsavel.id, note=nota,
                summary=_("Avisar a cooperativa: conta de luz no nome do novo titular"))
        vinculo.paciente_id.with_context(gz_registro_clinico=True).message_post(
            body=Markup("<p>%s</p>") % nota, subtype_xmlid="mail.mt_note")


class GzClinicaTransferencia(models.Model):
    """O pedido de transferência que a recepção PREPARA e o gestor CONCLUI ("a conferir", o padrão
    V4 da multa do cancelamento). Nasce só pelo servidor (`_gz_preparar`, marca `MARCA_PEDIDO`) e
    não se altera nem se apaga: é a prova do pedido e dos documentos."""
    _name = "gz.clinica.transferencia"
    _description = "Transferência de titularidade (a conferir pelo gestor)"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"
    _rec_name = "name"

    name = fields.Char("Pedido", compute="_compute_name", store=True)
    company_id = fields.Many2one("res.company", "Unidade", required=True, readonly=True,
                                 index=True, ondelete="restrict")
    vinculo_id = fields.Many2one("gz.clinica.paciente.convenio", "Contrato (titular atual)",
                                 required=True, readonly=True, index=True, ondelete="restrict")
    novo_id = fields.Many2one("gz.clinica.paciente.convenio", "Novo titular (vínculo)",
                              required=True, readonly=True, ondelete="restrict")
    titular_atual_id = fields.Many2one(related="vinculo_id.paciente_id", string="Titular atual")
    novo_titular_id = fields.Many2one(related="novo_id.paciente_id", string="Novo titular")
    antigo_fica = fields.Selection([("sai", "Sai do convênio"),
                                    ("dependente", "Continua como dependente")],
                                   "O titular atual", required=True, readonly=True)
    motivo_tipo = fields.Selection(MOTIVOS_TRANSFERENCIA, "Motivo", required=True, readonly=True)
    motivo = fields.Text("O que foi dito", readonly=True)
    prova = fields.Binary("Certidão / declaração", attachment=True, readonly=True)
    prova_nome = fields.Char(readonly=True)
    termo_novo = fields.Binary("Termo assinado pelo novo titular", attachment=True,
                               readonly=True)
    termo_novo_nome = fields.Char(readonly=True)
    estado = fields.Selection([("a_conferir", "A conferir pelo gestor"),
                               ("concluida", "Concluída"), ("recusada", "Recusada")],
                              "Situação", default="a_conferir", required=True, readonly=True,
                              index=True, tracking=True)
    preparado_por_id = fields.Many2one("res.users", "Preparado por", readonly=True)
    decidido_por_id = fields.Many2one("res.users", "Decidido por", readonly=True)
    decidido_em = fields.Datetime("Decidido em", readonly=True)
    resumo = fields.Text("O que vai acontecer", compute="_compute_resumo")

    @api.depends("vinculo_id", "novo_id")
    def _compute_name(self):
        for pedido in self:
            pedido.name = _("Transferência: %(de)s → %(para)s") % {
                "de": pedido.vinculo_id.paciente_id.name or "",
                "para": pedido.novo_id.paciente_id.name or ""}

    @api.depends("vinculo_id", "novo_id", "antigo_fica", "estado")
    def _compute_resumo(self):
        for pedido in self:
            pedido.resumo = pedido.vinculo_id.gz_transferencia_previa(
                pedido.novo_id, pedido.antigo_fica)["texto"] \
                if pedido.estado == "a_conferir" and pedido.vinculo_id.ativo \
                and pedido.novo_id else False

    # ── prova imutável ───────────────────────────────────────────────
    @api.model_create_multi
    def create(self, vals_list):
        if not (self.env.su and gz_marca(self.env, MARCA_PEDIDO)):
            raise UserError(_("O pedido de transferência nasce só pelo \"Enviar ao gestor\"."))
        return super().create(vals_list)

    def write(self, vals):
        if not (self.env.su and gz_marca(self.env, MARCA_PEDIDO)) and set(vals) - {
                "activity_ids", "message_follower_ids", "message_ids"}:
            raise UserError(_("O pedido de transferência não se altera: o gestor conclui ou "
                              "recusa."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _gz_nao_se_apaga(self):
        raise UserError(_("O pedido de transferência não se apaga (é a prova do pedido)."))

    # ── a recepção prepara ───────────────────────────────────────────
    @api.model
    @api.private
    def _gz_preparar(self, vinculo, novo, antigo_fica, motivo_tipo, motivo, prova, prova_nome,
                     termo_novo, termo_novo_nome):
        """A recepção (backend, ou o balcão em `sudo`) prepara; a mesma conferência da conclusão
        (o "outro" é só do gestor). A tarefa vai aos gestores da unidade. Devolve o pedido."""
        self.env["gz.clinica.papeis.mixin"]._gz_exigir_papel(
            ("recepcao", "admin"), "gz_transferencia_preparar")
        vinculo, novo = vinculo.with_env(self.env), novo.with_env(self.env)
        if not self.env.su:
            vinculo.check_access("read")
            novo.check_access("read")
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        vinculo._gz_conferir_transferencia(
            novo, antigo_fica, motivo_tipo, motivo, prova, termo_novo,
            gestor=Vinculo._gz_pode_transferir())
        Pedido = self.sudo().with_context(**{MARCA_PEDIDO: MARCA})
        if Pedido.search_count([("vinculo_id", "=", vinculo.id), ("estado", "=", "a_conferir")]):
            raise UserError(_("Já há uma transferência desta família esperando o gestor."))
        empresa = vinculo.sudo().convenio_id.convenio_company_id or self.env.company
        pedido = Pedido.create({
            "company_id": empresa.id, "vinculo_id": vinculo.id, "novo_id": novo.id,
            "antigo_fica": antigo_fica, "motivo_tipo": motivo_tipo,
            "motivo": " ".join((motivo or "").split()) or False,
            "prova": prova or False, "prova_nome": prova_nome or False,
            "termo_novo": termo_novo, "termo_novo_nome": termo_novo_nome or "termo_novo.pdf",
            "preparado_por_id": self.env.uid})
        nota = _("%(quem)s preparou a transferência de titularidade de %(de)s para %(para)s "
                 "(%(m)s). Abra o pedido, confira os documentos e conclua (\"Concluir a "
                 "transferência\") ou recuse.") % {
            "quem": self.env.user.name, "de": vinculo.sudo().paciente_id.name,
            "para": novo.sudo().paciente_id.name,
            "m": dict(MOTIVOS_TRANSFERENCIA)[motivo_tipo].split(" (")[0]}
        for responsavel in empresa._gz_contato_responsaveis():
            pedido.activity_schedule(TIPO_GESTOR, user_id=responsavel.id, note=nota,
                                     summary=_(RESUMO_ATIVIDADE))
        pedido.message_post(body=Markup("<p>%s</p>") % nota, subtype_xmlid="mail.mt_note")
        return pedido

    # ── o gestor conclui ou recusa ───────────────────────────────────
    def _gz_exigir_decisor(self):
        self.env["gz.clinica.paciente.convenio"]._gz_exigir_gestor_transferencia()
        self.check_access("write")

    def action_gz_concluir(self):
        """Abre a janela S6 ("o que vai acontecer") — o "Sim, prosseguir" conclui."""
        self.ensure_one()
        self._gz_exigir_decisor()
        return {"type": "ir.actions.act_window", "name": _("Transferir titularidade"),
                "res_model": "gz.clinica.contrato.transferir.wizard", "view_mode": "form",
                "target": "new",
                "context": {"default_vinculo_id": self.vinculo_id.id,
                            "default_pedido_id": self.id, "default_novo_id": self.novo_id.id,
                            "default_antigo_fica": self.antigo_fica,
                            "default_motivo_tipo": self.motivo_tipo,
                            "default_motivo": self.motivo or ""}}

    @api.private
    def _gz_concluir(self):
        self.ensure_one()
        self._gz_exigir_decisor()
        self.env.cr.execute("SELECT id FROM gz_clinica_transferencia WHERE id = %s FOR UPDATE",
                            (self.id,))
        self.invalidate_recordset(["estado"])
        pedido = self.sudo()
        if pedido.estado != "a_conferir":
            raise UserError(_("Esta transferência já foi decidida."))
        self.vinculo_id.gz_transferir_titularidade(
            self.novo_id, pedido.antigo_fica, pedido.motivo, motivo_tipo=pedido.motivo_tipo,
            prova=pedido.prova, prova_nome=pedido.prova_nome, termo_novo=pedido.termo_novo,
            termo_novo_nome=pedido.termo_novo_nome)
        pedido._gz_decidir("concluida", _("Transferência concluída por %s.") % self.env.user.name)
        return True

    def action_gz_recusar(self):
        for pedido in self:
            pedido._gz_exigir_decisor()
            if pedido.sudo().estado != "a_conferir":
                raise UserError(_("Esta transferência já foi decidida."))
            pedido.sudo()._gz_decidir("recusada", _("Transferência recusada por %s. Nada mudou "
                                                     "no contrato.") % self.env.user.name)
        return True

    def _gz_decidir(self, estado, texto):
        self.ensure_one()
        self.with_context(**{MARCA_PEDIDO: MARCA}).sudo().write({
            "estado": estado, "decidido_por_id": self.env.uid,
            "decidido_em": fields.Datetime.now()})
        self.message_post(body=Markup("<p>%s</p>") % texto, subtype_xmlid="mail.mt_note")
        atividades = self.activity_ids.filtered(lambda a: a.summary == _(RESUMO_ATIVIDADE))
        if atividades:
            atividades.action_feedback(feedback=texto)

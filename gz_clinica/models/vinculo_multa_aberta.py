# -*- coding: utf-8 -*-
"""Readesão: um formato só e a multa de contrato anterior em aberto (onda 2 do ciclo do contrato,
tarefa O2D — achado C8; decisão D5 do dono, 24/11/2026).

* **C8 — um formato.** A readesão é sempre LINHA NOVA (D6, onda 1) e o histórico diz "Readesão"
  sempre que a pessoa já teve contrato ENCERRADO como titular neste convênio
  (`_gz_e_readesao`) — pelo site, pelo "Contrato novo" do balcão e pelo backend. O site gravava
  "Adesão pelo autoatendimento" (o rótulo vinha só da marca `gz_adesao_nova`).
* **D5 — multa em aberto (decisão do dono de 24/11 19:09: não bloqueia).** Sem isto, cancelar e
  readerir esquecia a multa (SEG-6, ODO-5). Máxima do dono: facilitar a vida da recepcionista e a
  entrada de titulares e dependentes — ninguém fica de fora esperando. A readesão CONCLUI na hora;
  se a pessoa tem multa de contrato anterior neste convênio **em aberto** (`gz_multas_em_aberto`):
    - a fatura da multa (evento "multa" com `fatura_id`, como `_gz_registrar_cancelamento` e a
      conferência do gestor no balcão a lançam) não cancelada e sem quitação no Odoo
      (`payment_state` fora de pago/em pagamento/estornado);
    - ou a multa que ainda espera a conferência do gestor (ponto de contribuição
      `_gz_multas_a_conferir`: o termo de cancelamento do balcão com a multa "A conferir pelo
      gestor", `gz_portal_recepcao`);
  ela vai junto para a fila "a conferir" do gestor (`_gz_registrar_multa_em_aberto`): o estado
  "A conferir pelo gestor" no contrato NOVO (`gz_multa_anterior_estado`), a tarefa para os
  gestores da unidade e a nota na ficha. O gestor (ou o administrador) registra a situação —
  **Quitada**, **Parcelada** ou **Perdoada**, com motivo —, o registro entra no histórico do
  contrato anterior (evento `multa_resolvida`, imutável) e o estado do contrato novo passa a ela.
  Nada disso tem efeito sobre o contrato novo.

O texto à recepção e ao associado é só informativo ("há uma multa do contrato anterior; o gestor
vai tratar") e nunca condiciona a entrada. A redação vai ao advogado mesmo assim (D5, plano §7).
"""
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.fields import Domain

from .gestor_caixa import TIPO_GESTOR
from .gz_marcas import MARCA

#: a resolução da multa de contrato anterior, pelo gestor (D5)
MULTA_RESOLUCOES = [("quitada", "Quitada"), ("parcelada", "Parcelada"),
                    ("perdoada", "Perdoada")]
#: `account.move.payment_state` em que a fatura NÃO está mais em aberto (Odoo 19,
#: `account/models/account_move.py`, PAYMENT_STATE_SELECTION)
FATURA_SEM_DEBITO = ("paid", "in_payment", "reversed", "invoicing_legacy")
#: REAUD-3 (C3): a fatura que já recebeu pagamento (total, em pagamento ou parcial) — o desfazer da
#: saída é recusado (o mesmo `payment_state` do Odoo 19)
FATURA_COM_PAGAMENTO = ("paid", "in_payment", "partial")


def _moeda(valor):
    texto = "{:,.2f}".format(valor or 0.0)
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


class GzClinicaVinculoEventoMulta(models.Model):
    _inherit = "gz.clinica.vinculo.evento"

    tipo = fields.Selection(
        selection_add=[("multa_resolvida", "Multa anterior resolvida (gestor)")],
        ondelete={"multa_resolvida": "cascade"})
    gz_multa_resolucao = fields.Selection(
        MULTA_RESOLUCOES, string="Resolução da multa", readonly=True,
        help="Como o gestor resolveu a multa de contrato anterior em aberto, para a readesão "
             "seguir: quitada, parcelada ou perdoada (com o motivo no evento).")


class GzClinicaVinculoMultaAberta(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    gz_multa_anterior_estado = fields.Selection(
        [("a_conferir", "A conferir pelo gestor")] + MULTA_RESOLUCOES,
        string="Multa do contrato anterior", readonly=True, copy=False, index="btree_not_null",
        help="Readesão com multa de contrato anterior em aberto: fica a conferir pelo gestor, que "
             "registra se foi quitada, parcelada ou perdoada. Sem efeito sobre este contrato.")
    gz_multa_anterior_texto = fields.Text(
        "Multa do contrato anterior (detalhe)", readonly=True, copy=False)

    # ── C8: é readesão? ─────────────────────────────────────────────────
    def _gz_contratos_encerrados(self):
        """As OUTRAS linhas de titular desta pessoa neste convênio que já foram contrato e estão
        encerradas (o critério do D6, `_gz_tem_contrato_anterior`)."""
        self.ensure_one()
        if not (self.paciente_id and self.convenio_id):
            return self.browse()
        return self.sudo().search([
            ("id", "!=", self.id or 0), ("paciente_id", "=", self.paciente_id.id),
            ("convenio_id", "=", self.convenio_id.id), ("tipo_titularidade", "=", "titular"),
            ("ativo", "=", False),
        ]).filtered(lambda v: v._gz_tem_contrato_anterior())

    def _gz_e_readesao(self):
        """Este titular volta a um convênio em que já teve contrato encerrado? É o rótulo
        "Readesão" do histórico (C8), decidido aqui, no servidor — pelo site, balcão ou backend."""
        self.ensure_one()
        return self.tipo_titularidade == "titular" and bool(self._gz_contratos_encerrados())

    # ── D5: multa de contrato anterior em aberto ────────────────────────
    @api.model
    def _gz_fatura_em_aberto(self, fatura):
        fatura = fatura.sudo()
        return bool(fatura) and fatura.state != "cancel" \
            and fatura.payment_state not in FATURA_SEM_DEBITO

    @api.model
    def _gz_multas_de_dependente_em_aberto(self, titular, convenio):
        """As multas PRÓPRIAS de dependente (S2) da família de `titular` (res.partner) em
        `convenio` ainda em aberto (a fatura sem baixa), separadas pelo contrato — (do contrato
        ATUAL, de contratos ANTERIORES), eventos "multa". A regra única das duas decisões do dono
        (15/12): a do contrato atual trava a INCLUSÃO (S2g); a de contrato anterior segue a D5 na
        readesão (não trava; vai ao gestor, `gz_multas_em_aberto`). Sem contrato ativo, toda multa
        é de contrato anterior."""
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        if not (titular and convenio):
            return Evento, Evento
        # BUG-6 (C2): a família pela LINHAGEM (a transferência de titularidade não apaga a multa
        # de dependente do titular anterior) — o mesmo domínio das trocas e da quarentena
        eventos = Evento.search(
            self._gz_dominio_eventos_familia(titular, convenio)
            & Domain([("convenio_id", "=", convenio.id), ("tipo", "=", "multa"),
                      ("vinculo_id.tipo_titularidade", "=", "dependente")]),
            order="id").filtered(lambda e: self._gz_fatura_em_aberto(e.fatura_id))
        # BUG-2 (C2): a multa resolvida depois (pelo gestor) não está em aberto — REAUD-5 (C3): a
        # regra única `_gz_resolvida_depois`
        resolucoes = self._gz_resolucoes_de_multa(eventos.vinculo_id)
        eventos = eventos.filtered(
            lambda e: not self._gz_resolvida_depois(resolucoes, e.vinculo_id.id, e.id))
        inicio = self._gz_inicio_contrato_familia(titular.id, convenio.id)
        if not inicio:
            return Evento, eventos
        atual = eventos.filtered_domain(self._gz_depois_do_inicio(inicio))
        return atual, eventos - atual

    @api.model
    def _gz_multa_de_dependente_em_aberto(self, titular, convenio):
        """S2g (sabatina do dono, 06/12; decisão de 15/12): quanto a família de `titular`
        (res.partner) em `convenio` deve de multa PRÓPRIA de dependente (S2) DO CONTRATO ATUAL
        ainda em aberto. Enquanto houver, a INCLUSÃO é recusada (`gz_previa_entrada`,
        `_gz_incluir_dependente`). A de contrato anterior não trava a readesão (D5)."""
        atual, _anteriores = self._gz_multas_de_dependente_em_aberto(titular, convenio)
        return sum(e.valor or 0.0 for e in atual)

    @api.model
    def _gz_quem_deve_multa_de_dependente(self, titular, convenio):
        """Q-B (dono, 15/12): os nomes de quem saiu deixando a multa própria em aberto (a do
        contrato atual, a que trava) — a recusa diz de quem é a multa."""
        atual, _anteriores = self._gz_multas_de_dependente_em_aberto(titular, convenio)
        return ", ".join(n for n in atual.vinculo_id.paciente_id.mapped("name") if n)

    @api.model
    def _gz_multas_a_conferir(self, vinculos):
        """Ponto de contribuição (D5): a multa que AINDA não virou evento — espera a conferência
        do gestor no módulo que a guarda. [{"vinculo", "valor", "texto", "depois_de"}], onde
        `depois_de` é o id de evento depois do qual um registro do gestor a cobre. Aqui, nada."""
        return []

    @api.private
    @api.model
    def gz_multas_em_aberto(self, paciente, convenio):
        """As multas de contrato anterior EM ABERTO de `paciente` em `convenio` (D5):
        [{"vinculo", "valor", "texto", "fatura", "depois_de"}]. Fica de fora a multa que o gestor
        já resolveu (evento `multa_resolvida` no mesmo vínculo, registrado depois dela)."""
        if not (paciente and convenio):
            return []
        Vinculo = self.sudo()
        vinculos = Vinculo.search([
            ("paciente_id", "=", paciente.id), ("convenio_id", "=", convenio.id),
            ("tipo_titularidade", "=", "titular")])
        if not vinculos:
            return []
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        # decisão do dono (15/12): a multa PRÓPRIA de dependente (S2) de contrato anterior segue a
        # D5 — a readesão não trava; vai ao gestor junto com a do titular (e o registro dele fica
        # no vínculo do dependente)
        _atual, anteriores = Vinculo._gz_multas_de_dependente_em_aberto(paciente, convenio)
        eventos = Evento.search([("vinculo_id", "in", vinculos.ids), ("tipo", "=", "multa")],
                                order="id")
        pendencias = []
        for evento in eventos:
            if not self._gz_fatura_em_aberto(evento.fatura_id):
                continue
            pendencias.append({
                "vinculo": evento.vinculo_id, "valor": evento.valor or 0.0,
                "fatura": evento.fatura_id, "depois_de": evento.id,
                "texto": _("multa de R$ %(v)s do contrato encerrado (fatura %(f)s, sem baixa)") % {
                    "v": _moeda(evento.valor), "f": evento.fatura_id.name or evento.fatura_id.id}})
        for evento in anteriores:
            pendencias.append({
                "vinculo": evento.vinculo_id, "valor": evento.valor or 0.0,
                "fatura": evento.fatura_id, "depois_de": evento.id,
                "texto": _("multa de R$ %(v)s da saída de %(p)s, dependente do contrato "
                           "encerrado (fatura %(f)s, sem baixa)") % {
                    "v": _moeda(evento.valor), "p": evento.paciente_id.name or "-",
                    "f": evento.fatura_id.name or evento.fatura_id.id}})
        pendencias += Vinculo._gz_multas_a_conferir(vinculos)
        resolucoes = self._gz_resolucoes_de_multa(vinculos | anteriores.vinculo_id)
        return [p for p in pendencias if not self._gz_resolvida_depois(
            resolucoes, p["vinculo"].id, p.get("depois_de"))]

    @api.model
    def _gz_resolucoes_de_multa(self, vinculos):
        """REAUD-5 (C3): {id do vínculo: id do último evento `multa_resolvida` dele} — com
        `_gz_resolvida_depois`, a regra única de "a multa já foi resolvida pelo gestor" (a trava
        S2g e a readesão, D5, leem esta)."""
        resolucoes = {}
        if not vinculos:
            return resolucoes
        for evento in self.env["gz.clinica.vinculo.evento"].sudo().search(
                [("vinculo_id", "in", vinculos.ids), ("tipo", "=", "multa_resolvida")]):
            resolucoes[evento.vinculo_id.id] = max(resolucoes.get(evento.vinculo_id.id, 0),
                                                   evento.id)
        return resolucoes

    @staticmethod
    def _gz_resolvida_depois(resolucoes, vinculo_id, depois_de):
        """A multa (o evento `depois_de`, ou a pendência que ele cobre) foi resolvida DEPOIS dela
        no mesmo vínculo (`resolucoes`, de `_gz_resolucoes_de_multa`)?"""
        return resolucoes.get(vinculo_id, 0) > (depois_de or 0)

    def _gz_texto_multa_em_aberto(self, pendencias):
        """A frase da readesão com multa anterior em aberto. SÓ INFORMATIVA (dono, 24/11 19:09):
        a readesão vale normalmente; não condiciona nem soa como recusa."""
        self.ensure_one()
        return _(
            "Readesão de %(n)s concluída. Há uma multa do contrato anterior (%(m)s): o gestor da "
            "unidade vai tratar. Nada muda no contrato novo.") % {
            "n": self.paciente_id.name,
            "m": "; ".join(p["texto"] for p in pendencias)}

    def _gz_registrar_multa_em_aberto(self):
        """D5: a readesão (este titular, já concluída) com multa de contrato anterior em aberto
        entra na fila "a conferir" do gestor — o estado no contrato novo, a tarefa para os gestores
        da unidade e a nota na ficha. Não bloqueia nada. O ponto único: `create` do titular e
        `_gz_readesao`. Devolve o texto informativo, ou "" sem multa em aberto."""
        self.ensure_one()
        pendencias = self.gz_multas_em_aberto(self.paciente_id, self.convenio_id)
        if not pendencias:
            return ""
        texto = self._gz_texto_multa_em_aberto(pendencias)
        self.sudo().with_context(gz_transferencia=MARCA).write({
            "gz_multa_anterior_estado": "a_conferir", "gz_multa_anterior_texto": texto})
        pessoa = self.paciente_id.sudo()
        nota = texto + " " + _("Registre em \"Multa anterior\" (no contrato encerrado, na aba "
                               "Convênio da ficha) se ela foi quitada, parcelada ou perdoada, "
                               "com o motivo.")
        empresa = self.convenio_id.sudo().convenio_company_id or self.env.company
        for responsavel in empresa._gz_contato_responsaveis():
            pessoa.activity_schedule(
                TIPO_GESTOR, user_id=responsavel.id, note=nota,
                summary=_("Conferir a multa do contrato anterior de %s") % pessoa.name)
        pessoa.with_context(gz_registro_clinico=True).message_post(
            body=Markup("<p>%s</p>") % texto, subtype_xmlid="mail.mt_note")
        return texto

    @api.private
    @api.model
    def gz_resolver_multa_em_aberto(self, paciente, convenio, resolucao, motivo):
        """O gestor (ou o administrador) registra como a multa de contrato anterior em aberto foi
        resolvida — quitada, parcelada ou perdoada —, com motivo. Um evento `multa_resolvida` por
        contrato encerrado com pendência (histórico imutável) e a nota na ficha. Devolve os
        eventos."""
        if not self._gz_pode_isentar():
            raise AccessError(_("Registrar a multa de contrato anterior (quitada, parcelada ou "
                                "perdoada) é do gestor da unidade ou do administrador."))
        if resolucao not in dict(MULTA_RESOLUCOES):
            raise UserError(_("Escolha: quitada, parcelada ou perdoada."))
        motivo = " ".join((motivo or "").split())
        if not motivo:
            raise UserError(_("Escreva o motivo."))
        pendencias = self.gz_multas_em_aberto(paciente, convenio)
        if not pendencias:
            raise UserError(_("%s não tem multa de contrato anterior em aberto neste convênio.")
                            % paciente.name)
        # o contrato encerrado visível a quem registra (multiempresa), antes de gravar em `sudo`
        for pendencia in pendencias:
            pendencia["vinculo"].with_env(self.env).check_access("read")
        rotulo = dict(MULTA_RESOLUCOES)[resolucao]
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        eventos = Evento.browse()
        por_vinculo = {}
        for pendencia in pendencias:
            por_vinculo.setdefault(pendencia["vinculo"], []).append(pendencia)
        for vinculo, itens in por_vinculo.items():
            texto = _("Multa de contrato anterior %(r)s por %(q)s: %(m)s (%(o)s).") % {
                "r": rotulo.lower(), "q": self.env.user.name, "m": motivo,
                "o": "; ".join(p["texto"] for p in itens)}
            faturas = [p["fatura"] for p in itens if p.get("fatura")]
            eventos |= Evento.create({
                "vinculo_id": vinculo.id, "paciente_id": vinculo.paciente_id.id,
                "titular_id": (vinculo.titular_id or vinculo.paciente_id).id,
                "convenio_id": vinculo.convenio_id.id, "plano_id": vinculo.plano_id.id or False,
                "tipo": "multa_resolvida", "gz_multa_resolucao": resolucao, "motivo": texto,
                "valor": sum(p["valor"] for p in itens),
                "fatura_id": faturas[0].id if len(faturas) == 1 else False,
            })
            vinculo.paciente_id.sudo().with_context(gz_registro_clinico=True).message_post(
                body=Markup("<p>%s</p>") % texto, subtype_xmlid="mail.mt_note")
        # a fila "a conferir": o contrato novo (readesão) passa à situação registrada, e a tarefa
        # do gestor se encerra com o registro
        novos = self.sudo().search([
            ("paciente_id", "=", paciente.id), ("convenio_id", "=", convenio.id),
            ("gz_multa_anterior_estado", "=", "a_conferir")])
        novos.with_context(gz_transferencia=MARCA).write({"gz_multa_anterior_estado": resolucao})
        resumo = _("Multa do contrato anterior %(r)s por %(q)s: %(m)s") % {
            "r": rotulo.lower(), "q": self.env.user.name, "m": motivo}
        tarefas = paciente.sudo().activity_ids.filtered(
            lambda a: (a.summary or "").startswith(_("Conferir a multa do contrato anterior")))
        if tarefas:
            tarefas.action_feedback(feedback=resumo)
        return eventos

    def action_gz_multa_em_aberto(self):
        """Abre "Multa de contrato anterior" (o gestor registra a situação) — no contrato
        encerrado da pessoa."""
        self.ensure_one()
        if not self._gz_pode_isentar():
            raise AccessError(_("Registrar a multa de contrato anterior é do gestor da unidade ou "
                                "do administrador."))
        self.check_access("read")
        return {"type": "ir.actions.act_window", "res_model": "gz.clinica.multa.aberta.wizard",
                "view_mode": "form", "target": "new", "name": _("Multa de contrato anterior"),
                "context": {"default_paciente_id": self.paciente_id.id,
                            "default_convenio_id": self.convenio_id.id}}

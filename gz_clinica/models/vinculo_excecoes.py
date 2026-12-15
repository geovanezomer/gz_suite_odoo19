# -*- coding: utf-8 -*-
"""Exceções do administrador no contrato do convênio (pedido do dono, 09/11/2026).

"Preciso ter a opção, apenas para o administrador, de desfazer a saída feita por engano (...) e de
aprovar manualmente, contornando [a quarentena de reinclusão], desde que o aprovador seja o
administrador. Enfim são exceções."

Duas portas, motivo obrigatório, tudo no histórico do contrato (`gz.clinica.vinculo.evento`,
imutável). Sem tetos nem registros extras além do evento (decisão do dono: proporcionalidade). Quem
pode (decisão do dono de 09/11 19:04, conselho V3 OPS-3; o grupo no botão E a conferência no
servidor): "Desfazer a saída" — o GESTOR (`gz_clinica.group_gestor`) e o administrador: é
reversível, sem taxa nem troca; "Reincluir sem quarentena" — só o administrador
(`base.group_system`).

* **Desfazer a saída** (`gz_desfazer_saida`): o dependente desligado por engano volta como se não
  tivesse saído — MESMA data de adesão, sem taxa, sem evento de inclusão, sem troca. Grava o evento
  `exclusao_anulada`, ligado à exclusão anulada (`evento_anulado_id`); a quarentena e a contagem de
  trocas ignoram a exclusão anulada (`anulacao_ids`). Recusa: a pessoa voltou a outro vínculo ativo
  no convênio; a exclusão não é o último fato do vínculo; o titular saiu; a família começou um
  contrato novo depois (readesão); a família já está no limite de dependentes.
* **Reincluir sem quarentena** (`gz_reincluir_sem_quarentena`) — só quando o plano tem quarentena
  (obra 2811, F3.2/PRD-B1: com a quarentena zero não há o que dispensar, e a reinclusão cobrava a
  taxa e recomeçava o prazo de quem saiu por engano — o caminho é "Desfazer a saída"): a reinclusão de sempre
  (`write({"ativo": True})` → `_gz_incluir_dependente(reinclusao=True)`: prazo de uso recomeça,
  limite de dependentes, conta como troca se houve saída no período, taxa de inclusão), só que a
  quarentena não recusa; o evento de inclusão diz que ela foi dispensada, por quem e por quê.
"""
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .gz_marcas import MARCA, gz_marca

#: a marca do servidor que dispensa a quarentena (posta só por `gz_reincluir_sem_quarentena`,
#: depois de conferir o administrador)
MARCA_SEM_QUARENTENA = "gz_quarentena_dispensada"


class GzClinicaVinculoEventoExcecao(models.Model):
    _inherit = "gz.clinica.vinculo.evento"

    tipo = fields.Selection(
        selection_add=[("exclusao_anulada", "Saída desfeita (engano)")],
        ondelete={"exclusao_anulada": "cascade"})
    evento_anulado_id = fields.Many2one(
        "gz.clinica.vinculo.evento", "Exclusão anulada", readonly=True, index="btree_not_null",
        ondelete="restrict",
        help="A exclusão desfeita (saída feita por engano).")
    anulacao_ids = fields.One2many(
        "gz.clinica.vinculo.evento", "evento_anulado_id", "Anulada por", readonly=True,
        help="Preenchido quando esta exclusão foi desfeita (saída por engano): ela deixa de contar "
             "na quarentena e nas trocas.")


class GzClinicaVinculoExcecao(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    # ── conferências comuns ─────────────────────────────────────────────
    def _gz_excecao_conferir(self, motivo, so_admin=True):
        """Quem pode (o administrador; `so_admin=False`: também o gestor), o vínculo visível a ele
        (multiempresa) e o motivo. Devolve o motivo limpo. A regra do VÍNCULO (pode voltar?) é de
        `_gz_excecao_impedimento` / `_gz_desfazer_conferir` (RA-3: uma fonte só)."""
        self.ensure_one()
        if so_admin and not self.env.user.has_group("base.group_system"):
            raise AccessError(_("Reincluir sem quarentena é só do administrador do sistema."))
        if not so_admin and not self.env.user.has_group("gz_clinica.group_gestor"):
            raise AccessError(_("Desfazer a saída é do gestor da unidade ou do administrador."))
        self.check_access("read")
        motivo = " ".join((motivo or "").split())
        if not motivo:
            raise UserError(_("Escreva o motivo."))
        return motivo

    def _gz_excecao_impedimento(self):
        """Por que este vínculo NÃO pode voltar pelas exceções ("" = pode): só dependente,
        desligado, com o titular ativo no convênio e sem outro vínculo ativo (ou aguardando) da
        pessoa no convênio. A regra comum do "Desfazer a saída" e do "Reincluir sem quarentena"."""
        self.ensure_one()
        vinculo = self.sudo()
        if vinculo.tipo_titularidade != "dependente":
            return _("Esta exceção vale só para dependente. A volta do titular é readesão.")
        if vinculo.ativo:
            return _("%s já está ativo na família.") % vinculo.paciente_id.name
        if not vinculo.titular_id or not vinculo.search_count([
                ("paciente_id", "=", vinculo.titular_id.id),
                ("convenio_id", "=", vinculo.convenio_id.id),
                ("tipo_titularidade", "=", "titular"), ("ativo", "=", True)], limit=1):
            return _("O titular %s não está ativo neste convênio: a família não tem contrato "
                     "para a pessoa voltar.") % vinculo.titular_id.name
        if vinculo.search_count([
                ("id", "!=", vinculo.id), ("paciente_id", "=", vinculo.paciente_id.id),
                ("convenio_id", "=", vinculo.convenio_id.id), "|", ("ativo", "=", True),
                ("aguardando_aprovacao", "=", True)], limit=1):
            return _("%s já tem outro vínculo ativo neste convênio (outra família ou outro "
                     "contrato).") % vinculo.paciente_id.name
        return ""

    def _gz_ultima_saida(self):
        """A exclusão (não anulada) que é o ÚLTIMO fato deste vínculo, ou vazio. BUG-2 (revisão
        da F3, C2): a multa própria lançada pela MESMA saída (S2, o evento "multa" logo depois
        dela) não conta como fato novo."""
        self.ensure_one()
        eventos = self.env["gz.clinica.vinculo.evento"].sudo().search(
            [("vinculo_id", "=", self.id)], order="data desc, id desc")
        for ultimo in eventos:
            if ultimo.tipo == "multa" and self._gz_multa_da_saida(ultimo, eventos):
                continue
            if ultimo.tipo == "exclusao" and not ultimo.anulacao_ids:
                return ultimo
            break
        return eventos.browse()

    @staticmethod
    def _gz_multa_da_saida(multa, eventos):
        """A `multa` é a multa própria da saída deste vínculo: o fato anterior a ela é a exclusão."""
        anteriores = eventos.filtered(lambda e: (e.data, e.id) < (multa.data, multa.id)
                                      and e.tipo != "multa")
        return bool(anteriores) and anteriores.sorted(
            lambda e: (e.data, e.id), reverse=True)[0].tipo == "exclusao"

    def _gz_desfazer_multa_da_saida(self, saida, texto):
        """BUG-2 (C2): a saída desfeita leva junto a multa própria dela — a fatura em rascunho é
        cancelada; a já emitida e ainda em aberto fica com o registro "multa_resolvida" (perdoada:
        a saída não aconteceu), e assim não trava mais a inclusão (S2g)."""
        Evento = self.env["gz.clinica.vinculo.evento"].sudo()
        multas = Evento.search([("vinculo_id", "=", self.id), ("tipo", "=", "multa"),
                                ("id", ">", saida.id)])
        for multa in multas:
            fatura = multa.fatura_id.sudo()
            if fatura and fatura.state == "draft":
                fatura.button_cancel()
                continue
            if fatura and not self._gz_fatura_em_aberto(fatura):
                continue
            Evento.create({
                "vinculo_id": self.id, "paciente_id": self.paciente_id.id,
                "titular_id": multa.titular_id.id, "convenio_id": self.convenio_id.id,
                "plano_id": self.plano_id.id or False, "tipo": "multa_resolvida",
                "gz_multa_resolucao": "perdoada", "valor": multa.valor,
                "fatura_id": fatura.id or False,
                "motivo": _("Multa da saída desfeita: %s") % texto})
        return multas

    def _gz_desfazer_conferir(self):
        """RA-3 (correção 2 da obra 0512): a regra ÚNICA de "a saída pode ser desfeita" (Q50).
        Devolve (a saída a desfazer, "") ou (vazio, o porquê). Sem levantar e sem conferir quem
        pede: a prévia do "Incluir de novo" (`_gz_saida_desfazivel`) e o "Desfazer a saída" do
        gestor (`gz_desfazer_saida`, que confere o papel antes) leem esta mesma regra. As
        condições: as da exceção (`_gz_excecao_impedimento`), a saída é o ÚLTIMO fato do vínculo,
        a família não recomeçou o contrato (readesão) depois dela, e a família não está no limite
        de dependentes do plano."""
        self.ensure_one()
        vinculo = self.sudo()
        vazio = self.env["gz.clinica.vinculo.evento"]
        impedimento = vinculo._gz_excecao_impedimento()
        if impedimento:
            return vazio, impedimento
        saida = vinculo._gz_ultima_saida()
        if not saida:
            return vazio, _("A saída de %s não é o último registro do contrato dele: depois dela "
                            "houve outra entrada ou outro fato. Use \"Reincluir\" se for o "
                            "caso.") % vinculo.paciente_id.name
        inicio = self._gz_inicio_contrato_familia(vinculo.titular_id.id, vinculo.convenio_id.id)
        if isinstance(inicio, models.BaseModel) and inicio.id > saida.id:
            return vazio, _("A família começou um contrato novo (readesão) depois da saída de "
                            "%s. Use \"Reincluir\".") % vinculo.paciente_id.name
        plano = vinculo.plano_id
        if plano.dependentes_max and len(self._gz_vinculos_familia(
                vinculo.titular_id, convenio=vinculo.convenio_id)) >= plano.dependentes_max:
            return vazio, _("A família já tem %(max)s dependente(s), o limite do plano "
                            "%(plano)s.") % {"max": plano.dependentes_max, "plano": plano.name}
        return saida, ""

    def _gz_saida_desfazivel(self):
        """Q50 (obra 0512): a saída que o gestor PODE desfazer ("Desfazer a saída"), ou vazio. A
        regra é `_gz_desfazer_conferir` (RA-3: a mesma do `gz_desfazer_saida`)."""
        return self._gz_desfazer_conferir()[0]

    # ── 1. Desfazer a saída feita por engano ────────────────────────────
    @api.private
    def gz_desfazer_saida(self, motivo):
        """O dependente desligado por engano volta como se não tivesse saído (gestor ou
        administrador)."""
        motivo = self._gz_excecao_conferir(motivo, so_admin=False)
        vinculo = self.sudo()
        # A10 (11/11/2026): a trava da família ANTES de ler a regra (dois gestores ao mesmo tempo
        # passavam os dois pelo limite de dependentes)
        if vinculo.titular_id and vinculo.tipo_titularidade == "dependente":
            vinculo._gz_travar_familia(vinculo.titular_id)
        saida, recusa = vinculo._gz_desfazer_conferir()      # RA-3: a regra única
        if recusa:
            raise UserError(recusa)
        # o caminho de gravação do SISTEMA: sem reinclusão (sem nova adesão, taxa, troca nem
        # quarentena) — a pessoa nunca saiu
        vinculo.with_context(gz_transferencia=MARCA).write({"ativo": True})
        texto = _("Saída de %(data)s desfeita por %(quem)s: %(motivo)s") % {
            "data": fields.Datetime.context_timestamp(self, saida.data).strftime("%d/%m/%Y"),
            "quem": self.env.user.name, "motivo": motivo}
        vinculo._gz_desfazer_multa_da_saida(saida, texto)
        self.env["gz.clinica.vinculo.evento"].sudo().create({
            "vinculo_id": vinculo.id, "paciente_id": vinculo.paciente_id.id,
            "titular_id": saida.titular_id.id or vinculo.titular_id.id,
            "convenio_id": vinculo.convenio_id.id, "plano_id": vinculo.plano_id.id or False,
            "tipo": "exclusao_anulada", "evento_anulado_id": saida.id, "motivo": texto,
        })
        vinculo.paciente_id.with_context(gz_registro_clinico=True).message_post(
            body=Markup("<p>%s</p>") % texto, subtype_xmlid="mail.mt_note")
        return True

    # ── 2. Reincluir sem a quarentena ───────────────────────────────────
    @api.private
    def gz_reincluir_sem_quarentena(self, motivo):
        """A reinclusão de sempre, com a quarentena dispensada pelo administrador. Só com
        quarentena no plano (obra 2811, F3.2/PRD-B1)."""
        motivo = self._gz_excecao_conferir(motivo)
        impedimento = self._gz_excecao_impedimento()
        if impedimento:
            raise UserError(impedimento)
        if not self._gz_tem_quarentena():
            raise UserError(_(
                "O plano de %s não tem quarentena: não há o que dispensar. Se a saída foi engano, "
                "use \"Desfazer a saída\" (sem taxa e sem recomeçar prazos); se a pessoa volta de "
                "verdade, use \"Incluir dependente\".") % self.sudo().paciente_id.name)
        self.sudo().with_context(**{MARCA_SEM_QUARENTENA: MARCA,
                                    "gz_quarentena_motivo": motivo}).write({"ativo": True})
        return True

    def _gz_tem_quarentena(self):
        """O plano deste vínculo (ou o congelado no titular da família) tem quarentena de
        reinclusão (> 0 dias)? É o plano que a regra (`_gz_quarentena`) lê."""
        self.ensure_one()
        vinculo = self.sudo()
        planos = vinculo.plano_id | self._gz_plano_da_familia(
            vinculo.titular_id.id, vinculo.convenio_id.id)
        return any(plano.quarentena_reinclusao_dias > 0 for plano in planos)

    def _gz_quarentena_dispensada(self):
        """O texto do evento de inclusão quando a quarentena foi dispensada, ou "" (a marca só
        o servidor põe — `gz_reincluir_sem_quarentena`, depois de conferir o administrador)."""
        if not gz_marca(self.env, MARCA_SEM_QUARENTENA):
            return ""
        return _("Quarentena dispensada pelo administrador %(quem)s: %(motivo)s") % {
            "quem": self.env.user.name,
            "motivo": self.env.context.get("gz_quarentena_motivo") or "-"}

    def action_gz_excecao_saida(self):
        """Abre o assistente das exceções (gestor ou administrador; reincluir sem quarentena, só o
        administrador e só com quarentena no plano — o assistente mostra só "Desfazer" ao gestor e
        a todos quando o plano não tem quarentena)."""
        self.ensure_one()
        if not self.env.user.has_group("gz_clinica.group_gestor"):
            raise AccessError(_("Desfazer a saída é do gestor da unidade ou do administrador."))
        self.check_access("read")
        return {"type": "ir.actions.act_window", "res_model": "gz.clinica.vinculo.excecao.wizard",
                "view_mode": "form", "target": "new", "name": _("Exceções"),
                "context": {"default_vinculo_id": self.id}}

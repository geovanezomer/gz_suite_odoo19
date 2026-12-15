# -*- coding: utf-8 -*-
"""Painel "O que falta no RH?" — espelho do fechamento_situacao.

Uma competência, uma tela: pontos abertos (e quantos com ímpares),
espelhos sem assinatura (e há quantos dias), folhas por situação,
títulos não gerados, PJs sem nota, alertas legais do banco de horas.
Cada número com botão que abre a lista já filtrada.
"""
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models


class GzRhPainel(models.TransientModel):
    _name = "gz.rh.painel"
    _description = "O que falta no RH?"

    competencia = fields.Date(
        string="Competência", required=True,
        default=lambda s: fields.Date.context_today(s).replace(day=1))
    company_ids = fields.Many2many(
        "res.company", string="Empresas",
        default=lambda s: s.env.companies)

    ponto_abertos = fields.Integer(readonly=True)
    ponto_impares = fields.Integer(readonly=True)
    espelhos_pendentes = fields.Integer(readonly=True)
    espelhos_nao_enviados = fields.Integer(readonly=True)
    folhas_pendentes = fields.Integer(readonly=True)
    folhas_divergentes = fields.Integer(readonly=True)
    titulos_faltando = fields.Integer(readonly=True)
    pj_sem_nota = fields.Integer(readonly=True)
    alertas_banco = fields.Text(readonly=True)
    contratos_vencendo = fields.Text(readonly=True)
    resumo = fields.Char(readonly=True)

    @api.onchange("competencia", "company_ids")
    def _onchange_calcular(self):
        self._calcular()

    def _dominio_base(self, extra=None):
        comp = self.competencia.replace(day=1)
        d = [("competencia", ">=", comp),
             ("competencia", "<", comp + relativedelta(months=1)),
             ("company_id", "in", self.company_ids.ids)]
        return d + (extra or [])

    def _calcular(self):
        self.ensure_one()
        if not (self.competencia and self.company_ids):
            return
        Ponto = self.env["gz.ponto.fechamento"]
        Folha = self.env["gz.rh.folha"]
        Rep = self.env["gz.repasse"]

        abertos = Ponto.search(self._dominio_base(
            [("state", "=", "aberto")]))
        self.ponto_abertos = len(abertos)
        self.ponto_impares = len(abertos.filtered("dias_impares"))

        fechados = Ponto.search(self._dominio_base(
            [("state", "=", "fechado")]))
        self.espelhos_pendentes = len(fechados.filtered(
            lambda f: f.gz_assinatura_status == "pendente"))
        self.espelhos_nao_enviados = len(fechados.filtered(
            lambda f: f.gz_assinatura_status == "nao_enviado"))

        folhas = Folha.search(self._dominio_base())
        self.folhas_pendentes = len(folhas.filtered(
            lambda f: f.situacao == "pendente"))
        self.folhas_divergentes = len(folhas.filtered(
            lambda f: f.situacao == "diverge"))
        self.titulos_faltando = len(folhas.filtered(
            lambda f: f.situacao == "ok" and not f.move_id))

        reps = Rep.search(self._dominio_base())
        self.pj_sem_nota = len(reps.filtered(
            lambda r: r.gz_nota_status == "pendente"))

        # Alertas legais do banco (acordo/prazo) — funcionários com
        # saldo positivo no último fechamento.
        alertas = []
        for f in fechados:
            saldo = f._gz_saldo_com_movs() if hasattr(
                f, "_gz_saldo_com_movs") else f.saldo_acumulado
            if saldo > 0:
                alertas += f.employee_id.gz_alertas_banco(
                    saldo, f.competencia.replace(day=1))
        self.alertas_banco = "\n".join(alertas[:15]) or _(
            "Nenhum alerta legal do banco de horas.")

        # Melhoria PJ #5: contratos vencendo em 30 dias (ou vencidos).
        hoje = fields.Date.context_today(self)
        pjs = self.env["hr.employee"].search([
            ("company_id", "in", self.company_ids.ids),
            ("gz_pj_contrato_fim", "!=", False),
            ("gz_pj_contrato_fim", "<=", hoje + relativedelta(days=30)),
        ])
        linhas = []
        for e in pjs:
            if e.gz_pj_contrato_fim < hoje:
                linhas.append(_("%s: contrato VENCIDO em %s — risco "
                                "de vínculo!") % (
                    e.name, e.gz_pj_contrato_fim.strftime("%d/%m/%Y")))
            else:
                linhas.append(_("%s: contrato vence em %s") % (
                    e.name, e.gz_pj_contrato_fim.strftime("%d/%m/%Y")))
        self.contratos_vencendo = "\n".join(linhas) or _(
            "Nenhum contrato PJ vencendo.")

        pendencias = (self.ponto_abertos + self.espelhos_pendentes
                      + self.espelhos_nao_enviados
                      + self.folhas_pendentes + self.folhas_divergentes
                      + self.titulos_faltando + self.pj_sem_nota)
        self.resumo = _("%s pendência(s) em %s") % (
            pendencias, self.competencia.strftime("%m/%Y")) \
            if pendencias else _("Tudo pronto em %s!") \
            % self.competencia.strftime("%m/%Y")

    def gz_mapa(self):
        """Dict do painel — usado pela ferramenta MCP rh_situacao."""
        self.ensure_one()
        self._calcular()
        return {
            "competencia": self.competencia.strftime("%m/%Y"),
            "resumo": self.resumo,
            "ponto_abertos": self.ponto_abertos,
            "ponto_com_impares": self.ponto_impares,
            "espelhos_aguardando_assinatura": self.espelhos_pendentes,
            "espelhos_nao_enviados": self.espelhos_nao_enviados,
            "folhas_pendentes": self.folhas_pendentes,
            "folhas_divergentes": self.folhas_divergentes,
            "titulos_nao_gerados": self.titulos_faltando,
            "pj_sem_nota_fiscal": self.pj_sem_nota,
            "alertas_banco_horas": (self.alertas_banco or "").split("\n"),
        }

    # ---- botões-link: abrem a lista já filtrada ----
    def _abrir(self, modelo, extra, nome):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": nome,
            "res_model": modelo,
            "view_mode": "list,form",
            "domain": self._dominio_base(extra),
        }

    def action_ver_ponto_abertos(self):
        return self._abrir("gz.ponto.fechamento",
                           [("state", "=", "aberto")], _("Pontos abertos"))

    def action_ver_espelhos(self):
        return self._abrir("gz.ponto.fechamento",
                           [("state", "=", "fechado"),
                            ("gz_assinatura_status", "!=", "assinado")],
                           _("Espelhos sem assinatura"))

    def action_ver_folhas_pendentes(self):
        return self._abrir("gz.rh.folha",
                           [("situacao", "in", ("pendente", "diverge"))],
                           _("Folhas a conferir"))

    def action_ver_titulos_faltando(self):
        return self._abrir("gz.rh.folha",
                           [("situacao", "=", "ok"),
                            ("move_id", "=", False)],
                           _("Conferidas sem título"))

    def action_ver_pj_sem_nota(self):
        return self._abrir("gz.repasse",
                           [("gz_nota_status", "=", "pendente")],
                           _("PJs sem nota fiscal"))

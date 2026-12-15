# -*- coding: utf-8 -*-
"""Alertas do RH para o motor de alertas (gz_automation).

PADRÃO DA CASA: o gz_automation decide QUEM recebe, com que
SEVERIDADE, em que JANELA e o que fazer quando ninguém trata
(escalonamento). O RH só diz O QUE está errado.

Antes, estes três avisos existiam como texto dentro do painel
"O que falta no RH?" — só via quem abrisse a tela. Agora vão para os
destinatários cadastrados, deduplicados por assinatura, com
escalonamento se ninguém tratar. O painel continua mostrando (é a
visão de conjunto de quem opera o mês), mas deixou de ser o único
lugar onde a informação existe.

Contrato do gz.alerta: cada item traz codigo, titulo, mensagem e
uma assinatura de deduplicação — a assinatura inclui o que MUDA,
para o alerta se repetir quando a situação piora e não quando o
cron roda.
"""
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models


class GzAlertaRh(models.Model):
    _inherit = "gz.alerta"

    @api.model
    def _gz_fontes(self, company):
        """Alertas de RH, contribuídos de forma isolada.

        Falha aqui — funcionário sem cadastro completo, campo de outro
        módulo ausente — deixa de gerar ESTES alertas e mantém os
        financeiros e fiscais. O cron de alertas não pode parar por
        causa de um domínio.
        """
        alertas = super()._gz_fontes(company)
        return self._gz_contribuir(
            alertas, lambda: self._gz_fontes_rh(company),
            descricao="alertas de RH (gz_rh_clts_pjs)")

    def _gz_fontes_rh(self, company):
        alertas = []
        hoje = fields.Date.context_today(self)
        Employee = self.env["hr.employee"].sudo()

        # ---- Contrato PJ vencido ou vencendo --------------------------
        # PJ trabalhando com contrato vencido é risco de vínculo — o
        # tipo de pendência que ninguém lembra até virar processo.
        vencidos = Employee.search([
            ("company_id", "=", company.id),
            ("gz_pj_contrato_fim", "!=", False),
            ("gz_pj_contrato_fim", "<", hoje),
        ])
        if vencidos:
            alertas.append({
                "codigo": "rh_contrato_pj_vencido",
                "titulo": _("%s contrato(s) PJ vencido(s)")
                % len(vencidos),
                "mensagem": _(
                    "Estes prestadores estão sem contrato vigente — "
                    "trabalhar assim é risco de reconhecimento de "
                    "vínculo:\n\n%s") % "\n".join(
                        "• %s (venceu em %s)" % (
                            e.name,
                            e.gz_pj_contrato_fim.strftime("%d/%m/%Y"))
                        for e in vencidos[:15]),
                # A assinatura muda quando entra ou sai alguém da
                # lista: o alerta se repete quando piora.
                "assinatura": "rh_pj_vencido|%s" % ",".join(
                    str(i) for i in sorted(vencidos.ids)),
            })

        vencendo = Employee.search([
            ("company_id", "=", company.id),
            ("gz_pj_contrato_fim", ">=", hoje),
            ("gz_pj_contrato_fim", "<=", hoje + relativedelta(
                days=self.env["gz.rh.config"].gz_get(
                    "gz_rh.pj_contrato_alerta_dias"))),
        ])
        if vencendo:
            alertas.append({
                "codigo": "rh_contrato_pj_vencendo",
                "titulo": _("%s contrato(s) PJ vencem em 30 dias")
                % len(vencendo),
                "mensagem": _(
                    "Renovação a providenciar:\n\n%s") % "\n".join(
                        "• %s (vence em %s)" % (
                            e.name,
                            e.gz_pj_contrato_fim.strftime("%d/%m/%Y"))
                        for e in vencendo[:15]),
                "assinatura": "rh_pj_vencendo|%s" % ",".join(
                    str(i) for i in sorted(vencendo.ids)),
            })

        # ---- Banco de horas: acordo ausente ou crédito vencendo -------
        if "gz.ponto.fechamento" in self.env:
            avisos = self._gz_avisos_banco(company)
            if avisos:
                alertas.append({
                    "codigo": "rh_banco_horas_legal",
                    "titulo": _("%s pendência(s) legal(is) no banco "
                                "de horas") % len(avisos),
                    "mensagem": _(
                        "Art. 59 da CLT — sem acordo escrito, hora "
                        "extra se paga no mês; crédito que vence o "
                        "prazo do acordo se paga com adicional:"
                        "\n\n%s") % "\n".join(
                            "• %s" % a for a in avisos[:15]),
                    "assinatura": "rh_banco|%s" % len(avisos),
                })

        return alertas

    def _gz_avisos_banco(self, company):
        """Reaproveita a regra legal que já vive no banco de horas.

        A regra do art. 59 mora em hr.employee.gz_alertas_banco e é a
        mesma que o painel usa — duplicá-la aqui seria criar duas
        verdades sobre a lei.
        """
        Fech = self.env["gz.ponto.fechamento"].sudo()
        hoje = fields.Date.context_today(self)
        # Últimos três meses fechados bastam: saldo mais antigo que
        # isso já teria disparado antes.
        fechados = Fech.search([
            ("company_id", "=", company.id),
            ("state", "=", "fechado"),
            ("competencia", ">=",
             hoje.replace(day=1) - relativedelta(
                 months=self.env["gz.rh.config"].gz_get(
                     "gz_rh.banco_alerta_meses"))),
        ], limit=200)
        avisos = []
        vistos = set()
        for f in fechados:
            if f.employee_id.id in vistos:
                continue
            vistos.add(f.employee_id.id)
            saldo = f.saldo_acumulado or 0.0
            if saldo > 0:
                avisos += f.employee_id.gz_alertas_banco(
                    saldo, f.competencia.replace(day=1))
        return avisos

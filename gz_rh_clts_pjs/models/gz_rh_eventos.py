# -*- coding: utf-8 -*-
"""Eventos do RH para o motor de automação (gz_automation).

PADRÃO DA CASA (07/09/2026): gz_automation é o motor de comunicação.
Ele decide QUANDO avisar, POR QUAL CANAL, em que JANELA, com quantos
DEGRAUS e o que fazer no escalonamento. Os módulos de domínio
contribuem apenas o que é próprio deles: QUAL evento existe, ONDE
achá-lo e O QUE dizer.

Este arquivo substituiu uma régua inteira que o RH tinha para si:
cron próprio, campos de degrau, dias configuráveis, template no
wizard. Tudo isso já existia no gz_automation — construir de novo foi
recriar o que a suíte tinha, exatamente a desorganização que se quer
evitar. O que sobrou aqui são vinte linhas por evento: o RH sabe o
que é um repasse sem nota; o motor sabe como cobrar.

A ENTREGA continua no whatsapp_mkt (send_text_safe), consumido pelo
motor — o RH não fala com o provedor.
"""
from odoo import _, api, fields, models


class GzEventoFonteRh(models.AbstractModel):
    # AbstractModel, não Model (07/09/2026): `gz.evento.fonte` é
    # abstrato — um catálogo, não uma tabela. Herdá-lo com
    # `models.Model` o transformaria em modelo concreto e o Odoo
    # RECUSA o carregamento inteiro:
    #
    #   TypeError: ... transforms the abstract model 'gz.evento.fonte'
    #   into a non-abstract model.
    #
    # O erro derruba a base na inicialização, não só este módulo. O
    # `gz_clinica_automation` já fazia certo e serviu de referência —
    # eu não conferi antes de escrever.
    _inherit = "gz.evento.fonte"

    @api.model
    def _gz_eventos(self):
        eventos = super()._gz_eventos()
        return self._gz_contribuir(
            eventos, self._gz_eventos_rh,
            descricao="eventos do RH (gz_rh_clts_pjs)")

    @api.model
    def _gz_eventos_rh(self):
        eventos = {}
        if "gz.repasse" not in self.env:
            return eventos

        # ---- Nota fiscal do repasse não chegou ----
        # A régua decide o offset (ex.: +5 dias depois de conferido) e
        # os degraus. Aqui só se define o que é "repasse esperando
        # nota" e onde encontrá-lo.
        eventos["rh.repasse_sem_nota"] = {
            "rotulo": _("RH: repasse sem nota fiscal (cobrança do PJ)"),
            "modelo": "gz.repasse",
            "dominio": lambda env: [
                ("state", "in", ("apurado", "conferido")),
                ("gz_nota_status", "=", "pendente"),
                ("competencia", ">=", fields.Date.subtract(
                    fields.Date.context_today(env["gz.repasse"]),
                    days=90)),
            ],
            # O relógio da cobrança começa no fechamento do repasse.
            "quando": lambda rec: fields.Datetime.to_datetime(
                rec.write_date),
            # `.mobile` foi REMOVIDO do res.partner na v19
            # (11/09/2026): o celular vive em `phone`. A alternativa
            # antiga era `phone or mobile`; sobrou o `phone`, e o
            # contato de trabalho entra como segunda opção.
            "telefone": lambda rec: (
                rec.employee_id.gz_pj_partner_id.phone
                or rec.employee_id.work_contact_id.phone or ""),
            "parceiro": lambda rec: rec.employee_id.gz_pj_partner_id,
            # Variáveis para o corpo da régua: {nome}, {valor}...
            "contexto": lambda rec: {
                "nome": (rec.employee_id.name or "").split("/")[0].strip(),
                "competencia": rec.competencia.strftime("%m/%Y"),
                "valor": "%.2f" % rec.valor_total,
                "tomador": rec.company_id.name,
                "cnpj": rec.company_id.vat or "",
            },
        }

        # ---- Espelho de ponto fechado e não assinado ----
        if "gz.ponto.fechamento" in self.env:
            eventos["rh.espelho_sem_assinatura"] = {
                "rotulo": _("RH: espelho de ponto aguardando assinatura"),
                "modelo": "gz.ponto.fechamento",
                "dominio": lambda env: [
                    ("state", "=", "fechado"),
                    ("gz_sign_request_id", "!=", False),
                ],
                "quando": lambda rec: fields.Datetime.to_datetime(
                    rec.write_date),
                "telefone": lambda rec: (
                    rec.employee_id.work_contact_id.phone or ""),
                "parceiro": lambda rec: rec.employee_id.work_contact_id,
                "contexto": lambda rec: {
                    "nome": (rec.employee_id.name or "").split("/")[0].strip(),
                    "competencia": rec.competencia.strftime("%m/%Y"),
                },
                # Só cobra quem de fato não assinou. O domínio não
                # alcança isto (status é não-armazenado, lido do
                # gz_sign na hora), então filtra-se no candidato.
                "filtro": lambda rec: (
                    rec.gz_assinatura_status == "pendente"),
            }

        return eventos

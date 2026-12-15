# -*- coding: utf-8 -*-
"""Vigilância ativa das integrações (28/09/2026).

A equipe descobria que o WhatsApp tinha caído, que as notas não saíam ou
que o Asaas estava fora quando o CLIENTE reclamava. Aqui, cada integração
vira uma fonte do sistema de alertas que já existe (gz_automation): mesma
severidade, mesma deduplicação, mesmo escalonamento — e a notificação
chega no sino do Odoo.

Cada integração só é conferida se estiver instalada: o módulo funciona em
qualquer combinação. E uma conferência que falhe nunca derruba as demais.
"""
import logging
from datetime import timedelta

from odoo import _, fields, models

_logger = logging.getLogger(__name__)

WHATSAPP_JANELA_HORAS = 2
WHATSAPP_FALHAS_MIN = 5
WHATSAPP_PROPORCAO = 0.30
NOTA_TRAVADA_HORAS = 2


class GzAlertaVigilancia(models.Model):
    _inherit = "gz.alerta"

    def _gz_fontes(self, company):
        itens = super()._gz_fontes(company)
        for conferir in (self._gz_vig_whatsapp, self._gz_vig_notas, self._gz_vig_asaas):
            try:
                itens += conferir(company) or []
            except Exception:  # noqa: BLE001 — uma conferência não derruba as outras
                # getattr: o próprio registro do erro não pode falhar (o
                # objeto pode não ter __name__ — o teste pegou).
                _logger.exception("GZ vigilância: %s falhou em %s",
                                  getattr(conferir, "__name__", repr(conferir)), company.name)
        return itens

    def _gz_vig_empresa_principal(self, company):
        """O que é do sistema INTEIRO (um número de WhatsApp) é conferido uma
        vez só, na empresa principal — senão o mesmo aviso chegaria 5 vezes."""
        principal = self.env.ref("base.main_company", raise_if_not_found=False)
        return company == (principal or self.env["res.company"].sudo().search([], limit=1))

    # ── WhatsApp ──────────────────────────────────────────────────────
    def _gz_vig_whatsapp(self, company):
        if "wl.campaign.recipient" not in self.env or not self._gz_vig_empresa_principal(company):
            return []
        itens = []
        from odoo.addons.whatsapp_mkt.models.wl_provider import get_provider
        provedor = get_provider(self.env)
        if provedor:
            try:
                conectado, detalhe = provedor.check_connection()
            except Exception as erro:  # noqa: BLE001
                conectado, detalhe = False, str(erro)[:200]
            if not conectado:
                itens.append({
                    "codigo": "whatsapp_desconectado",
                    "titulo": _("WhatsApp desconectado"),
                    "mensagem": _("O WhatsApp da clínica não está conectado: %s\n\nLembretes, "
                                  "códigos do autoatendimento e campanhas NÃO estão saindo. "
                                  "Reconecte em Whats MKT → Configuração (ler o QR code).")
                    % (detalhe or _("sem resposta do provedor")),
                    "assinatura": "whatsapp_desconectado",
                })
        desde = fields.Datetime.now() - timedelta(hours=WHATSAPP_JANELA_HORAS)
        falhas = enviados = 0
        for modelo, falhou, ok in (("wl.campaign.recipient", ["failed"], ["sent", "delivered", "read"]),
                                   ("gz.whatsapp.message", ["failed"], ["sent"])):
            if modelo not in self.env:
                continue
            Modelo = self.env[modelo].sudo()
            falhas += Modelo.search_count([("state", "in", falhou), ("write_date", ">=", desde)])
            enviados += Modelo.search_count([("state", "in", ok), ("write_date", ">=", desde)])
        total = falhas + enviados
        if falhas >= WHATSAPP_FALHAS_MIN and total and falhas / total >= WHATSAPP_PROPORCAO:
            itens.append({
                "codigo": "whatsapp_falhas",
                "titulo": _("WhatsApp falhando: %(f)s de %(t)s envios") % {"f": falhas, "t": total},
                "mensagem": _("Nas últimas %(h)s horas, %(f)s de %(t)s mensagens de WhatsApp "
                              "falharam (%(p)s%%). Confira a conexão e o teto de envios no "
                              "Whats MKT.") % {"h": WHATSAPP_JANELA_HORAS, "f": falhas, "t": total,
                                               "p": int(falhas * 100 / total)},
                # Repete quando piora de faixa, não a cada hora.
                "assinatura": "whatsapp_falhas|%s" % (falhas // 10),
            })
        return itens

    # ── Notas fiscais (Focus) ─────────────────────────────────────────
    def _gz_vig_notas(self, company):
        Fatura = self.env["account.move"].sudo()
        if "l10n_br_fiscal_state" not in Fatura._fields:
            return []
        itens = []
        erro = Fatura.search([("company_id", "=", company.id),
                              ("l10n_br_fiscal_state", "=", "error")])
        if erro:
            itens.append({
                "codigo": "nfse_erro",
                "titulo": _("%s nota(s) fiscal(is) com erro na emissão") % len(erro),
                "mensagem": _("Notas com erro em %(e)s: %(n)s.\n\nO cliente pode estar sem a "
                              "nota. Confira o motivo na fatura e reenvie.") % {
                    "e": company.name, "n": ", ".join(n.name or n.display_name or str(n.id) for n in erro[:10])},
                "assinatura": "nfse_erro|%s" % ",".join(str(i) for i in sorted(erro.ids)),
                "res_model": "account.move" if len(erro) == 1 else None,
                "res_id": erro.id if len(erro) == 1 else None,
            })
        limite = fields.Datetime.now() - timedelta(hours=NOTA_TRAVADA_HORAS)
        travadas = Fatura.search([("company_id", "=", company.id),
                                  ("l10n_br_fiscal_state", "=", "pending"),
                                  ("write_date", "<", limite)])
        if travadas:
            itens.append({
                "codigo": "nfse_travada",
                "titulo": _("%s nota(s) sem resposta da prefeitura") % len(travadas),
                "mensagem": _("Notas pendentes há mais de %(h)s horas em %(e)s: %(n)s.\n\n"
                              "A prefeitura ou a Focus podem estar fora; confira a situação "
                              "da nota.") % {"h": NOTA_TRAVADA_HORAS, "e": company.name,
                                             "n": ", ".join(travadas[:10].mapped("name"))},
                "assinatura": "nfse_travada|%s" % ",".join(str(i) for i in sorted(travadas.ids)),
            })
        return itens

    # ── Asaas ─────────────────────────────────────────────────────────
    def _gz_vig_asaas(self, company):
        Provedor = self.env["payment.provider"].sudo()
        if "asaas_api_key" not in Provedor._fields:
            return []
        itens = []
        for provedor in Provedor.search([("code", "=", "asaas"), ("company_id", "=", company.id),
                                         ("state", "in", ("enabled", "test"))]):
            try:
                provedor._get_asaas_client().get_balance()
            except Exception as erro:  # noqa: BLE001
                itens.append({
                    "codigo": "asaas_sem_conexao",
                    "titulo": _("Asaas sem conexão (%s)") % company.name,
                    "mensagem": _("A consulta ao Asaas falhou: %s\n\nCobranças e baixas de "
                                  "pagamento podem não estar funcionando. Confira a chave da "
                                  "API em Faturamento → Configuração → Provedores de "
                                  "pagamento.") % str(erro)[:300],
                    "assinatura": "asaas_sem_conexao|%s" % provedor.id,
                })
        return itens

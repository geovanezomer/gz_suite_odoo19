# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
#
# Canal WhatsApp. Era um módulo-ponte separado com auto_install=True;
# virou arquivo deste módulo na consolidação para gz_automation.
#
# Continua em arquivo próprio de propósito: a fusão é de MÓDULO, não de
# arquivo. Separar o motor da automação do canal de entrega é a divisão
# que faz sentido ler — e é a mesma que permitiria, um dia, acrescentar
# um canal novo sem tocar no motor.
#
# O whatsapp_mkt agora é dependência declarada do módulo, então os
# imports são diretos. Não há try/except de import aqui, e não deve
# haver: sem o módulo, este arquivo não carregaria.
"""Envio da régua de cobrança por WhatsApp.

Implementa o ponto de extensão ``_gz_canal_extra`` declarado no
``gz_cobranca_br``. Imports diretos: a dependência do
``whatsapp_mkt`` é declarada no manifest, então não há
``try/except`` aqui — e não deve haver.
"""
import logging

from odoo import _, fields, models
from markupsafe import Markup

_logger = logging.getLogger(__name__)

MENSAGEM_PADRAO = (
    "Olá, {nome}!\n\n"
    "Identificamos {qtd_faturas} título(s) em aberto com {empresa}, "
    "somando {valor_total}.\n"
    "O mais antigo venceu em {vencimento_mais_antigo} "
    "({dias_atraso} dias).\n\n"
    "Se o pagamento já foi feito, desconsidere e nos avise. "
    "Para negociar ou receber a segunda via, é só responder por aqui."
)


class ResPartner(models.Model):
    _inherit = "res.partner"

    def _gz_canal_extra(self, followup_line, faturas):
        """Envia a cobrança do nível por WhatsApp.

        Ordem das checagens, e a razão de cada uma:

        1. **O nível pede WhatsApp?** Configuração do operador.
        2. **Normalizar** com ``wl.lead.normalize_phone`` — o opt-out é
           indexado pelo número normalizado, então normalização própria
           fura o opt-out.
        3. **Opt-out** — vale para o número, independente de quem envia.
           Cliente que pediu para não receber mensagens continua sendo
           cobrado por e-mail, que a régua já enviou.
        4. **Teto por hora** — orçamento compartilhado com campanhas e
           lembretes. Cheio, registra e desiste: cobrança não é urgente
           ao ponto de justificar queimar a reputação do número.

        Falha aqui **não** derruba a cobrança: o e-mail já saiu e o nível
        já avançou. Registramos no chatter e seguimos — perder o registro
        de uma cobrança inteira porque o WhatsApp caiu seria pior.
        """
        self.ensure_one()
        if not followup_line.gz_send_whatsapp:
            return False

        # Só `phone`: o Odoo 19 removeu `mobile` de res.partner. Aqui o
        # efeito seria pior que erro visível — a cobrança por WhatsApp
        # levantaria AttributeError dentro do _gz_canal_extra, que captura
        # exceção e apenas registra no chatter. A régua seguiria enviando
        # e-mail e ninguém notaria que o WhatsApp nunca saía.
        telefone = self.phone
        if not telefone:
            self.message_post(body=_(
                "Cobrança '%s': sem telefone cadastrado, WhatsApp não "
                "enviado.") % followup_line.name)
            return False

        normalizado = self.env["wl.lead"].normalize_phone(telefone)
        if not normalizado:
            self.message_post(body=_(
                "Cobrança '%(nivel)s': telefone %(fone)s não forma um "
                "número válido."
            ) % {"nivel": followup_line.name, "fone": telefone})
            return False

        mensagem = self._gz_mensagem_cobranca(followup_line, faturas)

        # PADRÃO DA CASA (07/09/2026): este bloco fazia o contrato
        # inteiro à mão — opt-out, reserva no teto, modo teste e
        # devolução em falha, quarenta linhas repetindo o que o
        # `send_text_safe` do Whats MKT já faz. Repetir o contrato é
        # como quatro módulos passaram a comparar o consentimento com
        # a string errada. Agora o helper decide, e aqui fica só o que
        # é da cobrança: dizer no chatter do cliente POR QUE a
        # mensagem não saiu, que é o que o operador precisa ler.
        from odoo.addons.whatsapp_mkt.models.wl_provider import (
            send_text_safe)
        res = send_text_safe(
            self.env, normalizado, mensagem, source="gz_cobranca")
        estado = res.get("status")

        if estado == "opted_out":
            self.message_post(body=_(
                "Cobrança '%s': número com opt-out registrado. "
                "WhatsApp bloqueado; a cobrança por e-mail foi "
                "enviada normalmente.") % followup_line.name)
            return False
        if estado == "rate_limited":
            self.message_post(body=_(
                "Cobrança '%s': teto de mensagens por hora atingido. "
                "WhatsApp não enviado neste ciclo."
            ) % followup_line.name)
            return False
        if estado == "restrito":
            # FW1: cobrança é envio automático — no modo restrito do WhatsApp não sai.
            self.message_post(body=_(
                "Cobrança '%s': WhatsApp em modo restrito — não enviado; a "
                "cobrança por e-mail foi enviada normalmente.") % followup_line.name)
            return False
        if estado == "skipped_test":
            self.message_post(body=_(
                "Cobrança '%s': modo teste sem wl.test_phone — "
                "WhatsApp não enviado.") % followup_line.name)
            return False
        if estado != "sent":
            erro = res.get("error", "?")
            _logger.warning(
                "gz_cobranca_whatsapp: falha ao enviar para %s "
                "(nível %s): %s", normalizado, followup_line.name,
                erro[:200])
            self.message_post(body=_(
                "Cobrança '%(nivel)s': falha no envio por WhatsApp — "
                "%(erro)s"
            ) % {"nivel": followup_line.name, "erro": erro[:200]})
            return False

        # A mensagem enviada é texto do usuário: as quebras viram <br/>
        # via Markup.join, que escapa cada linha antes de emendar.
        self.message_post(body=Markup(_(
            "📱 Cobrança '%(nivel)s' enviada por WhatsApp para "
            "%(fone)s:<br/>%(msg)s"
        )) % {
            "nivel": followup_line.name,
            "fone": normalizado,
            "msg": Markup("<br/>").join(mensagem.split("\n")),
        })
        return True

    def _gz_mensagem_cobranca(self, followup_line, faturas):
        """Monta o texto da cobrança por WhatsApp.

        Renomeado de _gz_montar_mensagem: o gz_addons tinha um homônimo
        no mesmo modelo, com outra assinatura, e os dois se
        sobrescreviam silenciosamente. Ver a nota em
        res_partner_duplicados.py.
        """
        """Monta o texto do nível com os números do cliente.

        Deliberadamente **não** lista as faturas nem o que foi comprado:
        WhatsApp sobrevive em backup de conversa e em aparelho
        compartilhado. Quantidade, total e atraso bastam para o devedor
        reconhecer a dívida; o detalhe vai no e-mail do mesmo nível.
        """
        self.ensure_one()
        hoje = fields.Date.context_today(self)
        vencimentos = [
            f.invoice_date_due or f.date for f in faturas
            if (f.invoice_date_due or f.date)
        ]
        mais_antigo = min(vencimentos) if vencimentos else hoje
        total = sum(abs(f.amount_residual) for f in faturas)
        moeda = self.env.company.currency_id

        contexto = {
            "nome": self.name or "",
            "empresa": self.env.company.name,
            "qtd_faturas": len(faturas),
            "valor_total": "%s %s" % (
                moeda.symbol or "",
                "{:,.2f}".format(total).replace(
                    ",", "X").replace(".", ",").replace("X", ".")),
            "dias_atraso": (hoje - mais_antigo).days,
            "vencimento_mais_antigo": mais_antigo.strftime("%d/%m/%Y"),
        }
        modelo = followup_line.gz_whatsapp_template or MENSAGEM_PADRAO
        try:
            return modelo.format(**contexto)
        except (KeyError, IndexError) as exc:
            # Marcador inexistente no modelo do operador: cai no padrão em
            # vez de não cobrar. O aviso vai para o log, não para o cliente.
            _logger.warning(
                "gz_cobranca_whatsapp: marcador inválido no nível '%s': %s. "
                "Usando a mensagem padrão.", followup_line.name, exc)
            return MENSAGEM_PADRAO.format(**contexto)

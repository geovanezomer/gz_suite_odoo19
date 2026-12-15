# -*- coding: utf-8 -*-
"""Correções na régua de cobrança do ``base_accounting_kit``.

Quatro defeitos, dos quais o quarto é estrutural.

**1. O cron ignorava multiempresa.** ``_cron_send_followups`` buscava
faturas vencidas da base inteira e chamava ``_send_followup``, que resolve
os níveis por ``self.env.company`` — a empresa do usuário do cron. Numa
base com matriz e filiais, o cliente da filial era avaliado contra a régua
da matriz. Quando a filial não tinha régua, ficava em silêncio: nenhum
erro, nenhuma cobrança, ninguém sabendo por quê.

**2. ``invoice_list`` incluía rascunhos e outras empresas.** O domínio
filtrava ``not_paid`` e ``out_invoice``, sem ``state`` nem companhia. Os
totais de "devido" e "vencido" na ficha do cliente contavam faturas que
nem existem contabilmente. Número errado na tela é pior que número
ausente, porque alguém age sobre ele.

**3. Não havia como suspender a cobrança de uma fatura.** Ver
``account_move.py``.

**4. O nível era do parceiro, não da fatura.**

O quarto, em detalhe
--------------------
O kit guarda ``followup_level_id`` no parceiro e calcula o degrau a partir
de ``_max_overdue_days`` — o **maior** atraso entre todas as dívidas.

Cliente com uma fatura de 70 dias e outra de 3: ``_max_overdue_days``
devolve 70, o nível salta para o último degrau, e a fatura nova de 3 dias
é cobrada com o texto de inadimplência grave.

Pior: quando a dívida velha é paga, o nível gravado no parceiro
**continua no último degrau**, e a próxima fatura que atrasar um dia já
entra cobrada como caso perdido.

Aqui o nível passa a ser derivado do atraso de **cada fatura**. O parceiro
continua tendo ``followup_level_id`` — o kit e as views dele dependem
disso —, mas ele vira reflexo do maior nível em curso, não a fonte da
decisão, e volta a vazio quando o cliente quita tudo.

Uma cobrança por ciclo, não uma por fatura
------------------------------------------
Calcular por fatura não significa mandar uma mensagem por fatura. As
faturas são agrupadas pelo nível devido e enviamos **o menor nível
pendente** em cada ciclo. Duas consequências desejadas: a escalada segue
gradual, um degrau por rodada como no kit, e o cliente recebe uma
mensagem, não seis.
"""
import logging
from collections import defaultdict

from odoo import _, api, fields, models


# Teto por rodada. `search` sem `limit` em cron carrega a tabela inteira,
# e aqui isso é agravado pelo `filtered` em Python logo depois. O que
# sobra entra na rodada seguinte — o domínio continua casando.
GZ_TETO_CRON = 500

_logger = logging.getLogger(__name__)


class ResPartner(models.Model):
    _inherit = "res.partner"

    # Redefinido para corrigir o domínio do kit: sem ``state`` e sem
    # empresa, os totais da ficha contavam rascunho e fatura de outra
    # companhia. ``partial`` entra porque dívida parcialmente paga
    # continua sendo dívida.
    invoice_list = fields.One2many(
        "account.move",
        "partner_id",
        string="Invoice Details",
        readonly=True,
        domain=lambda self: [
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("company_id", "=", self.env.company.id),
        ],
    )

    # ------------------------------------------------------------------
    # Seleção das faturas cobráveis
    # ------------------------------------------------------------------
    def _gz_faturas_cobraveis(self):
        """Faturas de cliente que a régua deve considerar.

        Postadas, em aberto, da empresa corrente e sem suspensão vigente.
        """
        self.ensure_one()
        return self.env["account.move"].search([
            ("partner_id", "=", self.id),
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("company_id", "=", self.env.company.id),
        ]).filtered(lambda m: not m.gz_cobranca_suspensa_hoje())

    def _max_overdue_days(self):
        """Maior atraso entre as faturas **cobráveis**.

        Sobrescreve a do kit, que olhava ``invoice_list`` sem respeitar
        suspensão: uma fatura em disputa empurrava o cliente para o último
        degrau da régua.
        """
        self.ensure_one()
        hoje = fields.Date.context_today(self)
        atrasos = [
            (hoje - (m.invoice_date_due or m.date)).days
            for m in self._gz_faturas_cobraveis()
            if (m.invoice_date_due or m.date)
            and (m.invoice_date_due or m.date) < hoje
        ]
        return max(atrasos) if atrasos else 0

    # ------------------------------------------------------------------
    # Nível por fatura (defeito 4)
    # ------------------------------------------------------------------
    def _gz_niveis_devidos(self):
        """Agrupa as faturas cobráveis pelo próximo nível devido de cada uma.

        :returns: ``{followup.line: account.move recordset}``, sem entradas
            para faturas que já estão em dia com a régua.
        """
        self.ensure_one()
        grupos = defaultdict(lambda: self.env["account.move"])
        for fatura in self._gz_faturas_cobraveis():
            nivel = fatura._gz_proximo_nivel()
            if nivel:
                grupos[nivel] |= fatura
        return dict(grupos)

    def _get_next_followup_line(self):
        """O menor nível pendente entre as faturas deste cliente.

        Sobrescreve a do kit, que derivava o degrau do maior atraso do
        conjunto. Enviar o menor pendente preserva a escalada gradual e
        impede que uma dívida nova seja cobrada com o texto da velha.
        """
        self.ensure_one()
        grupos = self._gz_niveis_devidos()
        if not grupos:
            return self.env["followup.line"]
        return min(grupos, key=lambda linha: linha.delay)

    # ------------------------------------------------------------------
    # Envio
    # ------------------------------------------------------------------
    def _send_followup(self, followup_line=None):
        """Envia o nível devido e registra o resultado nas faturas cobradas.

        Delega o e-mail ao kit e acrescenta três coisas: o recorte de
        faturas daquele nível, o registro por fatura, e um ponto de
        extensão para canais adicionais — implementado pelo
        ``gz_cobranca_whatsapp``, ausente aqui de propósito.
        """
        for partner in self:
            grupos = partner._gz_niveis_devidos()
            if not grupos:
                continue

            linha = followup_line or min(grupos, key=lambda l: l.delay)
            faturas = grupos.get(linha)
            if not faturas:
                # Nível informado à mão que não corresponde a nenhuma
                # fatura pendente. Cobrar assim mesmo seria cobrar dívida
                # que não existe naquele degrau.
                continue

            super(ResPartner, partner)._send_followup(followup_line=linha)
            partner._gz_canal_extra(linha, faturas)

            faturas.write({
                "gz_followup_level_id": linha.id,
                "gz_followup_data": fields.Date.context_today(partner),
            })
            partner._gz_sincronizar_nivel_do_parceiro()
        return True

    def _gz_sincronizar_nivel_do_parceiro(self):
        """Mantém ``followup_level_id`` como reflexo, não como fonte.

        O kit e as views dele leem esse campo, então ele precisa continuar
        coerente. Aqui ele passa a espelhar o **maior** nível em curso
        entre as faturas ainda abertas — e volta a vazio quando o cliente
        quita tudo, que é o comportamento que faltava: no kit, o nível
        ficava congelado no último degrau para sempre.
        """
        self.ensure_one()
        niveis = self._gz_faturas_cobraveis().mapped("gz_followup_level_id")
        maior = max(niveis, key=lambda l: l.delay) if niveis else False
        self.sudo().write({"followup_level_id": maior.id if maior else False})

    def _gz_canal_extra(self, followup_line, faturas):
        """Ponto de extensão para canais além do e-mail.

        Vazio por desenho: este módulo não conhece provedor nenhum. O
        ``gz_cobranca_whatsapp`` sobrescreve com o envio real, passando
        pelo opt-out e pelo teto por hora do Whats MKT.
        """
        return False

    # ------------------------------------------------------------------
    # Cron
    # ------------------------------------------------------------------
    @api.model
    def _cron_send_followups(self):
        """Sobrescreve o cron do kit para respeitar multiempresa.

        Percorre as empresas com régua configurada e avalia os clientes de
        cada uma no contexto dela. Uma empresa que falhe não impede as
        demais — mesmo tratamento do cron de NF-e recebidas.
        """
        # SEM `limit` aqui, e é decisão: o conjunto é de EMPRESAS com
        # régua configurada — cinco nesta base, e nenhuma operação de
        # PME chega a centenas. O teto que importa está em
        # `_gz_cobrar_empresa`, onde o volume é de faturas.
        empresas = self.env["account.followup"].sudo().search([]).mapped(
            "company_id")
        if not empresas:
            _logger.info(
                "GZ cobrança: nenhuma empresa tem régua configurada. "
                "Configure os níveis em Contabilidade > Configuração.")
            return True

        total = 0
        for empresa in empresas:
            # savepoint por empresa. O try sozinho não basta: erro de
            # banco deixa o cursor abortado e derruba em cascata todas as
            # empresas seguintes, com o log apontando a errada.
            try:
                with self.env.cr.savepoint():
                    enviados = self.with_company(empresa)._gz_cobrar_empresa()
                total += enviados
                _logger.info("GZ cobrança: %s -> %s cobrança(s).",
                             empresa.name, enviados)
            except Exception as exc:  # noqa: BLE001
                _logger.warning("GZ cobrança: falha em %s: %s",
                                empresa.name, exc)
        _logger.info("GZ cobrança: %s cobrança(s) no total.", total)
        return True

    @api.model
    def _gz_cobrar_empresa(self):
        """Envia as cobranças devidas na empresa do contexto."""
        hoje = fields.Date.context_today(self)
        # TETO por rodada, e ordenado pelo MAIS VENCIDO.
        #
        # Sem `limit`, uma base com anos de inadimplência carrega todas as
        # faturas vencidas em memória de madrugada. E o `filtered` logo
        # abaixo roda em Python sobre esse conjunto inteiro, chamando
        # `gz_cobranca_suspensa_hoje()` uma vez por fatura.
        #
        # A ordem importa quando há teto: cobrar primeiro o que vence há
        # mais tempo é a regra do negócio — quanto mais tempo passa,
        # menor a chance de receber. Sem ordem explícita, o corte pegaria
        # faturas por id, que é a ordem de cadastro.
        vencidas = self.env["account.move"].search([
            ("move_type", "=", "out_invoice"),
            ("state", "=", "posted"),
            ("payment_state", "in", ("not_paid", "partial")),
            ("invoice_date_due", "<", hoje),
            ("company_id", "=", self.env.company.id),
        ], order="invoice_date_due asc, id asc",
           limit=GZ_TETO_CRON).filtered(
               lambda m: not m.gz_cobranca_suspensa_hoje())

        enviados = 0
        for partner in vencidas.mapped("partner_id"):
            alvo = partner.with_company(self.env.company)
            if alvo._get_next_followup_line():
                alvo._send_followup()
                enviados += 1
        return enviados

    def action_send_followup(self):
        """Botão manual — mesma regra do cron, com aviso quando não há o quê.

        O kit exibia "Follow-up sent" mesmo quando nada tinha sido enviado.
        """
        alvos = self.filtered(lambda p: p._get_next_followup_line())
        alvos._send_followup()
        if not alvos:
            return {
                "type": "ir.actions.client",
                "tag": "display_notification",
                "params": {
                    "message": _(
                        "Nenhum cliente selecionado tem nível de cobrança "
                        "vencido. Faturas suspensas e dívidas ainda dentro "
                        "do primeiro degrau não são cobradas."),
                    "type": "warning",
                    "sticky": False,
                },
            }
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "message": _("Cobrança enviada para %s cliente(s).")
                % len(alvos),
                "type": "success",
                "sticky": False,
            },
        }

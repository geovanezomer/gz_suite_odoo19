# -*- coding: utf-8 -*-
"""Conta padrão da NFS-e e aprendizado a partir da correção manual.

O PROBLEMA (08/09/2026)
=======================
"Lançar Fatura" a partir do XML passou a falhar com:

    A operação não pode ser concluída: Conta necessária ausente na
    linha contábil.

A cadeia de decisão da conta era: memória de classificação → mapa de
código de serviço → **nada**. Quando as duas primeiras não respondem
— e numa base nova nenhuma responde, porque a memória se alimenta do
histórico — a linha nascia sem conta e o Odoo recusava.

O comentário no código dizia "sem ela, o Odoo usa a padrão de despesa
do diário". Isso vale quando o diário TEM uma conta padrão
configurada; sem ela, não há de onde tirar. A frase descrevia uma
intenção, não o comportamento.

A SAÍDA, EM DUAS PARTES
=======================
**1. Uma conta padrão, por empresa.** Último elo da cadeia: se
ninguém souber classificar, usa a conta escolhida pelo operador
(tipicamente "Custo de serviços prestados"). A importação passa a
funcionar sempre, e a nota entra para conferência em vez de travar.

Isso inverte o custo do erro na direção certa: hoje, não classificar
IMPEDE o lançamento; com a padrão, classificar errado gera uma linha
que a conferência corrige — e a correção vira aprendizado.

**2. A correção manual ensina.** A memória (`gz.conta.memoria`) já
existia e era alimentada só pelo extrato bancário. Quem corrigia a
conta na fatura da NFS-e fazia isso de novo no mês seguinte, para o
mesmo prestador. Agora a troca de conta numa fatura vinda de NFS-e é
registrada, e a próxima nota daquele prestador já nasce classificada.

Por empresa, como tudo aqui: o que vale para uma vale para as cinco,
mas a conta de cada uma é a dela.
"""
import logging

from odoo import _, api, fields, models

_logger = logging.getLogger(__name__)


class ResCompanyContaNfse(models.Model):
    _inherit = "res.company"

    gz_conta_padrao_nfse_id = fields.Many2one(
        "account.account",
        string="Conta padrão para notas de entrada",
        # `active`, NÃO `deprecated` (08/09/2026): o campo
        # `deprecated` não existe mais em account.account no Odoo 19 —
        # virou `active`. O domínio com o nome velho derruba o
        # CARREGAMENTO do módulo, não só a tela:
        #   ValueError: Invalid field account.account.deprecated
        # E eu já sabia: horas antes, uma busca minha pelo MCP foi
        # recusada exatamente por este campo. Saber e não aplicar é
        # pior que não saber.
        domain="[('active', '=', True), "
               "('account_type', 'in', ('expense', 'expense_direct_cost', "
               "'expense_depreciation', 'asset_current'))]",
        help="Usada ao lançar uma NFS-e quando nem a memória de "
             "classificação nem o mapa de código de serviço souberem "
             "responder. Sem ela, o lançamento falha com 'Conta "
             "necessária ausente na linha contábil'.\n\n"
             "Costuma ser 'Custo de serviços prestados'. A conta "
             "certa vem depois: a conferência corrige e o sistema "
             "aprende para a próxima nota daquele prestador.")


class ResConfigSettingsContaNfse(models.TransientModel):
    _inherit = "res.config.settings"

    gz_conta_padrao_nfse_id = fields.Many2one(
        related="company_id.gz_conta_padrao_nfse_id", readonly=False,
        string="Conta padrão para notas de entrada")


class GzNfeRecebidaContaPadrao(models.Model):
    _inherit = "gz.nfe.recebida"

    def _gz_conta_do_codigo_servico(self):
        """Estende: a conta padrão da empresa fecha a cadeia.

        Este método já era a rede de segurança da memória. Agora ele
        próprio tem rede: quando o mapa de código também não responde,
        cai na conta padrão configurada. É o último elo — depois dele
        só existe o erro que o operador viu.
        """
        conta = super()._gz_conta_do_codigo_servico()
        if conta:
            return conta
        padrao = self.company_id.sudo().gz_conta_padrao_nfse_id
        if padrao:
            return padrao
        # Sem padrão configurada, a mensagem tem de dizer o que fazer.
        # O erro do Odoo ("Conta necessária ausente") é verdadeiro e
        # inútil: não diz onde configurar.
        _logger.info(
            "GZ NFS-e %s: sem conta sugerida e sem conta padrão em %s "
            "— o lançamento vai falhar até alguém configurar.",
            self.id, self.company_id.display_name)
        return None


class AccountMoveAprendeConta(models.Model):
    _inherit = "account.move"

    def write(self, vals):
        """Corrigiu a conta numa fatura de NFS-e? O sistema aprende.

        A memória só era alimentada pelo extrato bancário. Quem
        corrigia a conta aqui repetia o trabalho no mês seguinte, para
        o mesmo prestador — que é exatamente o que uma memória de
        classificação existe para evitar.

        Só aprende de fatura de FORNECEDOR vinda de NFS-e: fatura
        manual pode ter conta escolhida por um motivo pontual, e
        aprender dela ensinaria a exceção como se fosse a regra.
        """
        antes = {}
        if "invoice_line_ids" in vals:
            antes = {
                m.id: {l.id: l.account_id.id
                       for l in m.invoice_line_ids}
                for m in self
                if m.move_type == "in_invoice"
            }
        res = super().write(vals)
        if antes:
            self._gz_aprender_conta(antes)
        return res

    def _gz_aprender_conta(self, antes):
        Memoria = self.env.get("gz.conta.memoria")
        if Memoria is None:
            return
        for move in self:
            if move.id not in antes or not move.partner_id:
                continue
            nota = move._gz_nota_origem() \
                if hasattr(move, "_gz_nota_origem") else None
            if not nota:
                continue
            for linha in move.invoice_line_ids:
                anterior = antes[move.id].get(linha.id)
                atual = linha.account_id.id
                if not atual or anterior == atual:
                    continue
                try:
                    Memoria.sudo().gz_registrar(
                        move.partner_id,
                        linha.account_id,
                        descricao=linha.name or nota.servico_descricao,
                        valor=abs(linha.price_subtotal or 0.0),
                        move_type="in_invoice",
                        company=move.company_id,
                        origem="correcao",
                        codigo_servico=getattr(
                            nota, "codigo_servico", False) or None,
                    )
                except Exception as exc:  # noqa: BLE001
                    # Aprender é bônus: falhar aqui não pode impedir
                    # a edição da fatura, que é o trabalho real.
                    _logger.info(
                        "GZ: memória de conta não registrou (%s).", exc)

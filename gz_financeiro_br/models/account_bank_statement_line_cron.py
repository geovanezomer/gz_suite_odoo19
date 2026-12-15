# -*- coding: utf-8 -*-
"""Teto no cron de conciliação automática do base_accounting_kit.

O DEFEITO
=========
O `_cron_auto_reconcile` original varre TODAS as linhas não conciliadas
de TODAS as empresas, sem teto e sem ordem:

    lines = self.search([('is_reconciled', '=', False),
                         ('move_id.state', '=', 'posted')])
    lines._auto_reconcile()

Hoje isso não incomoda porque a base é pequena. Com dois anos de
movimento e conciliação atrasada, são dezenas de milhares de linhas
carregadas de uma vez, às três da manhã, cada uma disparando busca de
candidatos. O cron estoura o tempo, é morto pelo Odoo, e nenhuma linha
é conciliada — nem as que teriam casado.

E o modo de falhar é o pior: **silencioso**. Ninguém olha log de cron
que não terminou, e a conciliação simplesmente para de acontecer sem
que alguém receba aviso.

A CORREÇÃO
==========
Teto e ordem. Mil por execução, das mais antigas para as mais novas.

Mil por dia sempre é melhor que dez mil de uma vez e travar: o atraso
diminui a cada noite, e o cron sempre termina. E processar da mais
antiga primeiro faz a fila andar — sem `order`, o PostgreSQL devolve na
ordem que quiser, e as mesmas linhas difíceis poderiam ser tentadas
toda noite enquanto outras nunca chegam a ser vistas.

O limite é configurável por `ir.config_parameter`
(`gz_financeiro_br.auto_reconcile_limit`), porque o número certo
depende do hardware e do volume — e descobrir isso exige medir, não
supor.
"""
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)

LIMITE_PADRAO = 1000


class AccountBankStatementLine(models.Model):
    _inherit = "account.bank.statement.line"

    @api.model
    def _cron_auto_reconcile(self):
        """Concilia um lote por execução, das mais antigas primeiro."""
        limite = int(self.env["ir.config_parameter"].sudo().get_param(
            "gz_financeiro_br.auto_reconcile_limit", LIMITE_PADRAO))

        dominio = [("is_reconciled", "=", False),
                   ("move_id.state", "=", "posted")]
        pendentes = self.search_count(dominio)
        linhas = self.search(dominio, order="date, id", limit=limite)

        if not linhas:
            return True

        _logger.info(
            "GZ conciliação automática: processando %s de %s linhas "
            "pendentes.", len(linhas), pendentes)
        linhas._auto_reconcile()

        if pendentes > limite:
            # Aviso, e não silêncio: fila que só cresce significa que o
            # limite está baixo demais para o volume, ou que as linhas
            # não estão casando e vão se acumular para sempre.
            _logger.warning(
                "GZ conciliação automática: restam %s linhas na fila. "
                "Se o número não cair nas próximas execuções, ou o "
                "limite está baixo (ajuste "
                "gz_financeiro_br.auto_reconcile_limit) ou essas linhas "
                "não têm candidato e precisam de conciliação manual.",
                pendentes - len(linhas))
        return True



# ────────────────────────────────────────────────────────────────────
# NÃO corrigido aqui: `_cron_send_followups` do base_accounting_kit
# ────────────────────────────────────────────────────────────────────
#
# Ele também varre sem teto — todas as faturas vencidas e não pagas, de
# todas as empresas, disparando e-mail para cada uma. O risco não é só
# lentidão: centenas de e-mails de uma vez é o que faz provedor
# classificar o domínio como spam, e reputação de envio custa mais caro
# que atrasar cobrança um dia.
#
# Não foi corrigido porque não há como fazê-lo com a MENOR ALTERAÇÃO
# SEGURA. O método não aceita parâmetro nem lê contexto, então limitar
# exigiria copiar a lógica inteira de terceiro para cá — e cópia
# diverge no primeiro upgrade deles, silenciosamente.
#
# A saída honesta é uma destas, e a escolha é de quem opera:
#
#   1. Deixar como está enquanto o volume for pequeno, e vigiar.
#   2. Desativar o cron do kit e usar o `_gz_cobrar_empresa` do
#      gz_automation, que já tem teto por empresa.
#   3. Propor a correção upstream ao Cybrosys.
#
# A opção 2 é a que eu recomendaria: a régua do gz_automation é a que
# esta casa configurou, e ter duas réguas ativas dispara cobrança
# duplicada — que é problema maior que qualquer teto.

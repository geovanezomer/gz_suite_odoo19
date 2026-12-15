# -*- coding: utf-8 -*-
"""Os arquivos de extrato importados, e o botão de desfazer.

O PROBLEMA
==========
Importar o arquivo errado acontece — extrato da empresa errada, período
repetido, arquivo cortado. Até aqui, desfazer era apagar linha a linha
na tela de conciliação. Com 49 linhas, ninguém faz; deixa lá e o saldo
fica errado.

E havia outra falta: passado um mês, não dava para saber de onde veio
uma linha. O FITID diz que veio de um OFX; não diz de qual arquivo, nem
quando, nem quem importou.

O QUE ESTE MODELO GUARDA
========================
Um registro por ARQUIVO importado, com o arquivo dentro. Quem, quando,
qual conta, qual período, quantas linhas, quantas já foram conciliadas.

E o arquivo original em anexo — é o que permite rebaixar o OFX meses
depois, quando alguém perguntar de onde veio um lançamento, ou
reimportar se algo der errado.

DESFAZER
========
Apagar o registro apaga as linhas dele. Mas só as PENDENTES: linha já
conciliada gerou lançamento contábil, e apagar em cascata levaria a
conciliação junto, em silêncio.

Com linha conciliada no meio, a exclusão recusa e diz quantas são. O
operador desfaz as conciliações primeiro — pelo botão Reverter, que
existe para isso — e então apaga.

É a mesma regra do resto da suíte: o que virou contabilidade não se
apaga por atalho.
"""
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class GzExtratoImportado(models.Model):
    _name = "gz.extrato.importado"
    _description = "Arquivo de extrato importado"
    _order = "data_importacao desc"
    _inherit = ["mail.thread"]
    _rec_name = "display_name"

    nome_arquivo = fields.Char(string="Arquivo", required=True, readonly=True)
    arquivo = fields.Binary(
        string="Original", attachment=True, readonly=True,
        help="O arquivo como veio do banco. Permite conferir a origem "
             "de um lançamento meses depois, e reimportar se preciso.")
    formato = fields.Selection(
        [("ofx", "OFX"), ("csv", "CSV"), ("xlsx", "XLSX"), ("outro", "Outro")],
        string="Formato", default="ofx", readonly=True)

    journal_id = fields.Many2one(
        "account.journal", string="Diário", required=True, readonly=True,
        index=True, ondelete="cascade")
    company_id = fields.Many2one(
        related="journal_id.company_id", store=True, index=True)
    conta_arquivo = fields.Char(
        string="Conta no arquivo", readonly=True,
        help="A conta que o arquivo declara. Guardada para conferência: "
             "se alguém trocar a conta do diário depois, dá para saber "
             "que este arquivo era de outra.")

    data_importacao = fields.Datetime(
        string="Importado em", default=fields.Datetime.now, readonly=True)
    user_id = fields.Many2one(
        "res.users", string="Importado por",
        default=lambda s: s.env.user, readonly=True)
    data_inicio = fields.Date(string="De", readonly=True)
    data_fim = fields.Date(string="Até", readonly=True)
    saldo_final = fields.Float(
        string="Saldo no extrato", readonly=True,
        help="O saldo que o banco declara no fim do período. Serve de "
             "conferência: quando tudo estiver conciliado, o saldo "
             "contábil da conta tem que bater com este.")

    line_ids = fields.One2many(
        "account.bank.statement.line", "gz_importacao_id",
        string="Linhas", readonly=True)
    linhas_total = fields.Integer(
        compute="_compute_totais", store=True, string="Linhas")
    linhas_conciliadas = fields.Integer(
        compute="_compute_totais", store=True, string="Conciliadas")
    linhas_pendentes = fields.Integer(
        compute="_compute_totais", store=True, string="Pendentes")
    duplicadas_puladas = fields.Integer(
        string="Puladas (já existiam)", readonly=True,
        help="Transações do arquivo que já estavam na base, detectadas "
             "pelo identificador do banco. Não foram importadas de novo.")

    display_name = fields.Char(compute="_compute_display_name")

    @api.depends("line_ids", "line_ids.is_reconciled")
    def _compute_totais(self):
        # Uma consulta agrupada para todos, não um count por registro.
        #
        # `_read_group` com underscore, e com os parâmetros nomeados —
        # é a assinatura do Odoo 19, e é a que o resto da suíte usa
        # (ver gz_addons/res_partner_documentos.py).
        #
        # `read_group` sem underscore NÃO EXISTE na v19. Usei assim e
        # derrubei o VPS com erro 500 em toda tela que computa estes
        # campos. É a sexta vez que suponho API em vez de conferir — e
        # a assinatura certa estava a um grep de distância.
        #
        # O retorno são TUPLAS na ordem do groupby, não dicionários.
        dados = {}
        if self.ids:
            grupos = self.env["account.bank.statement.line"].sudo()._read_group(
                domain=[("gz_importacao_id", "in", self.ids)],
                groupby=["gz_importacao_id", "is_reconciled"],
                aggregates=["__count"],
            )
            for importacao, conciliada, quantas in grupos:
                d = dados.setdefault(importacao.id, {"sim": 0, "nao": 0})
                d["sim" if conciliada else "nao"] += quantas
        for rec in self:
            d = dados.get(rec.id, {"sim": 0, "nao": 0})
            rec.linhas_conciliadas = d["sim"]
            rec.linhas_pendentes = d["nao"]
            rec.linhas_total = d["sim"] + d["nao"]

    @api.depends("nome_arquivo", "journal_id", "data_inicio", "data_fim")
    def _compute_display_name(self):
        for rec in self:
            rec.display_name = "%s — %s (%s a %s)" % (
                rec.nome_arquivo or "?",
                rec.journal_id.name or "?",
                rec.data_inicio or "?", rec.data_fim or "?")

    # ------------------------------------------------------------------
    def action_ver_linhas(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Linhas de %s") % self.nome_arquivo,
            "res_model": "account.bank.statement.line",
            "view_mode": "list,form",
            "domain": [("gz_importacao_id", "=", self.id)],
        }

    def action_desfazer(self):
        """Apaga as linhas desta importação. Só as pendentes."""
        self.ensure_one()
        conciliadas = self.line_ids.filtered("is_reconciled")
        if conciliadas:
            raise UserError(_(
                "Esta importação tem %(n)s linha(s) já conciliada(s).\n\n"
                "Apagar levaria as conciliações junto, e os lançamentos "
                "contábeis ficariam órfãos. Reverta as conciliações "
                "primeiro — o botão Reverter na fila faz isso em um "
                "clique — e apague depois.\n\n"
                "Se quiser apenas ocultar esta importação, arquive-a."
            ) % {"n": len(conciliadas)})
        quantas = len(self.line_ids)
        # Mesmo cuidado do `unlink`: lotes de 200 para não disparar
        # centenas de recomputes em cascata de uma vez.
        linhas = self.line_ids
        while linhas:
            linhas[:200].unlink()
            linhas = linhas[200:]
        self.message_post(body=_(
            "%s linha(s) apagada(s) por %s.") % (quantas, self.env.user.name))
        _logger.info("Importação %s desfeita: %s linha(s) apagada(s) por %s.",
                     self.nome_arquivo, quantas, self.env.user.login)
        return True

    def unlink(self):
        """Apagar o registro apaga as linhas pendentes junto."""
        for rec in self:
            if rec.line_ids.filtered("is_reconciled"):
                raise UserError(_(
                    "A importação '%(a)s' tem linha(s) conciliada(s). "
                    "Reverta-as antes de apagar — o que virou "
                    "contabilidade não se apaga por atalho."
                ) % {"a": rec.nome_arquivo})
            # Em lotes de 200: um `unlink` de 500 linhas dispara 500
            # recomputes em cascata (situação, assinatura, sugestão) e
            # segura lock na tabela inteira. Em lotes, o banco respira
            # entre um e outro.
            linhas = rec.line_ids
            while linhas:
                linhas[:200].unlink()
                linhas = linhas[200:]
        return super().unlink()

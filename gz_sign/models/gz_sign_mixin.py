# -*- coding: utf-8 -*-
"""Mixin: como um modelo qualquer ganha assinatura.

**A separação que sustenta o desenho.** O núcleo (`gz.sign.request`)
não sabe o que é fatura, consentimento ou contrato de trabalho. O
modelo de origem não sabe o que é token, hash ou carimbo de PDF.

O mixin é a ponte, e é fino de propósito: cada modelo diz apenas QUEM
assina e QUAL documento, sobrescrevendo dois métodos.
"""
import logging

from odoo import _, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class GzSignMixin(models.AbstractModel):
    _name = "gz.sign.mixin"
    _description = "Documento que pode ser assinado"

    # ── POR QUE UM COMPUTE SÓ, E SEM `depends` ENCADEADO ─────────────
    #
    # A primeira versão tinha `gz_sign_state` dependendo de
    # `gz_sign_request_ids.state` — e o Odoo avisou:
    #
    #     Field 'hr.employee.gz_sign_request_ids' in dependency of
    #     hr.employee.gz_sign_state should be searchable
    #
    # O aviso é preciso. `gz_sign_request_ids` é COMPUTADO e não
    # armazenado: o ORM não tem como percorrer o caminho inverso para
    # descobrir quais empregados recalcular quando um pedido muda de
    # estado. O estado ficaria desatualizado até alguém abrir a ficha.
    #
    # Duas saídas: dar um `search` ao One2many, ou computar os três
    # campos JUNTOS a partir da mesma busca. A segunda é mais simples e
    # mais barata — uma consulta em vez de duas —, e o encadeamento
    # some.
    #
    # O custo: os campos não são recalculados sozinhos quando um pedido
    # muda. Aceitável porque são de EXIBIÇÃO, lidos ao abrir a ficha, e
    # o compute roda nesse momento.
    gz_sign_request_ids = fields.One2many(
        "gz.sign.request", string="Pedidos de assinatura",
        compute="_compute_gz_sign_dados")
    gz_sign_state = fields.Selection([
        ("nenhum", "Sem assinatura"),
        ("rascunho", "Rascunho"),
        ("enviado", "Aguardando assinatura"),
        ("assinado", "Assinado"),
        ("recusado", "Recusado"),
        ("cancelado", "Cancelado"),
    ], string="Assinatura", compute="_compute_gz_sign_dados")
    gz_sign_count = fields.Integer(compute="_compute_gz_sign_dados")

    def _compute_gz_sign_dados(self):
        """Os três campos a partir de UMA busca.

        Buscar em lote e distribuir: percorrer `self` chamando `search`
        por registro faria uma consulta por linha da lista, e a tela de
        empregados com o botão de contrato ficaria lenta com trinta
        pessoas.
        """
        Request = self.env["gz.sign.request"].sudo()
        pedidos = Request.search([
            ("res_model", "=", self._name),
            ("res_id", "in", self.ids),
        ], order="create_date desc")

        # Agrupa por `res_id` sem `__iadd__` em recordset dentro de
        # `setdefault`: recordset é imutável, e `+=` cria um novo — o
        # resultado do setdefault seria descartado em silêncio.
        por_registro = {}
        for pedido in pedidos:
            por_registro[pedido.res_id] = (
                por_registro.get(pedido.res_id, Request) | pedido)

        for rec in self:
            meus = por_registro.get(rec.id, Request)
            rec.gz_sign_request_ids = meus
            rec.gz_sign_count = len(meus)
            if not meus:
                rec.gz_sign_state = "nenhum"
            elif meus.filtered(lambda p: p.state == "assinado"):
                # Um assinado basta: pedidos anteriores cancelados ou
                # recusados não apagam a assinatura que existe.
                rec.gz_sign_state = "assinado"
            else:
                rec.gz_sign_state = meus[0].state

    # ------------------------------------------------------------------
    # Pontos de extensão — cada modelo responde por si
    # ------------------------------------------------------------------
    def _gz_sign_signatarios(self):
        """Quem assina este documento.

        Devolve lista de dicionários com `nome` e, quando houver,
        `partner_id`, `email`, `telefone`, `documento`, `papel`.

        Sobrescrever é obrigatório: o mixin não tem como adivinhar se o
        signatário de uma fatura é o cliente, o responsável financeiro
        ou os dois.
        """
        self.ensure_one()
        raise NotImplementedError(
            _("O modelo %s precisa implementar _gz_sign_signatarios.")
            % self._name)

    def _gz_sign_documento(self):
        """(bytes do PDF, nome do arquivo).

        O padrão tenta o relatório do Odoo ligado ao modelo. Modelos com
        documento próprio — um termo já digitalizado, um contrato em
        arquivo — sobrescrevem.
        """
        self.ensure_one()
        return None, None

    def _gz_sign_concluido(self, pedido):
        """Chamado quando TODOS assinaram.

        Ponto de extensão: fatura pode postar, consentimento pode marcar
        como válido, contrato pode ativar. O padrão não faz nada —
        assinar não deve mudar o estado de um documento sem que alguém
        tenha decidido isso.
        """
        self.ensure_one()
        return True

    def _gz_sign_assunto(self):
        self.ensure_one()
        return _("Assinatura: %s") % self.display_name

    # ------------------------------------------------------------------
    def action_gz_sign_enviar(self):
        """Cria o pedido de assinatura e abre a tela para conferência.

        DELEGA ao `gz.sign.servico` (07/09/2026). A lógica vivia aqui e
        só alcançava modelo que herdasse o mixin — o que obrigava
        módulo-ponte para cada domínio que não pudesse depender do
        gz_sign. Agora o serviço faz o trabalho para qualquer registro,
        e o mixin é só o atalho confortável para quem PODE herdar:
        um caminho, duas portas.
        """
        self.ensure_one()
        return self.env["gz.sign.servico"].gz_abrir(self)

    def action_gz_sign_ver(self):
        """Abre os pedidos deste documento."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Assinaturas"),
            "res_model": "gz.sign.request",
            "domain": [("res_model", "=", self._name),
                       ("res_id", "=", self.id)],
            "view_mode": "list,form",
            "target": "current",
        }

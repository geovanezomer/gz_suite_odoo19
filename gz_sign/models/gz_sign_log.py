# -*- coding: utf-8 -*-
"""Trilha de auditoria: o que sustenta a assinatura numa disputa.

**Imutável por desenho.** Sem escrita nem exclusão para ninguém, nem
para o administrador — um log que pode ser editado não prova nada.

E a imutabilidade mora no MODELO, não só no ACL. A versão anterior
confiava apenas nas regras de acesso, e elas não bastam: `base.group_system`
as ignora por definição. O docstring afirmava algo que o código não
sustentava — que é a pior combinação, porque quem lê para de procurar.

`ondelete="restrict"` no `request_id` pela mesma razão: com `cascade`,
apagar o pedido apagava a trilha inteira, e a proteção do `unlink` daqui
não seria nem consultada. Quem quiser sumir com o registro apagaria o
pai.
"""
from odoo import _, fields, models
from odoo.exceptions import UserError


class GzSignLog(models.Model):
    _name = "gz.sign.log"
    _description = "Trilha de auditoria da assinatura"
    _order = "data desc, id desc"

    request_id = fields.Many2one(
        "gz.sign.request", string="Pedido", required=True,
        ondelete="restrict", index=True)
    signer_id = fields.Many2one("gz.sign.signer", string="Signatário")

    acao = fields.Selection([
        ("enviado", "Enviado para assinatura"),
        ("visualizado", "Documento aberto"),
        ("assinado", "Assinado"),
        ("recusado", "Recusado"),
        ("concluido", "Todos assinaram"),
        ("cancelado", "Cancelado"),
        ("baixado", "Documento baixado"),
        ("codigo", "Código de confirmação enviado"),
        ("reaberto", "Reaberto para edição"),
        ("vencido", "Prazo vencido"),
        ("anexo", "Documento enviado pelo signatário"),
        # FM1 (21/10/2026): o código confirmado no início do atendimento, usado na assinatura.
        # Obra 0811 (Q12): o rótulo diz o que aconteceu — o código confirmado —, não que cada canal
        # confirmou a identidade (o mesmo código pelos dois canais prova um deles).
        ("autenticado", "Código confirmado antes de assinar"),
        # Obra 0811 (ENG-CONTATO §2.4, SEG-2): o contato do signatário mudou com o do cadastro — o
        # link e o código que foram ao contato antigo deixaram de valer. Sem o contato antigo.
        ("contato", "Contato do signatário atualizado"),
        # Obra 0811: o link que NÃO saiu (a pessoa com as mensagens suspensas, a origem que segura
        # o termo, o reenvio que falhou) — com o motivo para a equipe, sem dado da pessoa.
        ("retido", "Link não entregue"),
    ], string="Ato", required=True)

    nome = fields.Char(string="Quem")
    # IP guardado porque é o que localiza o ato no mundo. Não identifica
    # a pessoa sozinho, mas corrobora: assinatura de São Paulo num
    # contrato que o signatário jura nunca ter visto pede explicação.
    ip = fields.Char(string="Endereço IP")
    data = fields.Datetime(
        string="Quando", default=fields.Datetime.now, required=True)
    notas = fields.Text(string="Detalhe")

    # ------------------------------------------------------------------
    # Imutabilidade — no modelo, porque o ACL não alcança o administrador
    # ------------------------------------------------------------------
    def write(self, vals):
        """Log não se edita — seria a negação do que ele serve.

        **Inclusive para o administrador.** Isto não é restrição de
        papel: é propriedade do registro. Auditoria que o auditado pode
        editar não prova nada, e numa disputa a pergunta é exatamente
        essa — o registro poderia ter sido alterado depois?

        Mesmo padrão de `gz_clinica.gz.clinica.acesso.log`, que já
        resolvia isto neste portfólio.
        """
        raise UserError(_(
            "A trilha de auditoria da assinatura não pode ser alterada. "
            "Log editável não sustenta assinatura nenhuma."))

    def unlink(self):
        """Nem se apaga.

        Expurgo por retenção, se um dia fizer sentido, é outra coisa: tem
        critério de idade e passa por cron — não por exclusão manual de
        registro específico, que é justamente o que se faria para
        esconder um ato.
        """
        raise UserError(_(
            "A trilha de auditoria da assinatura não pode ser excluída."))

# Copyright (C) 2025 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Metadados de documento sobre ir.attachment.

Design: em vez de criar um modelo paralelo (gz.documento) que replique
storage e ACL, estendemos ir.attachment com três campos:

    gz_tipo_documento_id : Many2one → tipificação (CPF, RG, ...)
    gz_data_emissao      : Date     → quando o documento foi emitido
    gz_data_validade     : Date     → calculado a partir do tipo, mas
                                      pode ser sobrescrito manualmente

Assim o anexo continua sendo um ir.attachment de verdade: aparece no
chatter, é acessado pelo AttachmentUploader do OWL, é protegido pelo
_check_access nativo (que valida contra o res.partner/res.id), e não
precisa de nova tabela nem novo controller de download.

A confidencialidade também é herdada automaticamente: se o contato
está numa record rule restrita, os anexos ficam também.
"""
from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class IrAttachment(models.Model):
    _inherit = "ir.attachment"

    gz_tipo_documento_id = fields.Many2one(
        "gz.tipo.documento",
        string="Tipo de documento",
        index="btree_not_null",
        ondelete="restrict",
    )
    gz_data_emissao = fields.Date(
        string="Data de emissão",
        help="Data em que o documento foi expedido. Usada para calcular "
             "a validade.",
    )
    gz_data_validade = fields.Date(
        string="Válido até",
        compute="_compute_gz_data_validade",
        store=True,
        readonly=False,   # permite sobrescrita manual
        help="Calculado a partir do tipo e da data de emissão. Pode "
             "ser ajustado manualmente para casos especiais.",
    )
    gz_status_validade = fields.Selection(
        [("sem_validade", "Sem validade"),
         ("valido", "Válido"),
         ("proximo_vencimento", "Próximo do vencimento"),
         ("vencido", "Vencido")],
        string="Situação",
        compute="_compute_gz_status_validade",
        store=True,
        index="btree_not_null",
    )
    gz_confidencial = fields.Boolean(
        string="Confidencial",
        compute="_compute_gz_confidencial",
        store=True,
        help="Herdado do tipo de documento. Indica dado sensível.",
    )

    @api.depends("gz_tipo_documento_id", "gz_data_emissao")
    def _compute_gz_data_validade(self):
        for anexo in self:
            tipo = anexo.gz_tipo_documento_id
            if tipo and tipo.validade_dias and anexo.gz_data_emissao:
                anexo.gz_data_validade = (
                    anexo.gz_data_emissao + timedelta(days=tipo.validade_dias)
                )
            elif not anexo.gz_data_validade:
                # não zera se já foi definido manualmente
                anexo.gz_data_validade = False

    @api.depends("gz_data_validade")
    def _compute_gz_status_validade(self):
        hoje = fields.Date.context_today(self)
        for anexo in self:
            if not anexo.gz_data_validade:
                anexo.gz_status_validade = "sem_validade"
            elif anexo.gz_data_validade < hoje:
                anexo.gz_status_validade = "vencido"
            elif (anexo.gz_data_validade - hoje).days <= 15:
                anexo.gz_status_validade = "proximo_vencimento"
            else:
                anexo.gz_status_validade = "valido"

    @api.depends("gz_tipo_documento_id.confidencial")
    def _compute_gz_confidencial(self):
        for anexo in self:
            anexo.gz_confidencial = bool(
                anexo.gz_tipo_documento_id and
                anexo.gz_tipo_documento_id.confidencial
            )


    # ------------------------------------------------------------------
    # Recomputo diário da situação de validade
    # ------------------------------------------------------------------
    @api.model
    def _cron_gz_recomputar_validade(self):
        """Reavalia gz_status_validade dos documentos com prazo.

        Por que é necessário: gz_status_validade é armazenado e depende de
        gz_data_validade, mas o que ele calcula é a comparação daquela data
        com **hoje**. O Odoo recomputa quando a dependência muda — e a
        dependência não muda: quem muda é o dia.

        Sem este cron, um documento gravado hoje com validade para amanhã
        fica com status "valido" para sempre. O contador de vencidos no
        contato nunca sobe, e a tela de pendências mostra tudo em ordem
        justamente quando não está. O erro é silencioso: nada falha, só o
        número está errado.

        Escopo: apenas anexos com data de validade preenchida. Documentos
        sem prazo (CPF, RG) não têm o que reavaliar.
        """
        # Teto por rodada.
        #
        # Este busca ANEXOS — que crescem com o uso, um por documento
        # enviado. Sem limite, numa base com anos de histórico ele
        # carrega a tabela inteira em memória de madrugada, e cron que
        # estoura memória falha em silêncio.
        #
        # Diferente dos crons que varrem CONFIGURAÇÃO (réguas,
        # campanhas, contratos): aqueles têm dezenas de registros por
        # definição, e o teto seria teatro.
        #
        # Roda todo dia: o que sobrar sai amanhã.
        pendentes = self.sudo().search([
            ("gz_data_validade", "!=", False),
            ("gz_status_validade", "!=", "vencido"),
        ], limit=2000)
        if pendentes:
            pendentes.modified(["gz_data_validade"])
            pendentes.flush_recordset(["gz_status_validade"])
        return True

    @api.constrains("gz_tipo_documento_id", "res_model")
    def _check_gz_tipo_documento(self):
        """Tipo de documento só faz sentido em modelo documentável."""
        permitidos = self._gz_modelos_documentaveis()
        for anexo in self:
            if anexo.gz_tipo_documento_id and anexo.res_model not in permitidos:
                raise ValidationError(_(
                    "Tipo de documento só pode ser usado em anexos de: %s."
                ) % ", ".join(permitidos))

    @api.model
    def _gz_modelos_documentaveis(self):
        """Modelos que podem receber documento tipificado.

        Era uma constante implícita — 'res.partner' escrito dentro do if.
        Virou método para o módulo-ponte de RH somar 'hr.employee' sem
        que o gz_addons precise depender de hr; mesmo padrão plugável do
        fluxo projetado e do painel.

        Continua sendo lista fechada de propósito: validade e
        obrigatoriedade só fazem sentido em cadastro de pessoa. Anexo de
        fatura, de nota fiscal ou de e-mail não entra aqui.
        """
        return ["res.partner"]

    @api.constrains("gz_data_emissao")
    def _check_gz_data_emissao_futura(self):
        hoje = fields.Date.context_today(self)
        for anexo in self:
            if anexo.gz_data_emissao and anexo.gz_data_emissao > hoje:
                raise ValidationError(_(
                    "A data de emissão não pode estar no futuro."
                ))

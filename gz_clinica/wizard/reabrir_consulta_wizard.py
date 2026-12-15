# -*- coding: utf-8 -*-
"""Reabertura de consulta finalizada.

**Por que um assistente e não um botão direto.** Reabrir sem motivo
registrado é o mesmo que editar em silêncio, só que com passos a mais.
O que dá valor à reabertura é o rastro: quem, quando, por quê — e o
texto que existia antes.

Sem a versão preservada, ninguém responde à pergunta que importa numa
auditoria ou num processo: *esta evolução foi escrita no dia do
atendimento ou três semanas depois?*
"""
import json
import logging

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from ..models.gz_marcas import MARCA

_logger = logging.getLogger(__name__)


class GzReabrirConsultaWizard(models.TransientModel):
    _name = "gz.clinica.consulta.reabrir.wizard"
    _description = "Reabrir consulta finalizada"

    consulta_id = fields.Many2one(
        "gz.clinica.consulta", string="Consulta",
        required=True, readonly=True, help="Atendimento a reabrir. Uma cópia do prontuário é guardada antes.")
    # `Selection`, não `Char`: campo relacionado tem que ter o MESMO
    # tipo do original, e `gz.clinica.consulta.estado` é Selection.
    #
    # `Char` produzia, no carregamento:
    #   TypeError: Type of related field ... is inconsistent with ...
    # — que derruba a instalação inteira, e a mensagem não diz qual dos
    # dois lados está errado.
    estado_atual = fields.Selection(
        related="consulta_id.estado", string="Situação", readonly=True)
    motivo = fields.Text(
        "Motivo da reabertura", required=True,
        help="Fica no prontuário permanentemente. Descreva o que precisa "
             "ser corrigido — 'erro' não explica nada a quem ler depois.")
    reaberturas_anteriores = fields.Integer(
        compute="_compute_reaberturas_anteriores",
        help="Consulta reaberta muitas vezes merece atenção: pode ser "
             "problema de processo, não de digitação.")

    @api.depends("consulta_id")
    def _compute_reaberturas_anteriores(self):
        for wizard in self:
            wizard.reaberturas_anteriores = len(
                wizard.consulta_id.gz_reabertura_ids)

    def action_confirmar(self):
        """Preserva a versão, registra o evento e reabre."""
        self.ensure_one()
        consulta = self.consulta_id
        if len((self.motivo or "").strip()) < 15:
            raise UserError(_(
                "Descreva o motivo com pelo menos 15 caracteres.\n\n"
                "O texto fica no prontuário e é o que explica a "
                "alteração a quem ler daqui a anos — 'erro' ou 'ajuste' "
                "não explicam nada."))

        versao = self.env["gz.clinica.consulta.versao"].sudo().create({
            "consulta_id": consulta.id,
            "conteudo": self._gz_serializar(consulta),
            "motivo": self.motivo[:200],
            "user_id": self.env.user.id,
        })
        self.env["gz.clinica.consulta.reabertura"].sudo().create({
            "consulta_id": consulta.id,
            "motivo": self.motivo,
            "estado_anterior": consulta.estado,
            "user_id": self.env.user.id,
            "versao_id": versao.id,
        })

        # `sudo` no write do estado, e só nele: o `write` da consulta
        # recusa campos CLÍNICOS em estado fechado, e `estado` não está
        # nessa lista. O sudo existe porque reabrir é ato
        # administrativo — o conteúdo clínico continua protegido pela
        # mesma regra depois da reabertura.
        # `gz_reabertura_autorizada` no contexto: é o que faz a
        # proteção de `consulta.py` reconhecer que esta escrita é a via
        # controlada, e não uma edição silenciosa.
        #
        # Marcado AQUI e só aqui — depois de o motivo ter sido exigido
        # e a versão preservada. FH1 (2010a): com a sentinela do
        # servidor (`gz_marcas.MARCA`) — quem escrever a chave no
        # contexto da RPC (o JSON só dá `True`, texto, número) não
        # reabre: a consulta continua finalizada.
        consulta.sudo().with_context(
            gz_reabertura_autorizada=MARCA
        ).write({"estado": "em_atendimento"})

        consulta.message_post(body=_(
            "<b>🔓 Consulta reaberta</b><br/>"
            "Por: %(user)s<br/>Motivo: %(motivo)s<br/>"
            "<i>O conteúdo anterior do prontuário foi preservado como "
            "versão #%(versao)s e continua consultável.</i>"
        ) % {
            "user": self.env.user.name,
            "motivo": self.motivo,
            "versao": versao.id,
        })
        _logger.info(
            "GZ clínica: consulta %s reaberta por %s.",
            consulta.name, self.env.user.login)
        return {"type": "ir.actions.act_window_close"}

    @api.model
    def _gz_serializar(self, consulta):
        """Foto dos campos clínicos, em JSON legível.

        Texto e não cópia de registro: uma versão precisa sobreviver ao
        modelo mudando de forma. JSON com os nomes de campo continua
        legível daqui a cinco anos, mesmo que os campos tenham sido
        renomeados ou removidos.
        """
        dados = {}
        for campo in sorted(consulta._GZ_CAMPOS_CLINICOS):
            if campo not in consulta._fields:
                continue
            valor = consulta[campo]
            if hasattr(valor, "mapped"):
                dados[campo] = valor.mapped("display_name")
            elif isinstance(valor, (str, int, float, bool, type(None))):
                dados[campo] = valor
            else:
                dados[campo] = str(valor)
        return json.dumps(dados, ensure_ascii=False, indent=2)

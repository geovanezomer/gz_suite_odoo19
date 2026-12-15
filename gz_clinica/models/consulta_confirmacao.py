# -*- coding: utf-8 -*-
"""Confirmação única da consulta (upgrade clínico, decisões D11 e D12).

Havia três campos para a mesma pergunta — "o paciente vem?" —, um em cada
módulo: `gz_confirmada` na automação, `wl_confirmacao` no WhatsApp e
`gz_confirmada_paciente` no portal. A lista mostrava duas colunas
"Confirmação", a recepção não sabia em qual confiar e não tinha como
registrar "confirmei por telefone". O selo passa a ser UM, aqui:

* `gz_confirmada` — aguardando resposta, confirmada ou avisou que não vem;
* `gz_confirmada_em` — quando o paciente respondeu;
* `gz_confirmada_canal` — por onde (WhatsApp, portal, aplicativo,
  telefone, presencial ou assistente).

E um método só grava os três: `gz_marcar_confirmacao(situacao, canal)`.
Quem chama: a interpretação de texto da automação
(`gz_registrar_confirmacao`), o webhook e o envio com botões do WhatsApp,
o botão "Confirmado por telefone" e, na onda 2, o portal, o app e a API.

Por que no `gz_clinica` e não numa ponte: a API e o app (que vivem aqui)
já gravavam `gz_confirmada`, campo de uma ponte da qual o `gz_clinica`
não depende — o mesmo defeito que o `gz_nps` já teve. Confirmação é dado
do agendamento, não do canal que a colheu.

Troca de dono sem pre-migração (D11): cada módulo que declara o campo
recebe o seu xmlid; quando a automação deixa de declarar, só o xmlid dela
sai (`ir.model.data._process_end`: registro com outro xmlid fica) — a
coluna e os valores ficam. O teste `test_campo_de_um_dono_so` e o portão
C3.08 da migração conferem.
"""
from odoo import fields, models
from odoo.exceptions import UserError

from .consulta_estados import rotulo
from .gz_selecoes import CONFIRMACAO, CONFIRMACAO_CANAL

# Consulta encerrada não tem mais o que confirmar: um "sim" que chega
# depois do cancelamento não pode ressuscitar a vaga na tela da recepção.
ESTADOS_SEM_CONFIRMACAO = ("cancelada", "falta", "finalizada")


class ConsultaConfirmacao(models.Model):
    _inherit = "gz.clinica.consulta"

    gz_confirmada = fields.Selection(
        CONFIRMACAO, string="Confirmação", copy=False, tracking=True,
        help="Preenchido pela régua de confirmação e pela resposta do "
             "paciente (WhatsApp, portal, aplicativo) ou pela recepção "
             "(botão \"Confirmado por telefone\"). Vazio = confirmação "
             "ainda não pedida.")
    gz_confirmada_em = fields.Datetime(
        string="Confirmada em", readonly=True, copy=False,
        help="Quando o paciente respondeu à confirmação. Fica vazio "
             "enquanto a resposta é aguardada.")
    gz_confirmada_canal = fields.Selection(
        CONFIRMACAO_CANAL, string="Canal da confirmação", readonly=True,
        copy=False, tracking=True,
        help="Por onde veio a resposta à confirmação: WhatsApp, portal, "
             "aplicativo, telefone, presencial ou assistente (MCP).")

    def gz_marcar_confirmacao(self, situacao, canal):
        """Grava a confirmação: situação, canal e, se houve resposta, quando.

        :param situacao: código de `CONFIRMACAO` — "aguardando" (pedido
            enviado, sem resposta), "confirmada" ou "desmarcou".
        :param canal: código de `CONFIRMACAO_CANAL`.
        :returns: True.
        :raises UserError: situação ou canal desconhecido, ou consulta já
            encerrada (cancelada, falta ou finalizada).

        Não posta mensagem própria: o `tracking` de `gz_confirmada` e do
        canal já deixa no histórico quem mudou, de quê para quê e quando.
        Quem tem algo a acrescentar (o texto que o paciente escreveu, o
        telefone de origem) posta a sua nota.
        """
        situacoes = dict(CONFIRMACAO)
        canais = dict(CONFIRMACAO_CANAL)
        if situacao not in situacoes:
            raise UserError(self.env._(
                "Situação de confirmação desconhecida: %(situacao)s. Use "
                "uma destas: %(validas)s.",
                situacao=situacao, validas=", ".join(situacoes)))
        if canal not in canais:
            raise UserError(self.env._(
                "Canal de confirmação desconhecido: %(canal)s. Use um "
                "destes: %(validos)s.",
                canal=canal, validos=", ".join(canais)))
        encerradas = self.filtered(
            lambda c: c.estado in ESTADOS_SEM_CONFIRMACAO)
        if encerradas:
            raise UserError(self.env._(
                "A consulta %(consulta)s está %(estado)s: a confirmação "
                "não se aplica mais.",
                consulta=encerradas[0].display_name,
                estado=rotulo(encerradas[0], encerradas[0].estado).lower()))
        self.write({
            "gz_confirmada": situacao,
            "gz_confirmada_canal": canal,
            # "Confirmada em" é a hora da RESPOSTA. Pedido novo apaga a
            # anterior, senão a tela mostraria uma resposta que não houve.
            "gz_confirmada_em": (False if situacao == "aguardando"
                                 else fields.Datetime.now()),
        })
        return True

    def action_gz_confirmar_telefone(self):
        """Botão "Confirmado por telefone": a recepção ligou e o paciente
        confirmou. Antes não havia como registrar — os campos eram somente
        leitura e a ligação ficava sem rastro."""
        self.gz_marcar_confirmacao("confirmada", "telefone")
        return True

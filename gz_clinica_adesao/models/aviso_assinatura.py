# -*- coding: utf-8 -*-
"""Tela "Assinatura registrada" do termo do convênio (06/10/2026; AD2W, 15/10/2026).

A tela é do `gz_sign`, que assina qualquer documento e não sabe o que é cadastro, agendamento ou
unidade. O que ela mostra depois do termo de ADESÃO ou de INCLUSÃO de um pedido do
autoatendimento é do autoatendimento — por isso mora aqui, numa herança da tela
(`views/templates.xml`): a MESMA tela final do snippet (`gz.clinica.adesao._gz_tela_final`), com o
texto e a recepção da unidade do PEDIDO. Termo de exclusão, cancelamento, contrato de trabalho,
termo do convênio sem pedido do autoatendimento e o resto seguem com a tela neutra do gz_sign.

Antes (06/10 até a onda a1): um aviso fixo no XML ("aguarde a confirmação do cadastro") e o
WhatsApp de suporte da empresa do CONTRATO — que podia ser a do site (A3) e cair no número de
outra unidade (A8).

Auditoria independente de 16/10/2026 (achado 1, AC1): o ajudante é do QWeb, não API. Ele lê em
`sudo` (quem chega à página já se autenticou pelo token do signatário) e devolve a tela do pedido
com o bilhete de documentos; público, `/web/dataset/call_kw` (que só barra método privado e não
confere acesso aos ids) entregava a tela de qualquer pedido a qualquer usuário portal ou interno.
Agora é `@api.private`: o QWeb continua chamando pelo mesmo nome; por RPC, "Private methods".
"""
from odoo import api, models

EFEITOS_COM_AVISO = ("adesao", "inclusao")


class GzSignRequestAvisoAdesao(models.Model):
    _inherit = "gz.sign.request"

    @api.private
    def gz_adesao_aviso_conclusao(self):
        """A tela final do pedido do autoatendimento dono deste termo (`_gz_tela_final()` +
        `"recusado": bool`), ou False — termo de outro tipo, documento avulso ou termo do
        convênio sem pedido do autoatendimento. Recusado: título "Recusa registrada" e o texto
        do que fazer, com a recepção da unidade do pedido.

        Só para a página de conclusão do gz_sign (`views/templates.xml`), que chega aqui com o
        signatário autenticado pelo token: lê em `sudo` e NÃO confere acesso — por isso privado
        (fora do RPC; achado 1 da auditoria de 16/10/2026)."""
        self.ensure_one()
        contratos = self.env["gz.contrato"].sudo().search([
            ("request_id", "=", self.id), ("efeito", "in", EFEITOS_COM_AVISO)])
        if not contratos:
            return False
        adesao = self.env["gz.clinica.adesao"].sudo().search(
            ["|", ("contrato_id", "in", contratos.ids), ("termo_ids", "in", contratos.ids)],
            order="id desc", limit=1)
        if not adesao:
            return False
        pedido = self.sudo()
        recusado = pedido.state == "recusado" or "recusado" in pedido.signatario_ids.mapped("state")
        tela = adesao._gz_tela_recusa() if recusado else adesao._gz_tela_final()
        tela["recusado"] = recusado
        return tela

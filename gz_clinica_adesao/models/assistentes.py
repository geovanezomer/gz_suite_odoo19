# -*- coding: utf-8 -*-
"""As ações da equipe com um clique (02/10/2026): pedir documento e recusar/encerrar com motivo
— as que mais aparecem no dia a dia, além de aprovar.

Upgrade do autoatendimento (AD2G, 15/10/2026):
* N1: o assistente confere que quem clica pode ALTERAR o pedido (`check_access("write")`, a regra
  por empresa) ANTES de qualquer `sudo` — antes, quem criava o assistente com o id de um pedido de
  outra unidade recusava, encerrava ou mandava mensagem por ele;
* A5: a mensagem ao associado vai pela fila (`gz.clinica.adesao.envio`, momentos
  `documento_pedido`, `recusado` e `cancelado`), com o rodapé da unidade e a situação visível na
  aba Mensagens; nada sai dentro da transação de quem clicou;
* F2: "Encerrar" é o mesmo assistente com `acao="cancelar"` — motivo obrigatório e aviso.

Auditoria funcional de 17/10/2026 (onda c1, FC2): M9 — os dois assistentes também para o
Administrador da Clínica (`gz_clinica.group_gestor`) e o administrador (`base.group_system`), pelo
ACL: justo a unidade sem responsável manda tudo ao administrador, e o dono sem o papel de Recepção
tomava "acesso negado" ao recusar, encerrar ou pedir documento. A conferência de acesso ao pedido
(regra por empresa) continua a mesma, antes do `sudo`.
"""
from odoo import api, fields, models
from odoo.exceptions import UserError

MOTIVO_MINIMO = 10


class GzAdesaoPedirDocumento(models.TransientModel):
    _name = "gz.clinica.adesao.pedir.documento"
    _description = "Pedir documento ao associado"

    adesao_id = fields.Many2one("gz.clinica.adesao", required=True, ondelete="cascade",
                                help="O pedido (cadastro novo) que recebe o pedido de documento.")
    conta = fields.Boolean("Conta de luz", help="Pedir de novo a foto da conta de luz.")
    documento = fields.Boolean("Documento (frente)", help="Pedir de novo a foto do documento (ou o "
                               "PDF da CNH digital ou da identidade digital).")
    # 2010c (FJ2): o verso do RG, pedido de novo pelo mesmo assistente.
    verso = fields.Boolean("Verso do RG", help="Pedir a foto do verso do RG.")
    selfie = fields.Boolean("Selfie", help="Pedir de novo a selfie.")
    # FM2 (2110a): a selfie só aparece com a chave "Pedir selfie" da unidade do pedido.
    pedir_selfie = fields.Boolean(related="adesao_id.gz_pedir_selfie")
    observacao = fields.Char("Observação para o associado",
                             help="Vai na mensagem, depois da lista do que falta. Ex.: a foto da "
                                  "conta de luz está cortada.")

    @api.model
    def default_get(self, campos):
        valores = super().default_get(campos)
        adesao = self.env["gz.clinica.adesao"].browse(
            valores.get("adesao_id") or self.env.context.get("active_id"))
        if adesao:
            # Já vêm marcados os que FALTAM (lidos como quem clicou: sem sudo).
            valores.update({"adesao_id": adesao.id, "conta": not adesao.foto_conta,
                            "documento": not adesao.foto_documento,
                            "selfie": adesao.gz_pedir_selfie and not adesao.foto_selfie,
                            "verso": adesao.tipo_documento == "rg"
                            and not adesao.foto_documento_verso})
        return valores

    def action_enviar(self):
        self.ensure_one()
        self.adesao_id.check_access("write")
        adesao = self.adesao_id.sudo()
        pedidos = [c for c, marcado in (("foto_conta", self.conta), ("foto_documento", self.documento),
                                        ("foto_documento_verso", self.verso),
                                        ("foto_selfie", self.selfie)) if marcado]
        if not pedidos:
            raise UserError(self.env._("Marque ao menos um documento."))
        if adesao.estado in ("concluida", "cancelada"):
            raise UserError(self.env._("Este pedido já foi encerrado."))
        if not adesao._gz_destino_whatsapp():
            raise UserError(self.env._("Este pedido não tem celular confirmado."))
        observacao = (self.observacao or "").strip()
        # O que falta fica marcado já (a tela e a aprovação veem); o link de envio nasce na hora
        # da mensagem, pela fila — nunca gravado.
        adesao.write({"docs_pedidos": ",".join(pedidos), "documentos_pendentes": True})
        # FW1: o botão "Enviar pelo WhatsApp" é envio manual (sai no modo restrito).
        adesao._gz_avisar(
            "documento_pedido", chave="documento_pedido:%d" % self.id,
            contexto={"pedidos": pedidos, "observacao": observacao}, manual=True)
        nomes = [rotulo for campo, rotulo in adesao.FOTOS if campo in pedidos]
        usuario = self.env.user
        adesao.message_post(
            body=self.env._("Documentos pedidos por %(u)s: %(d)s.%(o)s A mensagem ao associado está "
                            "na fila (a situação fica na aba Mensagens).", u=usuario.name,
                            d=", ".join(nomes), o=(" " + observacao) if observacao else ""),
            author_id=usuario.partner_id.id, message_type="comment", subtype_xmlid="mail.mt_note")
        return {"type": "ir.actions.act_window_close"}


class GzAdesaoRecusar(models.TransientModel):
    _name = "gz.clinica.adesao.recusar"
    _description = "Recusar ou encerrar o pedido com motivo"

    adesao_id = fields.Many2one("gz.clinica.adesao", required=True, ondelete="cascade",
                                default=lambda s: s.env.context.get("active_id"),
                                help="O pedido que será recusado ou encerrado.")
    motivo = fields.Text("Motivo", required=True,
                         help="Vai para o associado pelo WhatsApp. Escreva como falaria com ele, "
                              "sem dado de outra pessoa (CPF, nome de outro associado).")
    # Fundação a0 (15/10/2026; decisao_admin §2.4): Recusar ou Encerrar — a AD2G é a dona.
    acao = fields.Selection(
        [("recusar", "Recusar"), ("cancelar", "Encerrar")], "Ação", required=True,
        default="recusar",
        help="Recusar: não aprovado. Encerrar: o pedido não segue (desistência, duplicado). Nos "
             "dois, o associado é avisado com o motivo.")
    avisar = fields.Boolean("Avisar o associado pelo WhatsApp", default=True,
                            help="Desmarque só se já falou com a família por outro canal. O motivo "
                                 "fica no pedido de qualquer jeito.")

    def action_recusar(self):
        self.ensure_one()
        self.adesao_id.check_access("write")
        motivo = (self.motivo or "").strip()
        if len(motivo) < MOTIVO_MINIMO:
            raise UserError(self.env._("Escreva o motivo (pelo menos 10 letras): é o que o "
                                       "associado vai ler."))
        momento = "cancelado" if self.acao == "cancelar" else "recusado"
        # 2611a: o assistente é o clique da equipe — a mensagem sai como envio manual
        self.adesao_id._gz_encerrar(motivo, momento=momento, avisar=self.avisar, manual=True)
        return {"type": "ir.actions.act_window_close"}

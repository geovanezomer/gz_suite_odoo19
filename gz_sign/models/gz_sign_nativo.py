# -*- coding: utf-8 -*-
"""Esteroides na assinatura nativa do Odoo.

**A decisão de arquitetura.** O Odoo já assina cotação e pedido pelo
portal, com uma tela que o cliente conhece e que funciona. Construir uma
segunda ao lado criou confusão — dois botões "assinar" na mesma página,
e ninguém sabendo qual usar.

Este arquivo faz o contrário: mantém a tela nativa e acrescenta por trás
o que ela não registra.

**ATENÇÃO — NÃO ESTÁ LIGADO.** `_gz_sign_registrar_nativa` existe e
funciona, mas nenhum ponto do fluxo o chama: falta estender a rota de
aceite do portal, e isso depende de conferir a assinatura dela no fonte
do Odoo 19 (ver o rodapé de `controllers/main.py`). Até lá, a assinatura
pelo portal NÃO gera trilha, e afirmar o contrário seria pior que a
ausência do recurso.

**E há um defeito a resolver ANTES de ligar:** `documento` recebe
`self.signature` (um PNG) enquanto `documento_hash` recebe o SHA-256 de
um PDF renderizado na hora. São artefatos diferentes, e o PDF nem fica
guardado — a página de comprovante imprimiria uma impressão digital que
ninguém consegue conferir. Os dois precisam sair do MESMO arquivo.

**O que o nativo guarda:** `signature`, `signed_by`, `signed_on`. Quem e
quando.

**O que falta, e é o que sustenta numa disputa:**

* **IP** — de onde a assinatura partiu. Não identifica sozinho, mas
  corrobora: assinatura de outro estado num contrato que o cliente jura
  nunca ter visto pede explicação;
* **hash do documento** — prova que o PDF assinado é o que está
  guardado. Sem ele, o arquivo pode ser trocado depois e ninguém sabe;
* **trilha imutável** — o log que não se edita.

Nada disso muda a experiência de quem assina. É registro que passa a
existir.
"""
import hashlib
import logging

from odoo import _, models

from ..isolamento import gz_sign_isolado

_logger = logging.getLogger(__name__)


class SaleOrder(models.Model):
    """Registra a trilha quando o cliente assina pelo portal."""

    _inherit = "sale.order"

    def _gz_sign_hash_documento(self):
        """SHA-256 do PDF da cotação no momento da assinatura.

        Gerado na hora e não guardado antes: a cotação pode mudar até o
        cliente assinar, e congelar um hash de versão anterior daria
        falso alarme em toda alteração legítima.

        O que este hash prova é o que foi assinado — que é o que
        importa.
        """
        self.ensure_one()
        # Falha ao gerar o PDF não pode impedir a assinatura, que é o ato principal. O log
        # fica sem hash e registra o motivo. FN6: `gz_sign_isolado` — erro de banco ao montar o
        # relatório desfaz só ele (antes, abortava a transação do aceite); concorrência sobe.
        with gz_sign_isolado(self.env.cr, _logger,
                             "GZ Sign: não foi possível calcular o hash da cotação %s",
                             self.id, nivel=logging.INFO):
            relatorio = self.env.ref(
                "sale.action_report_saleorder", raise_if_not_found=False)
            if not relatorio:
                return ""
            conteudo, _tipo = relatorio.sudo()._render_qweb_pdf(
                "sale.report_saleorder", res_ids=self.ids)
            return hashlib.sha256(conteudo).hexdigest()
        return ""

    def _gz_sign_registrar_nativa(self, ip=None):
        """Cria a trilha a partir da assinatura nativa.

        Chamado pelo controller do portal, DEPOIS de o Odoo ter gravado
        a assinatura. Se algo aqui falhar, a assinatura permanece — a
        trilha é acréscimo, não pré-requisito.
        """
        self.ensure_one()
        Request = self.env["gz.sign.request"].sudo()

        # Um pedido por assinatura, não por cotação: se o cliente
        # assinar de novo depois de uma revisão, são dois atos
        # distintos e ambos precisam ficar registrados.
        pedido = Request.create({
            "name": _("Portal %s") % (self.name or self.id),
            "assunto": _("Assinatura pelo portal — %s") % (self.name or ""),
            "documento": self.signature or b"",
            "documento_nome": "assinatura.png",
            "documento_hash": self._gz_sign_hash_documento(),
            "res_model": self._name,
            "res_id": self.id,
            "company_id": self.company_id.id,
            "state": "assinado",
            "signatario_ids": [(0, 0, {
                "partner_id": self.partner_id.id,
                "nome": self.signed_by or self.partner_id.name or "",
                "email": self.partner_id.email or "",
                "documento": self.partner_id.vat or "",
                "papel": _("Cliente"),
                "state": "assinado",
                "assinatura": self.signature or False,
                "data_assinatura": self.signed_on,
                "ip_assinatura": ip or "",
            })],
        })
        pedido._gz_log(
            "assinado",
            signatario=pedido.signatario_ids[:1],
            ip=ip,
            notas=_("Assinatura pela tela nativa do portal. "
                    "Documento: %s") % (
                        pedido.documento_hash or _("hash não calculado")))
        return pedido


class AccountMove(models.Model):
    """A fatura NÃO ganha botão próprio de assinatura.

    Herda apenas o campo de acompanhamento, para que a fatura gerada a
    partir de um pedido assinado mostre a trilha daquele pedido — sem
    oferecer um segundo caminho para assinar.
    """

    _inherit = "account.move"

    def action_gz_sign_ver_origem(self):
        """Abre a trilha da cotação que originou esta fatura."""
        _logger.warning("método marcado para remoção chamado: %s.%s por uid %s", self._name, "action_gz_sign_ver_origem", self.env.uid)
        self.ensure_one()
        pedidos = self.line_ids.sale_line_ids.order_id
        if not pedidos:
            return False
        return {
            "type": "ir.actions.act_window",
            "name": _("Assinaturas"),
            "res_model": "gz.sign.request",
            "domain": [("res_model", "=", "sale.order"),
                       ("res_id", "in", pedidos.ids)],
            "view_mode": "list,form",
            "target": "current",
        }

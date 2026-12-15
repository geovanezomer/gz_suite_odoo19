# -*- coding: utf-8 -*-
"""Assinatura sobre QUALQUER registro, sem herança e sem dependência.

O PROBLEMA QUE ISTO RESOLVE (07/09/2026)
========================================
O `gz.sign.mixin` é a forma confortável de tornar um modelo assinável:
herda, sobrescreve dois métodos, ganha botão e badge. Mas herdar exige
que o módulo do modelo alvo **dependa do gz_sign** — ou que exista um
módulo-ponte só para fazer o `_inherit` (foi o caso do
`gz_clinica_sign`, eliminado nesta data).

Para a clínica isso não serve. A clínica é o módulo que precisa poder
ficar de fora: nem toda empresa é clínica, mas toda empresa assina
contrato. Amarrar os dois em qualquer direção estava errado —
`gz_sign` dependendo de `gz_clinica` impedia assinar contrato sem
clínica; `gz_clinica` dependendo de `gz_sign` cria amarra onde não
precisa haver.

A SAÍDA
=======
O pedido de assinatura já é genérico: `gz.sign.request` guarda
`res_model` e `res_id`, e nunca precisou saber que modelo é aquele. O
que amarrava era só a herança.

Este serviço faz o mesmo trabalho do mixin **por fora**: recebe
qualquer registro, procura os quatro ganchos com `hasattr` e usa
padrões quando não encontra. O modelo alvo não herda nada, não importa
nada e não declara dependência — define os métodos como métodos
comuns. Sem o `gz_sign` instalado, são código morto inofensivo; com
ele, o documento assina com trilha completa.

Quem já usa o mixin (hr.employee) continua igual: o mixin passou a
delegar para cá, então existe um caminho só, não dois.
"""
import base64
import logging

from odoo import _, api, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class GzSignServico(models.AbstractModel):
    """API em Python para os outros módulos — NÃO é RPC.

    Os três métodos públicos recebem um REGISTRO (recordset), que o RPC não sabe mandar, e o
    `gz_situacao` lê os pedidos em `sudo`. `@api.private` nos três (varredura de RPC da
    auditoria de 16/10/2026): o `call_kw` do Odoo 19 não confere acesso. Quem chama é código
    Python (mixin, contratos, clínica) — e esse continua chamando igual."""

    _name = "gz.sign.servico"
    _description = "Assinatura de qualquer registro"

    @api.private
    @api.model
    def gz_preparar(self, registro):
        """Cria o pedido de assinatura para `registro`, em RASCUNHO.

        Nasce em rascunho de propósito: alguém confere signatários e
        documento antes de os links irem para fora. Link enviado por
        engano não se desfaz.

        Os quatro ganchos são OPCIONAIS. O modelo que os define refina
        o comportamento; o que não define usa o padrão:

          _gz_sign_signatarios() -> [{nome, partner_id, email, ...}]
              Sem o gancho, tenta o parceiro do registro
              (partner_id / paciente_id / employee_id.work_contact_id).
          _gz_sign_documento()   -> (bytes, nome)
              Sem o gancho, procura um campo binário de anexo comum.
          _gz_sign_assunto()     -> str
          _gz_sign_concluido(pedido)
              Chamado quando todos assinam. Sem o gancho, nada muda —
              assinar não altera o estado de um documento sem que
              alguém tenha decidido isso.
        """
        registro.ensure_one()
        conteudo, nome_arquivo = self._documento(registro)
        if not conteudo:
            raise UserError(_(
                "Não há documento para assinar.\n\n"
                "Gere ou anexe o PDF antes de pedir a assinatura."))
        signatarios = self._signatarios(registro)
        if not signatarios:
            raise UserError(_(
                "Não foi possível identificar quem assina este "
                "documento. Confira se o contato está preenchido."))
        pedido = self.env["gz.sign.request"].create({
            "documento": base64.b64encode(conteudo),
            "documento_nome": nome_arquivo or "documento.pdf",
            "assunto": self._assunto(registro),
            "res_model": registro._name,
            "res_id": registro.id,
            # FE2 (E1-2): a empresa DO DOCUMENTO, nunca a ativa quando a origem diz qual é.
            "company_id": self._gz_empresa_da_origem(registro).id,
            "signatario_ids": [(0, 0, d) for d in signatarios],
            # A origem pode pedir ordem sequencial (ex.: contrato com
            # testemunhas). Sem o gancho, todos assinam juntos.
            "ordem_assinatura": registro._gz_sign_ordem()
            if hasattr(registro, "_gz_sign_ordem") else "paralela",
        })
        # FE3 (E2-1): nasceu do fluxo da origem — é o pedido DELA (só ele conclui, recusa ou
        # cancela o documento). A marca é do servidor: o `create` como o usuário não a aceita.
        if not pedido.gz_pela_origem:
            pedido.sudo().write({"gz_pela_origem": True})
        return pedido

    @api.model
    def _gz_empresa_da_origem(self, registro, ativa=True):
        """A empresa do documento de origem: o gancho opcional `_gz_sign_empresa()` do registro
        (ex.: o vínculo do convênio responde com a "Filial que atende"); sem ele, o `company_id`
        do registro; sem os dois, a empresa ativa (`ativa=True`) ou nenhuma (`ativa=False`, a
        conferência do selo).

        FE2 (19/10/2026, E1-2): o aceite antigo do vínculo (`gz_clinica`, sem `company_id`) criava
        o pedido na empresa ATIVA e selava o termo de um convênio da MFU com o certificado da
        FOR."""
        empresa = self.env["res.company"]
        if hasattr(registro, "_gz_sign_empresa"):
            empresa = registro._gz_sign_empresa() or empresa
        if not empresa and "company_id" in registro._fields and \
                registro._fields["company_id"].comodel_name == "res.company":
            empresa = registro.company_id
        if not empresa and ativa:
            empresa = self.env.company
        return empresa[:1]

    @api.private
    @api.model
    def gz_abrir(self, registro):
        """Ação que cria o pedido e abre a tela para conferência."""
        pedido = self.gz_preparar(registro)
        return {
            "type": "ir.actions.act_window",
            "name": _("Pedido de assinatura"),
            "res_model": "gz.sign.request",
            "res_id": pedido.id,
            "view_mode": "form",
            "target": "current",
        }

    @api.private
    @api.model
    def gz_situacao(self, registro):
        """Estado da assinatura deste registro, sem herdar nada.

        Devolve uma das chaves do `gz_sign_state` do mixin, para que
        badge e filtro fiquem iguais em todo o portfólio.
        """
        registro.ensure_one()
        pedidos = self.env["gz.sign.request"].sudo().search([
            ("res_model", "=", registro._name),
            ("res_id", "=", registro.id),
        ], order="id desc")
        if not pedidos:
            return "nenhum"
        # O mais recente manda: refazer um pedido depois de recusa é o
        # fluxo normal, e o badge tem de mostrar a tentativa vigente.
        return pedidos[0].state

    # A CONCLUSÃO NÃO PASSA POR AQUI de propósito: o
    # `gz.sign.request` já chama `_gz_sign_concluido` no registro de
    # origem com `hasattr`, ou seja, já funciona para modelo sem
    # mixin. Repetir aqui criaria um segundo caminho para a mesma
    # coisa — que é o defeito que este arquivo existe para corrigir.

    # ── Ganchos com padrão ────────────────────────────────────────────

    def _signatarios(self, registro):
        gancho = getattr(registro, "_gz_sign_signatarios", None)
        if gancho:
            try:
                return gancho()
            except NotImplementedError:
                # O mixin levanta isto quando o modelo herdou e não
                # implementou. Cair no padrão é melhor que estourar:
                # o operador vê o contato sugerido e corrige na tela
                # do pedido, que está em rascunho justamente para isso.
                pass
        # Padrão: o parceiro mais óbvio do registro.
        for campo in ("partner_id", "paciente_id", "work_contact_id"):
            parceiro = registro._fields.get(campo) and registro[campo]
            if parceiro and parceiro._name == "res.partner":
                return [{
                    "partner_id": parceiro.id,
                    "nome": parceiro.name,
                    "email": parceiro.email or "",
                    "telefone": parceiro.phone or "",
                    "documento": parceiro.vat or "",
                }]
        return []

    def _documento(self, registro):
        gancho = getattr(registro, "_gz_sign_documento", None)
        if gancho:
            conteudo, nome = gancho()
            if conteudo:
                return conteudo, nome
        # Padrão: campo binário de anexo, se houver.
        for campo, campo_nome in (("arquivo", "arquivo_nome"),
                                  ("documento", "documento_nome")):
            if campo in registro._fields and registro[campo]:
                return (base64.b64decode(registro[campo]),
                        registro._fields.get(campo_nome)
                        and registro[campo_nome] or "documento.pdf")
        return None, None

    def _assunto(self, registro):
        gancho = getattr(registro, "_gz_sign_assunto", None)
        if gancho:
            return gancho()
        return _("Assinatura: %s") % registro.display_name

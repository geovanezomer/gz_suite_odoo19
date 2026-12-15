# -*- coding: utf-8 -*-
"""Onda 2 · O2E (C9, D8): o "tirar dependente" do PORTAL DO ASSOCIADO vira o termo de exclusão.

**C9 (ENG-2, SEG-8).** O portal (`/my/dependentes/<id>/desvincular`, `gz_clinica`) gravava
`ativo=False` em `sudo`: o dependente saía sem termo assinado e sem o lembrete "avise a
cooperativa", e a luz seguia cobrando. Agora o `gz_clinica` só PEDE
(`res.partner.gz_portal_pedir_exclusao`, autorização pela família do parceiro da sessão), e aqui o
pedido vira o MESMO termo de exclusão que a recepção gera em "Exclusão ou cancelamento" (FR14,
`gz.recepcao.saida._gz_criar_do_titular`): `gz_rc_saida = "exclusao"`, na unidade do convênio, na
lista "Esperando o papel assinado" da área. O dependente sai quando o titular assina (o efeito de
sempre: evento "exclusao", quarentena e trocas contam dali) e a área mostra o lembrete "avise a
cooperativa" até o "Já avisei". As travas são as do balcão: um termo aberto por titular, o
dependente com multa ou permanência própria não sai por aqui (vai à recepção/gestor).

Unidade sem a Gestão de Contratos ligada (ou convênio sem filial): ninguém veria o termo na área —
fica a solicitação do `gz_clinica` ("Tirar dependente"), que também não tira ninguém.

**D8 (depende do advogado).** `gz_rc_portal_exclusao_eletronica` (por UNIDADE, nasce desligada nas
cinco): ligada, o termo pedido no portal vai ao titular pelo link de assinatura (gz_sign: WhatsApp
ou e-mail, com as travas de envio de sempre — contato trocado há menos de 7 dias, mensagens
suspensas) e ele assina a distância. Desligada: assina em papel, na recepção (como no balcão). O
CANCELAMENTO do titular não passa por aqui e continua presencial (a chave global da FR14 não muda).
"""
import logging
from datetime import date

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .saida import ESTADOS_A_ASSINAR

_logger = logging.getLogger(__name__)

#: o motivo gravado no termo (a ficha da área e o relatório de exclusões mostram)
MOTIVO_PORTAL = "Pedido do titular pelo portal"
#: Obra 2811 (F4.3, ENG-8; dono: Q8): a chave D8 é DORMENTE (desligada nas cinco) e tem data de
#: decisão. Depende do parecer do advogado (J5): até a data, ligar com o OK dele, ou o ramo do
#: celular sai em três tempos. Passada a data desligada, o teste de guarda (`test_2811_s_d3`) fica
#: vermelho.
PORTAL_EXCLUSAO_DECIDIR_ATE = date(2026, 12, 28)


class ResCompanyPortalExclusao(models.Model):
    _inherit = "res.company"

    gz_rc_portal_exclusao_eletronica = fields.Boolean(
        "Tirar dependente pelo portal: assinatura no celular", default=False,
        help="DEPENDE DE PARECER JURÍDICO (D8): não ligue sem o OK do advogado. Desligada (o "
             "padrão): quando o titular pede no portal a saída de um dependente, o termo de "
             "exclusão fica esperando a assinatura em papel, na recepção desta unidade. Ligada: o "
             "termo vai ao titular pelo link de assinatura (WhatsApp ou e-mail) e o dependente "
             "sai quando ele assinar no celular. O cancelamento do titular continua só "
             "presencial. Cada mudança fica registrada.")

    def write(self, vals):
        if "gz_rc_portal_exclusao_eletronica" not in vals:
            return super().write(vals)
        antes = {c.id: c.gz_rc_portal_exclusao_eletronica for c in self}
        resultado = super().write(vals)
        Log = self.env["gz.recepcao.log"]
        for empresa in self:
            if antes[empresa.id] != empresa.gz_rc_portal_exclusao_eletronica:
                # Quem mudou, quando, em qual unidade e para qual valor
                Log._gz_registrar("mudou_portal_exclusao_eletronica", empresa=empresa,
                                  campo=_("ligada") if empresa.gz_rc_portal_exclusao_eletronica
                                  else _("desligada"))
        return resultado


class ResConfigSettingsPortalExclusao(models.TransientModel):
    _inherit = "res.config.settings"

    gz_rc_portal_exclusao_eletronica = fields.Boolean(
        related="company_id.gz_rc_portal_exclusao_eletronica", readonly=False)


class GzContratoPortalExclusao(models.Model):
    _inherit = "gz.contrato"

    gz_rc_saida_portal = fields.Boolean(
        "Pedido pelo titular no portal", readonly=True, copy=False,
        help="O termo de exclusão nasceu do pedido do titular no portal do associado (não da "
             "recepção). Gravado só pelo sistema.")

    def _gz_efeito_exclusao(self):
        termo = self.sudo()
        portal = termo.gz_rc_saida_portal and termo.gz_rc_saida == "exclusao"
        saem = termo.dependente_vinculo_ids.filtered("ativo") if portal \
            else termo.dependente_vinculo_ids.browse()
        resultado = super()._gz_efeito_exclusao()
        if portal:
            # os pontos da indicação de quem ESTE termo tirou voltam (na saída, não no pedido)
            saiu = saem.filtered(lambda v: not v.ativo).paciente_id
            if saiu and termo.vinculo_id:
                termo.vinculo_id.paciente_id._gz_portal_estornar_indicacoes(saiu)
        return resultado


class GzRecepcaoSaidaPortal(models.AbstractModel):
    _inherit = "gz.recepcao.saida"

    @api.model
    def _gz_pedido_do_portal(self, unidade, parceiro, dependente):
        """O termo de exclusão do pedido do titular `parceiro` no portal, para o vínculo
        `dependente` (já conferido como desta família pelo `gz_clinica`; conferido de novo aqui).
        Devolve "papel", "link" ou "ja_pedido"; recusa com `UserError` (a frase vai à tela)."""
        dependente = dependente.sudo()
        titular = dependente._gz_vinculo_titular_da_familia()
        if not titular or not titular.ativo or titular.paciente_id != parceiro.sudo() \
                or dependente.titular_id != parceiro.sudo() or not dependente.ativo:
            raise UserError(_("Esta pessoa não está entre os seus dependentes."))
        nome_unidade = unidade._gz_adesao_nome_unidade() or unidade.name or ""
        Editar = self.env["gz.recepcao.editar"]
        # a mesma trava do balcão: o pedido do portal e a recepcionista ao mesmo tempo → um espera
        # e encontra o termo do outro
        Editar._gz_travar_vinculo(titular)
        aberto = self._gz_aberto(unidade, vinculo=titular)
        if aberto:
            if aberto.gz_rc_saida == "exclusao" and dependente in aberto.dependente_vinculo_ids:
                return "ja_pedido"
            raise UserError(_(
                "Já há um termo da sua família esperando a sua assinatura. Assine esse termo (ou "
                "fale com a recepção da %s) antes de pedir outra saída.") % nome_unidade)
        bloqueio = Editar._gz_bloqueio_exclusao(dependente)
        if bloqueio:
            raise UserError(_(
                "A saída de %(n)s não pode ser pedida pelo portal: %(m)s. Fale com a recepção da "
                "%(u)s.") % {"n": dependente.paciente_id.name or "", "m": bloqueio,
                             "u": nome_unidade})
        achado = {"vinculo": titular, "tipo": "exclusao",
                  "dependentes": [{"id": dependente.id, "nome": dependente.paciente_id.name or "",
                                   "bloqueio": ""}]}
        termo = self._gz_criar_do_titular(unidade, achado, MOTIVO_PORTAL, [dependente.id])
        termo = termo.sudo()
        termo.write({"gz_rc_saida_portal": True})
        termo.action_gerar_documento()
        enviado = False
        if unidade.gz_rc_portal_exclusao_eletronica:
            # D8: o link de assinatura (as travas de envio de sempre; recusado, fica o papel)
            termo._gz_termo_enviar_agora()
            termo.invalidate_recordset()
            enviado = termo.estado == "em_assinatura" and not termo.envio_erro
        self._gz_nota(termo, _(
            "Termo %(t)s gerado pelo pedido do titular no portal (saída de %(d)s). %(como)s") % {
            "t": termo.name, "d": dependente.paciente_id.name or "",
            "como": _("Enviado ao titular para assinar no celular.") if enviado else _(
                "Para imprimir e assinar em papel, na unidade.")})
        _logger.info("GZ portal: termo de exclusão %s pedido no portal (%s).", termo.name,
                     "link" if enviado else "papel")
        return "link" if enviado else "papel"


class ResPartnerPortalExclusao(models.Model):
    _inherit = "res.partner"

    @api.private
    def _gz_portal_exclusao_registrar(self, vinculo):
        unidade = vinculo.sudo().convenio_id.convenio_company_id
        if not unidade or not unidade.gz_rc_ligada:
            # ninguém veria o termo na área: fica a solicitação do gz_clinica
            return super()._gz_portal_exclusao_registrar(vinculo)
        return self.env["gz.recepcao.saida"].sudo()._gz_pedido_do_portal(unidade, self, vinculo)

    @api.private
    def _gz_portal_exclusoes_pendentes(self):
        pendentes = super()._gz_portal_exclusoes_pendentes()
        termos = self.env["gz.contrato"].sudo().search([
            ("gz_rc_saida", "=", "exclusao"), ("estado", "in", ESTADOS_A_ASSINAR),
            ("vinculo_id.paciente_id", "=", self.id)])
        return pendentes | termos.dependente_vinculo_ids.filtered("ativo").paciente_id

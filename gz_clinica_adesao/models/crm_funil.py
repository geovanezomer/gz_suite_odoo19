# -*- coding: utf-8 -*-
"""O funil do autoatendimento no CRM (02/10/2026).

Cada solicitação ganha um lead que ANDA SOZINHO pelos estágios a cada passo
da pessoa — para a equipe ver ao vivo quem ficou parado e ajudar. O lead
nasce quando o celular é confirmado (antes disso não há a quem ajudar).
Os estágios padrão do CRM ficam intocados; o "Novo Lead" continua sendo de
onde caem os contatos do formulário do site.

Vendedor (A12, 15/10/2026): o lead nasce com o vendedor da UNIDADE do pedido
(`res.company.gz_adesao_crm_user_id`); em branco, sem vendedor, como antes.

Onda c1 (FC3, 17/10/2026; auditoria funcional 1710b, M7): o pedido na conferência que ainda
espera ASSINATURA (termo recusado ou vencido, termo novo a assinar) fica no estágio "Assinatura",
não em "Em conferência" — o comercial vê quem está parado na assinatura. O pedido encerrado vira
lead PERDIDO com motivo (`crm.lost.reason`): parou no preenchimento, não assinou o termo, ou
encerrado/recusado pela equipe (o texto da equipe continua no chatter do lead).

FD1 (entrega 1710d, 17/10/2026; a aba "Contratos parados" como extensão do CRM):

* **CRM em dia.** O estágio do lead depende do `estado` do pedido E do termo (alerta de recusado ou
  vencido, termo a assinar), mas só a troca de `estado` (e dos dados do cadastro) movia o lead: o
  alerta que some depois da assinatura, o termo complementar cancelado pela equipe ou o termo novo
  deixavam o lead no estágio de antes. Agora `termo_alerta`, `contrato_id` e `termo_ids` também
  movem (`adesao._GZ_CAMPOS_CRM`), e a troca de estado de um termo (`termo_hooks.write`) sincroniza
  os pedidos dele no fim. A migração da 19.0.5.12.0 põe em dia os leads dos pedidos abertos.
* **Notas do CRM preservadas.** A descrição do lead ("Notas") é gravada só quando o lead nasce:
  antes, cada mudança de estágio a reescrevia e apagava o que o vendedor anotou ali.
* `_gz_crm_etapa_dominios`: o MESMO critério de `_gz_crm_etapa`, em domínio (a faixa do gargalo
  conta e filtra no banco, sem ler as fotos); `_gz_crm_estagios_pre_assinatura`: os estágios do
  CRM até a assinatura, na ordem do funil (os leads que a aba mostra)."""
import logging

from odoo import _, api, fields, models
from odoo.fields import Domain

from .adesao import TERMO_FORA

_logger = logging.getLogger(__name__)

#: estágio -> xmlid. Os padrões do Odoo (crm.stage_lead3 e _lead4) são os
#: renomeados "Assinatura Contrato" e "Ganho" desta base.
ESTAGIOS = {
    "celular": "gz_clinica_adesao.crm_estagio_celular",
    "dados": "gz_clinica_adesao.crm_estagio_dados",
    "documentos": "gz_clinica_adesao.crm_estagio_documentos",
    "assinatura": "crm.stage_lead3",
    # FM2 (2110a): assinou primeiro, as fotos vêm depois — o cadastro assinado que ainda não tem
    # os documentos espera por eles (e aparece em "Contratos parados").
    "assinado_docs": "gz_clinica_adesao.crm_estagio_assinado_docs",
    "conferencia": "gz_clinica_adesao.crm_estagio_conferencia",
    "aprovada": "crm.stage_lead4",
}

#: motivo de perda do lead do pedido encerrado (data/rotinas_dados.xml)
MOTIVOS_PERDA = {
    "preenchimento": "gz_clinica_adesao.crm_perda_preenchimento",
    "assinatura": "gz_clinica_adesao.crm_perda_assinatura",
    "equipe": "gz_clinica_adesao.crm_perda_equipe",
}
#: termo que já não pede assinatura
_TERMO_SEM_ASSINAR = ("assinado",) + TERMO_FORA


class CrmLeadAdesao(models.Model):
    _inherit = "crm.lead"

    #: FD1: os pedidos do autoatendimento deste lead — o lead de um pedido é mostrado pelo PEDIDO na
    #: aba dos parados (nunca duas linhas da mesma família). Sem coluna: o inverso de `lead_id`.
    #: FD2 (D1-4): só do administrador — quem lê o lead sem ler o autoatendimento (o vendedor do CRM)
    #: não quebra o `read()`/`search_read()` sem lista de campos; o domínio da aba roda em `sudo`.
    gz_adesao_ids = fields.One2many(
        "gz.clinica.adesao", "lead_id", "Pedidos do autoatendimento", readonly=True,
        groups="base.group_system",
        help="Os pedidos do autoatendimento ligados a este lead.")

    # ── V4-ADESAO, ENG-05 (conselho V3): o telefone da oportunidade de titular ──
    # O CRM do Odoo 19 copia o telefone e o e-mail do lead para o contato ligado
    # (`crm.lead._inverse_phone` / `_inverse_email_from`, `addons/crm/models/crm_lead.py`), e o
    # contato de titular só muda pelo "Atualizar contato" (a trava do núcleo,
    # `res.partner._gz_contato_conferir_trava`): o vendedor, que não abre o "Atualizar contato",
    # levava erro e não salvava a oportunidade. Agora a oportunidade guarda o número dela e o
    # cadastro não muda. Só a direção lead → contato (`force_void=False`: a gravação e a faixa
    # "o contato será atualizado" do formulário); o contato → lead (`force_void=True`, o cálculo
    # quando o cadastro muda ou o vendedor escolhe o contato) segue como no Odoo.
    def _get_partner_phone_update(self, force_void=True):
        atualiza = super()._get_partner_phone_update(force_void=force_void)
        if atualiza and not force_void and self.partner_id._gz_contato_protegido():
            return False
        return atualiza

    def _get_partner_email_update(self, force_void=True):
        atualiza = super()._get_partner_email_update(force_void=force_void)
        if atualiza and not force_void and self.partner_id._gz_contato_protegido():
            return False
        return atualiza


class GzClinicaAdesaoCrm(models.Model):
    _inherit = "gz.clinica.adesao"

    lead_id = fields.Many2one("crm.lead", "Oportunidade no CRM", readonly=True, copy=False,
                              index="btree_not_null")

    def _gz_crm_etapa(self):
        """Em que estágio do funil a solicitação está."""
        self.ensure_one()
        if self.estado == "identificada":
            if self.tipo != "cadastro":
                return "celular"
            if self.foto_conta or self.foto_documento or self.documentos_pendentes:
                return "documentos"
            return "dados" if self.t_nome else "celular"
        if self.estado == "pendente" and self._gz_crm_falta_assinar():
            return "assinatura"
        if self.estado == "pendente" and self._gz_crm_falta_documento():
            return "assinado_docs"
        return {"aguardando_assinatura": "assinatura", "pendente": "conferencia",
                "concluida": "aprovada"}.get(self.estado)

    @api.model
    def _gz_crm_etapa_dominios(self):
        """{etapa: domínio}: o MESMO critério de `_gz_crm_etapa` (e de `_gz_crm_falta_assinar`), em
        domínio — a faixa do gargalo da página dos termos conta e filtra no banco, e a etapa de
        cada linha sai sem ler as fotos (campos em anexo). Um pedido cai em no máximo uma etapa;
        "identificando" e "cancelada" em nenhuma."""
        sem_fotos = Domain.AND([Domain("foto_conta", "=", False),
                                Domain("foto_documento", "=", False),
                                Domain("documentos_pendentes", "=", False)])
        preenchendo = Domain("estado", "=", "identificada")
        cadastro = Domain("tipo", "=", "cadastro")
        a_assinar = [("estado", "not in", _TERMO_SEM_ASSINAR)]
        falta_assinar = Domain.OR([Domain("termo_alerta", "!=", False),
                                   Domain("contrato_id", "any", a_assinar),
                                   Domain("termo_ids", "any", a_assinar)])
        pendente = Domain("estado", "=", "pendente")
        falta_documento = self._gz_crm_dominio_falta_documento()
        return {
            "celular": preenchendo & (~cadastro | (sem_fotos & Domain("t_nome", "=", False))),
            "documentos": preenchendo & cadastro & ~sem_fotos,
            "dados": preenchendo & cadastro & sem_fotos & Domain("t_nome", "!=", False),
            "assinatura": Domain("estado", "=", "aguardando_assinatura") | (pendente & falta_assinar),
            "assinado_docs": pendente & ~falta_assinar & falta_documento,
            "conferencia": pendente & ~falta_assinar & ~falta_documento,
            "aprovada": Domain("estado", "=", "concluida"),
        }

    @api.model
    def _gz_crm_estagios_pre_assinatura(self):
        """Os estágios do CRM ANTES da assinatura, na ordem do funil (`crm.stage._order`): até E
        INCLUINDO o estágio da assinatura (`_gz_crm_estagio("assinatura")`), sem os de ganho. O
        estágio novo que o dono criar antes da assinatura entra sozinho; depois dela, não.

        Sem estágio de assinatura encontrável (o de `_gz_crm_estagio` cai no "Em conferência"):
        os que não são de ganho ANTES do "Em conferência". Sem nenhum dos dois: vazio — a aba não
        mostra lead nenhum (falha fechada)."""
        Estagio = self.env["crm.stage"].sudo()
        todos = Estagio.search([])
        conferencia = self.env.ref(ESTAGIOS["conferencia"], raise_if_not_found=False)
        assinatura = self.browse()._gz_crm_estagio("assinatura")
        if assinatura and assinatura != conferencia and assinatura in todos:
            corte = todos[:list(todos).index(assinatura) + 1]
        elif conferencia and conferencia in todos:
            corte = todos[:list(todos).index(conferencia)]
        else:
            return Estagio
        return corte.filtered(lambda estagio: not estagio.is_won)

    def _gz_crm_falta_documento(self):
        """FM2: o cadastro novo, com tudo assinado, ainda sem os documentos (os exigidos pela
        unidade, `_gz_fotos_exigidas`, ou o que a equipe pediu)."""
        self.ensure_one()
        return self.tipo == "cadastro" and bool(
            self._gz_fotos_faltando() or self.documentos_pendentes)

    @api.model
    def _gz_crm_dominio_falta_documento(self):
        """O MESMO critério de `_gz_crm_falta_documento`, em domínio (sem ler as fotos): a selfie
        só onde a unidade do pedido a pede; o verso só com RG."""
        fotos = Domain.OR([
            Domain("foto_conta", "=", False), Domain("foto_documento", "=", False),
            Domain("tipo_documento", "=", "rg") & Domain("foto_documento_verso", "=", False),
            Domain("company_id.gz_adesao_pedir_selfie", "=", True)
            & Domain("foto_selfie", "=", False)])
        return Domain("tipo", "=", "cadastro") & (Domain("documentos_pendentes", "=", True) | fotos)

    def _gz_crm_falta_assinar(self):
        """Na conferência, mas ainda sem a assinatura: termo recusado ou vencido, ou um termo a
        assinar (termo novo, alteração)."""
        self.ensure_one()
        return bool(self.termo_alerta) or bool(self._gz_termos().filtered(
            lambda c: c.estado not in _TERMO_SEM_ASSINAR))

    def _gz_crm_motivo_perda(self):
        """O `crm.lost.reason` do pedido encerrado: o que veio no contexto de quem encerrou
        (`gz_crm_perda`) ou o que o pedido mostra — nunca enviado = parou no preenchimento; termo
        recusado/vencido = não assinou; o resto, a equipe encerrou."""
        self.ensure_one()
        chave = self.env.context.get("gz_crm_perda")
        if chave not in MOTIVOS_PERDA:
            if not (self.primeiro_envio_em or self.enviada_em):
                chave = "preenchimento"
            elif self.termo_alerta:
                chave = "assinatura"
            else:
                chave = "equipe"
        return self.env.ref(MOTIVOS_PERDA[chave], raise_if_not_found=False)

    def _gz_crm_estagio(self, etapa):
        """O estágio da etapa. Os padrões do CRM (renomeados nesta base) são
        achados pelo identificador; se tiverem sido excluídos, pelo papel:
        o estágio de GANHO, ou um com "assinatura" no nome."""
        estagio = self.env.ref(ESTAGIOS[etapa], raise_if_not_found=False)
        if estagio:
            return estagio
        Estagio = self.env["crm.stage"].sudo()
        if etapa == "aprovada":
            return Estagio.search([("is_won", "=", True)], order="sequence", limit=1)
        if etapa == "assinatura":
            return (Estagio.search([("name", "ilike", "assinatura")], limit=1)
                    or self.env.ref("gz_clinica_adesao.crm_estagio_conferencia", raise_if_not_found=False))
        return Estagio

    def _gz_crm_vendedor(self):
        """O vendedor do lead novo: o da unidade do pedido (A12). Só um usuário interno ativo que
        entra na empresa do lead — o CRM recusa vendedor de outra empresa, e o lead não pode
        deixar de nascer por isso: sem ele, o lead nasce sem vendedor e fica o aviso no log."""
        self.ensure_one()
        vendedor = self._gz_empresa().gz_adesao_crm_user_id.sudo()
        if not vendedor:
            return vendedor
        if not vendedor.active or vendedor.share or (
                self.company_id and self.company_id not in vendedor.company_ids):
            _logger.warning("Autoatendimento: o vendedor %s não atende a unidade %s; o lead de %s "
                            "nasce sem vendedor", vendedor.login, self.company_id.name, self.name)
            return vendedor.browse()
        return vendedor

    def _gz_crm_sincronizar(self):
        """Cria ou move o lead. Nunca derruba o autoatendimento.

        O que está pendente na transação é do PEDIDO, não do CRM: vai ao banco antes do
        savepoint, fora do `except` (INTA2, 16/10/2026). Duas requisições no mesmo pedido (as fotos
        do cadastro salvam cada uma na hora, `titular_parcial`) dão conflito de concorrência nessa
        gravação; ele tem de subir para o Odoo repetir a requisição inteira
        (`odoo.service.model.retrying`). Engolido aqui, como antes, a transação ficava abortada e a
        requisição caía com erro 500 ("current transaction is aborted")."""
        self.env.flush_all()
        for rec in self.sudo():
            try:
                with self.env.cr.savepoint():
                    rec._gz_crm_aplicar()
            except Exception:  # noqa: BLE001
                _logger.exception("Autoatendimento: CRM de %s não sincronizou", rec.name)

    def _gz_crm_aplicar(self):
        self.ensure_one()
        Lead = self.env["crm.lead"].sudo().with_context(active_test=False)
        if self.estado == "cancelada":
            if self.lead_id and self.lead_id.active:
                motivo = self._gz_crm_motivo_perda()
                self.lead_id.action_set_lost(**({"lost_reason_id": motivo.id} if motivo else {}))
                self.lead_id.message_post(body=_("Solicitação cancelada: %s") % (
                    self.motivo_pendencia or _("sem motivo registrado")))
            return
        etapa = self._gz_crm_etapa()
        if not etapa:
            return
        estagio = self._gz_crm_estagio(etapa)
        if not estagio:
            return
        nome_pessoa = self.t_nome or self.titular_id.name or _("(nome ainda não informado)")
        convenio = self.convenio_id.name or ""
        valores = {
            "name": _("Autoatendimento · %(t)s · %(p)s") % {
                "t": _("Cadastro") if self.tipo == "cadastro" else _("Dependentes"), "p": nome_pessoa},
            "contact_name": nome_pessoa,
            "phone": self._gz_celular_formatado() or self.titular_id.phone or False,
            "email_from": self.t_email or self.titular_id.email or False,
            "stage_id": estagio.id,
            "description": _("Solicitação %(n)s do autoatendimento · convênio %(c)s.") % {
                "n": self.name, "c": convenio},
        }
        # O lead só se LIGA ao contato na aprovação (02/10/2026, a bateria
        # pegou): o CRM copia o telefone e o e-mail do lead para o contato
        # ligado (crm.lead._inverse_phone). Ligado antes, o celular de quem só
        # provou um número — um impostor que soubesse o CPF — ia parar no
        # cadastro REAL do paciente antes de qualquer conferência. Até a
        # aprovação, nome e celular ficam só como texto no lead.
        if self.estado == "concluida" and self.titular_id:
            # Ligado agora, com o telefone e o e-mail DO CADASTRO — mesmo vazios: o CRM copia o
            # do lead para o contato ligado (`crm.lead._inverse_phone/_inverse_email_from`), e o
            # contato de titular só muda pelo "Atualizar contato" (obra 0811, a trava do núcleo).
            # A aprovação põe no cadastro só o contato PROVADO (`_gz_celular_na_aprovacao`); o
            # que não foi provado fica no pedido, nunca no cadastro pelo lead.
            valores.update({"partner_id": self.titular_id.id,
                            "phone": self.titular_id.phone or False,
                            "email_from": self.titular_id.email or False})
        if not self.lead_id:
            valores.update({"type": "opportunity", "company_id": self.company_id.id or False,
                            "user_id": self._gz_crm_vendedor().id or False})
            self.lead_id = Lead.create(valores)
            # 20/11 (dono): "nunca mais um lead vá para Nenhum" — sem origem (a de anúncio, quando
            # vem, fica), "Comercial"; a recepção troca para "Recepção" depois (gz_portal_recepcao).
            if not self.lead_id.source_id:
                self.lead_id.source_id = Lead._gz_origem_comercial()
        elif self.lead_id.stage_id != estagio or self.lead_id.contact_name != nome_pessoa:
            # FD1: as "Notas" do lead (`description`) só nascem com ele — o que o vendedor escreveu
            # ali não é apagado a cada mudança de estágio.
            valores.pop("description")
            self.lead_id.write(valores)

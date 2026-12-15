# -*- coding: utf-8 -*-
"""A 2ª via de um termo ao associado: o link PRÓPRIO da cópia (obra 0811, lote N2b; revisão do
lote, Importante 5 — decisão do coordenador de 09/11/2026; PRD §5-A5, BUG-05).

O momento `segunda_via` (fila, à PESSOA) leva `{link_termo}`: um link desta cópia, montado NO
ENVIO, que serve o documento que prova a assinatura — o PDF final da assinatura eletrônica OU o
termo em papel anexado (`gz.contrato._gz_documento_final`) —, também depois dos 30 dias do link do
signatário no gz_sign (que só serve o PDF até lá).

* a cópia NASCE inativa, com o texto da mensagem, e só vale quando o WhatsApp aceita o envio
  (`_gz_ativar`, chamado pela fila): uma tentativa que falha não deixa link válido que ninguém
  recebeu (re-revisão, Out-of-Scope). Vale 30 dias a partir desse envio;
* o token (256 bits) nunca fica gravado: só a impressão SHA-256 (`gz_base.gz_hash_token`, campo
  do administrador), e nem no log de requisição (`log_tokens`, no `__init__` do módulo);
* revogável, na próxima requisição (re-revisão, Importante 3): a troca de contato e o "Número
  errado" do celular do cadastro derrubam as cópias da pessoa; o "Não pediu esta cópia" da
  recepção chama `_gz_revogar_da_pessoa` (o R-FAM, na ficha da família);
* a rota (`/adesao/copia/<token>`, `controllers/main.py`) responde com `Cache-Control: no-store`
  e `Referrer-Policy: no-referrer`; token inválido, inativo, vencido, revogado, termo sem o
  documento ou o teto da hora: a MESMA página neutra (não diz se o link existiu); pré-visualização
  de link (robô do WhatsApp, e-mail, antivírus): a página neutra, sem o documento e sem registro;
* cada abertura fica registrada (`gz.clinica.adesao.copia.acesso`: quando, o resultado, o IP e o
  navegador) — registro que não se altera; apagado só pelo expurgo, depois de 12 meses (o prazo do
  `gz.termo.link.log`); teto de `ABERTURAS_HORA` aberturas por cópia por hora (re-revisão, Menor 6);
* a cópia vai só a quem é parte do termo (`gz.contrato._gz_adesao_e_parte`): o PDF traz os dados
  da família inteira.
"""
import secrets
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.gz_base.models.gz_token import gz_hash_token
from odoo.addons.gz_clinica.models.gz_marcas import MARCA, gz_marca

#: o link da cópia vale por 30 dias a partir do envio (PRD §5-A5: "O link vale por 30 dias:")
COPIA_DIAS = 30
#: o tamanho do token em claro que a rota aceita procurar (o `token_urlsafe(32)` tem 43)
TOKEN_MIN, TOKEN_MAX = 20, 100
#: teto de aberturas da MESMA cópia em uma hora (o arquivo inteiro a cada abertura)
ABERTURAS_HORA = 10
#: o prazo de guarda do registro de aberturas (e da cópia, depois de vencida): 12 meses
GUARDA_DIAS = 365
#: a marca do expurgo por prazo de guarda (a mesma do `gz.termo.link.log`)
MARCA_EXPURGO = "gz_expurgo_retencao"
RESULTADOS = [("aberto", "Documento aberto"), ("vencido", "Link vencido"),
              ("revogada", "Cópia revogada"), ("sem_documento", "Termo sem o documento"),
              ("limite", "Teto da hora")]


class GzClinicaAdesaoCopia(models.Model):
    _name = "gz.clinica.adesao.copia"
    _description = "Cópia de termo enviada ao associado (2ª via)"
    _order = "id desc"

    contrato_id = fields.Many2one("gz.contrato", "Termo", required=True, readonly=True,
                                  index=True, ondelete="cascade")
    partner_id = fields.Many2one("res.partner", "Para quem", required=True, readonly=True,
                                 index=True, ondelete="cascade")
    company_id = fields.Many2one("res.company", "Unidade", required=True, readonly=True)
    envio_id = fields.Many2one("gz.clinica.adesao.envio", "Mensagem", readonly=True,
                               index="btree_not_null", ondelete="set null")
    token_hash = fields.Char(required=True, readonly=True, index=True, copy=False,
                             groups="base.group_system")
    ativa = fields.Boolean(
        readonly=True, copy=False,
        help="A mensagem com o link saiu (o WhatsApp aceitou): só então o link abre.")
    expira_em = fields.Datetime("Vale até", required=True, readonly=True)
    revogada_em = fields.Datetime("Revogada em", readonly=True, copy=False)
    revogada_motivo = fields.Char("Motivo da revogação", readonly=True, copy=False)
    revogada_por_id = fields.Many2one("res.users", "Revogada por", readonly=True, copy=False)
    acesso_ids = fields.One2many("gz.clinica.adesao.copia.acesso", "copia_id", "Aberturas",
                                 readonly=True)

    @api.model
    def _gz_criar(self, contrato, pessoa, empresa, envio=None):
        """A cópia nova de `contrato` para `pessoa` (na `empresa`), INATIVA até o envio sair
        (`_gz_ativar`): devolve o link, com o token em claro — que não fica gravado. Só o servidor
        chama, ao montar o texto da mensagem (`envio`)."""
        token = secrets.token_urlsafe(32)
        self.sudo().create({
            "contrato_id": contrato.id, "partner_id": pessoa.id, "company_id": empresa.id,
            "envio_id": envio.id if envio else False, "token_hash": gz_hash_token(token),
            "expira_em": fields.Datetime.now() + timedelta(days=COPIA_DIAS)})
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        return "%s/adesao/copia/%s" % (base, token)

    @api.model
    def _gz_ativar(self, envio):
        """O WhatsApp aceitou a mensagem `envio`: a cópia montada para ela (a mais nova ainda
        inativa) passa a valer, 30 dias a partir de agora. Devolve a cópia (ou vazio)."""
        copia = self.sudo().search([("envio_id", "=", envio.id), ("ativa", "=", False),
                                    ("revogada_em", "=", False)], order="id desc", limit=1)
        if copia:
            copia.write({"ativa": True,
                         "expira_em": fields.Datetime.now() + timedelta(days=COPIA_DIAS)})
        return copia

    @api.model
    def _gz_revogar_da_pessoa(self, pessoa, motivo, contrato=None, autor=None):
        """Os links de cópia ainda válidos de `pessoa` (só os de `contrato`, se vier) deixam de
        abrir na próxima requisição — o "Não pediu esta cópia" da recepção (o R-FAM chama, com
        `autor`), a troca de contato e o "Número errado" do celular do cadastro. `motivo`: texto
        curto, sem dado pessoal. Devolve quantas caíram."""
        agora = fields.Datetime.now()
        dominio = [("partner_id", "in", pessoa.ids), ("revogada_em", "=", False),
                   ("expira_em", ">", agora)]
        if contrato:
            dominio.append(("contrato_id", "in", contrato.ids))
        copias = self.sudo().search(dominio)
        if copias:
            copias.write({"revogada_em": agora, "revogada_motivo": (motivo or "")[:200],
                          "revogada_por_id": autor.id if autor else False})
        return len(copias)

    @api.model
    def _gz_por_token(self, token):
        """A cópia deste token (em qualquer situação), ou vazio."""
        if not isinstance(token, str) or not TOKEN_MIN <= len(token) <= TOKEN_MAX:
            return self.browse()
        return self.sudo().search([("token_hash", "=", gz_hash_token(token))], limit=1)

    def _gz_abrir(self, ip="", navegador=""):
        """O documento desta cópia (`{"conteudo", "nome", "mimetype", "meio"}`, o de
        `_gz_documento_final`) — ou {}: inativa (a mensagem não saiu; sem registro), revogada,
        vencida, no teto da hora ou o termo sem o documento. Registra a abertura (o teto, uma vez
        por hora)."""
        self.ensure_one()
        copia = self.sudo()
        if not copia.ativa:
            return {}
        agora = fields.Datetime.now()
        documento = {}
        Acesso = self.env["gz.clinica.adesao.copia.acesso"].sudo()
        if copia.revogada_em:
            resultado = "revogada"
        elif copia.expira_em < agora:
            resultado = "vencido"
        elif Acesso.search_count([("copia_id", "=", copia.id), ("resultado", "=", "aberto"),
                                  ("create_date", ">=", agora - timedelta(hours=1))]) \
                >= ABERTURAS_HORA:
            if Acesso.search_count([("copia_id", "=", copia.id), ("resultado", "=", "limite"),
                                    ("create_date", ">=", agora - timedelta(hours=1))]):
                return {}
            resultado = "limite"
        else:
            documento = copia.contrato_id._gz_documento_final()
            resultado = "aberto" if documento else "sem_documento"
        Acesso.create({"copia_id": copia.id, "resultado": resultado, "ip": (ip or "")[:45],
                       "navegador": (navegador or "")[:200]})
        return documento

    @api.model
    def _gz_expurgar(self, limite=2000):
        """O prazo de guarda (12 meses): saem as aberturas registradas há mais tempo e as cópias
        vencidas (ou revogadas) há mais tempo — com o que restar delas. Chamado pela rotina diária
        do autoatendimento (`_cron_expirar`)."""
        corte = fields.Datetime.now() - timedelta(days=GUARDA_DIAS)
        Acesso = self.env["gz.clinica.adesao.copia.acesso"].sudo().with_context(
            **{MARCA_EXPURGO: MARCA})
        Acesso.search([("create_date", "<", corte)], limit=limite).unlink()
        # a cópia sai só quando a ÚLTIMA abertura dela também passou do prazo (re-revisão 2,
        # quebra 2): uma tentativa recente num link velho fica os 12 meses dela
        velhas = self.sudo().search(["|", ("expira_em", "<", corte), ("revogada_em", "<", corte)],
                                    limit=limite)
        velhas.invalidate_recordset(["acesso_ids"])
        velhas.filtered(lambda c: not c.acesso_ids).unlink()
        return True


class GzClinicaAdesaoCopiaAcesso(models.Model):
    _name = "gz.clinica.adesao.copia.acesso"
    _description = "Abertura do link de uma cópia de termo"
    _order = "id desc"

    copia_id = fields.Many2one("gz.clinica.adesao.copia", "Cópia", required=True, readonly=True,
                               index=True, ondelete="cascade")
    resultado = fields.Selection(RESULTADOS, required=True, readonly=True)
    ip = fields.Char("IP", size=45, readonly=True, help="remote_addr (com proxy_mode).")
    navegador = fields.Char(size=200, readonly=True)

    def write(self, vals):
        raise UserError(self.env._("O registro de abertura da cópia não pode ser alterado."))

    def unlink(self):
        """Só o expurgo por prazo de guarda apaga (a marca do servidor), e só o que passou dele —
        a do registro de acesso aos termos assinados (`gz.termo.link.log`)."""
        if not gz_marca(self.env, MARCA_EXPURGO):
            raise UserError(self.env._("O registro de abertura da cópia não pode ser excluído."))
        corte = fields.Datetime.now() - timedelta(days=GUARDA_DIAS)
        for acesso in self.sudo():
            if acesso.create_date and acesso.create_date >= corte:
                raise UserError(self.env._(
                    "O registro de abertura da cópia ainda está no prazo de guarda e não pode ser "
                    "excluído."))
        return super().unlink()


class GzContratoCopia(models.Model):
    _inherit = "gz.contrato"

    def _gz_adesao_e_parte(self, pessoa):
        """`pessoa` é parte deste termo (contratante, interveniente ou testemunha — não a
        empresa) ou assinou pelo gz_sign? A cópia vai só a ela (o PDF tem os dados da família)."""
        self.ensure_one()
        termo = self.sudo()
        if not pessoa:
            return False
        if termo.parte_ids.filtered(lambda p: p.partner_id == pessoa and p.papel != "contratada"):
            return True
        return bool(termo.request_id.signatario_ids.filtered(
            lambda s: s.partner_id == pessoa and s.state == "assinado"))

# -*- coding: utf-8 -*-
"""Convite pessoal: o link que abre DIRETO no formulário dos dependentes.

Para quem JÁ é associado, cidade + CPF + código é atrito puro: a Convsul
já sabe quem ele é. O link chega no celular do cadastro — a mesma prova
que o código dá —, então abre o formulário já identificado.

* aleatório (192 bits), guardado só como hash;
* vale por N dias (configurável na unidade) e é de USO ÚNICO: depois de
  enviado o formulário, não serve mais;
* só para o titular a quem foi gerado.
Vencido ou usado, a página cai no fluxo normal — ninguém fica sem caminho.

Nasce em três lugares: a variável {link_dependentes} das campanhas do
Whats MKT, o botão "Enviar link de inclusão" na ficha, e a recuperação de
quem parou no meio do formulário.

Upgrade do autoatendimento (AD2C, 15/10/2026): o botão da ficha usa o texto
do momento "convite" da unidade do convênio (Mensagens ao associado), o
formatador único (`gz_adesao_formatar`) e o rodapé de captação ("responda
SAIR"); sai na hora, com a finalidade padrão ("geral": respeita o opt-out).
O texto antigo da empresa (`gz_adesao_texto_convite`) ficou obsoleto.
"""
import hashlib
import hmac
import secrets
from datetime import timedelta

from odoo import api, fields, models

from odoo.addons.gz_base.models.gz_extensao import gz_despacho


class GzClinicaAdesaoConvite(models.Model):
    _name = "gz.clinica.adesao.convite"
    _description = "Convite pessoal para incluir dependentes"
    _order = "id desc"
    _rec_name = "titular_id"

    titular_id = fields.Many2one("res.partner", "Titular", required=True, index=True, readonly=True)
    vinculo_id = fields.Many2one("gz.clinica.paciente.convenio", readonly=True)
    convenio_id = fields.Many2one("res.partner", "Convênio", readonly=True)
    company_id = fields.Many2one("res.company", readonly=True)
    token_hash = fields.Char(readonly=True, index=True, groups="base.group_system")
    expira_em = fields.Datetime("Vale até", readonly=True)
    usado_em = fields.Datetime("Usado em", readonly=True)
    aberto_em = fields.Datetime("Aberto em", readonly=True)
    adesao_id = fields.Many2one("gz.clinica.adesao", "Solicitação", readonly=True)
    origem = fields.Selection([("campanha", "Campanha do Whats MKT"), ("ficha", "Botão na ficha"),
                               ("recuperacao", "Recuperação (parou no meio)"), ("outro", "Outro")],
                              default="outro", readonly=True, index=True)

    @api.model
    def _gz_hash(self, token):
        segredo = self.env["ir.config_parameter"].sudo().get_param("database.secret", "")
        return hmac.new(segredo.encode(), ("convite:%s" % token).encode(), hashlib.sha256).hexdigest()

    @api.model
    def _gz_criar(self, vinculo, origem="outro", adesao=None):
        """Cria o convite e devolve (convite, link). O link só existe aqui."""
        vinculo = vinculo.sudo()
        convenio = vinculo.convenio_id
        empresa = convenio.convenio_company_id or self.env.company
        dias = empresa.gz_adesao_convite_dias or 7
        token = secrets.token_urlsafe(24)
        convite = self.sudo().create({
            "titular_id": vinculo.paciente_id.id, "vinculo_id": vinculo.id,
            "convenio_id": convenio.id, "company_id": empresa.id,
            "token_hash": self._gz_hash(token), "origem": origem,
            "expira_em": fields.Datetime.now() + timedelta(days=dias),
            "adesao_id": adesao.id if adesao else False,
        })
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        return convite, "%s/adesao/k/%s" % (base, token)

    @api.model
    def _gz_achar(self, token):
        """O convite válido deste token, ou vazio (vencido, usado, inexistente)."""
        if not token or len(token) > 100:
            return self.browse()
        convite = self.sudo().search([("token_hash", "=", self._gz_hash(token))], limit=1)
        if not convite or convite.usado_em or convite.expira_em < fields.Datetime.now():
            return self.browse()
        if not convite.vinculo_id.ativo or not convite.convenio_id.gz_adesao_ativo:
            return self.browse()
        return convite

    @api.model
    def _cron_limpar(self):
        """Convites vencidos há mais de 60 dias não servem para nada."""
        self.sudo().search([("expira_em", "<", fields.Datetime.now() - timedelta(days=60))],
                           limit=2000).unlink()
        return True


class ResPartnerConvite(models.Model):
    _inherit = "res.partner"

    def _gz_adesao_vinculo_titular(self):
        """O vínculo de titular ativo num convênio COM autoatendimento."""
        self.ensure_one()
        return self.env["gz.clinica.paciente.convenio"].sudo().search([
            ("paciente_id", "=", self.id), ("tipo_titularidade", "=", "titular"),
            ("ativo", "=", True), ("convenio_id.gz_adesao_ativo", "=", True)], limit=1)

    def _gz_adesao_variaveis(self, texto, origem="outro"):
        """As variáveis do autoatendimento para este contato — usadas nas
        campanhas, no botão da ficha e na recuperação. Só gera o link se o
        texto o usa."""
        self.ensure_one()
        vinculo = self._gz_adesao_vinculo_titular()
        convenio = vinculo.convenio_id
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        valores = {
            "nome": (self.name or "").split()[0].title() if self.name else "",
            "convenio": convenio._gz_adesao_nome_publico() if convenio else "",
            "cidade": convenio.gz_adesao_cidade_id.display_name if convenio else "",
            "valor_dependente": self._gz_adesao_valor(convenio) if convenio else "",
            "link_dependentes": "%s/adesao" % base,
        }
        if "{link_dependentes}" in (texto or "") and vinculo:
            _convite, valores["link_dependentes"] = self.env["gz.clinica.adesao.convite"]._gz_criar(
                vinculo, origem=origem)
        return valores

    def _gz_adesao_valor(self, convenio):
        valor = convenio.valor_dependente or 0.0
        if not valor:
            return ""
        return "R$ %s" % ("{:,.2f}".format(valor).replace(",", "X").replace(".", ",").replace("X", "."))


class ResPartnerBotaoConvite(models.Model):
    _inherit = "res.partner"

    def _gz_adesao_texto_convite(self, empresa):
        """O convite da ficha (AD2C, 15/10/2026): o texto do momento "convite" DA UNIDADE do
        convênio (Mensagens ao associado; vazio = o padrão), pelo formatador único, e o rodapé de
        CAPTAÇÃO (a linha de SAIR), nunca o do processo. Sem pedido, as variáveis do pedido
        ficam vazias; o link pessoal só nasce se o texto o usa."""
        self.ensure_one()
        # Import na chamada: `mensagens` vem depois deste arquivo em models/__init__.py, e a ordem
        # de definição das classes de modelo não pode mudar.
        from .mensagens import FINALIDADE_GERAL, VARIAVEIS_COMUNS, _limpar, gz_adesao_formatar
        modelo = empresa._gz_adesao_mensagem("convite")["texto_whatsapp"] or "{link_dependentes}"
        recepcao = empresa._gz_adesao_recepcao()
        valores = dict.fromkeys(VARIAVEIS_COMUNS, "")
        valores.update(unidade=recepcao["nome"], whatsapp_recepcao=recepcao["numero"]
                       or self.env._("pelo telefone da unidade"))
        valores.update(self._gz_adesao_variaveis(modelo, origem="ficha"))
        return _limpar(gz_adesao_formatar(modelo, valores)) + empresa._gz_adesao_rodape(
            FINALIDADE_GERAL)

    def action_gz_enviar_link_inclusao(self):
        """Botão na ficha: manda ao titular o link pessoal pelo WhatsApp — na hora (a recepção
        espera o resultado), fora da fila, e como captação: quem respondeu SAIR não recebe."""
        from odoo.exceptions import AccessError, UserError
        from odoo.addons.whatsapp_mkt.models.wl_provider import send_text_safe
        from .conferencia import GRUPOS_EQUIPE
        self.ensure_one()
        # INTA4 (16/10/2026, item A.1): é botão da equipe, mas `call_kw`/`call_button` não conferem
        # nada — a secretária (ou qualquer interno) chamava por RPC num titular de outra unidade e
        # o WhatsApp saía. Antes de qualquer leitura em `sudo` ou envio: recepção, gestor ou
        # administrador, com a unidade do convênio entre as empresas ativas.
        if not self.env.su and not self.env.user.has_groups(",".join(GRUPOS_EQUIPE)):
            raise AccessError(self.env._(
                "Só a recepção, o gestor ou o administrador enviam o link de inclusão."))
        self.check_access("read")
        vinculo = self._gz_adesao_vinculo_titular()
        if not vinculo:
            raise UserError(self.env._("%s não é titular de um convênio com autoatendimento ligado.")
                            % self.name)
        empresa = vinculo.convenio_id.convenio_company_id or self.env.company
        if not self.env.su and empresa not in self.env.companies:
            raise AccessError(self.env._(
                "O convênio de %s é de outra unidade: marque a unidade dele no seletor de empresas "
                "para enviar o link.", self.name))
        from odoo.addons.whatsapp_mkt.models.wl_conexao import numero_sem_whatsapp, telefone_fixo
        if not self.sudo()._gz_recebe_mensagens():
            # Obra 0811 (BUG-08): falecimento informado — nada vai a esta pessoa.
            raise UserError(self.env._("As mensagens para %s estão suspensas: o convite não foi "
                                       "enviado.", self.name))
        if not self.phone:
            raise UserError(self.env._("%s não tem celular no cadastro.") % self.name)
        if self.sudo()._gz_adesao_numero_errado():
            # Obra 0811 (item 13): o celular do cadastro foi marcado como errado pela recepção.
            raise UserError(self.env._(
                "O celular do cadastro de %s foi marcado como errado: atualize o contato antes de "
                "mandar o convite.", self.name))
        if telefone_fixo(self.phone):
            # Fixo não tem WhatsApp (M10, onda c1): nada a tentar de novo.
            raise UserError(self.env._(
                "O telefone do cadastro de %s é fixo, sem WhatsApp: ligue para combinar e atualize "
                "o celular no cadastro.", self.name))
        if not empresa._gz_adesao_mensagem("convite")["ativo"]:
            raise UserError(self.env._(
                "O convite está desligado em Mensagens ao associado da unidade %s: nada foi "
                "enviado.", empresa._gz_adesao_nome_unidade()))
        # 1710c (N4 da reauditoria c1): o CPF dele tem pedido aberto de OUTRO titular (o
        # pré-cadastro feito com este CPF). O link abriria só a situação desse pedido, e não o
        # formulário: a recepção resolve aquele pedido antes de mandar o convite.
        Adesao = self.env["gz.clinica.adesao"].sudo()
        bloqueio = Adesao._gz_convite_bloqueio(self)
        if bloqueio and not Adesao._gz_trocas_a_superar(self.vat, self.phone) & bloqueio:
            raise UserError(self.env._(
                "Já há um pedido aberto com o CPF de %(n)s: %(p)s (%(t)s, %(s)s). O link abriria "
                "esse pedido, e não um novo: abra-o em Autoatendimento e aprove ou encerre antes "
                "de mandar o convite.", n=self.name, p=bloqueio.name,
                t=bloqueio._gz_rotulo_pedido(),
                s=dict(bloqueio._fields["estado"].selection).get(bloqueio.estado, "")))
        texto = self._gz_adesao_texto_convite(empresa)
        # FW1: o botão da ficha é envio MANUAL (sai no modo restrito; continua captação: o opt-out
        # barra, e o teto vale).
        resultado = send_text_safe(self.env, self.phone, texto, source="gz_clinica_adesao_convite",
                                   manual=True)
        status = (resultado or {}).get("status")
        enviado = status == "sent"
        if enviado:
            self.message_post(body=self.env._("Link de inclusão de dependentes enviado pelo WhatsApp."))
            mensagem = self.env._("O convite foi para o WhatsApp de %s.", self.name)
        elif status == "opted_out":
            # Convite é captação: quem respondeu SAIR não recebe (D4).
            mensagem = self.env._("%s pediu para não receber divulgação (SAIR): o convite não foi "
                                  "enviado. Ofereça a inclusão pela recepção.", self.name)
        elif numero_sem_whatsapp(resultado):
            # M10 (onda c1): o número não tem WhatsApp — "tente de novo" não adianta.
            mensagem = self.env._("Este número não tem WhatsApp (%(n)s, do cadastro de %(p)s): "
                                  "ligue para a pessoa e atualize o celular no cadastro.",
                                  n=self.phone, p=self.name)
        elif status == "rate_limited":
            mensagem = self.env._("Muitas mensagens saindo agora pelo WhatsApp da clínica. Tente "
                                  "de novo em alguns minutos.")
        elif status == "skipped_test":
            mensagem = self.env._("O WhatsApp está em modo de teste, sem o número de teste: nada "
                                  "foi enviado.")
        else:
            mensagem = self.env._("O WhatsApp da clínica não conseguiu enviar agora (pode estar "
                                  "desconectado). Tente de novo em alguns minutos; se continuar, "
                                  "confira a conexão no Whats MKT.")
        return {"type": "ir.actions.client", "tag": "display_notification", "params": {
            "type": "success" if enviado else "warning",
            "title": self.env._("Link enviado") if enviado else self.env._("Não enviado"),
            "message": mensagem}}


class ResPartnerPortalAdesao(models.Model):
    """Q58 (correção 1 da obra 0512): a solicitação de convênio feita no portal leva ao MESMO
    fluxo do site (o endereço da adesão do convênio). A inclusão de dependentes pelo portal já
    era o fluxo do site (`controllers/portal.py`)."""
    _inherit = "res.partner"

    @gz_despacho
    def _gz_portal_link_adesao(self, convenio):
        convenio = convenio.sudo()
        if not convenio or convenio not in self.env["res.partner"]._gz_adesao_convenios():
            return ""
        base = self.env["ir.config_parameter"].sudo().get_param("web.base.url", "").rstrip("/")
        return "%s/adesao/%s" % (base, convenio.gz_adesao_slug or convenio.id)

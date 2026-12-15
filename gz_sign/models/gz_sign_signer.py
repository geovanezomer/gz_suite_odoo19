# -*- coding: utf-8 -*-
"""Signatário: um por pessoa, com token próprio.

**Por que um token por pessoa e não um por documento.** Com link único,
quem o recebe assina por todos — e não há como provar quem foi. O token
por signatário é o que liga o ato a uma pessoa.

O token é guardado como HASH, não em claro. Mesmo padrão do token de
sessão do paciente: vazamento do banco não entrega a capacidade de
assinar por ninguém.
"""
import logging
import secrets
from datetime import datetime, time, timedelta

import pytz

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..isolamento import gz_sign_isolado

_logger = logging.getLogger(__name__)

#: Obra 0811 — a frase da PÁGINA pública para quem não pode assinar pelo link agora (a pessoa com as
#: mensagens suspensas): neutra, não diz por quê. Uma constante só (a ponte da clínica a usa também).
TEXTO_LINK_SUSPENSO = "Este documento não pode ser assinado pelo link agora. Fale com a unidade."
#: … e o motivo para a EQUIPE (trilha), sem dado da pessoa.
TEXTO_SUSPENSO_EQUIPE = "Mensagens suspensas para esta pessoa."
#: o motivo para a equipe quando a origem segura o link e não diz por quê
TEXTO_ORIGEM_SEGURA = "O documento de origem não libera a assinatura pelo link agora."
#: o reenvio que falhou na troca do contato (o erro vai ao registro do servidor)
TEXTO_REENVIO_FALHOU = ("O link novo não saiu depois da troca do contato (erro no envio; detalhes "
                        "no registro do servidor). Use \"Reenviar link\".")


def timezone_para_utc(registro, momento):
    """Converte um datetime LOCAL para UTC, que é como o Odoo grava.

    Função de módulo e não método: é conversão pura, não depende de
    recordset, e assim pode ser testada sozinha.

    A timezone vem do usuário e cai para a da empresa, e daí para
    America/Sao_Paulo — que é onde a clínica opera. Sem o último degrau,
    um cron sem usuário calcularia em UTC e o defeito voltaria pela
    porta dos fundos.
    """
    nome_tz = (registro.env.user.tz
               or registro.env.company.partner_id.tz
               or "America/Sao_Paulo")
    try:
        fuso = pytz.timezone(nome_tz)
    except pytz.UnknownTimeZoneError:  # pragma: no cover
        fuso = pytz.timezone("America/Sao_Paulo")
    return fuso.localize(momento).astimezone(pytz.utc).replace(tzinfo=None)


class GzSignSigner(models.Model):
    _name = "gz.sign.signer"
    _description = "Signatário"
    # Sem isto o Odoo exibia "gz.sign.signer,3" onde mostrasse o registro
    # — inclusive no cabeçalho do e-mail do link (23/09/2026).
    _rec_name = "nome"
    _order = "sequence, id"

    request_id = fields.Many2one(
        "gz.sign.request", string="Pedido", required=True,
        ondelete="cascade", index=True)
    sequence = fields.Integer(string="Ordem", default=10)

    partner_id = fields.Many2one("res.partner", string="Contato")
    nome = fields.Char(string="Nome", required=True)
    documento = fields.Char(
        string="CPF/CNPJ",
        help="Conferido na tela de assinatura quando preenchido. É o "
             "que impede alguém que recebeu o link por engano de "
             "assinar no lugar do titular.")
    email = fields.Char(string="E-mail")
    telefone = fields.Char(string="Telefone")
    papel = fields.Char(
        string="Papel",
        help="Contratante, testemunha, responsável legal...")

    funcao = fields.Selection([
        ("assinar", "Assinar"), ("aprovar", "Aprovar"),
        ("testemunha", "Testemunha"), ("copia", "Só receber cópia"),
    ], string="Função", default="assinar", required=True,
        help="Só receber cópia: não assina; recebe o documento final "
             "quando todos concluírem.")
    link_enviado_em = fields.Datetime(readonly=True, copy=False,
                                      help="Último envio do link.")
    lembretes_enviados = fields.Integer(readonly=True, copy=False,
                                        help="Lembretes desde o último envio.")
    documento_percorrido = fields.Boolean(
        string="Leu até o fim", readonly=True, copy=False,
        help="Percorreu o documento até a última página antes de assinar.")
    anexo_ids = fields.Many2many(
        "ir.attachment", "gz_sign_signer_anexo_rel", "signer_id",
        "attachment_id", string="Documentos enviados", readonly=True,
        copy=False, help="Documentos solicitados que o signatário enviou.")
    state = fields.Selection([
        ("pendente", "Aguardando"),
        ("visualizado", "Visualizou"),
        ("assinado", "Assinou"),
        ("recusado", "Recusou"),
    ], string="Situação", default="pendente", readonly=True)

    # TOKEN GUARDADO COMO HASH.
    #
    # O valor em claro existe só no instante em que é gerado, para
    # montar o link. Depois disso nem o administrador consegue
    # recuperá-lo — o que é o ponto: quem tem o link é quem recebeu o
    # link.
    token_hash = fields.Char(
        string="Hash do token", readonly=True, copy=False, index=True)
    token_expira = fields.Datetime(string="Link expira em", readonly=True)

    assinatura = fields.Binary(
        string="Assinatura", readonly=True, attachment=True,
        help="Imagem do traço, quando o signatário desenhou.")
    aceite_texto = fields.Char(
        string="Aceite digitado", readonly=True,
        help="Nome digitado como forma de aceite, quando não houve "
             "desenho. Vale o mesmo — o que sustenta é a trilha.")
    data_assinatura = fields.Datetime(readonly=True)
    ip_assinatura = fields.Char(string="IP", readonly=True)
    motivo_recusa = fields.Text(string="Motivo da recusa", readonly=True)

    _token_hash_unico = models.Constraint(
        "unique(token_hash)",
        "Este token já está em uso por outro signatário.",
    )

    #: Evidência do ato: grava-se só pelo fluxo interno (sistema). Pela
    #: tela, API ou importação, marcar alguém como "assinado" ou mexer em
    #: data, IP e imagem fabricaria uma assinatura (auditoria 23/09/2026).
    _GZ_EVIDENCIA = {
        "state", "assinatura", "aceite_texto", "data_assinatura",
        "ip_assinatura", "motivo_recusa", "token_hash", "token_expira",
        "codigo_confirmado", "user_agent", "aberto_em", "documento_aberto",
        # 06/10/2026 — para onde foi o código digitado na assinatura.
        "codigo_enviado_telefone", "codigo_enviado_email",
        "confirmado_telefone", "confirmado_email",
        # FW2 — o resultado de cada canal do código (e-mail e WhatsApp).
        "codigo_canais", "confirmado_canais",
        # Obra 0811 (Q12) — a assinatura nova, com o texto de prova que diz para onde o código foi.
        "prova_envio",
    }
    #: Quem assinou não muda de identidade depois do ato.
    _GZ_IDENTIDADE = {"nome", "documento", "email", "telefone", "partner_id"}

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.is_superuser():
            pedidos = self.env["gz.sign.request"].browse(
                [v.get("request_id") for v in vals_list if v.get("request_id")])
            if pedidos.filtered(lambda p: p.state != "rascunho"):
                raise UserError(_(
                    "Signatários se incluem antes do envio: o documento "
                    "enviado já está congelado com as partes dele."))
        if not self.env.is_superuser() and any(
                v.get("state") not in (None, "pendente") for v in vals_list):
            raise UserError(_(
                "Signatário nasce pendente. O estado muda pelo próprio "
                "processo de assinatura."))
        signatarios = super().create(vals_list)
        if not self.env.is_superuser():
            signatarios._gz_conferir_criados()
        return signatarios

    def _gz_conferir_criados(self):
        """FE3b (19/10/2026, E3-1): o signatário CRIADO, não só o `vals` — o `default_request_id`
        e o `default_state` do contexto (e o `ir.default`) entram depois da conferência acima:
        ele não entra num pedido já enviado e nasce pendente, sem evidência de assinatura."""
        for signatario in self.sudo():
            if signatario.request_id.state != "rascunho":
                raise UserError(_(
                    "Signatários se incluem antes do envio: o documento "
                    "enviado já está congelado com as partes dele."))
            evidencia = [c for c in self._GZ_EVIDENCIA if c != "state" and signatario[c]]
            if signatario.state != "pendente" or evidencia:
                raise UserError(_(
                    "Signatário nasce pendente. O estado muda pelo próprio "
                    "processo de assinatura."))

    def write(self, vals):
        if not self.env.is_superuser():
            if self._GZ_EVIDENCIA & set(vals):
                raise UserError(_(
                    "Estado e evidências da assinatura só são gravados pelo "
                    "próprio processo — nunca à mão."))
            if self._GZ_IDENTIDADE & set(vals) and self.filtered(
                    lambda s: s.state == "assinado"):
                raise UserError(_(
                    "Quem já assinou não tem nome, documento ou contato "
                    "alterados: a assinatura é desta pessoa."))
        return super().write(vals)

    @api.constrains("documento")
    def _check_documento(self):
        """CPF/CNPJ válido, pelo MESMO validador do cadastro de contatos.

        `res.partner.check_vat_br` (base_vat, nativo) — confere os dígitos
        verificadores e aceita o CNPJ alfanumérico. Um CPF digitado errado
        aqui travaria o signatário no portal: a conferência do documento
        nunca bateria.
        """
        Parceiro = self.env["res.partner"]
        for signatario in self.filtered("documento"):
            limpo = "".join(ch for ch in signatario.documento.upper()
                            if ch.isalnum())
            if not Parceiro.check_vat_br(limpo):
                raise ValidationError(_(
                    "CPF/CNPJ inválido para %(nome)s: %(doc)s. Confira os "
                    "números — o signatário precisará confirmá-lo para "
                    "assinar.") % {"nome": signatario.nome or "",
                                   "doc": signatario.documento})

    def _gz_travar_e_conferir(self):
        """Trava a linha e diz se o signatário ainda pode se manifestar.

        Dois cliques em "Assinar", ou "Assinar" numa aba e "Recusar" em
        outra, passavam os dois pela validação — cada requisição via o
        signatário pendente. O segundo sobrescrevia data, IP e imagem do
        primeiro, e a trilha ganhava dois atos. A trava serializa; quem
        chega depois encontra o estado já decidido.
        """
        self.env.cr.execute(
            "SELECT id FROM gz_sign_signer WHERE id = %s FOR UPDATE",
            (self.id,))
        self.invalidate_recordset(["state"])
        return self.state not in ("assinado", "recusado")

    def action_gz_reenviar(self):
        """Link novo só para este signatário (ex.: e-mail corrigido).

        Botão: o acesso é conferido ANTES de o link novo sair (a entrega grava o token e manda o
        e-mail/WhatsApp em `sudo`) — o `call_kw` do Odoo 19 não confere acesso aos ids (INTA4,
        16/10/2026, item A.5)."""
        self.check_access("write")
        self.request_id.check_access("write")
        for signatario in self:
            pedido = signatario.request_id
            if pedido.state not in ("enviado", "vencido") or \
                    signatario not in pedido._gz_grupo_da_vez():
                raise UserError(_("%s não está aguardando assinatura.")
                                % signatario.nome)
            if pedido.state == "vencido":
                raise UserError(_("O prazo venceu: ajuste \"Válido até\" e "
                                  "use \"Reenviar link\" no pedido."))
            pedido._gz_entregar_links(signatario, reenvio=True)
        return True

    def unlink(self):
        """Signatário que já se manifestou não se apaga.

        A trilha em `gz.sign.log` sobrevive — ela não tem `cascade` —,
        mas a assinatura em si, o IP, a data e o documento conferido
        moram AQUI. Apagar o signatário depois do ato remove a prova e
        deixa o log apontando para um registro que não existe mais.

        Recusar em vez de arquivar porque `gz.sign.signer` não tem
        `active`: acrescentá-lo mudaria o comportamento do One2many do
        pedido, e o caso legítimo — tirar alguém da lista antes de
        enviar — continua permitido.
        """
        if not self.env.is_superuser() and self.mapped("request_id").filtered(
                lambda p: p.state != "rascunho"):
            raise UserError(_(
                "O documento já foi enviado com estas partes. Para mudar "
                "quem assina, cancele o pedido e crie outro."))
        manifestados = self.filtered(
            lambda s: s.state in ("assinado", "recusado"))
        if manifestados:
            raise UserError(_(
                "Estes signatários já assinaram ou recusaram, e o "
                "registro do ato não pode ser apagado:\n\n%s"
            ) % "\n".join(manifestados.mapped("nome")))
        return super().unlink()

    # ------------------------------------------------------------------
    @api.model
    def _gz_hash(self, token):
        """SHA-256 do token.

        Reaproveita `gz_base.models.gz_token.gz_hash_token` — a MESMA
        função que protege o token de sessão do paciente. Duas
        implementações do mesmo hash divergiriam no dia em que uma
        mudasse, e aí um token gerado por um caminho não seria
        reconhecido pelo outro.

        O import é local e tolerante: sem o `gz_base`, o módulo ainda
        funciona com o hash equivalente. Verificado contra o fonte —
        é FUNÇÃO de módulo, não método de modelo.
        """
        try:
            from odoo.addons.gz_base.models.gz_token import gz_hash_token
            return gz_hash_token(token)
        except ImportError:  # pragma: no cover
            import hashlib
            return hashlib.sha256((token or "").encode()).hexdigest()

    def _gz_gerar_token(self):
        """Gera o token e devolve o valor EM CLARO, uma única vez.

        `token_urlsafe(32)` dá 256 bits de entropia — força bruta não é
        caminho viável, e o link pode circular por WhatsApp sem que a
        adivinhação seja preocupação.
        """
        self.ensure_one()
        token = secrets.token_urlsafe(32)
        vals = {"token_hash": self._gz_hash(token)}
        if self.request_id.validade:
            # FIM DO DIA, na timezone de quem opera.
            #
            # `to_datetime` de um Date dá meia-noite UTC: "válido até
            # 30/08" virava 29/08 21:00 em Brasília, e o signatário
            # perdia o último dia inteiro — justamente quem deixa para
            # o prazo final.
            #
            # A conta é feita sobre o dia seguinte às 00:00 locais menos
            # um segundo, o que evita depender de a timezone ter offset
            # inteiro de horas.
            fim_do_dia = datetime.combine(
                self.request_id.validade, time.max)
            vals["token_expira"] = timezone_para_utc(self, fim_do_dia)
        self.sudo().write(vals)
        return token

    @api.model
    def _gz_por_token(self, token):
        """Encontra o signatário pelo token, ou vazio.

        Busca pelo HASH: o valor em claro nunca esteve no banco.
        """
        if not token:
            return self.browse()
        return self.sudo().search(
            [("token_hash", "=", self._gz_hash(token))], limit=1)

    # ------------------------------------------------------------------
    def _gz_link_valido(self):
        """(pode assinar?, motivo se não)"""
        self.ensure_one()
        pedido = self.request_id
        if pedido.state == "cancelado":
            return False, (_("Este documento foi cancelado: %s")
                           % pedido.motivo_cancelamento) \
                if pedido.motivo_cancelamento else \
                _("Este documento foi cancelado.")
        if pedido.state == "vencido":
            return False, _("O prazo para assinar este documento terminou. "
                            "Peça um novo link a quem o enviou.")
        if self.funcao == "copia":
            return False, _("Você recebe a cópia deste documento quando "
                            "todos concluírem; não é preciso assinar.")
        if pedido.state not in ("enviado",):
            if self.state == "assinado":
                return False, _("Você já assinou este documento.")
            return False, _("Este documento não está aberto para "
                            "assinatura.")
        if self.state == "assinado":
            return False, _("Você já assinou este documento.")
        if self.state == "recusado":
            return False, _("Você recusou este documento.")
        if pedido.ordem_assinatura == "sequencial" and \
                self not in pedido._gz_grupo_da_vez():
            return False, _("Este documento aguarda as assinaturas "
                            "anteriores. Você receberá o link quando for a "
                            "sua vez.")
        if self.token_expira and fields.Datetime.now() > self.token_expira:
            # FM1b: o DIA no fuso da empresa — o fim do dia local, em UTC, já é o dia seguinte.
            return False, _("O prazo para assinar este documento "
                            "terminou em %s.") % pedido.company_id.sudo()._gz_sign_data_local(
                                self.token_expira).strftime("%d/%m/%Y")
        # Obra 0811 (ENG-CONTATO §2.4 e §2.12, BUG-08): a pessoa com as mensagens suspensas, ou a
        # origem que impede a assinatura agora (termo de alto impacto do titular que trocou o
        # contato há menos de 7 dias). Aqui passam a página e a autenticação prévia.
        bloqueio = self._gz_bloqueio()
        if bloqueio:
            return False, bloqueio
        # A CONFERÊNCIA DO HASH vem por último porque é a mais cara — e
        # é a que protege contra o documento ter mudado depois do envio.
        if not pedido._gz_documento_intacto():
            _logger.error(
                "GZ Sign: hash divergente no pedido %s. O documento foi "
                "alterado depois do envio.", pedido.name)
            return False, _(
                "Este documento foi alterado depois de enviado para "
                "assinatura, e por isso não pode ser assinado. Peça um "
                "novo link a quem o enviou.")
        return True, ""

    # ── obra 0811: quem não recebe o link nem assina agora; a troca do contato ──
    def _gz_recebe_mensagens(self):
        """Este signatário pode receber mensagens (link, código, cópia, aviso)? Aqui, sempre: o
        `gz_sign` não conhece a pessoa. A ponte da clínica (`gz_contratos_clinica`) responde pelo
        contato (`res.partner._gz_recebe_mensagens`: falecimento informado, mensagens suspensas).
        Quem envia pergunta antes: `_gz_entregar_links`, `_gz_enviar_conclusao`,
        `_gz_avisar_cancelamento` e, pela página, `_gz_link_valido` (o código só sai por ela)."""
        self.ensure_one()
        return True

    def _gz_bloqueio(self, equipe=False):
        """Por que o link deste signatário não serve agora, ou "".

        Dois motivos, nesta ordem: a pessoa não recebe mensagens (`_gz_recebe_mensagens`) e o
        gancho opcional da origem `_gz_sign_bloqueio(pedido, signatario)` → texto (a ponte da
        clínica: o termo de alto impacto do titular que trocou o contato há menos de 7 dias). Só a
        origem RECONHECIDA (`_gz_origem_reconhecida`): o pedido avulso que só aponta para ela não a
        toca.

        `equipe=False`: o texto da PÁGINA pública (neutro quando a pessoa não recebe mensagens).
        `equipe=True`: o motivo para a EQUIPE (trilha, notas), sem contato nem dado da pessoa — o
        gancho opcional `_gz_sign_bloqueio_equipe(pedido, signatario)` da origem, ou uma frase geral
        quando ela não o tem."""
        self.ensure_one()
        if not self._gz_recebe_mensagens():
            return _(TEXTO_SUSPENSO_EQUIPE) if equipe else _(TEXTO_LINK_SUSPENSO)
        pedido = self.request_id
        origem = pedido._gz_origem_reconhecida()
        if origem is None:
            return ""
        if equipe and hasattr(origem, "_gz_sign_bloqueio_equipe"):
            return origem._gz_sign_bloqueio_equipe(pedido, self) or ""
        if hasattr(origem, "_gz_sign_bloqueio"):
            texto = origem._gz_sign_bloqueio(pedido, self) or ""
            return _(TEXTO_ORIGEM_SEGURA) if texto and equipe else texto
        return ""

    def _gz_trocar_contato(self, telefone=None, email=None, motivo="", reenviar=False,
                           falhas=None):
        """O contato destes signatários mudou (obra 0811, ENG-CONTATO §2.4; SEG-2, item 10): o
        link e o código que foram ao contato antigo deixam de valer e o contato novo entra.
        Devolve quantos signatários trocou.

        * `telefone`/`email`: o contato novo; `None` = esse canal não muda;
        * só quem ainda vai se manifestar — `pendente` ou `visualizado`, num pedido `rascunho`,
          `enviado` ou `vencido`. Quem assinou ou recusou fica como está: o ato é da pessoa, com
          o contato da época (e `write` recusa mudar a identidade de quem assinou);
        * em `sudo` (são evidências do fluxo, `_GZ_EVIDENCIA`): zera o token (`token_hash`,
          `token_expira`), o código (`codigo_hash`, `codigo_validade`, `codigo_enviado_*`,
          `codigo_canais`) e o que ele confirmou (`codigo_confirmado`, `confirmado_*`,
          `prova_envio`) — e a LEITURA feita pelo link antigo (`visualizado` volta a `pendente`;
          `aberto_em`, `documento_aberto`, `documento_percorrido`, `user_agent`), como o
          `action_reabrir`: a assinatura do contato novo não herda o que outra pessoa pode ter
          feito com o link revogado. O que aconteceu com ele fica na trilha imutável
          ("visualizado", "baixado", "codigo"); a autenticação prévia de antes da troca também
          não assina (`_gz_conferir_identidade_autenticada`, pelo ato `contato`);
        * trilha `contato` com os canais que mudaram e o `motivo` — nunca o contato antigo (Q13),
          nem o novo;
        * `reenviar`: link novo, pelo caminho de sempre (`_gz_entregar_links`, que também ouve a
          entrega da origem), a quem está na vez num pedido `enviado` — num savepoint
          (`gz_sign_isolado`): o reenvio que falha não desfaz a troca nem a revogação; fica o ato
          `retido` na trilha e a nota no pedido, e `falhas` (lista, opcional) recebe o pedido. Sem
          reenvio, sai também o `link_enviado_em`: o lembrete diário não manda link a quem ficou
          sem (o termo de alto impacto na espera de 7 dias não é reenviado). Pedido em rascunho
          sai no envio, já com o contato novo; vencido espera o "Reenviar link".
        Privado: só o servidor chama (a ponte da clínica, quando o contato do cadastro muda)."""
        mudancas = {}
        if telefone is not None:
            mudancas["telefone"] = (telefone or "").strip() or False
        if email is not None:
            mudancas["email"] = (email or "").strip() or False
        alvo = self.sudo().filtered(
            lambda s: s.state in ("pendente", "visualizado")
            and s.request_id.state in ("rascunho", "enviado", "vencido"))
        canais = [rotulo for campo, rotulo in (("telefone", _("celular")), ("email", _("e-mail")))
                  if campo in mudancas]
        notas = (_("Contato atualizado (%s): o link e o código enviados antes deixaram de "
                   "valer.") % " e ".join(canais)) if canais else _(
            "O link e o código enviados antes deixaram de valer.")
        if motivo:
            notas = "%s %s" % (notas, motivo)
        for pedido in alvo.request_id:
            signatarios = alvo.filtered(lambda s, p=pedido: s.request_id == p)
            reenvia = reenviar and pedido.state == "enviado"
            vals = dict(mudancas, state="pendente", token_hash=False, token_expira=False,
                        codigo_hash=False, codigo_validade=False, codigo_enviado_telefone=False,
                        codigo_enviado_email=False, codigo_canais=False, codigo_confirmado=False,
                        confirmado_telefone=False, confirmado_email=False,
                        confirmado_canais=False, prova_envio=False, aberto_em=False,
                        documento_aberto=False, documento_percorrido=False, user_agent=False)
            if not reenvia:
                vals["link_enviado_em"] = False
            signatarios.write(vals)
            for signatario in signatarios:
                pedido._gz_log("contato", signatario=signatario, notas=notas)
            da_vez = signatarios & pedido._gz_grupo_da_vez() if reenvia else signatarios.browse()
            if not da_vez:
                continue
            with gz_sign_isolado(self.env.cr, _logger,
                                 "GZ Sign: o link novo não saiu depois da troca do contato no "
                                 "pedido %s", pedido.name) as isolado:
                pedido._gz_entregar_links(da_vez, reenvio=True)
            if isolado.erro is not None:
                for signatario in da_vez:
                    pedido._gz_log("retido", signatario=signatario, notas=_(TEXTO_REENVIO_FALHOU))
                pedido.message_post(body=_(TEXTO_REENVIO_FALHOU), subtype_xmlid="mail.mt_note")
                if falhas is not None:
                    falhas.append(pedido)
        return len(alvo)

    def _gz_documento_assinado_vencido(self):
        """O link de quem JÁ assinou passou do prazo para baixar o documento? (FM1c, 21/10/2026,
        achado M2P-B2 da segurança.) Depois de assinado, `/gz/sign/<token>` e `/documento` serviam
        o termo para sempre — e o link vai pelo WhatsApp, encaminhável. Vale por
        `documento_assinado_dias` (Configurações da Assinatura; padrão 30) contados da assinatura."""
        self.ensure_one()
        if self.state != "assinado" or not self.data_assinatura:
            return False
        dias = self.env["gz.sign.config"].sudo().gz_ler()["documento_assinado_dias"]
        return fields.Datetime.now() > self.data_assinatura + timedelta(days=dias)

    def _gz_registrar_assinatura(self, assinatura=None, aceite=None,
                                 ip=None, documento_conferido=None):
        """Grava a assinatura e fecha o pedido se for o último.

        Devolve False quando outro clique já decidiu (ver
        `_gz_travar_e_conferir`).
        """
        self.ensure_one()
        if not self._gz_travar_e_conferir():
            return False
        self.sudo().write({
            "state": "assinado",
            "assinatura": assinatura or False,
            "aceite_texto": aceite or False,
            "data_assinatura": fields.Datetime.now(),
            "ip_assinatura": ip or "",
        })
        notas = _("Assinou por desenho.") if assinatura else _(
            "Assinou por aceite digitado: %s") % (aceite or "")
        if documento_conferido:
            notas += _(" Documento conferido pelo signatário.")
        # Contexto (23/09/2026): código, navegador, tempo, documento aberto.
        notas += " " + self._gz_contexto_notas()
        self.request_id._gz_log(
            "assinado", signatario=self, notas=notas, ip=ip)
        self.request_id._gz_verificar_todos_assinaram()
        return True

    def _gz_registrar_recusa(self, motivo, ip=None):
        """Recusa também é informação — e precisa de motivo."""
        self.ensure_one()
        if not self._gz_travar_e_conferir():
            return False
        self.sudo().write({
            "state": "recusado",
            "motivo_recusa": motivo or "",
        })
        self.request_id._gz_log(
            "recusado", signatario=self,
            notas=_("Motivo: %s") % (motivo or _("não informado")), ip=ip)
        self.request_id._gz_verificar_todos_assinaram()
        return True

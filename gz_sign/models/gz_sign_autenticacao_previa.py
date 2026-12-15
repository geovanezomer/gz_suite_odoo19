# -*- coding: utf-8 -*-
"""Assinatura com a AUTENTICAÇÃO PRÉVIA (FM1, 21/10/2026, pacote 2110a).

**O pedido do dono.** "O celular confirmado no início vale para a assinatura dentro da mesma
sessão (30 minutos)", "desde que não percamos o valor jurídico da assinatura". No autoatendimento
a pessoa já provou ter o celular no começo (código no WhatsApp); pedir um segundo código na hora
de assinar era a etapa onde mais gente desistia.

**O que este arquivo é.** Uma API DO SERVIDOR, sem tela e sem rota: o módulo do fluxo (o
autoatendimento, `gz_clinica_adesao`) chama

    pedido.sudo()._gz_assinar_por_autenticacao_previa(signatario, evidencia)

com `evidencia` = dict:

* `metodo` — por onde o código chegou: `"codigo_whatsapp"` (só WhatsApp, antes da FW2),
  `"codigo_whatsapp_email"` (o MESMO código aos dois canais, os dois aceitos — FW2) ou
  `"codigo_email"` (o WhatsApp não aceitou: o código chegou só pelo e-mail — FW2);
* `destino_mascarado` — o número que recebeu o código, mascarado ("****9503"; só os 4 últimos
  dígitos são guardados) — obrigatório quando o WhatsApp está no método;
* `email_mascarado` — o e-mail que recebeu o código, mascarado ("m•••@gmail.com") —
  obrigatório quando o e-mail está no método (FW2);
* `canais` — o resultado de cada envio, mascarado ("WhatsApp ****9503: aceito pelo provedor;
  e-mail m•••@gmail.com: aceito pelo servidor de e-mail"), opcional (FW2);
* `autenticado_em` — quando o código foi conferido (UTC, `datetime` ou texto do Odoo);
* `ip`, `user_agent` — de quem assina, nesta requisição;
* `sessao_ref` — referência (hash) da sessão onde o código foi digitado — nunca o token;
* `origem` — o REGISTRO que autenticou (ex.: o pedido do autoatendimento).

Chaves a mais são ignoradas e não vão para lugar nenhum ("sem dados a mais").

**Só o servidor chama.** `@api.private` (e o `_` do nome) barra o `call_kw` e o JSON-2
(`odoo/service/model.py`, `get_public_method`; `odoo/orm/decorators.py`, `api.private`); o
`env.su` é exigido (o caminho de sistema, como as marcas de fluxo da 2010a/1910b); e a
`origem` é um registro — nenhum JSON ou XML-RPC produz um recordset. Nenhuma rota do `gz_sign`
chama este método: a página `/gz/sign/<token>` continua pedindo o código como sempre.

**O que é conferido** (recusa com `UserError`, em palavras):

1. a evidência completa e no formato (método conhecido, 4 dígitos no destino, referência de
   sessão, origem existente);
2. a janela: a confirmação aconteceu há no máximo 30 minutos (e não no futuro);
3. o signatário é DESTE pedido, assina (não é "só cópia") e o link dele está válido (pedido
   aguardando assinatura, prazo, vez na sequência, documento intacto — o mesmo
   `_gz_link_valido` da página);
4. o pedido é o do documento de origem (`_gz_origem_reconhecida`) e a origem da evidência é
   esse documento ou um registro LIGADO a ele (um campo relacional gravado que aponta para o
   documento ou para o pedido — no autoatendimento, `contrato_id`/`termo_ids`);
5. a identidade: o CPF de quem assina é o CPF da origem, e o celular que recebeu o código (os 4
   dígitos) é o da origem e o do signatário (o número inteiro, quando os dois o têm). A origem
   diz quem autenticou pelo gancho opcional `_gz_sign_identidade_autenticada()` →
   `{"cpf": ..., "celular": ..., "email": ...}`; sem ele, pelos campos `cpf`/`documento`/`vat`,
   `celular`/`telefone`/`mobile`/`phone` e `email`. Código que chegou SÓ pelo e-mail (FW2): o
   celular não conta como confirmado — o e-mail que recebeu o código (a máscara) é o e-mail da
   origem; e o contato do signatário não mudou depois do código (obra 0811: a troca do contato,
   ato `contato` na trilha, derruba a autenticação feita antes dela, pelos dois canais);
6. os documentos que o pedido exige do signatário já chegaram.

Depois, o MESMO fecho de sempre: `_gz_verificar_todos_assinaram` (trava, PDF final com a página
de comprovante, selo da empresa do pedido, cópia por e-mail, aviso à origem).

Devolve `True` quando assinou; `False` quando outro clique já tinha decidido (como
`_gz_registrar_assinatura`).
"""
import re
from datetime import datetime, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError

from .gz_sign_signer import GzSignSigner

#: Janela entre a confirmação do código e a assinatura (decisão m, condição 1).
JANELA_MINUTOS = 30
#: Folga para o relógio: `fields.Datetime.now()` corta os microssegundos, `cr.now()` não.
FOLGA_RELOGIO = timedelta(seconds=5)
METODOS = {"codigo_whatsapp", "codigo_whatsapp_email", "codigo_email"}
#: FW2: o método diz por quais canais o código chegou (o e-mail sai sempre; o WhatsApp, se aceito)
METODO_CANAIS = {"codigo_whatsapp": ("whatsapp",), "codigo_whatsapp_email": ("whatsapp", "email"),
                 "codigo_email": ("email",)}
OBRIGATORIAS = ("metodo", "autenticado_em", "sessao_ref", "origem")
SESSAO_REF = re.compile(r"^[A-Za-z0-9_\-+/=]{8,128}$")
#: De onde sai a identidade da origem quando ela não tem o gancho.
CAMPOS_CPF = ("cpf", "documento", "vat")
CAMPOS_CELULAR = ("celular", "telefone", "mobile", "phone")
CAMPOS_EMAIL = ("email",)


def _digitos(texto):
    return "".join(c for c in (texto or "") if c.isdigit())


def _fone_nacional(numero):
    """O número sem o DDI 55 (DDD + número), para comparar "+55 48 9…" com "(48) 9…"."""
    digitos = _digitos(numero)
    if digitos.startswith("55") and len(digitos) in (12, 13):
        return digitos[2:]
    return digitos


def gz_sign_mascarar_documento(documento):
    """CPF "***.456.789-**" / CNPJ "**.345.678/****-**" — como a verificação pública mostra."""
    digitos = _digitos(documento)
    if len(digitos) == 11:
        return "***.%s.%s-**" % (digitos[3:6], digitos[6:9])
    if len(digitos) == 14:
        return "**.%s.%s/****-**" % (digitos[2:5], digitos[5:8])
    return ""


class GzSignRequestAutenticacaoPrevia(models.Model):
    _inherit = "gz.sign.request"

    @api.private
    def _gz_assinar_por_autenticacao_previa(self, signatario, evidencia):
        """Assina pelo `signatario` com a autenticação feita no início do fluxo (ver o topo do
        arquivo). Só o servidor: fora do `sudo`, `AccessError`."""
        self.ensure_one()
        if not self.env.su:
            raise AccessError(_(
                "A assinatura com a autenticação prévia é feita só pelo servidor, no fluxo do "
                "documento — nunca pela tela, API ou importação."))
        dados = self._gz_evidencia_previa(evidencia)
        if not isinstance(signatario, models.BaseModel) or signatario._name != "gz.sign.signer" \
                or len(signatario) != 1 or signatario.request_id != self:
            raise UserError(_("O signatário informado não é deste pedido de assinatura."))
        signatario = signatario.sudo()
        if signatario.funcao == "copia":
            raise UserError(_("%s só recebe a cópia: não assina.") % signatario.nome)
        pode, motivo = signatario._gz_link_valido()
        if not pode:
            raise UserError(motivo)
        self._gz_conferir_origem_da_autenticacao(dados["origem"])
        signatario._gz_conferir_identidade_autenticada(dados)
        faltam = [a["item"] for a in self.gz_anexos_do_signatario(signatario)
                  if not a["recebido"]]
        if faltam:
            raise UserError(_("Envie antes de assinar: %s.") % ", ".join(faltam))
        return signatario._gz_registrar_assinatura_previa(dados)

    @api.model
    def _gz_evidencia_previa(self, evidencia):
        """A evidência conferida e normalizada (só as chaves do contrato), ou `UserError`."""
        if not isinstance(evidencia, dict):
            raise UserError(_("Assinatura sem a evidência da autenticação: peça o código."))
        faltam = [c for c in OBRIGATORIAS if not evidencia.get(c)]
        if faltam:
            raise UserError(_(
                "A evidência da autenticação está incompleta (%s): peça o código.")
                % ", ".join(faltam))
        if evidencia["metodo"] not in METODOS:
            raise UserError(_("Forma de autenticação não aceita: %s.") % evidencia["metodo"])
        canais = METODO_CANAIS[evidencia["metodo"]]
        final = _digitos(str(evidencia.get("destino_mascarado") or ""))[-4:]
        if "whatsapp" in canais and len(final) != 4:
            raise UserError(_("O destino do código precisa dos 4 últimos dígitos do celular."))
        email_mascarado = str(evidencia.get("email_mascarado") or "").strip()[:120]
        if "email" in canais and "@" not in email_mascarado:
            raise UserError(_("O destino do código precisa do e-mail (mascarado)."))
        sessao = str(evidencia["sessao_ref"])
        if not SESSAO_REF.match(sessao):
            raise UserError(_("A referência da sessão da autenticação não é válida."))
        origem = evidencia["origem"]
        if not isinstance(origem, models.BaseModel) or len(origem) != 1 \
                or not origem.sudo().exists():
            raise UserError(_("A autenticação não diz de qual registro veio."))
        quando = evidencia["autenticado_em"]
        if isinstance(quando, str):
            try:
                quando = fields.Datetime.to_datetime(quando)
            except (ValueError, TypeError):
                quando = None
        if not isinstance(quando, datetime):
            raise UserError(_("A autenticação não diz quando o código foi confirmado."))
        quando = quando.replace(tzinfo=None, microsecond=0)
        agora = fields.Datetime.now()
        if quando > agora + FOLGA_RELOGIO:
            raise UserError(_("A hora da autenticação está no futuro: peça o código de novo."))
        if agora - quando > timedelta(minutes=JANELA_MINUTOS):
            raise UserError(_(
                "A confirmação do celular vale %s minutos e venceu: peça o código de novo.")
                % JANELA_MINUTOS)
        return {
            "metodo": evidencia["metodo"],
            "canais": canais,
            "final": final if "whatsapp" in canais else "",
            "destino": "****%s" % final if "whatsapp" in canais else "",
            "email_mascarado": email_mascarado if "email" in canais else "",
            "canais_texto": str(evidencia.get("canais") or "")[:300],
            "autenticado_em": quando,
            "ip": str(evidencia.get("ip") or "")[:64],
            "user_agent": str(evidencia.get("user_agent") or "")[:255],
            "sessao_ref": sessao,
            "origem": origem.sudo(),
        }

    def _gz_conferir_origem_da_autenticacao(self, origem):
        """A autenticação é do documento DESTE pedido: a origem da evidência é o documento de
        origem reconhecido ou um registro com um campo relacional gravado que aponta para ele
        (ou para este pedido)."""
        self.ensure_one()
        documento = self._gz_origem_reconhecida()
        if documento is None:
            raise UserError(_(
                "Este pedido não é o do documento de origem: a assinatura sem um novo código vale "
                "só no fluxo do próprio documento."))
        if origem._name == documento._name and origem.id == documento.id:
            return True
        for campo in origem._fields.values():
            if campo.type not in ("many2one", "many2many", "one2many") or not campo.store:
                continue
            if campo.comodel_name == documento._name and documento in origem[campo.name]:
                return True
            if campo.comodel_name == self._name and self in origem[campo.name]:
                return True
        raise UserError(_(
            "A autenticação foi feita em outro registro, que não é deste documento: peça o "
            "código de novo."))


class GzSignSignerAutenticacaoPrevia(models.Model):
    _inherit = "gz.sign.signer"

    autenticacao_previa_metodo = fields.Selection(
        [("codigo_whatsapp", "Código no WhatsApp"),
         ("codigo_whatsapp_email", "Código no WhatsApp e no e-mail"),
         ("codigo_email", "Código só no e-mail (WhatsApp não aceitou)")],
        string="Autenticação no início", readonly=True, copy=False,
        help="Assinou com o código confirmado no início do atendimento (o código de "
             "validação), sem um segundo código.")
    autenticacao_previa_email = fields.Char(
        string="Código do início enviado ao e-mail", readonly=True, copy=False,
        help="O e-mail que recebeu o código do início do atendimento, mascarado (FW2).")
    autenticacao_previa_canais = fields.Char(
        string="Envio do código do início", readonly=True, copy=False,
        help="O resultado de cada canal do código do início (WhatsApp aceito pelo provedor; "
             "e-mail aceito pelo servidor de e-mail), mascarado (FW2).")
    # Obra 0811 (Q12): "Código confirmado em" — o que aconteceu (era "Identidade confirmada em").
    autenticacao_previa_em = fields.Datetime(
        string="Código confirmado em", readonly=True, copy=False,
        help="Quando o código do início do atendimento foi confirmado.")
    autenticacao_previa_destino = fields.Char(
        string="Código do início enviado para", readonly=True, copy=False,
        help="O WhatsApp que recebeu o código do início do atendimento — só os 4 últimos "
             "dígitos.")
    autenticacao_previa_sessao = fields.Char(
        string="Sessão da autenticação", readonly=True, copy=False, groups="base.group_system",
        help="Referência (hash) da sessão do navegador onde o código foi digitado.")
    autenticacao_previa_origem = fields.Char(
        string="Autenticado por", readonly=True, copy=False,
        help="O registro que confirmou a identidade (modelo,id).")

    #: As evidências da autenticação prévia também só pelo próprio processo.
    _GZ_EVIDENCIA = GzSignSigner._GZ_EVIDENCIA | {
        "autenticacao_previa_metodo", "autenticacao_previa_em", "autenticacao_previa_destino",
        "autenticacao_previa_sessao", "autenticacao_previa_origem",
        "autenticacao_previa_email", "autenticacao_previa_canais",
    }

    # ── identidade ───────────────────────────────────────────────────
    @api.model
    def _gz_identidade_da_origem(self, origem):
        """`{"cpf", "celular"}` de quem autenticou na `origem`: o gancho opcional
        `_gz_sign_identidade_autenticada()` ou os campos comuns (ver o topo do arquivo)."""
        if hasattr(origem, "_gz_sign_identidade_autenticada"):
            dados = origem._gz_sign_identidade_autenticada() or {}
            return {"cpf": dados.get("cpf") or "", "celular": dados.get("celular") or "",
                    "email": dados.get("email") or ""}

        def primeiro(campos):
            for nome in campos:
                campo = origem._fields.get(nome)
                if campo is not None and campo.type == "char" and origem[nome]:
                    return origem[nome]
            return ""
        return {"cpf": primeiro(CAMPOS_CPF), "celular": primeiro(CAMPOS_CELULAR),
                "email": primeiro(CAMPOS_EMAIL)}

    def _gz_conferir_identidade_autenticada(self, dados):
        """Quem assina é quem autenticou: mesmo CPF e mesmo celular — e o contato dele não mudou
        depois do código."""
        self.ensure_one()
        # Obra 0811 (revisão 1, autenticação prévia × troca de contato): a troca do contato
        # (`_gz_trocar_contato`, ato `contato` na trilha imutável) derruba o link e o código do
        # gz_sign; a autenticação que a ORIGEM guardou de antes dela também não assina. O celular
        # já caía na conferência abaixo (o do signatário mudou), o e-mail não: ele confere o e-mail
        # da origem (FW2 — o código vai ao e-mail do atendimento, que pode não ser o do signatário),
        # e trocado só o e-mail, o código que foi ao antigo assinava por até 30 minutos. A regra é
        # pelo tempo, para os dois canais (também o celular novo com os mesmos 4 últimos dígitos).
        # Sem `sudo`: este caminho já exige o `env.su` (`_gz_assinar_por_autenticacao_previa`).
        if self.env["gz.sign.log"].search_count([
                ("request_id", "=", self.request_id.id), ("signer_id", "=", self.id),
                ("acao", "=", "contato"), ("data", ">=", dados["autenticado_em"])], limit=1):
            raise UserError(_(
                "O contato de quem assina mudou depois deste código: peça o código de novo."))
        identidade = self._gz_identidade_da_origem(dados["origem"])
        cpf_assina, cpf_origem = _digitos(self.documento), _digitos(identidade["cpf"])
        if len(cpf_assina) not in (11, 14) or cpf_assina != cpf_origem:
            raise UserError(_(
                "O CPF de quem assina não é o CPF confirmado no início do atendimento: peça o "
                "código de novo."))
        if "whatsapp" in dados.get("canais", ("whatsapp",)):
            fones = [f for f in (identidade["celular"], self.telefone) if _digitos(f)]
            if not fones or any(_digitos(f)[-4:] != dados["final"] for f in fones) or (
                    len(fones) == 2 and _fone_nacional(fones[0]) != _fone_nacional(fones[1])):
                raise UserError(_(
                    "O celular que recebeu o código não é o de quem assina: peça o código no "
                    "celular do signatário."))
            # 27/10/2026 (dono): o número CONFERIDO acima vai inteiro para o comprovante
            dados["celular_conferido"] = fones[0]
        if "email" in dados.get("canais", ()):
            # FW2: o e-mail que recebeu o código é o da origem (o celular não conta quando o
            # WhatsApp não aceitou o envio). Obra 0811: NÃO se compara com o e-mail do signatário
            # (no autoatendimento o código vai ao e-mail informado no início, e o termo leva o do
            # formulário — 27/10/2026, o comprovante mostra o da origem); a troca do contato é
            # barrada acima, pelo tempo.
            from .gz_sign_codigo_canais import gz_mascarar_email
            email = (identidade.get("email") or "").strip()
            if not email or gz_mascarar_email(email) != dados["email_mascarado"]:
                raise UserError(_(
                    "O e-mail que recebeu o código não é o do atendimento: peça o código de "
                    "novo."))
            # 27/10/2026 (dono): o e-mail CONFERIDO acima (o da origem) vai inteiro
            dados["email_conferido"] = email
        return True

    # ── o ato ────────────────────────────────────────────────────────
    def _gz_registrar_assinatura_previa(self, dados):
        """Grava a assinatura com a autenticação prévia e fecha o pedido se for o último — o
        mesmo fecho de `_gz_registrar_assinatura` (trava da linha, trilha, conclusão)."""
        self.ensure_one()
        if not self._gz_travar_e_conferir():
            return False
        origem = dados["origem"]
        self.sudo().write({
            "state": "assinado",
            "assinatura": False,
            "aceite_texto": False,
            "data_assinatura": fields.Datetime.now(),
            "ip_assinatura": dados["ip"],
            "user_agent": dados["user_agent"] or False,
            # O canal da identidade (a verificação pública mostra este texto). 27/10/2026 (dono):
            # o celular e o e-mail CONFERIDOS na autenticação ficam inteiros (o comprovante do
            # contrato os mostra; a verificação pública continua sem eles).
            "codigo_confirmado": {
                "codigo_whatsapp": _("WhatsApp, no início do atendimento"),
                "codigo_whatsapp_email": _("WhatsApp e e-mail, no início do atendimento"),
                "codigo_email": _("e-mail, no início do atendimento"),
            }[dados["metodo"]],
            "confirmado_telefone": dados.get("celular_conferido") or False,
            "confirmado_email": dados.get("email_conferido") or False,
            "autenticacao_previa_metodo": dados["metodo"],
            "autenticacao_previa_em": dados["autenticado_em"],
            "autenticacao_previa_destino": dados["destino"] or False,
            "autenticacao_previa_email": dados["email_mascarado"] or False,
            "autenticacao_previa_canais": dados["canais_texto"] or False,
            "autenticacao_previa_sessao": dados["sessao_ref"],
            "autenticacao_previa_origem": "%s,%s" % (origem._name, origem.id),
            # Obra 0811 (Q12): assinatura nova — o texto de prova honesto
            "prova_envio": True,
        })
        pedido = self.request_id
        pedido._gz_log("autenticado", signatario=self, ip=dados["ip"], notas=_(
            "%(t)s. Origem: %(o)s; sessão %(s)s.") % {
            "t": self.gz_texto_confirmacao(), "o": self.autenticacao_previa_origem,
            "s": dados["sessao_ref"][:16]})
        pedido._gz_log("assinado", signatario=self, ip=dados["ip"], notas="%s %s" % (
            self._gz_ato_autenticacao_previa(), self._gz_contexto_notas()))
        pedido._gz_verificar_todos_assinaram()
        return True

    def _gz_ato_autenticacao_previa(self):
        """O ato, como o fluxo o exige (decisão m, condição 2)."""
        self.ensure_one()
        # 27/10/2026 (dono): o CPF inteiro e sem o "sem novo código"
        from .gz_sign_seguranca import gz_sign_documento_legivel
        cpf = gz_sign_documento_legivel(self.documento) if _digitos(self.documento) else ""
        return _(
            "Assinou na mesma sessão da autenticação: marcou \"Li e concordo\" e "
            "tocou em \"Assinar como %(n)s%(c)s\".") % {
            "n": self.nome or "", "c": (_(" (CPF %s)") % cpf) if cpf else ""}

    # ── textos: trilha, PDF e verificação ────────────────────────────
    def _gz_quando_local(self, momento):
        """"21/10/2026 14:02:11 (horário de Brasília, UTC-3)" — no fuso da empresa do pedido
        (`gz.sign.request.gz_hora_local`, FM1b)."""
        self.ensure_one()
        return self.request_id.gz_hora_local(momento)

    def gz_texto_confirmacao(self):
        self.ensure_one()
        if self.autenticacao_previa_em:
            return self.gz_sem_mascara(self._gz_texto_confirmacao_previa())
        return super().gz_texto_confirmacao()

    def _gz_texto_confirmacao_previa(self):
        """A frase da autenticação prévia com o destino como a evidência gravou."""
        self.ensure_one()
        if self.autenticacao_previa_em:
            quando = self._gz_quando_local(self.autenticacao_previa_em)
            if self.autenticacao_previa_metodo == "codigo_whatsapp_email" and self.prova_envio:
                # Obra 0811 (Q12): o mesmo código pelos dois canais — digitá-lo prova um deles,
                # não os dois. A assinatura de antes (sem `prova_envio`) mantém a frase da época.
                return _("Código enviado ao WhatsApp %(d)s e ao e-mail %(e)s (aceito pelos "
                         "provedores) e digitado pelo signatário em %(q)s") % {
                    "d": self.autenticacao_previa_destino or "",
                    "e": self.autenticacao_previa_email or "", "q": quando}
            if self.autenticacao_previa_metodo == "codigo_whatsapp_email":
                return _("Identidade confirmada por código enviado ao WhatsApp %(d)s e ao e-mail "
                         "%(e)s em %(q)s") % {"d": self.autenticacao_previa_destino or "",
                                              "e": self.autenticacao_previa_email or "",
                                              "q": quando}
            if self.autenticacao_previa_metodo == "codigo_email":
                return _("Identidade confirmada por código enviado ao e-mail %(e)s em %(q)s "
                         "(o WhatsApp não aceitou o envio: o celular não foi confirmado)") % {
                    "e": self.autenticacao_previa_email or "", "q": quando}
            return _("Identidade confirmada por código enviado ao WhatsApp %(d)s em %(q)s") % {
                "d": self.autenticacao_previa_destino or "", "q": quando}
        return ""

    def _gz_linhas_autenticacao_previa(self):
        """As linhas do signatário no comprovante do PDF (decisão m, condição 3): `[(texto,
        tamanho)]`, vazio quando ele não assinou com a autenticação prévia."""
        self.ensure_one()
        if not self.autenticacao_previa_em:
            return []
        linhas = [(self.gz_texto_confirmacao(), 10)]
        if self.autenticacao_previa_canais:
            linhas.append((_("Envio do código: %s")
                           % self.gz_sem_mascara(self.autenticacao_previa_canais), 8.5))
        if self.data_assinatura:
            linhas.append((_("Assinado na mesma sessão em %(q)s — IP %(ip)s") % {
                "q": self._gz_quando_local(self.data_assinatura),
                "ip": self.ip_assinatura or _("não registrado")}, 10))
        linhas.append((self._gz_ato_autenticacao_previa(), 10))
        if self.user_agent:
            linhas.append((_("Aparelho/navegador: %s") % self.user_agent, 8.5))
        return linhas

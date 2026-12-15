# -*- coding: utf-8 -*-
"""O código de validação pelos DOIS canais (FW2, 22/10/2026).

**O pedido do dono.** A Convsul usa só a Evolution API para o WhatsApp, e o número estava sendo
bloqueado e sobrecarregado: com o código saindo só pelo WhatsApp, se a Evolution cai, ninguém
assina. Decisões fechadas:

* o código vai SEMPRE pelos dois canais, o MESMO código: e-mail e WhatsApp;
* o e-mail sai PRIMEIRO e NA HORA — pelo servidor de e-mail, com tempo de espera curto
  (`SMTP_TIMEOUT_CODIGO`), sem esperar a rotina da fila; se o envio imediato falhar, o e-mail
  volta para a fila normal (a rotina tenta de novo) e o motivo fica registrado;
* depois o WhatsApp, com espera curta (≤ 5 s) e o DISJUNTOR do Whats MKT
  (`send_text_safe(..., codigo=True)`): falha, tempo esgotado ou instância desconectada →
  "WhatsApp indisponível" por N minutos, sem novas tentativas;
* nenhuma exceção do provedor chega à pessoa: cada canal vira um resultado (`aceito` sim/não e o
  motivo), e a tela diz o que aconteceu;
* o assunto do e-mail NÃO tem o código ("Seu código de acesso Convsul").

**O que este arquivo é.** As peças comuns a quem manda código (o `gz_sign` na página de
assinatura, o autoatendimento do convênio no site e na Gestão de Contratos): o envio imediato do
e-mail com a fila de reserva, o WhatsApp isolado e classificado, as máscaras (celular "****5501",
e-mail "m•••@gmail.com"), o texto do aviso da tela (para a pessoa e para a recepção) e o texto da
evidência ("WhatsApp ****5501: aceito pelo provedor; e-mail m•••@gmail.com: aceito pelo servidor
de e-mail"). Sem tela e sem rota: tudo começa com `_` (o `call_kw` não alcança).

**O tempo de espera do servidor de e-mail.** O Odoo 19 abre a conexão SMTP com
`SMTP_TIMEOUT = 60` fixo (`odoo/addons/base/models/ir_mail_server.py`, `_connect__`). Com o
contexto `gz_smtp_timeout` (só o servidor o põe, no envio do código), `_connect__` usa o valor
dado enquanto conecta — o socket guarda esse tempo para o resto da conversa (EHLO, login, envio).
"""
import logging
import re
import threading

from odoo import api, models

from odoo.addons.base.models import ir_mail_server as _ir_mail_server

from ..isolamento import gz_sign_isolado

_logger = logging.getLogger(__name__)

#: segundos de espera do servidor de e-mail no envio do código (parâmetro
#: `gz_sign.codigo_smtp_timeout`, de 2 a 30)
SMTP_TIMEOUT_CODIGO = 8
PARAM_SMTP_TIMEOUT = "gz_sign.codigo_smtp_timeout"
#: o assunto do e-mail do código — sem o código (decisão do dono)
PARAM_ASSUNTO = "gz_sign.codigo_assunto"
ASSUNTO_CODIGO = "Seu código de acesso Convsul"
_TRAVA_SMTP = threading.Lock()

#: por que o WhatsApp não levou o código
WA_INDISPONIVEL = "indisponivel"     # disjuntor, conexão, tempo esgotado, teto da hora
WA_SEM_WHATSAPP = "sem_whatsapp"     # o número não tem WhatsApp (ou é fixo)
WA_SEM_NUMERO = "sem_numero"         # não há celular para mandar
WA_NAO_CONFIGURADO = "nao_configurado"
WA_TESTE = "teste"                   # modo teste sem número de teste
WA_OUTRO = "outro"

#: a situação do envio (os dois canais)
AMBOS = "ambos"
SO_EMAIL = "so_email"
SO_WHATSAPP = "so_whatsapp"
NENHUM = "nenhum"

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def gz_mascarar_email(email):
    """"maria@gmail.com" → "m•••@gmail.com" (vazio quando não é um e-mail)."""
    email = (email or "").strip()
    if not _EMAIL_RE.match(email):
        return ""
    local, dominio = email.rsplit("@", 1)
    return "%s•••@%s" % (local[:1], dominio.lower())


def gz_mascarar_celular(numero):
    """"+55 (48) 99912-5501" → "****5501" (vazio sem 4 dígitos)."""
    digitos = "".join(c for c in str(numero or "") if c.isdigit())
    return "****%s" % digitos[-4:] if len(digitos) >= 4 else ""


def _gz_fone_inteiro(numero):
    """"+55 (48) 99912-5501" — o celular inteiro e legível (vazio sem número)."""
    digitos = "".join(c for c in str(numero or "") if c.isdigit())
    if not digitos:
        return ""
    if len(digitos) in (10, 11):
        digitos = "55" + digitos
    if digitos.startswith("55") and len(digitos) in (12, 13):
        return "+55 (%s) %s-%s" % (digitos[2:4], digitos[4:-4], digitos[-4:])
    return str(numero).strip()


def gz_situacao_codigo(email_ok, whatsapp_ok):
    if email_ok and whatsapp_ok:
        return AMBOS
    if email_ok:
        return SO_EMAIL
    if whatsapp_ok:
        return SO_WHATSAPP
    return NENHUM


class IrMailServerCodigo(models.Model):
    """O tempo de espera curto do envio do código (ver o topo do arquivo)."""
    _inherit = "ir.mail_server"

    def _connect__(self, *args, **kwargs):  # noqa: PLW3201 — o nome é o do Odoo 19
        tempo = self.env.context.get("gz_smtp_timeout")
        if not isinstance(tempo, (int, float)) or tempo <= 0:
            return super()._connect__(*args, **kwargs)
        # `SMTP_TIMEOUT` é lido na hora de conectar (smtplib.SMTP(..., timeout=SMTP_TIMEOUT)): troca
        # só durante esta conexão; a trava evita duas conexões do código trocando ao mesmo tempo.
        with _TRAVA_SMTP:
            antes = _ir_mail_server.SMTP_TIMEOUT
            _ir_mail_server.SMTP_TIMEOUT = min(antes, tempo)
            try:
                return super()._connect__(*args, **kwargs)
            finally:
                _ir_mail_server.SMTP_TIMEOUT = antes


class GzSignCodigoCanal(models.AbstractModel):
    _name = "gz.sign.codigo.canal"
    _description = "Código de validação: envio pelo e-mail e pelo WhatsApp"

    # ── configuração ─────────────────────────────────────────────────
    @api.model
    def _gz_smtp_timeout(self):
        valor = self.env["ir.config_parameter"].sudo().get_param(PARAM_SMTP_TIMEOUT, "")
        try:
            return min(max(int(valor), 2), 30) if str(valor).strip() else SMTP_TIMEOUT_CODIGO
        except (TypeError, ValueError):
            return SMTP_TIMEOUT_CODIGO

    @api.model
    def _gz_assunto(self):
        return (self.env["ir.config_parameter"].sudo().get_param(PARAM_ASSUNTO, "")
                or "").strip() or self.env._(ASSUNTO_CODIGO)

    # ── e-mail: na hora, com a fila de reserva ───────────────────────
    @api.model
    def _gz_email_despachar(self, mail):
        """Manda o `mail.mail` AGORA, pelo servidor de e-mail, com a espera curta. Devolve
        `{"ok": aceito pelo servidor, "fila": ficou na fila para a rotina, "erro": motivo}`.

        Falhou (servidor recusou, não respondeu, erro de banco no envio): o e-mail volta para
        "Na fila" (`outgoing`) e a rotina de e-mails tenta de novo — nada se perde, e quem chama
        pode cancelá-lo (`_gz_email_cancelar`) quando o código não valer mais. Nos testes e na
        instalação o Odoo não manda e-mail (`ir.mail_server._disable_send`): fica na fila e conta
        como aceito."""
        mail = mail.sudo().exists()
        if not mail:
            return {"ok": False, "fila": False, "erro": self.env._("sem e-mail para enviar")}
        if self.env["ir.mail_server"]._disable_send():
            return {"ok": True, "fila": True, "erro": "", "simulado": True}
        erro = ""
        with gz_sign_isolado(self.env.cr, _logger, "Código: envio imediato do e-mail %s falhou",
                             mail.id, nivel=logging.WARNING) as isolado:
            mail.with_context(gz_smtp_timeout=self._gz_smtp_timeout()).send(
                raise_exception=False)
        if isolado.erro is not None:
            erro = str(isolado.erro)
        restante = mail.exists()
        if not restante or restante.state == "sent":
            return {"ok": True, "fila": False, "erro": ""}
        erro = (restante.failure_reason or erro or
                self.env._("o servidor de e-mail não aceitou o envio"))[:200]
        if restante.state != "outgoing":
            restante.write({"state": "outgoing"})       # a fila normal tenta de novo
        _logger.warning("Código: o e-mail %s não saiu na hora e ficou na fila (%s).",
                        restante.id, erro)
        return {"ok": False, "fila": True, "erro": erro}

    @api.model
    def _gz_email_cancelar(self, mail_id):
        """O código deste e-mail não vale (os dois canais falharam): ele sai da fila e é apagado
        (o corpo tinha o código)."""
        mail = self.env["mail.mail"].sudo().browse(mail_id or []).exists()
        if mail and mail.state in ("outgoing", "exception", "cancel"):
            mail.unlink()
        return True

    # ── WhatsApp: isolado e classificado ─────────────────────────────
    @api.model
    def _gz_whatsapp_instalado(self):
        return bool(self.env["ir.module.module"].sudo().search_count([
            ("name", "=", "whatsapp_mkt"), ("state", "=", "installed")]))

    @api.model
    def _gz_whatsapp_classificar(self, resultado):
        """`{"ok", "status", "motivo", "erro", "teste"}` do dicionário de `send_text_safe`."""
        resultado = resultado or {}
        status = resultado.get("status") or ""
        bruto = resultado.get("error") or ""
        saida = {"ok": status == "sent", "status": status, "motivo": "", "erro": str(bruto)[:160],
                 "teste": bool(resultado.get("test_mode"))}
        if saida["ok"]:
            return saida
        from odoo.addons.whatsapp_mkt.models.wl_conexao import (
            FALHA_CONEXAO, FALHA_SEM_WHATSAPP, classificar_falha)
        if resultado.get("indisponivel") or status in ("indisponivel", "rate_limited"):
            saida["motivo"] = WA_INDISPONIVEL
        elif status == "skipped_test":
            saida["motivo"] = WA_TESTE
        elif status == "failed":
            causa = classificar_falha(bruto)
            saida["motivo"] = {FALHA_SEM_WHATSAPP: WA_SEM_WHATSAPP,
                               FALHA_CONEXAO: WA_INDISPONIVEL}.get(causa, WA_OUTRO)
        else:
            saida["motivo"] = WA_OUTRO
        return saida

    @api.model
    def _gz_whatsapp_codigo(self, telefone, texto, source, finalidade="processo"):
        """O código pelo WhatsApp (`send_text_safe(..., codigo=True)`: modo restrito liberado,
        espera curta e disjuntor), isolado num savepoint: nenhuma exceção do provedor sobe. O
        telefone fixo nem vai ao provedor."""
        if not "".join(c for c in str(telefone or "") if c.isdigit()):
            return {"ok": False, "status": "", "motivo": WA_SEM_NUMERO, "erro": "", "teste": False}
        if not self._gz_whatsapp_instalado():
            return {"ok": False, "status": "", "motivo": WA_NAO_CONFIGURADO, "erro": "",
                    "teste": False}
        from odoo.addons.whatsapp_mkt.models.wl_conexao import telefone_fixo
        from odoo.addons.whatsapp_mkt.models.wl_provider import send_text_safe
        if telefone_fixo(telefone):
            return {"ok": False, "status": "failed", "motivo": WA_SEM_WHATSAPP,
                    "erro": "telefone fixo", "teste": False}
        resultado = {}
        with gz_sign_isolado(self.env.cr, _logger, "Código: envio pelo WhatsApp falhou (%s)",
                             source, nivel=logging.WARNING) as isolado:
            resultado = send_text_safe(self.env, telefone, texto, source=source,
                                       finalidade=finalidade, codigo=True) or {}
        if isolado.erro is not None:
            resultado = {"status": "failed", "error": str(isolado.erro)[:160]}
        return self._gz_whatsapp_classificar(resultado)

    # ── o resultado, a tela e a evidência ────────────────────────────
    @api.model
    def _gz_resultado(self, email, email_res, telefone, whatsapp_res):
        """Os dois canais num dicionário só (o que a tela, a evidência e os testes leem):
        `situacao` (ambos, so_email, so_whatsapp, nenhum), `email_ok`, `email_mascarado`,
        `email_fila`, `email_erro`, `whatsapp_ok`, `whatsapp_mascarado`, `whatsapp_motivo`,
        `aviso` (para a pessoa), `aviso_equipe` (para a recepção) e `canais` (a evidência)."""
        email_res = email_res or {}
        whatsapp_res = whatsapp_res or {}
        r = {
            "email_ok": bool(email_res.get("ok")),
            "email_mascarado": gz_mascarar_email(email),
            "email_fila": bool(email_res.get("fila")) and not email_res.get("ok"),
            "email_erro": email_res.get("erro") or "",
            "email_tentado": bool(email_res),
            "whatsapp_ok": bool(whatsapp_res.get("ok")),
            "whatsapp_mascarado": gz_mascarar_celular(telefone),
            "whatsapp_motivo": whatsapp_res.get("motivo") or "",
            "whatsapp_tentado": bool(whatsapp_res),
            # política única de máscara (27/10/2026): inteiros na evidência (contrato/trilha) e no
            # aviso da equipe; o aviso ao associado continua com os mascarados
            "email_inteiro": (email or "").strip(),
            "whatsapp_inteiro": _gz_fone_inteiro(telefone),
        }
        r["situacao"] = gz_situacao_codigo(r["email_ok"], r["whatsapp_ok"])
        r["aviso"] = self._gz_aviso(r)
        r["aviso_equipe"] = self._gz_aviso(r, equipe=True)
        r["canais"] = self._gz_canais_texto(r)
        return r

    @api.model
    def _gz_aviso(self, r, equipe=False):
        """O aviso da tela do código, conforme o resultado (decisão D do dono). `equipe`: o mesmo
        aviso para a recepcionista (na 3ª pessoa)."""
        _t = self.env._
        wa, em = r.get("whatsapp_mascarado") or "", r.get("email_mascarado") or ""
        if equipe:
            # tela interna: os dados inteiros (política única de máscara, 27/10/2026)
            wa = r.get("whatsapp_inteiro") or wa
            em = r.get("email_inteiro") or em
        situacao = r.get("situacao")
        motivo = r.get("whatsapp_motivo")
        if equipe:
            if situacao == AMBOS:
                return _t("Código enviado ao WhatsApp %(w)s e ao e-mail %(e)s.", w=wa, e=em)
            if situacao == SO_EMAIL:
                if motivo == WA_SEM_WHATSAPP:
                    return _t("O celular %(w)s não tem WhatsApp: o código foi só para o e-mail "
                              "%(e)s.", w=wa, e=em)
                if motivo in (WA_SEM_NUMERO, ""):
                    return _t("Código enviado ao e-mail %s.", em)
                return _t("O WhatsApp está indisponível ou sobrecarregado: o código foi só para "
                          "o e-mail %s. O celular não fica confirmado.", em)
            if situacao == SO_WHATSAPP:
                if em:
                    return _t("Código enviado só ao WhatsApp %(w)s: o e-mail %(e)s não aceitou o "
                              "envio agora.", w=wa, e=em)
                return _t("Código enviado ao WhatsApp %s (sem e-mail no pedido).", wa)
            return _t("O código não saiu: o WhatsApp e o e-mail falharam. Peça para a pessoa "
                      "tentar de novo em alguns minutos.")
        if situacao == AMBOS:
            return _t("Enviamos o código para o seu WhatsApp %(w)s e para o seu e-mail %(e)s.",
                      w=wa, e=em)
        if situacao == SO_EMAIL:
            if motivo == WA_SEM_WHATSAPP:
                return _t("O celular %(w)s não tem WhatsApp, mas o código foi enviado para o seu "
                          "e-mail %(e)s. Acesse seu e-mail e prossiga.", w=wa, e=em)
            if motivo in (WA_SEM_NUMERO, ""):
                return _t("Enviamos o código para o seu e-mail %s. Acesse seu e-mail e prossiga.",
                          em)
            # o texto do dono (22/10/2026)
            return _t("O servidor de WhatsApp está indisponível ou sobrecarregado no momento, mas "
                      "o código também foi enviado para o seu e-mail %s. Acesse seu e-mail e "
                      "prossiga.", em)
        if situacao == SO_WHATSAPP:
            if em:
                return _t("Enviamos o código só para o seu WhatsApp %(w)s: não conseguimos "
                          "enviar para o seu e-mail %(e)s agora.", w=wa, e=em)
            return _t("Enviamos o código para o seu WhatsApp %s.", wa)
        return _t("Não conseguimos enviar o código agora: o WhatsApp e o e-mail falharam. Confira "
                  "o celular e o e-mail e toque em \"Tentar de novo\" em alguns minutos.")

    @api.model
    def _gz_canais_texto(self, r):
        """A evidência dos dois envios: "WhatsApp +55 (48) 99912-5501: aceito pelo provedor; e-mail
        maria@gmail.com: aceito pelo servidor de e-mail". 27/10/2026 (política única de máscara):
        INTEIROS — vai para o comprovante do contrato e para as telas da equipe."""
        _t = self.env._
        partes = []
        if r.get("whatsapp_mascarado") or r.get("whatsapp_tentado"):
            if r.get("whatsapp_ok"):
                estado = _t("aceito pelo provedor")
            else:
                estado = {
                    WA_INDISPONIVEL: _t("NÃO aceito (WhatsApp indisponível)"),
                    WA_SEM_WHATSAPP: _t("NÃO aceito (o número não tem WhatsApp)"),
                    WA_SEM_NUMERO: _t("não enviado (sem celular)"),
                    WA_NAO_CONFIGURADO: _t("não enviado (WhatsApp não configurado)"),
                    WA_TESTE: _t("não enviado (modo teste)"),
                }.get(r.get("whatsapp_motivo"), _t("NÃO aceito pelo provedor"))
            partes.append(_t("WhatsApp %(d)s: %(s)s", d=r.get("whatsapp_inteiro") or r.get("whatsapp_mascarado") or "-",
                             s=estado))
        if r.get("email_mascarado") or r.get("email_tentado"):
            estado = _t("aceito pelo servidor de e-mail") if r.get("email_ok") else (
                _t("NÃO aceito na hora (ficou na fila)") if r.get("email_fila")
                else _t("NÃO aceito pelo servidor de e-mail"))
            partes.append(_t("e-mail %(d)s: %(s)s", d=r.get("email_inteiro") or r.get("email_mascarado") or "-", s=estado))
        return "; ".join(partes)

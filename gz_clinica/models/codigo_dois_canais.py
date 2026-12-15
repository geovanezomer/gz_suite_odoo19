# -*- coding: utf-8 -*-
"""O código da clínica pelos DOIS canais (FW2b, 22/10/2026).

Decisão do dono: "o código da assinatura tem SEMPRE que ser enviado por e-mail também" — vale também
para o código do ACEITE do contrato (o assistente da recepção) e para o código de ACESSO do app, com
as mesmas regras da FW2: o MESMO código pelo e-mail (primeiro, na hora, com a fila de reserva) e
pelo WhatsApp (espera curta e o disjuntor do Whats MKT), o aviso conforme o resultado, a evidência
de cada canal (celular e e-mail mascarados) e teto.

O `gz_clinica` não depende do `gz_sign` (nem do Whats MKT): as peças comuns da FW2
(`gz.sign.codigo.canal`: o e-mail na hora com espera curta, a classificação do WhatsApp, o aviso e o
texto da evidência) são usadas quando estão instaladas — a ligação suave da casa (como o
`gz.sign.servico` do aceite por assinatura); sem elas, o e-mail vai pelo `mail.send()` de sempre e o
aviso é o simples. Funções puras + o `env`: nada aqui é chamável por RPC.
"""
import logging

from markupsafe import Markup, escape

# A validação do e-mail mora num lugar só no módulo (`contato.py`, obra 0811); aqui continua com o
# mesmo nome para quem já a chamava por `codigo_dois_canais.email_valido`.
from .contato import email_valido

_logger = logging.getLogger(__name__)

ASSUNTO = "Seu código de acesso Convsul"
CANAL = "gz.sign.codigo.canal"


def mascarar_email(email):
    email = email_valido(email)
    if not email:
        return ""
    local, dominio = email.rsplit("@", 1)
    return "%s•••@%s" % (local[:1], dominio)


def mascarar_celular(numero):
    digitos = "".join(c for c in str(numero or "") if c.isdigit())
    return "****%s" % digitos[-4:] if len(digitos) >= 4 else ""


def email_da_pessoa(env, partner):
    """O e-mail do CADASTRO da pessoa que recebe o código — nunca o de um usuário do sistema que não
    é ela (a mesma regra do autoatendimento: ninguém da equipe recebe o código de outra pessoa)."""
    email = email_valido(partner.email) if partner else ""
    if not email:
        return ""
    usuarios = usuarios_do_email(env, email).filtered("active")
    if usuarios.filtered(lambda u: u.partner_id != partner):
        _logger.info("GZ clínica: o e-mail do contato %s é de um usuário do sistema; o código não "
                     "vai a ele.", partner.id)
        return ""
    return email


def usuarios_do_email(env, email):
    """Os usuários (ativos ou não) cujo login ou e-mail é EXATAMENTE este (sem caixa e sem espaço
    nas pontas). Igualdade, e não `=ilike`: no `ilike`, "%" e "_" do e-mail digitado viram curinga
    ("joao_silva@" casava com "joaoxsilva@"; "%@gmail.com", com todo o gmail)."""
    Users = env["res.users"].sudo().with_context(active_test=False)
    alvo = (email or "").strip().lower()
    if not alvo:
        return Users.browse()
    env["res.users"].flush_model(["login", "partner_id"])
    env["res.partner"].flush_model(["email"])
    env.cr.execute("""
        SELECT u.id FROM res_users u JOIN res_partner p ON p.id = u.partner_id
         WHERE lower(trim(u.login)) = %s OR lower(trim(p.email)) = %s""", (alvo, alvo))
    return Users.browse([linha[0] for linha in env.cr.fetchall()])


def enviar_email(env, email, codigo, minutos, para_que, empresa=None):
    """O e-mail do código, na hora. Devolve `(resultado, id do mail.mail)`; o resultado é o do
    `gz.sign.codigo.canal._gz_email_despachar` (`ok`, `fila`, `erro`)."""
    empresa = empresa or env.company
    corpo = (
        "<div><p style=\"margin:0 0 6px 0;font-size:13px;font-weight:600;color:#1f8a93;\">"
        "Código de acesso</p><p style=\"margin:0 0 14px 0;font-size:16px;\">%(para)s</p>"
        "<p style=\"margin:8px 0 22px 0;font-size:40px;letter-spacing:10px;font-weight:700;\">"
        "%(codigo)s</p><p style=\"font-size:13px;color:#6e6e73;\">Ele vale por %(min)s minutos. "
        "É o mesmo código que enviamos pelo WhatsApp. <strong>Não compartilhe este código com "
        "ninguém</strong> — nem com quem disser que é da equipe. Se você não pediu este código, "
        "ignore esta mensagem.</p></div>") % {
        "para": para_que, "codigo": codigo, "min": minutos}
    assunto = env[CANAL]._gz_assunto() if CANAL in env else env._(ASSUNTO)
    mail = env["mail.mail"].sudo().create({
        "subject": assunto, "body_html": corpo, "email_to": email, "auto_delete": True,
        "email_from": empresa.email_formatted or False})
    return _despachar(env, mail), mail.id


def enviar_aviso(env, email, assunto, texto, empresa=None):
    """Um e-mail de TEXTO (obra 0811, troca de contato: o código com o link ao e-mail novo e o aviso
    ao e-mail anterior), na hora, com a fila de reserva — o mesmo despacho do `enviar_email`, que é
    só do código de acesso. O texto vira HTML escapado, linha a linha. Devolve `(resultado, id do
    mail.mail)`; o resultado é `{"ok", "fila", "erro"}`."""
    empresa = empresa or env.company
    corpo = Markup("<div><p>%s</p></div>") % Markup("<br/>").join(
        escape(linha) for linha in (texto or "").split("\n"))
    mail = env["mail.mail"].sudo().create({
        "subject": assunto, "body_html": corpo, "email_to": email, "auto_delete": True,
        "email_from": empresa.email_formatted or False})
    return _despachar(env, mail), mail.id


def _despachar(env, mail):
    """Manda o `mail.mail` na hora (as peças da FW2 quando instaladas); o que não saiu fica na
    fila. `{"ok", "fila", "erro"}`."""
    if CANAL in env:
        return env[CANAL]._gz_email_despachar(mail)
    if env["ir.mail_server"]._disable_send():
        return {"ok": True, "fila": True, "erro": ""}
    try:
        with env.cr.savepoint():
            mail.send(raise_exception=False)
    except Exception as erro:  # noqa: BLE001 — o e-mail fica na fila
        _logger.warning("GZ clínica: e-mail do código não saiu na hora (%s).", erro)
    restante = mail.exists()
    if not restante or restante.state == "sent":
        return {"ok": True, "fila": False, "erro": ""}
    restante.write({"state": "outgoing"})
    return {"ok": False, "fila": True, "erro": restante.failure_reason or ""}


def apagar_email(env, mail_id):
    """Os dois canais falharam: o código não vale — o e-mail sai da fila."""
    mail = env["mail.mail"].sudo().browse(mail_id or []).exists()
    if mail and mail.state in ("outgoing", "exception", "cancel"):
        mail.unlink()


def classificar_whatsapp(env, resultado):
    """`{"ok", "motivo", ...}` de um resultado do envio do WhatsApp: `True` (o gancho antigo que só
    diz "saiu"), o dicionário de `send_text_safe` ou `{"ok": False, "error": ...}`."""
    if resultado is True:
        return {"ok": True, "motivo": ""}
    resultado = resultado if isinstance(resultado, dict) else {"status": "failed"}
    if "ok" in resultado and "status" not in resultado:
        return resultado
    if CANAL in env:
        return env[CANAL]._gz_whatsapp_classificar(resultado)
    return {"ok": resultado.get("status") == "sent",
            "motivo": "" if resultado.get("status") == "sent" else "indisponivel"}


def whatsapp_direto(env, telefone, texto, source):
    """O código pelo provedor DIRETO (o código de acesso do app: transacional — não passa pelo
    opt-out nem é adiado pelo teto da hora, decisão de 07/09/2026), com a espera curta e o disjuntor
    da FW2. Nenhuma exceção sobe."""
    if not "".join(c for c in str(telefone or "") if c.isdigit()):
        return {"ok": False, "motivo": "sem_numero"}
    if "wl.rate.limiter" not in env:
        return {"ok": False, "motivo": "nao_configurado"}
    from odoo.addons.whatsapp_mkt.models import wl_provider
    from odoo.addons.whatsapp_mkt.models.wl_conexao import (
        FALHA_CONEXAO, FALHA_SEM_WHATSAPP, classificar_falha)
    fora, _motivo = wl_provider.whatsapp_indisponivel(env)
    if fora:
        return {"ok": False, "motivo": "indisponivel"}
    destino = telefone
    if wl_provider.is_test_mode(env):
        fone_teste = env["ir.config_parameter"].sudo().get_param("wl.test_phone", "")
        if not fone_teste:
            return {"ok": False, "motivo": "teste"}
        texto = "[TESTE p/ %s] %s" % (telefone, texto)
        destino = fone_teste
    try:
        # FW1: é o CÓDIGO — sai também no modo restrito (`liberado`); FW2: espera curta.
        wl_provider.get_provider(env, liberado=True, timeout=wl_provider.TIMEOUT_CODIGO
                                 ).send_text(destino, texto)
    except Exception as erro:  # noqa: BLE001 — vira o resultado
        causa = classificar_falha(str(erro))
        if causa == FALHA_CONEXAO:
            wl_provider.disjuntor_abrir(env, str(erro)[:160])
        _logger.info("GZ clínica: WhatsApp não levou o código (%s).", erro)
        return {"ok": False, "motivo": {FALHA_CONEXAO: "indisponivel",
                                        FALHA_SEM_WHATSAPP: "sem_whatsapp"}.get(causa, "outro"),
                "erro": str(erro)[:160]}
    wl_provider.disjuntor_fechar(env)
    # Registra o consumo para o teto não ficar cego a estes envios (não reserva).
    env["wl.rate.limiter"].sudo().record_sent(1, source=source)
    return {"ok": True, "motivo": ""}


def resultado(env, email, email_res, telefone, whatsapp_res):
    """O resultado dos dois canais (aviso para a pessoa e para a equipe, texto da evidência)."""
    if CANAL in env:
        return env[CANAL]._gz_resultado(email, email_res, telefone, whatsapp_res)
    email_ok, wa_ok = bool((email_res or {}).get("ok")), bool((whatsapp_res or {}).get("ok"))
    situacao = ("ambos" if email_ok and wa_ok else "so_email" if email_ok
                else "so_whatsapp" if wa_ok else "nenhum")
    # política única de máscara (27/10/2026): a evidência (`canais`) e o aviso da equipe com os
    # dados inteiros; o aviso ao paciente, mascarado
    def _partes(inteiro):
        partes = []
        if telefone:
            partes.append("WhatsApp %s: %s" % (
                telefone.strip() if inteiro else mascarar_celular(telefone),
                "aceito pelo provedor" if wa_ok else "NÃO aceito"))
        if email:
            partes.append("e-mail %s: %s" % (
                email.strip() if inteiro else mascarar_email(email),
                "aceito pelo servidor de e-mail" if email_ok else "NÃO aceito"))
        return partes

    partes, inteiras = _partes(False), _partes(True)
    falhou = env._("O código não saiu: o WhatsApp e o e-mail falharam. Tente de novo em alguns "
                   "minutos.")
    aviso = falhou if situacao == "nenhum" else env._("Código enviado (%s).", "; ".join(partes))
    aviso_equipe = falhou if situacao == "nenhum" else env._("Código enviado (%s).",
                                                             "; ".join(inteiras))
    return {"situacao": situacao, "email_ok": email_ok, "whatsapp_ok": wa_ok,
            "email_mascarado": mascarar_email(email),
            "whatsapp_mascarado": mascarar_celular(telefone),
            "whatsapp_motivo": (whatsapp_res or {}).get("motivo") or "",
            "aviso": aviso, "aviso_equipe": aviso_equipe, "canais": "; ".join(inteiras)}

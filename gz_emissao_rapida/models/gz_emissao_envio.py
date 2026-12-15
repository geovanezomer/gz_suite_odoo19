# -*- coding: utf-8 -*-
"""Entrega do documento ao cliente.

Até aqui os campos `enviar_email` e `enviar_whatsapp` apenas registravam
a intenção: a caixa era marcada, gravada — e nada acontecia. O cliente
saía do balcão com o papel e nunca recebia a via digital, e a recepção
não tinha como saber, porque o sistema dizia que ia enviar.

O envio agora é padrão, não opção. Se há e-mail, vai e-mail. Se o
WhatsApp está ativo e há telefone, vai WhatsApp com o PDF anexado.

Duas decisões que valem explicação:

**Falha de envio não derruba o atendimento.** O pagamento já está
lançado e o cliente está de pé no balcão. Servidor de e-mail fora do ar
é problema de infraestrutura, não motivo para recusar um atendimento
que já aconteceu. Tudo é registrado em `envio_status` para que a falha
apareça depois, em vez de sumir.

**O documento enviado é o mesmo que foi impresso.** Nota fiscal manda o
PDF da NFS-e; recibo manda o PDF do recibo. Mandar um link em vez do
anexo pareceria mais simples, mas link de rota pública com token no
WhatsApp de um paciente é o token vazando para fora do balcão — que é
exatamente o que a proteção deste módulo existe para impedir.
"""
import base64
import logging
import re

import requests

from odoo import _, fields, models

_logger = logging.getLogger(__name__)

TIMEOUT = 20
#: a chave do modo de envio do WhatsApp (a mesma de `whatsapp_mkt.models.wl_provider`)
PARAM_MODO_ENVIO = "gz_whatsapp.modo_envio"


class GzEmissaoRegistroEnvio(models.Model):
    _inherit = "gz.emissao.registro"

    envio_status = fields.Text(
        string="Entrega ao cliente", readonly=True, copy=False,
        help="O que foi enviado, para onde, e o que falhou. Fica gravado "
             "porque envio silencioso que falha é pior que envio que "
             "não existe: a recepção acredita que o cliente recebeu.")

    # ------------------------------------------------------------------
    # O documento
    # ------------------------------------------------------------------
    def _gz_documento_pdf(self):
        """(nome, bytes) do documento a entregar, ou (None, None).

        Nota fiscal entrega a NFS-e. Recibo entrega o recibo. Se a nota
        ainda não voltou autorizada, cai no recibo — o cliente recebe o
        comprovante do que pagou agora, e a nota chega quando sair.
        """
        self.ensure_one()

        if self.tipo == "nota" and self.move_id:
            anexo = self.move_id.sudo().l10n_br_fiscal_pdf_id
            if anexo and anexo.raw:
                return (anexo.name or "NFSe.pdf"), anexo.raw

        try:
            conteudo, _formato = self.env["ir.actions.report"].sudo(
            )._render_qweb_pdf(
                "gz_emissao_rapida.action_report_recibo", [self.id])
            nome = "Recibo-%s.pdf" % (
                (self.numero_documento or str(self.id)).replace("/", "-"))
            return nome, conteudo
        except Exception:  # noqa: BLE001
            _logger.warning(
                "Emissão rápida: PDF do documento %s não gerado para envio.",
                self.id, exc_info=True)
            return None, None

    # ------------------------------------------------------------------
    # Orquestração
    # ------------------------------------------------------------------
    def gz_entregar_ao_cliente(self):
        """Envia o documento por todos os canais disponíveis."""
        self.ensure_one()
        linhas = []

        nome, conteudo = self._gz_documento_pdf()
        if not conteudo:
            self.sudo().envio_status = _(
                "Documento não pôde ser gerado — nada foi enviado.")
            return False

        # Cada canal é isolado do outro.
        #
        # A primeira versão encadeava os dois direto, e um AttributeError
        # na leitura do telefone derrubava a função inteira ANTES de o
        # status ser gravado — o e-mail chegava a sair, mas o registro
        # ficava com `envio_status` vazio, dizendo que nada aconteceu.
        # Falha de um canal não pode apagar o resultado do outro, nem o
        # rastro de si mesma.
        email = (self.partner_id.email or "").strip()
        if email:
            linhas.append(self._gz_tentar(
                lambda: self._gz_enviar_email(email, nome, conteudo),
                _("E-mail")))
        else:
            linhas.append(_("E-mail: não enviado (cliente sem e-mail)."))

        linhas.append(self._gz_tentar(
            lambda: self._gz_canal_whatsapp(nome, conteudo), _("WhatsApp")))

        self.sudo().envio_status = "\n".join(linhas)
        return True

    def _gz_tentar(self, funcao, rotulo):
        """Executa um canal e devolve o que houve, sem propagar."""
        try:
            return funcao()
        except Exception as exc:  # noqa: BLE001
            _logger.exception("Emissão rápida: canal %s falhou", rotulo)
            return _("%(canal)s: FALHOU — %(erro)s") % {
                "canal": rotulo, "erro": str(exc)[:150]}

    def _gz_canal_whatsapp(self, nome, conteudo):
        self.ensure_one()
        if not self.company_id.gz_emissao_whatsapp_ativo:
            return _("WhatsApp: desligado nesta empresa.")
        if self._gz_whatsapp_restrito():
            return _("WhatsApp: não enviado — WhatsApp em modo restrito (o e-mail segue "
                     "normal).")
        telefone = self._gz_telefone_e164()
        if not telefone:
            return _("WhatsApp: não enviado (telefone ausente ou em "
                     "formato não reconhecido).")
        return self._gz_enviar_whatsapp(telefone, nome, conteudo)

    # ------------------------------------------------------------------
    # E-mail
    # ------------------------------------------------------------------
    def _gz_enviar_email(self, email, nome, conteudo):
        self.ensure_one()
        try:
            anexo = self.env["ir.attachment"].sudo().create({
                "name": nome,
                "datas": base64.b64encode(conteudo),
                "mimetype": "application/pdf",
                "res_model": self._name,
                "res_id": self.id,
            })
            eh_nota = self.tipo == "nota" and self.situacao == "emitida"
            assunto = (_("Nota fiscal de serviço — %s")
                       if eh_nota else _("Recibo — %s")) % self.company_id.name
            corpo = _(
                "<p>Olá, %(nome)s.</p>"
                "<p>Segue em anexo %(doc)s referente ao atendimento de "
                "%(data)s, no valor de R$ %(valor).2f.</p>"
                "<p>%(empresa)s</p>"
            ) % {
                "nome": self.partner_id.name or _("cliente"),
                "doc": (_("a nota fiscal de serviço") if eh_nota
                        else _("o recibo")),
                "data": self.data_local,
                "valor": self.valor,
                "empresa": self.company_id.name,
            }

            self.env["mail.mail"].sudo().create({
                "subject": assunto,
                "body_html": corpo,
                "email_to": email,
                "email_from": (self.company_id.email
                               or self.env.company.email or ""),
                "attachment_ids": [(4, anexo.id)],
                "auto_delete": False,
            }).send()
            return _("E-mail: enviado para %s.") % email
        except Exception as exc:  # noqa: BLE001
            _logger.warning("Emissão rápida: e-mail não enviado para %s — %s",
                            email, exc, exc_info=True)
            return _("E-mail: FALHOU para %(dest)s — %(erro)s") % {
                "dest": email, "erro": str(exc)[:120]}

    # ------------------------------------------------------------------
    # WhatsApp
    # ------------------------------------------------------------------
    def _gz_telefone_e164(self):
        """Telefone em dígitos, com DDI, ou vazio.

        A recepção digita como quer: "(48) 99952-9503", "48999529503",
        "+55 48 99952-9503". A Evolution API quer só dígitos com DDI.
        Número sem DDI recebe 55 — a alternativa seria recusar, e recusar
        o formato que o operador usa todo dia é transformar uma
        conveniência em obstáculo.
        """
        self.ensure_one()
        # Só `phone`. O campo `mobile` foi unificado em `phone` no
        # Odoo 19 e ler dele levanta AttributeError — que aqui derrubava
        # a entrega INTEIRA, inclusive o e-mail, porque a exceção
        # acontecia antes de qualquer envio.
        bruto = (self.telefone or self.partner_id.phone or "")
        digitos = re.sub(r"\D", "", bruto)
        if not digitos:
            return ""
        if len(digitos) in (10, 11):        # DDD + número, sem DDI
            digitos = "55" + digitos
        if not (12 <= len(digitos) <= 15):  # fora do plausível para E.164
            return ""
        return digitos

    def _gz_whatsapp_restrito(self):
        """FW1 (22/10/2026): o modo de envio do WhatsApp da suíte. Este módulo não depende do
        Whats MKT (fala direto com a Evolution), então lê a MESMA chave global
        `gz_whatsapp.modo_envio` (a do Whats MKT): só "normal" envia; ausente = restrito, o lado
        seguro. A entrega do documento é automática (consequência da emissão): no modo restrito
        ela vai só por e-mail."""
        valor = self.env["ir.config_parameter"].sudo().get_param(
            PARAM_MODO_ENVIO) or ""
        return valor.strip() != "normal"

    def _gz_enviar_whatsapp(self, telefone, nome, conteudo):
        """Envia pelo Evolution API, endpoint de mídia em base64."""
        self.ensure_one()
        company = self.company_id
        url = (company.gz_emissao_whatsapp_url or "").rstrip("/")
        instancia = company.gz_emissao_whatsapp_instancia or ""
        chave = company.gz_emissao_whatsapp_token or ""
        if not (url and instancia and chave):
            return _("WhatsApp: ativo, mas sem URL, instância ou token "
                     "configurados.")

        eh_nota = self.tipo == "nota" and self.situacao == "emitida"
        legenda = _(
            "%(empresa)s\n%(doc)s — %(data)s\nValor: R$ %(valor).2f"
        ) % {
            "empresa": company.name,
            "doc": (_("Nota fiscal de serviço") if eh_nota else _("Recibo")),
            "data": self.data_local,
            "valor": self.valor,
        }

        try:
            resposta = requests.post(
                "%s/message/sendMedia/%s" % (url, instancia),
                headers={"apikey": chave, "Content-Type": "application/json"},
                json={
                    "number": telefone,
                    "mediatype": "document",
                    "mimetype": "application/pdf",
                    "fileName": nome,
                    "caption": legenda,
                    "media": base64.b64encode(conteudo).decode(),
                },
                timeout=TIMEOUT,
            )
            if resposta.status_code >= 400:
                return _("WhatsApp: FALHOU (HTTP %(cod)s) — %(corpo)s") % {
                    "cod": resposta.status_code,
                    "corpo": (resposta.text or "")[:120]}
            return _("WhatsApp: enviado para %s.") % telefone
        except requests.Timeout:
            return _("WhatsApp: FALHOU — a API não respondeu em %ss.") % TIMEOUT
        except Exception as exc:  # noqa: BLE001
            _logger.warning("Emissão rápida: WhatsApp não enviado — %s",
                            exc, exc_info=True)
            return _("WhatsApp: FALHOU — %s") % str(exc)[:120]

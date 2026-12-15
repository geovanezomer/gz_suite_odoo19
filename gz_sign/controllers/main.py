# -*- coding: utf-8 -*-
"""Portal público de assinatura.

**`auth="public"` e token na URL.** Quem assina não tem usuário no
Odoo — é paciente, cliente, funcionário novo. Exigir cadastro
inviabilizaria o recurso.

A segurança vem do token: 256 bits de entropia, guardado como hash,
válido para UM signatário e UM documento. Vazar o link entrega a
capacidade de assinar aquele documento — o que é o desenho, já que o
link é entregue à pessoa por e-mail ou WhatsApp.
"""
import base64
import hashlib
import re
import logging

from odoo import _, fields, http
from odoo.http import content_disposition, request

_logger = logging.getLogger(__name__)

#: Páginas com token (ou código de verificação) no ENDEREÇO: o navegador não
#: manda esse endereço como `Referer` a ninguém — fonte, imagem, link que a
#: pessoa clicar (A18, conselho do autoatendimento, 15/10/2026).
SEM_REFERER = ("Referrer-Policy", "no-referrer")


def _gz_sem_referer():
    """Toda resposta desta requisição sai com `Referrer-Policy: no-referrer`.

    Cabeçalho FUTURO (`request.future_response`): o Odoo o põe na resposta
    que a rota devolver — a página, o PDF, a prévia do robô —, sem repetir o
    cabeçalho em cada `return`."""
    request.future_response.headers.set(*SEM_REFERER)


class GzSignPortal(http.Controller):

    ANEXO_TIPOS = {"application/pdf", "image/jpeg", "image/png"}
    ANEXO_MAX = 10 * 1024 * 1024


    def _gz_receber_anexos(self, signatario, pedido):
        """Grava o que veio e diz o que ainda falta (texto de erro)."""
        itens = [a["item"] for a in pedido.sudo().gz_anexos_do_signatario(
            signatario)]
        for i, item in enumerate(itens):
            arquivo = request.httprequest.files.get("anexo_%s" % i)
            if not arquivo or not arquivo.filename:
                continue
            conteudo = arquivo.read()
            if len(conteudo) > self.ANEXO_MAX:
                return _("\"%s\" passa de 10 MB. Envie um arquivo menor.") \
                    % item
            if arquivo.mimetype not in self.ANEXO_TIPOS:
                return _("\"%s\": envie PDF, JPG ou PNG.") % item
            anexo = request.env["ir.attachment"].sudo().create({
                "name": "%s — %s" % (item, arquivo.filename),
                "raw": conteudo, "mimetype": arquivo.mimetype,
                "description": item,
                "res_model": "gz.sign.signer", "res_id": signatario.id})
            signatario.sudo().anexo_ids = [(4, anexo.id)]
            pedido._gz_log("anexo", signatario=signatario, ip=self._gz_ip(),
                           notas="%s — SHA-256 %s" % (
                               item, hashlib.sha256(conteudo).hexdigest()))
        recebidos = set(signatario.sudo().anexo_ids.mapped("description"))
        faltam = [item for item in itens if item not in recebidos]
        if faltam:
            return _("Envie antes de assinar: %s.") % ", ".join(faltam)
        return None

    ROBOS = re.compile(
        r"whatsapp|facebookexternalhit|facebookcatalog|meta-externalagent|"
        r"telegrambot|slackbot|twitterbot|linkedinbot|discordbot|"
        r"skypeuripreview|googlebot|bingbot|bingpreview|applebot|"
        r"microsoft office existence|ms-office|safelinks|proofpoint|mimecast|"
        r"barracuda|symantec|trendmicro|axios|node-fetch|got \(|undici|"
        r"python-requests|go-http-client|curl/|wget/|\bbot\b|crawler|spider|"
        # FN2: o `fetch` do Node.js manda só "node" — é com ele que um provedor de WhatsApp
        # em Node (Baileys/Evolution) pode buscar a prévia. Só o agente INTEIRO "node".
        r"^node$",
        re.IGNORECASE)

    def _gz_robo(self):
        pedido_http = request.httprequest
        if pedido_http.method == "HEAD":
            return True
        agente = pedido_http.headers.get("User-Agent") or ""
        return not agente or bool(self.ROBOS.search(agente))

    def _gz_ip(self):
        """IP de quem está acessando, atrás do nginx.

        **Por que NÃO ler o primeiro item de `X-Forwarded-For`.** A versão
        anterior fazia isso, com a justificativa de que sem ele todo
        acesso viria como 127.0.0.1. A justificativa estava errada: com
        `proxy_mode = True` — que é como o VPS roda — o Odoo já aplica o
        ProxyFix e o `remote_addr` JÁ É o IP do cliente.

        O que a versão anterior fazia, na prática, era trocar o valor
        correto por um que o próprio signatário controla: quem manda
        `X-Forwarded-For: 1.2.3.4` tem esse valor gravado, porque o nginx
        apenas ANEXA o IP real ao fim da cadeia.

        Num log cujo propósito inteiro é valor probatório, IP forjável é
        pior que IP ausente — o primeiro afirma algo falso.

        Sem `proxy_mode`, o último elemento da cadeia é o que o proxy
        mais próximo observou, e é o menos ruim dos disponíveis.
        """
        proxy = request.env["ir.config_parameter"].sudo().get_param(
            "proxy_mode") or request.httprequest.environ.get(
                "odoo.proxy_mode")
        endereco = request.httprequest.remote_addr or ""
        if endereco or proxy:
            return endereco
        cabecalho = request.httprequest.headers.get("X-Forwarded-For", "")
        if cabecalho:
            # ÚLTIMO, não primeiro: os anteriores vêm do cliente.
            return cabecalho.split(",")[-1].strip()
        return ""

    def _gz_signatario(self, token):
        return request.env["gz.sign.signer"].sudo()._gz_por_token(token)

    def _gz_link_vencido(self):
        """Página neutra do link de quem assinou depois do prazo (FM1c): nada do documento, nem
        quem assinou — só o que fazer. Título "Cópia do documento" (FN2)."""
        return request.render("gz_sign.portal_indisponivel", {
            "motivo": _("Este link venceu. Peça uma nova cópia do documento à unidade."),
            "titulo": _("Cópia do documento"),
            "cabecalho": _("Não é possível baixar o documento"),
        }, status=410)

    def _gz_documento_indisponivel(self, motivo=None):
        """A página do link do PDF que não serve (token inválido, pedido cancelado, sem
        documento) — status 404, como antes, mas com a página explicativa e um título que faz
        sentido, não a "Page Not Found" do site (FN2, 21/10/2026). A mensagem do token inválido
        é a mesma de `/gz/sign/<token>`: não confirma se o link um dia existiu."""
        return request.render("gz_sign.portal_indisponivel", {
            "motivo": motivo or _(
                "Este link não vale mais. Ele pode ter sido substituído "
                "por um envio mais recente — procure o e-mail mais novo "
                "ou peça um novo link a quem enviou o documento."),
            "titulo": _("Cópia do documento"),
            "cabecalho": _("Não é possível baixar o documento"),
        }, status=404)

    # ------------------------------------------------------------------
    @http.route("/gz/sign/<string:token>", type="http", auth="public",
                website=True, sitemap=False)
    def gz_sign_abrir(self, token, **kwargs):
        """Tela de assinatura."""
        _gz_sem_referer()
        if self._gz_robo():
            # Pré-visualização de link (WhatsApp, e-mail, antivírus): página
            # neutra, sem consultar o link e sem registrar visualização —
            # o robô não é a pessoa, e a trilha não pode dizer que ela viu.
            return request.render("gz_sign.portal_previa", {})
        signatario = self._gz_signatario(token)
        if not signatario:
            # Página explicativa, com status 404 (23/09/2026). A tela
            # genérica "página não encontrada" deixava o signatário sem
            # saber o que fazer — e o caso mais comum é o link SUBSTITUÍDO
            # por um reenvio. A mensagem é a MESMA para qualquer token
            # inválido: não confirma se aquele link um dia existiu.
            return request.render("gz_sign.portal_indisponivel", {
                "motivo": _(
                    "Este link não vale mais. Ele pode ter sido substituído "
                    "por um envio mais recente — procure o e-mail mais novo "
                    "ou peça um novo link a quem enviou o documento."),
            }, status=404)

        if signatario.state == "assinado":
            if signatario._gz_documento_assinado_vencido():
                return self._gz_link_vencido()
            return request.render("gz_sign.portal_concluido", {
                "signatario": signatario, "pedido": signatario.request_id,
                "token": token})
        pode, motivo = signatario._gz_link_valido()
        if not pode:
            return request.render("gz_sign.portal_indisponivel", {
                "signatario": signatario,
                "motivo": motivo,
            })

        # Primeira abertura vira registro. Saber que a pessoa VIU o
        # documento antes de assinar é parte da trilha.
        if not signatario.aberto_em:
            signatario.sudo().aberto_em = fields.Datetime.now()
        if signatario.state == "pendente":
            signatario.sudo().state = "visualizado"
            signatario.request_id._gz_log(
                "visualizado", signatario=signatario, ip=self._gz_ip())

        return request.render("gz_sign.portal_assinar", {
            "signatario": signatario,
            "pedido": signatario.request_id,
            "token": token,
        })

    # `website=True` (FM1c): a página neutra do link vencido usa o layout do site.
    @http.route("/gz/sign/<string:token>/documento", type="http",
                auth="public", website=True, sitemap=False)
    def gz_sign_documento(self, token, **kwargs):
        """Baixa o PDF a ser assinado."""
        _gz_sem_referer()
        if self._gz_robo():
            # FN2 (21/10/2026): a prévia do link (WhatsApp, Telegram, Slack, antivírus, HEAD)
            # recebe uma página neutra com título — SEM consultar o token, sem dado nenhum do
            # documento e sem registrar "baixado": o robô não é a pessoa. Antes ele recebia o
            # PDF (e a trilha dizia que a pessoa baixou) ou, buscando no envio da fila — o token
            # novo ainda não gravado —, a "Page Not Found" do site no cartão da mensagem.
            return request.render("gz_sign.portal_previa_documento", {})
        signatario = self._gz_signatario(token)
        if not signatario:
            return self._gz_documento_indisponivel()
        # MESMA GUARDA das outras rotas. Sem ela, o PDF continuava
        # sendo servido depois de o pedido ser cancelado ou o prazo
        # vencer — e o que trafega aqui é termo de consentimento e
        # contrato de trabalho.
        if signatario._gz_documento_assinado_vencido():
            return self._gz_link_vencido()          # FM1c: depois do prazo, nada do documento
        pode, motivo = signatario._gz_link_valido()
        if not pode and signatario.state != "assinado":
            # Quem JÁ assinou mantém acesso ao que assinou: recusar seria
            # tirar da pessoa o documento do próprio ato.
            # O mesmo motivo que `/gz/sign/<token>` mostra a esse link (FN2).
            return self._gz_documento_indisponivel(motivo)
        pedido = signatario.request_id
        final = signatario.state == "assinado" and pedido.state == \
            "assinado" and pedido.documento_assinado
        if final:
            pedido._gz_log("baixado", signatario=signatario, ip=self._gz_ip(),
                           notas=_("Documento final, pelo link de quem "
                                   "assinou"))
            return request.make_response(
                base64.b64decode(pedido.documento_assinado), headers=[
                    ("Content-Type", "application/pdf"),
                    ("Content-Disposition", content_disposition(
                        pedido.documento_assinado_nome or "assinado.pdf",
                        "attachment"))])
        if not pedido.documento:
            return self._gz_documento_indisponivel(
                _("O documento ainda não está disponível. Peça um novo link a quem o enviou."))
        if not signatario.documento_aberto:
            pedido._gz_log("baixado", signatario=signatario, ip=self._gz_ip())
            if signatario.state != "assinado":
                signatario.sudo().documento_aberto = True
        # `content_disposition` nativo: o nome cru no cabeçalho quebrava o
        # download com aspas ou caracteres fora do latin-1 (travessão).
        return request.make_response(
            base64.b64decode(pedido.documento),
            headers=[
                ("Content-Type", "application/pdf"),
                ("Content-Disposition", content_disposition(
                    pedido.documento_nome or "documento.pdf", "inline")),
            ])

    @http.route("/gz/sign/<string:token>/assinar", type="http",
                auth="public", methods=["POST"], csrf=False,
                website=True, sitemap=False)
    def gz_sign_assinar(self, token, **post):
        """Recebe a assinatura.

        `csrf=False` porque a página é pública e sem sessão — o token da
        URL é o que autoriza, e ele já é secreto.
        """
        _gz_sem_referer()
        signatario = self._gz_signatario(token)
        if not signatario:
            return request.not_found()

        pode, motivo = signatario._gz_link_valido()
        if not pode:
            return request.render("gz_sign.portal_indisponivel", {
                "signatario": signatario, "motivo": motivo})

        desenho = (post.get("assinatura") or "").strip()
        aceite = (post.get("aceite") or "").strip()
        if not desenho and not aceite:
            return request.render("gz_sign.portal_assinar", {
                "signatario": signatario,
                "pedido": signatario.request_id,
                "token": token,
                "erro": _("Desenhe a assinatura ou digite seu nome "
                          "completo para confirmar."),
            })

        # CONFERÊNCIA DO DOCUMENTO quando o signatário tem CPF/CNPJ
        # cadastrado: impede que alguém que recebeu o link por engano
        # assine no lugar do titular.
        # "Li o documento e concordo" obrigatório, se configurado.
        if request.env["gz.sign.config"].sudo().gz_ler()[
                "leitura_obrigatoria"] and not post.get("conferido"):
            return request.render("gz_sign.portal_assinar", {
                "signatario": signatario,
                "pedido": signatario.request_id,
                "token": token,
                "erro": _("Marque que leu o documento e concorda com o "
                          "conteúdo para assinar."),
            })
        if signatario.documento:
            # Letras e números: o CNPJ alfanumérico (Receita, 2026) também
            # confere — o mesmo critério do validador nativo do contato.
            informado = "".join(
                ch for ch in (post.get("documento") or "").upper()
                if ch.isalnum())
            esperado = "".join(
                ch for ch in signatario.documento.upper() if ch.isalnum())
            if esperado and informado != esperado:
                return request.render("gz_sign.portal_assinar", {
                    "signatario": signatario,
                    "pedido": signatario.request_id,
                    "token": token,
                    "erro": _("O CPF/CNPJ informado não confere com o "
                              "do signatário deste documento."),
                })

        # CÓDIGO DE CONFIRMAÇÃO (23/09/2026). Ao clicar em Assinar, o
        # código vai por e-mail (e WhatsApp, se o pedido pedir); a mesma
        # tela volta com o campo do código e a assinatura preservada.
        # "Reenviar código" é outro botão do mesmo formulário.
        pedido = signatario.request_id
        erro = self._gz_receber_anexos(signatario, pedido)
        if not erro and post.get("percorrido") and \
                not signatario.documento_percorrido:
            signatario.sudo().documento_percorrido = True
        if not erro and request.env["gz.sign.config"].sudo().gz_ler()[
                "percorrer_documento"] and not signatario.documento_percorrido:
            erro = _("Percorra o documento até a última página antes de "
                     "assinar.")
        if erro:
            return request.render("gz_sign.portal_assinar", {
                "signatario": signatario, "pedido": pedido, "token": token,
                "erro": erro})
        if pedido.exigir_codigo:
            codigo = (post.get("codigo") or "").strip()
            valores = {"signatario": signatario, "pedido": pedido,
                       "token": token, "etapa_codigo": True,
                       "valores": {"assinatura": desenho, "aceite": aceite,
                                   "documento": post.get("documento") or "",
                                   "conferido": post.get("conferido") or ""}}
            if post.get("reenviar") or not codigo:
                _ok, aviso = signatario.gz_enviar_codigo()
                valores["aviso"] = aviso
                return request.render("gz_sign.portal_assinar", valores)
            ok, erro = signatario.gz_conferir_codigo(codigo)
            if not ok:
                valores["erro"] = erro
                return request.render("gz_sign.portal_assinar", valores)

        agente = request.httprequest.headers.get("User-Agent", "")
        if agente:
            signatario.sudo().user_agent = agente[:255]

        imagem = False
        if desenho and desenho.startswith("data:image"):
            try:
                imagem = desenho.split(",", 1)[1].encode()
            except (IndexError, ValueError):
                imagem = False

        registrado = signatario._gz_registrar_assinatura(
            assinatura=imagem,
            aceite=aceite or None,
            ip=self._gz_ip(),
            documento_conferido=bool(post.get("conferido")))
        if registrado is False:
            # Outro clique (ou aba) já decidiu: não se assina duas vezes.
            return request.render("gz_sign.portal_indisponivel", {
                "motivo": _("Esta assinatura já foi registrada.")})

        return request.render("gz_sign.portal_concluido", {
            "signatario": signatario,
            "pedido": signatario.request_id,
            "token": token,
        })

    @http.route("/gz/sign/<string:token>/recusar", type="http",
                auth="public", methods=["POST"], csrf=False,
                website=True, sitemap=False)
    def gz_sign_recusar(self, token, **post):
        """Recusa com motivo — que também é informação."""
        _gz_sem_referer()
        signatario = self._gz_signatario(token)
        if not signatario:
            return request.not_found()
        pode, motivo_bloqueio = signatario._gz_link_valido()
        if not pode:
            return request.render("gz_sign.portal_indisponivel", {
                "signatario": signatario, "motivo": motivo_bloqueio})

        motivo = (post.get("motivo") or "").strip()
        if not motivo:
            return request.render("gz_sign.portal_assinar", {
                "signatario": signatario,
                "pedido": signatario.request_id,
                "token": token,
                "erro": _("Informe o motivo da recusa. Sem ele, quem "
                          "enviou não sabe o que corrigir."),
            })
        if signatario._gz_registrar_recusa(motivo, ip=self._gz_ip()) is False:
            return request.render("gz_sign.portal_indisponivel", {
                "motivo": _("Este documento já teve sua manifestação "
                            "registrada.")})
        return request.render("gz_sign.portal_concluido", {
            "signatario": signatario,
            "pedido": signatario.request_id,
            "recusado": True,
        })


# ─────────────────────────────────────────────────────────────────────
# TRILHA NA ASSINATURA NATIVA — pendente de verificação
#
# A ideia: estender `/my/orders/<id>/accept` do módulo `sale` para que
# toda assinatura feita na tela nativa gere um `gz.sign.request` com IP,
# hash e log — sem trocar a tela que o cliente conhece.
#
# NÃO ESTÁ IMPLEMENTADO porque exige conferir no FONTE do Odoo 19:
# o nome exato da rota, o `type` do endpoint (jsonrpc ou http) e a
# assinatura do método `portal_quote_accept`. Escrever isso de memória
# produziria uma rota que sobrescreve a nativa com parâmetros errados —
# e o sintoma seria o cliente não conseguir assinar, descoberto por ele
# e não por nós.
#
# Para implementar, conferir no container:
#
#   docker exec convsul_odoo cat \
#     /usr/lib/python3/dist-packages/odoo/addons/sale/controllers/portal.py \
#     | grep -A 12 "orders/<int:order_id>/accept"
#
# Enquanto isso, `_gz_sign_registrar_nativa` já existe em
# `gz_sign_nativo.py` e pode ser chamado de uma automação ou à mão.
# ─────────────────────────────────────────────────────────────────────


class GzSignVerificacao(http.Controller):
    """Verificação pública da autenticidade (23/09/2026).

    Qualquer pessoa — juiz, auditor, o próprio signatário — confere pelo
    código impresso no PDF (ou pelo QR). Mostra o que prova autenticidade
    e nada além: CPF mascarado, sem e-mail, sem telefone, sem o conteúdo
    do documento. Rota fora de /gz/sign/ para não colidir com o token.
    """

    @staticmethod
    def _gz_mascarar(documento):
        digitos = "".join(ch for ch in (documento or "") if ch.isdigit())
        if len(digitos) == 11:
            return "***.%s.%s-**" % (digitos[3:6], digitos[6:9])
        if len(digitos) == 14:
            return "**.%s.%s/****-**" % (digitos[2:5], digitos[5:8])
        return ""

    def _gz_pedido(self, codigo):
        if not codigo or len(codigo) < 8:
            return request.env["gz.sign.request"]
        return request.env["gz.sign.request"].sudo().search(
            [("codigo_verificacao", "=", codigo)], limit=1)

    def _gz_render(self, pedido, codigo, resultado=None):
        return request.render("gz_sign.verificar_documento", {
            "pedido": pedido, "codigo": codigo, "resultado": resultado,
            "mascarar": self._gz_mascarar,
        }, status=200 if pedido else 404)

    @http.route(["/gz/verificar", "/gz/verificar/<string:codigo>"],
                type="http", auth="public", website=True, sitemap=False,
                methods=["GET"])
    def gz_verificar(self, codigo=None, **kw):
        _gz_sem_referer()
        codigo = (codigo or kw.get("codigo") or "").strip()
        if not codigo:
            return request.render("gz_sign.verificar_documento", {
                "pedido": False, "codigo": "", "resultado": None,
                "mascarar": self._gz_mascarar})
        return self._gz_render(self._gz_pedido(codigo), codigo)

    @http.route("/gz/verificar/<string:codigo>/arquivo", type="http",
                auth="public", website=True, sitemap=False,
                methods=["POST"], csrf=False)
    def gz_verificar_arquivo(self, codigo, arquivo=None, **kw):
        """Compara o PDF em mãos com o emitido — pelo SHA-256."""
        _gz_sem_referer()
        pedido = self._gz_pedido(codigo)
        if not pedido:
            return self._gz_render(pedido, codigo)
        conteudo = arquivo.read() if arquivo else b""
        if not conteudo or len(conteudo) > 15 * 1024 * 1024:
            return self._gz_render(pedido, codigo, "vazio")
        digest = hashlib.sha256(conteudo).hexdigest()
        if digest == pedido.documento_assinado_hash:
            resultado = "final"
        elif digest == pedido.documento_hash:
            resultado = "original"
        else:
            resultado = "diferente"
        return self._gz_render(pedido, codigo, resultado)


class GzSignCofre(http.Controller):
    """Pacote ZIP do Cofre — só para quem gerencia assinaturas."""

    @http.route("/gz/sign/cofre/zip/<int:relatorio_id>", type="http",
                auth="user", methods=["GET"])
    def gz_cofre_zip(self, relatorio_id, **kw):
        import io
        import zipfile
        if not request.env.user.has_group("gz_sign.group_gz_sign_manager"):
            return request.not_found()
        relatorio = request.env["gz.sign.cofre.relatorio"].browse(
            relatorio_id).exists()
        if not relatorio or relatorio.create_uid != request.env.user:
            return request.not_found()
        documentos = relatorio._gz_documentos()
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as pacote:
            for doc in documentos:
                if not doc.documento_assinado:
                    continue
                nome = "%s_%s_%s" % (
                    doc.data_conclusao.strftime("%Y-%m-%d"),
                    (doc.name or "").replace("/", "-"),
                    doc.documento_assinado_nome or "documento.pdf")
                pacote.writestr(nome, base64.b64decode(doc.documento_assinado))
                doc.sudo()._gz_log("baixado", notas=_(
                    "Incluído no pacote do Cofre por %s")
                    % request.env.user.name)
        nome_zip = "cofre_%s_a_%s.zip" % (relatorio.data_inicio,
                                          relatorio.data_fim)
        return request.make_response(buffer.getvalue(), headers=[
            ("Content-Type", "application/zip"),
            ("Content-Disposition", content_disposition(nome_zip))])

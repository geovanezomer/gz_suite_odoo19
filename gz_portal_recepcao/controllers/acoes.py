# -*- coding: utf-8 -*-
"""Os atos do R2 da Gestão de Contratos (as rotas que gravam), em /recepcao/contratos.

Toda rota passa pela MESMA porta do R1 (`porta`, de `area.py`; a varredura `test_r1_porta`
reprova rota sem ela): o mesmo 404 neutro para quem não é da área, para o pedido de outra unidade e
para o id forjado. Depois da porta, o pedido é lido pelo domínio da unidade (`gz.recepcao.porta`) e
o ato é do modelo (`gz.recepcao.acao`, `gz.recepcao.contrato`): trava o pedido, código de ato,
savepoint, mensagens só pela fila.

* Os formulários que gravam são POST com o token do formulário do Odoo (CSRF) e um código de ato
  novo a cada página (contra o duplo clique e a repetição da rede).
* Depois do ato: 303 para a página de destino com um CÓDIGO de aviso (nunca texto livre na URL).
* O número do associado nunca vai para o HTML: o "Conversar no WhatsApp" é um POST que registra e
  redireciona para o wa.me; o "Ligar" mostra o número só depois do clique, registrado.
* A captura no balcão (câmera ou arquivo) é a única página com a câmera liberada
  (`Permissions-Policy: camera=(self)`); o Contrato de Dependentes também (as fotos da pessoa).
"""
import re
from urllib.parse import urlencode

from odoo import http
from odoo.http import content_disposition, request

from ..models.acoes import MOTIVOS, TEXTO_MUDOU
from ..models.consultas import FOTOS_DA_AREA, RESULTADOS_LIGACAO, ROTULO_FOTO
from .area import AREA, TIPOS_DE_FOTO, GzRecepcaoArea, _numero, porta

#: o maior arquivo aceito na captura (a própria captura confere o limite dela depois)
ARQUIVO_MAXIMO = 12 * 1024 * 1024
#: as respostas do checklist da conferência (c1, c2, …; CLI-8: o aviso da idade é item a mais)
ITEM_DO_CHECKLIST = re.compile(r"c[1-9][0-9]?")
CAMERA = "camera=(self), microphone=(), geolocation=()"


def politica_camera(resposta, csp=None):
    """A página que usa a câmera do balcão (e, no contrato, a busca do CEP): a política dela."""
    from .area import CSP_PAGINA
    resposta.headers["X-Gz-Politica"] = "1"
    resposta.headers["Permissions-Policy"] = CAMERA
    resposta.headers["Content-Security-Policy"] = csp or CSP_PAGINA
    return resposta


class GzRecepcaoAcoes(GzRecepcaoArea):

    # ── utilidades ─────────────────────────────────────────────────────
    def _gz_acao(self, ator):
        return self._gz_ambiente(ator)["gz.recepcao.acao"]

    def _gz_ped(self, ator, ref, historico=False):
        Porta = request.env["gz.recepcao.porta"]
        if historico:
            return Porta._gz_pedido_historico(ator, _numero(ref))
        return Porta._gz_pedido(ator, _numero(ref))

    def _gz_saiu(self, ator, ref, aba=None):
        """O pedido não está mais aberto: se ele é da unidade e foi resolvido (outra recepcionista,
        o duplo clique, a repetição da rede), a lista com o aviso; senão, a página neutra."""
        if request.env["gz.recepcao.porta"]._gz_pedido_historico(ator, _numero(ref)):
            return self._gz_ir(AREA, "saiu", **({"aba": aba} if aba else {}))
        return self._gz_neutro()

    @staticmethod
    def _gz_ir(destino, aviso=None, **parametros):
        if aviso:
            parametros["aviso"] = aviso
        url = destino + ("?%s" % urlencode(parametros) if parametros else "")
        return request.redirect(url, code=303)

    def _gz_depois(self, resultado, destino, aviso, **parametros):
        """O destino de um ato que deu certo (ou que já tinha sido feito)."""
        return self._gz_ir(destino, "repetido" if resultado.get("repetido") else aviso,
                           **parametros)

    def _gz_pagina_do_ato(self, ator, pedido, modelo, erro="", **extra):
        Consulta = self._gz_ambiente(ator)["gz.recepcao.consulta"]
        ficha = Consulta._gz_ficha(pedido)
        return request.render("gz_portal_recepcao.%s" % modelo, self._gz_valores(
            ator, ficha=ficha, erro=erro, titulo="%s · Gestão de Contratos" % ficha["numero"],
            **extra))

    # ── aprovar ─────────────────────────────────────────────────────────
    @http.route(AREA + "/pedido/<string:ref>/aprovar", type="http", auth="user", website=False,
                sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_aprovar(self, ator, ref, versao=None, ato=None, **kw):
        # obra 0811 (item 1, R-SEG): o Aprovar tem teto por hora
        excesso = self._gz_teto(ator, "aprovou", texto="Muitas aprovações nesta hora. Espere um "
                                                       "pouco e tente de novo.")
        if excesso:
            return excesso
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_saiu(ator, ref)
        # CLI-8 (pacote 0811p): o checklist pode ter itens a mais (o aviso da idade de cada
        # dependente, `_gz_itens_checklist`) — c1, c2, … quantos a ficha tiver
        respostas = {chave: valor for chave, valor in kw.items()
                     if (chave in ("uc4", "mesma_pessoa") or ITEM_DO_CHECKLIST.fullmatch(chave))
                     and isinstance(valor, str)}
        resultado = self._gz_acao(ator)._gz_aprovar(ator, pedido, versao, respostas, ato)
        Consulta = self._gz_ambiente(ator)["gz.recepcao.consulta"]
        if resultado["ok"]:
            if resultado.get("repetido"):
                return self._gz_ir(AREA, "repetido")
            # FR8: "Aprovar e abrir o próximo" — o próximo de "Para conferir", na ordem da lista
            proximo = Consulta._gz_proximo_conferir(ator.unidade, pedido)
            # 2611a (decisão 5): termo em papel — sem mensagem ao associado, a recepção liga
            aviso = "aprovado_papel" if resultado.get("papel") else "aprovado"
            if proximo:
                return self._gz_ir(AREA + "/pedido/%d" % proximo.id, aviso, ap=pedido.id)
            return self._gz_ir(AREA, aviso, ap=pedido.id, zerada=1)
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_ir(AREA, "saiu")
        ficha = Consulta._gz_ficha(pedido)
        for foto in ficha["fotos"]:
            foto["visor"] = foto["url"]
        # 2611a (UX-06): o pedido MUDOU desde que a página abriu — as marcas não valem mais (a
        # foto nova tem de ser vista e conferida de novo)
        if TEXTO_MUDOU[:40] in (resultado["erro"] or ""):
            respostas = {}
        return request.render("gz_portal_recepcao.pedido", self._gz_valores(
            ator, **self._gz_valores_pedido(ator, pedido, ficha, erro=resultado["erro"],
                                            respostas=respostas)))

    # ── "Algo não confere…" ─────────────────────────────────────────────
    @http.route(AREA + "/pedido/<string:ref>/algo", type="http", auth="user", website=False,
                sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_algo(self, ator, ref, **kw):
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_neutro()
        return self._gz_pagina_do_ato(ator, pedido, "algo")

    @http.route(AREA + "/pedido/<string:ref>/foto_nova", type="http", auth="user", website=False,
                sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_foto_nova(self, ator, ref, ato=None, observacao=None, **kw):
        pedido = self._gz_ped(ator, ref)
        if not pedido or pedido.tipo != "cadastro":
            return self._gz_saiu(ator, ref) if not pedido else self._gz_neutro()
        Acao = self._gz_acao(ator)
        erro = ""
        if request.httprequest.method == "POST":
            campos = [campo for campo in FOTOS_DA_AREA if kw.get(campo) == "1"]
            resultado = Acao._gz_pedir_foto(ator, pedido, campos, observacao, ato)
            if resultado["ok"]:
                return self._gz_depois(resultado, AREA, "foto_pedida")
            erro = resultado["erro"]
        previa = Acao._gz_previa(pedido, "documento_pedido",
                                 {"pedidos": list(dict(Acao._gz_fotos_que_pode_pedir(pedido))),
                                  "observacao": ""})
        return self._gz_pagina_do_ato(ator, pedido, "foto_nova", erro=erro,
                                      opcoes=Acao._gz_fotos_que_pode_pedir(pedido), previa=previa)

    @http.route(AREA + "/pedido/<string:ref>/nao_aprovar", type="http", auth="user",
                website=False, sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_nao_aprovar(self, ator, ref, ato=None, motivo=None, texto=None, **kw):
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_saiu(ator, ref)
        Acao = self._gz_acao(ator)
        erro = ""
        if request.httprequest.method == "POST":
            resultado = Acao._gz_nao_aprovar(ator, pedido, motivo, texto, ato)
            if resultado["ok"]:
                return self._gz_depois(resultado, AREA, "nao_aprovado")
            erro = resultado["erro"]
        motivos = []
        for codigo, rotulo, acao, frase in MOTIVOS:
            momento = "cancelado" if acao == "cancelar" else "recusado"
            motivos.append({"codigo": codigo, "rotulo": rotulo, "escrever": not frase,
                            "previa": Acao._gz_previa(pedido, momento, {
                                "motivo": frase or "[o motivo que você escrever]"})})
        return self._gz_pagina_do_ato(ator, pedido, "nao_aprovar", erro=erro, motivos=motivos,
                                      escolhido=motivo if isinstance(motivo, str) else "",
                                      texto=texto if isinstance(texto, str) else "")

    @http.route(AREA + "/pedido/<string:ref>/nao_fui_eu", type="http", auth="user",
                website=False, sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_nao_fui_eu(self, ator, ref, ato=None, **kw):
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_saiu(ator, ref)
        erro = ""
        if request.httprequest.method == "POST":
            resultado = self._gz_acao(ator)._gz_nao_fui_eu(ator, pedido, ato)
            if resultado["ok"]:
                return self._gz_depois(resultado, AREA, "bloqueado", aba="resolvidos")
            erro = resultado["erro"]
        return self._gz_pagina_do_ato(ator, pedido, "nao_fui_eu", erro=erro)

    # ── Esperando: reenviar e capturar ──────────────────────────────────
    @http.route(AREA + "/pedido/<string:ref>/reenviar", type="http", auth="user", website=False,
                sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_reenviar(self, ator, ref, ato=None, volta=None, **kw):
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_saiu(ator, ref)
        resultado = self._gz_acao(ator)._gz_reenviar(ator, pedido, ato)
        destino = AREA + "/contrato/%d" % pedido.id if volta == "contrato" else AREA
        parametros = {} if volta == "contrato" else {
            "aba": "ligar" if volta == "ligar" else "esperando"}
        if resultado["ok"]:
            return self._gz_depois(resultado, destino, "reenviado", **parametros)
        return self._gz_mensagem(ator, resultado["erro"], destino, parametros)

    # ── 2611a: resolver na ficha o que barrava o Aprovar ───────────────
    def _gz_resolver_resposta(self, ator, pedido, resultado, aviso):
        destino = AREA + "/pedido/%d" % pedido.id
        if resultado["ok"]:
            return self._gz_depois(resultado, destino, aviso)
        return self._gz_mensagem(ator, resultado["erro"], destino)

    @http.route(AREA + "/pedido/<string:ref>/tirar/<int:linha>", type="http", auth="user",
                website=False, sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_tirar(self, ator, ref, linha, ato=None, **kw):
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_saiu(ator, ref)
        return self._gz_resolver_resposta(
            ator, pedido, self._gz_acao(ator)._gz_tirar_do_pedido(ator, pedido, linha, ato),
            "tirado")

    @http.route(AREA + "/pedido/<string:ref>/usar_cadastro/<int:linha>", type="http",
                auth="user", website=False, sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_usar_cadastro(self, ator, ref, linha, ato=None, conferiu=None, **kw):
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_saiu(ator, ref)
        return self._gz_resolver_resposta(
            ator, pedido, self._gz_acao(ator)._gz_usar_cadastro(
                ator, pedido, linha, conferiu if isinstance(conferiu, str) else "", ato),
            "cadastro_ligado")

    @http.route(AREA + "/pedido/<string:ref>/confirmar_troca", type="http", auth="user",
                website=False, sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_confirmar_troca(self, ator, ref, ato=None, conferiu=None, **kw):
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_saiu(ator, ref)
        return self._gz_resolver_resposta(
            ator, pedido, self._gz_acao(ator)._gz_confirmar_troca(
                ator, pedido, conferiu if isinstance(conferiu, str) else "", ato),
            "troca_confirmada")

    @http.route(AREA + "/pedido/<string:ref>/liberar_codigo", type="http", auth="user",
                website=False, sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_liberar_codigo(self, ator, ref, ato=None, **kw):
        """28/10/2026 (dono): o associado atingiu o limite de códigos — liberar na hora."""
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_saiu(ator, ref)
        resultado = self._gz_acao(ator)._gz_liberar_codigo(ator, pedido, ato)
        destino = AREA + "/pedido/%d" % pedido.id
        if resultado["ok"]:
            return self._gz_depois(resultado, destino, "codigo_liberado")
        return self._gz_mensagem(ator, resultado["erro"], destino)

    def _gz_mensagem(self, ator, texto, destino, parametros=None):
        """A página curta de "não deu" de um ato (o texto do servidor e o caminho de volta)."""
        voltar = destino + ("?%s" % urlencode(parametros) if parametros else "")
        return request.render("gz_portal_recepcao.mensagem", self._gz_valores(
            ator, texto=texto, voltar=voltar))

    @http.route(AREA + "/pedido/<string:ref>/capturar", type="http", auth="user", website=False,
                sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_capturar(self, ator, ref, ato=None, campo=None, arquivo=None, **kw):
        pedido = self._gz_ped(ator, ref)
        if not pedido or pedido.tipo != "cadastro":
            return self._gz_saiu(ator, ref) if not pedido else self._gz_neutro()
        erro = ""
        if request.httprequest.method == "POST":
            bruto = b""
            if arquivo is not None and hasattr(arquivo, "read"):
                bruto = arquivo.read(ARQUIVO_MAXIMO + 1)
            if len(bruto) > ARQUIVO_MAXIMO:
                erro = "A foto é grande demais. Tire de novo, mais de perto."
            else:
                resultado = self._gz_acao(ator)._gz_capturar(ator, pedido, campo, bruto, ato)
                if resultado["ok"]:
                    if request.httprequest.headers.get("Accept", "").startswith("application/json"):
                        return request.make_json_response({"ok": True})
                    return self._gz_depois(resultado, AREA + "/pedido/%d/capturar" % pedido.id,
                                           "capturado")
                erro = resultado["erro"]
            if request.httprequest.headers.get("Accept", "").startswith("application/json"):
                return request.make_json_response({"ok": False, "erro": erro})
        rotulos = dict(pedido.FOTOS)
        faltam = pedido._gz_fotos_faltando()
        pedidas = [campo for campo in pedido._gz_docs_pedidos_lista() if campo not in faltam]
        opcoes = [{"campo": campo, "rotulo": rotulos.get(campo, ROTULO_FOTO.get(campo, campo)),
                   "falta": campo in faltam or campo in pedidas,
                   "tem": bool(pedido[campo])}
                  for campo in FOTOS_DA_AREA
                  if campo in faltam or campo in pedidas or pedido[campo]
                  or campo in ("foto_conta", "foto_documento")]
        resposta = self._gz_pagina_do_ato(ator, pedido, "capturar", erro=erro, opcoes=opcoes)
        return politica_camera(resposta)

    # ── FR12: substituir uma foto pela ficha ("Upload da …") ─────────────
    @http.route(AREA + "/pedido/<string:ref>/substituir", type="http", auth="user", website=False,
                sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_substituir(self, ator, ref, ato=None, campo=None, arquivo=None, **kw):
        pedido = self._gz_ped(ator, ref)
        if not pedido or pedido.tipo != "cadastro":
            return self._gz_saiu(ator, ref) if not pedido else self._gz_neutro()
        ficha = AREA + "/pedido/%d" % pedido.id
        bruto = b""
        if arquivo is not None and hasattr(arquivo, "read"):
            bruto = arquivo.read(ARQUIVO_MAXIMO + 1)
        if len(bruto) > ARQUIVO_MAXIMO:
            return self._gz_mensagem(ator, "O arquivo é grande demais. Tire a foto de novo, mais "
                                           "de perto, ou escolha um arquivo menor.", ficha)
        resultado = self._gz_acao(ator)._gz_substituir_foto(ator, pedido, campo, bruto, ato)
        if resultado["ok"]:
            return self._gz_depois(resultado, ficha, "foto_substituida")
        return self._gz_mensagem(ator, resultado["erro"], ficha)

    # ── Ligar ──────────────────────────────────────────────────────────
    @http.route(AREA + "/pedido/<string:ref>/ligacao", type="http", auth="user", website=False,
                sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_ligacao(self, ator, ref, ato=None, resultado=None, reenviar=None, motivo=None,
                      texto=None, **kw):
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_saiu(ator, ref)
        Acao = self._gz_acao(ator)
        Consulta = self._gz_ambiente(ator)["gz.recepcao.consulta"]
        if resultado == "declinou" and not motivo:
            # FR8: o motivo vem da página própria (lista fechada da unidade + texto curto)
            return self._gz_ir(AREA + "/pedido/%d/declinou" % pedido.id)
        if resultado == "fechou" and reenviar not in ("sim", "nao") \
                and Acao._gz_tipo_reenvio(pedido):
            # FR8: "Reenviar o link agora?" (sim/não) antes de registrar
            return request.render("gz_portal_recepcao.ligar_reenviar", self._gz_valores(
                ator, pedido_id=pedido.id, nome=Consulta._gz_nome(pedido),
                numero_pedido=pedido.name, titulo="Ligar · Gestão de Contratos"))
        feito = Acao._gz_ligacao(ator, pedido, resultado, ato, reenviar=reenviar, motivo=motivo,
                                 texto=texto)
        if not feito["ok"]:
            return self._gz_mensagem(ator, feito["erro"], AREA, {"aba": "ligar"})
        if feito.get("repetido"):
            return self._gz_ir(AREA, "repetido", aba="ligar")
        if resultado == "fechou" and feito.get("reenvio") not in (None, "ok"):
            return self._gz_mensagem(
                ator, "Ligação registrada: contrato fechado. O link NÃO foi reenviado: %s"
                % feito["reenvio"], AREA, {"aba": "ligar"})
        aviso = {"fechou": "ligacao_fechou_link" if feito.get("reenvio") == "ok"
                 else "ligacao_fechou", "declinou": "declinou",
                 # obra 0811 (item 13, PRD H1)
                 "numero_errado": "numero_errado"}.get(resultado, "ligacao_amanha")
        return self._gz_ir(AREA, aviso, aba="ligar")

    @http.route(AREA + "/pedido/<string:ref>/declinou", type="http", auth="user", website=False,
                sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_declinou(self, ator, ref, **kw):
        """FR8: "Atendeu e declinou do contrato" — o motivo (lista da unidade) e o texto curto."""
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_saiu(ator, ref)
        Consulta = self._gz_ambiente(ator)["gz.recepcao.consulta"]
        if not Consulta._gz_pode_ligar(ator.unidade, pedido):
            return self._gz_mensagem(ator, "Este pedido já saiu da lista de ligações.", AREA,
                                     {"aba": "ligar"})
        return request.render("gz_portal_recepcao.ligar_declinou", self._gz_valores(
            ator, pedido_id=pedido.id, nome=Consulta._gz_nome(pedido), numero_pedido=pedido.name,
            motivos=list(enumerate(ator.unidade._gz_rc_motivos_declinio())),
            titulo="Ligar · Gestão de Contratos"))

    @http.route(AREA + "/pedido/<string:ref>/telefone", type="http", auth="user", website=False,
                sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_telefone(self, ator, ref, **kw):
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_neutro()
        excesso = self._gz_teto(ator, "viu_telefone")
        if excesso:
            return excesso
        telefone = self._gz_acao(ator)._gz_telefone(ator, pedido)
        Consulta = self._gz_ambiente(ator)["gz.recepcao.consulta"]
        tela = Consulta._gz_ligar_tela(ator.unidade, pedido)
        # FR8: a tela "Ligar" única (aba Ligar e ficha do pedido atrasado)
        return request.render("gz_portal_recepcao.telefone", self._gz_valores(
            ator, telefone=telefone, nome=tela["nome"], numero_pedido=pedido.name,
            pedido_id=pedido.id, resultados=RESULTADOS_LIGACAO, tela=tela, retencao=False,
            titulo="Ligar · Gestão de Contratos"))

    # ── a gaveta: nova nota ─────────────────────────────────────────────
    @http.route(AREA + "/pedido/<string:ref>/nota", type="http", auth="user", website=False,
                sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_nota(self, ator, ref, ato=None, texto=None, fragmento=None, **kw):
        pedido = self._gz_ped(ator, ref, historico=True)
        if not pedido:
            return self._gz_neutro()
        resultado = self._gz_acao(ator)._gz_anotar(ator, pedido, texto, ato)
        dados = self._gz_ambiente(ator)["gz.recepcao.consulta"]._gz_historico(pedido, ator.unidade)
        valores = self._gz_valores(ator, historico=dados, pedido_id=pedido.id,
                                   erro_nota="" if resultado["ok"] else resultado["erro"],
                                   nota_texto="" if resultado["ok"] else (texto or "")[:1000],
                                   nota_salva=resultado["ok"])
        if fragmento == "1":
            return request.render("gz_portal_recepcao.gaveta_conteudo", valores)
        if resultado["ok"]:
            return self._gz_depois(resultado, AREA + "/pedido/%d/historico" % pedido.id, "nota")
        return request.render("gz_portal_recepcao.gaveta_pagina", valores)

    # ── WhatsApp (o número nunca vai à página) ──────────────────────────
    @http.route(AREA + "/pedido/<string:ref>/whatsapp", type="http", auth="user", website=False,
                sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_whatsapp(self, ator, ref, **kw):
        # 27/10/2026: o telefone dos Concluídos abre a conversa sem texto (pedido já resolvido)
        sem_texto = kw.get("sem_texto") == "1"
        pedido = self._gz_ped(ator, ref, historico=sem_texto)
        if not pedido:
            return self._gz_neutro()
        excesso = self._gz_teto(ator, "whatsapp")
        if excesso:
            return excesso
        url, motivo = self._gz_acao(ator)._gz_whatsapp(ator, pedido, sem_texto=sem_texto)
        if not url:
            return self._gz_mensagem(ator, motivo, AREA + "/pedido/%d" % pedido.id)
        return request.redirect(url, code=303, local=False)

    # ── 2ª via do contrato ─────────────────────────────────────────────
    @http.route(AREA + "/pedido/<string:ref>/contrato", type="http", auth="user", website=False,
                sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_contrato_pdf(self, ator, ref, **kw):
        pedido = self._gz_ped(ator, ref, historico=True)
        if not pedido:
            return self._gz_neutro()
        excesso = self._gz_teto(ator, "baixou_contrato")
        if excesso:
            return excesso
        conteudo, nome = self._gz_acao(ator)._gz_contrato_pdf(ator, pedido)
        if not conteudo:
            return self._gz_neutro()
        # FR9: o termo assinado em papel pode ser a foto do papel (JPEG/PNG).
        from odoo.tools.mimetypes import guess_mimetype
        tipo = guess_mimetype(conteudo, default="application/pdf")
        resposta = request.make_response(conteudo, headers=[
            ("Content-Type", tipo if tipo in TIPOS_DE_FOTO else "application/pdf"),
            ("Content-Length", str(len(conteudo))),
            ("Content-Disposition", content_disposition(nome, "attachment"))])
        return self._gz_privado(resposta, csp="default-src 'none'; frame-ancestors 'none'")

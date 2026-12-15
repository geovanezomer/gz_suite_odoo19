# -*- coding: utf-8 -*-
"""Obra 0811 (lote R-FAM): as rotas da FICHA DA FAMÍLIA (O2; PRD §2.1; CD-V5) e dos atos que moram
nela — "Registrar para o gestor" (item 16a), "Completar CPF" (Q5), "Contratos desta família" (item 15)
— e o "Abrir um Contrato novo para {nome}" (BUG-11: o Contrato novo preenchido por `?de=`).

Toda rota passa pela MESMA porta (`porta`; a varredura `test_r1_porta` reprova rota sem ela): a
família é lida pelo vínculo do TITULAR com o domínio da unidade (`gz.recepcao.porta._gz_familia`) e o
pedido pela porta de sempre; o id forjado, de outra unidade ou de ninguém dá o MESMO 404 neutro. Os
ids da URL vêm como texto e passam por `_numero` (só dígitos ASCII, até 9): o endereço é
`/recepcao/contratos/familia/<id do vínculo do titular>` (CD-V5), e número enorme ou com dígito
Unicode vira a página neutra, nunca 500. Formulários que gravam: POST com o token do Odoo e um código
de ato novo a cada página; o resultado volta por 303 com um CÓDIGO de aviso (nunca texto na URL).

Cadeia dos controladores: herda o último que existe hoje (`GzRecepcaoContratosVCtl`, L4); no Odoo 19, as
folhas da mesma raiz se juntam numa classe só (`odoo/http.py`, `_generate_routing_rules`:
`type(nome, tuple(reversed(folhas)), {})`), então este arquivo não duplica rota ao lado dos outros
controladores novos da obra.

Sem atos novos no registro da área: abrir a ficha conta como "abriu_pedido" (ela mostra o CPF e o
celular inteiros) e a 2ª via como "baixou_contrato"; os atos que gravam deixam a trilha onde ela já
mora (o registro para o gestor e a tarefa, a nota do CPF no cadastro, a fila do WhatsApp e a cópia).
Depois de um ato, a ficha recebe só o CÓDIGO (`feito`), com o texto fixo daqui (`FEITOS`).
"""
from odoo import http
from odoo.http import content_disposition, request

from odoo.addons.gz_clinica_adesao.models.higiene import nome_seguro

from .acoes import ARQUIVO_MAXIMO
from .area import AREA, CAMPO_CPF_INTEIRO, TIPOS_DE_FOTO, _numero, porta
from .contratos_v import GzRecepcaoContratosVCtl

FAMILIA = AREA + "/familia"
ERRO_ARQUIVO = ("O arquivo é grande demais. Tire a foto de novo, mais de perto, ou escolha um "
                "arquivo menor.")
#: o aviso da ficha depois de um ato (só o código vem na URL)
FEITOS = {
    "cpf": "CPF completado. Nenhum termo novo foi gerado e nenhuma mensagem foi enviada.",
    "copia": "2ª via registrada para envio ao WhatsApp de quem assinou (pela fila).",
    "nao_pediu": "Pronto: a cópia não sai mais e o link dela parou de abrir.",
    # O2B (C5, D7): a recepção prepara, o gestor conclui
    "transferencia": "Transferência enviada ao gestor. Ele confere os documentos e conclui; até "
                     "lá, nada muda no contrato.",
    # O3T3A (D2): o Editar só com dado livre (endereço, sexo, grafia do nome)
    "dados_livres": "Dados atualizados, sem termo. O antes e o depois ficam no histórico do "
                    "contrato; nenhuma mensagem foi enviada.",
}


class GzRecepcaoFamiliaCtl(GzRecepcaoContratosVCtl):

    # ── utilidades ─────────────────────────────────────────────────────
    def _gz_fam_env(self, ator):
        return self._gz_ambiente(ator)["gz.recepcao.familia"]

    def _gz_fam(self, ator, ref):
        return request.env["gz.recepcao.porta"]._gz_familia(ator, _numero(ref))

    @staticmethod
    def _gz_arquivo(campo):
        """(bytes, grande?) do arquivo `campo` do formulário multipart."""
        arquivo = request.httprequest.files.get(campo)
        if not arquivo or not arquivo.filename:
            return b"", False
        bruto = arquivo.read(ARQUIVO_MAXIMO + 1)
        return (b"", True) if len(bruto) > ARQUIVO_MAXIMO else (bruto, False)

    # ── a ficha da família ─────────────────────────────────────────────
    @http.route(FAMILIA + "/<string:ref>", type="http", auth="user", website=False,
                sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_familia(self, ator, ref, pessoa=None, todos=None, feito=None, **kw):
        titular = self._gz_fam(ator, ref)
        if not titular:
            return self._gz_neutro()
        excesso = self._gz_teto(ator, "abriu_pedido")
        if excesso:
            return excesso
        ficha = self._gz_fam_env(ator)._gz_ficha(ator.unidade, titular, destaque_id=_numero(pessoa),
                                                 todos=todos == "1")
        # a ficha mostra o CPF e o celular inteiros: a abertura diz isso no registro (FR6)
        self._gz_log()._gz_registrar("abriu_pedido", empresa=ator.unidade,
                                     campo=CAMPO_CPF_INTEIRO)
        return request.render("gz_portal_recepcao.familia", self._gz_valores(
            ator, f=ficha, feito=FEITOS.get(feito) or "",
            titulo="%s · Gestão de Contratos" % ficha["nome"]))

    # ── Registrar para o gestor (item 16a) ─────────────────────────────
    def _gz_gestor_pagina(self, ator, titular=None, pedido=None, erro="", v=None):
        Familia = self._gz_fam_env(ator)
        janela = Familia._gz_janela_gestor(ator.unidade, titular=titular, pedido=pedido,
                                           motivo=(v or {}).get("motivo"))
        if titular:
            acao, voltar = "%s/%d/gestor" % (FAMILIA, titular.id), "%s/%d" % (FAMILIA, titular.id)
            quem = nome_seguro(titular.paciente_id.name or "")
        else:
            acao, voltar = "%s/pedido/%d/gestor" % (AREA, pedido.id), "%s/pedido/%d" % (
                AREA, pedido.id)
            quem = self._gz_ambiente(ator)["gz.recepcao.consulta"]._gz_nome(pedido)
        return request.render("gz_portal_recepcao.familia_gestor", self._gz_valores(
            ator, j=janela, acao=acao, voltar=voltar, quem=quem, erro=erro, v=v or {},
            titulo="Registrar para o gestor · Gestão de Contratos"))

    def _gz_gestor_form(self):
        formulario = request.httprequest.form
        texto = formulario.get("frase")
        return {"motivo": formulario.get("motivo") or "",
                "frase": texto.strip()[:300] if isinstance(texto, str) else "",
                "pessoa": _numero(formulario.get("pessoa")),
                "data": (formulario.get("data") or "").strip()[:10]}

    def _gz_gestor_post(self, ator, titular=None, pedido=None):
        v = self._gz_gestor_form()
        certidao, grande = self._gz_arquivo("certidao")
        if grande:
            return self._gz_gestor_pagina(ator, titular, pedido, erro=ERRO_ARQUIVO, v=v)
        resultado = self._gz_fam_env(ator)._gz_registrar_gestor(
            ator, titular=titular, pedido=pedido, motivo=v["motivo"], frase=v["frase"],
            pessoa_id=v["pessoa"], data=v["data"], certidao=certidao,
            codigo=request.httprequest.form.get("ato"))
        base = ("%s/%d" % (FAMILIA, titular.id)) if titular else ("%s/pedido/%d" % (AREA, pedido.id))
        if resultado["ok"] and resultado.get("registro"):
            return self._gz_ir("%s/gestor/%d" % (base, resultado["registro"].id))
        if resultado["ok"]:
            return self._gz_ir(base, "repetido")
        return self._gz_gestor_pagina(ator, titular, pedido, erro=resultado["erro"], v=v)

    def _gz_gestor_resultado(self, ator, ref_registro, titular=None, pedido=None):
        Familia = self._gz_fam_env(ator)
        registros = Familia._gz_registros(ator.unidade, titular=titular, pedido=pedido)
        numero = _numero(ref_registro)
        registro = registros.filtered(lambda r: r.id == numero)
        if not registro:
            return self._gz_neutro()
        voltar = ("%s/%d" % (FAMILIA, titular.id)) if titular else ("%s/pedido/%d" % (
            AREA, pedido.id))
        return request.render("gz_portal_recepcao.familia_gestor_feito", self._gz_valores(
            ator, r=Familia._gz_resultado_gestor(ator.unidade, registro), voltar=voltar,
            titulo="%s · Gestão de Contratos" % registro.name))

    @http.route(FAMILIA + "/<string:ref>/gestor", type="http", auth="user", website=False,
                sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_familia_gestor(self, ator, ref, motivo=None, pessoa=None, **kw):
        titular = self._gz_fam(ator, ref)
        if not titular:
            return self._gz_neutro()
        if request.httprequest.method == "POST":
            return self._gz_gestor_post(ator, titular=titular)
        return self._gz_gestor_pagina(ator, titular=titular, v={
            "motivo": motivo if isinstance(motivo, str) else "", "pessoa": _numero(pessoa)})

    @http.route(FAMILIA + "/<string:ref>/gestor/<string:registro>", type="http", auth="user",
                website=False, sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_familia_gestor_feito(self, ator, ref, registro, **kw):
        titular = self._gz_fam(ator, ref)
        if not titular:
            return self._gz_neutro()
        return self._gz_gestor_resultado(ator, registro, titular=titular)

    @http.route(AREA + "/pedido/<string:ref>/gestor", type="http", auth="user", website=False,
                sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_pedido_gestor(self, ator, ref, motivo=None, **kw):
        """O "Registrar para o gestor" de um pedido (a linha de baixo do "Algo não confere…", CD-6;
        o cadastro novo ainda não tem família)."""
        pedido = self._gz_ped(ator, ref, historico=True)
        if not pedido:
            return self._gz_neutro()
        if request.httprequest.method == "POST":
            return self._gz_gestor_post(ator, pedido=pedido)
        return self._gz_gestor_pagina(ator, pedido=pedido, v={
            "motivo": motivo if isinstance(motivo, str) else ""})

    @http.route(AREA + "/pedido/<string:ref>/gestor/<string:registro>", type="http", auth="user",
                website=False, sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_pedido_gestor_feito(self, ator, ref, registro, **kw):
        pedido = self._gz_ped(ator, ref, historico=True)
        if not pedido:
            return self._gz_neutro()
        return self._gz_gestor_resultado(ator, registro, pedido=pedido)

    # ── Completar CPF (Q5) ─────────────────────────────────────────────
    @http.route(FAMILIA + "/<string:ref>/cpf/<string:pessoa>", type="http", auth="user",
                website=False, sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_familia_cpf(self, ator, ref, pessoa, ato=None, cpf=None, conferiu=None, **kw):
        titular = self._gz_fam(ator, ref)
        Familia = self._gz_fam_env(ator)
        vinculo = Familia._gz_pessoa(titular, _numero(pessoa)) if titular else titular
        if not vinculo:
            return self._gz_neutro()
        janela = Familia._gz_janela_cpf(ator.unidade, titular, vinculo)
        erro = ""
        if request.httprequest.method == "POST":
            foto, grande = self._gz_arquivo("foto")
            if grande:
                erro = ERRO_ARQUIVO
            else:
                resultado = Familia._gz_completar_cpf(
                    ator, titular, vinculo, cpf if isinstance(cpf, str) else "", foto,
                    conferiu if isinstance(conferiu, str) else "", ato)
                if resultado["ok"]:
                    return self._gz_feito(resultado, "%s/%d" % (FAMILIA, titular.id), "cpf",
                                          pessoa=vinculo.id)
                erro = resultado["erro"]
        return request.render("gz_portal_recepcao.familia_cpf", self._gz_valores(
            ator, c=janela, erro=erro, cpf=(cpf or "")[:14] if isinstance(cpf, str) else "",
            acao="%s/%d/cpf/%d" % (FAMILIA, titular.id, vinculo.id),
            voltar="%s/%d" % (FAMILIA, titular.id),
            titulo="Completar CPF · Gestão de Contratos"))

    # ── Transferir titularidade: a tela antiga congelada (O2B → obra 2811, F2.4) ──
    @http.route(FAMILIA + "/<string:ref>/transferir", type="http", auth="user", website=False,
                sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_familia_transferir(self, ator, ref, **kw):
        """Óbito e separação têm uma porta só no balcão, o "Registrar para o gestor" (ENG-5): a tela
        em que a recepção preparava a `gz.clinica.transferencia` redireciona para ele. Nada se grava
        aqui; o modelo e a lista continuam no núcleo (o gestor conclui no Odoo)."""
        titular = self._gz_fam(ator, ref)
        if not titular or not titular.ativo:
            return self._gz_neutro()
        return self._gz_ir("%s/%d/gestor" % (FAMILIA, titular.id))

    # ── Contratos desta família (item 15) ──────────────────────────────
    def _gz_termo_pdf(self, ator, termo, origem):
        excesso = self._gz_teto(ator, "baixou_contrato")
        if excesso:
            return excesso
        conteudo, nome = self._gz_fam_env(ator)._gz_baixar(ator, termo, origem)
        if not conteudo:
            return self._gz_neutro()
        from odoo.tools.mimetypes import guess_mimetype
        tipo = guess_mimetype(conteudo, default="application/pdf")
        resposta = request.make_response(conteudo, headers=[
            ("Content-Type", tipo if tipo in TIPOS_DE_FOTO else "application/pdf"),
            ("Content-Length", str(len(conteudo))),
            ("Content-Disposition", content_disposition(nome, "attachment"))])
        resposta = self._gz_privado(resposta, csp="default-src 'none'; frame-ancestors 'none'")
        resposta.headers["X-Gz-Politica"] = "1"
        return resposta

    @http.route(FAMILIA + "/<string:ref>/termo/<string:termo>", type="http", auth="user",
                website=False, sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_familia_termo(self, ator, ref, termo, **kw):
        titular = self._gz_fam(ator, ref)
        alvo = self._gz_fam_env(ator)._gz_termo(_numero(termo), titular=titular) \
            if titular else titular
        if not alvo:
            return self._gz_neutro()
        return self._gz_termo_pdf(ator, alvo, alvo.name or "")

    @http.route(AREA + "/pedido/<string:ref>/termo/<string:termo>", type="http", auth="user",
                website=False, sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_pedido_termo(self, ator, ref, termo, **kw):
        pedido = self._gz_ped(ator, ref, historico=True)
        alvo = self._gz_fam_env(ator)._gz_termo(_numero(termo), pedido=pedido) \
            if pedido else pedido
        if not alvo:
            return self._gz_neutro()
        return self._gz_termo_pdf(ator, alvo, pedido.name or "")

    def _gz_feito(self, resultado, destino, feito, **parametros):
        """O 303 de volta à ficha: o código do que foi feito (ou o "repetido" de sempre)."""
        if resultado.get("repetido"):
            return self._gz_ir(destino, "repetido", **parametros)
        return self._gz_ir(destino, feito=feito, **parametros)

    def _gz_copia_post(self, ator, termo_ref, titular=None, pedido=None, nao_pediu=False):
        Familia = self._gz_fam_env(ator)
        alvo = Familia._gz_termo(_numero(termo_ref), titular=titular, pedido=pedido)
        if not alvo:
            return self._gz_neutro()
        ato = request.httprequest.form.get("ato")
        fazer = Familia._gz_nao_pediu if nao_pediu else Familia._gz_enviar_copia
        resultado = fazer(ator, titular, pedido, alvo, ato)
        if titular:
            destino = "%s/%d" % (FAMILIA, titular.id)
        else:
            destino = "%s/pedido/%d" % (AREA, pedido.id)
        if resultado["ok"]:
            if not titular:
                return self._gz_ir(destino, "repetido") if resultado.get("repetido") else \
                    self._gz_ir(destino)
            return self._gz_feito(resultado, destino, "nao_pediu" if nao_pediu else "copia")
        return self._gz_neutro(409, resultado["erro"], registrar=False)

    @http.route([FAMILIA + "/<string:ref>/termo/<string:termo>/enviar",
                 FAMILIA + "/<string:ref>/termo/<string:termo>/nao_pediu"], type="http",
                auth="user", website=False, sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_familia_copia(self, ator, ref, termo, **kw):
        """"Enviar ao associado" e "Não pediu esta cópia" (item 15; E4)."""
        titular = self._gz_fam(ator, ref)
        if not titular:
            return self._gz_neutro()
        nao_pediu = request.httprequest.path.endswith("/nao_pediu")
        return self._gz_copia_post(ator, termo, titular=titular, nao_pediu=nao_pediu)

    @http.route([AREA + "/pedido/<string:ref>/termo/<string:termo>/enviar",
                 AREA + "/pedido/<string:ref>/termo/<string:termo>/nao_pediu"], type="http",
                auth="user", website=False, sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_pedido_copia(self, ator, ref, termo, **kw):
        pedido = self._gz_ped(ator, ref, historico=True)
        if not pedido:
            return self._gz_neutro()
        nao_pediu = request.httprequest.path.endswith("/nao_pediu")
        return self._gz_copia_post(ator, termo, pedido=pedido, nao_pediu=nao_pediu)

    # ── O9: a separação na saída leva ao "Registrar para o gestor" da família ──
    def _gz_saida_pagina(self, ator, erro="", v=None, achado=None, separacao=False):
        """A tela da saída (do L4) com o CPF de um dependente: o `slot_gestor_link` precisa do
        endereço da família dele (`gestor_url`, com o motivo e a pessoa). A busca é a mesma que o
        L4 acabou de fazer (só leitura); o CPF nunca vai para a URL."""
        resposta = super()._gz_saida_pagina(ator, erro=erro, v=v, achado=achado,
                                            separacao=separacao)
        if separacao and v and resposta.is_qweb:
            achou = self._gz_saida_env(ator)._gz_buscar(ator.unidade, v.get("tipo") or "",
                                                        v.get("cpf") or "")
            resposta.qcontext["gestor_url"] = achou.get("gestor_url") or ""
        return resposta

    # ── BUG-11: o Contrato novo preenchido para quem saiu (G6) ─────────
    @http.route()
    @porta()
    def gz_rc_contrato_novo(self, ator, ato=None, **kw):
        """`GET /contrato/novo?de=<termo de exclusão>&p=<vínculo de quem saiu>`: o formulário de
        sempre (a rota é do lote dos contratos), com nome, CPF e nascimento de quem saiu, sem
        contato e sem o rascunho do navegador por cima. `de` conferido pela unidade (outro termo,
        outra unidade ou quem não saiu por ele: o formulário abre vazio, como sem `de`)."""
        resposta = super().gz_rc_contrato_novo(ato=ato, **kw)
        de = _numero(kw.get("de"))
        if request.httprequest.method != "GET" or de is None or not resposta.is_qweb:
            return resposta
        dados = self._gz_ambiente(ator)["gz.recepcao.saida"]._gz_contrato_novo_de(
            ator.unidade, de, _numero(kw.get("p")))
        if dados:
            resposta.qcontext["dados"] = dict(resposta.qcontext.get("dados") or {}, **dados)
            resposta.qcontext["rascunho_novo"] = False
        return resposta

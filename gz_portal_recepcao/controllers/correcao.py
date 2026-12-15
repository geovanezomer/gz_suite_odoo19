# -*- coding: utf-8 -*-
"""As telas do R3 da Gestão de Contratos: **Corrigir** e **Devolver ao associado** (um pedido em
andamento) e **Editar contrato** (quem já tem contrato assinado no sistema novo: aditivo ou
inclusão).

Toda rota passa pela MESMA porta (`porta`, de `area.py`; a varredura `test_r1_porta` reprova rota
sem ela). O pedido é lido pelo domínio da unidade (`gz.recepcao.porta`); o vínculo do "Editar
contrato", pelo convênio da unidade e pelo contrato assinado (`gz.recepcao.editar._gz_vinculo`) —
de outra unidade, de ninguém ou forjado: o MESMO 404 neutro.

Cada ato tem DUAS etapas, as duas no servidor (funcionam sem JavaScript): "Revisar" (valida com a
regra de sempre e mostra o antes → depois que o servidor calculou) e "Confirmar" (o ato, com o código
de ato e a versão vista da página de origem). Entre as duas, o que foi digitado volta em campos
ocultos — nada fica guardado na sessão.
"""
from odoo import http
from odoo.http import request

from odoo.addons.gz_clinica_adesao.models.adesao import PARENTESCO

from ..models.acoes_r3 import CAMPOS_CORRIGIR_CONTATO, CAMPOS_CORRIGIR_TITULAR
from ..models.correcao import COMO_CONFIRMOU
from ..models.editar import CAMPOS_TITULAR_FORM
from .acoes import politica_camera
from .area import AREA, _numero, porta
from .contrato import _texto
from .relatorio import GzRecepcaoRelatorioCtl

#: o que NÃO volta nos campos ocultos da confirmação
#: onda 3, T2: `versao_familia` (a versão da família que a prévia do núcleo viu) volta pelo campo
#: próprio da confirmação, nunca repetida dos ocultos de uma revisão anterior
FORA_DOS_OCULTOS = ("csrf_token", "etapa", "foto_conta", "foto_conta_b64", "versao_familia")
CAMPOS_EDITAR_DEPENDENTE = ("vid", "nome", "data_nascimento", "cpf", "nome_mae", "nome_pai",
                            # R4: "sai do contrato" (o motivo; vazio = continua)
                            "sai")
CAMPOS_NOVO_DEPENDENTE = ("nome", "data_nascimento", "parentesco", "cpf", "nome_mae", "nome_pai")


class GzRecepcaoCorrecaoCtl(GzRecepcaoRelatorioCtl):

    # ── utilidades ─────────────────────────────────────────────────────
    @staticmethod
    def _gz_ocultos():
        """Os campos do formulário que voltam na página de confirmação (listas inclusive)."""
        formulario = request.httprequest.form
        pares = []
        for chave in formulario.keys():
            if chave in FORA_DOS_OCULTOS or len(chave) > 40:
                continue
            for valor in formulario.getlist(chave)[:20]:
                pares.append((chave, valor[:300] if isinstance(valor, str) else ""))
        return pares[:400]

    @staticmethod
    def _gz_ler_lista(prefixo, campos, limite=20):
        """[{campo: valor}] das listas `<prefixo>_<campo>` do formulário (uma por linha)."""
        formulario = request.httprequest.form
        listas = {campo: formulario.getlist("%s_%s" % (prefixo, campo)) for campo in campos}
        quantos = max([len(valores) for valores in listas.values()] + [0])
        saida = []
        for posicao in range(min(quantos, limite)):
            item = {campo: _texto(listas[campo][posicao] if posicao < len(listas[campo]) else "")
                    for campo in campos}
            if any(item.values()):
                saida.append(item)
        return saida

    # ── Corrigir (o associado está no balcão) ──────────────────────────
    @http.route(AREA + "/pedido/<string:ref>/corrigir", type="http", auth="user", website=False,
                sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_corrigir(self, ator, ref, etapa=None, ato=None, versao=None, como=None, **kw):
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_saiu(ator, ref)
        Acao = self._gz_acao(ator)
        pode, motivo = Acao._gz_pode_corrigir(pedido)
        if not pode:
            return self._gz_mensagem(ator, motivo, AREA + "/pedido/%d" % pedido.id)
        formulario = Acao._gz_corrigir_form(pedido)
        if request.httprequest.method == "GET":
            return self._gz_corrigir_pagina(ator, pedido, formulario, Acao._gz_versao(pedido))
        titular = {campo: _texto(request.httprequest.form.get(campo)) for campo in
                   CAMPOS_CORRIGIR_TITULAR} if formulario["cadastro"] else {}
        if formulario.get("pedir_sem_email"):
            # FR4 (S.3-3): o "Não tem e-mail" com o motivo, só no pedido sem e-mail
            titular["motivo_email"] = _texto(request.httprequest.form.get("motivo_email"))
        if formulario["cadastro"] and formulario["contato"]["pode"]:
            # obra 0811 (O7): o celular e o e-mail do `slot_corrigir_contato` — só quando vêm no
            # formulário (sem o campo, não mudam)
            for campo in CAMPOS_CORRIGIR_CONTATO:
                if campo in request.httprequest.form:
                    titular[campo] = _texto(request.httprequest.form.get(campo))
        dependentes = self._gz_ler_lista("dep", ("id", "nome", "data_nascimento", "cpf"))
        foto = self._gz_foto_do_form("foto_conta")
        versao = versao if isinstance(versao, str) else ""
        como = como if isinstance(como, str) else ""
        if formulario["cadastro"]:
            formulario["titular"].update(titular)
        porid = {str(d.get("id")): d for d in dependentes}
        for dep in formulario["dependentes"]:
            dep.update({k: v for k, v in porid.get(str(dep["id"]), {}).items() if k != "id"})
        if etapa == "confirmar":
            resultado = Acao._gz_corrigir(ator, pedido, versao, titular, dependentes, como, foto,
                                          ato)
            if resultado["ok"]:
                return self._gz_depois(resultado, AREA + "/contrato/%d" % pedido.id, "corrigido")
            return self._gz_corrigir_pagina(ator, pedido, formulario, versao, como=como,
                                            erro=resultado["erro"], foto=foto)
        if etapa == "editar":
            return self._gz_corrigir_pagina(ator, pedido, formulario, versao, como=como, foto=foto)
        mudancas, erro = Acao._gz_corrigir_previa(pedido, titular, dependentes)
        if not erro and versao != Acao._gz_versao(pedido):
            erro = "O pedido mudou desde que você abriu a correção. Abra de novo e confira."
        if not erro and not dict(COMO_CONFIRMOU).get(como):
            erro = "Diga como você confirmou o dado certo."
        if not erro and Acao._gz_uc_mudou(mudancas) and not foto:
            erro = ("A UC mudou: tire a foto da conta de luz nova (no nome do titular) antes de "
                    "gerar o termo. Ela muda quem paga.")
        if erro:
            return self._gz_corrigir_pagina(ator, pedido, formulario, versao, como=como, erro=erro,
                                            foto=foto)
        import base64
        Consulta = self._gz_ambiente(ator)["gz.recepcao.consulta"]
        ficha = Consulta._gz_ficha(pedido)
        return request.render("gz_portal_recepcao.corrigir_confirmar", self._gz_valores(
            ator, ficha=ficha, mudancas=mudancas, ocultos=self._gz_ocultos(),
            foto_b64=base64.b64encode(foto).decode() if foto else "",
            como_texto=dict(COMO_CONFIRMOU).get(como, ""), erro="",
            titulo="Corrigir · %s · Gestão de Contratos" % ficha["numero"]))

    def _gz_corrigir_pagina(self, ator, pedido, formulario, versao, como="", erro="", foto=b""):
        import base64
        Consulta = self._gz_ambiente(ator)["gz.recepcao.consulta"]
        ficha = Consulta._gz_ficha(pedido)
        resposta = request.render("gz_portal_recepcao.corrigir_form", self._gz_valores(
            ator, ficha=ficha, form=formulario, versao=versao, como=como, erro=erro,
            opcoes_como=COMO_CONFIRMOU, hoje=pedido._gz_empresa()._gz_hoje().isoformat(),
            motivo_email=_texto(request.httprequest.form.get("motivo_email"))
            if request.httprequest.method == "POST" else "",
            foto_b64=base64.b64encode(foto).decode() if foto else "",
            titulo="Corrigir · %s · Gestão de Contratos" % ficha["numero"]))
        return politica_camera(resposta)

    # ── Devolver ao associado ──────────────────────────────────────────
    @http.route(AREA + "/pedido/<string:ref>/devolver", type="http", auth="user", website=False,
                sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_devolver(self, ator, ref, ato=None, versao=None, motivo=None, **kw):
        pedido = self._gz_ped(ator, ref)
        if not pedido:
            return self._gz_saiu(ator, ref)
        Acao = self._gz_acao(ator)
        pode, por_que = Acao._gz_pode_corrigir(pedido)
        if not pode:
            return self._gz_mensagem(ator, por_que, AREA + "/pedido/%d" % pedido.id)
        erro = ""
        if request.httprequest.method == "POST":
            resultado = Acao._gz_devolver(ator, pedido, versao, motivo, ato)
            if resultado["ok"]:
                return self._gz_depois(resultado, AREA, "devolvido", aba="esperando")
            erro = resultado["erro"]
        else:
            versao = Acao._gz_versao(pedido)
        return self._gz_pagina_do_ato(
            ator, pedido, "devolver", erro=erro, versao=versao if isinstance(versao, str) else "",
            motivo=motivo if isinstance(motivo, str) else "", previa=Acao._gz_devolver_previa(pedido))

    # ── Editar contrato (aditivo ou inclusão) ──────────────────────────
    def _gz_editar_valores(self, ator, vinculo, dados=None, existentes=None, novos=None, erro="",
                           versao=None, foto=b"", conta_no_nome=False):
        env = self._gz_ambiente(ator)
        Editar = env["gz.recepcao.editar"]
        formulario = Editar._gz_form(vinculo)
        if dados:
            formulario["titular"].update(dados)
        if existentes:
            porvid = {str(item.get("vid")): item for item in existentes}
            for dep in formulario["dependentes"]:
                dep.update({k: v for k, v in porvid.get(str(dep["vid"]), {}).items() if k != "vid"})
        partes = ator.unidade._gz_rc_dica_partes("contrato")
        unidade = ator.unidade
        import base64
        return self._gz_valores(
            ator, vinculo_id=vinculo.id, form=formulario, dependentes=novos or [], erro=erro,
            versao=versao or Editar._gz_versao(vinculo), parentescos=PARENTESCO,
            foto_b64=base64.b64encode(foto).decode() if foto else "",
            conta_no_nome=conta_no_nome,
            hoje=unidade._gz_hoje().isoformat(),
            filiacao=bool(unidade.sudo().gz_filiacao_obrigatoria), dica=partes[0],
            dica_negrito=partes[1], dica_depois=partes[2],
            titulo="Editar contrato · Gestão de Contratos")

    @http.route(AREA + "/editar/<string:ref>", type="http", auth="user", website=False,
                sitemap=False, methods=["GET", "POST"])
    @porta()
    def gz_rc_editar(self, ator, ref, etapa=None, ato=None, versao=None, **kw):
        env = self._gz_ambiente(ator)
        Editar = env["gz.recepcao.editar"]
        vinculo = Editar._gz_vinculo(ator, _numero(ref))
        if not vinculo:
            return self._gz_neutro()
        if request.httprequest.method == "GET":
            self._gz_log()._gz_registrar("abriu_editar", empresa=ator.unidade)
            return politica_camera(request.render(
                "gz_portal_recepcao.editar_form", self._gz_editar_valores(ator, vinculo)))
        formulario = request.httprequest.form
        # item 8 (obra 0811, Q6): o e-mail do Editar é o do CADASTRO — o servidor não lê e-mail
        # nem o "Não tem e-mail" do formulário (trocar e-mail é o "Atualizar contato"); só o
        # motivo, que vale quando o cadastro está sem e-mail
        campos = tuple(campo for campo in CAMPOS_TITULAR_FORM + ("uc",) if campo != "email")
        dados = {campo: _texto(formulario.get(campo)) for campo in campos}
        foto = self._gz_foto_do_form("foto_conta")
        conta_no_nome = formulario.get("conta_no_nome") == "1"
        dados["motivo_email"] = _texto(formulario.get("motivo_email"))
        existentes = self._gz_ler_lista("ex", CAMPOS_EDITAR_DEPENDENTE)
        # obra 0811 (dono, 12:53): o parentesco não é obrigatório — vazio ou ausente = "outro";
        # o bloco só com o parentesco (o "Outro" que já vem escolhido) é bloco vazio
        novos = [dict(item, parentesco=item["parentesco"] or "outro")
                 for item in self._gz_ler_lista("dep", CAMPOS_NOVO_DEPENDENTE)
                 if any(valor for campo, valor in item.items() if campo != "parentesco")]
        titular = {campo: dados[campo] for campo in campos}
        motivo_email = dados["motivo_email"] or None
        versao = versao if isinstance(versao, str) else ""
        if etapa == "editar":
            erro = ""
        elif etapa == "confirmar":
            # FR15: "Titular está aqui: imprimir para assinar" (o modo papel)
            papel = formulario.get("modo") == "papel"
            if papel and formulario.get("titular_aqui") != "1":
                erro = ("Para assinar em papel, o titular precisa estar aqui: marque \"Conferi o "
                        "documento com foto do titular, que está aqui\".")
                return politica_camera(request.render(
                    "gz_portal_recepcao.editar_form", self._gz_editar_valores(
                        ator, vinculo, dados=dados, existentes=existentes, novos=novos, erro=erro,
                        versao=versao, foto=foto, conta_no_nome=conta_no_nome)))
            resultado = Editar._gz_salvar(ator, vinculo, versao, titular, existentes, novos,
                                          motivo_email, ato, foto_conta=foto,
                                          conta_no_nome=conta_no_nome, papel=papel,
                                          versao_familia=_texto(formulario.get("versao_familia")))
            if resultado["ok"] and resultado.get("pedido"):
                if papel and not resultado["repetido"]:
                    return self._gz_ir(AREA + "/contrato/%d" % resultado["pedido"].id,
                                       "editado_papel", imprimir="1")
                return self._gz_ir(AREA + "/contrato/%d" % resultado["pedido"].id,
                                   "repetido" if resultado["repetido"] else "editado")
            if resultado["ok"]:
                # O3T3A (D2): só dado livre (endereço, sexo, grafia do nome) — gravado na hora, sem
                # pedido nem termo: de volta à ficha da família (também no clique repetido)
                return self._gz_ir(AREA + "/familia/%d" % vinculo.id, feito="dados_livres")
            erro = resultado["erro"] or "Não deu para salvar. Recarregue a página e tente de novo."
        else:
            previa = Editar._gz_previa(vinculo, ator.unidade, titular, existentes, novos,
                                       motivo_email)
            erro = previa["erro"]
            if not erro and versao != Editar._gz_versao(vinculo):
                erro = ("O contrato mudou desde que você abriu esta página. Abra de novo e "
                        "confira.")
            if not erro and previa["uc"] and not foto:
                erro = ("A UC mudou: tire a foto da conta de luz nova (no nome do titular) antes "
                        "de enviar. Ela muda quem paga.")
            if not erro and previa["uc"] and not conta_no_nome:
                erro = ("Confirme que a conta de luz nova está no nome do titular. Se não estiver, "
                        "fale com o gestor.")
            if not erro:
                import base64
                return politica_camera(request.render(
                    "gz_portal_recepcao.editar_confirmar", self._gz_valores(
                        ator, vinculo_id=vinculo.id, previa=previa, ocultos=self._gz_ocultos(),
                        form=Editar._gz_form(vinculo), erro="",
                        foto_b64=base64.b64encode(foto).decode() if foto else "",
                        titulo="Editar contrato · Gestão de Contratos")))
        return politica_camera(request.render(
            "gz_portal_recepcao.editar_form", self._gz_editar_valores(
                ator, vinculo, dados=dados, existentes=existentes, novos=novos, erro=erro,
                versao=versao, foto=foto, conta_no_nome=conta_no_nome)))

# -*- coding: utf-8 -*-
"""As rotas da FR8 (24/10/2026), na cadeia LINEAR dos controladores (herda o R4):

* a **Auditoria** (`/auditoria`; obra 0811, O5): "quem fez o quê, e quando" na unidade — Aprovou,
  Devolveu, Editou, Encerrou, Enviou ao convênio (`models/auditoria.py`), por ação e período (padrão:
  Mês), e o "Exportar" em PDF A4 (`/auditoria/pdf`);
* a **retenção** do cancelamento (conselho, 24/10): "Ligar para o titular" na confirmação REGISTRA o
  pedido de cancelamento (a data e a hora são a prova) e abre a tela "Ligar" de retenção sobre o
  registro: "Manteve o contrato" (grava a reversão no registro) / "Mantém o cancelamento" / "Não
  atendeu, nova tentativa amanhã" (nada se perde: o pedido já está registrado).

Toda rota passa pela porta (`porta`); os formulários são POST com o token do Odoo (CSRF) e o
código de ato; o que vem do formulário só ESCOLHE entre o que o servidor calculou para a unidade da
sessão (as chaves das linhas, o motivo pela posição na lista).
"""
from datetime import timedelta

from odoo import fields, http
from odoo.http import content_disposition, request

from odoo.addons.gz_clinica_adesao.models.higiene import nome_seguro, primeiro_nome_seguro

from ..models.consultas import RESULTADOS_RETENCAO
from ..models.desistencia import TEXTO_CONCLUSAO
from ..models.auditoria import ACOES_AUDITORIA, AUDITORIA_LINHAS, GRUPOS_AUDITORIA
from ..models.relatorio import LINHAS_MAXIMO, PERIODOS, periodo_curto
from .area import AREA, _numero, porta
from .contrato import _texto
from .r4 import GzRecepcaoR4Ctl

CAMPOS_CANCELAMENTO = ("cpf", "data", "hora", "canal", "atendeu")
#: até quantos dias depois do registro a tela de retenção abre (a nova tentativa de amanhã cabe)
DIAS_RETENCAO = 7


class GzRecepcaoFR8Ctl(GzRecepcaoR4Ctl):

    # ── a Auditoria (O5: "quem fez o quê, e quando" da unidade; só leitura) e o "Exportar" ──
    def _gz_aud_dados(self, ator, acao=None, periodo=None, de=None, ate=None,
                      limite=AUDITORIA_LINHAS):
        env = self._gz_ambiente(ator)
        Relatorio = env["gz.recepcao.relatorio"]
        unidade = ator.unidade
        acao = acao if acao in GRUPOS_AUDITORIA else "todas"
        periodo = periodo if periodo in dict(PERIODOS) else "30"
        inicio, fim, erro = Relatorio._gz_periodo(unidade, periodo, de, ate)
        dados = {"acao": acao, "periodo": periodo,
                 "periodos": [{"chave": chave, "rotulo": rotulo, "on": chave == periodo}
                              for chave, rotulo in PERIODOS],
                 "de": de, "ate": ate, "hoje": unidade._gz_hoje().isoformat(), "erro": erro,
                 "pronto": False, "linhas": [], "mais": 0, "resumo": "",
                 "acoes": [{"chave": "todas", "rotulo": "Todas", "qtd": 0, "on": acao == "todas"}]
                 + [{"chave": chave, "rotulo": rotulo, "qtd": 0, "on": acao == chave}
                    for chave, rotulo, _tom, _atos in ACOES_AUDITORIA]}
        if erro:
            return dados
        lista = env["gz.recepcao.consulta"]._gz_auditoria(unidade, acao, inicio, fim, limite)
        for item in dados["acoes"]:
            item["qtd"] = lista["contagem"][item["chave"]]
        total = lista["total"]
        rotulo = dict(PERIODOS)[periodo]
        resumo = "%s (%s) · %d %s" % (rotulo, periodo_curto(inicio, fim), total,
                                      "registro" if total == 1 else "registros")
        cab = Relatorio._gz_cabecalho(unidade, env["res.partner"], inicio, fim)
        cab.update(filtro=next(item["rotulo"] for item in dados["acoes"] if item["on"]),
                   resumo=resumo)
        dados.update(pronto=True, inicio=inicio, fim=fim, linhas=lista["linhas"],
                     mais=lista["mais"], resumo=resumo, cab=cab,
                     detalhe="%s · %s a %s" % (acao, inicio.isoformat(), fim.isoformat()))
        return dados

    @http.route(AREA + "/auditoria", type="http", auth="user", website=False, sitemap=False,
                methods=["GET"])
    @porta()
    def gz_rc_auditoria(self, ator, acao=None, periodo=None, de=None, ate=None, **kw):
        excesso = self._gz_teto(ator, "viu_auditoria")
        if excesso:
            return excesso
        dados = self._gz_aud_dados(ator, _texto(acao, 12), _texto(periodo, 12), _texto(de, 10),
                                   _texto(ate, 10))
        self._gz_log()._gz_registrar("viu_auditoria", empresa=ator.unidade,
                                     campo=dados.get("detalhe") or "")
        return request.render("gz_portal_recepcao.auditoria", self._gz_valores(
            ator, aud=dados, dica=ator.unidade._gz_rc_dica("auditoria"),
            titulo="Auditoria · Gestão de Contratos"))

    @http.route(AREA + "/auditoria/pdf", type="http", auth="user", website=False, sitemap=False,
                methods=["POST"])
    @porta()
    def gz_rc_auditoria_pdf(self, ator, acao=None, periodo=None, de=None, ate=None, **kw):
        """O "Exportar" (A4 em pé): a mesma lista da tela, até 2000 linhas, só da unidade da sessão,
        com o teto por hora e o registro "imprimiu_auditoria". Sem linhas: nada sai."""
        dados = self._gz_aud_dados(ator, _texto(acao, 12), _texto(periodo, 12), _texto(de, 10),
                                   _texto(ate, 10), limite=LINHAS_MAXIMO)
        if not dados["pronto"] or not dados["linhas"]:
            return self._gz_neutro()
        excesso = self._gz_teto(ator, "imprimiu_auditoria")
        if excesso:
            return excesso
        Relatorio = self._gz_ambiente(ator)["gz.recepcao.relatorio"]
        conteudo, formato = Relatorio._gz_aud_pdf(ator.unidade, {
            "cab": dados["cab"], "linhas": dados["linhas"],
            "rodape": Relatorio._gz_rodape(ator.unidade)})
        self._gz_log()._gz_registrar("imprimiu_auditoria", empresa=ator.unidade,
                                     campo="%s · %d registro(s)" % (dados["detalhe"],
                                                                    len(dados["linhas"])))
        if formato == "pdf":
            nome = "auditoria-%s_%s.pdf" % (dados["inicio"].isoformat(), dados["fim"].isoformat())
            resposta = request.make_response(conteudo, headers=[
                ("Content-Type", "application/pdf"), ("Content-Length", str(len(conteudo))),
                ("Content-Disposition", content_disposition(nome, "attachment"))])
        else:
            # Nos testes o Odoo devolve o HTML do relatório (sem o wkhtmltopdf).
            resposta = request.make_response(conteudo, headers=[
                ("Content-Type", "text/html; charset=utf-8")])
        return self._gz_privado(resposta, csp="default-src 'none'; img-src data:; "
                                              "style-src 'unsafe-inline'; frame-ancestors 'none'")

    # ── a retenção do cancelamento (conselho, 24/10: o pedido é registrado ANTES da ligação) ──
    def _gz_registro_retencao(self, ator, ref):
        """O pedido de cancelamento DA UNIDADE (registrado há até 7 dias), ou vazio."""
        numero = _numero(ref)
        Desistencia = self._gz_ambiente(ator)["gz.recepcao.desistencia"]
        if not numero:
            return Desistencia.browse()
        return Desistencia.search([("id", "=", numero), ("empresa_id", "=", ator.unidade.id),
                                   ("create_date", ">=", fields.Datetime.now()
                                    - timedelta(days=DIAS_RETENCAO))], limit=1)

    def _gz_retencao_tela(self, ator, registro):
        Consulta = self._gz_ambiente(ator)["gz.recepcao.consulta"]
        Editar = self._gz_ambiente(ator)["gz.recepcao.editar"]
        vinculo, pedido = registro.vinculo_id, registro.pedido_id
        convenio = vinculo.convenio_id if vinculo else pedido.convenio_id
        nome = registro.titular_nome or ""
        return {
            "contexto": "retencao", "nome": nome_seguro(nome),
            "numero": registro.name or "", "pedido_id": pedido.id if pedido else 0,
            "registro_id": registro.id,
            "motivo": "Pediu o cancelamento em %s" % registro._gz_quando_local(),
            "roteiro": ator.unidade._gz_rc_roteiro(
                "retencao", primeiro_nome_seguro(nome), Consulta._gz_convenio_nome(convenio),
                pedido.name if pedido else ""),
            "reenviar": False,
            # OP (25/11): aparece como antes (titular com contrato assinado), leva à ficha
            "editar": (Editar._gz_url(vinculo, ator.unidade)
                       and Editar._gz_url_porta(vinculo, ator.unidade)) if vinculo else "",
            "tentativas": "", "revertido": bool(registro.retencao_resultado),
        }

    @http.route(AREA + "/cancelamento/ligar", type="http", auth="user", website=False,
                sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_cancelamento_ligar(self, ator, ato=None, **kw):
        """"Ligar para o titular" da confirmação: REGISTRA o pedido de cancelamento (a data e a hora
        do pedido são a prova, A3) e abre a tela "Ligar" de retenção sobre esse registro."""
        formulario = request.httprequest.form
        valores = {campo: _texto(formulario.get(campo)) for campo in CAMPOS_CANCELAMENTO}
        Desistencia = self._gz_ambiente(ator)["gz.recepcao.desistencia"]
        resultado = Desistencia._gz_registrar(ator, valores["cpf"], valores["data"],
                                              valores["hora"], valores["canal"],
                                              valores["atendeu"], ato)
        if not resultado["ok"]:
            return self._gz_cancelamento_pagina(ator, erro=resultado["erro"], valores=valores)
        if resultado["repetido"]:
            return self._gz_ir(AREA, "repetido")
        return self._gz_ir(AREA + "/cancelamento/%d/ligar" % resultado["registro"].id)

    @http.route(AREA + "/cancelamento/<string:ref>/ligar", type="http", auth="user",
                website=False, sitemap=False, methods=["GET"])
    @porta()
    def gz_rc_cancelamento_ligar_tela(self, ator, ref, **kw):
        registro = self._gz_registro_retencao(ator, ref)
        if not registro:
            return self._gz_neutro()
        excesso = self._gz_teto(ator, "viu_telefone")
        if excesso:
            return excesso
        pedido = registro.pedido_id
        numero = (pedido._gz_destino_whatsapp() if pedido else "") \
            or (registro.titular_id.phone or "")
        telefone = self._gz_acao(ator)._gz_telefone_de(ator, numero, pedido or None)
        tela = self._gz_retencao_tela(ator, registro)
        return request.render("gz_portal_recepcao.telefone", self._gz_valores(
            ator, telefone=telefone, nome=tela["nome"], numero_pedido=tela["numero"],
            pedido_id=tela["pedido_id"], resultados=RESULTADOS_RETENCAO, tela=tela,
            retencao=True, titulo="Ligar · Gestão de Contratos"))

    @http.route(AREA + "/cancelamento/<string:ref>/ligacao", type="http", auth="user",
                website=False, sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_cancelamento_ligacao(self, ator, ref, resultado=None, ato=None, **kw):
        registro = self._gz_registro_retencao(ator, ref)
        if not registro:
            return self._gz_neutro()
        feito = self._gz_acao(ator)._gz_retencao(ator, registro, resultado, ato)
        if not feito["ok"]:
            return self._gz_mensagem(ator, feito["erro"], AREA)
        if feito["repetido"]:
            return self._gz_ir(AREA, "repetido")
        if resultado == "mantem_cancelamento":
            return request.render("gz_portal_recepcao.cancelamento_registrado", self._gz_valores(
                ator, numero=registro.name, dentro=registro.dentro_7_dias,
                quando=registro._gz_quando_local(), conclusao=TEXTO_CONCLUSAO,
                titulo="Pedido registrado · Gestão de Contratos"))
        return self._gz_ir(AREA, "retencao_manteve" if resultado == "manteve"
                           else "retencao_amanha")

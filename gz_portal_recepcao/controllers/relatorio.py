# -*- coding: utf-8 -*-
"""Os "Relatórios de contratos" (F10, A11, D-R1, FR5, FR6; obra 0811 · REL): Inclusão, Exclusão e
Cancelamento (D-V6), o convênio da unidade num selo, o período em chips (Dia anterior, 7 dias, Quinzena,
Mês, Intervalo — CD-8/Q-REL-4) e os dois downloads (D-V7): o PDF A4 deitado e o pacote (ZIP com o PDF e
os termos assinados das linhas). O parâmetro do tipo na URL é `relatorio` (CD-V4).

Item 2 do ENG-REL ("baixar ≠ enviar"): baixar não marca nada. Cada download fica registrado
(`gz.recepcao.exportacao`) e a página pergunta "Já enviou?" (V4: a pergunta única):
"Sim" ao "Já enviou?" (V4: a pergunta única) marca EXATAMENTE o que estava no arquivo (o "Enviado em"
dos ciclos, o lembrete "avise a cooperativa" das saídas); "Ainda não"
deixa a pergunta para depois. O "Sim" se desfaz até o fim do dia, por quem respondeu (PRD padrão 10).

Tudo pela porta única, só da unidade da sessão, convênio só da unidade, teto por hora e registro.
O10 (dono, 08/11 22:19): CPF e UC inteiros na tela, no PDF e no pacote."""
import re
import secrets
from urllib.parse import urlencode

from odoo import http
from odoo.http import content_disposition, request

import base64

from ..models.relatorio import (PERIODOS, TIPO_TEXTOS, TIPOS_RELATORIO, contagem, periodo_curto,
                                qr_svg, tipo_relatorio)
from .area import AREA, _numero, porta
from .contrato import GzRecepcaoContratoCtl, _texto


#: FR5: a unidade sem convênio ("Unidade que atende" vazia em todos)
SEM_CONVENIO = "Esta unidade não tem convênio cadastrado. Fale com o gestor."
#: PRD §5-I4: o PDF de um período vazio não sai (o botão fica desligado; o POST forjado volta aqui)
PDF_SEM_LINHAS = "%s Não há relatório para baixar: escolha outro período."
#: V5 (dono, 10/11): na TELA, o QR de verdade (imagem pequena + link da verificação) até esta linha;
#: depois dela, só o link (o QR custa ~4 ms por linha: o período de 2.000 linhas não trava a página)
QR_TELA_MAXIMO = 300
#: o código da página que une o PDF e o pacote baixados dela (a pergunta logo depois do download)
CHAVE = re.compile(r"[A-Za-z0-9_-]{16,32}")


def _chave(valor):
    return valor if isinstance(valor, str) and CHAVE.fullmatch(valor) else ""


class GzRecepcaoRelatorioCtl(GzRecepcaoContratoCtl):

    def _gz_relatorio_dados(self, ator, convenio=None, periodo=None, de=None, ate=None,
                            relatorio=None, com_qr=False):
        """O que a tela, o PDF e o pacote mostram. `com_qr`: o QR só vai no PDF (ENG-REL §3.2: na tela,
        o selo "QR")."""
        env = self._gz_ambiente(ator)
        Relatorio = env["gz.recepcao.relatorio"]
        unidade = ator.unidade
        # as datas voltam em campos ocultos e na URL do "Ainda não": cortadas como na Auditoria
        de, ate = _texto(de, 10), _texto(ate, 10)
        tipo = tipo_relatorio(relatorio)
        textos = TIPO_TEXTOS[tipo]
        periodo = periodo if periodo in dict(PERIODOS) else "7"
        convenio_id = int(convenio) if isinstance(convenio, str) and convenio.isdigit() \
            and len(convenio) < 10 else 0
        escolhido, convenios = Relatorio._gz_convenio(unidade, convenio_id)
        inicio, fim, erro = Relatorio._gz_periodo(unidade, periodo, de, ate)
        if not convenios:
            erro = SEM_CONVENIO
        dados = {"relatorio": tipo, "textos": textos,
                 "tipos": [{"chave": chave, "rotulo": rotulo, "on": chave == tipo}
                           for chave, rotulo in TIPOS_RELATORIO],
                 "convenio_id": escolhido.id, "periodo": periodo,
                 "periodos": [{"chave": chave, "rotulo": rotulo, "on": chave == periodo}
                              for chave, rotulo in PERIODOS],
                 # o seletor só quando a unidade tem mais de um convênio (fallback, sem "Todos")
                 "convenios": [{"id": c.id, "nome": c.name} for c in convenios]
                 if len(convenios) > 1 else [],
                 "selo": Relatorio._gz_selo_convenio(unidade, escolhido) if escolhido else "",
                 "de": de, "ate": ate,
                 "hoje": unidade._gz_hoje().isoformat(),
                 "erro": erro, "linhas": [], "cab": {}, "pronto": False, "info": {},
                 "resumo": "", "rodape": "", "pergunta": {}}
        if escolhido and not erro:
            linhas = Relatorio._gz_linhas(unidade, escolhido, inicio, fim, tipo=tipo, com_qr=com_qr)
            nome = env["gz.recepcao.consulta"]._gz_convenio_nome(escolhido)
            descricao = "%s · %s · %s" % (textos["titulo"], periodo_curto(inicio, fim),
                                          contagem(tipo, len(linhas)))
            dados.update(inicio=inicio, fim=fim, convenio=escolhido, linhas=linhas,
                         cab=Relatorio._gz_cabecalho(unidade, escolhido, inicio, fim, tipo),
                         info=Relatorio._gz_info_convenio(escolhido), pronto=True,
                         rodape=Relatorio._gz_rodape(unidade),
                         # Q-REL-4: as datas na tela
                         resumo="%s · %s (%s) · %s" % (nome, dict(PERIODOS)[periodo],
                                                      periodo_curto(inicio, fim),
                                                      contagem(tipo, len(linhas))),
                         # PRD §5-I1: a pergunta deste arquivo (o JS a mostra logo depois de baixar)
                         pergunta={"pergunta": "Você já enviou este relatório à %s?" % (
                                       nome or "cooperativa"),
                                   "detalhe": "%s. Baixar não conta como envio." % descricao})
            dados["detalhe"] = "%s · %s a %s" % (escolhido.id, inicio.isoformat(), fim.isoformat())
            if tipo != "inclusao":
                dados["detalhe"] += " · %s" % tipo
        return dados

    @staticmethod
    def _gz_relatorio_url(dados, **extra):
        """A volta para a mesma tela (o tipo, o período e as datas que a pessoa escolheu)."""
        parametros = {"relatorio": dados["relatorio"], "periodo": dados["periodo"]}
        if dados["periodo"] == "intervalo":
            parametros.update(de=dados["de"], ate=dados["ate"])
        if dados["convenios"] and dados["convenio_id"]:
            parametros["convenio"] = dados["convenio_id"]
        parametros.update(extra)
        return "%s/relatorio?%s" % (AREA, urlencode(parametros))

    @http.route(AREA + "/relatorio", type="http", auth="user", website=False, sitemap=False,
                methods=["GET"])
    @porta()
    def gz_rc_relatorio(self, ator, convenio=None, periodo=None, de=None, ate=None,
                        relatorio=None, ocultar=None, **kw):
        dados = self._gz_relatorio_dados(ator, convenio, periodo, de, ate, relatorio)
        self._gz_qr_tela(dados)
        if dados["pronto"]:
            excesso = self._gz_teto(ator, "viu_relatorio")
            if excesso:
                return excesso
            self._gz_log()._gz_registrar("viu_relatorio", empresa=ator.unidade,
                                         campo=dados["detalhe"])
        return self._gz_relatorio_pagina(ator, dados, ocultar=_numero(ocultar))

    @staticmethod
    def _gz_qr_tela(dados):
        """V5 (dono, 10/11: "o QR não é enfeite: clicado/apontado, abre a verificação"): o QR das
        primeiras `QR_TELA_MAXIMO` linhas, o MESMO do PDF (`qr_svg` da URL de verificação do gz_sign,
        `/gz/verificar/<código>` — sem dado pessoal), embutido como data URI (a CSP da área aceita
        `img-src data:`). As outras linhas ficam com o link, sem a imagem."""
        for linha in (dados.get("linhas") or [])[:QR_TELA_MAXIMO]:
            if linha.get("url") and not linha.get("qr"):
                linha["qr"] = "data:image/svg+xml;base64,%s" % base64.b64encode(
                    qr_svg(linha["url"])).decode()
        return dados

    def _gz_relatorio_pagina(self, ator, dados, aviso_pacote="", ocultar=None):
        Exportacao = self._gz_ambiente(ator)["gz.recepcao.exportacao"]
        pendentes = Exportacao._gz_pendentes(ator, ocultar=ocultar)
        for pendente in pendentes:
            # sem JS, "Ainda não" recarrega a página sem esta pergunta, com o PRD §5-I3
            pendente["url_depois"] = self._gz_relatorio_url(dados, ocultar=pendente["id"],
                                                            aviso="envio_depois")
        partes = ator.unidade._gz_rc_dica_partes("relatorio")
        return request.render("gz_portal_recepcao.relatorio", self._gz_valores(
            ator, rel=dados, aviso_pacote=aviso_pacote, chave=secrets.token_urlsafe(18),
            pendentes=pendentes, confirmadas=Exportacao._gz_confirmadas_hoje(ator),
            dica=partes[0], dica_negrito=partes[1], dica_depois=partes[2],
            titulo="%s · Gestão de Contratos" % dados["textos"]["titulo"]))

    # ── os dois downloads (D-V7): baixar NÃO marca nada (item 2) ─────────────────────────────
    def _gz_baixado(self, ator, dados, formato, chave):
        """O registro do arquivo que saiu (para a pergunta "Você já enviou…?")."""
        self._gz_ambiente(ator)["gz.recepcao.exportacao"]._gz_registrar(
            ator, dados, formato, _chave(chave))

    @http.route(AREA + "/relatorio/pacote", type="http", auth="user", website=False,
                sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_relatorio_pacote(self, ator, convenio=None, periodo=None, de=None, ate=None,
                               relatorio=None, chave=None, **kw):
        """FR6: o ZIP do relatório + os termos assinados das linhas (o mesmo tipo, período e
        convênio da tela). Sem linhas ou acima do teto: a página do relatório com a mensagem."""
        dados = self._gz_relatorio_dados(ator, convenio, periodo, de, ate, relatorio, com_qr=True)
        if not dados["pronto"]:
            return self._gz_neutro()
        excesso = self._gz_teto(ator, "exportou_pacote")
        if excesso:
            return excesso
        Relatorio = self._gz_ambiente(ator)["gz.recepcao.relatorio"]
        pacote = Relatorio._gz_pacote(ator.unidade, dados["convenio"], dados["inicio"],
                                      dados["fim"], dados)
        if pacote["erro"]:
            return self._gz_relatorio_pagina(ator, dados, pacote["erro"])
        contratos = pacote["contratos"]
        notas = "Gestão de Contratos: pacote para o convênio (%s), por %s (recepção)" % (
            dados["detalhe"], request.env.user.name)
        ip = request.httprequest.remote_addr or ""
        for assinatura in contratos:
            assinatura._gz_log("baixado", ip=ip, notas=notas)
        # FR9: o termo em papel conta como contrato do pacote (vai o papel anexado)
        detalhe = "%s · %d contrato(s)" % (dados["detalhe"],
                                          len(contratos) + pacote.get("papeis", 0))
        if pacote["faltaram"]:
            detalhe += " · %d sem PDF (LEIA-ME)" % pacote["faltaram"]
        self._gz_log()._gz_registrar("exportou_pacote", empresa=ator.unidade, campo=detalhe)
        self._gz_baixado(ator, dados, "pacote", chave)
        # os cabeçalhos privados (no-store, nada de cache) vêm da porta
        return request.make_response(pacote["zip"], headers=[
            ("Content-Type", "application/zip"), ("Content-Length", str(len(pacote["zip"]))),
            ("Content-Disposition", content_disposition(pacote["nome"], "attachment"))])

    @http.route(AREA + "/relatorio/pdf", type="http", auth="user", website=False, sitemap=False,
                methods=["POST"])
    @porta()
    def gz_rc_relatorio_pdf(self, ator, convenio=None, periodo=None, de=None, ate=None,
                            relatorio=None, chave=None, **kw):
        dados = self._gz_relatorio_dados(ator, convenio, periodo, de, ate, relatorio, com_qr=True)
        if not dados["pronto"]:
            return self._gz_neutro()
        if not dados["linhas"]:
            return self._gz_relatorio_pagina(ator, dados,
                                             PDF_SEM_LINHAS % dados["textos"]["vazio"])
        excesso = self._gz_teto(ator, "exportou_relatorio")
        if excesso:
            return excesso
        Relatorio = self._gz_ambiente(ator)["gz.recepcao.relatorio"]
        conteudo, formato = Relatorio._gz_pdf(ator.unidade, {
            "cab": dados["cab"], "linhas": dados["linhas"], "rodape": dados["rodape"]})
        self._gz_log()._gz_registrar("exportou_relatorio", empresa=ator.unidade,
                                     campo=dados["detalhe"])
        self._gz_baixado(ator, dados, "pdf", chave)
        if formato == "pdf":
            nome = "%s.pdf" % Relatorio._gz_pacote_nomes(dados["convenio"], dados["inicio"],
                                                         dados["fim"], dados["relatorio"])[0]
            resposta = request.make_response(conteudo, headers=[
                ("Content-Type", "application/pdf"), ("Content-Length", str(len(conteudo))),
                ("Content-Disposition", content_disposition(nome, "attachment"))])
        else:
            # Nos testes o Odoo devolve o HTML do relatório (sem o wkhtmltopdf).
            resposta = request.make_response(conteudo, headers=[
                ("Content-Type", "text/html; charset=utf-8")])
        return self._gz_privado(resposta, csp="default-src 'none'; img-src data:; "
                                              "style-src 'unsafe-inline'; frame-ancestors 'none'")

    # ── item 2: a resposta à pergunta, e o "Desfazer" do "Sim" ───────────────────────────────
    def _gz_relatorio_volta(self, **extra):
        formulario = request.httprequest.form
        dados = {"relatorio": tipo_relatorio(formulario.get("relatorio")),
                 "periodo": formulario.get("periodo") if formulario.get("periodo") in dict(PERIODOS)
                 else "7",
                 "de": _texto(formulario.get("de"), 10), "ate": _texto(formulario.get("ate"), 10),
                 "convenios": [], "convenio_id": 0}
        return request.redirect(self._gz_relatorio_url(dados, **extra), code=303)

    @http.route(AREA + "/relatorio/enviou", type="http", auth="user", website=False,
                sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_relatorio_enviou(self, ator, exportacao=None, chave=None, resposta=None, **kw):
        """A resposta "Sim" à pergunta única "Já enviou?" (V4, dono 09/11 19:04: saiu o "Não vou
        enviar"): só os downloads SEM resposta desta pessoa, desta unidade, dos últimos 7 dias
        (pelo número da faixa ou pelo código da página)."""
        excesso = self._gz_teto(ator, "confirmou_envio")
        if excesso:
            return excesso
        Exportacao = self._gz_ambiente(ator)["gz.recepcao.exportacao"]
        alvo = Exportacao._gz_achar(ator, chave=_chave(chave), exportacao_id=_numero(exportacao))
        if not alvo or resposta != "sim":
            return self._gz_relatorio_volta(aviso="envio_sem_arquivo")
        resultado = Exportacao._gz_responder(ator, alvo, resposta)
        if resultado["repetido"]:
            return self._gz_relatorio_volta(aviso="repetido")
        # o "Sim" aparece na própria página (PRD §5-I2, com o Desfazer)
        return self._gz_relatorio_volta()

    @http.route(AREA + "/relatorio/enviou/desfazer", type="http", auth="user", website=False,
                sitemap=False, methods=["POST"])
    @porta()
    def gz_rc_relatorio_desfazer(self, ator, exportacao=None, **kw):
        excesso = self._gz_teto(ator, "confirmou_envio")
        if excesso:
            return excesso
        resultado = self._gz_ambiente(ator)["gz.recepcao.exportacao"]._gz_desfazer(
            ator, _numero(exportacao))
        if not resultado["ok"]:
            return self._gz_mensagem(ator, resultado["erro"], AREA + "/relatorio")
        return self._gz_relatorio_volta(aviso="envio_desfeito")

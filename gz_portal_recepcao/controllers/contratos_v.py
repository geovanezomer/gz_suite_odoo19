# -*- coding: utf-8 -*-
"""obra 0811 · L4: o "Contrato de dependentes" (D-V1) — a busca do TITULAR que já tem contrato.

OP (dono, 25/11: "muitos caminhos para as mesmas coisas, com métodos diferentes") — as duas portas
do menu "Contratos" para quem já tem contrato, com a MESMA busca (`gz.recepcao.consulta._gz_buscar`,
só a unidade da sessão), o MESMO teto e o MESMO registro "buscou" da busca do topo:

* `/alterar` — "Alterar dependentes ou editar contrato": o resultado é o MESMO da busca do topo
  (template `busca_resultados`), com o "Editar contrato" em destaque levando à ficha da família
  ("O que a pessoa quer fazer?"). A busca própria da saída deixou de ser porta de entrada: o
  `/saida` sem pessoa vem para cá (`controllers/saida.py`). Q9 (obra 2811): o CPF ou a UC que acha
  UMA família só vai direto à ficha dela (`_gz_busca_uma_familia`; por nome, a lista);
* `/dependentes` — "Contrato de dependentes": a busca de CONTRATOS (achar o contrato para baixar ou
  enviar uma cópia, sem mudar nada). O resultado são as linhas da lista "Concluídos" (template
  `linha_concluido`, `models/op_portas.py`): Editar contrato (→ a ficha), Baixar e Notas. Não abre
  direto o Editar (o objetivo é achar o contrato) — nem com uma família só (Q9 não vale aqui).

Na ponta da cadeia LINEAR dos controladores (herda a ficha do L3, que herda as filas do L2). POST: o
CPF não vai para o endereço.
"""
from odoo import http
from odoo.http import request

from .area import AREA, porta
from .ficha_v import GzRecepcaoFichaVCtl

DEPENDENTES = AREA + "/dependentes"
ALTERAR = AREA + "/alterar"
TITULO = "Contrato de dependentes · Gestão de Contratos"
TITULO_ALTERAR = "Alterar dependentes ou editar contrato · Gestão de Contratos"


class GzRecepcaoContratosVCtl(GzRecepcaoFichaVCtl):

    def _gz_busca_post(self, ator, q):
        """A busca das duas portas: o teto e o registro "buscou" da busca do topo (sem novos).
        Devolve (resposta do teto ou None, busca, texto que volta ao campo)."""
        excesso = self._gz_teto(ator, "buscou")
        if excesso:
            return excesso, None, ""
        texto = q if isinstance(q, str) else ""
        busca = self._gz_ambiente(ator)["gz.recepcao.consulta"]._gz_buscar(ator.unidade, texto)
        if busca["tipo"] != "curto":
            self._gz_log()._gz_registrar("buscou", empresa=ator.unidade)
        # como na área: o texto volta ao campo só na busca por nome (CPF/UC não ficam na página)
        texto = texto.strip()[:100] if busca["tipo"] == "nome" else ""
        busca["texto"] = texto
        return None, busca, texto

    @http.route(DEPENDENTES, type="http", auth="user", website=False, sitemap=False,
                methods=["GET", "POST"])
    @porta()
    def gz_rc_dependentes(self, ator, q=None, **kw):
        if request.httprequest.method == "GET":
            return request.render("gz_portal_recepcao.dependentes_busca", self._gz_valores(
                ator, busca=None, texto="", achados=None, titulo=TITULO))
        excesso, busca, texto = self._gz_busca_post(ator, q)
        if excesso:
            return excesso
        achados = self._gz_ambiente(ator)["gz.recepcao.consulta"]._gz_contratos_achados(
            ator.unidade, busca)
        return request.render("gz_portal_recepcao.dependentes_busca", self._gz_valores(
            ator, busca=busca, texto=texto, achados=achados, titulo=TITULO))

    @http.route(ALTERAR, type="http", auth="user", website=False, sitemap=False,
                methods=["GET", "POST"])
    @porta()
    def gz_rc_alterar(self, ator, q=None, **kw):
        busca, texto = None, ""
        if request.httprequest.method == "POST":
            excesso, busca, texto = self._gz_busca_post(ator, q)
            if excesso:
                return excesso
            # Q9 (obra 2811): CPF ou UC de UMA família só vai direto à ficha dela
            ficha = self._gz_ambiente(ator)["gz.recepcao.consulta"]._gz_busca_uma_familia(busca)
            if ficha:
                return request.redirect(ficha, code=303)
        # os termos de saída da unidade (esperando o papel, avise a cooperativa) — estavam na tela
        # da saída sem pessoa, que agora vem para cá
        listas = self._gz_ambiente(ator)["gz.recepcao.saida"]._gz_listas(ator.unidade)
        return request.render("gz_portal_recepcao.alterar_busca", self._gz_valores(
            ator, busca=busca, texto=texto, listas=listas, titulo=TITULO_ALTERAR))

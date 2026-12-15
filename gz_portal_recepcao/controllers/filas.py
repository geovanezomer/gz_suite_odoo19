# -*- coding: utf-8 -*-
"""Obra 0811 (L2) — o "Meu dia" e as filas no visual novo (o mockup aprovado). Na cadeia LINEAR
dos controladores (herda o último, a casca do L1b). Nenhuma rota nova: muda o que a rota de sempre
(`GET /recepcao/contratos`, `POST …/buscar`) desenha.

* Sem `aba` (e sem busca): o **Meu dia** (template `dia`): saudação e a frase da FR13, os 4 números
  das filas, "O que fazer agora" (`_gz_o_que_fazer_ordenado`), a "Semana na unidade" e a pergunta de
  segunda-feira (FR13).
* Com `aba` (ou com a busca, que abre em "Para conferir"): a **fila** (template `lista`): o
  cabeçalho da fila, os chips com a quantidade de cada filtro, as linhas e, na busca, os
  resultados no alto. A busca e os atalhos (Contrato novo, Exclusão ou cancelamento, Relatórios)
  moram na casca (L1b); os lembretes da cooperativa, no "O que fazer agora".
"""
from urllib.parse import urlencode

from odoo.http import request

from ..models.consultas import ABAS, FILTROS_ABA
from .area import AREA
from .visual import GzRecepcaoVisualCtl

#: o cabeçalho de cada fila (o mockup; Concluídos = 30 dias, UIX-03)
CABECALHOS = {
    "conferir": ("Para conferir", "Termos já assinados que esperam a sua conferência."),
    "esperando": ("Esperando o associado", "Contratos preenchidos que ainda não foram assinados. "
                                           "Toque no nome para ver o andamento."),
    "ligar": ("Ligar", "Mensagens que não chegaram e pedidos parados além do prazo. Ligue e "
                       "registre como foi: quem não atendeu volta amanhã."),
    "resolvidos": ("Concluídos", "Aprovados e encerrados nos últimos 30 dias."),
}
#: o chip com a quantidade em laranja (acento: há trabalho atrasado)
CHIPS_QUENTES = ("vencidos",)
#: V6 (T2/UXA-11): as filas que a fila vazia sugere, na ordem do menu
FILAS_COM_TRABALHO = ("conferir", "esperando", "ligar")


class GzRecepcaoFilasCtl(GzRecepcaoVisualCtl):

    def _gz_titulo(self, contadores):
        return "(%s) Gestão de Contratos" % contadores["conferir"] \
            if contadores.get("conferir") else "Gestão de Contratos"

    def _gz_lista(self, ator, aba, filtro, p, busca=None):
        if aba not in ABAS and busca is None:
            return self._gz_dia(ator)
        aba = aba if aba in ABAS else "conferir"
        env = self._gz_ambiente(ator)
        Consulta = env["gz.recepcao.consulta"]
        dados = Consulta._gz_lista(ator.unidade, aba, filtro or "todos", p,
                                   novo_desde=self._gz_novo_desde())
        contagem = Consulta._gz_contagem_filtros(ator.unidade, aba)
        filtros = [{"chave": chave, "rotulo": rotulo, "ativo": chave == dados["filtro"],
                    "qtd": contagem.get(chave, 0),
                    "quente": chave in CHIPS_QUENTES and bool(contagem.get(chave)),
                    "url": "%s?%s" % (AREA, urlencode({"aba": aba, "filtro": chave}))}
                   for chave, rotulo in FILTROS_ABA.get(aba, ())]

        def endereco(pagina):
            parametros = {"aba": aba, "p": pagina}
            if dados["filtro"] != "todos":
                parametros["filtro"] = dados["filtro"]
            return "%s?%s" % (AREA, urlencode(parametros))

        prazo = env["gz.clinica.adesao"].new({"company_id": ator.unidade.id})._gz_prazo_tamanho()
        titulo, sub = CABECALHOS[aba]
        contadores = Consulta._gz_contadores(ator.unidade)
        # V6 (T2/UXA-11): a fila vazia leva à próxima fila com trabalho (as contagens do menu)
        proxima = next((chave for chave in FILAS_COM_TRABALHO
                        if chave != aba and contadores.get(chave)), None)
        proxima_fila = {"url": "%s?%s" % (AREA, urlencode({"aba": proxima})),
                        "rotulo": CABECALHOS[proxima][0], "qtd": contadores[proxima]} if proxima else None
        return request.render("gz_portal_recepcao.lista", self._gz_valores(
            ator, aba=aba, filtros=filtros, filtro=dados["filtro"], tela_ativa=aba,
            cab_titulo=titulo, cab_sub=sub,
            linhas=dados["linhas"], total=dados["total"], pagina=dados["pagina"],
            url_anterior=endereco(dados["pagina"] - 1) if dados["anterior"] else "",
            url_proxima=endereco(dados["pagina"] + 1) if dados["tem_mais"] else "",
            dica=ator.unidade._gz_rc_dica(aba), prazo=prazo, busca=busca, proxima_fila=proxima_fila,
            titulo=self._gz_titulo(contadores)))

    def _gz_dia(self, ator):
        Consulta = self._gz_ambiente(ator)["gz.recepcao.consulta"]
        unidade = ator.unidade
        contadores = Consulta._gz_contadores(unidade)
        meu_dia = Consulta._gz_meu_dia_texto(unidade, contadores,
                                             Consulta._gz_coop_resumo(unidade))
        meu_dia.update(Consulta._gz_dia_cabecalho(unidade, ator.usuario))
        itens, mais = Consulta._gz_o_que_fazer_ordenado(unidade)
        return request.render("gz_portal_recepcao.dia", self._gz_valores(
            ator, meu_dia=meu_dia, dia=Consulta._gz_dia(unidade, contadores), itens=itens,
            itens_mais=mais, tela_ativa="dia", dica=unidade._gz_rc_dica("conferir"),
            titulo=self._gz_titulo(contadores)))

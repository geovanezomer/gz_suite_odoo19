# -*- coding: utf-8 -*-
"""Obra 0811, L3 (ficha): o que a ficha (conferência e andamento) e as telas dos atos recebem a mais.

Na ponta da cadeia linear (herda as filas do L2). Não sobrescreve ROTA (o endpoint perderia o `gz_porta` — varredura de `test_r1_porta`): estende os
métodos comuns com `super()`.
* `_gz_valores_pedido` (a ficha e a volta do erro do Aprovar): `extra` (`_gz_ficha_extra`, models/
  ficha_v.py e outros lotes), `tela_ativa` (o item do menu da casca, L1b: a fila do pedido),
  `chk_total`, `chk_feitos` e `chk_falta` (a contagem e a barra do checklist SEM JS: na volta de um
  erro ela já conta o que veio marcado).
* `_gz_pagina_do_ato` (Algo não confere…, Foto nova, Não aprovar, Não fui eu, Capturar): `tela_ativa`
  e, no "Algo não confere…", `extra` (o slot do gestor recebe o mesmo dicionário)."""
import re

from .filas import GzRecepcaoFilasCtl

#: a UC do checklist conta como feita com 4 números (o veredito é do servidor, no Aprovar)
UC4 = re.compile(r"[0-9]{4}")


def contagem_checklist(ficha, respostas):
    """(total, feitos, texto): "Faltam 6 de 6", "Falta 1 de 6", "Tudo conferido"."""
    total, feitos = 0, 0
    for item in ficha.get("checklist") or []:
        total += 1
        if item.get("uc"):
            feitos += bool(UC4.fullmatch(respostas.get("uc4") or ""))
        else:
            feitos += respostas.get("c%s" % item["n"]) == "sim"
    falta = total - feitos
    if not falta:
        texto = "Tudo conferido"
    elif falta == 1:
        texto = "Falta 1 de %d" % total
    else:
        texto = "Faltam %d de %d" % (falta, total)
    return total, feitos, texto


class GzRecepcaoFichaVCtl(GzRecepcaoFilasCtl):

    def _gz_valores_pedido(self, ator, pedido, ficha, erro="", respostas=None):
        valores = super()._gz_valores_pedido(ator, pedido, ficha, erro=erro, respostas=respostas)
        Consulta = self._gz_ambiente(ator)["gz.recepcao.consulta"]
        total, feitos, texto = contagem_checklist(valores["ficha"], valores.get("respostas") or {})
        valores.update(
            extra=Consulta._gz_ficha_extra(pedido),
            chk_total=total, chk_feitos=feitos, chk_falta=texto)
        valores.setdefault("tela_ativa", self._gz_fila_do_pedido(ator, pedido, valores))
        return valores

    def _gz_fila_do_pedido(self, ator, pedido, valores):
        """O item do menu aceso na ficha (L1b, Minor): a fila em que o pedido está — "conferir",
        "esperando", "ligar" ou "resolvidos" (a mesma conta das listas); senão, "conferir"."""
        if valores.get("conferir"):
            return "conferir"
        if valores.get("esperando"):
            return "esperando"
        Consulta = self._gz_ambiente(ator)["gz.recepcao.consulta"]
        for aba in ("ligar", "resolvidos"):
            if pedido.filtered_domain(Consulta._gz_dominio_aba(ator.unidade, aba)):
                return aba
        return "conferir"

    def _gz_pagina_do_ato(self, ator, pedido, modelo, erro="", **extra):
        if modelo == "algo" and "extra" not in extra:
            extra["extra"] = self._gz_ambiente(ator)["gz.recepcao.consulta"]._gz_ficha_extra(pedido)
        extra.setdefault("tela_ativa", "conferir")
        return super()._gz_pagina_do_ato(ator, pedido, modelo, erro=erro, **extra)

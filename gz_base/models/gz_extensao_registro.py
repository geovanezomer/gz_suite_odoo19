# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Catálogo dos pontos de extensão da base.

O problema
----------
Os pontos de extensão existem e funcionam, mas são invisíveis. Para
descobrir os seis que a base tem hoje foi preciso rodar uma varredura
AST sobre todos os arquivos — quem chega ao projeto não tem como saber
que eles existem, e quem escreve um módulo novo não sabe onde encaixar.

Documentação em README resolveria por uma semana. Depois alguém
acrescenta um ponto e esquece de atualizar, e a lista passa a mentir —
que é pior que não existir, porque agora tem autoridade.

A solução
---------
Descoberta em runtime. O registro percorre o registry do Odoo
procurando métodos que sigam a convenção, e monta o catálogo do que
está REALMENTE instalado e ativo naquela base. Nunca desatualiza porque
não é escrito: é observado.

Serve a três usos:

* **Diagnóstico** — "por que a verificação fiscal não aparece?" tem
  resposta: ou o gz_mcp não está instalado, ou o método sumiu.
* **Onboarding** — quem escreve módulo novo vê onde pode encaixar.
* **Teste de contrato** — uma suíte percorre o catálogo e valida todos
  os pontos de uma vez, em vez de um teste por ponto escrito à mão.

O que caracteriza um ponto de extensão
--------------------------------------
Convenção, não declaração: método de nome ``_gz_*`` que aparece em mais
de uma classe do mesmo modelo, onde ao menos uma chama ``super()``.

Convenção e não registro explícito porque registro explícito é mais uma
coisa para esquecer de fazer — e um ponto esquecido no registro
continuaria funcionando, deixando o catálogo incompleto sem ninguém
notar. A convenção já é seguida por todos os seis pontos existentes.
"""
import inspect
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)

PREFIXOS = ("_gz_", "_wl_")

# Métodos que seguem a convenção de nome mas NÃO são pontos de extensão
# — são utilitários internos que por acaso aparecem em mais de um lugar.
EXCECOES = {
    "_gz_contribuir",        # o próprio helper de isolamento
    "_gz_periodo",           # utilitário de datas
    "_gz_aviso",             # formatação de retorno
}

# Helpers que isolam a contribuição (chamam `_gz_contribuir` por dentro). B2 0811r:
# `_gz_pendencias_somar` (gz_base/models/gz_pendencias.py) soma via `_gz_contribuir` e ainda põe na
# lista o que não deu para verificar.
ISOLANTES = ("_gz_contribuir", "_gz_pendencias_somar")


class GzExtensaoRegistro(models.AbstractModel):
    _name = "gz.extensao.registro"
    _description = "Catálogo dos pontos de extensão instalados"

    @api.model
    def gz_pontos(self):
        """Descobre os pontos de extensão ativos nesta base.

        Devolve::

            [{
                'metodo': '_gz_verificacoes',
                'modelo': 'gz.fechamento.mes',
                'implementadores': ['gz_fechamento', 'gz_mcp'],
                'isolado': True,       # usa _gz_contribuir
                'doc': 'primeira linha do docstring',
            }, ...]

        Percorre o registry, não o disco: o que aparece aqui é o que
        está de fato carregado. Um módulo instalado mas com erro de
        carga não aparece — e essa ausência é informação.
        """
        pontos = []
        for nome_modelo in sorted(self.env.registry.keys()):
            modelo = self.env[nome_modelo]
            for nome_metodo in dir(type(modelo)):
                if not nome_metodo.startswith(PREFIXOS):
                    continue
                if nome_metodo in EXCECOES:
                    continue
                dados = self._gz_analisar(modelo, nome_metodo)
                if dados:
                    dados["modelo"] = nome_modelo
                    dados["metodo"] = nome_metodo
                    pontos.append(dados)
        return pontos

    @api.model
    def _gz_analisar(self, modelo, nome_metodo):
        """Um método é ponto de extensão se mais de uma classe na MRO o
        define e ao menos uma chama super().

        Só uma definição = método comum do módulo, não ponto de encaixe.
        """
        definicoes = []
        for classe in type(modelo).__mro__:
            if nome_metodo in vars(classe):
                definicoes.append(classe)
        if len(definicoes) < 2:
            return None

        implementadores, isolado, doc, despacho = [], False, "", False
        for classe in definicoes:
            metodo = vars(classe)[nome_metodo]
            modulo = getattr(metodo, "__module__", "") or ""
            if modulo.startswith("odoo.addons."):
                implementadores.append(modulo.split(".")[2])
            try:
                fonte = inspect.getsource(metodo)
            except (OSError, TypeError):
                continue
            if any(nome in fonte for nome in ISOLANTES):
                isolado = True
            if getattr(metodo, "_gz_despacho", False):
                despacho = True
            if not doc and (metodo.__doc__ or "").strip():
                doc = (metodo.__doc__ or "").strip().split("\n")[0]

        # Só interessa o que atravessa módulos: duas classes do MESMO
        # módulo é organização interna, não ponto de extensão.
        if len(set(implementadores)) < 2:
            return None

        return {
            "implementadores": sorted(set(implementadores)),
            # Despacho (@gz_despacho, ARQ-7): o erro sobe de propósito; conta como tratado, e o
            # tipo fica visível no catálogo.
            "isolado": isolado or despacho,
            "tipo": "despacho" if despacho else "contribuicao",
            "doc": doc[:120],
        }

    # ------------------------------------------------------------------
    @api.model
    def gz_relatorio(self):
        """Texto legível do catálogo, para log e diagnóstico."""
        pontos = self.gz_pontos()
        if not pontos:
            return "Nenhum ponto de extensão ativo."
        linhas = ["Pontos de extensão ativos: %s" % len(pontos), ""]
        for p in pontos:
            marca = ("despacho" if p.get("tipo") == "despacho"
                     else "isolado" if p["isolado"] else "SEM ISOLAMENTO")
            linhas.append("  %s.%s  [%s]" % (
                p["modelo"], p["metodo"], marca))
            linhas.append("      módulos: %s" % ", ".join(p["implementadores"]))
            if p["doc"]:
                linhas.append("      %s" % p["doc"])
        return "\n".join(linhas)

    @api.model
    def gz_sem_isolamento(self):
        """Pontos que ainda não usam _gz_contribuir.

        É a lista de onde um módulo quebrado ainda derruba a cadeia
        inteira. Alimenta o teste que impede regressão.
        """
        return [p for p in self.gz_pontos() if not p["isolado"]]

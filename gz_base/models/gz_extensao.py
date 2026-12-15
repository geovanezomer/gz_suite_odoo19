# Copyright (C) 2026 GZ Consultoria
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
"""Pontos de extensão que sobrevivem a um implementador quebrado.

O problema
----------
A base usa herança do Odoo como ponto de encaixe entre módulos: quem
declara define o método e devolve o básico; quem estende sobrescreve e
chama ``super()``. É o padrão certo — o Odoo encadeia sozinho, e a
dependência corre no sentido correto.

Só que o encadeamento é **tudo ou nada**. Se um implementador levantar
exceção, a cadeia inteira morre junto::

    gz_fechamento._gz_verificacoes()
        └── gz_mcp._gz_verificacoes()      ← falha aqui
            └── super()                     ← nunca retorna

O checklist de fechamento some INTEIRO, incluindo as verificações do
próprio gz_fechamento, que estavam corretas. Ninguém vê "a verificação
do MCP falhou" — vê a tela de fechamento quebrada, e o culpado aparente
é o módulo errado.

É o mesmo modo de falha dos crons sem savepoint, corrigido treze vezes
nesta base. Na cadeia de extensão passou despercebido porque o "laço" é
implícito: quem itera é o Odoo, não o nosso código.

Como usar
---------
A implementação chama ``super()`` normalmente e passa a SUA contribuição
por ``_gz_contribuir``::

    def _gz_verificacoes(self):
        verificacoes = super()._gz_verificacoes()
        return self._gz_contribuir(
            verificacoes, self._verificacoes_fiscais,
            descricao="verificações fiscais do gz_mcp")

Se ``_verificacoes_fiscais`` falhar, ``verificacoes`` volta intacta —
com tudo que os módulos anteriores contribuíram — e o log registra o
quê e por quê. O checklist perde um item em vez de sumir.

Por que helper e não decorador
------------------------------
A primeira versão era um decorador que envolvia o método inteiro e, ao
falhar, tentava recuperar o resultado chamando ``super(type(self),
self)``. Não funciona de forma confiável no Odoo: ``type(self)`` é a
classe de registry montada dinamicamente, e a MRO dali não se comporta
como a de uma classe Python comum — o super() poderia pular elos ou
repetir contribuições.

O helper separa explicitamente o que veio antes (já em mãos) do que
este módulo acrescenta (o que pode falhar). Sem mágica de MRO, e o
código passa a dizer qual parte é arriscada.
"""
import logging

from odoo import api, models

_logger = logging.getLogger(__name__)


def gz_despacho(metodo):
    """Marca um ponto de extensão de DESPACHO (ARQ-7, pacote B3, 12/11/2026; vem do 20).

    Há pontos em que cada módulo trata o SEU caso e passa o resto adiante com super() — o canal de
    envio, a assinatura, a cobrança. Ali o erro PRECISA subir: é ele que marca o envio como falho.
    Isolar com `_gz_contribuir` engoliria o erro e o envio apareceria como feito.

    A marca diz ao catálogo (`gz.extensao.registro`) que a ausência de isolamento é de propósito — o
    motivo fica no método, não numa lista à mão. Use só onde engolir o erro estaria errado; onde há o
    que acumular, ou um valor seguro para devolver, use `_gz_contribuir`.
    """
    metodo._gz_despacho = True
    return metodo


class GzExtensivel(models.AbstractModel):
    _name = "gz.extensivel"
    _description = "Contribuição isolada em pontos de extensão"

    def _register_hook(self):
        """ARQ-5 (pacote B3): ao subir o servidor (e a cada -u), um WARNING por biblioteca da suíte
        que falta a um módulo INSTALADO, com o comando de instalação (`gz_base/bibliotecas.py`).
        Antes a função ficava desligada em silêncio (`except ImportError`)."""
        super()._register_hook()
        if self._name != "gz.extensivel":
            return  # os modelos que herdam o mixin também passam aqui: o aviso sai uma vez só
        from .. import bibliotecas
        ausentes = bibliotecas.faltando()
        if not ausentes:
            return
        todos = sorted({c for modulo, _msg in ausentes for c in bibliotecas.consumidores(modulo)})
        self.env.cr.execute(
            "SELECT name FROM ir_module_module WHERE state = 'installed' AND name = ANY(%s)",
            [todos])
        instalados = {linha[0] for linha in self.env.cr.fetchall()}
        for modulo, mensagem in ausentes:
            if instalados & set(bibliotecas.consumidores(modulo)):
                _logger.warning("GZ: %s", mensagem)

    @api.model
    def _gz_contribuir(self, base, contribuicao, descricao="",
                       combinar=None):
        """Soma a contribuição deste módulo, isolando a falha.

        :param base: o que os módulos anteriores já devolveram. É o que
            se preserva quando a contribuição falha.
        :param contribuicao: callable sem argumentos que devolve o que
            este módulo acrescenta.
        :param descricao: identifica o ponto no log. Vale escrever bem:
            é a única pista de quem lê o log às 3h da manhã.
        :param combinar: como juntar. Por padrão, concatena listas e
            atualiza dicionários — os dois formatos que os pontos
            existentes usam.

        O savepoint vai junto porque a contribuição pode ter consultado
        o banco antes de falhar. Sem ele, um erro de banco deixa o
        cursor abortado e derruba os elos SEGUINTES em cascata —
        exatamente o que o isolamento veio evitar.
        """
        try:
            with self.env.cr.savepoint():
                extra = contribuicao()
        except Exception:  # noqa: BLE001
            _logger.warning(
                "GZ extensão: '%s' falhou e foi OMITIDA. As contribuições "
                "dos demais módulos seguem valendo.",
                descricao or getattr(contribuicao, "__name__", "?"),
                exc_info=True)
            return base

        if extra is None:
            return base
        if combinar is not None:
            return combinar(base, extra)
        if isinstance(base, list):
            return base + list(extra)
        if isinstance(base, dict):
            resultado = dict(base)
            resultado.update(extra)
            return resultado

        # Tipo não previsto: devolve a contribuição e avisa. Melhor o
        # formato inesperado aparecer em desenvolvimento que produzir um
        # comportamento silencioso e estranho em produção.
        _logger.warning(
            "GZ extensão: '%s' opera sobre %s, que não é lista nem "
            "dicionário — passe 'combinar' explicitamente.",
            descricao, type(base).__name__)
        return extra

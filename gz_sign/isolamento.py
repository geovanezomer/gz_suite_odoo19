# -*- coding: utf-8 -*-
"""Erro isolado num savepoint, sem engolir a concorrência (FN6, pacote 2110b).

**O defeito.** O `gz_sign` tinha `try/except Exception` em volta do que não pode derrubar a
assinatura (o gancho da origem, o WhatsApp, a montagem do PDF, o hash da cotação). Sem savepoint,
um erro de BANCO ali dentro era registrado no log e engolido, mas a transação ficava abortada: a
consulta seguinte dava "current transaction is aborted" (`InFailedSqlTransaction`) e a assinatura
inteira se perdia — a pessoa via erro. E um erro de CONCORRÊNCIA (serialização, deadlock, trava
não disponível) engolido virava isso mesmo, quando o Odoo saberia repetir a requisição.

**A regra, uma só para o módulo** (`gz_sign_isolado`):

* o que já estava pendente de quem chama é gravado ANTES, fora do `try` (é o `flush` do
  `_FlushingSavepoint`): erro na assinatura em si sobe, nunca é engolido;
* o trecho roda num savepoint. Erro comum (inclusive de banco: SQL inválido, constraint, um erro
  que o próprio trecho engoliu e deixou a transação abortada) desfaz SÓ o savepoint, vai ao log e
  quem chama segue com a transação utilizável (`isolado.erro` diz o que houve);
* erro de concorrência do PostgreSQL — o erro, a causa ou o contexto dele — SOBE, para o
  `odoo.service.model.retrying` repetir a requisição inteira. A lista é a do próprio Odoo 19
  (`PG_CONCURRENCY_EXCEPTIONS_TO_RETRY` + `ConcurrencyError`, as que o `retrying` repete), mais
  a `ReadOnlySqlTransaction` (o `odoo.http` repete a rota só de leitura com cursor de escrita).

O savepoint é fechado à mão no erro: se o trecho engoliu um erro de banco e terminou "normal", o
`RELEASE SAVEPOINT` falha com a transação abortada e o `with cr.savepoint()` sozinho deixaria a
transação suja; aqui a falha do fechamento também desfaz o savepoint.

Não desfaz efeito fora do banco (mensagem já enviada, `cr.postcommit` registrado no trecho).
"""
import logging

from psycopg2.errors import ReadOnlySqlTransaction

from odoo.exceptions import ConcurrencyError
from odoo.service.model import PG_CONCURRENCY_EXCEPTIONS_TO_RETRY

# A lista do `odoo.service.model.retrying` (Odoo 19) e, com ela, a gravação numa rota só de
# leitura, que o `odoo.http` repete com um cursor de escrita (`Request._serve_db`).
ERROS_PARA_REPETIR = tuple(PG_CONCURRENCY_EXCEPTIONS_TO_RETRY) + (
    ConcurrencyError, ReadOnlySqlTransaction)


def gz_sign_concorrencia(erro):
    """O erro de concorrência (para o Odoo repetir) em `erro` ou na cadeia dele, ou None."""
    vistos = set()
    while erro is not None and id(erro) not in vistos:
        if isinstance(erro, ERROS_PARA_REPETIR):
            return erro
        vistos.add(id(erro))
        erro = erro.__cause__ or erro.__context__
    return None


class gz_sign_isolado:
    """`with gz_sign_isolado(cr, logger, "mensagem %s", arg) as isolado:` — ver o módulo.

    Depois do bloco, `isolado.erro` é None (correu bem) ou o erro comum registrado e desfeito.
    `nivel` é o do log (padrão: erro com o traceback).
    """

    def __init__(self, cr, logger, mensagem, *args, nivel=logging.ERROR):
        self._cr = cr
        self._logger = logger
        self._mensagem = mensagem
        self._args = args
        self._nivel = nivel
        self._ponto = None
        self.erro = None

    def __enter__(self):
        # FORA da proteção: o `flush` do pendente de quem chama (a assinatura) acontece aqui.
        self._ponto = self._cr.savepoint()
        return self

    def __exit__(self, tipo, erro, _tb):
        if tipo is None:
            try:
                self._ponto.close(rollback=False)
                return False
            except Exception as falha:  # noqa: BLE001 — o trecho deixou a transação abortada
                erro = falha
        elif not issubclass(tipo, Exception):
            # KeyboardInterrupt, SystemExit: desfaz e deixa passar
            self._fechar_desfazendo()
            return False
        self._fechar_desfazendo()
        concorrencia = gz_sign_concorrencia(erro)
        if concorrencia is not None:
            self._logger.info(self._mensagem + " — concorrência (%s): sobe para o Odoo repetir",
                              *self._args, type(concorrencia).__name__)
            if concorrencia is erro and tipo is not None:
                return False        # o próprio erro segue subindo
            raise concorrencia
        self.erro = erro
        self._logger.log(self._nivel, self._mensagem + " — %s", *self._args, erro,
                         exc_info=(type(erro), erro, erro.__traceback__))
        return True

    def _fechar_desfazendo(self):
        if not self._ponto.closed:
            # ROLLBACK TO SAVEPOINT vale mesmo com a transação abortada
            self._ponto.close(rollback=True)

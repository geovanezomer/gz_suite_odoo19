# -*- coding: utf-8 -*-
"""Token fora do log de requisição (achado 6 da auditoria de 16/10/2026).

O link de assinatura (`/gz/sign/<token>`), a página de termos da unidade (`/gz/termos/<token>`)
e os links do autoatendimento (`/adesao/r/<id>/<token>`...) levam a CREDENCIAL no caminho. O
banco guarda só a impressão do token; a linha de requisição do servidor guardava o caminho
inteiro — quem lia `docker logs` ou o arquivo de log reabria a página por até 90 dias.

**Quem escreve a linha (Odoo 19, conferido no fonte).** `odoo/service/server.py`,
`CommonRequestHandler.log_request` (herda `werkzeug.serving.WSGIRequestHandler`): monta
`"GET /caminho HTTP/1.1"` e chama `self.log("info", '"%s" %s %s', msg, code, size)`, que vai a
`werkzeug._internal._log` → `logging.getLogger("werkzeug").info(<prefixo com IP e data> +
'"%s" %s %s', msg, code, size)`. O CAMINHO está em `record.args[0]`, não em `record.msg`; e a
linha sai em `send_response`, antes do cabeçalho — com `--log-level` de sempre. O Odoo já pendura
um filtro nesse logger (`odoo/netsvc.py`, `PerfFilter`, que só acrescenta `perf_info`). O
`odoo.http` também escreve o caminho no aviso de CSRF (`"CSRF validation failed on path '%s'"`):
o mesmo filtro vai nos dois loggers.

**Como mascara.** Cada módulo dono registra os seus prefixos no próprio `__init__.py`:

    from odoo.addons.gz_sign import log_tokens
    log_tokens.registrar("/gz/termos/", 1, exceto=("sair", "painel"))

`segmentos` é quantos pedaços do caminho depois do prefixo são credencial (o id junto do token
também sai). `/gz/sign/abc…/documento` vira `/gz/sign/***/documento`; `?` e o resto da linha
ficam como estavam. `exceto`: primeiro segmento que não é token (`/gz/termos/painel`) — a linha
fica inteira.

**Nunca derruba o log** (erro no filtro deixa o registro como veio) e **é idempotente**: o filtro
vive no logger, não no módulo — reimportar este arquivo (recarga do servidor, `importlib.reload`)
reaproveita o filtro que já está pendurado, com os prefixos já registrados, e nunca põe um
segundo.

O nginx da frente registra o mesmo caminho no `access.log`: o `log_format` que mascara está no
doc 04 (decisões e pendências).
"""
import logging
import re
import threading

#: Loggers que escrevem o caminho da requisição.
LOGGERS = ("werkzeug", "odoo.http")
MASCARA = "***"
#: Marca do filtro pendurado no logger (é ela que torna a instalação idempotente).
MARCA = "_gz_sign_mascara_tokens"
#: Um segmento de caminho: até a próxima barra, espaço, aspas, `?` ou `#`.
_SEGMENTO = r'[^/\s"\'?#]*'


class GzMascaraTokens(logging.Filter):
    """Troca por `***` os segmentos de credencial dos caminhos registrados."""

    def __init__(self):
        super().__init__()
        setattr(self, MARCA, True)
        self.prefixos = {}
        self.regex = None
        self.trava = threading.Lock()

    # ── registro ─────────────────────────────────────────────────────
    def registrar(self, prefixo, segmentos=1, exceto=()):
        if not (isinstance(prefixo, str) and prefixo.startswith("/") and prefixo.endswith("/")):
            raise ValueError("prefixo de token precisa começar e terminar com '/': %r" % (prefixo,))
        if not isinstance(segmentos, int) or segmentos < 1:
            raise ValueError("segmentos precisa ser inteiro >= 1: %r" % (segmentos,))
        with self.trava:
            atual = self.prefixos.get(prefixo)
            excecoes = frozenset(exceto or ())
            if atual:
                # Registrar de novo (recarga) não encolhe o que já valia.
                segmentos = max(segmentos, atual[0])
                excecoes = excecoes & atual[1]
            self.prefixos[prefixo] = (segmentos, excecoes)
            # Prefixo mais longo primeiro: `/adesao/documentos/agora/` antes de `/adesao/documentos/`.
            alternativas = "|".join(re.escape(p) for p in sorted(
                self.prefixos, key=len, reverse=True))
            self.regex = re.compile(r"(%s)(%s(?:/%s)*)" % (alternativas, _SEGMENTO, _SEGMENTO))

    # ── mascaramento ─────────────────────────────────────────────────
    def _trocar(self, achado):
        prefixo, resto = achado.group(1), achado.group(2)
        segmentos, excecoes = self.prefixos.get(prefixo, (1, frozenset()))
        partes = resto.split("/")
        if not partes[0] or partes[0] in excecoes:
            return achado.group(0)
        sobra = partes[segmentos:]
        return prefixo + MASCARA + ("/" + "/".join(sobra) if sobra else "")

    def mascarar(self, texto):
        regex = self.regex
        if regex is None or not isinstance(texto, str):
            return texto
        return regex.sub(self._trocar, texto)

    def filter(self, record):
        try:
            if self.regex is not None:
                if isinstance(record.msg, str):
                    record.msg = self.mascarar(record.msg)
                if isinstance(record.args, tuple):
                    record.args = tuple(self.mascarar(a) for a in record.args)
                elif isinstance(record.args, dict):
                    record.args = {k: self.mascarar(v) for k, v in record.args.items()}
        except Exception:  # noqa: BLE001 — o log nunca cai por causa da máscara
            pass
        return True


def _instalar():
    """O filtro pendurado nos loggers — o que já estava lá, ou um novo. Um só por logger."""
    filtro = None
    for nome in LOGGERS:
        for existente in logging.getLogger(nome).filters:
            if getattr(existente, MARCA, False):
                filtro = filtro or existente
    filtro = filtro or GzMascaraTokens()
    for nome in LOGGERS:
        logger = logging.getLogger(nome)
        for existente in list(logger.filters):
            if getattr(existente, MARCA, False) and existente is not filtro:
                logger.removeFilter(existente)
        if filtro not in logger.filters:
            logger.addFilter(filtro)
    return filtro


FILTRO = _instalar()


def registrar(prefixo, segmentos=1, exceto=()):
    """Registra um caminho cujos `segmentos` seguintes são credencial (ver o topo do arquivo)."""
    _instalar().registrar(prefixo, segmentos, exceto)


def prefixos():
    """{prefixo: (segmentos, exceções)} registrados até agora (para conferência e testes)."""
    return dict(_instalar().prefixos)


def mascarar(texto):
    """O texto como o log o escreveria."""
    return _instalar().mascarar(texto)

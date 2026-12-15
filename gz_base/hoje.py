# -*- coding: utf-8 -*-
"""A data e a hora da UNIDADE — o ajudante único de "hoje" da suíte (ARQ-1, pacote B, 12/11/2026).

O defeito
---------
``fields.Date.today()``/``date.today()`` dão a data UTC do servidor, e
``fields.Date.context_today(self)`` dá a data no fuso do USUÁRIO. As rotinas agendadas rodam como o
superusuário, sem fuso: as duas viram data UTC. Entre 21h e 24h de Brasília o "hoje" já é amanhã
(o PROC-8 registrou esse defeito três vezes). O certo morava só no gz_clinica
(``res.company._gz_hoje``), e os módulos financeiros não o alcançavam.

A regra
-------
"Hoje" é o dia no fuso da empresa (unidade) dona do registro: o fuso do parceiro da empresa
(``res.company.partner_id.tz``); sem ele, ou inválido, :data:`FUSO_PADRAO`. O fuso do usuário não
entra — duas pessoas da mesma unidade com navegadores em fusos diferentes veem o mesmo dia.

O fuso é ``pytz`` (como o resto do Odoo 19: ``fields.Datetime.context_timestamp``); os chamadores do
gz_clinica fazem ``fuso.localize(...)``. O relógio é o ``fields.Datetime.now()``, que o
``freeze_time`` dos testes trava.

Uso::

    from odoo.addons.gz_base.hoje import hoje, agora, fuso

    # rotina: um "hoje" por empresa do registro
    for titulo in titulos:
        if titulo.vencimento < hoje(titulo.env, titulo.company_id):
            ...
    # valor padrão de campo Date (empresa ativa de quem cria)
    data = fields.Date(default=lambda self: hoje(self.env))

``empresa`` é um ``res.company`` (vazio ou ausente = a empresa ativa, ``env.company``; vários = o
primeiro). ``momento`` (datetime UTC ingênuo, como o Odoo grava) troca o "agora" — serve para saber
o dia local de um ``Datetime`` gravado.

A catraca ``gz_base:TestCatracas.test_datas_utc`` (``lint.datas_utc``) conta os usos de data UTC/do
usuário fora de teste e só deixa a contagem cair. Uso revisto leva ``# data-utc: <motivo>`` na linha.
"""
import pytz

from odoo import fields

#: Fuso quando a empresa não tem um no cadastro (a suíte é de empresa brasileira).
FUSO_PADRAO = "America/Sao_Paulo"


def _empresa(env, empresa=None):
    empresa = empresa if empresa is not None else env.company
    return (empresa[:1] or env.company).sudo()


def fuso(env, empresa=None):
    """O fuso (``pytz``) da empresa: o do parceiro dela, ou :data:`FUSO_PADRAO`."""
    nome = _empresa(env, empresa).partner_id.tz or FUSO_PADRAO
    try:
        return pytz.timezone(nome)
    except pytz.UnknownTimeZoneError:
        return pytz.timezone(FUSO_PADRAO)


def agora(env, empresa=None, momento=None):
    """O datetime CONSCIENTE (com fuso) de agora — ou de ``momento`` (UTC ingênuo) — na unidade."""
    momento = momento or fields.Datetime.now()
    if momento.tzinfo is None:
        momento = pytz.utc.localize(momento)
    return momento.astimezone(fuso(env, empresa))


def hoje(env, empresa=None, momento=None):
    """A data de hoje (``date``) no fuso da unidade — ou a data local de ``momento``."""
    return agora(env, empresa, momento).date()

# -*- coding: utf-8 -*-
"""O RELÓGIO dos testes da suíte (obra ARQ, F2, 15/12/2026): um jeito só de fixar o "hoje" da unidade.

O "hoje" do código é o dia da UNIDADE (`odoo.addons.gz_base.hoje.hoje`), e o relógio dele é o
`fields.Datetime.now()`. O `freeze_time` do Odoo 19 (`odoo/tests/common.py`) trava esse relógio — não
há gancho no código de produção, e não precisa: `hoje()` não guarda estado.

Dois usos, um dono (este arquivo; o `gz_clinica/tests/comum.py` só o usa):

* **O dia da unidade numa hora dada** — `relogio(dia, hora, env=..., empresa=...)`: o instante UTC
  em que o relógio da UNIDADE marca `dia` às `hora` (o fuso é o da unidade, pela mesma
  `gz_base.hoje.fuso` da produção). Serve de gerenciador de contexto, de decorador de método e de
  decorador de classe (é o `freeze_time` do Odoo)::

      from odoo.addons.gz_base.tests.relogio import relogio

      with relogio(date(2026, 6, 14), time(23, 30), env=self.env, empresa=unidade):
          ...   # 23h30 de 14/06 na unidade (02h30 de 15/06 em UTC)

  Sem `env`, o fuso é o `FUSO_PADRAO` (o decorador não tem `env` à mão). Sem `dia`, o dia de hoje
  da unidade.

* **O relógio da classe** — `RelogioDaUnidade` (mixin; o `GzClinicaTestCase` já o traz): o "hoje"
  do teste (`fields.Date.today()`) e o da unidade são o mesmo a qualquer hora em que a suíte rode
  (`inicio_do_relogio`). Movido do `gz_clinica/tests/comum.py` (F5.1, obra 2811) para cá: o
  relógio não é regra da clínica, e o `gz_clinica_caixa` o usava pelo `gz_clinica`.

Módulo auxiliar (fora do `tests/__init__.py`): os testes dele estão em `test_f2_relogio.py`.
"""
import datetime as _dt

import pytz

from odoo.tests import freeze_time

from odoo.addons.gz_base.hoje import FUSO_PADRAO, fuso as fuso_da_unidade, hoje as hoje_da_unidade

#: A hora padrão do `relogio`: meio-dia na unidade (longe das duas viradas, a local e a UTC).
MEIO_DIA = _dt.time(12, 0)

#: A partir desta hora (de Brasília) o dia UTC já é o de amanhã — ou está a menos de meia hora de
#: ser (a margem cobre a classe que leva minutos). Às 21:00 de Brasília são 00:00 UTC.
HORA_DA_VIRADA = _dt.time(20, 30)


def instante(dia, hora=MEIO_DIA, fuso=None):
    """O instante UTC (ingênuo, como o Odoo grava) em que a unidade de fuso `fuso` (pytz ou nome;
    padrão `FUSO_PADRAO`) marca `dia` às `hora`."""
    zona = fuso if fuso is not None and not isinstance(fuso, str) else pytz.timezone(
        fuso or FUSO_PADRAO)
    local = zona.localize(_dt.datetime.combine(dia, hora))
    return local.astimezone(pytz.utc).replace(tzinfo=None)


def relogio(dia=None, hora=MEIO_DIA, env=None, empresa=None, tick=False):
    """O `freeze_time` (do Odoo 19) no instante em que a unidade marca `dia` às `hora`.

    `env`/`empresa`: a unidade (o fuso dela, `gz_base.hoje.fuso`); sem `env`, `FUSO_PADRAO`.
    `dia`: sem ele, o dia de hoje da unidade. `tick=True`: o relógio anda a partir dali (o que mede
    intervalo, como código que expira)."""
    zona = fuso_da_unidade(env, empresa) if env is not None else pytz.timezone(FUSO_PADRAO)
    if dia is None:
        dia = hoje_da_unidade(env, empresa) if env is not None else \
            _dt.datetime.now(pytz.utc).astimezone(zona).date()
    return freeze_time(instante(dia, hora, zona), tick=tick)


def inicio_do_relogio(agora_utc=None):
    """O instante (UTC ingênuo) em que o relógio de uma classe de teste começa (F5.1, ODO-6).

    O "hoje" do código é o dia da unidade (`gz_base.hoje.hoje`, `res.company._gz_hoje`); muitos
    testes comparam com o dia UTC (`fields.Date.today()`, `context_today` de quem não tem fuso).
    Entre 21h e 24h de Brasília os dois diferem — era a quebra dos testes que rodavam à noite.

    * Fora da janela: o próprio agora. O relógio do teste é o de sempre, e o do PostgreSQL
      (`now()` no SQL, `create_date`, `cr.now()`), que nenhum `freeze_time` alcança, continua
      batendo com ele. Por isso não se congela "ao meio-dia": de madrugada, às 3h, o Python
      estaria 9 horas à frente do banco, e à noite 11 horas atrás — e há testes que gravam
      `now() - interval '5 hours'` no SQL e rodam a rotina no Python.
    * Na janela (20h30–24h de Brasília): pula para 00:01 de amanhã em Brasília (03:01 UTC), onde
      os dois dias voltam a ser o mesmo. O Python fica no máximo 3h30 À FRENTE do banco (o que o
      banco grava parece "de antes", o sentido natural)."""
    agora_utc = agora_utc or _dt.datetime.now(_dt.timezone.utc).replace(tzinfo=None)
    zona = pytz.timezone(FUSO_PADRAO)
    local = pytz.utc.localize(agora_utc).astimezone(zona)
    if local.time() < HORA_DA_VIRADA:
        return agora_utc
    return instante(local.date() + _dt.timedelta(days=1), _dt.time(0, 1), zona)


def relogio_da_base(agora_utc=None):
    """O `freeze_time` da classe: começa em `inicio_do_relogio()` e ANDA (`tick=True`), para o que
    mede intervalo (código que expira, limite por minuto) continuar valendo."""
    relogio_classe = freeze_time(inicio_do_relogio(agora_utc), tick=True)
    relogio_classe.gz_da_base = True
    return relogio_classe


class RelogioDaUnidade:
    """Mixin do relógio da base (F5.1): o "hoje" do teste é o "hoje" da unidade a qualquer hora.

    `class TestX(RelogioDaUnidade, TransactionCase)` — o mixin vem ANTES, para montar o
    `freeze_time` antes do `setUpClass` do Odoo, que o liga. Uma subclasse com `freeze_time` próprio
    (atributo ou decorador de classe) fica com o dela; o decorador de método e o `relogio(...)`
    empilham por cima. Não serve a teste de navegador (tour/HOOT): o relógio do navegador é outro."""

    @classmethod
    def setUpClass(cls):
        # Montado agora, e não na importação: a suíte leva horas e pode cruzar as 21h.
        if cls.freeze_time is None or getattr(cls.freeze_time, "gz_da_base", False):
            cls.freeze_time = relogio_da_base()
        super().setUpClass()

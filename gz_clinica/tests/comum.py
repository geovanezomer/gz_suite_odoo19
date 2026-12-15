# -*- coding: utf-8 -*-
"""Auxiliares compartilhados pelos testes do módulo.

**Por que existe.** `profissional_id` é `required=True` em
`gz.clinica.consulta`, e quase todo teste precisa de um. Repetir o
helper em cada classe produziu, na primeira tentativa, 47 erros de
`AttributeError`: acrescentei o método a uma classe do arquivo e os
métodos que o chamavam estavam em outra.

Mixin resolve de uma vez, e a próxima classe de teste já nasce com ele.
"""
import datetime as _dt
import types

import pytz

from odoo.tests import TransactionCase, freeze_time


def docs_da_transferencia(motivo_tipo="obito"):
    """O2B (obra 2011, onda 2): o que a transferência de titularidade exige — o motivo tipificado,
    a prova (certidão/declaração) e o termo assinado ANTES pelo novo titular (base64). Para os
    testes que transferem como parte do cenário:
    `v.gz_transferir_titularidade(novo, "sai", "Falecimento", **docs_da_transferencia())`."""
    import base64
    pdf = base64.b64encode(b"%PDF-1.4\n% documento de teste\n")
    return {"motivo_tipo": motivo_tipo, "prova": pdf, "prova_nome": "prova.pdf",
            "termo_novo": pdf, "termo_novo_nome": "termo_novo.pdf"}


def marca_do_servidor():
    """A sentinela das marcas de fluxo (`gz_clinica/models/gz_marcas.py`, FF3c): o valor com que o
    SERVIDOR marca o contexto — `with_context(gz_termos_desligados=marca_do_servidor())` nos testes
    que montam dados pelo caminho do sistema. `True` já não vale (é o que o cliente mandaria).

    Função, e não um `import` no topo do arquivo de teste: a prova dos vermelhos roda os testes
    desta onda sobre a tag anterior, onde o módulo ainda não existe — o `import` no topo derrubaria
    a carga de todos os testes do módulo. Lá, o servidor marcava com `True`: os dados montados pelo
    caminho do sistema ficam como eram, e os vermelhos falham pelo motivo deles."""
    try:
        from odoo.addons.gz_clinica.models.gz_marcas import MARCA
    except ImportError:          # a tag anterior à FF3c (só na prova dos vermelhos)
        return True
    return MARCA


def contato_de_teste(parceiro, **vals):
    """Grava o celular e o e-mail (ou outro campo) de um contato de TESTE pelo caminho do servidor
    (obra 0811, lote N1a): `contato_de_teste(titular, phone="+55 48 99999-0000")`.

    Desde a obra 0811 o celular e o e-mail de quem é titular só mudam pela troca provada
    (`res.partner._gz_atualizar_contato`); a trava do `res.partner.write` recusa todo o resto, também
    em `sudo` (`models/contato_troca.py`). Os testes que só ARRANJAM o cenário (o titular "já tinha"
    tal celular) gravam com a marca do servidor `gz_contato_troca` — nunca para provar a troca em si.

    Função, e não método da classe base: serve aos testes de todos os módulos (`from
    odoo.addons.gz_clinica.tests.comum import contato_de_teste`). Funciona também na tag anterior:
    lá a trava não existe e a marca não muda nada."""
    parceiro.sudo().with_context(gz_contato_troca=marca_do_servidor()).write(vals)
    return parceiro


def contexto_do_cliente(fuso, hoje, uid=1):
    """Contexto para avaliar o domínio de uma ação COMO O CLIENTE WEB.

    O cliente avalia `domain` de `ir.actions.act_window` com o py_js
    (`web/static/src/core/py_js/`): `context_today()` é o dia no fuso do
    navegador e `datetime.datetime(...).to_utc()` converte do fuso do
    navegador para UTC (`py_date.js`, `PyDateTime.to_utc`). O `datetime`
    do `safe_eval` do servidor não tem `to_utc` — sem esta emulação, um
    teste que avalia a ação no servidor não enxerga a conversão
    (integrador da onda 1, A15: "hoje" em campo Datetime).

    `fuso`: nome do fuso do navegador (o `tz` do usuário, nos testes).
    """
    zona = pytz.timezone(fuso or "UTC")

    class DatetimeDoCliente(_dt.datetime):
        def to_utc(self):
            ingenuo = _dt.datetime(self.year, self.month, self.day,
                                   self.hour, self.minute, self.second)
            return zona.localize(ingenuo).astimezone(pytz.UTC).replace(
                tzinfo=None)

    modulo = types.SimpleNamespace(
        datetime=DatetimeDoCliente, date=_dt.date, time=_dt.time,
        timedelta=_dt.timedelta)
    return {"uid": uid, "datetime": modulo, "context_today": lambda: hoje}


#: Fuso em que a suíte mede "hoje" (o mesmo `FUSO_PADRAO` de `gz_base/hoje.py`).
FUSO_DOS_TESTES = "America/Sao_Paulo"


#: A partir desta hora (de Brasília) o dia UTC já é o de amanhã — ou está a menos de meia hora de
#: ser (a margem cobre a classe que leva minutos). Às 21:00 de Brasília são 00:00 UTC.
HORA_DA_VIRADA = _dt.time(20, 30)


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
    zona = pytz.timezone(FUSO_DOS_TESTES)
    local = pytz.utc.localize(agora_utc).astimezone(zona)
    if local.time() < HORA_DA_VIRADA:
        return agora_utc
    amanha = zona.localize(_dt.datetime.combine(local.date() + _dt.timedelta(days=1),
                                                _dt.time(0, 1)))
    return amanha.astimezone(pytz.utc).replace(tzinfo=None)


def relogio_da_base(agora_utc=None):
    """O `freeze_time` (do Odoo 19, `odoo/tests/common.py`) da classe: começa em
    `inicio_do_relogio()` e ANDA (`tick=True`), para o que mede intervalo (código que expira,
    limite por minuto) continuar valendo."""
    relogio = freeze_time(inicio_do_relogio(agora_utc), tick=True)
    relogio.gz_da_base = True
    return relogio


class RelogioDaUnidade:
    """Mixin do relógio da base (F5.1): o "hoje" do teste é o "hoje" da unidade a qualquer hora.

    Para as classes de teste que não herdam `GzClinicaTestCase` (um `TransactionCase` ou um
    `HttpCase` de chamadas RPC de outro módulo): `class TestX(RelogioDaUnidade, TransactionCase)`
    — o mixin vem ANTES, para montar o `freeze_time` antes do `setUpClass` do Odoo, que o liga.
    Não serve a teste de navegador (tour/HOOT): o relógio do navegador é outro."""

    @classmethod
    def setUpClass(cls):
        # Montado agora, e não na importação: a suíte leva horas e pode cruzar as 21h.
        if cls.freeze_time is None or getattr(cls.freeze_time, "gz_da_base", False):
            cls.freeze_time = relogio_da_base()
        super().setUpClass()


class GzClinicaTestCase(RelogioDaUnidade, TransactionCase):
    """Base dos testes que criam consulta.

    O que a base garante a toda subclasse (F5.1 e F5.2, obra 2811):

    * **O relógio** (`freeze_time`, mecanismo do próprio `TransactionCase` do Odoo 19,
      `odoo/tests/common.py`, montado a cada `setUpClass`): o "hoje" do teste
      (`fields.Date.today()`) e o "hoje" do código (`gz_base.hoje`) são o mesmo a qualquer hora
      em que a suíte rode (`inicio_do_relogio`). Uma subclasse com `freeze_time` próprio (atributo
      ou decorador de classe) fica com o dela; o decorador de método empilha por cima.
    * **O modo do WhatsApp** (`gz_whatsapp.modo_envio`, FW1): "normal" no `setUpClass`, antes de
      a subclasse montar o cenário. A chave ausente vale "restrito" (`whatsapp_mkt`), e o banco de
      teste traz o valor que tiver: o resultado dependia do banco. A subclasse que prova o modo
      restrito o grava no próprio `setUp` (como já fazia) ou troca `gz_modo_envio`; `None` deixa o
      valor do banco.
    * **O profissional** (`_gz_profissional`): sempre criado pelo teste, nunca buscado no banco.
    """

    gz_modo_envio = "normal"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.gz_modo_envio:
            cls.env["ir.config_parameter"].sudo().set_param(
                "gz_whatsapp.modo_envio", cls.gz_modo_envio)  # FW1: modo Normal

    @classmethod
    def _gz_profissional(cls):
        """Profissional válido para os testes.

        Criar consulta sem ele estoura `NotNullViolation` do PostgreSQL
        — não `ValidationError` do ORM. O traceback aponta o `create`
        do `super()`, três camadas abaixo do teste, e o mesmo erro
        aparece com rostos diferentes conforme a suíte.

        CRIA o próprio profissional, uma vez por classe (ODO-7/ODO-B2): até a obra 2811 ele
        buscava um funcionário existente e o marcava como profissional — o resultado mudava
        conforme o banco. Criado no `setUpClass`, vale para a classe inteira; criado dentro de um
        teste, o rollback do teste o leva, e o próximo teste cria outro.
        """
        emp = cls.__dict__.get("_gz_profissional_criado")
        if emp is not None and emp.exists():
            return emp
        emp = cls.env["hr.employee"].create({
            "name": "Profissional de Teste",
            "is_profissional_saude": True,
        })
        cls._gz_profissional_criado = emp
        return emp

    #: Obra 0512 (Q47): o paciente de teste nasce ADULTO — só adulto (com a data de nascimento) vira
    #: titular, e o cenário comum dos testes põe o paciente como titular. Quem testa a idade passa
    #: `data_nascimento` (inclusive `False`).
    IDADE_PADRAO_DO_PACIENTE = 40

    @classmethod
    def _gz_paciente(cls, nome="Paciente de Teste", **extra):
        if "data_nascimento" not in extra:
            extra["data_nascimento"] = _dt.date(
                _dt.date.today().year - cls.IDADE_PADRAO_DO_PACIENTE, 1, 1)
        return cls.env["res.partner"].create(dict({
            "name": nome, "is_paciente": True,
        }, **extra))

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

from odoo.tests import TransactionCase

from odoo.addons.gz_base.tests.relogio import RelogioDaUnidade

from . import fabrica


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


# O relógio da base (F5.1) mora no `gz_base` desde a F2 da obra ARQ (o relógio não é regra da
# clínica): `odoo.addons.gz_base.tests.relogio` (`RelogioDaUnidade`, `relogio`, `inicio_do_relogio`).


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

    @classmethod
    def _gz_paciente(cls, nome="Paciente de Teste", **extra):
        """O paciente de teste, pela fábrica (`fabrica.pessoa`, F2): nasce ADULTO (Q47 — só adulto
        vira titular, e o cenário comum põe o paciente como titular). Quem testa a idade passa
        `data_nascimento` (inclusive `False`)."""
        return fabrica.pessoa(cls.env, nome, **extra)


def afirmar_entra_a_mais(caso, vinculo):
    """S1 (sabatina do dono, 06/12/2026; obra ARQ F3): a entrada "no lugar" de quem saiu, sem troca
    no plano, NÃO é recusada — entra a mais (não gasta troca), com a taxa de inclusão."""
    inclusao = vinculo.evento_ids.filtered(lambda e: e.tipo == "inclusao")[:1]
    caso.assertTrue(inclusao, "a pessoa entrou")
    caso.assertFalse(inclusao.eh_troca, "acima do limite: não conta como troca")
    caso.assertIn("inclusão a mais", inclusao.motivo or "")

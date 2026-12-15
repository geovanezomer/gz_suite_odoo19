# -*- coding: utf-8 -*-
"""A FÁBRICA dos dados de teste da família (obra ARQ, F2, 15/12/2026) — dona: `gz_clinica`.

Por que existe
--------------
Cada regra nova da família obrigava a remendar centenas de testes: a "titular só adulto" (Q47) pôs
a data de nascimento adulta em 55 importações de `adulto.py` e em cada `_titular` à mão; a
importação recusada e o termo exigido na aprovação quebraram outros tantos. Cada arquivo montava a
sua família (`_titular`, `_dep`, `_familia`, `_cpf`… repetidos em dezenas de arquivos). Aqui fica
o jeito ÚNICO de montar pessoa, convênio, plano e vínculo nos testes: a próxima regra (o motor de
família, F3) muda o INTERIOR destas funções, e os testes não mudam.

O que a fábrica garante
-----------------------
* **Pessoa ADULTA por padrão** (`IDADE_ADULTA`, 40 anos), relativa a hoje (nunca uma data fixa).
  A idade mínima de titular é a da produção (`IDADE_ADULTO`, importada, não copiada); a borda se
  monta com `nascimento_na_borda`.
* **Vínculo por um ponto só** (`vinculo`): todo `create` do `gz.clinica.paciente.convenio` da
  fábrica passa por ele — é ele que a E1 troca por `efetivar(Ator.sistema("teste"))`.
* **Nada além do pedido**: o plano só leva a vigência padrão (2020) e o que o teste passa; o
  convênio, a mensalidade e o valor do dependente. O resto fica com o padrão do modelo.

Uso (funções, `env` primeiro — o `env` leva o usuário e o contexto de quem grava)::

    from odoo.addons.gz_clinica.tests import fabrica

    fam = fabrica.familia(env, n_dependentes=2, plano={"trocas_max": 0})
    fam.vinculo, fam.vinculos_dependentes, fam.convenio, fam.plano
    tit = fabrica.titular(env, convenio, nome="Ana", uc="UC-1")
    dep = fabrica.dependente(env, tit, nome="Bia", idade=8)

Os módulos que dependem do `gz_clinica` importam daqui; o termo assinado é do
`gz_contratos_clinica` (`tests/fabrica.py` de lá) e o pedido de adesão do `gz_clinica_adesao`.
Módulo auxiliar (fora do `tests/__init__.py`); os testes dele: `test_f2_fabrica.py`.
"""
import datetime as _dt
import hashlib
import itertools

from dateutil.relativedelta import relativedelta

from odoo.addons.gz_clinica.models.vinculo_titular_adulto import IDADE_ADULTO

#: a idade padrão da pessoa dos dados de teste (adulta com folga: vira titular em qualquer regra)
IDADE_ADULTA = 40

#: vigência padrão do plano da fábrica (antes de qualquer adesão de teste)
VIGENCIA_PADRAO = "2020-01-01"

_sequencia = itertools.count(1)


# ── datas ─────────────────────────────────────────────────────────────────────────────────────
def nascimento(idade=IDADE_ADULTA):
    """1º de janeiro de `idade` anos atrás (a idade vale o ano inteiro, em qualquer fuso)."""
    return _dt.date(_dt.date.today().year - idade, 1, 1)


#: a data de nascimento adulta padrão (calculada ao carregar os testes)
NASCIMENTO_ADULTO = nascimento()


def nascimento_na_borda(hoje, anos=IDADE_ADULTO, dias=0):
    """A data de nascimento de quem faz `anos` anos `dias` dias depois de `hoje` (`dias=0`: faz
    hoje; `dias=1`: faz amanhã). `hoje` é o dia da unidade (`gz_base.hoje.hoje`)."""
    return hoje - relativedelta(years=anos) + relativedelta(days=dias)


# ── CPF ───────────────────────────────────────────────────────────────────────────────────────
def cpf(base, formatado=True):
    """CPF VÁLIDO (fictício) a partir de 9 dígitos — texto ("411222333") ou número (741000001;
    fica com os 9 últimos, completado com zeros). `formatado`: "000.000.000-00"; sem ele, só os
    11 dígitos. Substitui as cópias `_cpf`/`cpf_de_teste` que cada arquivo tinha."""
    texto = base if isinstance(base, str) else "%09d" % (base % 10 ** 9)
    digitos = [int(c) for c in texto]
    for tamanho in (9, 10):
        soma = sum(digitos[i] * (tamanho + 1 - i) for i in range(tamanho))
        digitos.append((soma * 10) % 11 % 10)
    s = "".join(map(str, digitos))
    return "%s.%s.%s-%s" % (s[:3], s[3:6], s[6:9], s[9:]) if formatado else s


def cpf_digitos(base):
    """`cpf(base)` só com os 11 dígitos (o que o formulário e a planilha gravam)."""
    return cpf(base, formatado=False)


def cpf_do_nome(nome):
    """FN1 (2110b): um CPF VÁLIDO e estável para o NOME (o mesmo nome dá o mesmo CPF, como uma
    pessoa de verdade), começando por 9 para não bater nos CPFs fixos dos testes — para os testes
    que mandam dependentes pela página sem se importar com o CPF (o site exige o CPF)."""
    resumo = hashlib.sha256(" ".join((nome or "").lower().split()).encode()).hexdigest()
    return cpf("9" + str(int(resumo, 16))[:8])


# ── cadastros ─────────────────────────────────────────────────────────────────────────────────
def convenio(env, nome="Convênio de teste", mensalidade=30.0, dependente=15.0, **extra):
    """O convênio (`res.partner` empresa, `is_convenio`) com mensalidade e valor do dependente."""
    return env["res.partner"].create(dict({
        "name": nome, "is_company": True, "is_convenio": True,
        "valor_mensalidade": mensalidade, "valor_dependente": dependente}, **extra))


def plano(env, convenio, nome="Plano de teste", **regras):
    """O plano comercial do convênio, vigente desde `VIGENCIA_PADRAO`; `regras`: os campos do
    `gz.clinica.plano.comercial` que o teste quer (trocas, quarentena, multa, prazos…)."""
    return env["gz.clinica.plano.comercial"].create(dict({
        "name": nome, "convenio_id": convenio.id, "vigencia_inicio": VIGENCIA_PADRAO}, **regras))


def pessoa(env, nome="Paciente de Teste", idade=IDADE_ADULTA, **extra):
    """O paciente (`res.partner`, `is_paciente`), ADULTO por padrão. `idade=None` ou
    `data_nascimento=False`: sem data de nascimento; `data_nascimento` manda sobre `idade`."""
    if "data_nascimento" not in extra:
        extra["data_nascimento"] = nascimento(idade) if idade is not None else False
    return env["res.partner"].create(dict({"name": nome, "is_paciente": True}, **extra))


# os nomes curtos são também os dos parâmetros (`titular(env, convenio, pessoa=...)`)
_nova_pessoa, _novo_convenio, _novo_plano = pessoa, convenio, plano


# ── vínculo: o ponto único ────────────────────────────────────────────────────────────────────
def vinculo(env, vals):
    """O ÚNICO `create` do vínculo (`gz.clinica.paciente.convenio`) da fábrica. O `env` leva o
    usuário e o contexto de quem grava (recepção, `sudo`, marca do servidor).

    Obra ARQ, F3 (E1): grava PELO MOTOR — `efetivar("carregar", …, Ator.sistema(env, "teste"))`,
    o `create` de sempre com as regras do modelo (o erro da regra sobe como antes: é o sistema) e
    o canal "teste" no histórico. Quem chama a fábrica não muda."""
    from odoo.addons.gz_clinica.models.familia_ator import Ator
    Vinculo = env["gz.clinica.paciente.convenio"]
    resultado = env["gz.clinica.familia"].efetivar(
        "carregar", Vinculo, Ator.sistema(env, "teste"), dados=dict(vals))
    if not resultado["ok"]:
        raise AssertionError("fábrica: o motor recusou a carga: %s" % (resultado["recusa"],))
    return Vinculo.browse(resultado["vinculo_ids"])


def uc_nova(prefixo="UC-F2"):
    """Um número de UC que nenhum outro teste da rodada usa."""
    return "%s-%05d" % (prefixo, next(_sequencia))


def titular(env, convenio, pessoa=None, uc=None, nome="Titular de Teste", idade=IDADE_ADULTA,
            **extra):
    """O vínculo do TITULAR no `convenio` (a pessoa nasce aqui se não vier: adulta). `uc`: o
    `numero_identificacao` (sem ele, um novo). `extra`: outros campos do vínculo (`data_adesao`,
    `uc_id`, `plano_id`…)."""
    if pessoa is None:
        pessoa = _nova_pessoa(env, nome, idade=idade)
    return vinculo(env, dict({
        "paciente_id": pessoa.id, "convenio_id": convenio.id,
        "numero_identificacao": uc or uc_nova()}, **extra))


def dependente(env, vinculo_titular, pessoa=None, nome="Dependente de Teste", idade=IDADE_ADULTA,
               **extra):
    """O vínculo de DEPENDENTE do titular de `vinculo_titular` (mesmo convênio, mesma UC). A pessoa
    nasce aqui se não vier — adulta por padrão, como a pessoa da suíte; `idade=8`: criança."""
    if pessoa is None:
        pessoa = _nova_pessoa(env, nome, idade=idade)
    return vinculo(env, dict({
        "paciente_id": pessoa.id, "convenio_id": vinculo_titular.convenio_id.id,
        "tipo_titularidade": "dependente", "titular_id": vinculo_titular.paciente_id.id,
        "numero_identificacao": vinculo_titular.numero_identificacao}, **extra))


def incluir(vinculo_titular, pessoas, ativo=True, origem="autoatendimento"):
    """Os dependentes `pessoas` (dicionários do formulário: nome, data_nascimento, sexo, cpf…)
    incluídos pela PRIMITIVA da inclusão (`_gz_incluir_dependentes`, o caminho do site e do
    balcão), como o servidor: `sudo` e a marca dele. `ativo=False`: aguardando aprovação."""
    from .comum import marca_do_servidor     # a comum importa a fábrica
    Vinculo = vinculo_titular.env["gz.clinica.paciente.convenio"].sudo().with_context(
        gz_termos_desligados=marca_do_servidor())
    return Vinculo._gz_incluir_dependentes(vinculo_titular, list(pessoas), origem=origem,
                                           ativo=ativo)


class Familia:
    """O que `familia()` devolve: `convenio`, `plano`, `vinculo` (do titular), `titular` (a
    pessoa), `vinculos_dependentes`, `dependentes` (as pessoas) e `vinculos` (todos)."""

    __slots__ = ("convenio", "plano", "vinculo", "vinculos_dependentes")

    def __init__(self, convenio, plano, vinculo, vinculos_dependentes):
        self.convenio = convenio
        self.plano = plano
        self.vinculo = vinculo
        self.vinculos_dependentes = vinculos_dependentes

    @property
    def titular(self):
        return self.vinculo.paciente_id

    @property
    def dependentes(self):
        return self.vinculos_dependentes.paciente_id

    @property
    def vinculos(self):
        return self.vinculo | self.vinculos_dependentes


def familia(env, n_dependentes=2, titular_idade=IDADE_ADULTA, dependente_idade=IDADE_ADULTA,
            convenio=None, plano=None, empresa=None, uc=None, nome="Família de Teste",
            data_adesao=None):
    """Uma família pronta: convênio (novo, se não vier), plano (dict = regras de um plano novo;
    um registro = usa esse; `False` = sem plano), titular e `n_dependentes` dependentes.

    `empresa`: a "Filial que atende" do convênio novo (`convenio_company_id`) — a data da regra
    (titular adulto) é a dela. `data_adesao`: a do titular e dos dependentes."""
    if convenio is None:
        extra = {"convenio_company_id": empresa.id} if empresa else {}
        convenio = _novo_convenio(env, "Convênio %s" % nome, **extra)
    if plano is None or isinstance(plano, dict):
        plano = _novo_plano(env, convenio, "Plano %s" % nome, **(plano or {}))
    adesao = {"data_adesao": data_adesao} if data_adesao else {}
    v_tit = titular(env, convenio, uc=uc, nome="Titular %s" % nome,
                    idade=titular_idade, **adesao)
    deps = env["gz.clinica.paciente.convenio"]
    for n in range(1, n_dependentes + 1):
        deps |= dependente(env, v_tit, nome="Dependente %d %s" % (n, nome),
                           idade=dependente_idade, **adesao)
    return Familia(convenio, plano or env["gz.clinica.plano.comercial"], v_tit, deps)

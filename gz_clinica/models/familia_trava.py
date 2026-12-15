# -*- coding: utf-8 -*-
"""Trava contra gravar a família por fora — FASE 1 (obra 0512, correção 2; Q63 do dono, D2/D3 da
obra ARQ, `obra_arq/05_desenho_motor.md` §4).

O que o dono decidiu para o pacote 0512a (Q63): "importação de família recusada e toda saída sem
marca do servidor registrada (log). A recusa total vem com o motor (F3)". Duas peças, e só elas:

* **Importação de família recusada (D3)** — `load` (a importação de planilha do Odoo e o `load` por
  RPC) recusa quando um dos campos importados é dado de família do vínculo (`CAMPOS_FAMILIA`) ou
  passa por uma lista de vínculos de outro modelo (a importação de Contatos com
  `convenio_ids/...`: o `load` do contato grava o vínculo por comandos, sem passar pelo `load`
  dele). Vale para qualquer modelo (a conferência é pelo caminho do campo, não pelo nome do
  modelo). A carga dos dados de um módulo (`-u`/`-i`) passa (`gz_na_carga_do_modulo`).
* **Saída de dependente sem marca do servidor registrada (D2, modo "registrar")** — o dependente
  ativo que passa a inativo numa gravação SEM nenhuma das marcas do servidor dos caminhos de saída
  (`MARCAS_SAIDA_DO_SERVIDOR`) fica registrado: log `warning` e uma linha em `ir.logging`
  (Configurações › Técnico › Registros, só o administrador), com o usuário, o canal provável e o
  trecho do código que gravou. A gravação passa (ainda não recusa: um caminho legítimo não mapeado
  travaria o balcão). A conferência fica no `write` da classe MAIS INTERNA do vínculo
  (`paciente_convenio.py`), que vê o `vals` final.

As marcas reconhecidas são as sentinelas (`gz_marcas.MARCA`) que só o servidor põe e que todo
caminho de saída de dependente de hoje já leva: o efeito do termo de exclusão do balcão e a saída
pelo próprio (`gz_termos_desligados`), Mudar de titular e a saída pelo próprio
(`gz_sem_troca`), a transferência de titularidade e o desfazer (`gz_transferencia`) e o cancelamento
do contrato, cuja cascata leva os dependentes (`gz_cancelamento_registrado`). A cascata herda o
contexto da gravação do titular: o titular desligado por fora deixa os dependentes registrados.
"""
import logging
import traceback

from odoo import _, api, models
from odoo.http import request
from odoo.orm.models import fix_import_export_id_paths

from .gz_marcas import gz_marca, gz_na_carga_do_modulo

_logger = logging.getLogger(__name__)

#: o modelo do vínculo (a família)
MODELO_VINCULO = "gz.clinica.paciente.convenio"

#: a chave da trava por família (`pg_advisory_xact_lock(TRAVA_FAMILIA, titular)`) — a inclusão, o
#: "Desfazer saída", o cancelamento, a cascata (ODO-4) e o motor (D1). Morava em
#: `vinculo_contrato.py` (o nome continua importável de lá).
TRAVA_FAMILIA = 73011
#: D1: quanto se espera pela família ocupada antes de desistir ("família ocupada, tente de novo") —
#: a troca de UC (`aditivo._gz_travar_linhas`) e o motor (`_motor_travar`). Morava em `aditivo.py`.
ESPERA_TRAVA_FAMILIA = "5s"

#: Os campos do vínculo que SÃO a família (quem, de quem, ativo, aguardando, datas do contrato,
#: plano, UC). Uma lista só: a importação recusa quando um deles é importado. Conferidos no código
#: (o teste `test_campos_familia_existem` reprova um nome que não seja campo do vínculo).
CAMPOS_FAMILIA = (
    "paciente_id", "convenio_id", "tipo_titularidade", "titular_id", "ativo",
    "aguardando_aprovacao", "data_adesao", "data_inicio_contrato", "plano_id", "gz_prazo_desde",
    "gz_titular_unico_legado", "gz_cancelamento_cascata", "uc_id", "numero_identificacao",
    "gz_permanencia_desde",
)

#: As marcas do servidor dos caminhos de saída de dependente (ver o docstring do módulo).
MARCAS_SAIDA_DO_SERVIDOR = ("gz_termos_desligados", "gz_sem_troca", "gz_transferencia",
                            "gz_cancelamento_registrado")

#: o nome da linha no `ir.logging` (o filtro do administrador)
NOME_REGISTRO = "gz_clinica.familia.gravacao_fora"

TEXTO_IMPORTACAO_PROIBIDA = (
    "Dados de família (titular, dependente, ativo, convênio, plano, UC) não se importam por "
    "planilha. Use os botões da família: Incluir dependente, Tirar do contrato (com o termo), "
    "Mudar de titular, Cancelar contrato — na ficha ou na Gestão de Contratos. "
    "Coluna recusada: %s.")


def caminho_de_familia(env, modelo, campos):
    """O primeiro caminho de `campos` (os nomes da importação, `a/b/.id`) que grava dado de
    família, ou "". Grava família: um campo de `CAMPOS_FAMILIA` no vínculo, ou qualquer coluna
    que entre no vínculo por uma lista (`One2many`) de outro modelo — os comandos da lista mudam a
    pessoa e a família do vínculo. Python puro sobre `env[modelo]._fields`."""
    for nome in campos or ():
        if not isinstance(nome, str):
            continue
        atual = modelo
        for parte in fix_import_export_id_paths(nome):
            if parte in ("", "id", ".id"):
                break
            campo = env[atual]._fields.get(parte)
            if atual == MODELO_VINCULO and parte in CAMPOS_FAMILIA:
                return nome
            if campo is None or not campo.relational:
                break
            if campo.comodel_name == MODELO_VINCULO and campo.type == "one2many":
                return nome
            atual = campo.comodel_name
    return ""


def saida_marcada(env):
    """A gravação leva a marca do servidor de um caminho de saída (`MARCAS_SAIDA_DO_SERVIDOR`)?
    Só a sentinela vale (`gz_marca`): `True`/"1" vindos do cliente não contam."""
    return any(gz_marca(env, chave) for chave in MARCAS_SAIDA_DO_SERVIDOR)


def _canal_provavel(env):
    """De onde veio a gravação, pelo que o servidor sabe: a importação, a rota da requisição (o
    RPC do navegador, a API, o MCP) ou o código sem requisição (rotina, script)."""
    if env.context.get("import_file"):
        return "importação"
    try:
        rota = request.httprequest.path if request else ""
    except RuntimeError:
        rota = ""
    return ("requisição %s" % rota) if rota else "código sem requisição (rotina/script)"


def _trecho_do_codigo():
    """As últimas chamadas dos módulos da casa (`gz_*`) até a gravação — onde mapear o caminho."""
    quadros = [q for q in traceback.extract_stack()
               if "/gz_" in q.filename and "familia_trava" not in q.filename]
    return " <- ".join("%s:%s %s" % (q.filename[q.filename.find("/gz_") + 1:], q.lineno, q.name)
                       for q in reversed(quadros[-6:]))


def registrar_saida_por_fora(env, saindo):
    """D2, modo "registrar": a saída dos dependentes `saindo` (vínculos ativos que passam a
    inativos) sem marca do servidor fica registrada — log `warning` e `ir.logging`. Não levanta e
    não recusa (Q63). Devolve o texto registrado ("" quando nada)."""
    if not saindo or saida_marcada(env) or gz_na_carga_do_modulo(env):
        return ""
    usuario = env.user
    texto = ("Saída de dependente gravada por fora dos botões da família (sem termo): vínculos "
             "%(v)s; usuário %(u)s (id %(uid)s); canal: %(c)s; código: %(t)s") % {
        "v": ", ".join(str(i) for i in saindo.ids), "u": usuario.login or "", "uid": usuario.id,
        "c": _canal_provavel(env), "t": _trecho_do_codigo() or "-"}
    _logger.warning("GZ família (D2, registrar): %s", texto)
    try:
        with env.cr.savepoint():
            env["ir.logging"].sudo().create({
                "name": NOME_REGISTRO, "type": "server", "dbname": env.cr.dbname,
                "level": "WARNING", "message": texto, "path": MODELO_VINCULO, "func": "write",
                "line": "0"})
    except Exception:  # noqa: BLE001 — o registro nunca derruba a gravação (modo registrar)
        _logger.exception("GZ família (D2): falha ao gravar o registro da saída por fora.")
    return texto


class GzFamiliaImportacao(models.AbstractModel):
    """D3: a importação (`load`) de dado de família é recusada em qualquer modelo."""
    _inherit = "base"

    @api.model
    def load(self, fields, data):
        if not gz_na_carga_do_modulo(self.env):
            coluna = caminho_de_familia(self.env, self._name, fields)
            if coluna:
                _logger.warning("GZ família (D3): importação recusada em %s (coluna %s, usuário "
                                "%s).", self._name, coluna, self.env.user.login)
                # o formato do `load` do Odoo (`ids`, `messages`, `nextrow`): a tela de importação
                # (`base_import.execute_import`) lê o `nextrow`
                return {"ids": False, "nextrow": 0, "messages": [{
                    "type": "error", "message": _(TEXTO_IMPORTACAO_PROIBIDA) % coluna}]}
        return super().load(fields, data)

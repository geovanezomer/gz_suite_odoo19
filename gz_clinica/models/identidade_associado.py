# -*- coding: utf-8 -*-
"""**Trava de identidade do associado (C10)** — obra 2011, onda 3, Tempo 3, 3b e 3c (25/11/2026;
PLANO_O3 §2 "Trava de identidade" e §3 "3b"/"3c"; SEG-7, BUG-07, ENG-3 dos pareceres).

O problema: a regra "dois documentos de identidade mudando juntos = OUTRA pessoa" (FR15) valia só
no balcão e só dentro de UM pedido. Três aditivos seguidos (o nome; depois o nascimento; depois o
CPF) trocavam o dependente sem troca, sem quarentena e sem prazo de uso — e a ficha do parceiro, no
backend, mudava o nome e o CPF livre, sem registro nenhum.

Agora a regra é CUMULATIVA e mora no modelo:

* **o histórico** (`_gz_identidade_historico`): os campos de identidade (nome, nascimento, CPF)
  que mudaram nos últimos 12 meses, lidos dos eventos `aditivo` e `correcao` do contrato
  (`gz_mudancas`, O3B), por PESSOA. Não conta: a GRAFIA do nome (decisão (b) do coordenador:
  acentos, maiúsculas/minúsculas e espaços), o CPF que antes estava incompleto (a criança que
  ganha o CPF, como a FR15 sempre fez) e o campo que estava vazio (completar não é trocar);
* **a regra**: na união "histórico + agora", dois ou mais campos de identidade do DEPENDENTE = outra
  pessoa → recusa com a porta "Trocar por outra pessoa". Vale na prévia do núcleo
  (`_gz_conferir_correcao_dependente`, que lê o histórico quando quem chama não o passa), no
  aditivo assinado (`gz_aplicar_aditivo`, antes do `write`) e na ficha (este `write`). O titular
  não tem "Trocar por outra pessoa" (a porta dele é "Mudar de titular"): na ficha, a mudança dele é
  registrada;
* **a ficha registra** (3b, ligado): quem tem vínculo ATIVO com histórico (`evento_ids`, o critério
  da onda 1) e muda o nome, o CPF ou o nascimento — ou o endereço, se é titular (o endereço do
  titular está no termo) — pela ficha, pela lista, pela importação ou pela RPC ganha um evento
  `correcao` com o antes e o depois, em cada vínculo ativo dele. Fora: os caminhos de sistema
  (marcas do servidor `gz_aditivo`, `gz_dado_livre`, `gz_transferencia` — o próprio aditivo, o dado
  livre do 3a e a troca de titular/UC, que já registram o deles) e a carga do módulo;
* **a ficha exige o termo** (3c, DESLIGADO por padrão — decisão (c) do coordenador, ligar depois
  de uma semana de medição): com o parâmetro global `gz_clinica.identidade_exige_termo`, o nome, o
  CPF e o nascimento JÁ preenchidos não mudam pela ficha — a recusa aponta "Editar contrato". O
  endereço continua livre (com registro), a grafia também, e completar o que estava vazio também (a
  aprovação de um pedido só preenche o que falta: `gz_clinica_adesao`, `_gz_ativar_titular`);
* o gestor da clínica e o administrador passam pelas duas recusas da ficha (são a porta do "fale
  com o gestor" das frases e do CPF do titular), sempre com o registro;
* a recepção é avisada ANTES de salvar: `@api.onchange` no formulário do parceiro.

O `write` é caminho quente: nada é buscado se `vals` não traz um dos campos, e uma busca só (os
vínculos ativos com histórico) quando algum deles muda de fato.

**Limite conhecido**: o aditivo assinado antes do O3B não tem `gz_mudancas` e não conta — a janela
de 12 meses começa no deploy.
"""
from dateutil.relativedelta import relativedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from . import alteracao_regra
from .aditivo import _valor_json
from .alteracao_contrato import ROTULOS_IDENTIDADE, TEXTO_OUTRA_PESSOA
from .alteracao_regra import CAMPOS_IDENTIDADE, normal
from .gz_marcas import gz_marca, gz_na_carga_do_modulo

#: 3c (desligado por padrão): a ficha recusa identidade já preenchida fora do aditivo.
#: Obra 2811 (F4.3, ENG-8): chave dormente — decidir até 28/12/2026, ligar ou remover o ramo
#: (`chaves_dormentes.CHAVES_DORMENTES`; o teste de guarda falha depois da data).
PARAM_EXIGE_TERMO = "gz_clinica.identidade_exige_termo"
#: o endereço do titular (está no termo): registrado, nunca recusado
CAMPOS_ENDERECO = ("zip", "street", "street2", "city", "state_id")
CAMPOS_FICHA = CAMPOS_IDENTIDADE + CAMPOS_ENDERECO
#: os caminhos de gravação de sistema que já registram o que mudam (marcas do servidor)
MARCAS_SISTEMA = ("gz_aditivo", "gz_dado_livre", "gz_transferencia")
#: a janela do histórico de identidade
JANELA_MESES = 12
#: os rótulos da frase "Mudou o nome e nascimento de …" (os do FR15, `alteracao_contrato`)
ROTULOS = {"vat": "CPF", "name": "nome", "data_nascimento": "nascimento", "zip": "CEP",
           "street": "endereço", "street2": "complemento e bairro", "city": "cidade",
           "state_id": "UF"}
TEXTO_EXIGE_TERMO = ("O %(c)s de %(n)s está no termo assinado do contrato: use \"Editar contrato\" "
                     "(o titular assina o aditivo). Se é a mesma pessoa com o cadastro errado, fale "
                     "com o gestor.")
TEXTO_AVISO_FICHA = ("Este dado está no termo assinado: use \"Editar contrato\". A mudança feita "
                     "aqui fica registrada no histórico do contrato.")


def _verdadeiro(valor):
    return str(valor or "").strip().lower() in ("1", "true", "yes", "sim", "on")


def _primeiro(nome):
    partes = (nome or "").split()
    return partes[0].capitalize() if partes else ""


def conta_como_identidade(campo, antes, depois):
    """A mudança de `campo` conta para "outra pessoa"? Nome que não é só grafia (decisão (b)),
    nascimento que já existia, CPF que já estava completo (FR15). Python puro."""
    if campo not in CAMPOS_IDENTIDADE or not alteracao_regra.mudou(campo, antes, depois):
        return False
    if campo == "vat":
        return alteracao_regra.cpf_completo(antes if isinstance(antes, str) else "")
    if campo == "name":
        return bool(normal("name", antes)) and not alteracao_regra.e_grafia(antes, depois)
    return bool(normal(campo, antes))


def muda_o_termo(campo, antes, depois):
    """3c: a mudança troca um dado de identidade que JÁ estava no termo (não vazio) — e não é só a
    grafia do nome?"""
    if campo not in CAMPOS_IDENTIDADE or not normal(campo, antes) \
            or not alteracao_regra.mudou(campo, antes, depois):
        return False
    return not (campo == "name" and alteracao_regra.e_grafia(antes, depois))


class VinculoIdentidade(models.Model):
    _inherit = "gz.clinica.paciente.convenio"

    @api.private
    def _gz_identidade_historico(self, pacientes):
        """{paciente_id: set(campos de identidade)} mudados nos últimos `JANELA_MESES` meses, pelos
        eventos `aditivo` e `correcao` (`gz_mudancas`) de QUALQUER contrato da pessoa. Só o que
        `conta_como_identidade` (grafia, CPF antes incompleto e campo antes vazio ficam fora). Uma
        consulta só."""
        if isinstance(pacientes, models.BaseModel):
            ids = pacientes.ids
        else:
            ids = [p for p in (pacientes or ()) if isinstance(p, int)]
        if not ids:
            return {}
        self.env["gz.clinica.vinculo.evento"].flush_model(["tipo", "data", "gz_mudancas"])
        desde = fields.Datetime.now() - relativedelta(months=JANELA_MESES)
        self.env.cr.execute("""
            SELECT m->>'paciente_id', m->>'campo', m->>'antes', m->>'depois'
              FROM gz_clinica_vinculo_evento e,
                   jsonb_array_elements(CASE WHEN jsonb_typeof(e.gz_mudancas) = 'array'
                                             THEN e.gz_mudancas ELSE '[]'::jsonb END) m
             WHERE e.tipo IN ('aditivo', 'correcao') AND e.data >= %s
               AND m->>'campo' IN %s AND m->>'paciente_id' IN %s""",
                            (desde, tuple(CAMPOS_IDENTIDADE), tuple(str(i) for i in ids)))
        historico = {}
        for paciente, campo, antes, depois in self.env.cr.fetchall():
            if conta_como_identidade(campo, antes, depois):
                historico.setdefault(int(paciente), set()).add(campo)
        return historico


class ResPartnerIdentidade(models.Model):
    _inherit = "res.partner"

    # ── a ficha registra (3b) e, com o parâmetro, exige o termo (3c) ─────────────────────────
    def write(self, vals):
        campos = [campo for campo in CAMPOS_FICHA if campo in vals]
        if not campos or not self.ids or self._gz_identidade_por_sistema():
            return super().write(vals)
        registrar = self._gz_identidade_conferir(vals, campos)
        resultado = super().write(vals)
        if registrar:
            self._gz_identidade_registrar(registrar)
        return resultado

    def _gz_identidade_por_sistema(self):
        """A gravação é de um caminho de sistema que já registra o que muda (marca do SERVIDOR —
        a do cliente não vale) ou a carga do módulo?"""
        return gz_na_carga_do_modulo(self.env) or any(
            gz_marca(self.env, marca) for marca in MARCAS_SISTEMA)

    def _gz_identidade_vinculos(self):
        """Os vínculos ATIVOS com histórico destes parceiros (uma busca)."""
        return self.env["gz.clinica.paciente.convenio"].sudo().search([
            ("paciente_id", "in", self.ids), ("ativo", "=", True), ("evento_ids", "!=", False)])

    def _gz_identidade_conferir(self, vals, campos):
        """Antes de gravar: o que muda DE FATO (sem busca nenhuma); se algo muda, os vínculos ativos
        com histórico (uma busca), as recusas (3c e a cumulativa) e o antes de cada campo.
        Devolve [(vínculos, pessoa, {campo: antes})] para registrar depois do `write`."""
        mudam = {}
        for pessoa in self.sudo():
            lista = [c for c in campos if normal(c, pessoa[c]) != normal(c, vals[c])]
            if lista:
                mudam[pessoa] = lista
        if not mudam:
            return []
        vinculos = self.browse([p.id for p in mudam])._gz_identidade_vinculos()
        if not vinculos:
            return []
        privilegiado = self.env.user.has_group("gz_clinica.group_gestor") \
            or self.env.user.has_group("base.group_system")
        exige = not privilegiado and _verdadeiro(
            self.env["ir.config_parameter"].sudo().get_param(PARAM_EXIGE_TERMO))
        historicos = None
        registrar = []
        for pessoa, lista in mudam.items():
            dele = vinculos.filtered(lambda v, p=pessoa: v.paciente_id == p)
            if not dele:
                continue
            titular = any(v.tipo_titularidade == "titular" for v in dele)
            dependente = any(v.tipo_titularidade == "dependente" for v in dele)
            lista = [c for c in lista if c in CAMPOS_IDENTIDADE or titular]
            if not lista:
                continue
            nome = _primeiro(pessoa.name) or _("o associado")
            if exige:
                termo = [c for c in lista if muda_o_termo(c, pessoa[c], vals[c])]
                if termo:
                    raise UserError(TEXTO_EXIGE_TERMO % {
                        "c": " e ".join(ROTULOS[c] for c in termo), "n": nome})
            if dependente and not privilegiado:
                agora = {c for c in lista if conta_como_identidade(c, pessoa[c], vals[c])}
                if agora:
                    if historicos is None:
                        historicos = self.env["gz.clinica.paciente.convenio"] \
                            ._gz_identidade_historico([p.id for p in mudam])
                    somados = agora | historicos.get(pessoa.id, set())
                    if len(somados) >= 2:
                        raise UserError(TEXTO_OUTRA_PESSOA % {
                            "n": nome, "c": " e ".join(
                                rotulo for campo, rotulo in ROTULOS_IDENTIDADE
                                if campo in somados)})
            registrar.append((dele, pessoa, {c: _valor_json(pessoa, c) for c in lista}))
        return registrar

    def _gz_identidade_registrar(self, registrar):
        """Depois de gravar: o evento `correcao` (antes → depois) em cada vínculo ativo da pessoa."""
        for vinculos, pessoa, antes in registrar:
            pessoa = pessoa.sudo()
            mudancas = [{"paciente_id": pessoa.id, "campo": campo, "antes": valor,
                         "depois": _valor_json(pessoa, campo)}
                        for campo, valor in antes.items()]
            mudancas = [m for m in mudancas if m["antes"] != m["depois"]]
            if not mudancas:
                continue
            motivo = _("Corrigido pela ficha do cadastro (sem termo): %s.") % ", ".join(
                ROTULOS[m["campo"]] for m in mudancas)
            for vinculo in vinculos:
                vinculo._gz_evento("correcao", motivo=motivo, extra={"gz_mudancas": mudancas})

    # ── o aviso, antes de salvar ─────────────────────────────────────────────────────────────
    @api.onchange("name", "vat", "data_nascimento")
    def _onchange_gz_identidade_no_termo(self):
        """Avisa na ficha que nome, CPF e nascimento de quem tem contrato estão no termo assinado."""
        origem = self._origin
        if not origem.id:
            return None
        if all(normal(c, self[c]) == normal(c, origem[c]) for c in CAMPOS_IDENTIDADE):
            return None
        if not origem._gz_identidade_vinculos():
            return None
        return {"warning": {"title": _("Dado do termo assinado"), "message": TEXTO_AVISO_FICHA}}


class ResConfigSettingsIdentidade(models.TransientModel):
    _inherit = "res.config.settings"

    gz_identidade_exige_termo = fields.Boolean(
        string="A ficha exige o termo para nome, CPF e nascimento",
        config_parameter=PARAM_EXIGE_TERMO,
        help="Vale para as cinco unidades. Desligado (padrão): a ficha do associado com contrato "
             "muda nome, CPF e nascimento, e cada mudança fica registrada no histórico do "
             "contrato. Ligado: esses dados, já preenchidos, só mudam pelo \"Editar contrato\" "
             "(termo aditivo assinado); o endereço continua livre, com registro. O gestor e o "
             "administrador continuam podendo corrigir pela ficha.")

# -*- coding: utf-8 -*-
"""Painel de filtros nos contatos — a lateral que separa quem é quem.

**A ideia veio do `muk_contacts`**, mas o recurso é NATIVO do Odoo:
`<searchpanel>` na search view. O MUK só o configura para empresa, país
e etiquetas.

Aqui os filtros são os que a clínica usa:

- **Convênio** — a que programa o paciente pertence
- **Cidade** — onde ele mora
- **Categoria** — paciente, comissionado, funcionário, convênio

---

**Por que `gz_papel_ids` e não um filtro por Boolean.**

O `searchpanel` do Odoo aceita `Many2one`, `Many2many` e `Selection` —
não Boolean. E os marcadores existentes são todos booleanos
(`is_paciente`, `is_convenio`), espalhados por modelos diferentes:
`is_profissional_saude` vive em `hr.employee`, e "comissionado" — representante" é
`gz_agente_repasse_id` no módulo de comissão.

Um campo derivado resolve os três de uma vez, e é armazenado porque o
painel precisa agrupar — compute não armazenado não agrupa.

**`Many2many`, não `Selection`.** Um contato tem vários papéis ao mesmo
tempo: o funcionário que se consulta na clínica é paciente também. A
primeira versão usava cascata e o classificava só como funcionário —
ele sumia do filtro "Pacientes", que é o mais usado.

Cascata força escolha onde não há escolha a fazer.
"""
import logging
import re
import unicodedata

from odoo import api, fields, models

_logger = logging.getLogger(__name__)

def chave_do_nome(nome):
    """O nome sem acento, em maiúscula, com espaço único.

    Usado para casar cidade escrita de jeitos diferentes — "Içara",
    "IÇARA" e "Icara" viram a mesma chave.

    **Devolve texto, não conjunto.** A versão anterior devolvia
    `frozenset`, o que permitia comparar em Python mas não em domínio
    de busca — e por isso o `gz_localizar` varria a tabela inteira.
    """
    texto = unicodedata.normalize("NFKD", (nome or "").upper())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    return " ".join(t for t in re.split(r"[^A-Z0-9]+", texto) if t)



class ResPartner(models.Model):
    _inherit = "res.partner"

    #: Os papéis do contato na clínica — **Many2many, não Selection**.
    #:
    #: **Trocado em 30/08/2026, e o erro era conceitual.** A primeira
    #: versão era `Selection` com cascata: convênio, depois
    #: funcionário, depois comissionado, depois paciente.
    #:
    #: Um contato tem VÁRIOS papéis ao mesmo tempo. O caso que revelou
    #: isso: um paciente que também é funcionário da clínica. A cascata
    #: o classificava como funcionário, e ele sumia do filtro
    #: "Pacientes" — que é o filtro mais usado.
    #:
    #: Cascata força escolha onde não há escolha a fazer. Many2many
    #: guarda os dois, e o painel mostra o contato em ambos.
    gz_papel_ids = fields.Many2many(
        "gz.clinica.papel", string="Papéis",
        compute="_compute_gz_papeis", store=True,
        help="O que este contato é na clínica. Pode ser mais de uma "
             "coisa — o funcionário que se consulta aqui é paciente "
             "também.")

    #: **`agent` não entra no `@api.depends`** — `commission_oca` não é
    #: dependência declarada, e `depends` com campo de módulo não
    #: instalado ABORTA a instalação.
    #:
    #: **Por isso o `write` abaixo existe.** Sem ele, marcar
    #: "Comissionado" não dispara recompute nenhum, o `gz_papel_ids`
    #: fica vazio, e o filtro volta sem resultado — foi o que aconteceu
    #: com a Maria Silva em 30/08/2026.
    #:
    #: A ponte no `gz_clinica_comissao` cobria só o `write`, e não o
    #: `create`: contato criado JÁ marcado como agente nascia sem
    #: papel.
    @api.depends("is_paciente", "employee_ids",
                 "employee_ids.contract_type_id", "supplier_rank")
    def _compute_gz_papeis(self):
        Papel = self.env["gz.clinica.papel"]
        tem_agente = "agent" in self._fields
        # Uma busca para todos, não uma por papel dentro do laço.
        papeis = {p.codigo: p.id for p in Papel.sudo().search([])}
        for rec in self:
            ids = []
            if rec.is_paciente and papeis.get("paciente"):
                ids.append(papeis["paciente"])
            # `sudo()` pelo mesmo motivo do `_compute_gz_contrato`:
            # `employee_ids` é campo de RH e o compute roda no ambiente
            # de quem grava o contato — que aqui é a recepção.
            emp = rec.sudo().employee_ids[:1]
            if emp:
                # PJ pelo tipo de contrato ("PJ", "Pessoa Jurídica");
                # qualquer outro vínculo de colaborador é CLT.
                tipo = (emp.contract_type_id.name or "").upper()
                palavras = set(re.split(r"[^A-Z0-9]+", tipo))
                codigo = "pj" if ("PJ" in palavras or "PESSOA JUR" in tipo) \
                    else "clt"
                if papeis.get(codigo):
                    ids.append(papeis[codigo])
            if rec.supplier_rank > 0 and papeis.get("fornecedor"):
                ids.append(papeis["fornecedor"])
            if tem_agente and rec.agent and papeis.get("comissionado"):
                ids.append(papeis["comissionado"])
            rec.gz_papel_ids = [(6, 0, ids)]



    @api.model_create_multi
    def create(self, vals_list):
        """Recomputa os papéis quando o contato nasce marcado.

        `agent` não está no `depends`, então criar um contato já com
        "Comissionado" ligado não dispararia o compute. O papel ficaria
        vazio e o filtro voltaria sem resultado.
        """
        registros = super().create(vals_list)
        if "agent" in self._fields and any(
                v.get("agent") for v in vals_list):
            registros.sudo()._compute_gz_papeis()
        return registros

    def write(self, vals):
        """Idem, ao marcar depois."""
        resultado = super().write(vals)
        if "agent" in vals and "agent" in self._fields:
            self.sudo()._compute_gz_papeis()
        return resultado

    #: O tipo de contrato do funcionário, para o filtro RAIS.
    #:
    #: **`contract_type_id` direto, não um Selection próprio.** A lista
    #: já existe no Odoo (`hr.contract.type`) com CLT, PJ, Permanente,
    #: Temporário, Provisório, Periódico, Integral e Meio-período — e
    #: a clínica pode acrescentar.
    #:
    #: Um `Selection` com "PJ" e "CLT" cobriria dois e esconderia os
    #: outros seis; e cada tipo novo exigiria desenvolvedor.
    #:
    #: O `gz_addons` já deriva `gz_vinculo` (clt/pj/outro) do mesmo
    #: campo, para regra fiscal. Aqui o filtro é o tipo cru, porque a
    #: pergunta é "quantos PJ?" e não "quantos não-CLT?".
    gz_contrato_id = fields.Many2one(
        "hr.contract.type", string="Tipo de contrato",
        compute="_compute_gz_contrato", store=True, index=True,
        help="Do funcionário vinculado a este contato. Vazio para quem "
             "não é funcionário.")

    @api.depends("employee_ids", "employee_ids.contract_type_id")
    def _compute_gz_contrato(self):
        for rec in self:
            # O primeiro funcionário: um contato pode ter mais de um
            # registro de funcionário (histórico), e o corrente é o que
            # interessa ao filtro.
            # **`sudo()` com recordset JÁ delimitado.**
            # `employee_ids` e `contract_type_id` são de RH. Sem isto,
            # a recepcionista que edita o contato de um COLEGA —
            # contato que tem funcionário vinculado — levava
            # AccessError no meio do `create`/`write`, porque o compute
            # roda no ambiente de quem grava.
            #
            # O que sai daqui é o id do tipo de contrato, e o campo
            # está restrito a `hr.group_hr_user` na view: ninguém
            # de fora do RH vê o valor.
            emp = rec.sudo().employee_ids[:1]
            rec.gz_contrato_id = (
                emp.contract_type_id.id if emp else False)

    #: A cidade, como RELAÇÃO — `city` é `Char` e o `searchpanel` não
    #: agrupa por texto.
    #:
    #: Preenchido ao gravar, a partir do próprio `city`. O usuário
    #: continua digitando no campo nativo; este é derivado.
    gz_cidade_id = fields.Many2one(
        "gz.clinica.cidade", string="Cidade (filtro)",
        compute="_compute_gz_cidade", store=True, index=True,
        help="Derivado do campo Cidade. Existe para o painel lateral, "
             "que não agrupa por texto livre.")

    @api.depends("city", "state_id")
    def _compute_gz_cidade(self):
        """Uma busca para todas as cidades distintas do lote.

        Importar mil contatos chamava `gz_localizar` mil vezes; agora
        são tantas buscas quantas cidades DIFERENTES houver — cinco, na
        prática.
        """
        Cidade = self.env["gz.clinica.cidade"].sudo()
        chaves = {
            chave_do_nome(rec.city): rec.city
            for rec in self if rec.city
        }
        por_chave = {}
        if chaves:
            for cidade in Cidade.search([("chave", "in", list(chaves))]):
                por_chave[cidade.chave] = cidade

        for rec in self:
            if not rec.city:
                rec.gz_cidade_id = False
                continue
            chave = chave_do_nome(rec.city)
            cidade = por_chave.get(chave)
            if not cidade:
                # Cria só o que faltou, e guarda para os próximos do
                # mesmo lote — dez contatos da mesma cidade nova
                # criariam dez registros sem isto.
                cidade = Cidade.gz_localizar(rec.city, rec.state_id)
                por_chave[chave] = cidade
            elif rec.state_id and not cidade.state_id:
                cidade.state_id = rec.state_id.id
            rec.gz_cidade_id = cidade

    #: O convênio para o painel lateral.
    #:
    #: `convenio_ids` é `One2many` de vínculos, e o `searchpanel` não
    #: agrupa por One2many. Este espelha o convênio do vínculo ATIVO —
    #: que é o que a pergunta "quantos associados da Cermoful?" quer
    #: saber.
    #:
    #: Armazenado e indexado: o painel filtra a lista inteira de
    #: contatos, e sem índice a consulta varre a tabela a cada clique.
    #:
    #: `domain` restringe a seleção. O `searchpanel` o ignora — lá o
    #: domain tem que estar na view —, mas ele vale para o campo em
    #: formulário e para quem escrever domínio contra ele.
    gz_convenio_id = fields.Many2one(
        "res.partner", string="Convênio",
        compute="_compute_gz_convenio", store=True, index=True,
        domain="[('is_convenio', '=', True)]",
        help="O convênio do vínculo ativo. Vazio para quem não é "
             "associado.")

    @api.depends("convenio_ids", "convenio_ids.ativo",
                 "convenio_ids.convenio_id")
    def _compute_gz_convenio(self):
        """O convênio do vínculo ATIVO.

        Vínculo inativo não conta: o filtro responde "quem é associado
        hoje", e incluir quem saiu daria contagem errada na negociação
        com a cooperativa.
        """
        for rec in self:
            ativo = rec.convenio_ids.filtered("ativo")[:1]
            rec.gz_convenio_id = ativo.convenio_id if ativo else False


class GzClinicaCidade(models.Model):
    """Cidade dos contatos, para o painel de filtros.

    **Existe porque `city` é `Char` e o `searchpanel` não aceita
    Char.** Ele agrupa por relação ou seleção; texto livre não tem como
    virar lista lateral.

    A alternativa seria `state_id`, que é `Many2one` nativo — foi o que
    usei na primeira versão, e não serve: a clínica atende cinco
    cidades do sul de Santa Catarina, e "Santa Catarina (BR)" como
    único filtro não separa nada.

    **Não é cadastro para alguém manter.** As cidades nascem dos
    próprios contatos, ao gravar. Uma tabela de municípios do IBGE
    seria mais correta em teoria e pior na prática: sete mil registros
    para filtrar por cinco.
    """

    _name = "gz.clinica.cidade"
    _description = "Cidade (filtro de contatos)"
    _order = "name"

    name = fields.Char(string="Cidade", required=True, index=True, help="Nome da cidade. Grafias diferentes ('Içara', 'ICARA') são unificadas.")
    #: O nome sem acento e em maiúscula, para casar sem varrer a
    #: tabela.
    #:
    #: **Achado da auditoria de 30/08/2026:** `gz_localizar` fazia
    #: `search([])` e normalizava o nome de CADA cidade, a cada
    #: chamada. E o compute o chamava por contato — com 500 contatos e
    #: 20 cidades, eram 10.000 normalizações por gravação em massa.
    #:
    #: Armazenado e indexado, o casamento vira uma busca por igualdade.
    chave = fields.Char(
        string="Chave", compute="_compute_chave", store=True, index=True,
        help="Nome normalizado. Uso interno — é por ele que 'Içara', "
             "'IÇARA' e 'Icara' viram um registro só.")
    state_id = fields.Many2one("res.country.state", string="Estado", help="Estado da cidade.")

    @api.depends("name")
    def _compute_chave(self):
        for rec in self:
            rec.chave = chave_do_nome(rec.name)
    partner_count = fields.Integer(
        string="Contatos", compute="_compute_partner_count", help="Contatos nesta cidade.")

    #: **Unicidade pelo NOME, sem o estado.**
    #:
    #: `unique(name, state_id)` permitia "Içara/SC" e "Içara/vazio"
    #: como registros distintos — e foi assim que o painel mostrou
    #: "ICARA" duas vezes.
    #:
    #: A clínica atende cinco cidades de um estado só. Municípios
    #: homônimos em estados diferentes existem, e tratá-los aqui
    #: criaria o problema real para evitar um hipotético.
    _cidade_unica = models.Constraint(
        "unique(name)",
        "Esta cidade já está cadastrada.")

    def _compute_partner_count(self):
        dados = self.env["res.partner"]._read_group(
            [("gz_cidade_id", "in", self.ids)],
            groupby=["gz_cidade_id"], aggregates=["__count"])
        mapa = {c.id: n for c, n in dados}
        for rec in self:
            rec.partner_count = mapa.get(rec.id, 0)

    @api.private
    @api.model
    def gz_localizar(self, nome, estado=None):
        """Acha ou cria a cidade, casando sem acento e sem caixa.

        "Içara", "IÇARA" e "Icara" são a mesma cidade — quem digita o
        endereço não padroniza, e três registros para o mesmo lugar
        quebrariam o filtro em vez de ajudar.
        """
        nome = (nome or "").strip()
        if not nome:
            return self.browse()
        # **Busca em TODAS as cidades, não só as do mesmo estado.**
        #
        # A versão anterior filtrava por `state_id`, e contato com
        # estado preenchido gerava registro separado do contato sem
        # estado — foi assim que "ICARA" e "Icara" apareceram como duas
        # cidades no painel.
        #
        # Municípios homônimos em estados diferentes existem, mas a
        # clínica atende cinco cidades de um estado só. Tratar o caso
        # nacional aqui criaria o problema real (duplicata) para evitar
        # um hipotético.
        achada = self.sudo().search(
            [("chave", "=", chave_do_nome(nome))], limit=1)
        if achada:
            # Preenche o estado se ele chegou agora e faltava.
            if estado and not achada.state_id:
                achada.state_id = estado.id
            return achada
        # **Grava com a primeira letra maiúscula.** "ICARA", "Içara" e
        # "icara" chegavam como três nomes e o `gz_localizar` os casava
        # — mas o primeiro a chegar definia a grafia gravada.
        #
        # A duplicação vista em 30/08 ("ICARA" e "Icara", "MORRO DA
        # FUMACA" e "MORRO DA FUMAÇA") veio de outra coisa: o
        # `state_id` diferente. Cidade com estado preenchido e cidade
        # sem estado eram registros distintos pela constraint.
        return self.sudo().create({
            "name": nome.strip().title(),
            "state_id": estado.id if estado else False,
        })


class GzClinicaPapel(models.Model):
    """Papel do contato na clínica — paciente, funcionário, comissionado.

    **Modelo e não `Selection`** porque o `searchpanel` precisa de uma
    relação para permitir que um contato apareça em mais de um filtro.
    `Selection` guarda um valor só.

    Três registros de fábrica. Não é cadastro para alguém manter — mas
    é editável, porque o nome exibido pode mudar ("Representantes" ou
    "Agentes"?) e isso não deveria exigir desenvolvedor.
    """

    _name = "gz.clinica.papel"
    _description = "Papel do contato"
    _order = "sequence, name"

    name = fields.Char(string="Papel", required=True, translate=True, help="Papel do contato na clínica (paciente, funcionário, comissionado).")
    codigo = fields.Char(
        string="Código", required=True, index=True,
        help="Identificador interno. O compute o usa para saber qual "
             "papel atribuir — mudá-lo quebra a classificação.")
    sequence = fields.Integer(default=10)

    _codigo_unico = models.Constraint(
        "unique(codigo)", "Já existe um papel com este código.")

# -*- coding: utf-8 -*-
"""Relatórios P1 e correções de medida (tarefa T10, decisão §4.2 e §4.6).

Rodar: --test-tags gz_up_t10

O que estes testes travam
-------------------------
1. **Toda medida de pivô e gráfico agrega.** O pivô do cliente monta
   `<campo>:<agregador>` a partir do `fields_get` e LANÇA erro quando o
   campo não tem agregador (`web/static/src/views/pivot/pivot_model.js`,
   `_getMeasureSpecs`; o gráfico faz o mesmo em `graph_model.js`). Era o
   caso de `<field name="id" type="measure"/>` no relatório de
   atendimentos: a tela abria em branco com "No aggregate function". O
   teste emula o cliente para TODA visão pivô/gráfico do módulo, para as
   medidas oferecidas no menu "Medidas", para os favoritos e para os
   contextos das ações, e chama `formatted_read_group` de verdade
   (`web/models/models.py`). Visão nova de qualquer tarefa entra sozinha.
2. **Taxa no pivô é média de 100/0 com NULL fora do universo** (D7). A
   média de faltas que conta consultas futuras ou canceladas mente; a
   nota média que conta quem não respondeu (gravado como 0) também.
3. **O médico não lê a produção do colega** (Q5): regra por papel em
   `gz.clinica.consulta.procedimento` e no relatório SQL — visão SQL não
   herda regra da tabela de origem, precisa da própria.
4. Menus, ações e favoritos do catálogo (§3.7, §4.6).

Os testes de acesso usam DUAS empresas (§4.0-5): sem a segunda, uma
regra `[(1, '=', 1)]` passaria mesmo furando a filial.
"""
import ast
from datetime import datetime, timedelta

from lxml import etree

from odoo.exceptions import AccessError
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval

from .comum import contexto_do_cliente

FUSO = "America/Sao_Paulo"

#: Ações dos relatórios desta tarefa (§4.6): todas seguem o padrão de tela.
ACOES_T10 = (
    "gz_clinica.action_relatorio_atendimentos",
    "gz_clinica.action_rel_por_data",
    "gz_clinica.action_rel_procedimentos",
    "gz_clinica.action_rel_faltas",
    "gz_clinica.action_rel_novos",
    "gz_clinica.action_rel_vinculos",
    "gz_clinica.action_rel_eventos",
    "gz_clinica.action_rel_nps",
)

GESTAO = ("gz_clinica.group_gestor", "base.group_system")

#: Menus de §3.7 marcados T10 no gz_clinica: (xmlid, pai, grupos).
MENUS_T10 = (
    ("menu_rel_procedimentos", "menu_rel_sec_atendimento", GESTAO),
    ("menu_rel_faltas", "menu_rel_sec_atendimento", GESTAO),
    ("menu_rel_novos", "menu_rel_sec_atendimento", GESTAO),
    ("menu_rel_vinculos", "menu_rel_sec_convenio", GESTAO),
    ("menu_rel_eventos", "menu_rel_sec_convenio", GESTAO),
    ("menu_rel_nps", "menu_rel_sec_qualidade", GESTAO),
    ("menu_minha_producao_med", "menu_consultorio",
     ("gz_clinica.group_medico",)),
    ("menu_minha_producao_odo", "menu_odontologia",
     ("gz_clinica.group_dentista",)),
)


# ══════════════════════════════════════════════════════════════════════
# Emulação do cliente (pivô e gráfico) — usada também pelo gz_clinica_caixa
# ══════════════════════════════════════════════════════════════════════
def _specs_da_medida(campos, medida, pivo=True):
    """O que o cliente pede ao servidor para uma medida.

    Espelha `_getMeasureSpecs` (pivô) e `_loadDataPoints` (gráfico):
    many2one vira `count_distinct`; sem agregador o cliente lança erro
    (aqui: devolve o motivo); monetário pede também a moeda e a soma
    convertida.
    """
    if medida == "__count":
        return ["__count"], None
    campo = campos.get(medida)
    if campo is None:
        return None, "medida %r não existe (ou o usuário não a lê)" % medida
    agregador = ("count_distinct" if campo["type"] == "many2one"
                 else campo.get("aggregator"))
    if not agregador:
        return None, ("medida %r sem função de agregação: o pivô lança "
                      "'No aggregate function'" % medida)
    specs = ["%s:%s" % (medida, agregador)]
    moeda = campo.get("currency_field")
    if moeda and (pivo or campo["type"] == "monetary"):
        specs = ["%s:array_agg_distinct" % moeda,
                 "%s:sum_currency" % medida] + specs
    return specs, None


def _ler_arch(Model, visao):
    """Arquitetura combinada, como o cliente recebe (`get_views`)."""
    res = Model.get_views([(visao.id, visao.type)])
    return etree.fromstring(res["views"][visao.type]["arch"])


def _arch_do_pivo(arch):
    medidas, linhas, colunas = [], [], []
    for no in arch.iter("field"):
        if no.get("invisible") in ("1", "True"):
            continue
        nome = no.get("name")
        if no.get("interval"):
            nome = "%s:%s" % (nome, no.get("interval"))
        if no.get("type") == "measure" or no.get("operator"):
            medidas.append(nome)
        elif no.get("type") == "col":
            colunas.append(nome)
        elif no.get("type") == "row":
            linhas.append(nome)
    if not medidas or arch.get("display_quantity") in ("1", "True", "true"):
        medidas.insert(0, "__count")
    return medidas, linhas, colunas


def _arch_do_grafico(arch):
    medida, grupos = "__count", []
    for no in arch.iter("field"):
        if no.get("invisible") in ("1", "True"):
            continue
        nome = no.get("name")
        if no.get("type") == "measure":
            medida = nome
            continue
        if no.get("interval"):
            nome = "%s:%s" % (nome, no.get("interval"))
        grupos.append(nome)
    return [medida], grupos, []


def _dominio(texto, env):
    """Domínio de favorito ou de ação, avaliado como o cliente faria:
    `uid`, `context_today()` (dia da filial) e `datetime` do navegador
    (`contexto_do_cliente`) — filtros como "Próximos 30 dias" usam
    `datetime.timedelta`."""
    if not texto:
        return []
    try:
        return ast.literal_eval(texto)
    except (ValueError, SyntaxError):
        return safe_eval(texto, contexto_do_cliente(
            env.user.tz or "UTC", env.company._gz_hoje(), env.uid))


def falhas_das_medidas(env, modulos):
    """Lista o que quebraria no pivô/gráfico do cliente, nos `modulos`.

    Para cada visão pivô e gráfico primária dos módulos: as medidas do
    arch, as medidas oferecidas no menu "Medidas" (numéricas com
    agregador, `web/static/src/views/utils.js`, `computeReportMeasures`)
    e os agrupamentos de linha e coluna. Depois, os favoritos
    (`ir.filters`) e os contextos das ações dos módulos com chaves de
    pivô/gráfico. Cada combinação vai a `formatted_read_group`, num
    savepoint.
    """
    falhas = []
    menu_conferido = set()   # (modelo, campo) do menu "Medidas", uma vez só

    def chamar(rotulo, Model, dominio, agrupamentos, medidas, pivo=True):
        campos = Model.fields_get(
            attributes=["type", "aggregator", "currency_field", "string"])
        specs = []
        for medida in medidas:
            parte, erro = _specs_da_medida(campos, medida, pivo=pivo)
            if erro:
                falhas.append("%s: %s" % (rotulo, erro))
                continue
            specs += parte
        if not specs:
            return
        for grupos in ([], list(agrupamentos)):
            try:
                with env.cr.savepoint():
                    Model.formatted_read_group(dominio, grupos, specs)
            except Exception as exc:  # noqa: BLE001 — é o que se procura
                falhas.append("%s: %s × %s: %s" % (
                    rotulo, grupos, specs, exc))

    dados = env["ir.model.data"].search([
        ("model", "=", "ir.ui.view"), ("module", "in", list(modulos))])
    visoes = env["ir.ui.view"].browse(dados.mapped("res_id")).exists()
    for visao in visoes.filtered(
            lambda v: v.type in ("pivot", "graph") and v.mode == "primary"):
        Model = env[visao.model]
        arch = _ler_arch(Model, visao)
        pivo = visao.type == "pivot"
        medidas, linhas, colunas = (
            _arch_do_pivo(arch) if pivo else _arch_do_grafico(arch))
        rotulo = "%s (%s)" % (visao.xml_id or visao.name, visao.type)
        chamar(rotulo, Model, [], linhas + colunas, medidas, pivo=pivo)
        # O menu "Medidas" oferece toda numérica com agregador.
        campos = Model.fields_get(attributes=["type", "aggregator"])
        invisiveis = {no.get("name") for no in arch.iter("field")
                      if no.get("invisible") in ("1", "True")}
        for nome, campo in campos.items():
            if (nome != "id" and nome not in invisiveis
                    and (visao.model, nome) not in menu_conferido
                    and campo["type"] in ("integer", "float", "monetary")
                    and campo.get("aggregator")):
                menu_conferido.add((visao.model, nome))
                chamar("%s, menu Medidas" % rotulo, Model, [], [], [nome],
                       pivo=pivo)

    # Favoritos compartilhados e contextos de ação com chaves de relatório.
    filtros = env["ir.model.data"].search([
        ("model", "=", "ir.filters"), ("module", "in", list(modulos))])
    for filtro in env["ir.filters"].browse(filtros.mapped("res_id")).exists():
        contexto = ast.literal_eval(filtro.context or "{}")
        Model = env[filtro.model_id]
        dominio = _dominio(filtro.domain, env)
        grupos = (contexto.get("pivot_row_groupby", [])
                  + contexto.get("pivot_column_groupby", [])
                  + contexto.get("graph_groupbys", [])
                  + list(contexto.get("group_by", []) or []))
        medidas = contexto.get("pivot_measures") or (
            [contexto["graph_measure"]] if contexto.get("graph_measure")
            else ["__count"])
        chamar("favorito %r" % filtro.name, Model, dominio, grupos, medidas)

    acoes = env["ir.model.data"].search([
        ("model", "=", "ir.actions.act_window"),
        ("module", "in", list(modulos))])
    for acao in env["ir.actions.act_window"].browse(
            acoes.mapped("res_id")).exists():
        texto = acao.context or "{}"
        if not any(chave in texto for chave in (
                "pivot_measures", "pivot_row_groupby",
                "pivot_column_groupby", "graph_measure")):
            continue
        contexto = safe_eval(texto, {"uid": env.uid, "active_id": False})
        Model = env[acao.res_model]
        grupos = (contexto.get("pivot_row_groupby", [])
                  + contexto.get("pivot_column_groupby", []))
        medidas = contexto.get("pivot_measures") or (
            [contexto["graph_measure"]] if contexto.get("graph_measure")
            else ["__count"])
        chamar("ação %s" % acao.xml_id, Model, [], grupos, medidas)
    return falhas


def falhas_das_buscas(env, xmlids_acoes):
    """Todo filtro e todo agrupamento da busca de cada ação executa.

    Domínio que cita campo inexistente ou agrupamento por campo que não
    agrupa só aparecem quando alguém clica — aqui, no teste.
    """
    falhas = []
    for xmlid in xmlids_acoes:
        # A ação é lida como o cliente a carrega (`/web/action/load`, com
        # sudo: no Odoo 19 só o administrador lê `ir.actions.act_window`);
        # a visão e as buscas rodam como o usuário de `env` (A-03).
        acao = env.ref(xmlid).sudo()
        Model = env[acao.res_model]
        visao = acao.search_view_id
        arch = etree.fromstring(Model.get_views(
            [(visao.id if visao else False, "search")]
        )["views"]["search"]["arch"])
        for no in arch.iter("filter"):
            if no.get("date"):
                if no.get("date") not in Model._fields:
                    falhas.append("%s: filtro de data %r sem campo" % (
                        xmlid, no.get("name")))
                continue
            try:
                with env.cr.savepoint():
                    if no.get("domain"):
                        Model.search_count(_dominio(no.get("domain"), env))
                    contexto = safe_eval(no.get("context") or "{}")
                    if contexto.get("group_by"):
                        grupos = contexto["group_by"]
                        Model.formatted_read_group(
                            [], [grupos] if isinstance(grupos, str)
                            else list(grupos), ["__count"])
            except Exception as exc:  # noqa: BLE001 — é o que se procura
                falhas.append("%s: filtro %r: %s" % (
                    xmlid, no.get("name"), exc))
    return falhas


def nomes_da_busca(env, acao):
    """Nomes de filtro/campo da busca que a ação abre (search_default_*)."""
    Model = env[acao.res_model]
    visao = acao.search_view_id
    res = Model.get_views([(visao.id if visao else False, "search")])
    arch = etree.fromstring(res["views"]["search"]["arch"])
    return {no.get("name") for no in arch.iter("filter", "field")
            if no.get("name")}


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t10")
class TestRelatoriosMedidas(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.Rel = cls.env["gz.clinica.relatorio.atendimento"]
        cls.Linha = cls.env["gz.clinica.consulta.procedimento"]

        cls.empresa_a = cls.env.company
        cls.empresa_b = cls.env["res.company"].create(
            {"name": "Filial B (T10)"})
        for empresa in cls.empresa_a | cls.empresa_b:
            empresa.partner_id.tz = FUSO
            # O assunto aqui é medir, não a grade semanal do profissional.
            empresa.gz_validar_agenda_profissional = False
            empresa.gz_habilitar_financeiro = True

        # Serviço SEM procedimento: a finalização não lança linha sozinha
        # (D6, T4) e as contagens de linha ficam só as deste teste.
        cls.servico = cls.env["gz.clinica.tipo.consulta"].create(
            {"name": "Consulta T10", "tipo": "medica"})
        produto = cls.env["product.product"].create({
            "name": "Eletro T10", "type": "service", "list_price": 120.0})
        cls.procedimento = cls.env["gz.clinica.procedimento"].create({
            "name": "Eletro T10", "tipo": "medico", "product_id": produto.id})

        cls.gestor = cls._usuario("gestor", "group_gestor")
        cls.gestor_ab = cls._usuario(
            "gestorab", "group_gestor",
            empresas=cls.empresa_a | cls.empresa_b)
        cls.medico_a = cls._usuario("meda", "group_medico")
        cls.medico_b = cls._usuario("medb", "group_medico")
        cls.medico_gestor = cls._usuario(
            "medgest", "group_medico", "group_gestor")
        cls.medico_recepcao = cls._usuario(
            "medrec", "group_medico", "group_recepcao")
        cls.recepcao = cls._usuario("recep", "group_recepcao")
        cls.dentista = cls._usuario("dent", "group_dentista")

        cls.prof_a = cls._profissional("Dra. A (T10)", cls.medico_a)
        cls.prof_b = cls._profissional("Dr. B (T10)", cls.medico_b)
        cls.prof_dent = cls._profissional(
            "Dra. Dentista (T10)", cls.dentista, tipo="dentista")
        cls.prof_filial_b = cls._profissional(
            "Dr. Filial B (T10)", None, empresa=cls.empresa_b)

        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Medidas T10", "is_paciente": True})
        cls.paciente_2 = cls.env["res.partner"].create(
            {"name": "Paciente Novo T10", "is_paciente": True})

    # ── Auxiliares ────────────────────────────────────────────────────
    @classmethod
    def _usuario(cls, login, *grupos, empresas=None):
        empresas = empresas or cls.empresa_a
        return cls.env["res.users"].create({
            "name": "T10 %s" % login,
            "login": "t10_%s" % login,
            "tz": FUSO,
            "company_id": empresas[:1].id,
            "company_ids": [Command.set(empresas.ids)],
            "group_ids": [Command.set([
                cls.env.ref("base.group_user").id,
                *[cls.env.ref("gz_clinica.%s" % g).id for g in grupos],
            ])],
        })

    @classmethod
    def _profissional(cls, nome, usuario, tipo="medico", empresa=None):
        empresa = empresa or cls.empresa_a
        return cls.env["hr.employee"].with_company(empresa).create({
            "name": nome,
            "is_profissional_saude": True,
            "tipo_profissional": tipo,
            "user_id": usuario.id if usuario else False,
            "company_id": empresa.id,
        })

    def _consulta(self, profissional, quando, estado="finalizada",
                  paciente=None, empresa=None, **extra):
        """Consulta em data FIXA: passadas para o que já aconteceu,
        2030 para as agendadas (a trava de passado só vale para elas)."""
        empresa = empresa or profissional.company_id
        vals = {
            "paciente_id": (paciente or self.paciente).id,
            "profissional_id": profissional.id,
            "tipo_consulta_id": self.servico.id,
            "data_hora": quando,
            "company_id": empresa.id,
            "estado": estado,
        }
        if estado == "cancelada":
            vals.setdefault("gz_cancelamento_motivo", "paciente_desmarcou")
            vals.setdefault("gz_cancelamento_quem", "paciente")
        vals.update(extra)
        return self.Consulta.sudo().with_company(empresa).create(vals)

    def _linha(self, consulta):
        return self.Linha.sudo().create({
            "consulta_id": consulta.id,
            "procedimento_id": self.procedimento.id,
        })

    def _agregar(self, consultas, *aggs, dominio=()):
        [linha] = self.Rel._read_group(
            [("consulta_id", "in", consultas.ids), *dominio], [], list(aggs))
        return linha

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 1 — toda medida agrega
    # ══════════════════════════════════════════════════════════════════
    def test_toda_medida_de_pivo_e_grafico_agrega(self):
        """Emula o cliente em todas as visões pivô e gráfico do módulo.

        Na onda 0 falha: `<field name="id" type="measure"/>` no pivô de
        atendimentos — o `id` não tem agregador (`fields_misc.py`), e o
        pivô do Odoo 19 lança erro ao abrir a tela.
        """
        env = self.env(user=self.env.ref("base.user_admin"))
        falhas = falhas_das_medidas(env, ["gz_clinica"])
        self.assertFalse(falhas, "Medida que quebra o pivô/gráfico:\n  "
                         + "\n  ".join(falhas))

    def test_filtros_e_agrupamentos_das_buscas_executam(self):
        env = self.env(user=self.env.ref("base.user_admin"))
        falhas = falhas_das_buscas(env, ACOES_T10)
        self.assertFalse(falhas, "Filtro que quebra ao clicar:\n  "
                         + "\n  ".join(falhas))

    def test_nenhum_pivo_mede_o_id(self):
        """A correção pontual: a contagem é a nativa (`__count`)."""
        visao = self.env.ref("gz_clinica.view_relatorio_atendimentos_pivot")
        arch = _ler_arch(self.Consulta, visao)
        self.assertFalse(arch.xpath("//field[@name='id']"))
        self.assertIn(arch.get("display_quantity"), ("1", "True", "true"))

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 2 — NPS e nota média ignoram quem não respondeu
    # ══════════════════════════════════════════════════════════════════
    def test_nps_e_nota_ignoram_quem_nao_avaliou(self):
        """10 e 0, mais uma consulta sem resposta: nota 5 e NPS 0.

        Com `gz_nps` somado (ou com média que conta o 0 gravado de quem
        não respondeu), a nota daria 3,3.
        """
        base = datetime(2026, 3, 2, 12)
        promotor = self._consulta(self.prof_a, base)
        detrator = self._consulta(self.prof_a, base + timedelta(hours=1))
        sem_resposta = self._consulta(self.prof_a, base + timedelta(hours=2))
        promotor.gz_registrar_avaliacao(10)
        detrator.gz_registrar_avaliacao(0)
        todas = promotor | detrator | sem_resposta

        nota, nps, total = self._agregar(todas, "nota:avg", "nps:avg",
                                         "__count")
        self.assertEqual(total, 3)
        self.assertAlmostEqual(nota, 5.0)
        self.assertAlmostEqual(nps, 0.0)
        self.assertEqual(self.Rel.search_count([
            ("consulta_id", "in", todas.ids), ("avaliado", "=", True)]), 2)

    def test_faixas_do_nps_valem_mais_cem_zero_menos_cem(self):
        """9–10 promotor (+100), 7–8 neutro (0), 0–6 detrator (−100)."""
        base = datetime(2026, 3, 3, 12)
        notas = {9: 100.0, 7: 0.0, 6: -100.0}
        for i, (nota, esperado) in enumerate(notas.items()):
            consulta = self._consulta(self.prof_a, base + timedelta(hours=i))
            consulta.gz_registrar_avaliacao(nota)
            [(valor,)] = self.Rel._read_group(
                [("consulta_id", "=", consulta.id)], [], ["nps:avg"])
            self.assertEqual(valor, esperado, "nota %s" % nota)

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 3 — o médico não lê procedimento de consulta alheia (Q5)
    # ══════════════════════════════════════════════════════════════════
    def test_medico_nao_le_procedimento_de_consulta_alheia(self):
        base = datetime(2026, 3, 4, 12)
        propria = self._linha(self._consulta(self.prof_a, base))
        alheia = self._linha(
            self._consulta(self.prof_b, base + timedelta(hours=1)))
        linhas = propria | alheia

        visiveis = self.Linha.with_user(self.medico_a).search(
            [("id", "in", linhas.ids)])
        self.assertEqual(visiveis, propria)
        with self.assertRaises(AccessError):
            alheia.with_user(self.medico_a).read(["total"])

    def test_minha_producao_abre_o_pivo_do_medico(self):
        """O pivô do "Minha produção", como o cliente pede, rodando COMO o
        médico: medidas monetárias (moeda `related`), filtro padrão e
        agrupamentos — e só a linha dele na conta."""
        base = datetime(2026, 3, 5, 12)
        self._linha(self._consulta(self.prof_a, base))
        self._linha(self._consulta(self.prof_b, base + timedelta(hours=1)))
        Linha = self.Linha.with_user(self.medico_a)
        grupos = Linha.formatted_read_group(
            [("procedimento_id", "=", self.procedimento.id),
             ("consulta_id.estado", "=", "finalizada")],
            ["procedimento_id", "profissional_id", "data_hora:month"],
            ["__count", "quantidade:sum", "currency_id:array_agg_distinct",
             "total:sum_currency", "total:sum", "total_beneficio:sum"])
        self.assertEqual(sum(g["__count"] for g in grupos), 1)

    def test_equipe_e_gestor_leem_toda_producao_da_filial(self):
        """Recepção, gestor e quem acumula médico + recepção/gestor veem
        tudo da filial; a filial B continua fora (regra global)."""
        base = datetime(2026, 3, 4, 15)
        la = self._linha(self._consulta(self.prof_a, base))
        lb = self._linha(self._consulta(self.prof_b, base + timedelta(hours=1)))
        lfb = self._linha(self._consulta(
            self.prof_filial_b, base + timedelta(hours=2)))
        todas = la | lb | lfb
        for usuario in (self.recepcao, self.gestor, self.medico_recepcao,
                        self.medico_gestor):
            self.assertEqual(
                self.Linha.with_user(usuario).search(
                    [("id", "in", todas.ids)]),
                la | lb, usuario.login)
        ambas = self.Linha.with_user(self.gestor_ab).with_context(
            allowed_company_ids=(self.empresa_a | self.empresa_b).ids)
        self.assertEqual(ambas.search([("id", "in", todas.ids)]), todas)

    def test_regras_da_linha_de_procedimento(self):
        """O contrato de §3.6: duas regras de grupo, nenhuma global nova."""
        Regra = self.env["ir.rule"]
        propria = self.env.ref(
            "gz_clinica.rule_consulta_procedimento_profissional")
        equipe = self.env.ref("gz_clinica.rule_consulta_procedimento_equipe")
        self.assertFalse(propria["global"] or equipe["global"])
        self.assertEqual(
            propria.groups, self.env.ref("gz_clinica.group_medico")
            | self.env.ref("gz_clinica.group_dentista"))
        self.assertEqual(
            safe_eval(propria.domain_force, {"user": self.medico_a}),
            [("consulta_id.profissional_id.user_id", "=", self.medico_a.id)])
        self.assertEqual(
            equipe.groups, self.env.ref("gz_clinica.group_recepcao")
            | self.env.ref("gz_clinica.group_enfermagem")
            | self.env.ref("gz_clinica.group_gestor"))
        self.assertEqual(safe_eval(equipe.domain_force), [(1, "=", 1)])
        self.assertTrue(Regra.search_count([
            ("model_id.model", "=", "gz.clinica.consulta.procedimento"),
            ("global", "=", True)]))

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 4 — taxa de faltas = faltas ÷ (finalizadas + faltas)
    # ══════════════════════════════════════════════════════════════════
    def test_taxa_de_faltas_ignora_futuras_e_canceladas(self):
        """3 finalizadas, 1 falta, 2 agendadas futuras, 1 cancelada: 25%.

        O MCP dividia por todos os agendamentos (12,5% aqui); e um
        inteiro 0/100 gravado na consulta daria 14,3%, porque o Odoo grava
        0 — e não vazio — nas que não entram na conta.
        """
        base = datetime(2026, 3, 9, 12)
        consultas = self.Consulta
        for i in range(3):
            consultas |= self._consulta(self.prof_a, base + timedelta(hours=i))
        consultas |= self._consulta(
            self.prof_a, base + timedelta(hours=3), estado="falta")
        consultas |= self._consulta(
            self.prof_a, base + timedelta(hours=4), estado="cancelada")
        consultas |= self._consulta(
            self.prof_a, datetime(2030, 3, 4, 12), estado="agendada")
        consultas |= self._consulta(
            self.prof_a, datetime(2030, 3, 4, 13), estado="agendada")

        taxa, total = self._agregar(consultas, "falta_pct:avg", "__count")
        self.assertAlmostEqual(taxa, 25.0)
        self.assertEqual(total, 7, "uma linha por consulta")

    def test_taxa_de_cancelamento_tira_engano_e_agendadas(self):
        """Agendado por engano e o que ainda não aconteceu não entram."""
        base = datetime(2026, 3, 10, 12)
        consultas = (
            self._consulta(self.prof_a, base)
            | self._consulta(self.prof_a, base + timedelta(hours=1))
            | self._consulta(self.prof_a, base + timedelta(hours=2),
                             estado="falta")
            | self._consulta(self.prof_a, base + timedelta(hours=3),
                             estado="cancelada")
            | self._consulta(self.prof_a, base + timedelta(hours=4),
                             estado="cancelada",
                             gz_cancelamento_motivo="erro_agendamento",
                             gz_cancelamento_quem="clinica")
            | self._consulta(self.prof_a, datetime(2030, 3, 5, 12),
                             estado="agendada"))
        [(taxa,)] = self.Rel._read_group(
            [("consulta_id", "in", consultas.ids)], [],
            ["cancelamento_pct:avg"])
        self.assertAlmostEqual(taxa, 25.0)

    # ── Espera, dia da semana e hora local ────────────────────────────
    def test_espera_dia_da_semana_e_hora_no_fuso_da_filial(self):
        """Terça 13h UTC = terça 10h em São Paulo; espera de 25 min. A
        consulta sem check-in fica fora da média (e não puxa para zero)."""
        quando = datetime(2026, 3, 3, 13)
        # Na criação: consulta finalizada não aceita edição depois.
        com_espera = self._consulta(
            self.prof_a, quando,
            hora_checkin=quando - timedelta(minutes=10),
            hora_chamada=quando + timedelta(minutes=15))
        sem_checkin = self._consulta(self.prof_a, quando + timedelta(hours=2))

        linha = self.Rel.browse(com_espera.id)
        self.assertEqual(linha.dia_semana, "2")
        self.assertEqual(linha.hora_local, 10)
        self.assertEqual(linha.consulta_id, com_espera)
        [(espera,)] = self.Rel._read_group(
            [("consulta_id", "in", (com_espera | sem_checkin).ids)], [],
            ["espera_min:avg"])
        self.assertAlmostEqual(espera, 25.0)

    # ── Novos × recorrentes ───────────────────────────────────────────
    def test_primeira_vez_e_a_primeira_finalizada_do_paciente(self):
        """Novo = 1ª consulta FINALIZADA (não o cadastro, como o MCP)."""
        primeira = self._consulta(
            self.prof_a, datetime(2026, 1, 5, 12), paciente=self.paciente_2)
        segunda = self._consulta(
            self.prof_b, datetime(2026, 2, 5, 12), paciente=self.paciente_2)
        falta = self._consulta(self.prof_a, datetime(2025, 12, 1, 12),
                               estado="falta", paciente=self.paciente_2)
        primeiras = self.Rel.search([
            ("consulta_id", "in", (primeira | segunda | falta).ids),
            ("primeira_vez", "=", True)])
        self.assertEqual(primeiras.consulta_id, primeira)

    # ── Regras do relatório SQL ───────────────────────────────────────
    def test_relatorio_por_papel_e_por_filial(self):
        """Visão SQL não herda a regra da consulta: tem a própria."""
        base = datetime(2026, 3, 11, 12)
        ca = self._consulta(self.prof_a, base)
        cb = self._consulta(self.prof_b, base + timedelta(hours=1))
        cfb = self._consulta(self.prof_filial_b, base + timedelta(hours=2))
        todas = ca | cb | cfb
        dominio = [("consulta_id", "in", todas.ids)]

        medico = self.Rel.with_user(self.medico_a).search(dominio)
        self.assertEqual(medico.consulta_id, ca)
        gestor = self.Rel.with_user(self.gestor).search(dominio)
        self.assertEqual(gestor.consulta_id, ca | cb)
        rede = self.Rel.with_user(self.gestor_ab).with_context(
            allowed_company_ids=(self.empresa_a | self.empresa_b).ids
        ).search(dominio)
        self.assertEqual(rede.consulta_id, todas)
        self.assertEqual(
            self.Rel.with_user(self.medico_gestor).search(dominio).consulta_id,
            ca | cb, "médico que também é gestor vê a filial inteira")

    # ══════════════════════════════════════════════════════════════════
    # Menus, ações e favoritos (§3.7, §4.6)
    # ══════════════════════════════════════════════════════════════════
    def test_menus_do_catalogo_com_pai_e_grupos(self):
        for xmlid, pai, grupos in MENUS_T10:
            menu = self.env.ref("gz_clinica.%s" % xmlid)
            self.assertEqual(menu.parent_id,
                             self.env.ref("gz_clinica.%s" % pai), xmlid)
            esperado = self.env["res.groups"]
            for grupo in grupos:
                esperado |= self.env.ref(grupo)
            self.assertEqual(menu.group_ids, esperado, xmlid)
            self.assertTrue(menu.action, xmlid)
        # Auditoria A-04 (13/10/2026): "Minha produção" tem ação própria,
        # com domínio no usuário — reaproveitar a de Procedimentos
        # realizados mostrava a filial a quem também é recepção/gestor.
        for xmlid in ("menu_minha_producao_med", "menu_minha_producao_odo"):
            self.assertEqual(
                self.env.ref("gz_clinica.%s" % xmlid).action,
                self.env.ref("gz_clinica.action_minha_producao"),
                "Minha produção abre a ação própria (só o do usuário)")

    def test_funil_do_autoatendimento_vai_para_relatorios(self):
        """REL-13: o funil é relatório (seção Convênio), não rotina do
        Relacionamento. O menu é do gz_clinica_adesao (opcional aqui)."""
        funil = self.env.ref("gz_clinica_adesao.menu_gz_clinica_adesao_funil",
                             raise_if_not_found=False)
        if not funil:
            self.skipTest("gz_clinica_adesao não instalado")
        self.assertEqual(funil.parent_id,
                         self.env.ref("gz_clinica.menu_rel_sec_convenio"))
        self.assertEqual(funil.group_ids,
                         self.env.ref("gz_clinica.group_gestor")
                         | self.env.ref("base.group_system"))

    def _ve(self, usuario, xmlid):
        visiveis = self.env["ir.ui.menu"].with_user(
            usuario)._visible_menu_ids()
        menu = self.env.ref(xmlid)
        while menu:
            if menu.id not in visiveis:
                return False
            menu = menu.parent_id
        return True

    def test_gestor_ve_os_relatorios_e_o_medico_a_propria_producao(self):
        for xmlid, _pai, grupos in MENUS_T10:
            if grupos == GESTAO:
                self.assertTrue(self._ve(self.gestor, "gz_clinica.%s" % xmlid),
                                xmlid)
                self.assertFalse(
                    self._ve(self.medico_a, "gz_clinica.%s" % xmlid), xmlid)
        self.assertTrue(
            self._ve(self.medico_a, "gz_clinica.menu_minha_producao_med"))
        self.assertFalse(
            self._ve(self.gestor, "gz_clinica.menu_minha_producao_med"),
            "o gestor tem o relatório inteiro; 'Minha produção' é do médico")

    def test_dentista_ve_a_propria_producao(self):
        """O dentista lê a própria produção e não a alheia (ACL de
        `consulta.procedimento` para `group_dentista`, aplicada pelo
        integrador da onda 1; antes nem a própria consulta abria com o
        financeiro ligado)."""
        self.assertTrue(
            self._ve(self.dentista, "gz_clinica.menu_minha_producao_odo"))
        propria = self._linha(self._consulta(
            self.prof_dent, datetime(2026, 3, 12, 12)))
        alheia = self._linha(self._consulta(
            self.prof_a, datetime(2026, 3, 12, 13)))
        self.assertEqual(
            self.Linha.with_user(self.dentista).search(
                [("id", "in", (propria | alheia).ids)]), propria)

    def test_acoes_seguem_o_padrao_de_tela(self):
        """Pivô primeiro, ajuda com a pergunta, lista sem criar nem
        editar, e todo search_default_* aponta para um filtro que existe
        (filtro padrão com nome errado é ignorado em silêncio)."""
        for xmlid in ACOES_T10:
            acao = self.env.ref(xmlid)
            self.assertEqual(acao.view_mode.split(",")[0], "pivot", xmlid)
            self.assertIn("list", acao.view_mode, xmlid)
            self.assertTrue(acao.help, xmlid)
            nomes = nomes_da_busca(self.env, acao)
            contexto = safe_eval(acao.context or "{}", {"uid": self.env.uid})
            for chave in contexto:
                if chave.startswith("search_default_"):
                    self.assertIn(chave[len("search_default_"):], nomes,
                                  "%s: %s" % (xmlid, chave))
            visoes = {v.view_mode: v.view_id for v in acao.view_ids}
            Model = self.env[acao.res_model]
            lista = visoes.get("list")
            arch = etree.fromstring(Model.get_views(
                [(lista.id if lista else False, "list")]
            )["views"]["list"]["arch"])
            self.assertIn(arch.get("create"), ("0", "false", "False"), xmlid)
            self.assertIn(arch.get("edit"), ("0", "false", "False"), xmlid)

    def test_favoritos_compartilhados_por_acao(self):
        """2 a 4 favoritos por relatório, para todos (`user_ids` vazio =
        compartilhado, `ir_filters.py`) e presos à ação."""
        Filtro = self.env["ir.filters"]
        for xmlid in ACOES_T10:
            acao = self.env.ref(xmlid)
            favoritos = Filtro.search([("action_id", "=", acao.id)])
            self.assertTrue(2 <= len(favoritos) <= 4,
                            "%s: %s favoritos" % (xmlid, len(favoritos)))
            for favorito in favoritos:
                self.assertFalse(favorito.user_ids, favorito.name)
                self.assertEqual(favorito.model_id, acao.res_model)
                self.assertFalse(favorito.is_default, favorito.name)
        nomes = Filtro.search([("action_id", "=", self.env.ref(
            "gz_clinica.action_relatorio_atendimentos").id)]).mapped("name")
        for pergunta in ("tipo", "convênio", "canal"):
            self.assertTrue(any(pergunta in n.lower() for n in nomes),
                            "favorito por %s" % pergunta)

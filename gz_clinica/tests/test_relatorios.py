# -*- coding: utf-8 -*-
"""Os relatórios respondem as perguntas da administração.

**O achado da varredura de 30/08/2026:** a search view oferecia
agrupamento por data, mês e filial. Não havia por **convênio**,
profissional, situação, tipo ou paciente — e os relatórios **não viam
dinheiro**.

`valor_total` e `valor_beneficio_total` estão gravados e somáveis desde
a Fase 1. São os dois números da conversa com a cooperativa: quanto foi
cobrado dos associados, e quanto o programa entregou de benefício. Não
apareciam em relatório nenhum.

**Contexto que reduziu o escopo:** informado em 30/08 que só
administradores usam os relatórios, que a cooperativa não pede nenhum
específico, e que o `gz_mcp` já supre análise agregada por conversa.

Por isso não foram criadas pivots para os demais modelos nem um
dashboard: o caminho existe e é usado. O que se corrigiu foi o barato e
de alto valor.
"""
from odoo import fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_relatorios")
class TestRelatorios(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.gz_habilitar_financeiro = True
        cls.convenio = cls.env["res.partner"].create({
            "name": "Coop Relatório (teste)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 36.0,
        })
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Pac Relatório (teste)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": cls.paciente.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "REL1", "ativo": True,
        })
        cls.prof = cls.env["hr.employee"].create(
            {"name": "Prof Relatório (teste)"})
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].search([], limit=1) or \
            cls.env["gz.clinica.tipo.consulta"].create(
                {"name": "Tipo Relatório (teste)"})

    def _consulta(self, estado="finalizada"):
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "estado": estado,
            "data_hora": fields.Datetime.now(),
            "company_id": self.empresa.id,
        })

    # ══════════════════════════════════════════════════════════════════
    # Agrupamentos
    # ══════════════════════════════════════════════════════════════════
    def test_agrupamento_por_convenio_funciona(self):
        """A ausência mais séria da varredura.

        A administradora precisa saber quanto cada cooperativa consome
        para negociar renovação — e era a única pergunta que o negócio
        realmente faz aos relatórios.
        """
        self._consulta()
        grupos = self.env["gz.clinica.consulta"]._read_group(
            [("paciente_id", "=", self.paciente.id)],
            groupby=["convenio_id"], aggregates=["__count"])
        self.assertTrue(grupos)

    def test_agrupamento_por_estado_permite_medir_no_show(self):
        """No-show é o indicador operacional mais básico de uma
        clínica, e não havia como medir."""
        self._consulta(estado="falta")
        self._consulta(estado="finalizada")
        grupos = dict(self.env["gz.clinica.consulta"]._read_group(
            [("paciente_id", "=", self.paciente.id)],
            groupby=["estado"], aggregates=["__count"]))
        self.assertIn("falta", grupos)

    def test_agrupamento_por_profissional(self):
        self._consulta()
        self.assertTrue(self.env["gz.clinica.consulta"]._read_group(
            [("profissional_id", "=", self.prof.id)],
            groupby=["profissional_id"], aggregates=["__count"]))

    # ══════════════════════════════════════════════════════════════════
    # Os valores
    # ══════════════════════════════════════════════════════════════════
    def test_valores_sao_agregaveis(self):
        """A regressão exata: os dois números existiam e não apareciam.

        Se algum deixar de ser `store=True`, a pivot para de somá-los —
        sem erro, só devolvendo zero.
        """
        Consulta = self.env["gz.clinica.consulta"]
        self.assertTrue(Consulta._fields["valor_total"].store)
        self.assertTrue(Consulta._fields["valor_beneficio_total"].store)

    def test_soma_de_valores_por_convenio(self):
        """A pergunta que a pivot passa a responder."""
        produto = self.env["product.product"].create({
            "name": "Eletro Relatório (teste)", "type": "service",
            "list_price": 100.0})
        proc = self.env["gz.clinica.procedimento"].create({
            "name": "Eletro Relatório", "tipo": "medico",
            "valor": 100.0, "product_id": produto.id})
        self.env["gz.clinica.convenio.coparticipacao"].create({
            "convenio_id": self.convenio.id, "procedimento_id": proc.id,
            "tipo_valor": "valor_fixo", "valor_associado": 35.0})
        consulta = self._consulta()
        self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": proc.id})

        grupos = self.env["gz.clinica.consulta"]._read_group(
            [("id", "=", consulta.id)],
            groupby=["convenio_id"],
            aggregates=["valor_total:sum", "valor_beneficio_total:sum"])
        self.assertTrue(grupos)
        _conv, cobrado, beneficio = grupos[0]
        self.assertEqual(cobrado, 35.0)
        self.assertEqual(beneficio, 65.0)

    # ══════════════════════════════════════════════════════════════════
    def test_as_duas_actions_sao_diferentes(self):
        """Antes eram a MESMA tela com um agrupamento pré-marcado.

        Dois itens de menu para o que um clique resolvia.
        """
        a = self.env.ref("gz_clinica.action_relatorio_atendimentos")
        b = self.env.ref("gz_clinica.action_rel_por_data")
        self.assertNotEqual(a.name, b.name)
        # Upgrade clínico (T10): os filtros padrão são os mesmos (Período e
        # Realizados); "Consumo por convênio" se distingue pelo pivô
        # próprio, convênio nas linhas e mês nas colunas — não mais por um
        # agrupamento pré-marcado sobre o pivô de atendimentos.
        pivo_a = a.view_ids.filtered(lambda v: v.view_mode == "pivot").view_id
        pivo_b = b.view_ids.filtered(lambda v: v.view_mode == "pivot").view_id
        self.assertTrue(pivo_a and pivo_b)
        self.assertNotEqual(pivo_a, pivo_b)
        self.assertIn('name="convenio_id" type="row"', pivo_b.arch)

    def test_relatorios_sao_so_de_administradores(self):
        """Confirmado em 30/08: "apenas administradores"."""
        menu = self.env.ref("gz_clinica.menu_relatorios")
        grupos = menu.group_ids.mapped("name")
        self.assertTrue(grupos, "Menu de relatórios sem restrição.")


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t10")
class TestRelatorioAtendimentosFiltros(TransactionCase):
    """REL-01 (tarefa T10): os filtros dizem o que prometem.

    Filtro com domínio errado não dá erro — devolve outra coisa. Cada
    filtro da busca do relatório é avaliado contra consultas conhecidas.
    """

    FILTROS = {
        "f_realizados": {"particular", "conveniada", "encaixe", "tele"},
        "f_faltas": {"falta"},
        "f_cancelados": {"cancelada"},
        "f_encaixes": {"encaixe"},
        "f_teleatendimento": {"tele"},
        "f_particular": {"particular", "falta", "cancelada", "encaixe",
                         "tele"},
    }

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.partner_id.tz = "America/Sao_Paulo"
        cls.empresa.gz_validar_agenda_profissional = False
        cls.convenio = cls.env["res.partner"].create({
            "name": "Coop Filtros T10", "is_company": True,
            "is_convenio": True})
        cls.associado = cls.env["res.partner"].create(
            {"name": "Associado Filtros T10", "is_paciente": True, "data_nascimento": "1985-01-01"})
        cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": cls.associado.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "T10F1", "ativo": True})
        cls.particular = cls.env["res.partner"].create(
            {"name": "Particular Filtros T10", "is_paciente": True, "data_nascimento": "1985-01-01"})
        cls.prof = cls.env["hr.employee"].create(
            {"name": "Prof Filtros T10", "is_profissional_saude": True})
        cls.servico = cls.env["gz.clinica.tipo.consulta"].create(
            {"name": "Serviço Filtros T10", "tipo": "medica"})

    def _consulta(self, quando, paciente, estado="finalizada", **extra):
        vals = {
            "paciente_id": paciente.id, "profissional_id": self.prof.id,
            "tipo_consulta_id": self.servico.id, "data_hora": quando,
            "estado": estado, "company_id": self.empresa.id,
        }
        vals.update(extra)
        return self.env["gz.clinica.consulta"].sudo().create(vals)

    def _filtros_da_busca(self):
        from lxml import etree
        visao = self.env.ref("gz_clinica.view_relatorio_atendimentos_search")
        arch = etree.fromstring(self.env["gz.clinica.consulta"].get_views(
            [(visao.id, "search")])["views"]["search"]["arch"])
        return {no.get("name"): no for no in arch.iter("filter")}

    def test_filtros_do_relatorio_de_atendimentos(self):
        from odoo.tools.safe_eval import safe_eval
        base = fields.Datetime.to_datetime("2026-03-02 12:00:00")
        hora = fields.Datetime.add
        consultas = {
            "particular": self._consulta(base, self.particular,
                                         convenio_id=False),
            "conveniada": self._consulta(hora(base, hours=1), self.associado,
                                         convenio_id=self.convenio.id),
            "falta": self._consulta(hora(base, hours=2), self.particular,
                                    estado="falta", convenio_id=False),
            "cancelada": self._consulta(
                hora(base, hours=3), self.particular, estado="cancelada",
                convenio_id=False,
                gz_cancelamento_motivo="paciente_desmarcou"),
            # Encaixe ⇔ tipo "encaixe" (D1c, T3): o tipo liga `is_encaixe`,
            # que exige o motivo (`_check_encaixe_motivo`) — integrador
            # da onda 1 (T3 × T10).
            "encaixe": self._consulta(hora(base, hours=4), self.particular,
                                      tipo_visita="encaixe",
                                      encaixe_motivo="Urgência do dia",
                                      convenio_id=False),
            "tele": self._consulta(hora(base, hours=5), self.particular,
                                   tipo_visita="teleatendimento",
                                   convenio_id=False),
        }
        por_id = {c.id: nome for nome, c in consultas.items()}
        ids = list(por_id)
        filtros = self._filtros_da_busca()
        self.assertIn("f_periodo", filtros)
        self.assertEqual(filtros["f_periodo"].get("date"), "data_hora")
        for nome, esperado in self.FILTROS.items():
            self.assertIn(nome, filtros, nome)
            dominio = safe_eval(filtros[nome].get("domain"))
            achadas = self.env["gz.clinica.consulta"].search(
                [("id", "in", ids)] + dominio)
            self.assertEqual({por_id[c.id] for c in achadas}, esperado, nome)

    def test_agrupamentos_do_relatorio_de_atendimentos(self):
        """Os agrupamentos de §4.6, todos agrupáveis no servidor."""
        from odoo.tools.safe_eval import safe_eval
        filtros = self._filtros_da_busca()
        esperados = {
            "g_unidade": "company_id", "g_profissional": "profissional_id",
            "g_especialidade": "gz_especialidade_id",
            "g_convenio": "convenio_id", "g_tipo": "tipo_visita",
            "g_servico": "tipo_consulta_id", "g_canal": "gz_canal",
            "g_motivo": "gz_cancelamento_motivo", "g_situacao": "estado",
            "g_paciente": "paciente_id", "g_dia": "data_hora:day",
            "g_mes": "data_hora:month",
        }
        Consulta = self.env["gz.clinica.consulta"]
        for nome, campo in esperados.items():
            self.assertIn(nome, filtros, nome)
            contexto = safe_eval(filtros[nome].get("context"))
            self.assertEqual(contexto.get("group_by"), campo, nome)
            Consulta.formatted_read_group([], [campo], ["__count"])

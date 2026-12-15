# -*- coding: utf-8 -*-
"""Orçamentos e tratamentos (tarefa R3, REL-15, decisao_admin §3.2 e §4.3).

Rodar: --test-tags gz_up_r3

O que estes testes travam
-------------------------
1. **As datas do orçamento são gravadas** (vermelho 3): apresentar grava
   `data_apresentacao`; aprovar e recusar gravam `data_decisao` (e o
   motivo da recusa). Antes, as datas só existiam no histórico — a
   conversão por período e o tempo até a decisão não tinham de onde sair.
2. **As medidas da tela agregam** (vermelho 4): pivô e gráfico do
   relatório abrem como o gestor, sem `id` como medida.
3. **"Aprovados sem consulta futura"** é busca de campo NÃO gravado: o
   tratamento aprovado (ou em execução, com o que fazer) do paciente que
   não tem consulta marcada com o profissional do plano nem sessão de
   procedimento com ninguém.
4. **"Agendar sessão"** abre a consulta nova com o tipo `sessao`, o
   paciente e o profissional do plano.
5. Transições do plano coerentes com as datas, preenchimento a partir do
   histórico (para o pós-upgrade), padrão de tela e multiempresa.
"""
from datetime import datetime, time, timedelta

import pytz
from lxml import etree

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval

from .comum import contexto_do_cliente
from .test_ocupacao import (
    falhas_das_buscas_da_acao, falhas_das_medidas_da_acao)
from .test_relatorios_medidas import _arch_do_pivo, _ler_arch, nomes_da_busca

FUSO = "America/Sao_Paulo"
GESTAO = ("gz_clinica.group_gestor", "base.group_system")
XMLID_ACAO = "gz_clinica.action_rel_orcamentos"


def _utc(dia, hora):
    local = pytz.timezone(FUSO).localize(
        datetime.combine(dia, time(int(hora), int(round(hora % 1 * 60)))))
    return local.astimezone(pytz.UTC).replace(tzinfo=None)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_r3")
class TestOrcamentoRelatorio(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Plano = cls.env["gz.clinica.plano.tratamento"]
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.empresa_a = cls.env.company
        cls.empresa_b = cls.env["res.company"].create(
            {"name": "Filial B (R3 orçamentos)"})
        for empresa in cls.empresa_a | cls.empresa_b:
            empresa.partner_id.tz = FUSO
            empresa.gz_validar_agenda_profissional = False
        cls.hoje = cls.empresa_a._gz_hoje()
        cls.futuro = cls.hoje + timedelta(days=5)

        cls.servico = cls.env["gz.clinica.tipo.consulta"].create({
            "name": "Avaliação R3", "tipo": "odontologica",
            "duracao_padrao": 30})
        cls.dentista = cls._profissional("Dra. Plano (R3)")
        cls.outra = cls._profissional("Dra. Outra (R3)")
        cls.dentista_b = cls._profissional("Dra. Filial B (R3)",
                                           empresa=cls.empresa_b)
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Orçamento R3", "is_paciente": True})
        # Procedimento executado pertence a uma consulta
        # (`_check_consulta_na_execucao`): a avaliação, já feita.
        cls.consulta_feita = cls.Consulta.sudo().create({
            "paciente_id": cls.paciente.id,
            "profissional_id": cls.dentista.id,
            "tipo_consulta_id": cls.servico.id,
            "data_hora": _utc(cls.hoje - timedelta(days=15), 9.0),
            "duracao_minutos": 30,
            "company_id": cls.empresa_a.id,
            "estado": "finalizada",
        })

        cls.gestor = cls._usuario("gestor", "group_gestor")
        cls.recepcao = cls._usuario("recep", "group_recepcao")

    # ── Auxiliares ────────────────────────────────────────────────────
    @classmethod
    def _profissional(cls, nome, empresa=None):
        empresa = empresa or cls.empresa_a
        return cls.env["hr.employee"].with_company(empresa).create({
            "name": nome, "is_profissional_saude": True,
            "tipo_profissional": "dentista", "company_id": empresa.id})

    @classmethod
    def _usuario(cls, login, *grupos):
        return cls.env["res.users"].create({
            "name": "R3 %s" % login,
            "login": "r3_orc_%s" % login,
            "tz": FUSO,
            "company_id": cls.empresa_a.id,
            "company_ids": [Command.set(cls.empresa_a.ids)],
            "group_ids": [Command.set([
                cls.env.ref("base.group_user").id,
                *[cls.env.ref("gz_clinica.%s" % g).id for g in grupos],
            ])],
        })

    def _plano(self, profissional=None, linhas=((100.0, False),),
               estado=None, paciente=None, **extra):
        profissional = profissional or self.dentista
        plano = self.Plano.create(dict({
            "paciente_id": (paciente or self.paciente).id,
            "profissional_id": profissional.id,
            "company_id": profissional.company_id.id,
            "validade": self.hoje + timedelta(days=30),
            "linha_ids": [Command.create({
                "descricao": "Restauração R3 %s" % i, "quantidade": 1.0,
                "valor_unitario": valor, "executado": feito,
                "consulta_execucao_id": (self.consulta_feita.id if feito
                                         else False),
            }) for i, (valor, feito) in enumerate(linhas)],
        }, **extra))
        if estado:
            # Estado direto: o assunto aqui é o filtro, não o fluxo.
            plano.write({"estado": estado})
        return plano

    def _consulta(self, profissional, quando, **extra):
        vals = dict({
            "paciente_id": self.paciente.id,
            "profissional_id": profissional.id,
            "tipo_consulta_id": self.servico.id,
            "data_hora": quando,
            "duracao_minutos": 30,
        }, **extra)
        return self.Consulta.sudo().with_company(
            profissional.company_id).create(vals)

    def _filtro(self, nome):
        acao = self.env.ref(XMLID_ACAO)
        arch = etree.fromstring(self.Plano.get_views(
            [(acao.search_view_id.id, "search")])["views"]["search"]["arch"])
        [no] = arch.xpath("//filter[@name='%s']" % nome)
        return safe_eval(no.get("domain"),
                         contexto_do_cliente(FUSO, self.hoje))

    def _pelo_filtro(self, nome, planos):
        return self.Plano.search(self._filtro(nome)
                                 + [("id", "in", planos.ids)])

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 3 — as datas do orçamento são gravadas
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_3_datas_do_orcamento_sao_gravadas(self):
        antes = fields.Datetime.now()
        aprovado = self._plano()
        aprovado.action_apresentar()
        self.assertTrue(aprovado.data_apresentacao,
                        "apresentar não gravou a data de apresentação")
        self.assertGreaterEqual(aprovado.data_apresentacao, antes)
        self.assertFalse(aprovado.data_decisao)
        aprovado.action_aprovar()
        self.assertTrue(aprovado.data_decisao,
                        "aprovar não gravou a data da decisão")
        self.assertGreaterEqual(aprovado.data_decisao,
                                aprovado.data_apresentacao)
        self.assertFalse(aprovado.motivo_recusa)

        recusado = self._plano()
        recusado.action_apresentar()
        recusado.action_recusar(motivo="  Achou caro  ")
        self.assertEqual(recusado.estado, "recusado")
        self.assertTrue(recusado.data_decisao,
                        "recusar não gravou a data da decisão")
        self.assertEqual(recusado.motivo_recusa, "Achou caro")

    def test_voltar_a_rascunho_desfaz_apresentacao_e_decisao(self):
        plano = self._plano()
        plano.action_apresentar()
        plano.action_recusar(motivo="Vai pensar")
        plano.action_voltar_rascunho()
        self.assertFalse(plano.data_apresentacao)
        self.assertFalse(plano.data_decisao)
        self.assertFalse(plano.motivo_recusa)
        plano.action_apresentar()
        self.assertTrue(plano.data_apresentacao)
        self.assertFalse(plano.data_decisao)

    def test_motivo_da_recusa_vai_para_o_historico_escapado(self):
        plano = self._plano()
        plano.action_apresentar()
        plano.action_recusar(motivo="<b>caro</b>")
        mensagem = self.env["mail.message"].search([
            ("model", "=", "res.partner"), ("res_id", "=", self.paciente.id),
        ], order="id desc", limit=1)
        self.assertIn("recusado", mensagem.body)
        self.assertIn("&lt;b&gt;caro&lt;/b&gt;", mensagem.body)

    def test_motivo_se_preenche_pela_tela_depois_da_recusa(self):
        """O botão "Recusar" não pergunta o motivo: o campo abre para
        edição na tela do plano recusado (e só nele)."""
        plano = self._plano()
        plano.action_apresentar()
        with Form(plano) as tela:
            self.assertTrue(tela._get_modifier("motivo_recusa", "readonly"))
        plano.action_recusar()
        with Form(plano) as tela:
            tela.motivo_recusa = "Prefere fazer depois das férias"
        self.assertEqual(plano.motivo_recusa,
                         "Prefere fazer depois das férias")

    def test_so_o_plano_apresentado_e_aprovado_ou_recusado(self):
        plano = self._plano()
        with self.assertRaisesRegex(UserError, "apresentado"):
            plano.action_aprovar()
        with self.assertRaisesRegex(UserError, "apresentado"):
            plano.action_recusar()
        plano.action_apresentar()
        plano.action_aprovar()
        with self.assertRaisesRegex(UserError, "rascunho"):
            plano.action_apresentar()
        self.assertEqual(plano.estado, "aprovado")

    def test_datas_antigas_saem_do_historico(self):
        """Pós-upgrade: os planos já decididos ganham as datas pelo
        histórico de estado (tracking), e o apresentado sem histórico,
        pela data do plano."""
        # Cada clique é uma transação: o tracking compara com o valor do
        # início dela, e o que muda na transação da criação não é rastreado
        # (`_track_discard`). Sem descarregar entre os passos, ficaria só
        # "Rascunho → Aprovado" (ou nada).
        plano = self._plano()
        self.env.cr.flush()
        plano.action_apresentar()
        self.env.cr.flush()
        plano.action_aprovar()
        self.env.cr.flush()
        sem_historico = self._plano()
        # Plano importado / anterior ao rastreio: sem linha de tracking.
        sem_historico.with_context(mail_notrack=True).write(
            {"estado": "apresentado"})
        self.env.cr.flush()   # grava o tracking, como no commit
        apresentado_em = plano.data_apresentacao
        self.env.cr.execute(
            "UPDATE gz_clinica_plano_tratamento SET data_apresentacao = NULL,"
            " data_decisao = NULL WHERE id IN %s",
            [(plano.id, sem_historico.id)])
        self.Plano.invalidate_model(["data_apresentacao", "data_decisao"])

        self.Plano._gz_preencher_datas_do_historico()
        self.assertTrue(plano.data_apresentacao)
        self.assertLessEqual(
            abs((plano.data_apresentacao - apresentado_em).total_seconds()),
            60)
        self.assertTrue(plano.data_decisao)
        self.assertEqual(sem_historico.data_apresentacao.date(),
                         sem_historico.data)
        self.assertFalse(sem_historico.data_decisao)

    # ══════════════════════════════════════════════════════════════════
    # Aprovados sem consulta futura
    # ══════════════════════════════════════════════════════════════════
    def test_aprovados_sem_consulta_futura(self):
        parado = self._plano(estado="aprovado")
        em_execucao_parado = self._plano(
            linhas=((100.0, True), (50.0, False)), estado="em_execucao")
        com_consulta = self._plano(
            estado="aprovado",
            paciente=self.env["res.partner"].create(
                {"name": "Paciente Agendado R3", "is_paciente": True}))
        self._consulta(self.dentista, _utc(self.futuro, 9.0),
                       paciente_id=com_consulta.paciente_id.id)
        concluido_na_pratica = self._plano(linhas=((100.0, True),),
                                           estado="em_execucao")
        apresentado = self._plano(estado="apresentado")

        todos = (parado | em_execucao_parado | com_consulta
                 | concluido_na_pratica | apresentado)
        self.assertEqual(self._pelo_filtro("f_sem_consulta", todos),
                         parado | em_execucao_parado)

    def test_o_que_conta_como_consulta_futura(self):
        plano = self._plano(estado="aprovado")
        self.assertFalse(plano.gz_tem_consulta_futura)

        # Com OUTRA profissional, sem ser sessão: o tratamento segue parado.
        outra = self._consulta(self.outra, _utc(self.futuro, 10.0))
        plano.invalidate_recordset(["gz_tem_consulta_futura"])
        self.assertFalse(plano.gz_tem_consulta_futura)

        # Sessão de procedimento com qualquer profissional conta.
        outra.write({"tipo_visita": "sessao"})
        plano.invalidate_recordset(["gz_tem_consulta_futura"])
        self.assertTrue(plano.gz_tem_consulta_futura)

        # Cancelada não conta.
        outra.gz_cancelar("paciente_desmarcou")
        plano.invalidate_recordset(["gz_tem_consulta_futura"])
        self.assertFalse(plano.gz_tem_consulta_futura)

        # Consulta já passada não conta.
        self._consulta(self.dentista,
                       _utc(self.hoje - timedelta(days=3), 9.0),
                       estado="finalizada")
        plano.invalidate_recordset(["gz_tem_consulta_futura"])
        self.assertFalse(plano.gz_tem_consulta_futura)
        self.assertIn(plano, self.Plano.search(
            [("gz_tem_consulta_futura", "=", False), ("id", "=", plano.id)]))

        # Com a profissional do plano, daqui para a frente: conta.
        self._consulta(self.dentista, _utc(self.futuro, 11.0))
        plano.invalidate_recordset(["gz_tem_consulta_futura"])
        self.assertTrue(plano.gz_tem_consulta_futura)
        self.assertEqual(self.Plano.search(
            [("gz_tem_consulta_futura", "=", True), ("id", "=", plano.id)]),
            plano)
        self.assertFalse(self.Plano.search(
            [("gz_tem_consulta_futura", "!=", True), ("id", "=", plano.id)]))

    # ══════════════════════════════════════════════════════════════════
    # Agendar sessão
    # ══════════════════════════════════════════════════════════════════
    def test_agendar_sessao_abre_a_consulta_com_tipo_sessao(self):
        plano = self._plano(estado="aprovado")
        acao = plano.action_gz_agendar_sessao()
        self.assertEqual(acao["res_model"], "gz.clinica.consulta")
        self.assertEqual(acao["view_mode"], "form")
        contexto = acao["context"]
        self.assertEqual(contexto["default_tipo_visita"], "sessao")
        self.assertEqual(contexto["default_paciente_id"], self.paciente.id)
        self.assertEqual(contexto["default_profissional_id"],
                         self.dentista.id)

        consulta = self.Consulta.with_context(**contexto).create({
            "data_hora": _utc(self.futuro, 14.0),
            "tipo_consulta_id": self.servico.id,
        })
        self.assertEqual(consulta.tipo_visita, "sessao")
        self.assertEqual(consulta.paciente_id, self.paciente)
        self.assertEqual(consulta.profissional_id, self.dentista)
        plano.invalidate_recordset(["gz_tem_consulta_futura"])
        self.assertTrue(plano.gz_tem_consulta_futura)
        self.assertFalse(self._pelo_filtro("f_sem_consulta", plano))

    def test_agendar_sessao_so_com_plano_aprovado(self):
        with self.assertRaisesRegex(UserError, "aprovado"):
            self._plano().action_gz_agendar_sessao()

    def test_botao_agendar_sessao_na_tela_do_plano_e_na_lista(self):
        arch = etree.fromstring(self.Plano.get_view(
            self.env.ref("gz_clinica.view_plano_tratamento_form").id,
            "form")["arch"])
        [botao] = arch.xpath(
            "//header/button[@name='action_gz_agendar_sessao']")
        self.assertIn("aprovado", botao.get("invisible"))
        acao = self.env.ref(XMLID_ACAO)
        lista = {v.view_mode: v.view_id for v in acao.view_ids}["list"]
        arch = etree.fromstring(self.Plano.get_views(
            [(lista.id, "list")])["views"]["list"]["arch"])
        self.assertTrue(arch.xpath(
            "//button[@name='action_gz_agendar_sessao']"))

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 4 — as medidas DA TELA agregam
    # ══════════════════════════════════════════════════════════════════
    def test_vermelho_4_medidas_da_tela_agregam(self):
        plano = self._plano()
        plano.action_apresentar()
        env = self.env(user=self.gestor)
        falhas = falhas_das_medidas_da_acao(env, XMLID_ACAO)
        self.assertFalse(falhas, "Medida que quebra a tela:\n  "
                         + "\n  ".join(falhas))
        acao = self.env.ref(XMLID_ACAO)
        pivo = {v.view_mode: v.view_id for v in acao.view_ids}["pivot"]
        medidas, linhas, colunas = _arch_do_pivo(
            _ler_arch(env["gz.clinica.plano.tratamento"], pivo))
        self.assertEqual(medidas, ["__count", "valor_final",
                                   "valor_executado", "valor_pendente"])
        self.assertEqual((linhas, colunas), (["profissional_id"],
                                             ["estado"]))

    # ══════════════════════════════════════════════════════════════════
    # Padrão de tela, menu, favoritos, filtros
    # ══════════════════════════════════════════════════════════════════
    def test_filtros_da_situacao(self):
        vencido = self._plano(estado="apresentado",
                              validade=self.hoje - timedelta(days=1))
        em_aberto = self._plano(estado="apresentado")
        sem_validade = self._plano(estado="apresentado", validade=False)
        rascunho = self._plano()
        aprovado = self._plano(estado="aprovado")
        recusado = self._plano(estado="recusado",
                               validade=self.hoje - timedelta(days=1))
        todos = (vencido | em_aberto | sem_validade | rascunho | aprovado
                 | recusado)
        self.assertEqual(self._pelo_filtro("f_apresentados", todos),
                         todos - rascunho)
        self.assertEqual(self._pelo_filtro("f_em_aberto", todos),
                         em_aberto | sem_validade)
        self.assertEqual(self._pelo_filtro("f_vencidos", todos), vencido)
        self.assertEqual(self._pelo_filtro("f_recusados", todos), recusado)

    def test_filtros_e_agrupamentos_da_busca_executam(self):
        falhas = falhas_das_buscas_da_acao(
            self.env(user=self.gestor), XMLID_ACAO, self.hoje, FUSO)
        self.assertFalse(falhas, "\n  ".join(falhas))

    def test_acao_no_padrao_de_tela(self):
        acao = self.env.ref(XMLID_ACAO)
        self.assertEqual(acao.res_model, "gz.clinica.plano.tratamento")
        self.assertEqual(acao.path, "clinica-rel-orcamentos")
        self.assertEqual(acao.view_mode.split(",")[:3],
                         ["pivot", "graph", "list"])
        self.assertIn("Conversão", acao.help or "")
        contexto = safe_eval(acao.context or "{}", {"uid": self.env.uid})
        self.assertTrue(contexto.get("search_default_f_apresentados"))
        nomes = nomes_da_busca(self.env, acao)
        for chave in contexto:
            if chave.startswith("search_default_"):
                self.assertIn(chave[len("search_default_"):], nomes, chave)
        lista = {v.view_mode: v.view_id for v in acao.view_ids}["list"]
        arch = etree.fromstring(self.Plano.get_views(
            [(lista.id, "list")])["views"]["list"]["arch"])
        self.assertEqual((arch.get("create"), arch.get("edit")), ("0", "0"))
        # A busca do relatório não toma o lugar da busca dos planos.
        self.assertEqual(
            self.env.ref("gz_clinica.action_plano_tratamento").search_view_id,
            self.env.ref("gz_clinica.view_plano_tratamento_search"))

    def test_menu_com_pai_e_grupos(self):
        menu = self.env.ref("gz_clinica.menu_rel_orcamentos")
        self.assertEqual(menu.parent_id,
                         self.env.ref("gz_clinica.menu_rel_sec_qualidade"))
        self.assertEqual(menu.action, self.env.ref(XMLID_ACAO))
        esperado = self.env["res.groups"]
        for grupo in GESTAO:
            esperado |= self.env.ref(grupo)
        self.assertEqual(menu.group_ids, esperado)

    def test_favoritos_compartilhados(self):
        favoritos = self.env["ir.filters"].search(
            [("action_id", "=", self.env.ref(XMLID_ACAO).id)])
        self.assertTrue(2 <= len(favoritos) <= 4, len(favoritos))
        for favorito in favoritos:
            self.assertFalse(favorito.user_ids, favorito.name)
            self.assertFalse(favorito.is_default, favorito.name)
            self.assertEqual(favorito.model_id,
                             "gz.clinica.plano.tratamento")

    def test_relatorio_respeita_a_filial(self):
        de_a = self._plano(estado="apresentado")
        de_b = self._plano(profissional=self.dentista_b, estado="apresentado")
        self.assertEqual(
            self.Plano.with_user(self.gestor).search(
                [("id", "in", (de_a | de_b).ids)]), de_a)

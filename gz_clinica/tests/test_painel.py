# -*- coding: utf-8 -*-
"""Painel por perfil — `gz.clinica.indicadores` e a ação cliente (R1).

Vermelhos da tarefa (decisão §4.3), que falham na onda 1 (esqueleto que
devolvia listas vazias e `gz_calcular` = `{}`):

1. cada perfil devolve de 6 a 8 cartões, todos com `formula` e `codigo`
   único — `test_cada_perfil_tem_de_6_a_8_cartoes_com_formula`;
2. médico A vê só os próprios números (fixture com B) —
   `test_medico_ve_so_os_proprios_numeros`;
3. faltas % exclui canceladas e futuras —
   `test_faltas_pct_exclui_canceladas_e_futuras`;
4. usuário sem ACL de repasse não recebe o cartão de repasse —
   `test_usuario_sem_acl_do_modelo_nao_recebe_o_cartao`;
5. (a recepção recebe o cartão do caixa: `gz_clinica_caixa`,
   `test_painel_caixa.py`).

Datas: os números do mês usam março/2026 (mês fechado, passado), pela
`referencia` do painel; o que depende de "hoje" roda com o relógio
parado (`freeze_time`) ou com datas relativas ao dia LOCAL da filial.

Rodar: --test-tags gz_up_r1
"""
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path

import pytz
from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import HttpCase, TransactionCase, tagged
from .comum import marca_do_servidor

FUSO = "America/Sao_Paulo"
#: Março/2026 inteiro: `referencia` passada → período = mês fechado.
REF = "2026-03-10"
MARCO = date(2026, 3, 2)   # segunda-feira
FORMATOS = {"int", "pct", "brl", "min", "texto"}
CORES = {None, "verde", "amarelo", "vermelho"}


def _utc(dia, hora):
    """Data + hora LOCAL de Brasília → UTC ingênuo (como o banco grava)."""
    local = pytz.timezone(FUSO).localize(
        datetime.combine(dia, time()) + timedelta(hours=hora))
    return local.astimezone(pytz.UTC).replace(tzinfo=None)


class _BasePainel(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Ind = cls.env["gz.clinica.indicadores"]
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.empresa_a = cls.env.company
        cls.empresa_b = cls.env["res.company"].create(
            {"name": "Filial B (R1)"})
        for empresa in cls.empresa_a | cls.empresa_b:
            empresa.partner_id.tz = FUSO
            # O assunto é medir, não a grade semanal do profissional.
            empresa.gz_validar_agenda_profissional = False
        # Serviço SEM procedimento: a finalização não lança linha sozinha.
        cls.servico = cls.env["gz.clinica.tipo.consulta"].create(
            {"name": "Consulta R1", "tipo": "medica"})

        cls.gestor = cls._usuario("r1_gestor", "group_gestor")
        cls.gestor_ab = cls._usuario(
            "r1_gestor_ab", "group_gestor",
            empresas=cls.empresa_a | cls.empresa_b)
        cls.medico_a = cls._usuario("r1_medico_a", "group_medico")
        cls.medico_b = cls._usuario("r1_medico_b", "group_medico")
        cls.medico_gestor = cls._usuario(
            "r1_medgest", "group_medico", "group_gestor")
        cls.recepcao = cls._usuario("r1_recepcao", "group_recepcao")
        cls.dentista = cls._usuario("r1_dentista", "group_dentista")

        cls.prof_a = cls._profissional("Dra. A (R1)", cls.medico_a)
        cls.prof_b = cls._profissional("Dr. B (R1)", cls.medico_b)
        cls.prof_mg = cls._profissional("Dr. Gestor (R1)", cls.medico_gestor)
        cls.prof_dent = cls._profissional(
            "Dra. Dentista (R1)", cls.dentista, tipo="dentista")
        cls.prof_c = cls._profissional("Dr. C sem usuário (R1)", None)
        cls.prof_filial_b = cls._profissional(
            "Dr. Filial B (R1)", None, empresa=cls.empresa_b)

        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Painel R1", "is_paciente": True})

    # ── Auxiliares ────────────────────────────────────────────────────
    @classmethod
    def _usuario(cls, login, *grupos, empresas=None):
        empresas = empresas or cls.empresa_a
        return cls.env["res.users"].create({
            "name": "R1 %s" % login,
            "login": login,
            "password": login + "-senha",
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

    @classmethod
    def _consulta(cls, profissional, quando, estado="finalizada",
                  paciente=None, **extra):
        empresa = profissional.company_id
        vals = {
            "paciente_id": (paciente or cls.paciente).id,
            "profissional_id": profissional.id,
            "tipo_consulta_id": cls.servico.id,
            "data_hora": quando,
            "duracao_minutos": 30,
            "company_id": empresa.id,
            "estado": estado,
        }
        if estado == "cancelada":
            vals.setdefault("gz_cancelamento_motivo", "paciente_desmarcou")
            vals.setdefault("gz_cancelamento_quem", "paciente")
        vals.update(extra)
        # `gz_recompute_interno`: agendada no passado é fixture, não
        # agendamento (a trava de passado vale para a recepção).
        return cls.Consulta.sudo().with_company(empresa).with_context(
            gz_recompute_interno=marca_do_servidor()).create(vals)

    def _painel(self, usuario, perfil, referencia=None, empresas=None):
        empresas = empresas or self.empresa_a
        return self.Ind.with_user(usuario).with_context(
            allowed_company_ids=empresas.ids).gz_painel(perfil, referencia)

    @staticmethod
    def _cartoes(resposta):
        return {cartao["codigo"]: cartao for cartao in resposta["cartoes"]}


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_r1")
class TestPainel(_BasePainel):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Março/2026: A = 2 finalizadas + 1 falta; B = 3 finalizadas;
        # médico-gestor = 1 finalizada.
        for i in range(2):
            cls._consulta(cls.prof_a, _utc(MARCO + timedelta(days=i), 9))
        cls._consulta(cls.prof_a, _utc(MARCO + timedelta(days=5), 9), "falta")
        for i in range(3):
            cls._consulta(cls.prof_b, _utc(MARCO + timedelta(days=i), 10))
        cls._consulta(cls.prof_mg, _utc(MARCO, 11))

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 1 — 6 a 8 cartões por perfil, com fórmula e código único
    # ══════════════════════════════════════════════════════════════════
    def test_cada_perfil_tem_de_6_a_8_cartoes_com_formula(self):
        casos = [(self.gestor, "gestao"), (self.recepcao, "recepcao"),
                 (self.medico_a, "profissional"),
                 (self.dentista, "profissional")]
        for usuario, perfil in casos:
            with self.subTest(perfil=perfil, usuario=usuario.login):
                resposta = self._painel(usuario, perfil, REF)
                self.assertEqual(resposta["perfil"], perfil)
                cartoes = resposta["cartoes"]
                self.assertTrue(6 <= len(cartoes) <= 8, "%s: %s cartões %s" % (
                    perfil, len(cartoes), [c["codigo"] for c in cartoes]))
                codigos = [c["codigo"] for c in cartoes]
                self.assertEqual(len(codigos), len(set(codigos)), codigos)
                for cartao in cartoes:
                    self.assertTrue(cartao["codigo"])
                    self.assertTrue(cartao["titulo"])
                    self.assertTrue(cartao["formula"], cartao["codigo"])
                    self.assertEqual(cartao["perfil"], perfil)
                    self.assertIn(cartao["formato"], FORMATOS)
                    self.assertIn(cartao["semaforo"], CORES)
                    self.assertIn(cartao["escopo"], ("empresa", "grupo"))
                    self.assertIsInstance(cartao["sequencia"], int)
                self.assertEqual(
                    [c["sequencia"] for c in cartoes],
                    sorted(c["sequencia"] for c in cartoes))
                # Vai para o navegador: tem de ser JSON puro.
                json.dumps(resposta)

    def test_orcamentos_so_para_dentista(self):
        dentista = self._cartoes(self._painel(self.dentista, "profissional"))
        medico = self._cartoes(self._painel(self.medico_a, "profissional"))
        self.assertIn("meus_orcamentos_abertos", dentista)
        self.assertNotIn("meus_orcamentos_abertos", medico)
        self.assertNotIn("nps_90d", medico, "sem NPS do profissional")

    def test_perfil_que_o_usuario_nao_tem_cai_no_dele(self):
        resposta = self._painel(self.recepcao, "gestao")
        self.assertEqual(resposta["perfis"], ["recepcao"])
        self.assertEqual(resposta["perfil"], "recepcao")
        self.assertEqual(self._painel(self.medico_gestor, None)["perfis"],
                         ["gestao", "profissional"])

    def test_periodo_do_mes_escolhido(self):
        periodo = self._painel(self.gestor, "gestao", REF)["periodo"]
        self.assertEqual(periodo["inicio"], "2026-03-01")
        self.assertEqual(periodo["fim"], "2026-03-31")
        self.assertEqual(periodo["inicio_ant"], "2026-02-01")
        self.assertEqual(periodo["rotulo"], "Março/2026")

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 2 — médico A vê só os próprios números (fixture com B)
    # ══════════════════════════════════════════════════════════════════
    def test_medico_ve_so_os_proprios_numeros(self):
        a = self._cartoes(self._painel(self.medico_a, "profissional", REF))
        b = self._cartoes(self._painel(self.medico_b, "profissional", REF))
        self.assertEqual(a["meus_atendimentos_mes"]["valor"], 2)
        self.assertEqual(a["minhas_faltas_pct"]["valor"], 33.3)
        self.assertEqual(b["meus_atendimentos_mes"]["valor"], 3)
        self.assertEqual(b["minhas_faltas_pct"]["valor"], 0.0)
        # O clique de A abre só as consultas de A.
        acao = a["meus_atendimentos_mes"]["acao"]
        vistas = self.Consulta.with_user(self.medico_a).search(acao["domain"])
        self.assertEqual(vistas.profissional_id, self.prof_a)

    def test_medico_gestor_ve_so_o_dele_na_aba_profissional(self):
        """Q5: as regras de grupo se somam e o gestor lê tudo — a aba
        profissional filtra pelo usuário mesmo assim."""
        prof = self._cartoes(self._painel(self.medico_gestor, "profissional",
                                          REF))
        gestao = self._cartoes(self._painel(self.medico_gestor, "gestao", REF))
        self.assertEqual(prof["meus_atendimentos_mes"]["valor"], 1)
        self.assertEqual(gestao["atendimentos"]["valor"], 6)
        acao = prof["meus_atendimentos_mes"]["acao"]
        vistas = self.Consulta.with_user(self.medico_gestor).search(
            acao["domain"])
        self.assertEqual(vistas.profissional_id, self.prof_mg)

    def test_empresas_marcadas_mudam_o_numero_da_gestao(self):
        self._consulta(self.prof_filial_b, _utc(MARCO, 14))
        so_a = self._cartoes(self._painel(self.gestor_ab, "gestao", REF))
        a_e_b = self._cartoes(self._painel(
            self.gestor_ab, "gestao", REF,
            empresas=self.empresa_a | self.empresa_b))
        self.assertEqual(so_a["atendimentos"]["valor"], 6)
        self.assertEqual(a_e_b["atendimentos"]["valor"], 7)

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 3 — faltas % exclui canceladas e futuras
    # ══════════════════════════════════════════════════════════════════
    def test_faltas_pct_exclui_canceladas_e_futuras(self):
        """3 finalizadas, 1 falta, 2 canceladas e 2 agendadas no futuro:
        1 ÷ (3 + 1) = 25%. O MCP antigo dividia por tudo (1 ÷ 8)."""
        hoje = self.empresa_a._gz_hoje()
        for i in range(3):
            self._consulta(self.prof_c, _utc(hoje - timedelta(days=10 + i), 9))
        self._consulta(self.prof_c, _utc(hoje - timedelta(days=5), 9), "falta")
        for i in range(2):
            self._consulta(self.prof_c, _utc(hoje - timedelta(days=4 + i), 10),
                           "cancelada")
            self._consulta(self.prof_c, _utc(hoje + timedelta(days=5 + i), 10),
                           "agendada")
        resultado = self.Ind.gz_calcular(
            ["faltas_pct"], hoje - timedelta(days=20), hoje + timedelta(days=20),
            self.empresa_a.ids, self.prof_c.ids)["faltas_pct"]
        self.assertEqual(resultado, {"valor": 25.0, "numerador": 1,
                                     "denominador": 4})

    # ══════════════════════════════════════════════════════════════════
    # Vermelho 4 — sem ACL do modelo, o cartão não é montado
    # ══════════════════════════════════════════════════════════════════
    def test_usuario_sem_acl_do_modelo_nao_recebe_o_cartao(self):
        """O cartão de repasse (B1) é pendurado no gancho por outro módulo.
        O núcleo descarta o cartão cujo modelo o usuário não lê, mesmo que
        o módulo esqueça de conferir: a recepção não lê
        `gz.clinica.repasse.linha`; o gestor lê."""
        modelo = ("gz.clinica.repasse.linha"
                  if "gz.clinica.repasse.linha" in self.env
                  else "gz.clinica.ocupacao.dia")
        Classe = type(self.Ind)
        original = Classe._gz_cartoes

        def com_repasse(model, perfil, periodo, empresas):
            res = original(model, perfil, periodo, empresas)
            res.append({
                "codigo": "repasse_teste_r1", "perfil": perfil,
                "sequencia": 99, "titulo": "Repasse do mês", "valor": 0.0,
                "formato": "brl", "valor_texto": None, "comparacao": None,
                "formula": "Σ do repasse", "semaforo": None,
                "escopo": "empresa",
                "acao": {"type": "ir.actions.act_window", "res_model": modelo,
                         "domain": [], "views": [[False, "list"]]}})
            return res

        self.patch(Classe, "_gz_cartoes", com_repasse)
        self.assertFalse(self.env[modelo].with_user(
            self.recepcao).has_access("read"))
        recepcao = self._cartoes(self._painel(self.recepcao, "recepcao"))
        gestor = self._cartoes(self._painel(self.gestor, "gestao"))
        self.assertNotIn("repasse_teste_r1", recepcao)
        self.assertIn("repasse_teste_r1", gestor)

    # ══════════════════════════════════════════════════════════════════
    # Fonte única (painel e MCP)
    # ══════════════════════════════════════════════════════════════════
    def test_gz_calcular_codigos_do_nucleo(self):
        inicio, fim = date(2026, 4, 1), date(2026, 4, 30)
        dia = date(2026, 4, 6)
        novo = self.env["res.partner"].create(
            {"name": "Paciente novo R1", "is_paciente": True})
        antigo = self.env["res.partner"].create(
            {"name": "Paciente antigo R1", "is_paciente": True})
        self._consulta(self.prof_c, _utc(date(2026, 1, 5), 9), paciente=antigo)
        c1 = self._consulta(self.prof_c, _utc(dia, 9), paciente=novo)
        c2 = self._consulta(self.prof_c, _utc(dia, 10), paciente=antigo)
        self._consulta(self.prof_c, _utc(dia + timedelta(days=1), 9),
                       paciente=novo)
        c1.gz_registrar_avaliacao(10)
        c2.gz_registrar_avaliacao(3)
        produto = self.env["product.product"].create({
            "name": "Eletro R1", "type": "service", "list_price": 120.0})
        procedimento = self.env["gz.clinica.procedimento"].create({
            "name": "Eletro R1", "tipo": "medico", "product_id": produto.id})
        linhas = self.env["gz.clinica.consulta.procedimento"].sudo().create([
            {"consulta_id": c.id, "procedimento_id": procedimento.id}
            for c in (c1, c2)])
        hoje = self.empresa_a._gz_hoje()

        res = self.Ind.gz_calcular(
            ["atendimentos", "receita_clinica", "pacientes_novos", "nps"],
            inicio, fim, self.empresa_a.ids, self.prof_c.ids)
        self.assertEqual(res["atendimentos"],
                         {"valor": 3, "numerador": 3, "denominador": None})
        self.assertEqual(res["pacientes_novos"]["valor"], 1)
        self.assertGreater(res["receita_clinica"]["valor"], 0)
        self.assertAlmostEqual(res["receita_clinica"]["valor"],
                               sum(linhas.mapped("total")))
        # A avaliação é de agora: entra pela data da AVALIAÇÃO.
        nps = self.Ind.gz_calcular(["nps"], hoje - timedelta(days=89), hoje,
                                   self.empresa_a.ids,
                                   self.prof_c.ids)["nps"]
        self.assertEqual(nps, {"valor": 0.0, "numerador": 0,
                               "denominador": 2})
        self.assertIsNone(res["nps"]["valor"])

    def test_ocupacao_usa_a_capacidade_da_agenda(self):
        hoje = self.empresa_a._gz_hoje()
        for dia_semana in "0123456":
            self.env["gz.clinica.profissional.disponibilidade"].create({
                "profissional_id": self.prof_c.id, "dia_semana": dia_semana,
                "hora_inicio": 8.0, "hora_fim": 12.0})
        amanha = hoje + timedelta(days=1)
        self._consulta(self.prof_c, _utc(amanha, 9), "agendada",
                       duracao_minutos=30)
        self._consulta(self.prof_c, _utc(amanha, 10), "agendada",
                       duracao_minutos=45)
        self._consulta(self.prof_c, _utc(amanha, 11), "cancelada",
                       duracao_minutos=60)
        fim = hoje + timedelta(days=6)
        capacidade = sum(self.Consulta.gz_capacidade_minutos(
            self.prof_c, hoje, fim).values())
        res = self.Ind.gz_calcular(["ocupacao_pct"], hoje, fim,
                                   self.empresa_a.ids,
                                   self.prof_c.ids)["ocupacao_pct"]
        self.assertGreater(capacidade, 0)
        self.assertEqual(res["numerador"], 75)
        self.assertEqual(res["denominador"], capacidade)
        self.assertEqual(res["valor"], round(7500.0 / capacidade, 1))
        # A capacidade sai do motor da agenda com privilégio: profissional
        # de outra filial pedido pelo RPC por quem só vê a A fica de fora.
        self.env["gz.clinica.profissional.disponibilidade"].create({
            "profissional_id": self.prof_filial_b.id, "dia_semana": "0",
            "hora_inicio": 8.0, "hora_fim": 12.0})
        fora = self.Ind.with_user(self.gestor).with_context(
            allowed_company_ids=self.empresa_a.ids).gz_calcular(
            ["ocupacao_pct"], hoje, fim,
            (self.empresa_a | self.empresa_b).ids,
            self.prof_filial_b.ids)["ocupacao_pct"]
        self.assertEqual(fora["denominador"], 0)
        self.assertIsNone(fora["valor"])

    def test_associados_e_risco_sem_dados_nao_quebram(self):
        res = self.Ind.gz_calcular(
            ["associados_ativos", "associados_saldo", "pacientes_risco_pct"],
            date(2026, 3, 1), date(2026, 3, 31), self.empresa_a.ids)
        self.assertEqual(res["associados_ativos"]["valor"], 0)
        self.assertEqual(res["associados_saldo"]["valor"], 0)
        # Pacientes de março/2026 finalizados: em risco ou inativos hoje.
        self.assertIn(res["pacientes_risco_pct"]["valor"], (None, 0.0, 100.0))

    def test_codigo_desconhecido_e_recusado(self):
        with self.assertRaisesRegex(UserError, "Indicador desconhecido"):
            self.Ind.gz_calcular(["lucro"], date(2026, 3, 1),
                                 date(2026, 3, 31), self.empresa_a.ids)

    # ══════════════════════════════════════════════════════════════════
    # Semáforo
    # ══════════════════════════════════════════════════════════════════
    def test_semaforo_padrao_e_parametro(self):
        sem = self.Ind._gz_semaforo
        self.assertEqual(sem("faltas_pct", 5), "verde")
        self.assertEqual(sem("faltas_pct", 12), "amarelo")
        self.assertEqual(sem("faltas_pct", 20), "vermelho")
        self.assertEqual(sem("ocupacao_7d", 80), "verde")
        self.assertEqual(sem("ocupacao_7d", 95), "amarelo")
        self.assertEqual(sem("ocupacao_7d", 65), "amarelo")
        self.assertEqual(sem("ocupacao_7d", 50), "vermelho")
        self.assertEqual(sem("associados_ativos", -3), "amarelo")
        self.assertEqual(sem("associados_ativos", 0), "verde")
        self.assertIsNone(sem("faltas_pct", None))
        self.assertIsNone(sem("codigo_sem_faixa", 10))
        parametro = self.env["ir.config_parameter"].sudo()
        parametro.set_param("gz_clinica.semaforo", json.dumps(
            {"faltas_pct": [3, 5, "menor"], "nps_90d": None}))
        self.assertEqual(sem("faltas_pct", 4), "amarelo")
        self.assertIsNone(sem("nps_90d", 80))
        # Quem não é administrador lê o parâmetro do mesmo jeito.
        self.assertEqual(self.Ind.with_user(self.recepcao)._gz_semaforo(
            "faltas_pct", 4), "amarelo")
        parametro.set_param("gz_clinica.semaforo", "{isto não é json")
        with self.assertLogs("odoo.addons.gz_clinica.models.painel_indicadores",
                             level="WARNING"):
            self.assertEqual(sem("faltas_pct", 4), "verde")

    # ══════════════════════════════════════════════════════════════════
    # Recepção (o dia) e faixa "Precisa de ação"
    # ══════════════════════════════════════════════════════════════════
    @freeze_time("2026-10-14 15:00:00")   # 12h de quarta em Brasília
    def test_recepcao_ve_o_dia(self):
        hoje, amanha = date(2026, 10, 14), date(2026, 10, 15)
        prof = self.prof_c
        # Agenda de hoje: confirmada, sem confirmação, chegou, cancelada.
        self._consulta(prof, _utc(hoje, 16), "agendada",
                       gz_confirmada="confirmada")
        self._consulta(prof, _utc(hoje, 17), "agendada")
        self._consulta(prof, _utc(hoje, 11.5), "sala_espera",
                       hora_checkin=datetime(2026, 10, 14, 14, 40))  # 11h40
        self._consulta(prof, _utc(hoje, 18), "cancelada")
        # Amanhã: uma sem confirmação, uma confirmada.
        self._consulta(prof, _utc(amanha, 9), "agendada")
        self._consulta(prof, _utc(amanha, 10), "agendada",
                       gz_confirmada="confirmada")
        # Faltas da semana: uma remarcada, outra não.
        falta = self._consulta(prof, _utc(hoje - timedelta(days=3), 9),
                               "falta")
        remarcada = self._consulta(prof, _utc(hoje - timedelta(days=2), 9),
                                   "falta")
        self._consulta(prof, _utc(amanha, 11), "agendada",
                       gz_remarcada_de_id=remarcada.id)
        # Retorno vencido.
        self._consulta(prof, _utc(hoje - timedelta(days=30), 9),
                       gz_retorno_previsto=hoje - timedelta(days=2))
        # Aniversariantes: ativo na semana (conta), ativo fora, nunca
        # atendido na semana (não conta).
        ativo = self.env["res.partner"].create({
            "name": "Aniversariante R1", "is_paciente": True,
            "data_nascimento": date(1990, 10, 16)})
        fora = self.env["res.partner"].create({
            "name": "Aniversário fora R1", "is_paciente": True,
            "data_nascimento": date(1990, 10, 25)})
        self.env["res.partner"].create({
            "name": "Nunca atendido R1", "is_paciente": True,
            "data_nascimento": date(1985, 10, 17)})
        for pessoa, dias in ((ativo, 20), (fora, 21)):
            self._consulta(prof, _utc(hoje - timedelta(days=dias), 15),
                           paciente=pessoa)
        # Solicitação do portal + autorização aguardando o convênio.
        convenio = self.env["res.partner"].create({
            "name": "Convênio R1", "is_company": True, "is_convenio": True})
        self.env["gz.clinica.solicitacao.cadastro"].sudo().create({
            "paciente_id": self.paciente.id,
            "solicitante_id": self.paciente.id, "tipo": "convenio"})
        self.env["gz.clinica.pre.autorizacao"].sudo().create({
            "paciente_id": self.paciente.id, "convenio_id": convenio.id,
            "estado": "solicitado"})

        cartoes = self._cartoes(self._painel(self.recepcao, "recepcao"))
        agenda = cartoes["agenda_hoje"]
        self.assertEqual(agenda["valor"], 3)
        self.assertIn("67% confirmadas", agenda["valor_texto"])
        self.assertEqual(agenda["semaforo"], "amarelo")
        self.assertEqual(cartoes["amanha_sem_confirmacao"]["valor"], 2)
        self.assertEqual(cartoes["amanha_sem_confirmacao"]["semaforo"],
                         "amarelo")
        agora = cartoes["na_clinica_agora"]
        self.assertEqual(agora["valor"], 1)
        self.assertIn("maior espera 20 min", agora["valor_texto"])
        self.assertEqual(agora["semaforo"], "amarelo")
        faltas = cartoes["faltas_sem_remarcar_7d"]
        self.assertEqual(faltas["valor"], 1)
        self.assertEqual(faltas["acao"]["domain"], [("id", "in", falta.ids)])
        self.assertEqual(cartoes["retornos_vencidos"]["valor"], 1)
        self.assertEqual(cartoes["aniversariantes_semana"]["valor"], 1)
        self.assertEqual(
            self.env["res.partner"].search(
                cartoes["aniversariantes_semana"]["acao"]["domain"]), ativo)
        self.assertEqual(cartoes["solicitacoes_pendentes"]["valor"], 2)

    def test_faixa_precisa_de_acao(self):
        consulta = self._consulta(
            self.prof_c, _utc(self.empresa_a._gz_hoje() - timedelta(days=1),
                              9))
        consulta.gz_registrar_avaliacao(2)
        cooperativa = self.env["res.partner"].create({
            "name": "Cooperativa R1", "is_company": True, "is_convenio": True})
        remessa = self.env["gz.clinica.convenio.remessa"].create({
            "cooperativa_id": cooperativa.id, "competencia": "2026-03"})
        self.env["gz.clinica.convenio.remessa.linha"].create({
            "remessa_id": remessa.id, "nome": "Fulano R1",
            "divergencia": "sem_cadastro"})

        gestao = {a["codigo"]: a for a in self._painel(
            self.gestor, "gestao")["acoes"]}
        recepcao = {a["codigo"]: a for a in self._painel(
            self.recepcao, "recepcao")["acoes"]}
        profissional = self._painel(self.medico_a, "profissional")["acoes"]
        self.assertEqual(gestao["detratores_sem_retorno"]["quantidade"], 1)
        self.assertEqual(gestao["remessa_divergencias"]["quantidade"], 1)
        self.assertIn("detratores_sem_retorno", recepcao)
        self.assertNotIn("remessa_divergencias", recepcao)
        self.assertEqual(profissional, [])
        for item in gestao.values():
            self.assertTrue(item["titulo"])
            self.assertGreater(item["quantidade"], 0)
            self.assertEqual(item["acao"]["type"], "ir.actions.act_window")
        consulta.action_gz_marcar_tratado()
        gestao = {a["codigo"] for a in self._painel(
            self.gestor, "gestao")["acoes"]}
        self.assertNotIn("detratores_sem_retorno", gestao)

    # ══════════════════════════════════════════════════════════════════
    # Contrato do arquivo
    # ══════════════════════════════════════════════════════════════════
    def test_painel_nao_eleva_privilegio(self):
        """Rubrica C6: os números saem do ambiente do usuário. O auditor
        procura por grep; este teste falha antes dele."""
        fonte = (Path(__file__).resolve().parent.parent / "models"
                 / "painel_indicadores.py").read_text(encoding="utf-8")
        self.assertNotIn("sudo", fonte)
        self.assertNotIn("su=True", fonte)


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_r1")
class TestPainelTela(HttpCase):
    """A ação cliente: menu, carregamento pelo navegador e pacote JS."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.partner_id.tz = FUSO
        cls.gestor = cls.env["res.users"].create({
            "name": "R1 gestor da tela", "login": "r1_tela_gestor",
            "password": "r1_tela_gestor", "tz": FUSO,
            "group_ids": [Command.set([
                cls.env.ref("base.group_user").id,
                cls.env.ref("gz_clinica.group_gestor").id])],
        })

    def test_menu_e_acao_cliente(self):
        acao = self.env.ref("gz_clinica.action_painel_clinica")
        menu = self.env.ref("gz_clinica.menu_painel_clinica")
        self.assertEqual(acao.tag, "gz_clinica.painel")
        self.assertEqual(menu.action, acao)
        self.assertEqual(menu.parent_id,
                         self.env.ref("gz_clinica.menu_clinica_root"))
        self.assertEqual(menu.sequence, 5)
        esperados = {self.env.ref("gz_clinica.%s" % g) for g in (
            "group_recepcao", "group_medico", "group_dentista",
            "group_gestor")} | {self.env.ref("base.group_system")}
        self.assertEqual(set(menu.group_ids), esperados)

    def test_abre_a_acao_e_chama_o_painel(self):
        """O caminho do navegador: a URL da ação, o carregamento da ação e
        o RPC do componente, na sessão do gestor."""
        self.authenticate("r1_tela_gestor", "r1_tela_gestor")
        resposta = self.url_open("/odoo/action-gz_clinica.action_painel_clinica")
        self.assertEqual(resposta.status_code, 200)
        acao = self.make_jsonrpc_request(
            "/web/action/load",
            {"action_id": "gz_clinica.action_painel_clinica"})
        self.assertEqual(acao["tag"], "gz_clinica.painel")
        dados = self.make_jsonrpc_request(
            "/web/dataset/call_kw/gz.clinica.indicadores/gz_painel", {
                "model": "gz.clinica.indicadores", "method": "gz_painel",
                "args": [], "kwargs": {"perfil": "gestao",
                                       "referencia": None}})
        self.assertEqual(dados["perfil"], "gestao")
        self.assertTrue(6 <= len(dados["cartoes"]) <= 8)

    def test_pacote_do_navegador_tem_o_painel(self):
        """O componente e o template entram no `web.assets_backend`, e o
        XML do template é válido (erro de XML vira `throw` no pacote)."""
        pacote = self.env["ir.qweb"]._get_asset_bundle("web.assets_backend")
        urls = [asset.url for asset in pacote.javascripts]
        self.assertTrue(any(u.endswith("gz_clinica/static/src/painel/painel.js")
                            for u in urls))
        modelos = pacote.generate_xml_bundle()
        self.assertIn('registerTemplate("gz_clinica.Painel"', modelos)
        self.assertNotIn("throw new Error", modelos)
        js = next(a for a in pacote.javascripts
                  if a.url.endswith("gz_clinica/static/src/painel/painel.js"))
        self.assertIn('add("gz_clinica.painel"', js.content)

    def test_tela_renderiza_os_cartoes(self):
        """No navegador de verdade (pula sem Chrome): a ação monta os
        cartões. Roda no Docker local, onde há Chrome."""
        codigo = """
            const limite = Date.now() + 20000;
            (function esperar() {
                if (document.querySelector('.o_gz_painel_clinica .o_gz_painel_cartao')) {
                    console.log('test successful');
                } else if (Date.now() > limite) {
                    console.error('O painel não renderizou os cartões');
                } else {
                    setTimeout(esperar, 200);
                }
            })();
        """
        self.browser_js("/odoo/action-gz_clinica.action_painel_clinica",
                        codigo, "odoo.isReady === true",
                        login="r1_tela_gestor", timeout=60)

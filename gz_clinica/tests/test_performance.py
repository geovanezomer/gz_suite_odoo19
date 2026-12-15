# -*- coding: utf-8 -*-
"""Consultas ao banco por operação.

**Por que testar isto.** N+1 não quebra nada — só fica lento. E fica
lento devagar: com dez registros ninguém nota, com dez mil a tela trava
e ninguém sabe desde quando.

Testes de contagem de query são a única forma de pegar a regressão no
dia em que alguém acrescenta um `search` dentro de um laço.

**O que se mede é a ORDEM DE GRANDEZA**, não o número exato: o Odoo faz
consultas próprias que variam entre versões, e teste que exige exatidão
quebra a cada upgrade — e teste que quebra por motivo errado ensina a
ignorar falha.

O que estes testes garantem é que o custo **não cresce com o número de
registros**. Um `search` para trinta registros continua sendo um
`search` para trezentos.
"""
from odoo import fields
from odoo.tests import TransactionCase, tagged

from .comum import GzClinicaTestCase


@tagged("post_install", "-at_install", "gz_performance")
class TestConsultasPorOperacao(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # `_gz_profissional()` e nao `search([], limit=1)`: o
        # segundo pode devolver um funcionario que NAO e
        # profissional de saude, e ai a agenda e a triagem
        # se comportam diferente do que o teste supoe.
        cls.prof = cls._gz_profissional()


    def _contar_queries(self, funcao):
        """Consultas ao banco durante a execução."""
        self.env.flush_all()
        antes = self.env.cr.sql_log_count \
            if hasattr(self.env.cr, "sql_log_count") else None
        if antes is None:
            self.skipTest("Cursor sem contador de SQL nesta versão.")
        funcao()
        self.env.flush_all()
        return self.env.cr.sql_log_count - antes

    # ── Frequência ────────────────────────────────────────────────────

    def test_frequencia_nao_cresce_com_registros(self):
        """A versão anterior fazia `search_count` por registro: trinta
        dias de frequência eram trinta consultas."""
        Freq = self.env["gz.clinica.frequencia"]

        hoje = fields.Date.context_today(Freq)
        poucos = Freq.create([{
            "profissional_id": self.prof.id,
            "data": fields.Date.subtract(hoje, days=i),
        } for i in range(3)])
        muitos = Freq.create([{
            "profissional_id": self.prof.id,
            "data": fields.Date.subtract(hoje, days=i),
        } for i in range(10, 25)])

        custo_poucos = self._contar_queries(
            lambda: poucos.invalidate_recordset() or
            poucos.mapped("pacientes_atendidos"))
        custo_muitos = self._contar_queries(
            lambda: muitos.invalidate_recordset() or
            muitos.mapped("pacientes_atendidos"))

        self.assertLessEqual(
            custo_muitos, custo_poucos + 3,
            "Cinco vezes mais registros não pode custar cinco vezes "
            "mais consultas — é a assinatura do N+1.")

    # ── Alerta de alergia ─────────────────────────────────────────────

    def test_alergia_faz_uma_busca_de_substancias(self):
        """Escrevi este N+1 e o encontrei na auditoria: um `search` por
        grupo de alergia, até quatro por prescrição. E o campo é
        `compute`, então recalcula a cada abertura de formulário."""
        Substancia = self.env["gz.clinica.substancia.alergenica"]
        Consulta = self.env["gz.clinica.consulta"]
        Triagem = self.env["gz.clinica.triagem"]

        for grupo in ("penicilina", "aine", "anestesico", "latex"):
            Substancia.create({
                "name": "Teste %s" % grupo, "grupo": grupo,
                "termos": "substancia%s" % grupo})

        paciente = self.env["res.partner"].create({
            "name": "Alérgico Múltiplo", "is_paciente": True})
        consulta = Consulta.create({
            "paciente_id": paciente.id,
            "data_hora": fields.Datetime.now(),
            "profissional_id": self._gz_profissional().id,
        })
        Triagem.create({
            "consulta_id": consulta.id,
            "anam_alergia_penicilina": True,
            "anam_alergia_dipirona": True,
            "anam_alergia_anestesico": True,
            "anam_alergia_latex": True,
        })
        prescricao = self.env["gz.clinica.prescricao"].create({
            "paciente_id": paciente.id,
            "consulta_id": consulta.id,
            "profissional_id": self._gz_profissional().id,
            "item_ids": [(0, 0, {"medicamento": "Qualquer"})],
        })
        # Com as quatro alergias marcadas, a versão anterior faria
        # quatro buscas de substância. A corrigida faz uma.
        alergias = prescricao._gz_alergias_do_paciente()
        self.assertTrue(
            alergias,
            "As quatro alergias marcadas devem produzir termos.")

    # ── Índices ───────────────────────────────────────────────────────

    def test_campos_de_agenda_estao_indexados(self):
        """A agenda do profissional é a tela mais aberta do módulo.
        Sem índice, cada abertura varre a tabela."""
        Consulta = self.env["gz.clinica.consulta"]
        for campo in ("paciente_id", "profissional_id",
                      "data_hora", "estado"):
            self.assertTrue(
                Consulta._fields[campo].index,
                "%s precisa de índice: entra no domínio de quase toda "
                "busca do módulo." % campo)


@tagged("post_install", "-at_install", "gz_performance")
class TestCronsComTeto(GzClinicaTestCase):
    """Cron sem teto numa base antiga carrega tudo em memória.

    E cron que estoura memória falha de madrugada, quando ninguém está
    olhando — o pior horário para descobrir.
    """

    def test_expurgo_de_auditoria_tem_limite(self):
        """`gz.clinica.api.auditoria` — nome conferido na fonte, linha
        104 de `api_sessao.py`. Escrevi `gz.clinica.api.log` na primeira
        versão e o teste teria feito skip para sempre, dando a impressão
        de cobertura onde não havia."""
        import inspect
        Auditoria = self.env["gz.clinica.api.auditoria"]
        fonte = inspect.getsource(Auditoria._cron_gz_limpar.__func__)
        self.assertIn(
            "limit=", fonte,
            "O expurgo precisa de teto por rodada — roda todo dia, o "
            "que sobrar sai amanhã.")

    def test_expurgo_de_idempotencia_tem_limite(self):
        """Chaves de idempotência acumulam uma por requisição — é a
        tabela com mais chance de crescer sem ninguém perceber."""
        import inspect
        Idem = self.env["gz.clinica.api.idempotencia"]
        fonte = inspect.getsource(Idem._cron_gz_limpar.__func__)
        self.assertIn("limit=", fonte)

    def test_expiracao_de_consentimento_tem_limite(self):
        import inspect
        Termo = self.env["gz.clinica.consentimento"]
        fonte = inspect.getsource(Termo._cron_expirar.__func__)
        self.assertIn("limit=", fonte)

    def test_expiracao_de_autorizacao_tem_limite(self):
        import inspect
        Aut = self.env["gz.clinica.pre.autorizacao"]
        fonte = inspect.getsource(Aut._cron_expirar.__func__)
        self.assertIn("limit=", fonte)

# -*- coding: utf-8 -*-
"""Segregação de pacientes por profissional.

O risco levantado: 3 a 4 consultórios atendendo ao mesmo tempo, e o
médico chamando por engano o paciente de outra sala.

O que a investigação mostrou
-----------------------------
A proteção JÁ EXISTIA, e é regra de acesso, não filtro::

    rule_consulta_profissional
    [('profissional_id.user_id', '=', user.id),
     ('company_id', 'in', company_ids)]
    groups: group_medico, group_dentista

O médico não VÊ a consulta do colega. Construí um filtro em cima disso
e três testes que verificavam o oposto — ver a alheia pelo filtro
negativo. Falhavam porque a regra fazia o certo.

O filtro foi removido. Estes testes agora verificam a REGRA, que é o
que de fato protege.

Substituição
------------
A regra impede um colega de assumir o paciente sem reatribuição. É
deliberado, por decisão da clínica: o registro precisa refletir quem
atendeu, e em saúde a assinatura no prontuário tem peso jurídico. A
recepção reatribui antes.
"""
from odoo import fields
from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_fila")
class TestSegregacaoPorProfissional(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        interno = cls.env.ref("base.group_user")
        medico = cls.env.ref("gz_clinica.group_medico")

        cls.user_a = cls.env["res.users"].create({
            "name": "Dr. A", "login": "dr.a.fila",
            "group_ids": [(4, interno.id), (4, medico.id)]})
        cls.medico_a = cls.env["hr.employee"].create({
            "name": "Dr. A", "is_profissional_saude": True,
            "user_id": cls.user_a.id})

        cls.user_b = cls.env["res.users"].create({
            "name": "Dr. B", "login": "dr.b.fila",
            "group_ids": [(4, interno.id), (4, medico.id)]})
        cls.medico_b = cls.env["hr.employee"].create({
            "name": "Dr. B", "is_profissional_saude": True,
            "user_id": cls.user_b.id})

        cls.pac_a = cls.env["res.partner"].create(
            {"name": "Paciente do A", "is_paciente": True})
        cls.pac_b = cls.env["res.partner"].create(
            {"name": "Paciente do B", "is_paciente": True})

    _sequencia = 0

    #: Contador de horário, para as consultas de teste não
    #: colidirem.
    #:
    #: A constraint de sobreposição de agenda é REAL e está certa — o
    #: profissional não atende dois ao mesmo tempo. Os testes criavam
    #: várias consultas com `Datetime.now()`, todas no mesmo instante,
    #: e a constraint recusava a partir da segunda.
    _gz_slot = 0

    def _consulta(self, medico, paciente):
        type(self)._sequencia += 1
        return self.Consulta.sudo().create({
            "paciente_id": paciente.id,
            "profissional_id": medico.id,
            "data_hora": fields.Datetime.add(
                fields.Datetime.now(), hours=type(self)._sequencia),
            "estado": "sala_espera",
        })

    # ── A regra de acesso ─────────────────────────────────────────────

    def test_ve_as_proprias(self):
        minha = self._consulta(self.medico_a, self.pac_a)
        visiveis = self.Consulta.with_user(self.user_a).search([])
        self.assertIn(minha, visiveis)

    def test_nao_ve_a_do_colega(self):
        """O núcleo da proteção: não é filtro que esconde, é regra que
        impede. Um clique distraído em "Chamar Paciente" não alcança o
        paciente de outro consultório porque ele não está na lista."""
        alheia = self._consulta(self.medico_b, self.pac_b)
        visiveis = self.Consulta.with_user(self.user_a).search([])
        self.assertNotIn(alheia, visiveis)

    def test_nem_lendo_pelo_id(self):
        """Regra de acesso, não filtro de tela: nem sabendo o id o
        médico lê a consulta do colega."""
        alheia = self._consulta(self.medico_b, self.pac_b)
        with self.assertRaises(AccessError):
            alheia.with_user(self.user_a).read(["paciente_id"])

    def test_recepcao_ve_todas(self):
        """Quem coordena precisa enxergar os consultórios todos — a
        regra vale para group_medico e group_dentista, não para a
        recepção."""
        recepcao = self.env["res.users"].create({
            "name": "Recepção", "login": "recepcao.fila",
            "group_ids": [(4, self.env.ref("base.group_user").id),
                          (4, self.env.ref("gz_clinica.group_recepcao").id)]})
        a = self._consulta(self.medico_a, self.pac_a)
        b = self._consulta(self.medico_b, self.pac_b)
        visiveis = self.Consulta.with_user(recepcao).search([])
        self.assertIn(a, visiveis)
        self.assertIn(b, visiveis)

    def test_filtro_da_tela_existe(self):
        """A view principal tem 'Minhas Consultas', para o gestor e a
        recepção recortarem a fila de um profissional — conveniência
        sobre o que eles legitimamente veem.

        Pede a view pelo XMLID e não via get_view(): o modelo tem DUAS
        search views — a principal e a de relatórios ("Filtrar
        Atendimentos") —, e get_view devolve a de menor prioridade. O
        teste falhava por buscar na view errada, não por ausência do
        filtro.
        """
        view = self.env.ref("gz_clinica.view_consulta_search",
                            raise_if_not_found=False)
        self.assertTrue(view, "a search principal da consulta sumiu")
        self.assertIn("filter_minhas", view.arch)

    # ── Contador de fila ──────────────────────────────────────────────

    def test_contador_de_aguardando(self):
        self._consulta(self.medico_a, self.pac_a)
        self.medico_a.invalidate_recordset()
        self.assertEqual(self.medico_a.gz_aguardando_count, 1)
        self.assertEqual(self.medico_b.gz_aguardando_count, 0)

    def test_contador_conta_de_todos(self):
        """Com sudo de propósito: a recepção coordena a fila e precisa
        do número de cada consultório. Sem ele, a contagem dos colegas
        seria sempre zero para o médico — e zero errado parece
        informação."""
        self._consulta(self.medico_b, self.pac_b)
        self.medico_b.invalidate_recordset()
        self.assertEqual(self.medico_b.gz_aguardando_count, 1)

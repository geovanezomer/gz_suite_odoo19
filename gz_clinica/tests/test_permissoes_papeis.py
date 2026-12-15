# -*- coding: utf-8 -*-
"""Permissões por papel: papéis que se acumulam (tarefa T11, Q5/D16).

Rodar: --test-tags gz_up_t11

Por que existe
--------------
Regras de acesso de GRUPO se somam (OU) e as GLOBAIS se multiplicam (E)
(`odoo/addons/base/models/ir_rule.py`, `_compute_domain`): de cada regra
de grupo que o usuário tem sai um domínio, e eles entram em OU; grupo
SEM regra não acrescenta nada ao OU.

Na consulta, `rule_consulta_profissional` ("só as próprias") vale para
médico e dentista, e a recepção e a enfermagem não tinham regra. Quem
era médico E recepção — caso comum em clínica pequena, e o "papéis
paralelos" de `security.xml` diz que pode — ficava só com o OU de uma
regra: via as próprias consultas e não conseguia coordenar a agenda.

A correção é `rule_consulta_equipe` `[(1, '=', 1)]` para recepção e
enfermagem. A regra global de empresa continua cortando por filial, e
quem é SÓ profissional continua vendo só as próprias.

Os testes de acesso usam DUAS empresas (§4.0-5 da decisão): sem a
segunda, `[(1, '=', 1)]` passaria mesmo se furasse a filial.
"""
from datetime import date, datetime

from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Command
from odoo.tests import TransactionCase, tagged
from odoo.tools.safe_eval import safe_eval


FUSO = "America/Sao_Paulo"


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t11")
class TestPermissoesPapeis(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Consulta = cls.env["gz.clinica.consulta"]
        cls.Ausencia = cls.env["gz.clinica.profissional.ausencia"]

        cls.empresa_a = cls.env.company
        cls.empresa_b = cls.env["res.company"].create(
            {"name": "Filial B (T11)"})
        for empresa in cls.empresa_a | cls.empresa_b:
            empresa.partner_id.tz = FUSO
            # Sem a grade semanal ligada: o assunto aqui é quem vê, não
            # a disponibilidade do profissional.
            empresa.gz_validar_agenda_profissional = False

        cls.tipo_medica = cls.env["gz.clinica.tipo.consulta"].create(
            {"name": "Consulta T11", "tipo": "medica"})

        cls.medico_recepcao = cls._usuario(
            "medrec", "group_medico", "group_recepcao")
        cls.medico_enfermagem = cls._usuario(
            "medenf", "group_medico", "group_enfermagem")
        cls.medico_so = cls._usuario("medso", "group_medico")
        cls.dentista_so = cls._usuario("dentso", "group_dentista")
        cls.recepcao = cls._usuario("recep", "group_recepcao")
        cls.recepcao_ab = cls._usuario(
            "recepab", "group_recepcao",
            empresas=cls.empresa_a | cls.empresa_b)
        cls.colega_user = cls._usuario("colega", "group_medico")

        cls.prof_medrec = cls._profissional(
            "Dra. Médica e Recepção", cls.medico_recepcao)
        cls.prof_medso = cls._profissional("Dr. Só Médico", cls.medico_so)
        cls.prof_dentso = cls._profissional(
            "Dra. Só Dentista", cls.dentista_so, tipo="dentista")
        cls.prof_colega = cls._profissional("Dr. Colega", cls.colega_user)
        cls.prof_b = cls._profissional(
            "Dr. Filial B", None, empresa=cls.empresa_b)

        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Permissões T11", "is_paciente": True})

    @classmethod
    def _usuario(cls, login, *grupos, empresas=None):
        empresas = empresas or cls.empresa_a
        return cls.env["res.users"].create({
            "name": "T11 %s" % login,
            "login": "t11_%s" % login,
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

    def _consulta(self, profissional, quando, empresa=None, **extra):
        """Consulta futura (datas fixas em 2030: nada de "agora", que
        colidiria com a trava de passado e com a sobreposição)."""
        empresa = empresa or self.empresa_a
        vals = {
            "paciente_id": self.paciente.id,
            "profissional_id": profissional.id,
            "tipo_consulta_id": self.tipo_medica.id,
            "data_hora": quando,
            "company_id": empresa.id,
        }
        vals.update(extra)
        return self.Consulta.sudo().with_company(empresa).create(vals)

    # ── A regra nova ──────────────────────────────────────────────────

    def test_regra_da_equipe_e_de_grupo_para_recepcao_e_enfermagem(self):
        """Regra de GRUPO (soma ao "só as próprias" de quem acumula
        papéis), não global (que liberaria a todos e furaria o médico
        que é só médico)."""
        regra = self.env.ref("gz_clinica.rule_consulta_equipe")
        self.assertFalse(regra["global"])
        self.assertEqual(regra.model_id.model, "gz.clinica.consulta")
        self.assertEqual(
            regra.groups,
            self.env.ref("gz_clinica.group_recepcao")
            | self.env.ref("gz_clinica.group_enfermagem"))
        self.assertEqual(safe_eval(regra.domain_force), [(1, "=", 1)])
        self.assertTrue(regra.perm_read and regra.perm_write
                        and regra.perm_create and regra.perm_unlink)

    # ── Vermelho 2: quem acumula papel enxerga a equipe ───────────────

    def test_medico_que_e_recepcao_le_consulta_de_outro_profissional(self):
        alheia = self._consulta(self.prof_colega, datetime(2030, 4, 2, 13))
        propria = self._consulta(self.prof_medrec, datetime(2030, 4, 2, 14))
        visiveis = self.Consulta.with_user(self.medico_recepcao).search(
            [("id", "in", (alheia | propria).ids)])
        self.assertEqual(visiveis, alheia | propria)
        lido = alheia.with_user(self.medico_recepcao).read(["data_hora"])
        self.assertEqual(lido[0]["id"], alheia.id)

    def test_medico_que_e_enfermagem_le_consulta_de_outro_profissional(self):
        """A enfermagem faz a triagem de qualquer consultório: quem é
        médico e enfermeiro precisa da mesma visão."""
        alheia = self._consulta(self.prof_colega, datetime(2030, 4, 2, 15))
        self.assertIn(
            alheia,
            self.Consulta.with_user(self.medico_enfermagem).search([]))
        alheia.with_user(self.medico_enfermagem).read(["paciente_id"])

    # ── O que não pode abrir ──────────────────────────────────────────

    def test_medico_so_medico_continua_vendo_so_as_proprias(self):
        propria = self._consulta(self.prof_medso, datetime(2030, 4, 3, 13))
        alheia = self._consulta(self.prof_colega, datetime(2030, 4, 3, 14))
        visiveis = self.Consulta.with_user(self.medico_so).search(
            [("id", "in", (alheia | propria).ids)])
        self.assertEqual(visiveis, propria)
        with self.assertRaises(AccessError):
            alheia.with_user(self.medico_so).read(["paciente_id"])

    def test_dentista_so_dentista_continua_vendo_so_as_proprias(self):
        propria = self._consulta(self.prof_dentso, datetime(2030, 4, 3, 15))
        alheia = self._consulta(self.prof_colega, datetime(2030, 4, 3, 16))
        visiveis = self.Consulta.with_user(self.dentista_so).search(
            [("id", "in", (alheia | propria).ids)])
        self.assertEqual(visiveis, propria)
        with self.assertRaises(AccessError):
            alheia.with_user(self.dentista_so).read(["paciente_id"])

    def test_regra_global_de_empresa_continua_cortando_a_equipe(self):
        """`[(1, '=', 1)]` é da regra de GRUPO; a global de empresa entra
        em E e continua valendo para quem acumula papéis."""
        em_a = self._consulta(self.prof_colega, datetime(2030, 4, 4, 13))
        em_b = self._consulta(
            self.prof_b, datetime(2030, 4, 4, 13), empresa=self.empresa_b)
        ambas = em_a | em_b
        visiveis = self.Consulta.with_user(self.medico_recepcao).search(
            [("id", "in", ambas.ids)])
        self.assertEqual(visiveis, em_a)
        with self.assertRaises(AccessError):
            em_b.with_user(self.medico_recepcao).read(["paciente_id"])

    def test_empresa_desmarcada_no_seletor_some_da_lista(self):
        """Quem tem as duas filiais vê o que está marcado no seletor —
        "lista vazia" quase sempre é empresa desmarcada."""
        em_a = self._consulta(self.prof_colega, datetime(2030, 4, 5, 13))
        em_b = self._consulta(
            self.prof_b, datetime(2030, 4, 5, 13), empresa=self.empresa_b)
        ambas = em_a | em_b
        Recep = self.Consulta.with_user(self.recepcao_ab)
        so_a = Recep.with_context(
            allowed_company_ids=self.empresa_a.ids).search(
            [("id", "in", ambas.ids)])
        self.assertEqual(so_a, em_a)
        as_duas = Recep.with_context(
            allowed_company_ids=(self.empresa_a | self.empresa_b).ids
        ).search([("id", "in", ambas.ids)])
        self.assertEqual(as_duas, ambas)

    # ── Vermelho 3: a recepção registra a ausência (D16) ──────────────
    #
    # A ACL (criar e editar, sem excluir) veio na onda 0; estes testes
    # provam o FLUXO: "não vou amanhã" registrado pela recepção tira o
    # profissional da agenda e lista quem precisa ser avisado.

    def _ferias(self, usuario, profissional, inicio, fim):
        return self.Ausencia.with_user(usuario).create({
            "profissional_id": profissional.id,
            "motivo": "ferias",
            "dia_inteiro": True,
            "data_inicio": inicio,
            "data_fim": fim,
        })

    def test_recepcao_registra_ausencia_e_a_agenda_respeita(self):
        marcada = self._consulta(
            self.prof_colega, datetime(2030, 3, 15, 13), estado="agendada")
        ausencia = self._ferias(
            self.recepcao, self.prof_colega,
            date(2030, 3, 14), date(2030, 3, 15))

        # Quem precisa ser avisado aparece, com a nota no histórico.
        self.assertIn(marcada, ausencia.consulta_afetada_ids)
        self.assertTrue(marcada.message_ids.filtered(
            lambda m: "Remarcar" in (m.body or "")))

        # Marcar dentro da ausência é recusado, inclusive pela recepção.
        with self.assertRaisesRegex(ValidationError, "indisponível"):
            self.Consulta.with_user(self.recepcao).create({
                "paciente_id": self.paciente.id,
                "profissional_id": self.prof_colega.id,
                "tipo_consulta_id": self.tipo_medica.id,
                "data_hora": datetime(2030, 3, 14, 14),
            })

        # Edita: o profissional avisou que volta um dia depois.
        ausencia.write({"data_fim": date(2030, 3, 16)})
        self.assertEqual(ausencia.sudo().data_fim, date(2030, 3, 16))
        with self.assertRaisesRegex(ValidationError, "indisponível"):
            self._consulta(self.prof_colega, datetime(2030, 3, 16, 14))

        # Excluir continua com o gestor (D16: cria e edita, sem excluir).
        with self.assertRaises(AccessError):
            ausencia.unlink()

    def test_medico_recepcao_registra_ausencia_do_colega_e_ve_quem_avisar(self):
        """O efeito da regra no fluxo: sem enxergar a agenda do colega,
        a ausência registrada por quem é médico e recepção saía sem a
        lista de consultas a remarcar — e ninguém avisava o paciente."""
        marcada = self._consulta(
            self.prof_colega, datetime(2030, 3, 20, 13), estado="agendada")
        ausencia = self._ferias(
            self.medico_recepcao, self.prof_colega,
            date(2030, 3, 20), date(2030, 3, 20))
        self.assertIn(marcada, ausencia.consulta_afetada_ids)
        self.assertTrue(marcada.message_ids.filtered(
            lambda m: "Remarcar" in (m.body or "")))

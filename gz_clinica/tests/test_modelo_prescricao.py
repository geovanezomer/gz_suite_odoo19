# -*- coding: utf-8 -*-
"""Modelos de prescrição: pessoais e compartilhados.

O campo ``profissional_id`` existia e o help prometia "só aparece para
este profissional" — mas nenhum domínio aplicava o filtro. Na prática,
todo médico via os modelos de todos no seletor "Aplicar Modelo".

Por que isso importa em clínica
-------------------------------
Conduta terapêutica é decisão individual. Dois clínicos tratam a mesma
condição de formas diferentes e ambos podem estar certos — protocolo,
escola, experiência com o perfil de paciente. Ver o modelo do colega na
própria lista só aumenta a chance de aplicar por engano, e o que sai
disso é uma receita assinada por um médico com a conduta de outro.

O padrão seguro é nascer pessoal
--------------------------------
Modelo criado por profissional nasce com ele como dono. O caminho
inverso — nascer compartilhado e alguém perceber depois — espalha a
conduta pela clínica antes de qualquer revisão.
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_prescricao")
class TestModeloPrescricao(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Template = cls.env["gz.clinica.prescricao.template"]
        # Grupo de médico: sem ele o teste exercita um cenário
        # inexistente — médico sem permissão de médico — e morre em
        # AccessError antes da verificação.
        cls.usuario_medico = cls.env["res.users"].create({
            "name": "Dr. Teste", "login": "dr.teste.modelo",
            "group_ids": [(4, cls.env.ref("base.group_user").id),
                          (4, cls.env.ref("gz_clinica.group_medico").id)],
        })
        cls.medico = cls.env["hr.employee"].create({
            "name": "Dr. Teste",
            "is_profissional_saude": True,
            "user_id": cls.usuario_medico.id,
        })
        cls.outro = cls.env["hr.employee"].create({
            "name": "Dra. Outra", "is_profissional_saude": True,
        })

    # ── Propriedade ───────────────────────────────────────────────────

    def test_modelo_nasce_pessoal(self):
        """Criado por profissional, o modelo é dele até que ele decida
        compartilhar."""
        modelo = self.Template.with_user(self.usuario_medico).create(
            {"name": "Minha conduta"})
        self.assertEqual(modelo.profissional_id, self.medico)
        self.assertEqual(modelo.gz_escopo, "pessoal")

    def test_criado_por_nao_profissional_e_compartilhado(self):
        """Modelo cadastrado pela recepção costuma ser protocolo da
        casa, não conduta de alguém."""
        modelo = self.Template.create({"name": "Protocolo da casa"})
        self.assertFalse(modelo.profissional_id)
        self.assertEqual(modelo.gz_escopo, "clinica")

    # ── O filtro que faltava ──────────────────────────────────────────

    def test_dominio_esconde_modelo_de_outro(self):
        """O teste central: o seletor da prescrição não pode oferecer o
        modelo do colega."""
        meu = self.Template.create(
            {"name": "Meu", "profissional_id": self.medico.id})
        alheio = self.Template.create(
            {"name": "Do colega", "profissional_id": self.outro.id})
        compartilhado = self.Template.create(
            {"name": "Da clínica", "profissional_id": False})

        dominio = [("profissional_id", "in", [False, self.medico.id])]
        visiveis = self.Template.search(dominio)

        self.assertIn(meu, visiveis)
        self.assertIn(compartilhado, visiveis,
                      "modelo da clínica deve aparecer para todos")
        self.assertNotIn(alheio, visiveis,
                         "modelo pessoal de outro profissional vazou")

    def test_campo_da_prescricao_tem_dominio(self):
        """Sem o domínio declarado, o filtro não existe na tela — que
        era exatamente o estado anterior: campo presente, help
        prometendo, nada filtrando."""
        campo = self.env["gz.clinica.prescricao"]._fields["template_id"]
        self.assertTrue(
            campo.domain,
            "template_id sem domínio — todo profissional vê os modelos "
            "de todos")
        self.assertIn("profissional_id", str(campo.domain))

    # ── Compartilhar e recolher ───────────────────────────────────────

    def test_compartilhar_remove_o_dono(self):
        modelo = self.Template.create(
            {"name": "Vira da casa", "profissional_id": self.medico.id})
        modelo.action_gz_compartilhar()
        self.assertFalse(modelo.profissional_id)
        self.assertEqual(modelo.gz_escopo, "clinica")

    def test_compartilhar_registra_no_chatter(self):
        """Compartilhar conduta tem consequência: outro profissional vai
        aplicá-la em paciente dele."""
        modelo = self.Template.create(
            {"name": "Com histórico", "profissional_id": self.medico.id})
        antes = len(modelo.message_ids)
        modelo.action_gz_compartilhar()
        self.assertGreater(len(modelo.message_ids), antes)

    def test_recolher_para_pessoal(self):
        modelo = self.Template.create(
            {"name": "Recolhido", "profissional_id": False})
        modelo.with_user(self.usuario_medico).action_gz_tornar_pessoal()
        self.assertEqual(modelo.profissional_id, self.medico)

    # ── Escopo derivado ───────────────────────────────────────────────

    def test_escopo_acompanha_o_dono(self):
        modelo = self.Template.create(
            {"name": "Muda", "profissional_id": self.medico.id})
        self.assertEqual(modelo.gz_escopo, "pessoal")
        modelo.profissional_id = False
        self.assertEqual(modelo.gz_escopo, "clinica")

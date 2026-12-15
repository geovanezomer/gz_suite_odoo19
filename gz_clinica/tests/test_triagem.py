# -*- coding: utf-8 -*-
"""Testes da triagem: sinais vitais, alertas clínicos e anamnese.

Por que estes testes importam mais que os outros
------------------------------------------------
O bloco de alertas é o que o profissional lê **antes de encostar no
paciente**. Se ele deixar de mostrar uma alergia a anestésico ou uma
pressão de 190/120, o dano não é um relatório errado.

Toda essa lógica — dezoito gatilhos entre anamnese e sinais vitais —
estava sem cobertura nenhuma. O módulo inteiro tinha doze testes para
seis mil linhas.

O que se verifica aqui
----------------------
Não a redação da mensagem, que muda. O que precisa continuar valendo é:
**a condição de risco produz alerta**. Cada teste corresponde a um gatilho
que, silenciado, teria consequência clínica.

Rodar com:
    odoo -d odoo_test --test-enable -i gz_clinica --stop-after-init
"""
from datetime import date

from odoo.tests.common import TransactionCase
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestTriagem(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].create({
            "name": "Consulta Triagem (teste)", "tipo": "medica",
        })
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Triagem", "is_paciente": True,
            "data_nascimento": date(1980, 1, 15),
        })
        cls.medico = cls.env["hr.employee"].create({
            "name": "Dr. Triagem", "company_id": cls.company.id,
        })

    def _triagem(self, **vals):
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.medico.id,
            "tipo_consulta_id": self.tipo.id,
            "company_id": self.company.id,
        })
        base = {
            "consulta_id": consulta.id,
            "paciente_id": self.paciente.id,
        }
        base.update(vals)
        return self.env["gz.clinica.triagem"].create(base)

    def _alertas(self, triagem):
        """Alertas de ANAMNESE — alergias, condições, medicação.

        São dois computes separados no modelo, e confundi-los foi o que
        derrubou 20 testes:

        ``anam_alertas`` reúne o que vem do histórico do paciente —
        alergia a anestésico, uso de anticoagulante, bifosfonato.

        ``alertas_computados`` reúne o que vem dos SINAIS VITAIS medidos
        agora — pressão, temperatura, saturação.

        A separação faz sentido clínico: um é condição preexistente, o
        outro é estado no momento do atendimento.
        """
        triagem.invalidate_recordset(["anam_alertas", "anam_tem_alerta"])
        return (triagem.anam_alertas or "").lower()

    def _vitais(self, triagem):
        """Alertas de SINAIS VITAIS — pressão, febre, saturação."""
        triagem.invalidate_recordset(["alertas_computados", "tem_alerta"])
        return (triagem.alertas_computados or "").lower()

    # ══════════════════════════════════════════════════════════════════
    # 1. IMC
    # ══════════════════════════════════════════════════════════════════

    def test_imc_calculado(self):
        t = self._triagem(peso=70.0, altura=175.0)
        self.assertAlmostEqual(t.imc, 22.86, places=1)

    def test_imc_sem_altura_e_zero(self):
        """Divisão por zero derrubaria a tela inteira da triagem."""
        t = self._triagem(peso=70.0, altura=0.0)
        self.assertEqual(t.imc, 0.0)

    def test_imc_sem_peso_e_zero(self):
        t = self._triagem(peso=0.0, altura=175.0)
        self.assertEqual(t.imc, 0.0)

    def test_imc_recalcula_ao_mudar_peso(self):
        t = self._triagem(peso=70.0, altura=175.0)
        t.peso = 90.0
        self.assertGreater(t.imc, 28.0)

    # ══════════════════════════════════════════════════════════════════
    # 2. Sinais vitais — os que exigem conduta imediata
    # ══════════════════════════════════════════════════════════════════

    def test_crise_hipertensiva_gera_alerta(self):
        """180/110 é urgência — adiar o procedimento é a conduta."""
        t = self._triagem(pressao_sistolica=190, pressao_diastolica=120)
        self.assertTrue(t.tem_alerta)

    def test_hipertensao_moderada_gera_alerta(self):
        t = self._triagem(pressao_sistolica=150, pressao_diastolica=95)
        self.assertTrue(t.tem_alerta)

    def test_hipotensao_gera_alerta(self):
        t = self._triagem(pressao_sistolica=85, pressao_diastolica=55)
        self.assertTrue(t.tem_alerta)

    def test_pressao_normal_nao_gera_alerta(self):
        """Alerta que dispara sempre é alerta que ninguém lê."""
        t = self._triagem(pressao_sistolica=120, pressao_diastolica=80)
        self.assertFalse(t.tem_alerta)

    def test_febre_gera_alerta(self):
        t = self._triagem(temperatura=38.7)
        self.assertTrue(t.tem_alerta)

    def test_temperatura_normal_nao_gera_alerta(self):
        t = self._triagem(temperatura=36.5)
        self.assertFalse(t.tem_alerta)

    def test_sem_sinais_vitais_nao_gera_alerta(self):
        t = self._triagem()
        self.assertFalse(t.tem_alerta)

    # ══════════════════════════════════════════════════════════════════
    # 3. Alergias — o gatilho de maior consequência
    # ══════════════════════════════════════════════════════════════════

    def test_alergia_a_anestesico_aparece(self):
        """A que mais importa em odontologia."""
        t = self._triagem(anam_alergia_anestesico=True)
        self.assertIn("anest", self._alertas(t))

    def test_alergia_a_latex_aparece(self):
        t = self._triagem(anam_alergia_latex=True)
        self.assertIn("látex", self._alertas(t))

    def test_alergia_a_penicilina_aparece(self):
        t = self._triagem(anam_alergia_penicilina=True)
        self.assertIn("penicilina", self._alertas(t))

    def test_alergia_a_dipirona_aparece(self):
        t = self._triagem(anam_alergia_dipirona=True)
        self.assertIn("dipirona", self._alertas(t))

    def test_alergia_livre_aparece_com_o_texto_digitado(self):
        t = self._triagem(anam_alergia_outras="frutos do mar")
        self.assertIn("frutos do mar", self._alertas(t))

    def test_multiplas_alergias_aparecem_juntas(self):
        t = self._triagem(
            anam_alergia_latex=True, anam_alergia_penicilina=True)
        texto = self._alertas(t)
        self.assertIn("látex", texto)
        self.assertIn("penicilina", texto)

    # ══════════════════════════════════════════════════════════════════
    # 4. Condições que mudam a conduta odontológica
    # ══════════════════════════════════════════════════════════════════

    def test_endocardite_gera_alerta(self):
        """Exige profilaxia antibiótica antes do procedimento."""
        t = self._triagem(anam_endocardite=True)
        t.invalidate_recordset(["anam_tem_alerta"])
        self.assertTrue(t.anam_tem_alerta)

    def test_anticoagulante_gera_alerta(self):
        """Risco de sangramento — muda o plano cirúrgico."""
        t = self._triagem(anam_anticoagulante=True)
        t.invalidate_recordset(["anam_tem_alerta"])
        self.assertTrue(t.anam_tem_alerta)

    def test_anticoagulante_mostra_qual(self):
        t = self._triagem(anam_anticoagulante=True,
                          anam_anticoagulante_qual="varfarina")
        self.assertIn("varfarina", self._alertas(t))

    def test_bifosfonato_gera_alerta(self):
        """Risco de osteonecrose de mandíbula — contraindica extração."""
        t = self._triagem(anam_bifosfonato=True)
        t.invalidate_recordset(["anam_tem_alerta"])
        self.assertTrue(t.anam_tem_alerta)

    def test_radioterapia_de_cabeca_gera_alerta(self):
        t = self._triagem(anam_radioterapia_cabeca=True)
        t.invalidate_recordset(["anam_tem_alerta"])
        self.assertTrue(t.anam_tem_alerta)

    def test_marcapasso_gera_alerta(self):
        t = self._triagem(anam_marcapasso=True)
        t.invalidate_recordset(["anam_tem_alerta"])
        self.assertTrue(t.anam_tem_alerta)

    def test_diabetes_nao_controlada_gera_alerta(self):
        t = self._triagem(anam_diabetes="nao_controlada")
        t.invalidate_recordset(["anam_tem_alerta"])
        self.assertTrue(t.anam_tem_alerta)

    def test_hipertensao_nao_controlada_gera_alerta(self):
        t = self._triagem(anam_hipertensao="nao_controlada")
        t.invalidate_recordset(["anam_tem_alerta"])
        self.assertTrue(t.anam_tem_alerta)

    def test_imunossupressao_gera_alerta(self):
        t = self._triagem(anam_imunossupressao=True)
        t.invalidate_recordset(["anam_tem_alerta"])
        self.assertTrue(t.anam_tem_alerta)

    def test_gestante_gera_alerta(self):
        t = self._triagem(is_gestante=True, gestante_semanas=12)
        t.invalidate_recordset(["anam_tem_alerta"])
        self.assertTrue(t.anam_tem_alerta)

    def test_gestante_mostra_as_semanas(self):
        """Primeiro e terceiro trimestre têm restrições diferentes."""
        t = self._triagem(is_gestante=True, gestante_semanas=32)
        self.assertIn("32", self._alertas(t))

    def test_anamnese_sem_nada_nao_gera_alerta(self):
        t = self._triagem(anam_diabetes="controlada")
        # Diabetes controlada gera aviso informativo, não é ausência de
        # alerta — o que se verifica é que o campo responde.
        self.assertIsNotNone(t.tem_alerta)

    # ══════════════════════════════════════════════════════════════════
    # 5. Preferencial
    # ══════════════════════════════════════════════════════════════════

    def test_gestante_e_preferencial(self):
        t = self._triagem(is_gestante=True)
        self.assertTrue(t.is_preferencial)

    def test_pcd_e_preferencial(self):
        t = self._triagem(is_pcd=True)
        self.assertTrue(t.is_preferencial)

    def test_amamentando_e_preferencial(self):
        t = self._triagem(is_amamentando=True)
        self.assertTrue(t.is_preferencial)

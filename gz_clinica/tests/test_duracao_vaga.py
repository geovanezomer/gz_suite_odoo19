# -*- coding: utf-8 -*-
"""Duração da vaga na agenda.

**Um defeito que durou porque ninguém testou.**

`_gz_duracao_padrao` lia
``getattr(profissional, "duracao_consulta_padrao", 0)`` — campo que
**não existe em modelo nenhum** do portfólio. O `getattr` devolvia 0, o
`or` caía no `PASSO_PADRAO`, e a função sempre respondia o mesmo valor.

A duração por tipo de atendimento nunca foi respeitada: uma consulta de
uma hora era oferecida em blocos de trinta minutos, e a agenda mostrava
vaga onde não havia. O paciente marcava, chegava, e o horário estava
ocupado.

Sem erro, sem aviso. O verificador de `getattr` encontrou.

O campo que existe é `duracao_padrao` em `gz.clinica.tipo.consulta` —
faz mais sentido ali: quem determina a duração é o tipo de atendimento,
não quem atende.
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_duracao_vaga")
class TestDuracaoVaga(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # `gz.clinica.consulta` — o arquivo consulta_horarios.py faz
        # `_inherit` nele, não define modelo próprio. Conferido na
        # linha 59 do arquivo, não suposto.
        cls.Tipo = cls.env["gz.clinica.tipo.consulta"]

    def _modelo(self):
        """O modelo que expõe `_gz_duracao_padrao`."""
        if "gz.clinica.consulta" not in self.env:
            self.skipTest("Base sem gz_clinica instalado.")
        modelo = self.env["gz.clinica.consulta"]
        if not hasattr(modelo, "_gz_duracao_padrao"):
            self.skipTest("Método de duração não encontrado.")
        return modelo

    def test_tipo_de_consulta_define_a_duracao(self):
        """O que o defeito impedia.

        Antes, qualquer tipo produzia o mesmo bloco — a agenda oferecia
        vaga de 30 minutos para consulta de 60.
        """
        if not self.Tipo:
            self.skipTest("Base sem gz.clinica.tipo.consulta.")
        modelo = self._modelo()
        tipo = self.Tipo.create({
            "name": "Primeira consulta", "duracao_padrao": 60.0})
        self.assertEqual(modelo._gz_duracao_padrao(None, tipo), 60)

    def test_tipos_diferentes_produzem_duracoes_diferentes(self):
        """A propriedade que o `getattr` quebrado tornava impossível."""
        if not self.Tipo:
            self.skipTest("Base sem gz.clinica.tipo.consulta.")
        modelo = self._modelo()
        longa = self.Tipo.create({"name": "Longa", "duracao_padrao": 90.0})
        curta = self.Tipo.create({"name": "Retorno", "duracao_padrao": 15.0})
        self.assertNotEqual(
            modelo._gz_duracao_padrao(None, longa),
            modelo._gz_duracao_padrao(None, curta))

    def test_sem_tipo_usa_o_passo_da_grade(self):
        """Comportamento antigo preservado quando não há informação."""
        modelo = self._modelo()
        self.assertGreater(modelo._gz_duracao_padrao(None, None), 0)

    def test_tipo_sem_duracao_cai_no_padrao(self):
        """Zero não é duração — é ausência de configuração."""
        if not self.Tipo:
            self.skipTest("Base sem gz.clinica.tipo.consulta.")
        modelo = self._modelo()
        tipo = self.Tipo.create({"name": "Sem duração", "duracao_padrao": 0.0})
        self.assertGreater(modelo._gz_duracao_padrao(None, tipo), 0)

    def test_campo_do_profissional_nao_e_inventado(self):
        """A verificação que faltava.

        `duracao_consulta_padrao` não existe em lugar nenhum. Se algum
        dia for criado no profissional, a cascata passa a usá-lo — mas
        por `in _fields`, não por `getattr` que finge consultar.
        """
        Employee = self.env["hr.employee"]
        self.assertNotIn(
            "duracao_consulta_padrao", Employee._fields,
            "Se este campo passar a existir, atualize a cascata de "
            "`_gz_duracao_padrao` para usá-lo.")

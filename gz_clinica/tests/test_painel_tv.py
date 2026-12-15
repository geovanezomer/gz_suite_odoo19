# -*- coding: utf-8 -*-
"""Painel de chamada da TV (26/09/2026) — regressões dos defeitos achados.

A tela é a original; os testes conferem o que foi corrigido por dentro."""
import base64
import datetime

from odoo import fields
from odoo.tests import HttpCase, tagged


@tagged("post_install", "-at_install", "gz_painel_tv")
class TestPainelTv(HttpCase):

    def setUp(self):
        super().setUp()
        self.empresa = self.env.company
        if not self.empresa.gz_painel_token:
            self.empresa.gz_painel_token = "tokentv"
        self.token = self.empresa.gz_painel_token
        self.medico = self.env["hr.employee"].create(
            {"name": "Dr. Painel", "is_profissional_saude": True})
        self.sala = self.env["gz.clinica.consultorio"].create(
            {"name": "Consultório 7", "tipo": "medico",
             "company_id": self.empresa.id})
        self.paciente = self.env["res.partner"].create(
            {"name": "Maria Clara Souza", "is_paciente": True})
        self.consulta = self._consulta(self.paciente, "em_atendimento")

    def _consulta(self, paciente, estado, **extra):
        vals = {"paciente_id": paciente.id, "profissional_id": self.medico.id,
                "consultorio_id": self.sala.id, "company_id": self.empresa.id,
                "data_hora": fields.Datetime.now(), "estado": estado}
        vals.update(extra)
        return self.env["gz.clinica.consulta"].create(vals)

    def _outra_consulta(self, nome, estado):
        """Consulta de OUTRO profissional e sem sala, no horário atual.

        A agenda recusa (corretamente) duas consultas na mesma sala ou do
        mesmo profissional no mesmo horário; o cenário não pode depender
        de burlar isso. E fica no horário ATUAL — subtrair horas faria o
        teste falhar de madrugada, com a consulta caindo no dia anterior
        (26/09/2026)."""
        medico = self.env["hr.employee"].create(
            {"name": "Dr. %s" % nome, "is_profissional_saude": True})
        return self._consulta(
            self.env["res.partner"].create({"name": nome, "is_paciente": True}),
            estado, profissional_id=medico.id, consultorio_id=False)

    def _chamar(self, consulta, minutos=0):
        return self.env["gz.clinica.fila"].create({
            "consulta_id": consulta.id, "etapa": "atendimento",
            "hora_chamada": fields.Datetime.now()
            - datetime.timedelta(minutes=minutos)})

    def _poll(self, token=None):
        return self.url_open("/clinica/painel/poll?company_id=%s&token=%s"
                             % (self.empresa.id, token or self.token))

    def _pagina(self):
        return self.url_open("/clinica/painel/%s/%s"
                             % (self.empresa.id, self.token)).text

    def test_atualizacao_funciona_sem_login(self):
        r = self._poll()
        self.assertEqual(r.status_code, 200)
        self.assertIn("chamado_medico", r.json())
        self.assertEqual(self._poll("errado").status_code, 404)

    def test_pagina_nao_manda_amp_para_o_script(self):
        html = self._pagina()
        self.assertNotIn("&amp;token=", html)
        self.assertIn("URLSearchParams", html)

    def test_linha_chamada_com_consultorio_e_nome_abreviado(self):
        self._chamar(self.consulta)
        chamado = self._poll().json()["chamado_medico"]
        self.assertEqual(chamado["paciente"], "Maria S.")
        self.assertIn("CONSULTÓRIO 7", chamado["etapa_label"])
        self.assertNotIn("Clara", str(self._poll().json()))

    def test_voz_da_chamada(self):
        f = self._chamar(self.consulta)
        chamadas = self._poll().json()["chamadas"]
        c = [x for x in chamadas if x["chave"].startswith("%s-" % f.id)][0]
        self.assertEqual(c["voz"], "Maria S. Consultório 7.")

    def test_chamar_de_novo_e_outra_chamada(self):
        f = self._chamar(self.consulta, minutos=2)
        chave1 = [x["chave"] for x in self._poll().json()["chamadas"]
                  if x["chave"].startswith("%s-" % f.id)][0]
        f.hora_chamada = fields.Datetime.now()
        chave2 = [x["chave"] for x in self._poll().json()["chamadas"]
                  if x["chave"].startswith("%s-" % f.id)][0]
        self.assertNotEqual(chave1, chave2)

    def test_destaque_e_de_quem_foi_chamado_por_ultimo(self):
        outro = self._outra_consulta("Bruno Lima", "em_atendimento")
        self._chamar(self.consulta, minutos=5)
        self._chamar(outro, minutos=0)
        self.assertEqual(self._poll().json()["chamado_medico"]["paciente"], "Bruno L.")

    def test_chamado_aparece_mesmo_com_a_fila_cheia(self):
        self.empresa.gz_painel_por_consultorio = 3
        for i in range(5):
            self._outra_consulta("Espera %s Teste" % i, "sala_espera")
        self._chamar(self.consulta)
        d = self._poll().json()
        self.assertEqual(d["chamado_medico"]["paciente"], "Maria S.")
        self.assertEqual(len(d["hist_medicos"]), 2)

    def test_consulta_de_dias_anteriores_nao_aparece(self):
        self.consulta.data_hora = fields.Datetime.now() - datetime.timedelta(days=2)
        d = self._poll().json()
        nomes = [i["paciente"] for i in d["hist_medicos"]]
        if d["chamado_medico"]:
            nomes.append(d["chamado_medico"]["paciente"])
        self.assertNotIn("Maria S.", nomes)

    def test_som_vai_codificado_uma_vez(self):
        wav = base64.b64encode(b"RIFF" + b"\x00" * 40).decode()
        self.empresa.gz_painel_som = wav
        self.assertIn('data-som="%s"' % wav, self._pagina())

    def test_voz_ligada_por_padrao_e_desligavel(self):
        self.assertIn('data-voz="1"', self._pagina())
        self.empresa.gz_painel_voz = False
        self.assertIn('data-voz="0"', self._pagina())


@tagged("post_install", "-at_install", "gz_painel_tv")
class TestPainelTvPersonalizacao(HttpCase):
    """Cores e títulos da TV configuráveis (26/09/2026)."""

    def setUp(self):
        super().setUp()
        self.empresa = self.env.company
        if not self.empresa.gz_painel_token:
            self.empresa.gz_painel_token = "tokentv"

    def _pagina(self):
        return self.url_open("/clinica/painel/%s/%s" % (
            self.empresa.id, self.empresa.gz_painel_token)).text

    def test_sem_configuracao_fica_como_antes(self):
        html = self._pagina()
        self.assertIn("CONSULTÓRIO MÉDICO", html)
        self.assertIn("CONSULTÓRIO ODONTOLÓGICO", html)
        self.assertNotIn("--gz-cor-rodape:", html)
        self.assertNotIn("--gz-cor-tabela:", html)

    def test_cores_e_titulos_configurados(self):
        self.empresa.write({
            "gz_painel_titulo_medico": "CLÍNICA MÉDICA",
            "gz_painel_titulo_odonto": "ODONTOLOGIA",
            "gz_painel_cor_rodape": "#aa3300",
            "gz_painel_cor_tabela": "#101820",
            "gz_painel_cor_relogio": "#000000",
        })
        html = self._pagina()
        for texto in ("CLÍNICA MÉDICA", "ODONTOLOGIA", "--gz-cor-rodape: #aa3300;",
                      "--gz-cor-tabela: #101820;", "--gz-cor-relogio: #000000;"):
            self.assertIn(texto, html)

    def test_cor_invalida_e_ignorada(self):
        self.empresa.gz_painel_cor_rodape = "red; background:url(x)"
        html = self._pagina()
        self.assertNotIn("url(x)", html)
        self.assertNotIn("--gz-cor-rodape:", html)

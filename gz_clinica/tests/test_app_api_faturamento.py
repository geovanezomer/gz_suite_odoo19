# -*- coding: utf-8 -*-
"""Preço e cobrança no jsonrpc que o aplicativo consome.

**Por que o app precisa disto.** O `api_v1` (REST) já tinha `/precos` e
`/cobrancas`; o `app_api` (jsonrpc) tinha ZERO referências a
faturamento. O aplicativo que vai existir consome este controller, e
sem esses dois endpoints ele mostraria consulta e receita, mas nada
sobre dinheiro.

**O momento em que o preço importa** não é o agendamento — é a
indicação. A coparticipação nasce do procedimento, e o procedimento
nasce depois da consulta, quando o profissional indica e o paciente
decide se faz. `/precos` existe para essa hora.

**E `beneficio_ano` vai junto de propósito.** Sem ele o app mostra só
despesa, e o programa parece cobrança em vez de benefício.
"""
import json
from datetime import datetime

import pytz

from odoo import fields
from odoo.tests import HttpCase, tagged


# `gz_up_a2` (upgrade clínico, 12/10/2026): a tarefa A2 mexe no `cobrancas`
# (o ano do resumo passou a sair do fuso da filial) e roda esta classe inteira.
@tagged("post_install", "-at_install", "gz_app_api_faturamento",
        "gz_upgrade", "gz_up_a2")
class TestAppApiFaturamento(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.gz_habilitar_financeiro = True
        # Fuso da filial fixado: o resumo do ano começa à meia-noite DELA.
        cls.empresa.partner_id.tz = "America/Sao_Paulo"
        # `fields.Date.to_date`, como no test_api_v1: o modelo
        # guarda Date, e string crua faria a comparação do
        # `gz_solicitar_codigo` falhar sem dizer por quê.
        cls.nascimento = fields.Date.to_date("1990-01-15")

        cls.convenio = cls.env["res.partner"].create({
            "name": "Conv App (teste)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 38.0,
        })
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente App (teste)", "is_paciente": True,
            "vat": "529.982.247-25",
            # **`phone` é obrigatório para o fluxo de acesso.**
            #
            # `gz_solicitar_codigo` devolve resposta NEUTRA quando o
            # paciente não tem telefone — não gera código, e não diz
            # por quê: informar "sem telefone" revelaria que o CPF
            # existe.
            #
            # A discrição está certa e custou oito falhas de teste
            # até a causa aparecer.
            "phone": "+55 48 99999-0001",
            "data_nascimento": cls.nascimento,
        })
        cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": cls.paciente.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "UC-APP", "ativo": True,
        })

        produto = cls.env["product.product"].create({
            "name": "Eletro App (teste)", "type": "service",
            "list_price": 100.0,
        })
        cls.proc = cls.env["gz.clinica.procedimento"].create({
            "name": "Eletrocardiograma App", "tipo": "medico",
            "valor": 100.0, "product_id": produto.id,
        })
        cls.env["gz.clinica.convenio.coparticipacao"].create({
            "convenio_id": cls.convenio.id, "procedimento_id": cls.proc.id,
            "tipo_valor": "valor_fixo", "valor_associado": 35.0,
        })
        cls.prof = cls.env["hr.employee"].create({"name": "Prof App (teste)"})
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].search([], limit=1) or \
            cls.env["gz.clinica.tipo.consulta"].create(
                {"name": "Tipo App (teste)"})

    def _token(self):
        Acesso = self.env["gz.clinica.paciente.acesso"].sudo()
        Acesso.gz_solicitar_codigo("52998224725", self.nascimento)
        acesso = Acesso.search(
            [("paciente_id", "=", self.paciente.id)], limit=1)
        return Acesso.gz_validar_codigo(
            "52998224725", self.nascimento, acesso.codigo)["token"]

    def _chamar(self, rota, **params):
        resposta = self.url_open(
            "/api/clinica" + rota,
            data=json.dumps({"jsonrpc": "2.0", "method": "call",
                             "params": params}),
            headers={"Content-Type": "application/json"})
        return resposta.json().get("result") or {}

    def _atendimento(self, faturar=False, quando=None):
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "estado": "finalizada",
            "data_hora": quando or fields.Datetime.now(),
            "company_id": self.empresa.id,
        })
        self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": self.proc.id,
        })
        if faturar:
            consulta.action_gerar_fatura()
            consulta.fatura_id.action_post()
        return consulta

    # ══════════════════════════════════════════════════════════════════
    def test_precos_exige_token(self):
        """Preço é dado do paciente: depende de quem ele é.

        Sem token, responder qualquer coisa vazaria a tabela e o
        vínculo de convênio de quem perguntar.
        """
        r = self._chamar("/precos")
        self.assertFalse(r.get("ok"))
        self.assertEqual(r.get("erro"), "token_invalido")

    def test_precos_traz_o_valor_do_associado(self):
        """A regressão exata: o app não sabia de preço nenhum."""
        r = self._chamar("/precos", token=self._token())
        self.assertTrue(r.get("ok"))
        eletro = next(p for p in r["precos"]
                      if p["procedimento_id"] == self.proc.id)
        self.assertEqual(eletro["valor_associado"], 35.0)
        self.assertEqual(eletro["valor_particular"], 100.0)
        self.assertEqual(eletro["valor_beneficio"], 65.0)

    def test_precos_de_um_procedimento_so(self):
        r = self._chamar("/precos", token=self._token(),
                         procedimento_id=self.proc.id)
        self.assertEqual(len(r["precos"]), 1)

    def test_procedimento_inexistente_devolve_erro_tratado(self):
        """Erro no envelope, não exceção.

        O app decide o que mostrar pelo `erro`; um traceback derrubaria
        o parser dele.
        """
        r = self._chamar("/precos", token=self._token(),
                         procedimento_id=99999999)
        self.assertFalse(r.get("ok"))
        self.assertEqual(r.get("erro"), "procedimento_invalido")

    # ══════════════════════════════════════════════════════════════════
    def test_cobrancas_exige_token(self):
        r = self._chamar("/cobrancas")
        self.assertFalse(r.get("ok"))

    def test_cobrancas_traz_atendimento_e_beneficio(self):
        self._atendimento()
        r = self._chamar("/cobrancas", token=self._token())
        self.assertTrue(r.get("ok"))
        self.assertTrue(r["atendimentos"])
        atendimento = r["atendimentos"][0]
        self.assertEqual(atendimento["total"], 35.0)
        self.assertEqual(atendimento["beneficio"], 65.0)
        self.assertEqual(atendimento["procedimentos"][0]["tipo"], "valor_fixo")

    def test_resumo_do_ano_e_o_argumento_do_programa(self):
        """Sem `beneficio_ano`, o app mostra só despesa.

        O associado paga a mensalidade todo mês e vê cada cobrança; o
        que ele não vê é o outro lado da conta.
        """
        self._atendimento()
        r = self._chamar("/cobrancas", token=self._token())
        self.assertEqual(r["resumo"]["beneficio_ano"], 65.0)
        self.assertEqual(r["resumo"]["atendimentos_ano"], 1)
        # O ano da FILIAL, não o do UTC (que vira o ano às 21h de 31/12).
        self.assertEqual(r["resumo"]["ano"],
                         datetime.now(self.empresa._gz_fuso()).year)

    def test_resumo_do_ano_comeca_a_meia_noite_da_filial(self):
        """31/12 às 22h em São Paulo é 01h de 01/01 em UTC.

        O corte era `01/01 00:00` UTC (21h da véspera na filial): o
        atendimento da noite de 31/12 entrava no benefício do ano NOVO. O
        corte agora é a meia-noite local da filial (upgrade clínico, A2).
        """
        fuso = self.empresa._gz_fuso()
        ano = datetime.now(fuso).year
        vespera = fuso.localize(datetime(ano - 1, 12, 31, 22, 0)).astimezone(
            pytz.UTC).replace(tzinfo=None)
        self._atendimento(quando=vespera)
        r = self._chamar("/cobrancas", token=self._token())
        self.assertEqual(r["resumo"]["ano"], ano)
        self.assertEqual(len(r["atendimentos"]), 1,
                         "O atendimento continua no histórico.")
        self.assertEqual(r["atendimentos"][0]["beneficio"], 65.0)
        self.assertEqual(r["resumo"]["beneficio_ano"], 0.0,
                         "Atendimento do ano passado (hora da filial) "
                         "contado no benefício deste ano.")
        self.assertEqual(r["resumo"]["atendimentos_ano"], 0)

    def test_fatura_aparece_com_situacao(self):
        self._atendimento(faturar=True)
        r = self._chamar("/cobrancas", token=self._token())
        self.assertTrue(r["faturas"])
        fatura = r["faturas"][0]
        # **`amount_total`, não `amount_untaxed`.** O produto de teste
        # herda os impostos padrão da empresa, e a fatura sai com eles
        # — 40,95 em vez de 35.
        #
        # Comparar o total exato tornaria o teste refém da alíquota
        # configurada. O que importa é que a fatura APAREÇA com valor.
        self.assertGreaterEqual(fatura["total"], 35.0)
        self.assertIn("situacao", fatura)
        self.assertIn("vencida", fatura)

    def test_sem_movimento_responde_vazio_e_nao_quebra(self):
        """Associado novo abre o app antes de qualquer atendimento.

        Chave ausente faria o app quebrar; zero e lista vazia ele
        renderiza.
        """
        r = self._chamar("/cobrancas", token=self._token())
        self.assertTrue(r.get("ok"))
        self.assertEqual(r["resumo"]["beneficio_ano"], 0.0)
        self.assertEqual(r["faturas"], [])
        self.assertEqual(r["atendimentos"], [])

    def test_mesmo_preco_que_a_api_rest(self):
        """Uma fonte de verdade.

        Quatro superfícies chamam `gz_preco_para`. Se este teste falhar,
        alguém escreveu um cálculo próprio — e o app vai prometer um
        valor que a recepção não cobra.
        """
        do_app = self._chamar("/precos", token=self._token(),
                              procedimento_id=self.proc.id)["precos"][0]
        do_modelo = self.env["gz.clinica.convenio.coparticipacao"].sudo(
        ).gz_preco_para(self.paciente, self.proc)
        self.assertEqual(do_app["valor_associado"],
                         do_modelo["valor_associado"])
        self.assertEqual(do_app["valor_beneficio"],
                         do_modelo["valor_beneficio"])

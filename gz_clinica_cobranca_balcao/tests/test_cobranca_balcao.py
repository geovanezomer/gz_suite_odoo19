# -*- coding: utf-8 -*-
"""Cobrar no balcão: a coparticipação da consulta numa janela só (PRD-1/2/3, Q13).

O que estes testes protegem, em ordem de consequência:

1. a cobrança baixa a PENDÊNCIA do atendimento (o mesmo estado que o "Gerar
   fatura" deixa) e o dinheiro entra pelo caminho da emissão rápida —
   recebimento, recibo/NFS-e — sem dois caminhos que não se falam;
2. a recepcionista SEM o direito de Faturamento consegue (a conferência do
   papel e da unidade vem antes do `sudo`);
3. clicar duas vezes não cobra duas vezes;
4. consulta de outra unidade é recusada;
5. o preço é o COPIADO na linha — mudar a tabela depois não muda a cobrança.
"""
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tests.common import new_test_user
from odoo.tools import mute_logger

from odoo.addons.gz_emissao_rapida.tests.common import GzEmissaoCommon


@tagged("post_install", "-at_install", "gz_cobranca_balcao")
class TestCobrancaBalcao(GzEmissaoCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.company
        cls.empresa.gz_habilitar_financeiro = True

        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa Balcão (teste)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 38.0,
        })
        # CPF nos fixtures de família (decisões §1).
        cls.titular = cls.env["res.partner"].create({
            "name": "Ana Titular (balcão)", "is_paciente": True,
            "vat": "529.982.247-25",
        })
        cls.dependente = cls.env["res.partner"].create({
            "name": "Beto Dependente (balcão)", "is_paciente": True,
        })
        Vinculo = cls.env["gz.clinica.paciente.convenio"]
        Vinculo.create({
            "paciente_id": cls.titular.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "UC-BALCAO-1", "ativo": True,
        })
        Vinculo.create({
            "paciente_id": cls.dependente.id, "convenio_id": cls.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": cls.titular.id,
            "numero_identificacao": "UC-BALCAO-1", "ativo": True,
        })

        def procedimento(nome, valor):
            produto = cls.env["product.product"].create({
                "name": "%s (produto)" % nome, "type": "service",
                "list_price": valor, "taxes_id": [Command.clear()],
                "property_account_income_id": cls.conta_receita.id,
            })
            return cls.env["gz.clinica.procedimento"].create({
                "name": nome, "tipo": "medico", "valor": valor,
                "product_id": produto.id,
            })

        cls.eletro = procedimento("Eletrocardiograma (balcão)", 100.0)
        cls.raio_x = procedimento("Raio X (balcão)", 80.0)
        cls.consulta_proc = procedimento("Consulta (balcão)", 150.0)
        Copart = cls.env["gz.clinica.convenio.coparticipacao"]
        cls.regra_eletro = Copart.create({
            "convenio_id": cls.convenio.id, "procedimento_id": cls.eletro.id,
            "tipo_valor": "valor_fixo", "valor_associado": 35.0,
        })
        Copart.create({
            "convenio_id": cls.convenio.id, "procedimento_id": cls.raio_x.id,
            "tipo_valor": "valor_fixo", "valor_associado": 20.0,
        })
        Copart.create({
            "convenio_id": cls.convenio.id,
            "procedimento_id": cls.consulta_proc.id, "tipo_valor": "incluido",
        })
        cls.prof = cls.env["hr.employee"].create({"name": "Prof (balcão)"})
        # Serviço sem procedimento: a linha automática da finalização não
        # entra nas contas destes testes.
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].create(
            {"name": "Tipo (balcão)"})

        # A recepcionista como o perfil manda: Clínica + Recepção, SEM
        # Faturamento (decisão Q4: não se sabe se as de produção têm).
        cls.recepcao = new_test_user(
            cls.env, login="recep_balcao_d1",
            groups="base.group_user,gz_clinica.group_recepcao",
            company_id=cls.empresa.id, company_ids=[cls.empresa.id])

    # ── Apoio ─────────────────────────────────────────────────────────
    def _consulta(self, paciente=None, company=None, linhas=(None,),
                  horas_antes=0):
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": (paciente or self.dependente).id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": fields.Datetime.now() - timedelta(hours=horas_antes),
            "company_id": (company or self.empresa).id,
            "estado": "finalizada",
        })
        procs = [self.eletro, self.raio_x, self.consulta_proc] \
            if linhas == (None,) else linhas
        self.env["gz.clinica.consulta.procedimento"].create([
            {"consulta_id": consulta.id, "procedimento_id": p.id,
             "quantidade": 1.0} for p in procs])
        return consulta

    def _janela(self, consulta, usuario=None):
        """Abre a janela pelo botão, como a recepção."""
        acao = consulta.with_user(usuario or self.recepcao) \
            .action_gz_cobrar_balcao()
        self.assertEqual(acao["res_model"], "gz.clinica.cobranca.balcao")
        self.assertEqual(acao["target"], "new")
        return self.env["gz.clinica.cobranca.balcao"].with_user(
            usuario or self.recepcao).with_context(
            **acao.get("context", {})).browse(acao["res_id"])

    def _registros(self, consulta):
        return self.env["gz.emissao.registro"].sudo().search(
            [("gz_consulta_id", "=", consulta.id)])

    # ══════════════════════════════════════════════════════════════════
    def test_cobra_dois_procedimentos_baixa_pendencia_e_da_recibo(self):
        """Dois procedimentos com valor (35 + 20) e um incluído (zero):
        a janela mostra os dois e o total; confirmar recebe, dá o recibo e
        baixa a pendência — o mesmo estado que o "Gerar fatura" deixa."""
        consulta = self._consulta()
        self.assertTrue(consulta.gz_fatura_pendente)

        janela = self._janela(consulta)
        self.assertEqual(
            set(janela.linha_ids.procedimento_id.ids),
            {self.eletro.id, self.raio_x.id},
            "A janela mostra só as linhas com valor ao associado.")
        self.assertAlmostEqual(janela.total, 55.0)
        janela.write({"forma": "dinheiro", "documento": "recibo"})
        janela.action_confirmar()

        consulta.invalidate_recordset()
        self.assertFalse(consulta.gz_fatura_pendente,
                         "A pendência do atendimento continua aberta.")
        cobradas = consulta.procedimento_ids.filtered("valor_associado")
        fatura = cobradas.fatura_id
        self.assertEqual(len(fatura), 1)
        self.assertEqual(fatura.state, "posted")
        self.assertIn(fatura.sudo().payment_state, ("paid", "in_payment"))
        self.assertEqual(consulta.fatura_id, fatura)
        self.assertEqual(cobradas.mapped("gz_a_receber"), [False, False])
        # Fatura no TITULAR, uma linha por procedimento cobrado.
        self.assertEqual(fatura.partner_id, self.titular)
        self.assertEqual(len(fatura.sudo().invoice_line_ids), 2)
        self.assertAlmostEqual(fatura.sudo().amount_total, 55.0)

        registro = self._registros(consulta)
        self.assertEqual(len(registro), 1)
        self.assertEqual(registro.move_id, fatura)
        self.assertEqual(registro.situacao, "recibo")
        self.assertTrue(registro.numero_recibo)
        self.assertEqual(registro.partner_id, self.titular)
        pagamento = registro.pagamento_ids.payment_id
        self.assertEqual(pagamento.journal_id, self.diario_caixa)
        self.assertAlmostEqual(pagamento.amount, 55.0)
        # O recibo fica no atendimento, onde a recepção o reabre.
        janela.invalidate_recordset()
        self.assertEqual(janela.registro_id, registro)
        self.assertTrue(janela.recibo_anexo_id)
        self.assertEqual(janela.recibo_anexo_id.res_model,
                         "gz.clinica.consulta")
        self.assertEqual(janela.recibo_anexo_id.res_id, consulta.id)
        # "Imprimir comprovante" abre /web/content do anexo: a recepção lê.
        self.assertTrue(janela.recibo_anexo_id.with_user(self.recepcao).raw)

    def test_so_recepcao_sem_faturamento_consegue(self):
        """O caminho antigo exige Faturamento (PRD-2); o balcão, não."""
        self.assertFalse(self.recepcao.has_group(
            "account.group_account_invoice"))
        consulta = self._consulta()
        with self.assertRaises(AccessError):
            consulta.with_user(self.recepcao).action_gerar_fatura()
        janela = self._janela(consulta)
        janela.write({"forma": "pix", "documento": "recibo"})
        janela.action_confirmar()
        self.assertEqual(len(self._registros(consulta)), 1)
        consulta.invalidate_recordset()
        self.assertFalse(consulta.gz_fatura_pendente)
        # Depois da cobrança, a recepcionista continua abrindo a consulta.
        dados = consulta.with_user(self.recepcao).web_read({
            "fatura_id": {}, "gz_fatura_pendente": {},
            "gz_tem_a_faturar": {}, "fatura_paga": {}})
        self.assertFalse(dados[0]["gz_fatura_pendente"])
        self.assertTrue(dados[0]["fatura_paga"])

    def test_clique_repetido_nao_cobra_duas_vezes(self):
        consulta = self._consulta()
        janela = self._janela(consulta)
        janela.write({"forma": "dinheiro", "documento": "recibo"})
        janela.action_confirmar()
        janela.action_confirmar()
        self.assertEqual(len(self._registros(consulta)), 1)
        pagamentos = self.env["account.payment"].sudo().search(
            [("partner_id", "=", self.titular.id),
             ("journal_id", "=", self.diario_caixa.id)])
        self.assertEqual(len(pagamentos), 1)
        # Janela aberta de novo, sem nada pendente: recusa com a saída.
        with self.assertRaisesRegex(UserError, "[Nn]ada a cobrar"):
            consulta.with_user(self.recepcao).action_gz_cobrar_balcao()

    def test_duas_janelas_abertas_cobram_uma_vez(self):
        """Duas janelas abertas antes da primeira cobrança (duas abas, ou a
        recepção e o gestor): a segunda não cobra de novo."""
        consulta = self._consulta()
        primeira = self._janela(consulta)
        segunda = self._janela(consulta)
        primeira.write({"forma": "dinheiro", "documento": "recibo"})
        primeira.action_confirmar()
        segunda.write({"forma": "dinheiro", "documento": "recibo"})
        with self.assertRaisesRegex(UserError, "[Nn]ada a cobrar"):
            segunda.action_confirmar()
        self.assertEqual(len(self._registros(consulta)), 1)

    def test_consulta_de_outra_unidade_recusa(self):
        outra = self.env["res.company"].create({"name": "Unidade B (balcão)"})
        outra.gz_habilitar_financeiro = True
        consulta = self._consulta(company=outra)
        janela = self.env["gz.clinica.cobranca.balcao"].sudo().create({
            "consulta_id": consulta.id,
            "linha_ids": [Command.set(
                consulta.procedimento_ids.filtered("valor_associado").ids)],
            "total": 55.0, "forma": "dinheiro", "documento": "recibo",
        })
        with self.assertRaises(UserError):  # AccessError herda de UserError
            janela.with_user(self.recepcao).action_confirmar()
        with self.assertRaises(UserError):  # AccessError herda de UserError
            consulta.with_user(self.recepcao).action_gz_cobrar_balcao()
        self.assertFalse(self._registros(consulta))
        self.assertTrue(consulta.gz_fatura_pendente)

    def test_quem_nao_e_da_recepcao_nao_cobra(self):
        """A conferência do papel vem antes do `sudo`: um interno qualquer
        (a dentista) não cobra pelo RPC."""
        dentista = new_test_user(
            self.env, login="dent_balcao_d1",
            groups="base.group_user,gz_clinica.group_dentista",
            company_id=self.empresa.id, company_ids=[self.empresa.id])
        consulta = self._consulta()
        janela = self.env["gz.clinica.cobranca.balcao"].sudo().create({
            "consulta_id": consulta.id,
            "linha_ids": [Command.set(
                consulta.procedimento_ids.filtered("valor_associado").ids)],
            "total": 55.0, "forma": "dinheiro", "documento": "recibo",
        })
        with self.assertRaises(AccessError):
            janela.with_user(dentista).action_confirmar()
        self.assertFalse(self._registros(consulta))

    def test_preco_e_o_copiado_na_linha(self):
        """A tabela muda depois do atendimento: cobra-se o que a linha
        guardou (35), não o preço novo (50)."""
        consulta = self._consulta(linhas=[self.eletro])
        self.regra_eletro.sudo().write({"valor_associado": 50.0})
        janela = self._janela(consulta)
        self.assertAlmostEqual(janela.total, 35.0)
        janela.write({"forma": "dinheiro", "documento": "recibo"})
        janela.action_confirmar()
        registro = self._registros(consulta)
        self.assertAlmostEqual(registro.valor, 35.0)
        self.assertAlmostEqual(registro.move_id.amount_total, 35.0)

    def test_linha_mudou_depois_de_abrir_a_janela_recusa(self):
        """A recepcionista confirma o que VIU. Procedimento acrescentado com
        a janela aberta não entra calado na cobrança."""
        consulta = self._consulta(linhas=[self.eletro])
        janela = self._janela(consulta)
        self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": self.raio_x.id,
            "quantidade": 1.0})
        janela.write({"forma": "dinheiro", "documento": "recibo"})
        with self.assertRaisesRegex(UserError, "mudaram"):
            janela.action_confirmar()
        self.assertFalse(self._registros(consulta))

    def test_acima_do_teto_do_link_publico_cobra(self):
        """O teto é da tela pública (valor digitado, link que pode vazar).
        No balcão o valor vem da linha e quem cobra está identificado."""
        self.empresa.gz_emissao_valor_maximo = 10.0
        consulta = self._consulta()
        janela = self._janela(consulta)
        janela.write({"forma": "dinheiro", "documento": "recibo"})
        janela.action_confirmar()
        self.assertEqual(len(self._registros(consulta)), 1)

    def test_nota_emite_pelo_caminho_da_emissao_rapida(self):
        consulta = self._consulta()
        janela = self._janela(consulta)
        janela.write({"forma": "cartao", "documento": "nota"})
        Registro = type(self.env["gz.emissao.registro"])
        with patch.object(Registro, "_emitir_nota", autospec=True) as emitir:
            janela.action_confirmar()
        registro = self._registros(consulta)
        self.assertEqual(emitir.call_count, 1)
        self.assertEqual(emitir.call_args[0][1], registro.move_id)
        self.assertEqual(registro.situacao, "emitida")
        self.assertEqual(registro.pagamento_ids.payment_id.journal_id,
                         self.diario_cartao)

    def test_comprovante_que_falha_nao_desfaz_a_cobranca(self):
        """Depois do `gz_processar` o dinheiro foi registrado e a NFS-e pode
        ter ido à prefeitura: falhar ao gerar o PDF do comprovante não pode
        desfazer tudo (a nota ficaria sem fatura no sistema)."""
        consulta = self._consulta()
        janela = self._janela(consulta)
        janela.write({"forma": "dinheiro", "documento": "recibo"})
        Relatorio = type(self.env["ir.actions.report"])
        with patch.object(Relatorio, "_render_qweb_pdf",
                          side_effect=RuntimeError("wkhtmltopdf fora")), \
                mute_logger("odoo.addons.gz_clinica_cobranca_balcao."
                            "models.cobranca_balcao"):
            janela.action_confirmar()
        self.assertEqual(len(self._registros(consulta)), 1)
        consulta.invalidate_recordset()
        self.assertFalse(consulta.gz_fatura_pendente)
        self.assertFalse(janela.recibo_anexo_id)
        self.assertTrue(consulta.message_ids.filtered(
            lambda m: "comprovante" in (m.body or "").lower()
            and "não" in (m.body or "").lower()))

    def test_operador_do_balcao_nao_abre_a_rota_publica(self):
        """O registro precisa de um operador (link); o do balcão nasce
        ARQUIVADO — a rota pública só aceita link ativo."""
        consulta = self._consulta()
        janela = self._janela(consulta)
        janela.write({"forma": "dinheiro", "documento": "recibo"})
        janela.action_confirmar()
        link = self._registros(consulta).link_id
        self.assertFalse(link.active)
        self.assertEqual(link.gz_usuario_id, self.recepcao)
        self.assertEqual(link.company_id, self.empresa)
        # Segunda cobrança do mesmo usuário reaproveita o operador.
        outra = self._consulta(paciente=self.titular, horas_antes=1)
        janela = self._janela(outra)
        janela.write({"forma": "dinheiro", "documento": "recibo"})
        janela.action_confirmar()
        self.assertEqual(self._registros(outra).link_id, link)

    def test_falta_cobrar_na_faixa_precisa_de_acao_da_recepcao(self):
        consulta = self._consulta()
        ontem = self._consulta(paciente=self.titular, horas_antes=30,
                               linhas=[self.eletro])

        def faixa():
            painel = self.env["gz.clinica.indicadores"].with_user(
                self.recepcao).gz_painel("recepcao")
            return {a["codigo"]: a for a in painel["acoes"]}

        antes = faixa()
        self.assertEqual(antes["falta_cobrar_hoje"]["quantidade"], 1)
        self.assertIn("55,00", antes["falta_cobrar_hoje"]["titulo"])
        self.assertEqual(self.env["gz.clinica.consulta"].search(
            antes["falta_cobrar_hoje"]["acao"]["domain"]), consulta)
        self.assertEqual(antes["falta_cobrar_7d"]["quantidade"], 1)
        self.assertEqual(self.env["gz.clinica.consulta"].search(
            antes["falta_cobrar_7d"]["acao"]["domain"]), ontem)
        janela = self._janela(consulta)
        janela.write({"forma": "dinheiro", "documento": "recibo"})
        janela.action_confirmar()
        self.assertNotIn("falta_cobrar_hoje", faixa(),
                         "Cobrado, o item some da faixa.")

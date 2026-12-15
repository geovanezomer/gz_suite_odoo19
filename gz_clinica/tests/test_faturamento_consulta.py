# -*- coding: utf-8 -*-
"""Preço do convênio, procedimento no atendimento e a fatura.

**O buraco que isto fecha.** `gz.clinica.consulta` tinha `fatura_id` e
`isento_fatura` declarados desde sempre e nada os preenchia. O
eletrocardiograma de R$ 35 não tinha onde ser registrado nem como virar
cobrança.

O que estes testes protegem, em ordem de consequência:

1. o preço é COPIADO para o atendimento — trocar a tabela amanhã não
   muda o que foi cobrado ontem;
2. a fatura sai no nome do TITULAR, com o dependente na descrição;
3. nada fatura sozinho;
4. o mesmo cálculo serve backend, portal e API.
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import UserError, ValidationError


@tagged("post_install", "-at_install", "gz_faturamento_consulta")
class TestFaturamentoConsulta(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.gz_habilitar_financeiro = True

        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa Teste", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 38.0,
        })
        # Titular COM CPF, como todo associado real. Até 22/09/2026 o
        # fixture não tinha CPF, e o `parent_id` "funcionava" só aqui:
        # sem CPF não há o que o Odoo copie do pai para o filho.
        cls.titular = cls.env["res.partner"].create({
            "name": "João Titular (teste)", "is_paciente": True, "data_nascimento": "1985-01-01",
            "vat": "529.982.247-25",
        })
        cls.dependente = cls.env["res.partner"].create({
            "name": "Maria Dependente (teste)", "is_paciente": True, "data_nascimento": "1985-01-01",
        })
        Vinculo = cls.env["gz.clinica.paciente.convenio"]
        Vinculo.create({
            "paciente_id": cls.titular.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "UC-TESTE-1", "ativo": True,
        })
        Vinculo.create({
            "paciente_id": cls.dependente.id,
            "convenio_id": cls.convenio.id,
            "tipo_titularidade": "dependente",
            "titular_id": cls.titular.id,
            "numero_identificacao": "UC-TESTE-1", "ativo": True,
        })

        cls.produto = cls.env["product.product"].create({
            "name": "Eletrocardiograma (teste)", "type": "service",
            "list_price": 100.0,
        })
        cls.eletro = cls.env["gz.clinica.procedimento"].create({
            "name": "Eletrocardiograma", "tipo": "medico",
            "valor": 100.0, "product_id": cls.produto.id,
        })
        cls.produto_consulta = cls.env["product.product"].create({
            "name": "Consulta (teste)", "type": "service", "list_price": 150.0,
        })
        cls.consulta_proc = cls.env["gz.clinica.procedimento"].create({
            "name": "Consulta clínica", "tipo": "medico",
            "valor": 150.0, "product_id": cls.produto_consulta.id,
        })

        cls.Copart = cls.env["gz.clinica.convenio.coparticipacao"]
        # Eletro: valor fixo de 35. Consulta: incluída.
        cls.Copart.create({
            "convenio_id": cls.convenio.id,
            "procedimento_id": cls.eletro.id,
            "tipo_valor": "valor_fixo", "valor_associado": 35.0,
        })
        cls.Copart.create({
            "convenio_id": cls.convenio.id,
            "procedimento_id": cls.consulta_proc.id,
            "tipo_valor": "incluido",
        })

        cls.prof = cls.env["hr.employee"].create({"name": "Prof (teste)"})
        # Serviço próprio, sem procedimento: a linha automática da
        # finalização (T4) não entra nas contas destes testes.
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].create(
            {"name": "Tipo (teste)"})

    def _consulta(self, paciente=None):
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": (paciente or self.titular).id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": fields.Datetime.now(),
            "company_id": self.empresa.id,
        })

    # ══════════════════════════════════════════════════════════════════
    # Preço — fonte única
    # ══════════════════════════════════════════════════════════════════
    def test_valor_fixo(self):
        preco = self.Copart.gz_preco_para(self.titular, self.eletro)
        self.assertEqual(preco["valor_associado"], 35.0)
        self.assertEqual(preco["valor_particular"], 100.0)
        self.assertEqual(preco["valor_beneficio"], 65.0)

    def test_incluido_diz_sem_custo_e_nao_zero(self):
        """"Sem custo adicional" e "R$ 0,00" não são a mesma frase.

        Era o motivo de `tipo_valor` existir: sem ele, incluído e
        gratuito por acaso eram indistinguíveis.
        """
        preco = self.Copart.gz_preco_para(self.titular, self.consulta_proc)
        self.assertEqual(preco["tipo"], "incluido")
        self.assertEqual(preco["valor_associado"], 0.0)
        self.assertIn("Sem custo", preco["texto"])

    def test_percentual(self):
        # **Produto PRÓPRIO.** `self.produto` é compartilhado com o
        # procedimento de R$ 100 do `setUpClass`, e a regra de
        # coparticipação casava com aquele — 100 × 0,7 = 70, não 84.
        #
        # O cálculo do módulo está certo; o teste é que reusava o
        # produto e criava ambiguidade.
        produto = self.env["product.product"].create({
            "name": "Fisioterapia (teste)", "type": "service",
            "list_price": 120.0})
        proc = self.env["gz.clinica.procedimento"].create({
            "name": "Fisioterapia (teste)", "tipo": "medico", "valor": 120.0,
            "product_id": produto.id,
        })
        self.Copart.create({
            "convenio_id": self.convenio.id, "procedimento_id": proc.id,
            "tipo_valor": "percentual", "percentual_desconto": 30.0,
        })
        preco = self.Copart.gz_preco_para(self.titular, proc)
        self.assertEqual(preco["valor_associado"], 84.0)

    def test_sem_convenio_e_preco_particular(self):
        """Sem benefício, o procedimento continua tendo preço.

        Devolver zero seria pior que devolver o particular: o
        atendimento sairia de graça sem ninguém decidir isso.
        """
        avulso = self.env["res.partner"].create(
            {"name": "Sem convênio (teste)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        preco = self.Copart.gz_preco_para(avulso, self.eletro)
        self.assertEqual(preco["valor_associado"], 100.0)
        self.assertEqual(preco["tipo"], "particular")

    def test_vigencia_sobreposta_e_recusada(self):
        """Duas regras valendo no mesmo dia fariam o valor depender da
        ordem da busca — e a divergência apareceria na recepção."""
        with self.assertRaises(ValidationError):
            self.Copart.create({
                "convenio_id": self.convenio.id,
                "procedimento_id": self.eletro.id,
                "tipo_valor": "valor_fixo", "valor_associado": 40.0,
            })

    def test_regra_encerrada_libera_a_nova(self):
        # Data EXPLÍCITA no preço: sem ela vale "hoje" no fuso da filial
        # (T4), que das 21h à meia-noite de Brasília ainda é a véspera do
        # `Date.today()` em UTC — e a regra antiga ainda valeria.
        hoje = fields.Date.today()
        antiga = self.Copart.search([
            ("procedimento_id", "=", self.eletro.id)], limit=1)
        antiga.vigencia_fim = hoje - timedelta(days=1)
        nova = self.Copart.create({
            "convenio_id": self.convenio.id,
            "procedimento_id": self.eletro.id,
            "tipo_valor": "valor_fixo", "valor_associado": 40.0,
            "vigencia_inicio": hoje,
        })
        self.assertTrue(nova.exists())
        self.assertEqual(
            self.Copart.gz_preco_para(
                self.titular, self.eletro, hoje)["valor_associado"], 40.0)

    # ══════════════════════════════════════════════════════════════════
    # Preço congelado
    # ══════════════════════════════════════════════════════════════════
    def test_preco_do_atendimento_nao_muda_quando_a_tabela_muda(self):
        """A regressão que dá sentido a copiar em vez de relacionar.

        Consulta de ontem a R$ 35 continua R$ 35 depois de o convênio
        subir para R$ 40 — senão a discussão com o associado seria sobre
        um valor que ninguém consegue reconstituir.
        """
        consulta = self._consulta()
        linha = self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": self.eletro.id,
        })
        self.assertEqual(linha.valor_associado, 35.0)

        antiga = self.Copart.search(
            [("procedimento_id", "=", self.eletro.id)], limit=1)
        antiga.vigencia_fim = fields.Date.today()
        self.Copart.create({
            "convenio_id": self.convenio.id,
            "procedimento_id": self.eletro.id,
            "tipo_valor": "valor_fixo", "valor_associado": 40.0,
            "vigencia_inicio": fields.Date.today() + timedelta(days=1),
        })
        linha.invalidate_recordset(["valor_associado"])
        self.assertEqual(linha.valor_associado, 35.0,
                         "O preço do atendimento mudou junto com a tabela.")

    # ══════════════════════════════════════════════════════════════════
    # Fatura
    # ══════════════════════════════════════════════════════════════════
    def test_fatura_sai_no_nome_do_titular(self):
        """Atendimento do dependente, fatura do titular.

        E o nome do atendido vai na LINHA — "Eletrocardiograma" sozinho
        não responde de quem foi.
        """
        consulta = self._consulta(paciente=self.dependente)
        self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": self.eletro.id,
        })
        self.assertEqual(consulta.faturar_para_id, self.titular)
        consulta.action_gerar_fatura()
        fatura = consulta.fatura_id
        self.assertEqual(fatura.partner_id, self.titular)
        self.assertEqual(fatura.state, "draft",
                         "A fatura foi POSTADA sem conferência humana.")
        self.assertIn("Maria Dependente (teste)",
                      " ".join(fatura.invoice_line_ids.mapped("name")))

    def test_procedimento_incluido_nao_vira_linha(self):
        """Linha de zero polui a fatura e confunde quem confere."""
        consulta = self._consulta()
        Linha = self.env["gz.clinica.consulta.procedimento"]
        Linha.create({"consulta_id": consulta.id,
                      "procedimento_id": self.consulta_proc.id})
        Linha.create({"consulta_id": consulta.id,
                      "procedimento_id": self.eletro.id})
        consulta.action_gerar_fatura()
        self.assertEqual(len(consulta.fatura_id.invoice_line_ids), 1)
        self.assertEqual(consulta.valor_total, 35.0)
        self.assertEqual(consulta.valor_beneficio_total, 65.0 + 150.0)

    def test_sem_procedimento_recusa(self):
        consulta = self._consulta()
        with self.assertRaises(UserError):
            consulta.action_gerar_fatura()

    def test_tudo_incluido_recusa_com_explicacao(self):
        """Total zero não é fatura de zero — é nada a cobrar."""
        consulta = self._consulta()
        self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id,
            "procedimento_id": self.consulta_proc.id,
        })
        with self.assertRaises(UserError):
            consulta.action_gerar_fatura()

    def test_nao_fatura_duas_vezes(self):
        consulta = self._consulta()
        self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": self.eletro.id,
        })
        consulta.action_gerar_fatura()
        with self.assertRaises(UserError):
            consulta.action_gerar_fatura()

    def test_isento_recusa(self):
        consulta = self._consulta()
        consulta.isento_fatura = True
        self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": self.eletro.id,
        })
        with self.assertRaises(UserError):
            consulta.action_gerar_fatura()

    def test_financeiro_desabilitado_recusa(self):
        self.empresa.gz_habilitar_financeiro = False
        consulta = self._consulta()
        self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": self.eletro.id,
        })
        with self.assertRaises(UserError):
            consulta.action_gerar_fatura()
        self.empresa.gz_habilitar_financeiro = True

    def test_linha_faturada_nao_muda(self):
        """O cliente tem o documento na mão."""
        consulta = self._consulta()
        linha = self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": self.eletro.id,
        })
        consulta.action_gerar_fatura()
        consulta.fatura_id.action_post()
        with self.assertRaises(UserError):
            linha.quantidade = 2
        # Observação continua editável: é anotação, não valor.
        linha.observacao = "Conferido na recepção"

    def test_procedimento_depois_da_fatura_confirmada_e_cobrado(self):
        """Antes: a linha nova não entrava em fatura nenhuma, o alerta não
        disparava e gerar outra era recusado — executado e nunca cobrado."""
        consulta = self._consulta()
        Proc = self.env["gz.clinica.consulta.procedimento"]
        Proc.create({"consulta_id": consulta.id,
                     "procedimento_id": self.eletro.id})
        consulta.action_gerar_fatura()
        principal = consulta.fatura_id
        principal.action_post()
        segunda = Proc.create({"consulta_id": consulta.id,
                               "procedimento_id": self.eletro.id})
        self.assertTrue(consulta.gz_tem_a_faturar)
        consulta.action_gerar_fatura()
        self.assertTrue(segunda.fatura_id)
        self.assertNotEqual(segunda.fatura_id, principal,
                            "Confirmada: nasce fatura complementar")
        self.assertEqual(consulta.fatura_id, principal)
        self.assertEqual(len(segunda.fatura_id.invoice_line_ids), 1)
        self.assertFalse(consulta.gz_tem_a_faturar)

    def test_procedimento_faturado_nao_se_exclui(self):
        """Auditoria 22/09: a edição era travada, a exclusão não."""
        consulta = self._consulta()
        linha = self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": self.eletro.id})
        consulta.action_gerar_fatura()
        consulta.fatura_id.action_post()
        with self.assertRaisesRegex(UserError, "está na fatura"):
            linha.unlink()

    def test_complementar_em_rascunho_recebe_a_linha_seguinte(self):
        consulta = self._consulta()
        Proc = self.env["gz.clinica.consulta.procedimento"]
        Proc.create({"consulta_id": consulta.id,
                     "procedimento_id": self.eletro.id})
        consulta.action_gerar_fatura()
        consulta.fatura_id.action_post()
        segunda = Proc.create({"consulta_id": consulta.id,
                               "procedimento_id": self.eletro.id})
        consulta.action_gerar_fatura()
        terceira = Proc.create({"consulta_id": consulta.id,
                                "procedimento_id": self.eletro.id})
        consulta.action_gerar_fatura()
        self.assertEqual(terceira.fatura_id, segunda.fatura_id,
                         "Uma complementar só, enquanto estiver aberta")

    def test_procedimento_com_rascunho_aberto_entra_nele(self):
        consulta = self._consulta()
        Proc = self.env["gz.clinica.consulta.procedimento"]
        Proc.create({"consulta_id": consulta.id,
                     "procedimento_id": self.eletro.id})
        consulta.action_gerar_fatura()
        rascunho = consulta.fatura_id
        segunda = Proc.create({"consulta_id": consulta.id,
                               "procedimento_id": self.eletro.id})
        consulta.action_gerar_fatura()
        self.assertEqual(segunda.fatura_id, rascunho)
        self.assertEqual(len(rascunho.invoice_line_ids), 2)

    # ══════════════════════════════════════════════════════════════════
    def test_preview_nao_cria_nada(self):
        """O app precisa mostrar o valor ANTES — sem gerar documento."""
        consulta = self._consulta()
        self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": self.eletro.id,
        })
        dados = self.env["gz.clinica.consulta"].gz_preview_faturamento(
            consulta.id)
        self.assertEqual(dados["total"], 35.0)
        self.assertFalse(dados["faturada"])
        self.assertFalse(consulta.fatura_id, "O preview criou fatura.")

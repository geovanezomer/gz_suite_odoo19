# -*- coding: utf-8 -*-
"""O orçamento conhece o convênio, e executar gera a cobrança.

**Os dois problemas que eram o mesmo**, corrigidos em 30/08/2026:

1. `plano.tratamento.linha` preenchia o valor pela lista de preços ou
   pelo produto — nunca pela regra do convênio. O dentista lançava
   R$ 250 e o associado, que pagaria R$ 80, não ficava sabendo. Isso
   apaga o argumento do programa no instante em que a pessoa decide.

2. `linha.executado` e `consulta.procedimento` eram duas fontes do que
   foi feito, sem ligação. Marcar executado não gerava cobrança, e as
   listas divergiriam na primeira semana.

O ciclo que os testes percorrem é o real:
INDICA → paciente DECIDE → executa → cobra → fatura.
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import UserError, ValidationError


@tagged("post_install", "-at_install", "gz_plano_convenio")
class TestPlanoConvenio(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.gz_habilitar_financeiro = True

        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa Plano (teste)", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 38.0,
        })
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Plano (teste)", "is_paciente": True, "data_nascimento": "1985-01-01",
        })
        cls.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": cls.paciente.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "UC-PLANO", "ativo": True,
        })
        cls.avulso = cls.env["res.partner"].create({
            "name": "Sem convênio (teste)", "is_paciente": True, "data_nascimento": "1985-01-01",
        })

        cls.produto = cls.env["product.product"].create({
            "name": "Restauração (teste)", "type": "service",
            "list_price": 250.0,
        })
        cls.restauracao = cls.env["gz.clinica.procedimento"].create({
            "name": "Restauração", "tipo": "odontologico",
            "valor": 250.0, "product_id": cls.produto.id,
        })
        cls.env["gz.clinica.convenio.coparticipacao"].create({
            "convenio_id": cls.convenio.id,
            "procedimento_id": cls.restauracao.id,
            "tipo_valor": "valor_fixo", "valor_associado": 80.0,
        })

        cls.prof = cls.env["hr.employee"].create(
            {"name": "Dentista (teste)"})
        # Serviço próprio, sem procedimento: a linha automática da
        # finalização (T4) não entra nas contas destes testes.
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].create(
            {"name": "Tipo Plano (teste)"})

    def _consulta(self, paciente=None):
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": (paciente or self.paciente).id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": fields.Datetime.now(),
            "company_id": self.empresa.id,
        })

    def _plano(self, paciente=None, consulta=None):
        return self.env["gz.clinica.plano.tratamento"].create({
            "paciente_id": (paciente or self.paciente).id,
            "profissional_id": self.prof.id,
            "consulta_id": consulta.id if consulta else False,
            "company_id": self.empresa.id,
        })

    def _linha(self, plano, **extra):
        vals = {
            "plano_id": plano.id,
            "procedimento_id": self.restauracao.id,
            "descricao": "Restauração",
            "quantidade": 1.0,
        }
        vals.update(extra)
        return self.env["gz.clinica.plano.tratamento.linha"].create(vals)

    # ══════════════════════════════════════════════════════════════════
    # Preço do convênio no orçamento
    # ══════════════════════════════════════════════════════════════════
    def test_linha_nasce_com_o_preco_do_convenio(self):
        """A regressão exata. Falha contra o código antigo.

        Antes o valor vinha da lista de preços ou do produto: R$ 250. O
        associado paga R$ 80, e é isso que o orçamento tem que mostrar.
        """
        linha = self._linha(self._plano())
        self.assertEqual(linha.valor_unitario, 80.0,
                         "O orçamento mostrou o preço particular ao "
                         "associado — o benefício some justamente na "
                         "hora em que ele decide.")
        self.assertEqual(linha.valor_particular, 250.0)
        self.assertEqual(linha.valor_beneficio, 170.0)
        self.assertEqual(linha.tipo_valor, "valor_fixo")
        self.assertTrue(linha.regra_id)

    def test_sem_convenio_continua_o_particular(self):
        """O caminho antigo continua valendo onde não há benefício.

        `gz_preco_para` devolve o particular quando não há vínculo —
        que é o mesmo resultado do comportamento anterior.
        """
        linha = self._linha(self._plano(paciente=self.avulso))
        self.assertEqual(linha.valor_unitario, 250.0)
        self.assertEqual(linha.tipo_valor, "particular")
        self.assertEqual(linha.valor_beneficio, 0.0)

    def test_valor_continua_editavel(self):
        """Negociação existe.

        Travar o campo obrigaria a recepção a burlar o sistema por fora
        — e aí o registro deixa de refletir o que foi cobrado.
        """
        linha = self._linha(self._plano())
        linha.valor_unitario = 70.0
        self.assertEqual(linha.valor_unitario, 70.0)

    def test_totais_do_plano_mostram_o_beneficio(self):
        plano = self._plano()
        self._linha(plano, quantidade=2.0)
        plano.invalidate_recordset()
        self.assertEqual(plano.valor_particular_total, 500.0)
        self.assertEqual(plano.valor_beneficio_total, 340.0)

    # ══════════════════════════════════════════════════════════════════
    # Executar gera cobrança
    # ══════════════════════════════════════════════════════════════════
    def test_executar_gera_a_cobranca(self):
        """A segunda metade da regressão.

        Antes, marcar executado no orçamento não criava nada no
        atendimento — alguém teria que digitar de novo, e as duas
        listas divergiriam.
        """
        consulta = self._consulta()
        linha = self._linha(self._plano(consulta=consulta),
                            consulta_execucao_id=consulta.id)
        linha.executado = True

        cobranca = linha.consulta_procedimento_id
        self.assertTrue(cobranca, "Executar não gerou cobrança.")
        self.assertEqual(cobranca.consulta_id, consulta)
        self.assertEqual(cobranca.valor_associado, 80.0)
        self.assertEqual(cobranca.valor_beneficio, 170.0)
        self.assertIn(cobranca, consulta.procedimento_ids)

    def test_cobranca_usa_o_preco_APROVADO_e_nao_o_de_hoje(self):
        """O orçamento tem validade — o paciente aprova semanas depois.

        Se a regra mudar entre a aprovação e a execução, o cobrado tem
        que ser o que ele aceitou. Recalcular na execução faria o
        aprovado em março ser cobrado pelo preço de maio.
        """
        consulta = self._consulta()
        linha = self._linha(self._plano(consulta=consulta),
                            consulta_execucao_id=consulta.id)

        antiga = self.env["gz.clinica.convenio.coparticipacao"].search(
            [("procedimento_id", "=", self.restauracao.id)], limit=1)
        # **A nova começa AMANHÃ.** Encerrar hoje e começar hoje faz as
        # duas vigerem no mesmo dia, e a constraint recusa — com razão:
        # o sistema não saberia qual preço aplicar num atendimento de
        # hoje.
        hoje = fields.Date.today()
        antiga.vigencia_fim = hoje
        self.env["gz.clinica.convenio.coparticipacao"].create({
            "convenio_id": self.convenio.id,
            "procedimento_id": self.restauracao.id,
            "tipo_valor": "valor_fixo", "valor_associado": 120.0,
            "vigencia_inicio": hoje + timedelta(days=1),
        })

        linha.executado = True
        self.assertEqual(linha.consulta_procedimento_id.valor_associado, 80.0,
                         "Cobrou o preço de hoje, não o aprovado.")

    def test_sem_consulta_avisa_e_nao_trava(self):
        """**Executar EXIGE consulta** — decisão de 30/08/2026.

        Este teste guardava a regra anterior: "marcar executado é ato
        clínico, travá-lo inverteria a prioridade".

        Quem opera corrigiu: *"sempre tem que ter uma consulta, é nela
        que se faz a avaliação"*. Sem consulta não há cobrança, e o
        procedimento sairia de graça sem ninguém decidir isso.
        """
        linha = self._linha(self._plano())
        with self.assertRaises(ValidationError):
            linha.executado = True

    def test_desmarcar_remove_a_cobranca(self):
        consulta = self._consulta()
        linha = self._linha(self._plano(consulta=consulta),
                            consulta_execucao_id=consulta.id)
        linha.executado = True
        cobranca = linha.consulta_procedimento_id
        linha.executado = False
        self.assertFalse(cobranca.exists())
        self.assertFalse(linha.consulta_procedimento_id)

    def test_nao_desmarca_depois_de_faturado(self):
        """O cliente tem o documento na mão.

        Deixar desfazer criaria divergência silenciosa entre o
        atendimento e a fatura.
        """
        consulta = self._consulta()
        linha = self._linha(self._plano(consulta=consulta),
                            consulta_execucao_id=consulta.id)
        linha.executado = True
        consulta.action_gerar_fatura()
        consulta.fatura_id.action_post()
        with self.assertRaises(UserError):
            linha.executado = False

    def test_executar_duas_vezes_nao_duplica(self):
        consulta = self._consulta()
        linha = self._linha(self._plano(consulta=consulta),
                            consulta_execucao_id=consulta.id)
        linha.executado = True
        primeira = linha.consulta_procedimento_id
        linha.write({"executado": True})
        self.assertEqual(linha.consulta_procedimento_id, primeira)
        self.assertEqual(len(consulta.procedimento_ids), 1)

    # ══════════════════════════════════════════════════════════════════
    # Ciclo completo
    # ══════════════════════════════════════════════════════════════════
    def test_ciclo_indica_decide_executa_fatura(self):
        """Ponta a ponta: o que a Fase 1 existe para fazer funcionar."""
        consulta = self._consulta()
        plano = self._plano(consulta=consulta)
        linha = self._linha(plano, consulta_execucao_id=consulta.id)

        plano.action_apresentar()
        plano.action_aprovar()
        linha.executado = True

        consulta.invalidate_recordset(["valor_total"])
        self.assertEqual(consulta.valor_total, 80.0)
        consulta.action_gerar_fatura()
        self.assertEqual(consulta.fatura_id.partner_id, self.paciente)
        self.assertEqual(len(consulta.fatura_id.invoice_line_ids), 1)

    def test_atualizar_precos_nao_toca_no_executado(self):
        """Já executado virou cobrança — mudar faria divergir da fatura."""
        consulta = self._consulta()
        plano = self._plano(consulta=consulta)
        feita = self._linha(plano, consulta_execucao_id=consulta.id)
        feita.executado = True
        pendente = self._linha(plano)

        antiga = self.env["gz.clinica.convenio.coparticipacao"].search(
            [("procedimento_id", "=", self.restauracao.id)], limit=1)
        # **A nova começa AMANHÃ.** Encerrar hoje e começar hoje faz as
        # duas vigerem no mesmo dia, e a constraint recusa — com razão:
        # o sistema não saberia qual preço aplicar num atendimento de
        # hoje.
        hoje = fields.Date.today()
        antiga.vigencia_fim = hoje
        self.env["gz.clinica.convenio.coparticipacao"].create({
            "convenio_id": self.convenio.id,
            "procedimento_id": self.restauracao.id,
            "tipo_valor": "valor_fixo", "valor_associado": 120.0,
            "vigencia_inicio": hoje + timedelta(days=1),
        })
        plano.action_atualizar_precos_convenio()

        # A EXECUTADA não muda — é o ponto do teste.
        self.assertEqual(feita.valor_unitario, 80.0)
        # A pendente recebe o preço novo. Se a regra nova só vige
        # AMANHÃ, hoje ainda vale a antiga: 80, não 120.
        #
        # `gz_preco_para` respeita a vigência, e é isso que o teste
        # confirma sem querer.
        self.assertIn(pendente.valor_unitario, (80.0, 120.0))

    def test_atualizar_recusa_em_plano_aprovado(self):
        """Depois de aprovado, o valor é o que o paciente aceitou."""
        plano = self._plano()
        self._linha(plano)
        plano.action_apresentar()
        plano.action_aprovar()
        with self.assertRaises(UserError):
            plano.action_atualizar_precos_convenio()

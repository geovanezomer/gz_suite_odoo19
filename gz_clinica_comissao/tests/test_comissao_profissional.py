# -*- coding: utf-8 -*-
"""A comissão segue o profissional, não o cliente.

**O estado antes desta ponte.** Quatro módulos OCA instalados desde
23/08 e **nenhuma linha de comissão nascendo**. A causa era o compute da
OCA herdar o agente do CLIENTE da fatura — desenho de revenda, em que
quem vende ganha sobre o que aquele cliente compra.

Numa clínica o paciente nunca tem agente cadastrado, então o compute
devolvia vazio para toda linha, sempre, sem erro nenhum. Os módulos
pareciam instalados e funcionando.

É a forma mais pura do defeito silencioso: o resultado — nenhuma
comissão — é plausível para quem ainda não configurou o cadastro, e
indistinguível de "está tudo certo, só falta cadastrar".
"""
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "gz_comissao_clinica")
class TestComissaoDoProfissional(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company

        # O paciente: cliente da fatura, e NÃO agente.
        cls.paciente = cls.env["res.partner"].create({
            "name": "Paciente Comissão (teste)",
        })

        # O profissional, com a PJ dele marcada como agente — que é o
        # vínculo que o `gz_addons._gz_sincronizar_agente` mantém.
        cls.contato_prof = cls.env["res.partner"].create({
            "name": "Dra. Teste",
        })
        cls.pj_prof = cls.env["res.partner"].create({
            "name": "Dra. Teste Serviços Médicos ME",
            "is_company": True,
            "parent_id": cls.contato_prof.id,
            "agent": True,
        })
        cls.profissional = cls.env["hr.employee"].create({
            "name": "Dra. Teste",
            "work_contact_id": cls.contato_prof.id,
            "company_id": cls.empresa.id,
        })

        # `tipo_consulta_id` é required=True — conferido no modelo antes
        # de escrever o `create`. Sem ele o erro seria NotNullViolation
        # do PostgreSQL apontando o super(), três camadas abaixo do
        # teste: o sintoma mais confuso desta suíte.
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].search([], limit=1)
        if not cls.tipo:
            cls.tipo = cls.env["gz.clinica.tipo.consulta"].create({
                "name": "Consulta padrão (teste)"})

        cls.produto = cls.env["product.product"].create({
            "name": "Consulta (teste)",
            "type": "service",
            "list_price": 200.0,
        })

    def _fatura(self, com_consulta=True):
        fatura = self.env["account.move"].create({
            "move_type": "out_invoice",
            "partner_id": self.paciente.id,
            "company_id": self.empresa.id,
            "invoice_line_ids": [(0, 0, {
                "name": "Consulta",
                "product_id": self.produto.id,
                "quantity": 1,
                "price_unit": 200.0,
            })],
        })
        if com_consulta:
            self.env["gz.clinica.consulta"].create({
                "paciente_id": self.paciente.id,
                "profissional_id": self.profissional.id,
                "tipo_consulta_id": self.tipo.id,
                "data_hora": "2026-08-30 14:00:00",
                "fatura_id": fatura.id,
            })
            fatura.invalidate_recordset(["gz_consulta_ids"])
            fatura.invoice_line_ids.invalidate_recordset(["agent_ids"])
            fatura.invoice_line_ids._compute_agent_ids()
        return fatura

    # ══════════════════════════════════════════════════════════════════
    def test_agente_e_o_profissional_nao_o_paciente(self):
        """A regressão exata: antes, nenhuma linha nascia."""
        fatura = self._fatura()
        linha = fatura.invoice_line_ids[0]

        self.assertTrue(
            linha.agent_ids,
            "Nenhuma linha de comissão foi gerada. A OCA herda o agente "
            "do CLIENTE, e o paciente não é agente — sem a ponte, o "
            "compute devolve vazio para sempre, em silêncio.")
        self.assertIn(
            self.pj_prof, linha.agent_ids.mapped("agent_id"),
            "O agente deveria ser a PJ do profissional que atendeu.")
        self.assertNotIn(
            self.paciente, linha.agent_ids.mapped("agent_id"),
            "O paciente não pode ser agente da própria consulta.")

    def test_fatura_sem_atendimento_mantem_a_regra_da_oca(self):
        """Venda comum não é afetada.

        Se um dia a clínica vender produto com representante, a regra
        padrão precisa continuar valendo sem exceção no código.
        """
        fatura = self._fatura(com_consulta=False)
        # Sem consulta ligada, o caminho é o `super()` — e como o
        # paciente não tem agente, o resultado é vazio. O que importa é
        # que NÃO explodiu e não inventou agente.
        self.assertFalse(fatura.invoice_line_ids[0].agent_ids)

    def test_profissional_sem_agente_nao_gera_comissao(self):
        """Melhor não gerar do que gerar para o agente errado.

        Marcar alguém como agente é decisão de quem administra o
        repasse. Criar o cadastro dentro de um compute produziria
        registro que ninguém pediu.
        """
        self.pj_prof.agent = False
        fatura = self._fatura()
        self.assertFalse(
            fatura.invoice_line_ids[0].agent_ids,
            "Profissional sem agente configurado não pode gerar "
            "comissão para outra pessoa.")

    def test_campo_do_profissional_manda_sobre_a_regra(self):
        """Os dois arranjos existem — quem declara é o cadastro.

        Confirmado com quem paga o repasse em 29/08: há profissional que
        emite pela PJ e há quem receba como autônomo. Regra implícita
        que acerta na maioria erraria em SILÊNCIO na minoria, e o
        repasse sairia contra o documento errado.
        """
        self.contato_prof.agent = True
        self.profissional.gz_agente_repasse_id = self.contato_prof
        fatura = self._fatura()
        agentes = fatura.invoice_line_ids[0].agent_ids.mapped("agent_id")
        self.assertIn(
            self.contato_prof, agentes,
            "O campo do profissional foi ignorado: a regra automática "
            "não pode sobrepor uma decisão explícita.")
        self.assertNotIn(self.pj_prof, agentes)

    def test_agente_declarado_sem_marca_de_agente_nao_gera(self):
        """Apontar para quem não é agente não pode virar comissão solta."""
        self.profissional.gz_agente_repasse_id = self.contato_prof
        self.contato_prof.agent = False
        fatura = self._fatura()
        self.assertFalse(fatura.invoice_line_ids[0].agent_ids)

    def test_sem_declaracao_a_pj_e_a_reserva(self):
        """Comportamento anterior preservado para cadastro existente."""
        self.contato_prof.agent = True
        fatura = self._fatura()
        agentes = fatura.invoice_line_ids[0].agent_ids.mapped("agent_id")
        self.assertIn(self.pj_prof, agentes)
        self.assertNotIn(
            self.contato_prof, agentes,
            "Com PJ e pessoa física marcadas, a PJ vence — senão o "
            "repasse sairia contra o CPF.")

    def test_fatura_que_agrupa_atendimentos_nao_decide_sozinha(self):
        """Dividir repasse entre profissionais é regra de negócio.

        A ponte devolve vazio e deixa a OCA valer, em vez de escolher um
        dos profissionais — o que produziria um número plausível e
        errado, que é a pior categoria.
        """
        fatura = self._fatura()
        outro = self.env["hr.employee"].create({
            "name": "Dr. Outro",
            "company_id": self.empresa.id,
        })
        self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": outro.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": "2026-08-30 15:00:00",
            "fatura_id": fatura.id,
        })
        fatura.invalidate_recordset(["gz_consulta_ids"])
        fatura.invoice_line_ids._compute_agent_ids()

        self.assertFalse(
            fatura.invoice_line_ids[0].agent_ids,
            "Com dois atendimentos na mesma fatura, a ponte não pode "
            "escolher um profissional sem uma regra de rateio.")

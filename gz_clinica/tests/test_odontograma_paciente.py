# -*- coding: utf-8 -*-
"""Odontograma por paciente e as regras de execução do plano.

**Decisões de 30/08/2026, de quem opera:**

- um odontograma por PACIENTE, atualizado — não um por consulta;
- executar SEMPRE exige consulta ("é nela que se faz a avaliação");
- mas nem toda consulta gera plano, procedimento ou fatura.

As duas últimas parecem contraditórias e não são: exigir consulta para
executar não é exigir execução para encerrar consulta.
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import UserError, ValidationError


@tagged("post_install", "-at_install", "gz_odonto_paciente")
class TestOdontogramaPaciente(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Odonto = cls.env["gz.clinica.odontograma"]
        cls.paciente = cls.env["res.partner"].create(
            {"name": "Paciente Odonto (teste)", "is_paciente": True})
        cls.prof = cls.env["hr.employee"].create(
            {"name": "Dentista (teste)"})
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].search([], limit=1) or \
            cls.env["gz.clinica.tipo.consulta"].create(
                {"name": "Tipo Odonto (teste)"})

    def _odonto(self, paciente=None):
        """`consulta_id` é `required` no odontograma.

        14 casos falhavam com `NotNullViolation`. Mesmo caso da
        triagem: o teste criava solto, e o modelo nunca permitiu.
        """
        alvo = paciente or self.paciente
        return self.Odonto.create({
            "paciente_id": alvo.id,
            "profissional_id": self.prof.id,
            "consulta_id": self._consulta(alvo).id,
        })

    #: Contador de horário, para as consultas de teste não
    #: colidirem.
    #:
    #: A constraint de sobreposição de agenda é REAL e está certa — o
    #: profissional não atende dois ao mesmo tempo. Os testes criavam
    #: várias consultas com `Datetime.now()`, todas no mesmo instante,
    #: e a constraint recusava a partir da segunda.
    _gz_slot = 0

    def _gz_proximo_horario(self):
        """Um horário livre a cada chamada.

        Uma hora de intervalo: mais que qualquer duração de consulta
        que a clínica pratica, então não há sobreposição possível.
        """
        type(self)._gz_slot += 1
        return fields.Datetime.now() + timedelta(hours=self._gz_slot)

    def _consulta(self, paciente=None):
        return self.env["gz.clinica.consulta"].create({
            "paciente_id": (paciente or self.paciente).id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": self._gz_proximo_horario(),
        })

    # ══════════════════════════════════════════════════════════════════
    # Um por paciente
    # ══════════════════════════════════════════════════════════════════
    def test_novo_aposenta_o_anterior(self):
        """A regressão da decisão A.

        Antes eram N odontogramas por paciente, e "como está a boca
        dele hoje?" exigia achar o mais recente por data.
        """
        primeiro = self._odonto()
        self.assertTrue(primeiro.gz_vigente)
        segundo = self._odonto()
        primeiro.invalidate_recordset(["gz_vigente"])
        self.assertFalse(primeiro.gz_vigente)
        self.assertTrue(segundo.gz_vigente)

    def test_historico_nao_e_apagado(self):
        """O anterior vira histórico, não sumiço.

        É registro clínico: diz como a boca estava naquela data.
        """
        primeiro = self._odonto()
        self._odonto()
        self.assertTrue(primeiro.exists())

    def test_dois_vigentes_e_recusado(self):
        primeiro = self._odonto()
        segundo = self._odonto()
        with self.assertRaises(ValidationError):
            primeiro.gz_vigente = True
        self.assertTrue(segundo.gz_vigente)

    def test_pacientes_diferentes_tem_o_seu(self):
        outro = self.env["res.partner"].create(
            {"name": "Outro Odonto (teste)", "is_paciente": True})
        self._odonto()
        self.assertTrue(self._odonto(outro).exists())

    def test_gz_do_paciente_traz_o_vigente(self):
        """O método que as telas devem usar.

        Buscar o mais recente por data funciona até alguém corrigir a
        data de um registro antigo — e aí a tela mostra o odontograma
        errado sem erro nenhum.
        """
        self._odonto()
        atual = self._odonto()
        self.assertEqual(self.Odonto.gz_do_paciente(self.paciente), atual)

    def test_gz_do_paciente_cria_quando_pedido(self):
        """Precisa de consulta: o odontograma nasce de um atendimento.

        `consulta_id` é `required` no modelo. Criar solto produziria um
        registro que ninguém sabe de quando é.
        """
        self._consulta()
        novo = self.Odonto.gz_do_paciente(self.paciente, criar=True)
        self.assertTrue(novo.exists())
        self.assertTrue(novo.gz_vigente)

    def test_gz_do_paciente_recusa_sem_atendimento(self):
        """E a recusa explica o que fazer.

        "Agende ou registre o atendimento primeiro" é acionável;
        `NotNullViolation` não é.
        """
        sem_consulta = self.env["res.partner"].create(
            {"name": "Sem atendimento (teste)", "is_paciente": True})
        with self.assertRaises(UserError):
            self.Odonto.gz_do_paciente(sem_consulta, criar=True)

    def test_arquivar_e_recomecar(self):
        antigo = self._odonto()
        acao = antigo.action_gz_arquivar_e_recomecar()
        antigo.invalidate_recordset(["gz_vigente"])
        self.assertFalse(antigo.gz_vigente)
        self.assertTrue(self.Odonto.browse(acao["res_id"]).gz_vigente)

    # ══════════════════════════════════════════════════════════════════
    # Execução exige consulta
    # ══════════════════════════════════════════════════════════════════
    def _plano_com_linha(self, consulta=None):
        produto = self.env["product.product"].create({
            "name": "Restauração Odonto (teste)", "type": "service",
            "list_price": 250.0,
        })
        proc = self.env["gz.clinica.procedimento"].create({
            "name": "Restauração Odonto (teste)", "tipo": "odontologico",
            "valor": 250.0, "product_id": produto.id,
        })
        plano = self.env["gz.clinica.plano.tratamento"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "consulta_id": consulta.id if consulta else False,
        })
        linha = self.env["gz.clinica.plano.tratamento.linha"].create({
            "plano_id": plano.id, "procedimento_id": proc.id,
            "descricao": "Restauração", "quantidade": 1.0,
        })
        return plano, linha

    def test_executar_sem_consulta_e_recusado(self):
        """Decisão D: "sempre tem que ter uma consulta".

        A versão anterior avisava no chatter e seguia. A regra é do
        negócio: sem consulta não há cobrança, e o procedimento sai de
        graça sem ninguém decidir isso.
        """
        _plano, linha = self._plano_com_linha()
        with self.assertRaises(ValidationError):
            linha.executado = True

    def test_executar_com_consulta_passa(self):
        consulta = self._consulta()
        _plano, linha = self._plano_com_linha(consulta)
        linha.consulta_execucao_id = consulta.id
        linha.executado = True
        self.assertTrue(linha.executado)

    # ══════════════════════════════════════════════════════════════════
    # Consulta sem cobrança é caso NORMAL
    # ══════════════════════════════════════════════════════════════════
    def test_consulta_so_com_receita_nao_e_pendencia(self):
        """"Às vezes a pessoa vai ao médico, faz uma consulta e o médico
        dá uma receita. Não tem procedimentos, nem gera coparticipação,
        nem faturas."

        Sem o texto, a recepção olha um atendimento sem valor e se
        pergunta se esqueceu de lançar algo.
        """
        consulta = self._consulta()
        consulta.estado = "finalizada"
        consulta.invalidate_recordset(
            ["gz_fatura_pendente", "gz_sem_cobranca_motivo"])
        self.assertFalse(consulta.gz_fatura_pendente)
        self.assertIn("Só consulta", consulta.gz_sem_cobranca_motivo)

    def test_tudo_incluido_explica(self):
        consulta = self._consulta()
        produto = self.env["product.product"].create({
            "name": "Consulta incluída Odonto (teste)", "type": "service"})
        proc = self.env["gz.clinica.procedimento"].create({
            "name": "Consulta incluída Odonto (teste)", "tipo": "medico",
            "valor": 150.0, "product_id": produto.id})
        self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": proc.id,
            "valor_associado": 0.0, "tipo_valor": "incluido"})
        consulta.estado = "finalizada"
        consulta.invalidate_recordset(["gz_sem_cobranca_motivo"])
        self.assertIn("incluído", consulta.gz_sem_cobranca_motivo)

    def test_isento_explica(self):
        consulta = self._consulta()
        consulta.isento_fatura = True
        consulta.estado = "finalizada"
        consulta.invalidate_recordset(["gz_sem_cobranca_motivo"])
        self.assertIn("Isento", consulta.gz_sem_cobranca_motivo)

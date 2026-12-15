# -*- coding: utf-8 -*-
"""Voucher aplicado à mão, e o repasse que não cai por desconto.

**Decisões de 30/08/2026:**

- o voucher zera a linha, mas **só com o código digitado** — nunca
  automático, porque o paciente pode desistir antes de usar;
- **desconto da clínica NÃO retira o repasse do profissional**. Quem
  executou fez o mesmo trabalho, e voucher é liberalidade da casa;
- indicar dá **número extra** no sorteio.

O segundo é o que mais importa proteger. A base fica gravada na linha do
atendimento (`gz_base_comissao`, "Base do repasse (antes do voucher)") e é
lida pelo repasse da clínica (`gz_clinica_repasse`, regra com base
"cobrado"). A sobrescrita antiga em `account.move.line` para a comissão OCA
era código morto — a OCA chama o cálculo na linha do AGENTE — e saiu no
upgrade clínico (Q7, 12/10/2026).
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import UserError


@tagged("post_install", "-at_install", "gz_voucher")
class TestVoucherComissao(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.empresa = cls.env.company
        cls.empresa.gz_habilitar_financeiro = True
        cls.Resgate = cls.env["gz.clinica.resgate"]

        cls.paciente = cls.env["res.partner"].create(
            {"name": "Pac Voucher (teste)", "is_paciente": True})
        cls.outro = cls.env["res.partner"].create(
            {"name": "Outro Voucher (teste)", "is_paciente": True})
        cls.prof = cls.env["hr.employee"].create(
            {"name": "Prof Voucher (teste)"})
        cls.tipo = cls.env["gz.clinica.tipo.consulta"].search([], limit=1) or \
            cls.env["gz.clinica.tipo.consulta"].create(
                {"name": "Tipo Voucher (teste)"})
        produto = cls.env["product.product"].create({
            "name": "Eletro Voucher (teste)", "type": "service",
            "list_price": 100.0})
        cls.proc = cls.env["gz.clinica.procedimento"].create({
            "name": "Eletro Voucher", "tipo": "medico",
            "valor": 100.0, "product_id": produto.id})

    #: Contador de horário — a constraint de sobreposição de agenda é
    #: real e está certa: o profissional não atende dois ao mesmo
    #: tempo. Sem isto, a segunda consulta de teste é recusada.
    _gz_slot = 0

    def _gz_proximo_horario(self):
        """Um horário livre a cada chamada.

        Uma hora de intervalo: mais que qualquer duração de consulta
        que a clínica pratica, então não há sobreposição possível.
        """
        type(self)._gz_slot += 1
        return fields.Datetime.now() + timedelta(hours=self._gz_slot)

    def _linha(self):
        consulta = self.env["gz.clinica.consulta"].create({
            "paciente_id": self.paciente.id,
            "profissional_id": self.prof.id,
            "tipo_consulta_id": self.tipo.id,
            "data_hora": self._gz_proximo_horario(),
            "company_id": self.empresa.id,
        })
        return self.env["gz.clinica.consulta.procedimento"].create({
            "consulta_id": consulta.id, "procedimento_id": self.proc.id,
            "valor_associado": 35.0, "valor_particular": 100.0,
            "valor_beneficio": 65.0, "tipo_valor": "valor_fixo",
        })

    def _voucher(self, paciente=None):
        recompensa = self.env["gz.clinica.recompensa"].search([], limit=1) or \
            self.env["gz.clinica.recompensa"].create(
                {"name": "Recompensa Voucher (teste)", "pontos": 100})
        # `pontos` é `required` no resgate — é quanto foi debitado do
        # saldo, e o modelo não deriva da recompensa: o valor fica
        # congelado no momento do resgate, porque a recompensa pode
        # mudar de preço depois.
        resgate = self.Resgate.create({
            "paciente_id": (paciente or self.paciente).id,
            "recompensa_id": recompensa.id,
            "pontos": recompensa.pontos or 100,
        })
        # O código nasce no `create` — não há mais botão de confirmar.
        return resgate

    # ══════════════════════════════════════════════════════════════════
    # Código
    # ══════════════════════════════════════════════════════════════════
    def test_confirmar_gera_codigo(self):
        v = self._voucher()
        self.assertTrue(v.codigo)
        self.assertEqual(len(v.codigo), 8)

    def test_codigo_evita_caracteres_ambiguos(self):
        """O associado dita o código para a recepção.

        O, I, 0 e 1 geram a maior parte dos erros de transcrição.
        """
        for _ in range(5):
            codigo = self.Resgate._gz_gerar_codigo()
            for c in "OI01":
                self.assertNotIn(c, codigo)

    def test_codigo_e_unico(self):
        codigos = {self.Resgate._gz_gerar_codigo() for _ in range(30)}
        self.assertEqual(len(codigos), 30)

    # ══════════════════════════════════════════════════════════════════
    # Aplicação manual
    # ══════════════════════════════════════════════════════════════════
    def test_aplicar_zera_a_linha(self):
        linha = self._linha()
        v = self._voucher()
        self.Resgate.gz_aplicar_codigo(v.codigo, linha)
        linha.invalidate_recordset()
        self.assertEqual(linha.valor_associado, 0.0)
        self.assertEqual(linha.gz_valor_antes_voucher, 35.0)

    def test_codigo_inexistente_explica(self):
        """A recepção precisa saber POR QUE não funcionou."""
        with self.assertRaises(UserError):
            self.Resgate.gz_aplicar_codigo("ZZZZ9999", self._linha())

    def test_voucher_ja_usado_e_recusado(self):
        linha = self._linha()
        v = self._voucher()
        self.Resgate.gz_aplicar_codigo(v.codigo, linha)
        with self.assertRaises(UserError):
            self.Resgate.gz_aplicar_codigo(v.codigo, self._linha())

    def test_voucher_de_outro_associado_e_recusado(self):
        v = self._voucher(paciente=self.outro)
        with self.assertRaises(UserError):
            self.Resgate.gz_aplicar_codigo(v.codigo, self._linha())

    def test_nao_aplica_depois_de_faturado(self):
        linha = self._linha()
        linha.consulta_id.action_gerar_fatura()
        v = self._voucher()
        with self.assertRaises(UserError):
            self.Resgate.gz_aplicar_codigo(v.codigo, linha)

    def test_cancelar_devolve_o_valor(self):
        linha = self._linha()
        v = self._voucher()
        self.Resgate.gz_aplicar_codigo(v.codigo, linha)
        # **Volta ao estado anterior antes de cancelar.**
        #
        # O modelo recusa cancelar voucher já UTILIZADO — regra certa:
        # o serviço foi prestado com desconto, e desfazer só o crédito
        # deixaria a clínica no prejuízo.
        #
        # O caso legítimo é o estorno, que devolve o resgate a
        # `disponivel` primeiro.
        v.sudo().write({"estado": "disponivel"})
        v.action_cancelar()
        linha.invalidate_recordset()
        self.assertEqual(linha.valor_associado, 35.0)

    # ══════════════════════════════════════════════════════════════════
    # A BASE DO REPASSE — o que mais importa proteger
    # ══════════════════════════════════════════════════════════════════
    def test_base_da_comissao_ignora_o_voucher(self):
        """A regressão exata.

        Sem isto, o repasse percentual sobre o cobrado calcularia sobre
        zero e o profissional descobriria no fim do mês.

        Quem executou o procedimento fez o mesmo trabalho — voucher é
        liberalidade da CLÍNICA, e transferir o custo da promoção para
        quem não a decidiu é injusto.
        """
        linha = self._linha()
        v = self._voucher()
        self.Resgate.gz_aplicar_codigo(v.codigo, linha)
        linha.invalidate_recordset(["gz_base_comissao"])
        self.assertEqual(linha.valor_associado, 0.0)
        self.assertEqual(linha.gz_base_comissao, 35.0)

    def test_base_sem_voucher_e_o_valor_normal(self):
        linha = self._linha()
        self.assertEqual(linha.gz_base_comissao, 35.0)

    def test_base_multiplica_pela_quantidade(self):
        linha = self._linha()
        linha.quantidade = 2.0
        linha.invalidate_recordset(["gz_base_comissao"])
        self.assertEqual(linha.gz_base_comissao, 70.0)

    # ══════════════════════════════════════════════════════════════════
    # Número extra no sorteio
    # ══════════════════════════════════════════════════════════════════
    def test_indicacao_confirmada_gera_numero_extra(self):
        sorteio = self.env["gz.clinica.sorteio"].create({
            "name": "Sorteio Voucher (teste)",
            "premio": "Prêmio",
            "data_sorteio": fields.Datetime.now(),
            "estado": "aberto",
        })
        indicacao = self.env["gz.clinica.indicacao"].create({
            "indicador_id": self.paciente.id,
            "indicado_nome": "Amigo Indicado (teste)",
        })
        indicacao.write({"estado": "confirmada"})
        self.assertTrue(indicacao.gz_numero_sorteio_id)
        self.assertTrue(indicacao.gz_numero_sorteio_id.gz_extra)
        self.assertEqual(indicacao.gz_numero_sorteio_id.sorteio_id, sorteio)

    def test_extra_convive_com_o_numero_base(self):
        """A constraint `unique(sorteio, paciente)` foi trocada.

        Ela existia para quem tem dois vínculos não concorrer em dobro
        sem ter feito nada. Indicar É fazer algo.
        """
        sorteio = self.env["gz.clinica.sorteio"].create({
            "name": "Sorteio Extra (teste)", "premio": "P",
            "data_sorteio": fields.Datetime.now(), "estado": "aberto",
        })
        Numero = self.env["gz.clinica.sorteio.numero"]
        Numero.create({"sorteio_id": sorteio.id,
                       "paciente_id": self.paciente.id, "numero": "111111"})
        extra = Numero.create({"sorteio_id": sorteio.id,
                               "paciente_id": self.paciente.id,
                               "numero": "222222", "gz_extra": True})
        self.assertTrue(extra.exists())

    def test_dois_numeros_BASE_continuam_recusados(self):
        sorteio = self.env["gz.clinica.sorteio"].create({
            "name": "Sorteio Base (teste)", "premio": "P",
            "data_sorteio": fields.Datetime.now(), "estado": "aberto",
        })
        Numero = self.env["gz.clinica.sorteio.numero"]
        Numero.create({"sorteio_id": sorteio.id,
                       "paciente_id": self.paciente.id, "numero": "333333"})
        with self.assertRaises(Exception):
            Numero.create({"sorteio_id": sorteio.id,
                           "paciente_id": self.paciente.id,
                           "numero": "444444"})

    def test_sem_sorteio_aberto_nao_trava_a_indicacao(self):
        """Indicar é o ato principal.

        Travá-lo porque o sorteio do mês ainda não foi aberto
        inverteria a prioridade.
        """
        indicacao = self.env["gz.clinica.indicacao"].create({
            "indicador_id": self.paciente.id,
            "indicado_nome": "Sem sorteio (teste)",
        })
        indicacao.write({"estado": "confirmada"})
        self.assertTrue(indicacao.exists())


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_t9")
class TestVoucherSemComissaoOca(TransactionCase):
    """Q7 do upgrade clínico: o `gz_clinica_comissao` foi aposentado.

    A sobrescrita de `_get_commission_amount` em `account.move.line` nunca
    rodou: a OCA chama o cálculo na linha do AGENTE
    (`account_commission_oca/models/account_move.py:181-184`). Código morto
    que dizia proteger a comissão do voucher, sem proteger nada.
    """

    def test_12_account_move_line_sem_base_de_comissao_da_oca(self):
        linha_fatura = self.env["account.move.line"]
        self.assertFalse(
            hasattr(linha_fatura, "_gz_base_comissao_sem_voucher"),
            "a classe morta AccountMoveLine voltou ao voucher_desconto.py")
        origem = "odoo.addons.gz_clinica.models.voucher_desconto"
        self.assertFalse(
            [c for c in type(linha_fatura).mro() if c.__module__ == origem],
            "voucher_desconto.py ainda estende account.move.line")

    def test_rotulo_da_base_e_do_repasse(self):
        """A base continua no atendimento; quem a lê é o repasse."""
        campo = self.env["gz.clinica.consulta.procedimento"]._fields[
            "gz_base_comissao"]
        self.assertEqual(campo.string, "Base do repasse (antes do voucher)")

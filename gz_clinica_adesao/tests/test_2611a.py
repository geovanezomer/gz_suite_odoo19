# -*- coding: utf-8 -*-
"""2611a (conselho de 02/11/2026 + decisões do dono): o que o autoatendimento faz por baixo da
Gestão de Contratos.

* aprovar e recusar/encerrar pelo assistente são cliques da equipe — a mensagem ao associado sai
  como envio MANUAL (no WhatsApp restrito, o automático ficava retido e a recepção prometia o
  "aprovado" que não chegava);
* "Usar o cadastro existente" na linha em "Conferir na recepção": o paciente do CPF sem família
  ativa entra AGUARDANDO na família do titular (sem duplicar o cadastro); dependente de outro
  titular é recusado com o caminho (excluir lá, incluir aqui — decisão 4 do dono);
* o pedido "pendente" que ainda tem termo a assinar não recebe prazo, tarefa nem "atrasada" até a
  assinatura (decisão 3, delegada ao conselho);
* o Reenviar do termo que NÃO saiu gera o termo novo (antes: "não há termo esperando").

Vermelhos contra `entrega-2610o`: o "aprovado" e o "recusado" nascem "restrito"; o método da linha
não existe; o pedido com termo a assinar ganhava prazo e tarefa; o Reenviar recusava."""
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_conferencia import _Cenario, so_digitos
from odoo.addons.gz_clinica.tests.fabrica import cpf as _cpf
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_2611a")
class Test2611aAdesao(GzClinicaTestCase, _Cenario):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar()

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "restrito")
        self._simular_whatsapp()

    def _paciente(self, nome="Bruno Já Paciente Souza", base="712348801"):
        """Paciente que já existe (CPF válido), sem família ativa."""
        return self.env["res.partner"].create({
            "name": nome, "is_paciente": True, "vat": _cpf(base),
            "data_nascimento": "2015-05-10"})

    def _linha_conferencia(self, pedido, pessoa):
        return self.env["gz.clinica.adesao.dependente"].sudo().create({
            "adesao_id": pedido.id, "nome": pessoa.name, "cpf": so_digitos(pessoa.vat),
            "data_nascimento": pessoa.data_nascimento, "sexo": "M", "parentesco": "filho",
            "situacao": "conferencia",
            "motivo": "Já existe um paciente com este CPF: a recepção confere antes de ligar."})

    # ── envio manual ───────────────────────────────────────────────────
    def test_aprovar_manda_o_aprovado_como_envio_manual(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Manual Lima"],
                              termo="assinado")
        pedido.with_user(self.sec_a).action_aprovar()
        aprovado = pedido.envio_ids.filtered(lambda e: e.momento == "aprovado")
        self.assertTrue(aprovado, "o aprovado nasceu na fila")
        self.assertTrue(aprovado.manual, "o clique da equipe é envio manual")
        self.assertNotEqual(aprovado.estado, "restrito", "no modo restrito ele sai")

    def test_recusar_pelo_assistente_manda_como_envio_manual(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Recusa Lima"],
                              termo="assinado")
        assistente = self.env["gz.clinica.adesao.recusar"].with_user(self.sec_a).create({
            "adesao_id": pedido.id, "acao": "recusar",
            "motivo": "A conta de luz está no nome de outra pessoa."})
        assistente.action_recusar()
        recusado = pedido.envio_ids.filtered(lambda e: e.momento == "recusado")
        self.assertTrue(recusado.manual)
        self.assertNotEqual(recusado.estado, "restrito")

    # ── "Usar o cadastro existente" ───────────────────────────────────
    def test_usar_cadastro_existente_liga_sem_duplicar(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Antes Lima"],
                              termo="assinado")
        pessoa = self._paciente()
        linha = self._linha_conferencia(pedido, pessoa)
        _p, situacao, _t = linha._gz_cadastro_existente_situacao()
        self.assertEqual(situacao, "pode")
        with self.assertRaisesRegex(UserError, "Conferir na recepção"):
            pedido.with_user(self.sec_a).action_aprovar()
        antes = self.env["res.partner"].search_count([("vat", "=", pessoa.vat)])
        linha.with_user(self.sec_a).action_gz_usar_cadastro_existente()
        self.assertEqual(linha.situacao, "aguardando")
        self.assertEqual(linha.partner_id, pessoa, "o cadastro que já existia")
        self.assertEqual(self.env["res.partner"].search_count([("vat", "=", pessoa.vat)]), antes)
        vinculo = linha.vinculo_id
        self.assertEqual((vinculo.paciente_id, vinculo.titular_id, vinculo.ativo,
                          vinculo.aguardando_aprovacao),
                         (pessoa, self.titular_a, False, True))
        self.assertIn(vinculo, pedido.vinculo_ids)

    def test_dependente_de_outra_familia_nao_e_ligado(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Outra Lima"],
                              termo="assinado")
        pessoa = self._paciente("Caio Outra Família", "712348802")
        outro_titular = self.env["res.partner"].create({
            "name": "Tito Outro Titular", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("712348803")})
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": outro_titular.id, "convenio_id": self.coop_a.id,
            "numero_identificacao": "UC-OUTRA-2611"})
        self.env["gz.clinica.paciente.convenio"].sudo().create({
            "paciente_id": pessoa.id, "convenio_id": self.coop_a.id,
            "tipo_titularidade": "dependente", "titular_id": outro_titular.id,
            "numero_identificacao": "UC-OUTRA-2611"})
        linha = self._linha_conferencia(pedido, pessoa)
        _p, situacao, texto = linha._gz_cadastro_existente_situacao()
        self.assertEqual(situacao, "outra")
        self.assertIn("exclua da família atual", texto)
        with self.assertRaisesRegex(UserError, "dependente de outro titular"):
            linha.with_user(self.sec_a).action_gz_usar_cadastro_existente()
        self.assertEqual(linha.situacao, "conferencia")

    # ── decisão 3: sem alarme antes da assinatura ──────────────────────
    def test_pendente_com_termo_a_assinar_nao_ganha_prazo_nem_tarefa(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Motivo Lima"],
                              termo="em_assinatura", estado="pendente")
        pedido.write({"prazo_em": False})
        pedido.activity_ids.unlink()
        pedido._gz_avisar_envio()
        self.assertFalse(pedido.prazo_em, "sem prazo de conferir antes da assinatura")
        self.assertFalse(pedido.activity_ids, "sem tarefa de conferir antes da assinatura")
        self.assertFalse(pedido.envio_ids.filtered(lambda e: e.momento == "resp_conferir"))
        # o mesmo pedido com tudo assinado: o aviso de conferir vale (o caminho de antes)
        pedido._gz_avisar_envio(assinado=True)
        self.assertTrue(pedido.prazo_em, "assinado, o prazo de conferir nasce")

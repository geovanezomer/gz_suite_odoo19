# -*- coding: utf-8 -*-
"""E5 do motor de família (obra ARQ, F3, etapa 3): o BALCÃO pelo motor.

Cada teste falha no código antigo (`0a16b03`): lá o balcão gerava o termo e conferia as regras por
conta própria — sem a ação do motor no termo, sem a recusa `termo_aberto` no motor, com o papel
"recepcao" para qualquer usuário do balcão, com o "Editar contrato" fora do motor (sem a marca da
troca no mesmo termo), com a mudança de titular deixando o termo de saída aberto (R2) e com o
cancelamento assinado fora do motor (R3)."""
import secrets

from odoo.tests import HttpCase, new_test_user, tagged

from odoo.addons.gz_clinica.models.familia_ator import Ator as AtorMotor
from odoo.addons.gz_clinica.models.gz_marcas import MARCA
from odoo.addons.gz_clinica_adesao.models.adesao import so_digitos

from ..models.ator import Ator
from .test_0512_integ import _Integ
from .test_o4a_porta import TestO4aVirarTitular, _texto

A_ASSINAR = ("rascunho", "gerado", "em_assinatura")


@tagged("post_install", "-at_install", "gz_f3_e5", "gz_portal_recepcao")
class TestF3E5Balcao(_Integ, HttpCase):

    def _ator(self):
        return Ator(self.recep, self.unidade, self.unidade)

    def _motor_ator(self, usuario=None):
        return AtorMotor.balcao(usuario or self.recep, self.unidade)

    def _saida(self, tipo, motivo, dependentes):
        Saida = self.env["gz.recepcao.saida"].with_user(self.recep).sudo()
        resultado = Saida._gz_salvar(
            self._ator(), tipo, so_digitos(self.vinculo.paciente_id.vat), motivo, dependentes,
            {}, False, secrets.token_urlsafe(24))
        self.assertTrue(resultado["ok"], resultado["erro"])
        return resultado["termo"].sudo()

    def _evento(self, vinculo, tipo):
        vinculo.invalidate_recordset()
        return vinculo.sudo().evento_ids.filtered(lambda e: e.tipo == tipo)

    # ── o papel do balcão ─────────────────────────────────────────────
    def test_o_papel_do_balcao_e_conferido_no_banco(self):
        """Só quem é da Gestão de Contratos tem o papel "recepcao" no motor (antes: todo
        `Ator.balcao`, fosse quem fosse)."""
        Familia = self.env["gz.clinica.familia"].sudo()
        portal = new_test_user(self.env, login="f3e5_portal", groups="base.group_portal")
        self.assertEqual(Familia._gz_ator_papeis(self._motor_ator(portal)), set())
        self.assertEqual(Familia._gz_ator_papeis(self._motor_ator()), {"recepcao"})
        previa = Familia.previa("excluir", self.lia, self._motor_ator(portal), {})
        self.assertFalse(previa["pode"])
        self.assertEqual(previa["recusa"]["codigo"], "so_recepcao")

    # ── sair pelo próprio: o motor faz, o termo aberto trava as saídas ──
    def test_sair_pelo_proprio_pelo_motor_e_o_termo_aberto_no_motor(self):
        janela = _texto(self._abrir(self._janela(self.davi)))
        self.assertIn("sem multa e sem gastar troca da família", janela)
        self.assertNotIn("substituição", janela)
        termo = self._gerar(self.davi)
        self.assertEqual(termo.gz_motor_acao, "sair_proprio", "a ação do motor fica no termo")
        self.assertTrue(termo.gz_rc_pelo_proprio)
        # a recusa do termo aberto é do MOTOR, para toda saída da família e em todo canal
        Familia = self.env["gz.clinica.familia"].sudo()
        previa = Familia.previa("excluir", self.lia, self._motor_ator(), {})
        self.assertEqual(previa["recusa"]["codigo"], "termo_aberto")
        self.assertIn(termo.name, previa["recusa"]["texto"])
        self.assertIn("Já existe o termo %s desta família esperando a assinatura" % termo.name,
                      _texto(self._abrir(self._janela(self.davi))))
        # assinado: a saída é a do motor (o evento leva o canal "termo")
        self.assertEqual(self._anexar(termo).status_code, 303)
        self.davi.invalidate_recordset()
        self.assertFalse(self.davi.ativo)
        self.assertEqual(self._evento(self.davi, "exclusao").canal, "termo")

    def test_versao_da_tela_que_mudou_recusa(self):
        """A confirmação leva a versão da prévia do motor; a família mudou → recusa, nada nasce."""
        Familia = self.env["gz.recepcao.familia"].with_user(self.recep).sudo()
        velha = Familia._gz_janela_sair_proprio(self.unidade, self.vinculo, self.davi)["versao"]
        self.assertTrue(velha)
        self.lia.sudo().with_context(gz_motivo="teste E5").write({"ativo": False})
        resultado = Familia._gz_sair_proprio(self._ator(), self.vinculo, self.davi, "1",
                                             secrets.token_urlsafe(24), versao=velha)
        self.assertFalse(resultado["ok"])
        self.assertIn("O contrato mudou", resultado["erro"])
        self.assertTrue(self.davi.ativo)

    # ── tirar dependente (FR14): vários num termo, pelo motor ────────────
    def test_tirar_dois_num_termo_pelo_motor(self):
        termo = self._saida("exclusao", "pedido_titular", [self.lia.id, self.davi.id])
        self.assertEqual(termo.gz_motor_acao, "excluir")
        self.assertEqual(termo.dependente_vinculo_ids, self.lia | self.davi)
        self.assertTrue(self.lia.ativo and self.davi.ativo, "valem quando o titular assinar")
        self.assertEqual(self._anexar(termo).status_code, 303)
        for vinculo in (self.lia, self.davi):
            vinculo.invalidate_recordset()
            self.assertFalse(vinculo.ativo)
            self.assertEqual(self._evento(vinculo, "exclusao").canal, "termo")

    # ── R2: mudar de titular encerra o termo de saída aberto dela ────────
    def test_r2_mudar_de_titular_encerra_o_termo_de_saida_aberto(self):
        termo = self._saida("exclusao", "pedido_titular", [self.lia.id])
        self.assertIn(termo.estado, A_ASSINAR)
        _bruno, novo = TestO4aVirarTitular._bruno(self)
        self.lia.sudo().gz_mudar_titular(novo.sudo())
        termo.invalidate_recordset()
        self.assertNotIn(termo.estado, A_ASSINAR, "o termo de saída dela perdeu o sentido")
        self.assertTrue(any("Encerrado" in str(m.body or "") for m in termo.message_ids),
                        "a nota do encerramento fica no termo")

    # ── R3: o termo de cancelamento assinado cancela pelo motor ──────────
    def test_r3_cancelamento_assinado_pelo_motor(self):
        termo = self._saida("cancelamento", "nao_usa", [])
        self.assertEqual(termo._gz_motor_acao_do_termo(), "cancelar")
        self.assertEqual(self._anexar(termo).status_code, 303)
        self.vinculo.invalidate_recordset()
        self.assertFalse(self.vinculo.ativo)
        self.assertEqual(self._evento(self.vinculo, "cancelamento").canal, "termo")
        termo.invalidate_recordset()
        self.assertEqual(termo.efeito_estado, "executado")

    # ── R1: o incluir do motor nasce do pedido do balcão ─────────────────
    def test_r1_incluir_pelo_motor_gera_o_pedido_do_balcao(self):
        Familia = self.env["gz.clinica.familia"]
        pessoas = [{"nome": "Theo Pereira Dias", "data_nascimento": "2021-02-02",
                    "parentesco": "filho", "cpf": "", "nome_mae": "Rosa Pereira Dias",
                    "nome_pai": "Não declarado"}]
        ator = self._motor_ator()
        previa = Familia.sudo().previa("incluir", self.vinculo, ator, {"pessoas": pessoas})
        self.assertTrue(previa["pode"], previa["recusa"])
        resultado = Familia.with_user(self.recep).sudo().efetivar(
            "incluir", self.vinculo, ator, {"pessoas": pessoas, "balcao": {"papel": True}},
            versao=previa["versao"], chave=previa["chave"])
        self.assertTrue(resultado["ok"], resultado["recusa"])
        pedido = self.env["gz.clinica.adesao"].sudo().browse(resultado["pedido_id"])
        self.assertTrue(pedido, "o pedido de inclusão do balcão (o do Editar contrato)")
        self.assertEqual(pedido.titular_vinculo_id, self.vinculo)
        self.assertEqual(pedido.dependente_ids.mapped("nome"), ["Theo Pereira Dias"])


@tagged("post_install", "-at_install", "gz_f3_e5", "gz_portal_recepcao")
class TestF3E5Troca(_Integ, HttpCase):
    """S2d/S2e: sai um e entra outro no MESMO pedido do "Editar contrato"."""

    def test_s2d_o_editar_com_saida_e_entrada_marca_a_troca(self):
        Editar = self.env["gz.recepcao.editar"]
        form = Editar._gz_form(self.vinculo)
        resultado = Editar.with_user(self.recep).sudo()._gz_salvar(
            Ator(self.recep, self.unidade, self.unidade), self.vinculo,
            Editar._gz_versao(self.vinculo), form["titular"],
            [{"vid": self.lia.id, "sai": "pedido_titular"}],
            [{"nome": "Theo Pereira Dias", "data_nascimento": "2021-02-02",
              "parentesco": "filho", "cpf": "", "nome_mae": "Rosa Pereira Dias",
              "nome_pai": "Não declarado"}],
            "Não tem e-mail", secrets.token_urlsafe(24), papel=True)
        self.assertTrue(resultado["ok"], resultado["erro"])
        exclusao = resultado["pedido"].sudo()._gz_rc_exclusoes()
        self.assertEqual(len(exclusao), 1)
        # REAUD-2 (C3): a troca é por pessoa (quem sai em par com quem entra)
        self.assertEqual(exclusao.gz_motor_troca_ids, self.lia,
                         "a troca no mesmo termo fica no termo")
        self.assertEqual(exclusao.gz_motor_acao, "excluir")
        self.assertEqual(exclusao._gz_motor_dados_do_termo("excluir").get("troca_ids"),
                         self.lia.ids)

    def test_s2d_a_previa_da_troca_nao_cobra_e_s2e_quem_entra_herda(self):
        Vinc = type(self.env["gz.clinica.paciente.convenio"])
        self.patch(Vinc, "_gz_tem_clausula_multa_dependente", lambda self: True)
        Familia = self.env["gz.clinica.familia"].sudo()
        ator = AtorMotor.sistema(self.env, "teste")
        previa = Familia.previa("excluir", self.lia, ator, {"troca_ids": self.lia.ids})
        self.assertEqual(previa["multa"]["valor"], 0.0)
        self.assertIn("troca no mesmo termo", previa["multa"]["porque"])
        # S2e: quem entra (aqui, o vínculo do Davi no papel de "quem entra") fica com a data de
        # quem saiu
        self.lia.sudo().with_context(gz_transferencia=MARCA).write(
            {"gz_permanencia_desde": "2020-03-01"})
        entra = self.davi.sudo()
        herdou = entra._gz_herdar_permanencia_da_troca(self.lia.sudo())
        self.assertEqual(herdou, entra)
        self.assertEqual(str(entra.gz_permanencia_desde), "2020-03-01")

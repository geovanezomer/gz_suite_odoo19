# -*- coding: utf-8 -*-
"""FH1 (20/10/2026, pacote 2010a): as marcas menores do autoatendimento são a sentinela do servidor.

* `gz_titular_confirmado` — a confirmação "É a mesma pessoa — aprovar" (A1): o CPF é de um cadastro
  com outro nome. Só o botão (`action_gz_confirmar_titular`, que confere o acesso e registra quem
  confirmou) a põe. Com a chave forjada no contexto do "Aprovar" comum, a equipe aprovava SEM o
  aviso dos dois nomes — o celular de quem digitou outro nome entrava no cadastro da outra pessoa.
* `gz_sem_crm` — o freio das migrações e das rotinas que não mexem no CRM. Forjado na gravação do
  pedido (recepção, gestor), o lead do funil ficava desatualizado.
* `gz_alterada`, `gz_termo_sem_aviso` — o aviso "alterado pelo associado" e o termo recusado/vencido
  sem mensagem (migração). Os caminhos que os leem partem da página pública e da assinatura (sem o
  contexto de um usuário interno) e da troca de estado do termo, que só o processo grava
  (`gz_contratos`, `CAMPOS_DO_FLUXO`): por RPC, ninguém alcança — o teste prova a trava e que o
  leitor não aceita o `True`.

O servidor marca com `gz_marcas.MARCA` (`gz_clinica/models/gz_marcas.py`).
Rodar: --test-tags gz_up_fh1
"""
from odoo.exceptions import UserError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.tests.comum import marca_do_servidor
from odoo.addons.gz_clinica.tests.fabrica import cpf_digitos as _cpf
from .test_c2_reauditoria import _Assinatura
from .test_jornada import LOG_PDF, _Jornada, _digitos

PERFIS = {
    "conferencia": "gz_clinica_adesao.group_conferencia",
    "recepcao": "base.group_user,gz_clinica.group_recepcao",
    "gestor": "base.group_user,gz_clinica.group_gestor",
    "admin": "base.group_system",
}


def _barrado(caso, fazer, *args):
    """Recusado (UserError/AccessError); o que passou é desfeito para não sujar o próximo."""
    try:
        with caso.env.cr.savepoint() as ponto:
            fazer(*args)
            caso.env.flush_all()
            ponto.rollback()
    except UserError:
        caso.env.invalidate_all()
        return
    caso.env.invalidate_all()
    caso.fail("a chave forjada abriu a regra")


def _usuarios(caso, unidade, prefixo):
    return {nome: new_test_user(caso.env, login="%s_%s" % (prefixo, nome), groups=grupos,
                                company_id=unidade.id, company_ids=[(6, 0, unidade.ids)])
            for nome, grupos in PERFIS.items()}


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fh1")
class TestFH1TitularConfirmado(_Assinatura, HttpCase):
    """O "Aprovar" comum com `gz_titular_confirmado` forjado: o nome que não confere continua
    parando a aprovação, para todos os perfis que aprovam."""

    def test_aprovar_com_a_confirmacao_forjada_continua_parando(self):
        usuarios = _usuarios(self, self.unidade, "fh1_tc")
        for n, (quem, usuario) in enumerate(usuarios.items()):
            with self.subTest(quem=quem):
                cpf = _cpf(390533400 + n)
                pessoa = self._paciente("Joana Prado Lima %d" % n, cpf, "+55 48 97777-000%d" % n)
                self._novo_navegador()
                self._ate_o_codigo(cpf, celular="(48) 99123-45%02d" % n)
                self._enviar_cadastro("Joana Martins Costa %d" % n)
                [pedido] = self._pedidos(cpf)
                self._assinar(pedido, "Joana Martins Costa %d" % n)
                self.assertEqual(pedido.estado, "pendente")
                _barrado(self, pedido.with_user(usuario).with_context(
                    gz_titular_confirmado=True).action_aprovar)
                pessoa.invalidate_recordset()
                self.assertEqual(pessoa.phone, "+55 48 97777-000%d" % n,
                                 "sem a confirmação do botão, nada no cadastro da outra pessoa")
                self.assertEqual(pedido.estado, "pendente")

    def test_o_botao_e_a_mesma_pessoa_continua(self):
        joana = self._paciente("Joana Prado Lima", _cpf(390533499), "+55 48 97777-0000")
        self._ate_o_codigo(_cpf(390533499), celular="(48) 99123-4567")
        self._enviar_cadastro("Joana Martins Costa")
        [pedido] = self._pedidos(_cpf(390533499))
        self._assinar(pedido, "Joana Martins Costa")
        pedido.with_user(self.secretaria).action_gz_confirmar_titular()
        self.env.invalidate_all()
        self.assertEqual(pedido.estado, "concluida")
        self.assertIn("991234567", _digitos(joana.phone), "confirmado: o celular entra")
        self.assertIn("Confirmado por fc5_secretaria", self._corpos(joana))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fh1")
class TestFH1MarcasDoPedido(TransactionCase, _Jornada):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar_jornada()
        self.u = _usuarios(self, self.unidade, "fh1_pd")

    def _encerrar(self, pedido):
        """Libera o CPF para o próximo pedido do mesmo titular (um pedido aberto por CPF)."""
        pedido.sudo().with_context(gz_sem_crm=marca_do_servidor()).write({"estado": "cancelada"})

    def test_crm_acompanha_a_gravacao_com_gz_sem_crm_forjado(self):
        for quem, usuario in self.u.items():
            pedido = self._enviado()
            try:
                with self.subTest(quem=quem):
                    lead = pedido.lead_id
                    self.assertTrue(lead, "premissa: o pedido enviado está no funil")
                    try:
                        with self.env.cr.savepoint():
                            pedido.with_user(usuario).with_context(gz_sem_crm=True).write(
                                {"t_nome": "Marina Souza Nova %s" % quem})
                    except UserError:
                        continue   # o perfil não grava o pedido (a conferência): não alcança
                    lead.invalidate_recordset()
                    self.assertEqual(lead.contact_name, "Marina Souza Nova %s" % quem,
                                     "o lead do funil acompanha o pedido")
            finally:
                self._encerrar(pedido)

    def test_o_termo_so_muda_de_estado_pelo_processo(self):
        """`gz_alterada` e `gz_termo_sem_aviso` partem da assinatura/recusa do termo: por RPC,
        nenhum perfil grava o estado do termo (`gz_contratos`, `CAMPOS_DO_FLUXO` fora de `sudo`)."""
        for quem, usuario in self.u.items():
            pedido = self._enviado()
            termo = pedido.contrato_id
            for estado, chave in (("recusado", "gz_termo_sem_aviso"), ("assinado", "gz_alterada")):
                with self.subTest(quem=quem, estado=estado):
                    _barrado(self, termo.with_user(usuario).with_context(**{chave: True}).write,
                             {"estado": estado})
            self._encerrar(pedido)

    def test_o_leitor_nao_aceita_o_true(self):
        """A regra no leitor: o `True` de quem chamou não cala o termo recusado nem troca o aviso."""
        pedido = self._enviado()
        contrato = pedido.contrato_id.sudo()
        pedido.sudo().with_context(gz_termo_sem_aviso=True)._gz_termo_problema(contrato, "recusado")
        self.assertEqual(pedido.termo_alerta, "recusado")
        assuntos = pedido.sudo().message_ids.mapped("subject")
        self.assertIn("Termo recusado", assuntos, "a equipe é avisada (não é a migração)")
        pedido.sudo().with_context(gz_alterada=True)._gz_avisar_envio()
        self.assertNotIn("alterado pelo associado",
                         (pedido.sudo().message_ids.sorted("id")[-1].subject or ""))

    def test_a_migracao_e_a_edicao_continuam_marcando(self):
        pedido = self._enviado()
        contrato = pedido.contrato_id.sudo()
        antes = set(pedido.sudo().message_ids.ids)
        pedido.sudo().with_context(gz_termo_sem_aviso=marca_do_servidor())._gz_termo_problema(
            contrato, "recusado")
        novas = pedido.sudo().message_ids.filtered(lambda m: m.id not in antes)
        self.assertEqual(pedido.termo_alerta, "recusado")
        self.assertNotIn("Termo recusado", novas.mapped("subject"), "a migração não avisa")
        with mute_logger(LOG_PDF):
            pedido.sudo().with_context(gz_alterada=marca_do_servidor())._gz_avisar_envio()
        self.assertIn("alterado pelo associado",
                      pedido.sudo().message_ids.sorted("id")[-1].subject or "")

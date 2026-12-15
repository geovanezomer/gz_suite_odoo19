# -*- coding: utf-8 -*-
"""Tarefa E (onda 1, C12 / BUG-06): o "Editar contrato" do balcão recusa INCLUSÃO de dependente
quando o TITULAR tem falecimento informado ou confirmado (na prévia e de novo na gravação), com a
frase que aponta "Transferir titularidade"; exclusão continua livre. O Aprovar do pedido de inclusão
recusa o titular com falecimento registrado depois do envio, e o pré-cadastro recusa dependente
com falecimento.

`test_*recusa*` falham no main 959b622. Etiqueta `gz_o1e`."""
from datetime import timedelta

from odoo.exceptions import UserError
from odoo.tests import HttpCase, tagged

from .comum_r4 import _R4

NOVO = {"nome": "Bia Pereira Dias", "data_nascimento": "2019-02-02", "parentesco": "filho",
        "cpf": "", "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}


class _Base(_R4, HttpCase):

    def _informar(self, pessoa):
        pessoa._gz_registrar_falecimento(
            self.unidade._gz_hoje() - timedelta(days=1), self.gestor, self.unidade)
        self.assertTrue(pessoa.gz_falecimento_informado and not pessoa.falecido, "cenário")

    def _confirmar(self, pessoa):
        self._informar(pessoa)
        pessoa._gz_confirmar_falecimento(self.gestor)
        self.assertTrue(pessoa.falecido, "cenário")


@tagged("post_install", "-at_install", "gz_o1e", "gz_portal_recepcao")
class TestO1eEditarTitularFalecido(_Base):

    def test_previa_recusa_inclusao_informado_e_confirmado(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        titular = vinculo.paciente_id
        self._informar(titular)
        for confirmar in (False, True):
            if confirmar:
                titular._gz_confirmar_falecimento(self.gestor)
            with self.subTest(confirmado=confirmar):
                _h, revisao, _c = self._editar(vinculo, confirmar=False, novos=[NOVO])
                self.assertIn("Transferir titularidade", revisao.text, revisao.text[-1500:])
                self.assertNotIn("Dependentes a incluir:", revisao.text)
        self.assertFalse(self._pedido_do_vinculo(vinculo), "nenhum pedido nasceu")

    def test_gravacao_recusa_mesmo_sem_previa(self):
        """A prévia pode ser de antes do falecimento informado: a gravação confere de novo."""
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self._informar(vinculo.paciente_id)
        with self.assertRaisesRegex(UserError, "Transferir titularidade"):
            self.env["gz.recepcao.editar"]._gz_montar(self.unidade, vinculo, {}, [], [NOVO], "")
        self.assertFalse(self._pedido_do_vinculo(vinculo))

    def test_exclusao_continua_livre(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self._informar(vinculo.paciente_id)
        lia = self._familia(vinculo).filtered(lambda v: v.paciente_id.name == "Lia Pereira Dias")
        form = self.env["gz.recepcao.editar"]._gz_form(vinculo)
        posicao = [d["vid"] for d in form["dependentes"]].index(lia.id)
        _h, revisao, _c = self._editar(vinculo, ex={posicao: {"sai": "pedido_titular"}},
                                       confirmar=False)
        self.assertNotIn("Transferir titularidade", revisao.text)
        self.assertIn("Termo de exclusão", revisao.text, revisao.text[-1500:])

    def test_controle_titular_vivo_inclui(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        _h, revisao, _c = self._editar(vinculo, confirmar=False, novos=[NOVO])
        self.assertNotIn("Transferir titularidade", revisao.text)
        self.assertIn("Dependentes a incluir:", revisao.text, revisao.text[-1500:])

    def test_valvula_da_migracao_passa(self):
        from odoo.addons.gz_clinica.tests.comum import marca_do_servidor
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self._informar(vinculo.paciente_id)
        Editar = self.env["gz.recepcao.editar"].with_context(
            gz_vinculo_falecido=marca_do_servidor())
        Editar._gz_recusar_inclusao_titular_falecido(vinculo, [NOVO])     # não recusa
        with self.assertRaises(UserError):                               # a marca forjada não vale
            self.env["gz.recepcao.editar"].with_context(gz_vinculo_falecido=True) \
                ._gz_recusar_inclusao_titular_falecido(vinculo, [NOVO])


@tagged("post_install", "-at_install", "gz_o1e", "gz_portal_recepcao")
class TestO1eAprovarFalecido(_Base):

    def test_aprovar_inclusao_recusa_titular_com_falecimento_depois_do_envio(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        _h, _rev, confirmacao = self._editar(vinculo, novos=[NOVO])
        self.assertEqual(confirmacao.status_code, 303, confirmacao.text[-1200:])
        pedido = self._pedido_do_vinculo(vinculo)
        self._como_pessoa()
        self._assinar_como_pessoa(pedido, codigo_novo=True)
        self.assertEqual(pedido.estado, "pendente")
        self._informar(vinculo.paciente_id)
        with self.assertRaisesRegex(UserError, "Transferir titularidade"):
            pedido.sudo().action_aprovar()
        self.assertEqual(pedido.estado, "pendente")

    def test_aprovar_precadastro_recusa_dependente_com_falecimento(self):
        pedido = self._cadastro_assinado()
        aguardando = pedido.vinculo_ids.filtered(
            lambda v: v.aguardando_aprovacao and v.tipo_titularidade == "dependente")
        self.assertTrue(aguardando, "cenário: há dependente aguardando")
        self._confirmar(aguardando[0].paciente_id)
        with self.assertRaisesRegex(UserError, "tem falecimento"):
            pedido.sudo().action_aprovar()
        self.assertEqual(pedido.estado, "pendente")
        self.assertTrue(aguardando[0].aguardando_aprovacao and not aguardando[0].ativo)

# -*- coding: utf-8 -*-
"""Tarefa E (onda 1, P3 / C12 / BUG-06): nenhum vínculo LIGA para quem tem falecimento informado
ou confirmado (porte do `vinculo_falecimento.py` do Odoo 20).

Cada teste `*recusa*` falha no main 959b622 (o vínculo aceitava tudo). Etiqueta `gz_o1e`.
Rodar: --test-tags gz_o1e"""
from datetime import timedelta

from odoo.exceptions import UserError
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase, marca_do_servidor

CPF_TIT = "111.444.777-35"
CPF_DEP = "529.982.247-25"
CPF_OUTRO = "168.995.350-09"


@tagged("post_install", "-at_install", "gz_o1e")
class TestO1eVinculoFalecido(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.unidade = cls.env.company
        cls.convenio = cls.env["res.partner"].create({
            "name": "Coop O1E", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.gestor = new_test_user(
            cls.env, login="gestor_o1e", groups="base.group_user,gz_clinica.group_gestor",
            company_id=cls.unidade.id, company_ids=[cls.unidade.id])

    def _pessoa(self, nome, cpf):
        return self._gz_paciente(nome, vat=cpf)

    def _informar(self, pessoa):
        """Falecimento só INFORMADO (o gestor ainda não confirmou), pelo caminho do balcão."""
        pessoa._gz_registrar_falecimento(
            self.unidade._gz_hoje() - timedelta(days=2), self.gestor, self.unidade)
        self.assertTrue(pessoa.gz_falecimento_informado and not pessoa.falecido, "cenário")

    def _confirmar(self, pessoa):
        self._informar(pessoa)
        pessoa._gz_confirmar_falecimento(self.gestor)
        self.assertTrue(pessoa.falecido, "cenário")

    def _vals(self, pessoa, **extra):
        return dict({"paciente_id": pessoa.id, "convenio_id": self.convenio.id,
                     "numero_identificacao": "UC-O1E"}, **extra)

    def _titular(self, nome="Rui Titular O1E", cpf=CPF_TIT):
        return self.Vinculo.create(self._vals(self._pessoa(nome, cpf)))

    def _dep(self, titular, nome="Lara Dep O1E", cpf=CPF_DEP, **extra):
        return self.Vinculo.create(self._vals(
            self._pessoa(nome, cpf), tipo_titularidade="dependente",
            titular_id=titular.paciente_id.id, **extra))

    # ── create ───────────────────────────────────────────────────────────
    def test_create_ativo_recusa_para_falecido_informado_e_confirmado(self):
        informado = self._pessoa("Ivo Informado O1E", CPF_OUTRO)
        confirmado = self._pessoa("Cora Confirmada O1E", "453.178.287-91")
        self._informar(informado)
        self._confirmar(confirmado)
        antes = self.Vinculo.search_count([("paciente_id", "in", (informado | confirmado).ids)])
        for pessoa in (informado, confirmado):
            with self.subTest(pessoa=pessoa.name), self.assertRaisesRegex(
                    UserError, "tem falecimento"):
                self.Vinculo.create(self._vals(pessoa))
        self.assertEqual(self.Vinculo.search_count(
            [("paciente_id", "in", (informado | confirmado).ids)]), antes)

    def test_create_aguardando_recusa(self):
        pessoa = self._pessoa("Ana Aguardando O1E", CPF_OUTRO)
        self._informar(pessoa)
        with self.assertRaisesRegex(UserError, "tem falecimento"):
            self.Vinculo.sudo().create(self._vals(pessoa, ativo=False, aguardando_aprovacao=True))

    def test_create_historico_desligado_passa(self):
        """O que nasce para HISTÓRICO nasce desligado (sem aguardar): passa."""
        pessoa = self._pessoa("Hugo Historico O1E", CPF_OUTRO)
        self._confirmar(pessoa)
        vinculo = self.Vinculo.create(self._vals(pessoa, ativo=False))
        self.assertFalse(vinculo.ativo or vinculo.aguardando_aprovacao)

    # ── write ────────────────────────────────────────────────────────────
    def test_write_ativar_recusa(self):
        pessoa = self._pessoa("Eva Religa O1E", CPF_OUTRO)
        vinculo = self.Vinculo.create(self._vals(pessoa, ativo=False))
        self._informar(pessoa)
        with self.assertRaisesRegex(UserError, "tem falecimento"):
            vinculo.write({"ativo": True})
        self.assertFalse(vinculo.ativo)

    def test_write_ativar_o_aguardando_recusa(self):
        """A aprovação do pedido liga o vínculo aguardando por `write`: o falecimento registrado
        entre o envio e a aprovação barra."""
        pessoa = self._pessoa("Lia Aguarda O1E", CPF_OUTRO)
        vinculo = self.Vinculo.sudo().create(
            self._vals(pessoa, ativo=False, aguardando_aprovacao=True))
        self._confirmar(pessoa)
        with self.assertRaisesRegex(UserError, "tem falecimento"):
            vinculo.write({"ativo": True, "aguardando_aprovacao": False})
        self.assertFalse(vinculo.ativo)

    def test_write_voltar_a_aguardar_recusa(self):
        pessoa = self._pessoa("Vera Volta O1E", CPF_OUTRO)
        vinculo = self.Vinculo.create(self._vals(pessoa, ativo=False))
        self._informar(pessoa)
        with self.assertRaisesRegex(UserError, "tem falecimento"):
            vinculo.sudo().write({"aguardando_aprovacao": True})

    def test_write_apontar_outra_pessoa_estando_ligado_recusa(self):
        titular = self._titular()
        dep = self._dep(titular)
        morto = self._pessoa("Nei Morto O1E", CPF_OUTRO)
        self._informar(morto)
        with self.assertRaisesRegex(UserError, "tem falecimento"):
            dep.write({"paciente_id": morto.id})
        self.assertNotEqual(dep.paciente_id, morto)

    def test_vinculo_que_ja_existia_continua_como_esta(self):
        """O falecimento não desliga o vínculo sozinho, e gravar outro campo (ou o mesmo estado)
        não é recusado: a régua é do gestor."""
        titular = self._titular()
        self._confirmar(titular.paciente_id)
        titular.write({"numero_identificacao": "UC-O1E-2", "ativo": True})
        self.assertTrue(titular.ativo)
        titular.write({"ativo": False})      # desligar é livre
        self.assertFalse(titular.ativo)

    def test_falecimento_informado_sem_mensagens_suspensas_continua_valendo(self):
        """A rotina devolve as mensagens ao fim do prazo, mas o falecimento continua INFORMADO
        até o gestor decidir: o vínculo continua recusado."""
        pessoa = self._pessoa("Rosa Prazo O1E", CPF_OUTRO)
        self._informar(pessoa)
        pessoa.with_context(gz_falecimento=marca_do_servidor()).write(
            {"gz_msg_suspensa_em": False, "gz_msg_suspensa_por_id": False})
        with self.assertRaisesRegex(UserError, "tem falecimento"):
            self.Vinculo.create(self._vals(pessoa))

    def test_nao_e_falecimento_libera(self):
        pessoa = self._pessoa("Gil Engano O1E", CPF_OUTRO)
        self._informar(pessoa)
        with self.assertRaises(UserError):
            self.Vinculo.create(self._vals(pessoa))
        pessoa._gz_falecimento_nao_confirmado(self.gestor)
        self.assertTrue(self.Vinculo.create(self._vals(pessoa)).ativo)

    # ── a válvula ────────────────────────────────────────────────────────
    def test_valvula_so_com_a_marca_do_servidor(self):
        pessoa = self._pessoa("Tito Migracao O1E", CPF_OUTRO)
        self._informar(pessoa)
        for forjada in (True, "1", "gz_vinculo_falecido"):
            with self.subTest(forjada=forjada), self.assertRaises(UserError):
                self.Vinculo.with_context(gz_vinculo_falecido=forjada).create(self._vals(pessoa))
        vinculo = self.Vinculo.with_context(
            gz_vinculo_falecido=marca_do_servidor()).create(self._vals(pessoa))
        self.assertTrue(vinculo.ativo, "a migração liga com a marca do servidor")
        # Desligar e religar o MESMO titular não entra aqui: depois da onda 1 (D6, tarefa B), o
        # titular com histórico não se religa por nenhuma válvula — a volta é "Contrato novo".

    # ── a inclusão no contrato de quem tem falecimento ───────────────────
    def test_recusar_inclusao_se_titular_falecido_aponta_transferir_titularidade(self):
        titular = self._titular()
        self.Vinculo._gz_recusar_inclusao_se_titular_falecido(titular.paciente_id)   # vivo: passa
        self._informar(titular.paciente_id)
        for _ in range(2):      # informado e (depois) confirmado
            with self.assertRaisesRegex(UserError, "Transferir titularidade") as erro:
                self.Vinculo._gz_recusar_inclusao_se_titular_falecido(titular.paciente_id)
            self.assertIn("Rui Titular O1E", str(erro.exception))
            titular.paciente_id._gz_confirmar_falecimento(self.gestor)
        with self.assertRaisesRegex(UserError, "confirmado"):
            self.Vinculo._gz_recusar_inclusao_se_titular_falecido(titular.paciente_id)
        self.Vinculo.with_context(gz_vinculo_falecido=marca_do_servidor())\
            ._gz_recusar_inclusao_se_titular_falecido(titular.paciente_id)       # a válvula passa

    def test_controle_titular_vivo_inclui(self):
        titular = self._titular()
        dep = self._dep(titular)
        self.assertTrue(dep.ativo)

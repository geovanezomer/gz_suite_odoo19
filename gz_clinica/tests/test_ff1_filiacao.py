# -*- coding: utf-8 -*-
"""FF1 (19/10/2026, entrega 1910b): nome da mãe e nome do pai do paciente — o dono do dado.

Pedido do dono: "precisamos captar também as informações adicionais do dependente: Nome do Pai,
Nome da Mãe [...] os campos dos dependentes na clínica para incluir esses dados". Decisão (14h40):
os DOIS são obrigatórios para todo dependente NOVO — no balcão (a linha nova de dependente na aba
Convênio da ficha) e no autoatendimento (`gz_clinica_adesao`) —; quem já é dependente não é
bloqueado (a recepção completa quando puder). Sem tracking e fora do portal (LGPD, decisão 8).

Vermelhos contra `entrega-1910a`: os campos não existiam (nenhum módulo da suíte tinha filiação).
Rodar: --test-tags gz_up_ff1

FF2 (19/10/2026): a trava passou da ficha para o VÍNCULO (`test_ff2_vinculo_filiacao.py`) e vale
para a gravação de PESSOA — os testes do balcão gravam como a recepção. O cadastro do paciente novo
é gravado antes das linhas do convênio e desfeito com a recusa (a transação inteira): por isso
`assertRaises`, que desfaz o ponto de salvamento do teste, e não `assertRaisesRegex`.
"""
from datetime import date

from odoo.exceptions import AccessError, ValidationError
from odoo.fields import Command
from odoo.tests import Form, new_test_user, tagged

from .comum import GzClinicaTestCase

MAE, PAI = "Maria Aparecida Souza", "José Carlos Souza"


@tagged("post_install", "-at_install", "gz_upgrade", "gz_up_ff1")
class TestFiliacaoPaciente(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # FL1 (20/10/2026): os dois nomes passaram a ser opcionais, salvo na unidade que liga "Nome
        # dos pais obrigatório"; este teste confere a 1910b, com a chave LIGADA em todas as empresas.
        cls.env["res.company"].search([]).write({"gz_filiacao_obrigatoria": True})
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        # Convênio comum (não cooperativa): a linha usa "Número da Carteirinha".
        cls.convenio = cls.env["res.partner"].create({
            "name": "Convênio Filiação (ff1)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.titular = cls._gz_paciente("Titular Filiação FF1", vat="529.982.247-25")
        cls.v_titular = cls.Vinculo.create({
            "paciente_id": cls.titular.id, "convenio_id": cls.convenio.id,
            "numero_identificacao": "CART-FF1"})
        cls.recepcao = new_test_user(cls.env, login="ff1_recepcao_balcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")

    def _linha_dependente(self, **extra):
        return dict({"convenio_id": self.convenio.id, "tipo_titularidade": "dependente",
                     "titular_id": self.titular.id, "numero_identificacao": "CART-FF1"}, **extra)

    def _vinculos_de(self, pessoa):
        return self.Vinculo.with_context(active_test=False).search([("paciente_id", "=", pessoa.id)])

    # ── os campos e a ficha ──────────────────────────────────────────────
    def test_campos_na_ficha_logo_depois_do_sexo(self):
        campos = self.env["res.partner"]._fields
        self.assertEqual(campos["gz_nome_mae"].string, "Nome da mãe")
        self.assertEqual(campos["gz_nome_pai"].string, "Nome do pai")
        for nome in ("gz_nome_mae", "gz_nome_pai"):
            self.assertFalse(getattr(campos[nome], "tracking", False),
                             "%s não vai para o histórico do contato (LGPD)" % nome)
            self.assertEqual(campos[nome].groups, "base.group_user", nome)
        arch = self.env["res.partner"].get_views([(False, "form")])["views"]["form"]["arch"]
        ordem = [arch.index('name="%s"' % c) for c in ("sexo", "gz_nome_mae", "gz_nome_pai", "falecido")]
        self.assertEqual(ordem, sorted(ordem), "mãe e pai no bloco dos dados pessoais, depois do sexo")

    # ── balcão: a linha nova de dependente na ficha ───────────────────────
    def test_balcao_dependente_novo_sem_filiacao_e_recusado(self):
        """O caminho da recepção, pela tela: paciente novo, aba Convênio, linha "Dependente"."""
        form = Form(self.env["res.partner"].with_user(self.recepcao))
        form.is_paciente = True
        form.name = "Heitor Balcão Souza"
        form.data_nascimento = date(2018, 4, 2)
        form.gz_nome_mae = MAE                       # o pai ficou em branco
        with form.convenio_ids.new() as linha:
            linha.convenio_id = self.convenio
            linha.numero_identificacao = "CART-FF1"
            linha.tipo_titularidade = "dependente"
            linha.titular_id = self.titular
        with self.assertRaises(ValidationError) as erro:
            form.save()
        self.assertRegex(str(erro.exception),
                         r"Para incluir Heitor Balcão Souza como dependente.*falta: nome do pai")
        self.assertFalse(self.env["res.partner"].search([("name", "=", "Heitor Balcão Souza")]),
                         "nada foi gravado: nem o cadastro nem o vínculo")
        form.gz_nome_pai = "  Não   declarado "
        dependente = form.save()
        self.assertEqual((dependente.gz_nome_mae, dependente.gz_nome_pai), (MAE, "Não declarado"))
        vinculo = self._vinculos_de(dependente)
        self.assertEqual(len(vinculo), 1)
        self.assertTrue(vinculo.ativo)
        self.assertEqual(vinculo.titular_id, self.titular)

    def test_balcao_paciente_existente_virando_dependente(self):
        """Paciente que já existia (sem filiação) entra AGORA como dependente: é dependente novo."""
        pessoa = self._gz_paciente("Lia Cadastrada Antes",
                                   data_nascimento="2015-01-10").with_user(self.recepcao)
        with self.assertRaises(ValidationError) as erro:
            pessoa.write({"convenio_ids": [Command.create(self._linha_dependente())]})
        self.assertRegex(str(erro.exception), r"falta: nome da mãe e nome do pai")
        self.assertFalse(self._vinculos_de(pessoa))
        pessoa.write({"gz_nome_mae": MAE, "gz_nome_pai": PAI,
                      "convenio_ids": [Command.create(self._linha_dependente())]})
        self.assertTrue(self._vinculos_de(pessoa).ativo)

    def test_balcao_linha_inativa_ou_titular_nao_pede_filiacao(self):
        """Só a INCLUSÃO de dependente pede: titular novo e linha CRIADA desligada passam (religá-la
        pede os nomes: FF2, `test_ff2_vinculo_filiacao.py`)."""
        titular = self.env["res.partner"].with_user(self.recepcao).create({
            "name": "Titular Novo Sem Filiação", "is_paciente": True, "data_nascimento": "1985-01-01",
            "convenio_ids": [Command.create({"convenio_id": self.convenio.id,
                                             "numero_identificacao": "CART-FF1-B"})]})
        self.assertEqual(self._vinculos_de(titular).tipo_titularidade, "titular")
        historico = self._gz_paciente("Ex-dependente Histórico").with_user(self.recepcao)
        historico.write({"convenio_ids": [Command.create(self._linha_dependente(ativo=False))]})
        self.assertFalse(self._vinculos_de(historico).ativo)

    def test_dependente_antigo_nao_e_bloqueado(self):
        """Quem já é dependente (cadastrado antes, sem filiação) segue: a ficha e o vínculo se
        editam, e desligar/religar não pede os nomes."""
        antigo = self._gz_paciente("Dependente Antigo FF1", data_nascimento="2012-06-01")
        vinculo = self.Vinculo.create(dict(self._linha_dependente(), paciente_id=antigo.id))
        antigo.write({"phone": "+55 48 99999-0001", "data_nascimento": "2012-06-02",
                      "convenio_ids": [Command.update(vinculo.id, {"data_validade": "2030-01-01"})]})
        vinculo.ativo = False
        vinculo.ativo = True
        self.assertTrue(vinculo.ativo)
        self.assertFalse(antigo.gz_nome_mae)
        antigo.gz_nome_mae = MAE                      # a recepção completa quando puder
        self.assertEqual(antigo.gz_nome_mae, MAE)

    # ── a regra de texto (a mesma do autoatendimento) ────────────────────
    def test_texto_aparado_sem_numeros_e_com_tamanho(self):
        pessoa = self._gz_paciente("Texto Filiação FF1")
        pessoa.write({"gz_nome_mae": "  Maria   da\tSilva  ", "gz_nome_pai": "   "})
        self.assertEqual(pessoa.gz_nome_mae, "Maria da Silva")
        self.assertFalse(pessoa.gz_nome_pai, "só espaços é vazio")
        # Um cadastro por caso: o valor recusado fica no cache do registro.
        for campo, valor, mensagem in (
                ("gz_nome_mae", "Maria 2", "O nome da mãe não pode ter números"),
                ("gz_nome_pai", "José " + "Silva " * 25, "O nome do pai passa de 120 letras"),
                ("gz_nome_pai", "- .", "Confira o nome do pai")):
            outra = self._gz_paciente("Texto Recusado FF1")
            with self.assertRaisesRegex(ValidationError, mensagem):
                outra.write({campo: valor})

    # ── a primitiva comum de inclusão leva a filiação ao cadastro ─────────
    def test_primitiva_de_inclusao_grava_filiacao(self):
        vinculos = self.Vinculo._gz_incluir_dependentes(self.v_titular, [{
            "nome": "Davi Primitiva Souza", "data_nascimento": "2019-09-09",
            "nome_mae": MAE, "nome_pai": PAI}], origem="autoatendimento", ativo=False)
        self.assertEqual((vinculos.paciente_id.gz_nome_mae, vinculos.paciente_id.gz_nome_pai),
                         (MAE, PAI))

    # ── LGPD: fora do histórico e do portal ──────────────────────────────
    def test_fora_do_historico_e_do_portal(self):
        pessoa = self._gz_paciente("Privacidade Filiação FF1")
        pessoa.write({"gz_nome_mae": MAE, "gz_nome_pai": PAI})
        self.env.flush_all()
        mensagens = self.env["mail.message"].sudo().search([
            ("model", "=", "res.partner"), ("res_id", "=", pessoa.id)])
        textos = " ".join(str(m.body) for m in mensagens) + " ".join(
            "%s %s" % (t.old_value_char, t.new_value_char) for t in mensagens.tracking_value_ids)
        self.assertNotIn("Aparecida", textos)
        self.assertNotIn("Carlos", textos)
        # O PRÓPRIO cadastro do usuário do portal (a regra de registro não é o que barra aqui).
        portal = new_test_user(self.env, login="ff1_portal_filiacao", groups="base.group_portal")
        portal.partner_id.sudo().write({"gz_nome_mae": MAE, "gz_nome_pai": PAI})
        proprio = portal.partner_id.with_user(portal)
        self.assertEqual(proprio.read(["name"])[0]["name"], portal.partner_id.name)
        with self.assertRaisesRegex(AccessError, "gz_nome_mae|Nome da mãe"):
            proprio.read(["gz_nome_mae"])
        self.assertNotIn("gz_nome_pai", proprio.fields_get())

# -*- coding: utf-8 -*-
"""FF3 (19/10/2026, entrega 1910b): as marcas que calam o termo automático só valem no servidor.

F2-M1 da confirmação de segurança da f2: `_gz_termos_ignorar` lia do CONTEXTO `gz_transferencia`,
`gz_origem="remessa"`, `gz_termo_cascata`, `gz_termos_desligados`, `install_mode` e `import_file` — e
o contexto de uma RPC é do cliente. A recepção incluía, excluía ou cancelava pela rota
`/web/dataset/call_kw` com qualquer uma delas e o termo (a prova da família) não nascia (`t_03` b12
do auditor: "titular e dependente saem sem evento nenhum e sem termo"). Agora as marcas só valem em
`sudo`; quem marca de dentro grava em `sudo` (a remessa, a transferência, a cascata do titular, a
aprovação do autoatendimento).

As gravações de "pessoa" são da RECEPÇÃO com o contexto que o cliente mandaria (o `call_kw` faz
`records.with_context(context)`, sem `sudo`). Rodar: --test-tags gz_up_ff3
"""
from odoo.tests import new_test_user, tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase, docs_da_transferencia
from .test_termos import _ligar_termos

MAE, PAI = "Maria Aparecida Souza", "José Carlos Souza"
#: as marcas que calavam o termo, forjadas pelo cliente
FORJADAS = ({"gz_transferencia": True}, {"gz_origem": "remessa"}, {"gz_termo_cascata": True},
            {"gz_termos_desligados": True}, {"install_mode": True}, {"import_file": True})


class _CenarioTermosFF3(GzClinicaTestCase):
    """Termos automáticos ligados (o de exclusão também), um convênio com plano, a recepção e o
    gestor. Base também dos testes da FF3c (`test_ff3c_marcas_termos.py`)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        # Termo de exclusão também automático aqui (o padrão é desligado), para medir a saída.
        cls.env["ir.config_parameter"].sudo().set_param("gz_termos.exclusao_auto", "True")
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Contrato = cls.env["gz.contrato"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (termos ff3)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano termos ff3", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 50, "trocas_periodo_meses": 12,
            "quarentena_reinclusao_dias": 0})
        cls.recepcao = new_test_user(cls.env, login="ff3_recepcao_termos",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        # O gestor da clínica gere os contatos (a nota no cadastro que a saída arquiva).
        cls.gestor = new_test_user(
            cls.env, login="ff3_gestor_termos",
            groups="base.group_user,gz_clinica.group_gestor,base.group_partner_manager")
        cls.n = 0

    def _titular(self):
        type(self).n += 1
        pessoa = self._gz_paciente("Titular Termos FF3 %02d" % self.n,
                                   email="t%02d@termos-ff3.test" % self.n)
        return self.Vinculo.create({"paciente_id": pessoa.id, "convenio_id": self.convenio.id,
                                    "numero_identificacao": "UC-TFF3-%02d" % self.n})

    def _linha_dep(self, v_tit, nome):
        pessoa = self._gz_paciente(nome, gz_nome_mae=MAE, gz_nome_pai=PAI)
        return {"paciente_id": pessoa.id, "convenio_id": self.convenio.id,
                "tipo_titularidade": "dependente", "titular_id": v_tit.paciente_id.id,
                "numero_identificacao": v_tit.numero_identificacao}

    def _tipo(self, evento):
        return self.env.ref("gz_contratos_clinica.tipo_termo_%s" % evento)

    def _termos_do_titular(self, v_tit, evento):
        return self.Contrato.search([("tipo_id", "=", self._tipo(evento).id),
                                     ("vinculo_id", "=", v_tit.id)])

    def _termos_do_dependente(self, dep, *eventos):
        return self.Contrato.search([("tipo_id", "in", [self._tipo(e).id for e in eventos]),
                                     ("dependente_vinculo_ids", "in", dep.ids)])


@tagged("post_install", "-at_install", "gz_termos", "gz_up_ff3")
class TestFF3MarcasDosTermos(_CenarioTermosFF3):

    # ── vermelhos: a marca forjada calava o termo ─────────────────────────
    def test_b12_titular_desligado_com_marca_forjada_gera_o_cancelamento(self):
        for contexto in FORJADAS:
            with self.subTest(contexto=contexto), self.env.cr.savepoint():
                v_tit = self._titular()
                v_tit.with_user(self.recepcao).with_context(**contexto).write({"ativo": False})
                self.assertFalse(v_tit.ativo)
                self.assertEqual(len(self._termos_do_titular(v_tit, "cancelamento")), 1)

    def test_inclusao_e_exclusao_com_marca_forjada_geram_o_termo(self):
        for contexto in FORJADAS:
            with self.subTest(contexto=contexto), self.env.cr.savepoint():
                v_tit = self._titular()
                Vinculo = self.Vinculo.with_user(self.recepcao).with_context(**contexto)
                dep = Vinculo.create(self._linha_dep(v_tit, "Dependente Forjado %s" % self.n))
                self.assertTrue(self._termos_do_dependente(dep, "adesao", "inclusao"),
                                "a inclusão entra no termo da família")
                dep.write({"ativo": False})
                self.assertEqual(len(self._termos_do_dependente(dep, "exclusao")), 1)

    # ── guardas: quem marca de dentro continua calando o termo ─────────────
    def test_remessa_pelo_botao_nao_gera_termo_de_exclusao(self):
        """A remessa (gestor) desliga o dependente cancelado pela cooperativa — sem termo: a marca
        `gz_origem="remessa"` grava em `sudo` (`gz_clinica`, `convenio_remessa.py`). O titular
        cancelado pela remessa sai pelo cancelamento do contrato, com o termo de cancelamento."""
        v_tit = self._titular()
        dep = self.Vinculo.create(self._linha_dep(v_tit, "Dependente Remessa Termos"))
        remessa = self.env["gz.clinica.convenio.remessa"].create(
            {"cooperativa_id": self.convenio.id, "competencia": "2026-10"})
        Linha = self.env["gz.clinica.convenio.remessa.linha"]
        Linha.create({"remessa_id": remessa.id, "nome": "Dependente", "situacao": "cancelado",
                      "carteirinha_id": dep.id}).with_user(
            self.gestor).action_gz_desativar_carteirinha()
        self.assertFalse(dep.ativo)
        self.assertFalse(self._termos_do_dependente(dep, "exclusao"))
        Linha.create({"remessa_id": remessa.id, "nome": "Titular", "situacao": "cancelado",
                      "carteirinha_id": v_tit.id}).with_user(
            self.gestor).action_gz_desativar_carteirinha()
        self.assertFalse(v_tit.ativo)
        self.assertEqual(len(self._termos_do_titular(v_tit, "cancelamento")), 1)

    def test_cancelar_contrato_pela_tela_gera_um_termo(self):
        v_tit = self._titular()
        dep = self.Vinculo.create(self._linha_dep(v_tit, "Dependente Cancelado Termos"))
        self.env["gz.clinica.contrato.cancelar.wizard"].with_user(self.recepcao).create(
            {"vinculo_id": v_tit.id, "motivo": "Mudou de cidade"}).action_confirmar()
        self.assertFalse(dep.ativo)
        self.assertEqual(len(self._termos_do_titular(v_tit, "cancelamento")), 1)
        self.assertFalse(self._termos_do_dependente(dep, "exclusao"),
                         "o dependente cai dentro do cancelamento: sem termo avulso")

    def test_transferencia_pela_tela_gera_so_a_adesao_ja_assinada(self):
        """O2B (D7): o gestor transfere; o novo titular assinou ANTES — a adesão dele nasce já
        assinada em papel (nunca "a assinar" depois do fato); nem cancelamento, nem exclusão."""
        v_tit = self._titular()
        esposa = self.Vinculo.create(self._linha_dep(v_tit, "Esposa Termos FF3"))
        filho = self.Vinculo.create(self._linha_dep(v_tit, "Filho Termos FF3"))
        self.env["gz.clinica.contrato.transferir.wizard"].with_user(self.gestor).create(dict({
            "vinculo_id": v_tit.id, "novo_id": esposa.id, "antigo_fica": "sai",
            "motivo": "Falecimento"}, **docs_da_transferencia())).action_confirmar()
        adesao = self._termos_do_titular(esposa, "adesao")
        self.assertEqual(len(adesao), 1)
        self.assertEqual(adesao.estado, "assinado", "assinado antes, em papel")
        self.assertEqual(esposa.aceite_estado, "aceito")
        self.assertFalse(self._termos_do_titular(v_tit, "cancelamento"))
        self.assertFalse(self._termos_do_dependente(filho, "exclusao"))
        self.assertFalse(self._termos_do_dependente(v_tit, "exclusao"))

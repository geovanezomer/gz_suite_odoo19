# -*- coding: utf-8 -*-
"""Onda 3 do ciclo do contrato, T1-A (25/11/2026): a regra PURA da alteração (`alteracao_regra`).

Tabela de casos do `classificar` (sem banco): que ato cada mudança é, se assina, e a porta de cada
recusa. Falham no código antigo (o2_integra): o módulo `alteracao_regra` não existia.
Rodar: --test-tags gz_o3a"""
from unittest.mock import patch

from odoo.tests import BaseCase, tagged

from odoo.addons.gz_clinica.models import alteracao_regra
from odoo.addons.gz_clinica.models.alteracao_regra import (
    CAMPOS_IDENTIDADE, CAMPOS_LIVRES_TITULAR, classificar, e_grafia, normal)

CPF_A = "529.982.247-25"
CPF_B = "111.444.777-35"


def _antes(**extra):
    base = {"titular": {"name": "Marina Souza Lima", "data_nascimento": "1980-05-06",
                        "vat": "52998224725", "sexo": "f", "zip": "88845-000",
                        "street": "Rua A, 10", "street2": "", "city": "Cocal do Sul",
                        "state_id": 7},
            "uc": "996.091-30", "cooperativa": True, "ativo": True,
            "dependentes": {"11": {"name": "Lia Souza", "data_nascimento": "2015-03-04",
                                   "vat": "", "gz_nome_mae": "Marina Souza Lima",
                                   "gz_nome_pai": "", "cpf_completo": False},
                            "12": {"name": "Davi Souza", "data_nascimento": "2001-01-02",
                                   "vat": "11144477735", "gz_nome_mae": "", "gz_nome_pai": "",
                                   "cpf_completo": True}}}
    base.update(extra)
    return base


def _tipos(resultado):
    return [(a["tipo"], a["quem"], a["campos"], a["assina"]) for a in resultado["atos"]]


@tagged("post_install", "-at_install", "gz_o3a")
class TestO3RegraPura(BaseCase):

    def test_constantes_da_interface(self):
        self.assertEqual(CAMPOS_IDENTIDADE, ("name", "data_nascimento", "vat"))
        self.assertEqual(CAMPOS_LIVRES_TITULAR,
                         ("sexo", "zip", "street", "street2", "city", "state_id"))
        # O3T3A (T3, 25/11/2026): o D2 está LIGADO — o dado livre muda sem termo
        self.assertTrue(alteracao_regra.D2_LIGADO, "T3: o dado livre não assina")

    def test_nada_mudou_nenhum_ato(self):
        r = classificar(_antes(), {"titular": {"name": "Marina  Souza Lima", "zip": "88845000",
                                               "state_id": "7"},
                                   "uc": "996091-30",
                                   "dependentes": {"11": {"name": "Lia Souza"}}})
        self.assertEqual(r, {"atos": [], "bloqueios": []})

    def test_endereco_e_sexo_sao_dado_livre_que_ainda_assina_no_t1(self):
        with patch.object(alteracao_regra, "D2_LIGADO", False):
            r = classificar(_antes(), {"titular": {"street": "Rua B, 20", "sexo": "m"}})
        self.assertEqual(_tipos(r), [("dado_livre", "titular", ["sexo", "street"], True)])
        with patch.object(alteracao_regra, "D2_LIGADO", True):
            r = classificar(_antes(), {"titular": {"street": "Rua B, 20"}})
        self.assertEqual(_tipos(r), [("dado_livre", "titular", ["street"], False)])
        self.assertFalse(alteracao_regra.precisa_assinar(r["atos"]))

    def test_grafia_do_nome_acento_caixa_espaco(self):
        for novo in ("marina souza lima", "Marína Souza Lima", "MARINA SOUZALIMA"):
            with self.subTest(novo=novo):
                with patch.object(alteracao_regra, "D2_LIGADO", False):
                    r = classificar(_antes(), {"titular": {"name": novo}})
                self.assertEqual(_tipos(r), [("dado_livre", "titular", ["name"], True)])
                r = classificar(_antes(), {"titular": {"name": novo}})
                self.assertEqual(_tipos(r), [("dado_livre", "titular", ["name"], False)])

    def test_nome_abreviado_ou_conectivo_e_correcao(self):
        """Decisão (b): abreviar, tirar conectivo, trocar letra = correção com assinatura (o
        `tokens_do_nome` daria "igual" para os dois primeiros)."""
        for novo in ("Marina S Lima", "Marina Souza de Lima", "Marina Sousa Lima"):
            with self.subTest(novo=novo):
                r = classificar(_antes(), {"titular": {"name": novo}})
                self.assertEqual(_tipos(r), [("correcao", "titular", ["name"], True)])

    def test_titular_nascimento_e_correcao_cpf_e_so_gestor(self):
        r = classificar(_antes(), {"titular": {"data_nascimento": "1980-05-07",
                                               "vat": CPF_B, "email": "x@y.com"}})
        self.assertEqual(_tipos(r), [("correcao", "titular", ["data_nascimento"], True)])
        self.assertEqual(r["bloqueios"], [{"tipo": "cpf_titular", "quem": "titular",
                                           "campos": ["vat"], "porta": "gestor"}])

    def test_dependente_dois_de_identidade_e_outra_pessoa(self):
        r = classificar(_antes(), {"dependentes": {"11": {"name": "Outra Pessoa",
                                                          "data_nascimento": "2010-01-01"}}})
        self.assertEqual(r["atos"], [])
        self.assertEqual(r["bloqueios"], [{"tipo": "troca_pessoa", "quem": 11,
                                           "campos": ["name", "data_nascimento"],
                                           "porta": "trocar_pessoa"}])

    def test_cpf_completo_conta_o_vazio_nao(self):
        # a criança ganha CPF e corrige o nome: o CPF não estava completo → 1 de identidade
        r = classificar(_antes(), {"dependentes": {"11": {"vat": CPF_A, "name": "Lia Souza Lima"}}})
        self.assertEqual(_tipos(r), [("correcao", 11, ["name", "vat"], True)])
        # o CPF que JÁ estava completo + o nome = outra pessoa
        r = classificar(_antes(), {"dependentes": {"12": {"vat": CPF_A, "name": "Davi S."}}})
        self.assertEqual([b["tipo"] for b in r["bloqueios"]], ["troca_pessoa"])

    def test_historico_de_12_meses_soma(self):
        r = classificar(_antes(), {"dependentes": {"12": {"name": "Davi Souza Neto"}}},
                        historico={12: {"data_nascimento"}})
        self.assertEqual([b["tipo"] for b in r["bloqueios"]], ["troca_pessoa"])
        self.assertEqual(r["bloqueios"][0]["campos"], ["name", "data_nascimento"])
        r = classificar(_antes(), {"dependentes": {"12": {"name": "Davi Souza Neto"}}},
                        historico={12: {"gz_nome_mae"}})
        self.assertEqual(_tipos(r), [("correcao", 12, ["name"], True)])

    def test_filiacao_e_correcao_que_assina(self):
        r = classificar(_antes(), {"dependentes": {"11": {"gz_nome_pai": "Jose Lima"}}})
        self.assertEqual(_tipos(r), [("correcao", 11, ["gz_nome_pai"], True)])

    def test_grafia_conta_como_identidade_enquanto_o_d2_esta_desligado(self):
        """A fotografia do T1: no 19, mudar a grafia do nome E o nascimento é "outra pessoa"."""
        pedido = {"dependentes": {"11": {"name": "LIA SOUZA", "data_nascimento": "2015-03-05"}}}
        with patch.object(alteracao_regra, "D2_LIGADO", False):
            self.assertEqual([b["tipo"] for b in classificar(_antes(), pedido)["bloqueios"]],
                             ["troca_pessoa"])
        with patch.object(alteracao_regra, "D2_LIGADO", True):
            r = classificar(_antes(), pedido)
        self.assertEqual(r["bloqueios"], [])
        self.assertEqual(_tipos(r), [("correcao", 11, ["data_nascimento"], True),
                                     ("dado_livre", 11, ["name"], False)])

    def test_sai_e_entra_e_troca_de_dependente(self):
        r = classificar(_antes(), {"excluir": {"12": "mudou", "11": "outro"},
                                   "incluir": [{"nome": "Bia Nova"}]})
        self.assertEqual([(a["tipo"], a["quem"], a.get("indice")) for a in r["atos"]],
                         [("troca_dependente", 11, 0), ("exclusao", 12, None)])
        r = classificar(_antes(), {"incluir": [{"nome": "Bia"}, {"nome": "Caio"}]})
        self.assertEqual([(a["tipo"], a["quem"], a["indice"]) for a in r["atos"]],
                         [("inclusao", "novo", 0), ("inclusao", "novo", 1)])

    def test_quem_sai_nao_e_corrigido(self):
        r = classificar(_antes(), {"excluir": {11: "mudou"},
                                   "dependentes": {11: {"name": "Outra", "data_nascimento":
                                                        "2000-01-01"}}})
        self.assertEqual(r["bloqueios"], [])
        self.assertEqual([a["tipo"] for a in r["atos"]], ["exclusao"])

    def test_troca_de_uc_pelos_digitos(self):
        self.assertEqual(classificar(_antes(), {"uc": "99609130"})["atos"], [])
        r = classificar(_antes(), {"uc": "0808.080"})
        self.assertEqual(_tipos(r), [("troca_uc", "titular", ["uc"], True)])

    def test_portas_dos_recusados(self):
        r = classificar(_antes(ativo=False), {"titular": {"street": "Rua Z"}})
        self.assertEqual(r, {"atos": [], "bloqueios": [{"tipo": "readesao", "quem": "titular",
                                                        "campos": [], "porta": "contrato_novo"}]})
        r = classificar(_antes(), {"convenio": 99})
        self.assertEqual(r["bloqueios"][0]["porta"], "gestor")
        self.assertEqual(r["bloqueios"][0]["tipo"], "troca_convenio")

    def test_cancelamento(self):
        r = classificar(_antes(), {"cancelar": {"motivo": "Mudou"}})
        self.assertEqual(_tipos(r), [("cancelamento", "titular", [], True)])

    def test_normal_e_grafia(self):
        self.assertEqual(normal("vat", CPF_A), "52998224725")
        self.assertEqual(normal("cpf", CPF_A), "52998224725")
        self.assertEqual(normal("vat", False), "")
        self.assertEqual(normal("zip", "88845-000"), "88845000")
        self.assertEqual(normal("state_id", "7"), 7)
        self.assertEqual(normal("data_nascimento", "2015-03-04T00:00"), "2015-03-04")
        self.assertEqual(normal("name", "  Ana   Lima "), "Ana Lima")
        self.assertTrue(e_grafia("José da Silva", "jose da  silva"))
        self.assertFalse(e_grafia("José da Silva", "José Silva"))
        self.assertFalse(e_grafia("", "Ana"))
        self.assertFalse(e_grafia("Ana", "Ana"), "igual não é mudança")

    def test_entrada_torta_nao_quebra(self):
        self.assertEqual(classificar(None, None), {"atos": [], "bloqueios": []})
        self.assertEqual(classificar(_antes(), {"dependentes": {"11": "x"}, "excluir": "y",
                                                "incluir": "z"}),
                         {"atos": [], "bloqueios": []})

# -*- coding: utf-8 -*-
"""Obra 2011, onda 3, O3B (PLANO_O3 §2, "Tabela ato→termo"): que termo cada ato da alteração do
contrato pede (`models/ato_termo.py`, override do gancho `_gz_termos_dos_atos` do núcleo).

Vermelhos no `o2_integra` (o gancho e a tabela não existem): todos.
"""
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


def _tabela():
    """Import tardio: na prova de vermelho o arquivo não existe, e o `import` no topo derrubaria a
    carga de todos os testes do módulo."""
    from odoo.addons.gz_contratos_clinica.models import ato_termo
    return ato_termo


@tagged("post_install", "-at_install", "gz_o3b")
class TestO3AtoTermo(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]

    def _termos(self, *atos):
        return self.Vinculo._gz_termos_dos_atos(list(atos))

    def test_cada_ato_pede_o_seu_termo(self):
        casos = [
            ({"tipo": "correcao", "quem": "titular", "campos": ["name"], "assina": True},
             [{"tipo": "aditivo", "quem": ["titular"]}]),
            # decisão (a): a filiação do dependente assina (está no termo)
            ({"tipo": "correcao", "quem": 7, "campos": ["gz_nome_mae"], "assina": True},
             [{"tipo": "aditivo", "quem": [7]}]),
            ({"tipo": "troca_uc", "quem": "titular", "campos": ["uc"], "assina": True},
             [{"tipo": "aditivo", "quem": ["titular"]}]),
            ({"tipo": "inclusao", "quem": "novo-1", "campos": [], "assina": True},
             [{"tipo": "inclusao", "quem": ["novo-1"]}]),
            ({"tipo": "exclusao", "quem": 9, "campos": [], "assina": True},
             [{"tipo": "exclusao", "quem": [9]}]),
            ({"tipo": "troca_dependente", "quem": 9, "campos": [], "assina": True},
             [{"tipo": "exclusao", "quem": [9]}, {"tipo": "inclusao", "quem": [9]}]),
            ({"tipo": "cancelamento", "quem": "titular", "campos": [], "assina": True},
             [{"tipo": "cancelamento", "quem": ["titular"]}]),
            ({"tipo": "adesao", "quem": "titular", "campos": [], "assina": True},
             [{"tipo": "adesao", "quem": ["titular"]}]),
            # Tempo 1-2 (D2_LIGADO False): o dado livre ainda assina — aditivo, como hoje
            ({"tipo": "dado_livre", "quem": "titular", "campos": ["street"], "assina": True},
             [{"tipo": "aditivo", "quem": ["titular"]}]),
            # Tempo 3: sem termo
            ({"tipo": "dado_livre", "quem": "titular", "campos": ["street"], "assina": False}, []),
            ({"tipo": "contato", "quem": "titular", "campos": ["email"], "assina": False}, []),
        ]
        for ato, esperado in casos:
            with self.subTest(ato=ato["tipo"], assina=ato["assina"]):
                self.assertEqual(self._termos(ato), esperado)

    def test_varios_atos_um_termo_por_efeito_na_ordem(self):
        termos = self._termos(
            {"tipo": "inclusao", "quem": "novo-1", "assina": True},
            {"tipo": "correcao", "quem": 5, "campos": ["name"], "assina": True},
            {"tipo": "exclusao", "quem": 6, "assina": True},
            {"tipo": "troca_uc", "quem": "titular", "campos": ["uc"], "assina": True},
            {"tipo": "correcao", "quem": 5, "campos": ["data_nascimento"], "assina": True},
            {"tipo": "dado_livre", "quem": "titular", "campos": ["sexo"], "assina": False})
        self.assertEqual(termos, [{"tipo": "aditivo", "quem": [5, "titular"]},
                                  {"tipo": "exclusao", "quem": [6]},
                                  {"tipo": "inclusao", "quem": ["novo-1"]}])
        self.assertEqual(self._termos(), [])

    def test_ato_desconhecido_e_erro(self):
        for ato in ({"tipo": "trocar", "quem": 1}, {"tipo": None}, {"quem": 1}, "correcao",
                    {"tipo": ["correcao"]}):
            with self.subTest(ato=ato), self.assertRaisesRegex(UserError, "não tem termo"):
                self._termos(ato)
        with self.assertRaisesRegex(UserError, "malformada"):
            self.Vinculo._gz_termos_dos_atos({"tipo": "correcao"})

    def test_ato_recusado_aponta_a_porta(self):
        portas = {"troca_pessoa": "Pôr outra pessoa no lugar", "cpf_titular": "gestor",
                  "troca_convenio": "adesão nova", "readesao": "Contrato novo"}
        for tipo, porta in portas.items():
            with self.subTest(tipo=tipo), self.assertRaisesRegex(UserError, porta):
                self._termos({"tipo": tipo, "quem": "titular", "assina": True})

    def test_ato_que_assina_nao_vem_sem_assinatura(self):
        for tipo in ("correcao", "troca_uc", "inclusao", "exclusao", "troca_dependente",
                     "cancelamento", "adesao"):
            with self.subTest(tipo=tipo), self.assertRaisesRegex(UserError, "termo assinado"):
                self._termos({"tipo": tipo, "quem": "titular", "campos": ["name"],
                              "assina": False})

    def test_dado_livre_nao_leva_identidade_nem_filiacao(self):
        """Decisão (a) e o §2: nascimento, CPF e filiação nunca mudam sem termo (o nome, só a
        grafia — o núcleo decide)."""
        for campo in ("data_nascimento", "vat", "gz_nome_mae", "gz_nome_pai"):
            with self.subTest(campo=campo), self.assertRaisesRegex(UserError, "só mudam com um"):
                self._termos({"tipo": "dado_livre", "quem": 3, "campos": ["street", campo],
                              "assina": False})
        self.assertEqual(self._termos({"tipo": "dado_livre", "quem": "titular",
                                       "campos": ["name"], "assina": False}), [])

    def test_a_tabela_so_usa_efeitos_de_termo_que_existem(self):
        """Cada termo da tabela é um `efeito` real do tipo de termo (`contrato_clinica.EFEITOS`) —
        senão a ponte pediria um termo que ninguém sabe gerar."""
        efeitos = dict(self.env["gz.contrato.tipo"]._fields["efeito"]
                       ._description_selection(self.env))
        tabela = _tabela()
        for tipo, (termos, _regra) in tabela.TERMO_DO_ATO.items():
            for efeito in termos:
                with self.subTest(tipo=tipo, efeito=efeito):
                    self.assertIn(efeito, efeitos)
                    self.assertIn(efeito, tabela.ORDEM_DOS_TERMOS)
        # os tipos do `classificar` do §2 estão todos na tabela
        for tipo in ("dado_livre", "correcao", "troca_uc", "exclusao", "inclusao",
                     "troca_dependente", "cancelamento", "troca_pessoa", "cpf_titular",
                     "troca_convenio", "readesao"):
            self.assertIn(tipo, tabela.TERMO_DO_ATO)

    def test_rpc_nao_chega_ao_gancho(self):
        """Guarda: o gancho é `@api.private` (o `call_kw` recusa)."""
        from odoo.exceptions import AccessError
        from odoo.service.model import call_kw
        with self.assertRaises(AccessError):
            call_kw(self.Vinculo, "_gz_termos_dos_atos", [[], []], {})

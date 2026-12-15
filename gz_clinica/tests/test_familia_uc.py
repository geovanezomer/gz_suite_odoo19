# -*- coding: utf-8 -*-
"""Quem está na UC, e quanto a família paga.

**O defeito**, encontrado em 30/08/2026 com um cadastro real: o portal
mostrava R$ 36 quando havia titular e dependente na mesma UC — deveria
ser R$ 72.

Duas causas, e as duas foram corrigidas:

1. o portal contava `parceiro.child_ids` (a relação do `res.partner`),
   enquanto o vínculo de convênio é outro registro. Quem define a
   família aqui é a **UC**, não o cadastro de contato;

2. `nome_titular` era `Char`. Com texto livre dá para escrever o nome
   de alguém que não existe como paciente — e aí o dependente não pode
   ser atendido, porque não há registro para consulta, receita nem
   cobrança. Virou `titular_id` (Many2one).

O nome do campo antigo também induzia ao erro: "Nome do Titular" numa
linha marcada como dependente é ambíguo, e quem lê rápido preenche com
o nome do DEPENDENTE, invertendo o vínculo.
"""
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import ValidationError


@tagged("post_install", "-at_install", "gz_familia_uc")
class TestFamiliaUC(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa UC (teste)", "is_company": True,
            "is_convenio": True, "is_cooperativa": True,
            "valor_mensalidade": 36.0, "valor_dependente": 36.0,
        })
        cls.titular = cls.env["res.partner"].create({
            "name": "Titular UC (teste)", "is_paciente": True, "data_nascimento": "1985-01-01",
        })
        cls.dependente = cls.env["res.partner"].create({
            "name": "Dependente UC (teste)", "is_paciente": True, "data_nascimento": "1985-01-01",
        })

    def _titular(self):
        return self.Vinculo.create({
            "paciente_id": self.titular.id,
            "convenio_id": self.convenio.id,
            "numero_identificacao": "12345",
            "tipo_titularidade": "titular",
            "ativo": True,
        })

    def _dependente(self):
        return self.Vinculo.create({
            "paciente_id": self.dependente.id,
            "convenio_id": self.convenio.id,
            "numero_identificacao": "12345",
            "tipo_titularidade": "dependente",
            "titular_id": self.titular.id,
            "ativo": True,
        })

    # ══════════════════════════════════════════════════════════════════
    def test_mensalidade_soma_titular_e_dependente(self):
        """A regressão exata. Falha contra o código antigo.

        Um titular a R$ 36 e um dependente a R$ 36 são R$ 72 — e o
        portal mostrava R$ 36 porque contava `child_ids`.
        """
        self._titular()
        self._dependente()
        familia = self.Vinculo.gz_mensalidade_da_familia(self.titular)
        self.assertEqual(familia["total"], 72.0)
        self.assertEqual(len(familia["pessoas"]), 2)

    def test_titular_vem_primeiro_na_lista(self):
        """A ordem responde "por que R$ 72?" — e a resposta começa por
        quem é o dono da UC.

        26/09/2026: criava o dependente ANTES do titular, para provar que a
        ordem não segue a criação. Isso passou a ser impossível
        (_check_familia_integra): o titular vem antes, sempre."""
        self._titular()
        self._dependente()
        pessoas = self.Vinculo.gz_mensalidade_da_familia(
            self.titular)["pessoas"]
        self.assertEqual(pessoas[0]["titularidade"], "titular")

    def test_dependente_ve_a_mesma_conta_que_o_titular(self):
        """Sem isso, quem acessa como dependente veria outro valor —
        e ligaria para a recepção perguntando qual está certo."""
        self._titular()
        self._dependente()
        do_titular = self.Vinculo.gz_mensalidade_da_familia(self.titular)
        do_dependente = self.Vinculo.gz_mensalidade_da_familia(
            self.dependente)
        self.assertEqual(do_titular["total"], do_dependente["total"])
        self.assertEqual(len(do_titular["pessoas"]),
                         len(do_dependente["pessoas"]))

    def test_filho_sem_vinculo_nao_paga(self):
        """`child_ids` não é a fonte.

        Um filho cadastrado como contato, sem vínculo de convênio ativo,
        não entra na mensalidade — e era exatamente essa confusão que
        produzia o valor errado.
        """
        self._titular()
        self.env["res.partner"].create({
            "name": "Filho sem vínculo (teste)", "is_paciente": True, "data_nascimento": "1985-01-01",
            "parent_id": self.titular.id,
        })
        familia = self.Vinculo.gz_mensalidade_da_familia(self.titular)
        self.assertEqual(familia["total"], 36.0)
        self.assertEqual(len(familia["pessoas"]), 1)

    def test_vinculo_inativo_sai_da_conta(self):
        self._titular()
        dep = self._dependente()
        dep.ativo = False
        self.assertEqual(
            self.Vinculo.gz_mensalidade_da_familia(self.titular)["total"],
            36.0)

    def test_dependente_gratuito_aparece_sem_custo(self):
        """Convênio que não cobra dependente ainda precisa listá-lo.

        Quem está na UC importa para a validação na recepção, mesmo
        quando o valor é zero.
        """
        self.convenio.valor_dependente = 0.0
        self._titular()
        self._dependente()
        familia = self.Vinculo.gz_mensalidade_da_familia(self.titular)
        self.assertEqual(familia["total"], 36.0)
        self.assertEqual(len(familia["pessoas"]), 2)

    # ══════════════════════════════════════════════════════════════════
    # As travas que impedem o cadastro errado
    # ══════════════════════════════════════════════════════════════════
    def test_dependente_sem_titular_e_recusado(self):
        """Órfão faz a mensalidade da família não fechar."""
        with self.assertRaisesRegex(ValidationError, "Informe o titular"):
            self.Vinculo.create({
                "paciente_id": self.dependente.id,
                "numero_identificacao": "TST0001", "convenio_id": self.convenio.id,
                "tipo_titularidade": "dependente",
            })

    def test_titular_com_titular_e_recusado(self):
        """Marcar os dois contaria a mesma pessoa duas vezes."""
        with self.assertRaisesRegex(ValidationError, "marcado como TITULAR"):
            self.Vinculo.create({
                "paciente_id": self.titular.id,
                "numero_identificacao": "TST0002", "convenio_id": self.convenio.id,
                "tipo_titularidade": "titular",
                "titular_id": self.dependente.id,
            })

    def test_ninguem_e_titular_de_si_mesmo(self):
        with self.assertRaisesRegex(ValidationError, "titular de si mesmo"):
            self.Vinculo.create({
                "paciente_id": self.titular.id,
                "numero_identificacao": "TST0003", "convenio_id": self.convenio.id,
                "tipo_titularidade": "dependente",
                "titular_id": self.titular.id,
            })

    def test_titular_id_exige_paciente_existente(self):
        """O ponto da troca de `Char` para `Many2one`.

        Com texto livre dava para escrever o nome de alguém que não
        existe — e o dependente ficava impossível de atender.
        """
        campo = self.Vinculo._fields["titular_id"]
        self.assertEqual(campo.type, "many2one")
        self.assertEqual(campo.comodel_name, "res.partner")

    def test_sem_convenio_devolve_vazio_sem_quebrar(self):
        """Paciente novo abre o portal antes de qualquer vínculo."""
        avulso = self.env["res.partner"].create(
            {"name": "Avulso UC (teste)", "is_paciente": True, "data_nascimento": "1985-01-01"})
        familia = self.Vinculo.gz_mensalidade_da_familia(avulso)
        self.assertEqual(familia["total"], 0.0)
        self.assertEqual(familia["pessoas"], [])

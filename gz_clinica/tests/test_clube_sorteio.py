# -*- coding: utf-8 -*-
"""Clube de descontos e sorteio mensal.

O que estes testes protegem são as regras que fazem o produto funcionar
sem virar promessa: o clube não intermedeia, e o sorteio é apurado por
gente, à vista.
"""
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged
from odoo.exceptions import ValidationError


@tagged("post_install", "-at_install", "gz_clube")
class TestClubeDescontos(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Desconto = cls.env["gz.clinica.parceiro.desconto"]
        cls.otica = cls.env["res.partner"].create({
            "name": "Ótica Teste", "is_company": True,
            "street": "Rua A, 100", "city": "Cocal do Sul",
        })
        cls.convenio = cls.env["res.partner"].create({
            "name": "Convênio Teste", "is_company": True,
            "is_convenio": True, "valor_mensalidade": 38.0,
        })

    def test_beneficio_vazio_e_recusado(self):
        """Linha sem benefício não diz nada ao associado."""
        with self.assertRaises(ValidationError):
            self.Desconto.create({
                "partner_id": self.otica.id, "categoria": "Óptica",
                "tipo_beneficio": "percentual", "desconto_percentual": 0,
            })
        with self.assertRaises(ValidationError):
            self.Desconto.create({
                "partner_id": self.otica.id, "categoria": "Óptica",
                "tipo_beneficio": "descricao", "descricao_beneficio": "  ",
            })

    def test_percentual_inteiro_sem_casas(self):
        """"15%" lê melhor que "15,0%" — desconto quebrado é raro."""
        d = self.Desconto.create({
            "partner_id": self.otica.id, "categoria": "Óptica",
            "tipo_beneficio": "percentual", "desconto_percentual": 15.0,
        })
        self.assertEqual(d.gz_beneficio_texto(), "15%")
        d.desconto_percentual = 12.5
        self.assertEqual(d.gz_beneficio_texto(), "12.5%")

    def test_beneficio_descrito(self):
        """Nem todo parceiro dá percentual.

        Forçar tudo em percentual excluiria metade dos parceiros ou
        geraria números inventados.
        """
        d = self.Desconto.create({
            "partner_id": self.otica.id, "categoria": "Academia",
            "tipo_beneficio": "descricao",
            "descricao_beneficio": "Primeira sessão gratuita",
        })
        self.assertEqual(d.gz_beneficio_texto(), "Primeira sessão gratuita")

    def test_vigencia_invertida_e_recusada(self):
        with self.assertRaises(ValidationError):
            self.Desconto.create({
                "partner_id": self.otica.id, "categoria": "Óptica",
                "desconto_percentual": 10,
                "vigencia_inicio": fields.Date.today(),
                "vigencia_fim": fields.Date.today() - timedelta(days=1),
            })

    def test_vencido_some_no_mesmo_dia(self):
        """Parceria vencida ontem some hoje.

        Filtrar na leitura, e não por cron que desativa: um cron diário
        deixaria a janela aberta até a próxima madrugada, e o associado
        iria ao parceiro com um desconto que acabou.
        """
        vencido = self.Desconto.create({
            "partner_id": self.otica.id, "categoria": "Óptica",
            "desconto_percentual": 10,
            "vigencia_fim": fields.Date.today() - timedelta(days=1),
        })
        self.assertNotIn(vencido, self.Desconto.gz_vigentes())

    def test_sem_convenio_vale_para_todos(self):
        """Vazio é o caso comum; exigir preenchimento travaria o cadastro."""
        geral = self.Desconto.create({
            "partner_id": self.otica.id, "categoria": "Óptica",
            "desconto_percentual": 10,
        })
        self.assertIn(geral, self.Desconto.gz_vigentes(convenio=self.convenio))


@tagged("post_install", "-at_install", "gz_sorteio")
class TestSorteio(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Sorteio = cls.env["gz.clinica.sorteio"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Convênio Sorteio", "is_company": True,
            "is_convenio": True,
        })
        cls.pacientes = cls.env["res.partner"].create([
            {"name": "Sorteio P%s (teste)" % i, "is_paciente": True, "data_nascimento": "1985-01-01"}
            for i in range(5)
        ])
        for p in cls.pacientes:
            cls.env["gz.clinica.paciente.convenio"].create({
                "paciente_id": p.id, "convenio_id": cls.convenio.id,
                "numero_identificacao": "X%s" % p.id, "ativo": True,
            })

    def _sorteio(self):
        return self.Sorteio.create({
            "name": "Sorteio de teste",
            "premio": "Cesta de produtos",
            "data_sorteio": fields.Datetime.now() + timedelta(days=5),
            "canal_divulgacao": "Instagram",
        })

    def test_abrir_gera_um_numero_por_associado_ativo(self):
        s = self._sorteio()
        s.action_abrir()
        self.assertEqual(s.estado, "aberto")
        self.assertGreaterEqual(s.numero_count, 5)
        # Um por associado: quem tem dois vínculos não concorre em dobro.
        por_paciente = {}
        for n in s.numero_ids:
            por_paciente.setdefault(n.paciente_id.id, 0)
            por_paciente[n.paciente_id.id] += 1
        self.assertTrue(all(v == 1 for v in por_paciente.values()))

    def test_numeros_tem_seis_digitos(self):
        s = self._sorteio()
        s.action_abrir()
        for n in s.numero_ids:
            self.assertEqual(len(n.numero), 6)
            self.assertTrue(n.numero.isdigit())

    def test_numero_sorteado_fora_do_formato_e_recusado(self):
        s = self._sorteio()
        with self.assertRaises(ValidationError):
            s.numero_sorteado = "123"
        with self.assertRaises(ValidationError):
            s.numero_sorteado = "ABC123"

    def test_apurar_encontra_o_ganhador(self):
        s = self._sorteio()
        s.action_abrir()
        premiado = s.numero_ids[0]
        s.numero_sorteado = premiado.numero
        s.action_apurar()
        self.assertEqual(s.ganhador_id, premiado.paciente_id)
        self.assertEqual(s.estado, "apurado")
        # Quem apurou e quando: é o que responde "como sei que não foi
        # combinado".
        self.assertTrue(s.apurado_por_id)
        self.assertTrue(s.apurado_em)

    def test_numero_sem_dono_registra_em_vez_de_recusar(self):
        """A faixa do sorteio pode ser maior que a de participantes.

        Recusar obrigaria a inventar um ganhador; registrar deixa a
        decisão de sortear de novo com quem organiza.
        """
        s = self._sorteio()
        s.action_abrir()
        usados = set(s.numero_ids.mapped("numero"))
        livre = next(("%06d" % i for i in range(999999)
                      if "%06d" % i not in usados))
        s.numero_sorteado = livre
        s.action_apurar()
        self.assertFalse(s.ganhador_id)
        self.assertEqual(s.estado, "apurado")

    def test_apurar_sem_numero_e_recusado(self):
        s = self._sorteio()
        s.action_abrir()
        with self.assertRaises(ValidationError):
            s.action_apurar()

    def test_associado_inativo_nao_concorre(self):
        """Ganhador que já saiu é o pior desfecho possível."""
        vinculo = self.env["gz.clinica.paciente.convenio"].search(
            [("paciente_id", "=", self.pacientes[0].id)], limit=1)
        vinculo.ativo = False
        s = self._sorteio()
        s.action_abrir()
        self.assertNotIn(self.pacientes[0], s.numero_ids.mapped("paciente_id"))

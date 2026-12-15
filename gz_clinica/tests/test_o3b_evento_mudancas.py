# -*- coding: utf-8 -*-
"""Obra 2011, onda 3, O3B (PLANO_O3 §2, "Trava de identidade (C10)" — a parte de dados): o evento
do contrato guarda o antes/depois (`gz_mudancas`) e ganha o tipo "correcao".

* `gz_aplicar_aditivo` grava no evento "aditivo" cada campo que mudou, com o valor de antes e o de
  depois (ainda SEM a trava cumulativa — ela é do Tempo 3);
* o campo nasce no `create` e não muda nunca (nem pela marca de sistema do evento);
* LGPD: só o administrador da clínica e o do sistema leem o antes/depois.

Vermelhos no `o2_integra` (o campo e o tipo não existem): todos.
"""
from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase, marca_do_servidor


def _cpf(nove):
    """CPF válido (com os dígitos verificadores) a partir de 9 dígitos, formatado."""
    numeros = [int(c) for c in nove]
    for peso in (10, 11):
        soma = sum(n * (peso - i) for i, n in enumerate(numeros))
        resto = (soma * 10) % 11
        numeros.append(0 if resto == 10 else resto)
    s = "".join(map(str, numeros))
    return "%s.%s.%s-%s" % (s[:3], s[3:6], s[6:9], s[9:])


@tagged("post_install", "-at_install", "gz_o3b")
class TestO3BEventoMudancas(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Evento = cls.env["gz.clinica.vinculo.evento"]
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa O3B", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família O3B", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "trocas_max": 20, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0})
        cls.recepcao = new_test_user(cls.env, login="o3b_recepcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor = new_test_user(cls.env, login="o3b_gestor",
                                   groups="base.group_user,gz_clinica.group_recepcao,"
                                          "gz_clinica.group_gestor")

    def setUp(self):
        super().setUp()
        self.titular = self._gz_paciente("Marta Souza O3B", vat=_cpf("517283940"),
                                         street="Rua Velha, 10", city="Criciúma",
                                         data_nascimento="1980-03-02")
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "88123401",
            "data_adesao": self.hoje - relativedelta(months=3)})
        self.filha = self._gz_paciente("Luna Souza O3B", vat=_cpf("517283941"),
                                       data_nascimento="2016-05-10", gz_nome_mae="Marta Souza")
        self.v_dep = self.Vinculo.create({
            "paciente_id": self.filha.id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": "88123401"})

    def _evento_aditivo(self):
        evento = self.Evento.search([("vinculo_id", "=", self.v_tit.id),
                                     ("tipo", "=", "aditivo")])
        self.assertEqual(len(evento), 1)
        return evento

    def test_aditivo_grava_antes_e_depois_no_evento(self):
        estado = self.env.ref("base.state_br_sc")
        self.v_tit.gz_aplicar_aditivo({
            "titular": {"name": "Marta Souza Lima O3B", "street": "Rua Nova, 120",
                        "city": "Criciúma", "state_id": estado.id},
            "dependentes": {str(self.v_dep.id): {"data_nascimento": "2016-06-10",
                                                 "gz_nome_mae": "Marta Souza Lima"}},
            "rotulos": ["titular: nome", "titular: endereço", "Luna: nascimento"]},
            evidencia="TADIT/O3B")
        mudancas = self._evento_aditivo().gz_mudancas
        t, f = self.titular.id, self.filha.id
        self.assertCountEqual(mudancas, [
            {"paciente_id": t, "campo": "name", "antes": "Marta Souza O3B",
             "depois": "Marta Souza Lima O3B"},
            {"paciente_id": t, "campo": "street", "antes": "Rua Velha, 10",
             "depois": "Rua Nova, 120"},
            {"paciente_id": t, "campo": "state_id", "antes": None, "depois": estado.id},
            {"paciente_id": f, "campo": "data_nascimento", "antes": "2016-05-10",
             "depois": "2016-06-10"},
            {"paciente_id": f, "campo": "gz_nome_mae", "antes": "Marta Souza",
             "depois": "Marta Souza Lima"},
        ], "só o que MUDOU (a cidade igual fica de fora), com datas em ISO e a UF pelo id")

    def test_troca_de_uc_entra_no_antes_e_depois(self):
        self.v_tit.gz_aplicar_aditivo({"uc": {"de": "88123401", "para": "88123499"}})
        self.assertEqual(self._evento_aditivo().gz_mudancas, [
            {"paciente_id": self.titular.id, "campo": "uc", "antes": "88123401",
             "depois": "88123499"}])

    def test_so_gestor_e_administrador_leem_o_antes_e_depois(self):
        """LGPD: o antes/depois é dado pessoal; a recepção vê o evento, não o campo."""
        self.v_tit.gz_aplicar_aditivo({"titular": {"name": "Marta Souza Lima O3B"}})
        evento = self._evento_aditivo()
        self.assertTrue(evento.with_user(self.gestor).gz_mudancas)
        self.assertTrue(evento.with_user(self.recepcao).tipo)
        with self.assertRaises(AccessError):
            evento.with_user(self.recepcao).read(["gz_mudancas"])
        self.assertNotIn("gz_mudancas",
                         self.Evento.with_user(self.recepcao).fields_get(attributes=["type"]))

    def test_antes_e_depois_nao_muda_nem_pela_marca_do_sistema(self):
        self.v_tit.gz_aplicar_aditivo({"titular": {"name": "Marta Souza Lima O3B"}})
        evento = self._evento_aditivo()
        for env in (evento.sudo(),
                    evento.sudo().with_context(gz_evento_sistema=marca_do_servidor())):
            with self.subTest(marca=bool(env.env.context.get("gz_evento_sistema"))), \
                    self.assertRaisesRegex(UserError, "não se altera"):
                env.write({"gz_mudancas": []})
        self.assertEqual(len(evento.gz_mudancas), 1)

    def test_tipo_correcao_no_evento(self):
        """O tipo do Tempo 3 (D2) já existe: o evento "correcao" nasce com o antes/depois."""
        evento = self.v_tit._gz_evento("correcao", motivo="endereço", extra={
            "gz_mudancas": [{"paciente_id": self.titular.id, "campo": "street",
                             "antes": "Rua Velha, 10", "depois": "Rua Nova, 1"}]})
        self.assertEqual(evento.tipo, "correcao")
        self.assertEqual(evento.gz_mudancas[0]["depois"], "Rua Nova, 1")
        rotulos = dict(self.Evento._fields["tipo"]._description_selection(self.env))
        self.assertEqual(rotulos["correcao"], "Dado do cadastro corrigido (sem termo)")

# -*- coding: utf-8 -*-
"""2611b (decisões do dono, 02/11/2026): quem paga pelo CPF que já tem cadastro, e a relação com o
titular perguntada sem restringir.

* "Ou é titular, ou é dependente de titular — alguém paga": o CPF com cadastro SEM contrato ativo
  (ex-associado, paciente particular), com o nome e o nascimento iguais aos do cadastro, liga
  sozinho no envio — o cadastro existente, aguardando a aprovação, sem duplicar. Nome ou
  nascimento diferentes: "Conferir na recepção", como antes.
* TITULAR de contrato ativo: não liga; a recepção recebe o caminho — o aviso com os dependentes
  dele, o cancelamento do contrato dele e, depois, a inclusão aqui.
* A relação com o titular aceita enteado e avô/avó; nada a restringe.

Vermelhos contra `entrega-2611a`: os três casos de CPF iam para "Conferir na recepção" sem dizer
quem paga ("titular" não existia); "enteado" e "avo" não existiam na lista."""
from unittest.mock import patch

from odoo.tests import tagged

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_adesao import ENVIO, _Base
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

TERMO = "odoo.addons.gz_contratos_clinica.models.termos.GzContratoTermo._gz_termo_enviar_agora"
CPF_EXISTENTE = "111.444.777-35"


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_2611b")
class Test2611bQuemPaga(GzClinicaTestCase, _Base):

    def setUp(self):
        super().setUp()
        self.titular, self.vinculo = self._cenario(self.env)
        trava = patch(ENVIO, return_value={"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)

    def _existente(self, nome="Clara Antiga Rocha", nascimento="2012-06-01"):
        return self.env["res.partner"].create({
            "name": nome, "is_paciente": True, "vat": CPF_EXISTENTE,
            "data_nascimento": nascimento})

    def _enviar(self, nome, nascimento, parentesco="filho"):
        convite, _l = self.env["gz.clinica.adesao.convite"]._gz_criar(self.vinculo)
        adesao, _a = self.env["gz.clinica.adesao"]._gz_abrir_por_convite(convite)
        with patch(TERMO, return_value=None):
            adesao._gz_incluir([
                {"nome": nome, "data_nascimento": nascimento, "parentesco": parentesco,
                 "sexo": "F", "cpf": "11144477735", "telefone": False, "email": False,
                 "foto": False}])
        return adesao, adesao.dependente_ids

    def _pacientes_do_cpf(self):
        return self.env["res.partner"].with_context(active_test=False).search_count(
            [("vat", "in", [CPF_EXISTENTE, "11144477735"])])

    def test_sem_contrato_e_mesmo_nome_e_nascimento_liga_sozinho(self):
        pessoa = self._existente()
        adesao, linha = self._enviar("CLARA ANTIGA ROCHA", "2012-06-01")
        self.assertEqual(linha.situacao, "aguardando", linha.motivo)
        self.assertEqual(linha.partner_id, pessoa, "o cadastro que já existia")
        self.assertEqual(self._pacientes_do_cpf(), 1, "nada duplicado")
        self.assertEqual((linha.vinculo_id.titular_id, linha.vinculo_id.aguardando_aprovacao),
                         (self.titular, True))
        self.assertIn(linha.vinculo_id, adesao.vinculo_ids)
        self.assertIn("ligado sozinho", linha.motivo)
        self.assertNotIn("Já existe um paciente com este CPF", adesao.motivo_pendencia or "")

    def test_sem_contrato_mas_nascimento_diferente_vai_para_a_recepcao(self):
        self._existente()
        _adesao, linha = self._enviar("Clara Antiga Rocha", "2012-06-02")
        self.assertEqual(linha.situacao, "conferencia")
        self.assertFalse(linha.vinculo_id)
        _p, situacao, _t = linha._gz_cadastro_existente_situacao()
        self.assertEqual(situacao, "pode", "a recepção ainda pode usar o cadastro, conferindo")

    def test_titular_de_contrato_ativo_recebe_o_caminho(self):
        # obra 0512 (Q47): titular de contrato ativo é adulto
        pessoa = self._existente(nascimento=NASCIMENTO_ADULTO)
        convenio = self.vinculo.convenio_id
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        Vinculo.create({"paciente_id": pessoa.id, "convenio_id": convenio.id,
                        "numero_identificacao": "UC-CLARA-77"})
        filho = self.env["res.partner"].create({"name": "Teo Filho Rocha", "is_paciente": True,
                                                "data_nascimento": NASCIMENTO_ADULTO})
        Vinculo.create({"paciente_id": filho.id, "convenio_id": convenio.id,
                        "tipo_titularidade": "dependente", "titular_id": pessoa.id,
                        "numero_identificacao": "UC-CLARA-77"})
        _adesao, linha = self._enviar("Clara Antiga Rocha", "2012-06-01")
        self.assertEqual(linha.situacao, "conferencia", "titular ativo nunca liga sozinho")
        _p, situacao, texto = linha._gz_cadastro_existente_situacao()
        self.assertEqual(situacao, "titular")
        self.assertIn("já é titular do contrato da UC UC-CLARA-77", texto)
        self.assertIn("Teo Filho Rocha", texto)
        # OP (25/11): o menu se chama "Alterar dependentes ou editar contrato"
        self.assertIn("Alterar dependentes ou editar contrato", texto)
        self.assertIn("saem junto", texto)

    def test_relacao_aceita_enteado_e_avo(self):
        for valor in ("enteado", "avo"):
            self.assertIn(valor, dict(self.env["gz.clinica.adesao.dependente"]._fields[
                "parentesco"].selection))
        _adesao, linha = self._enviar("Rui Enteado Lima", "2014-02-02", parentesco="enteado")
        self.assertEqual(linha.parentesco, "enteado")

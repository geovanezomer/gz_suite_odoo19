# -*- coding: utf-8 -*-
"""R4f — a segurança do r4e (fim de `auditoria_adesao_1610a.md`):

* **R4e-B1**: o 4º caminho da regra "só um titular por UC" — o APROVAR da área do pré-cadastro. A UC
  do pedido (pelos dígitos) com titular ATIVO de outra pessoa, em qualquer convênio e unidade, é
  recusada com o texto do aluguel; nada é aprovado;
* **R4e-I1**: a recusa "esta UC já tem titular" nas PRÉVIAS (Editar e o "revisar" do Corrigir)
  conta no mesmo teto do Contrato de Dependentes (30 por hora) e é registrada como lá
  (`contrato_negado`).

Vermelhos contra `r4e`: o aprovar passava; as prévias não registravam nem tinham teto.

Onda 1 (P1, D11 do dono, 24/11/2026): a recusa vale no MESMO convênio (a regra do núcleo); a UC com
titular em OUTRA cooperativa passa (só o alerta na ficha) —
`test_aprovar_com_uc_de_titular_de_outra_cooperativa_passa`."""
from odoo.tests import HttpCase, tagged

from ..models.contrato_dependentes import CONTRATOS_POR_HORA
from .comum_r4 import UC_NOVA, _R4
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

ALUGUEL = "Esta UC já tem um titular ativo. Se a pessoa anterior se mudou"


@tagged("post_install", "-at_install", "gz_up_fr4", "gz_portal_recepcao")
class TestR4fUCAprovarETeto(_R4, HttpCase):

    def _titular_ativo_no_convenio(self, uc, nome="Morador Anterior R4f"):
        """O morador anterior, titular ativo da UC no MESMO convênio (D11: é o que recusa)."""
        morador = self.env["res.partner"].create({"name": nome, "is_paciente": True,
                                                  "data_nascimento": NASCIMENTO_ADULTO})
        return self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": morador.id, "convenio_id": self.coop.id, "numero_identificacao": uc})

    def _titular_ativo_em_outra_cooperativa(self, uc, nome="Morador Vizinho R4f"):
        unidade_b = self.env["res.company"].create({"name": "Unidade D (r4f)"})
        coop_b = self.env["res.partner"].create({"name": "Cooperativa D (r4f)", "is_company": True,
                                                 "is_convenio": True, "is_cooperativa": True,
                                                 "convenio_company_id": unidade_b.id})
        morador = self.env["res.partner"].create({"name": nome, "is_paciente": True,
                                                  "data_nascimento": NASCIMENTO_ADULTO})
        return self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": morador.id, "convenio_id": coop_b.id, "numero_identificacao": uc})

    def _negados(self, campo=None):
        dominio = [("usuario_id", "=", self.recep.id), ("ato", "=", "contrato_negado")]
        if campo:
            dominio.append(("campo", "=", campo))
        return self.env["gz.recepcao.log"].sudo().search_count(dominio)

    # ── R4e-B1 ──────────────────────────────────────────────────────────
    def test_aprovar_cadastro_com_uc_de_titular_ativo_e_recusado(self):
        pedido = self._cadastro_assinado()
        # a outra família entrou DEPOIS do envio (o Contrato de Dependentes já confere na criação):
        # o número com pontos (e o zero à esquerda), o pedido só com os dígitos — a mesma chave
        self._titular_ativo_no_convenio("0123.456.789")
        resposta = self._aprovar_na_area(pedido)
        self.assertNotIn("aviso=aprovado", resposta.headers.get("Location", ""))
        self.assertIn(ALUGUEL, resposta.text)
        self.assertNotIn("Morador Anterior R4f", resposta.text)
        self.assertNotIn("Unidade D", resposta.text)
        self.assertEqual(pedido.estado, "pendente", "nada aprovado")
        self.assertFalse(pedido.titular_vinculo_id.filtered("ativo"), "nenhum vínculo ativo")

    def test_aprovar_com_uc_de_titular_de_outra_cooperativa_passa(self):
        """D11: os mesmos dígitos em outra cooperativa podem ser outra conta de luz — aprova, e a
        ficha guarda o alerta (sem dizer de quem nem onde)."""
        pedido = self._cadastro_assinado()
        self._titular_ativo_em_outra_cooperativa("123.456.789")
        resposta = self._aprovar_na_area(pedido)
        self.assertIn("aviso=aprovado", resposta.headers.get("Location", ""), resposta.text[-800:])
        vinculo = pedido.titular_vinculo_id
        self.assertTrue(vinculo.ativo)
        self.assertTrue(vinculo.gz_uc_alerta)
        notas = " ".join(vinculo.paciente_id.message_ids.mapped(lambda m: m.body or ""))
        self.assertNotIn("Morador Vizinho", notas)

    def test_aprovar_com_uc_livre_ou_do_proprio_titular_passa(self):
        pedido = self._cadastro_assinado()
        # outro pedido ABERTO de outra pessoa com a mesma UC não trava a aprovação (só titular ativo)
        self.env["gz.clinica.adesao"].sudo().create({
            "company_id": self.unidade.id, "convenio_id": self.coop.id, "cpf": "52998224725",
            "tipo": "cadastro", "estado": "pendente", "t_uc": "123456789"})
        resposta = self._aprovar_na_area(pedido)
        self.assertIn("aviso=aprovado", resposta.headers.get("Location", ""), resposta.text[-800:])
        self.assertEqual(pedido.estado, "concluida")

    # ── R4e-I1 ──────────────────────────────────────────────────────────
    def test_previa_do_editar_registra_e_conta_no_teto(self):
        vinculo = self._contrato_aprovado().titular_vinculo_id
        self._titular_ativo_no_convenio("987.654.321")
        antes = self._negados("uc")
        _h, revisao, confirmacao = self._editar(vinculo, foto=True, uc=UC_NOVA, conta_no_nome="1")
        self.assertIsNone(confirmacao)
        self.assertIn(ALUGUEL, revisao.text)
        self.assertEqual(self._negados("uc"), antes + 1, "a recusa da prévia é registrada")
        # no teto: com 30 na hora, a prévia recusa ANTES de responder sobre a UC (mesmo a livre)
        Log = self.env["gz.recepcao.log"].with_user(self.recep).sudo()
        for _i in range(CONTRATOS_POR_HORA - self._negados()):
            Log._gz_registrar("contrato_negado", empresa=self.unidade)
        _h, revisao, confirmacao = self._editar(vinculo, foto=True, uc="44556677",
                                                conta_no_nome="1")
        self.assertIsNone(confirmacao)
        self.assertIn("Muitas tentativas nesta hora", revisao.text)
        self.assertNotIn(ALUGUEL, revisao.text)

    def test_revisar_do_corrigir_registra_e_conta_no_teto(self):
        pedido = self._cadastro_assinado()
        self._titular_ativo_no_convenio("555666777")
        antes = self._negados("uc")
        revisao, confirmacao = self._corrigir(pedido, uc="555666777", foto=True)
        self.assertIsNone(confirmacao)
        self.assertIn(ALUGUEL, revisao.text)
        self.assertEqual(self._negados("uc"), antes + 1)
        Log = self.env["gz.recepcao.log"].with_user(self.recep).sudo()
        for _i in range(CONTRATOS_POR_HORA - self._negados()):
            Log._gz_registrar("contrato_negado", empresa=self.unidade)
        revisao, confirmacao = self._corrigir(pedido, uc="88990011", foto=True)
        self.assertIsNone(confirmacao)
        self.assertIn("Muitas tentativas nesta hora", revisao.text)
        # o Contrato de Dependentes continua no mesmo teto (a mesma conta)
        self.assertIn("Muitos contratos enviados nesta hora", self._enviar().text)

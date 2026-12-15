# -*- coding: utf-8 -*-
"""2611a — onda 1 do conselho de 02/11/2026, com as decisões do dono.

* "Resolver antes de aprovar" na ficha: "Tirar do pedido" e "Usar o cadastro existente" na linha
  em "Conferir na recepção"; "Troca de celular confirmada" pela recepção (decisão 1); o dependente
  de outra família mostra o caminho (excluir lá, incluir aqui — decisão 4);
* o nome que mudou (casamento) aprova com "É a mesma pessoa" marcado (OD-03);
* desistência registrada e aberta barra o Aprovar (ENG-05); sem termo assinado, ou com quem entrou
  depois da assinatura sem termo, também (ENG-06);
* aprovado em papel: o aviso manda LIGAR, com o telefone do cadastro (decisão 5);
* o encerramento automático de 30 dias não pega papel, aditivo nem exclusão (OD-06/ENG-10);
* "Editar contrato" acha a adesão assinada em papel (OD-05);
* o termo que não saiu é "assinatura" no Reenviar (OD-04).

Vermelhos contra `entrega-2610o`: as rotas não existem (404); o Aprovar só recusava; a desistência
não barrava; o aviso do papel não existia; o domínio pegava o papel; o papel não contava."""
import base64
from datetime import timedelta

from odoo import fields
from odoo.tests import HttpCase, tagged

from odoo.addons.gz_clinica_adesao.tests.test_conferencia import so_digitos
from odoo.addons.gz_clinica.tests.fabrica import cpf as _cpf

from .comum import AREA, CenarioRecepcao
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO


@tagged("post_install", "-at_install", "gz_up_2611a", "gz_portal_recepcao")
class Test2611aResolver(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")
        cls._montar_recepcao()
        for empresa in cls.unidades:
            empresa.write({"gz_adesao_janela_inicio": 0.0, "gz_adesao_janela_fim": 24.0})
            empresa._gz_adesao_mensagens_garantir()

    def setUp(self):
        super().setUp()
        self.recep1 = self.recep[self.u1.id]
        self.d1 = self.dados[self.u1.id]
        for chave in ("conferir", "conferir_cadastro"):
            self.d1[chave].sudo().primeiro_envio_em = self.d1[chave].enviada_em
        self.inc = self.d1["conferir"]
        self.cad = self.d1["conferir_cadastro"]
        self._entrar(self.recep1)

    def _pagina(self, pedido):
        return AREA + "/pedido/%d" % pedido.id

    def _aprovar(self, pedido, extra=None):
        return self._ato(self._pagina(pedido) + "/aprovar",
                         dict(self._checklist_ok(pedido), **(extra or {})), self._pagina(pedido))

    def _paciente(self, nome, base):
        return self.env["res.partner"].create({
            "name": nome, "is_paciente": True, "vat": _cpf(base), "data_nascimento": "2016-04-02"})

    def _linha_conferencia(self, pedido, pessoa):
        return self.env["gz.clinica.adesao.dependente"].sudo().create({
            "adesao_id": pedido.id, "nome": pessoa.name, "cpf": so_digitos(pessoa.vat),
            "data_nascimento": pessoa.data_nascimento, "sexo": "M", "parentesco": "filho",
            "situacao": "conferencia",
            "motivo": "Já existe um paciente com este CPF: a recepção confere."})

    def _log(self, ato, pedido):
        return self.env["gz.recepcao.log"].sudo().search_count(
            [("usuario_id", "=", self.recep1.id), ("ato", "=", ato), ("pedido_id", "=", pedido.id)])

    # ── Tirar do pedido ────────────────────────────────────────────────
    def test_tirar_do_pedido_libera_o_aprovar(self):
        pessoa = self._paciente("Otto Conferir Ramos", "713348801")
        linha = self._linha_conferencia(self.inc, pessoa)
        html = self.url_open(self._pagina(self.inc)).text
        self.assertIn("Resolver antes de aprovar", html)
        self.assertIn("/tirar/%d" % linha.id, html)
        self.assertIn("/usar_cadastro/%d" % linha.id, html, "sem família ativa: pode usar")
        resposta = self._aprovar(self.inc)
        self.inc.invalidate_recordset()
        self.assertNotEqual(self.inc.estado, "concluida", "a linha a conferir barra")
        resposta = self._ato(self._pagina(self.inc) + "/tirar/%d" % linha.id, {},
                             self._pagina(self.inc))
        self.assertEqual(resposta.status_code, 303, self._erros(resposta.text))
        self.assertIn("aviso=tirado", resposta.headers["Location"])
        self.assertNotEqual(linha.situacao, "conferencia")
        self.assertEqual(self._log("tirou_do_pedido", self.inc), 1)
        self.assertNotIn("Resolver antes de aprovar", self.url_open(self._pagina(self.inc)).text)
        resposta = self._aprovar(self.inc)
        self.assertEqual(resposta.status_code, 303, self._erros(resposta.text))
        self.inc.invalidate_recordset()
        self.assertEqual(self.inc.estado, "concluida")

    # ── Usar o cadastro existente ──────────────────────────────────────
    def test_usar_cadastro_exige_conferir_e_liga_aguardando(self):
        pessoa = self._paciente("Pia Conferir Ramos", "713348802")
        linha = self._linha_conferencia(self.inc, pessoa)
        rota = self._pagina(self.inc) + "/usar_cadastro/%d" % linha.id
        self._ato(rota, {}, self._pagina(self.inc))
        self.assertEqual(linha.situacao, "conferencia", "sem 'Conferi o documento' nada muda")
        self.assertEqual(self._log("usou_cadastro", self.inc), 0)
        resposta = self._ato(rota, {"conferiu": "1"}, self._pagina(self.inc))
        self.assertEqual(resposta.status_code, 303, self._erros(resposta.text))
        self.assertIn("aviso=cadastro_ligado", resposta.headers["Location"])
        linha.invalidate_recordset()
        self.assertEqual(linha.situacao, "aguardando")
        self.assertEqual(linha.vinculo_id.paciente_id, pessoa)
        self.assertTrue(linha.vinculo_id.aguardando_aprovacao)
        self.assertEqual(self._log("usou_cadastro", self.inc), 1)
        # quem entrou depois da assinatura não é aprovado sem um termo assinado com ele
        self._aprovar(self.inc)
        self.inc.invalidate_recordset()
        self.assertNotEqual(self.inc.estado, "concluida")
        self.assertFalse(linha.vinculo_id.ativo)

    def test_dependente_de_outra_familia_mostra_o_caminho(self):
        pessoa = self._paciente("Rui Outra Ramos", "713348803")
        outro = self.d1["resolvido"].titular_vinculo_id
        self.env["gz.clinica.paciente.convenio"].sudo().create({
            "paciente_id": pessoa.id, "convenio_id": outro.convenio_id.id,
            "tipo_titularidade": "dependente", "titular_id": outro.paciente_id.id,
            "numero_identificacao": outro.numero_identificacao})
        linha = self._linha_conferencia(self.inc, pessoa)
        html = self.url_open(self._pagina(self.inc)).text
        self.assertIn("exclua da família atual", html)
        self.assertNotIn("/usar_cadastro/%d" % linha.id, html, "outra família: sem o botão")
        self.assertIn("/tirar/%d" % linha.id, html)

    # ── Troca de celular (decisão 1) ───────────────────────────────────
    def test_recepcao_confirma_a_troca_de_celular(self):
        """Obra 0811 (Q2/ENG-CONTATO-4, N2b): a "Troca de celular confirmada" passa pelo método
        único do núcleo e exige a PROVA do pedido — o código confirmado SÓ no celular novo, pelo
        WhatsApp. Sem ela, nada muda e a tela manda ao "Atualizar contato"; com ela, como antes."""
        titular = self.env["res.partner"].create({
            "name": "Telma Troca Souza", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("713348804"),
            "phone": "+55 48 99911-2233"})
        coop = self.d1["coop"]
        vinculo = self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": titular.id, "convenio_id": coop.id, "numero_identificacao": "UC-TROCA-1",
            "data_adesao": self.hoje - timedelta(days=90)})
        pedido = self._pedido(titular, vinculo, self.u1, nomes=["Teo Troca Souza"])
        pedido.sudo().write({"tipo": "inclusao", "troca_celular": True,
                             "celular": "48988776655", "primeiro_envio_em": fields.Datetime.now()})
        self.assertTrue(pedido._gz_troca_a_confirmar())
        html = self.url_open(self._pagina(pedido)).text
        self.assertIn("/confirmar_troca", html)
        rota = self._pagina(pedido) + "/confirmar_troca"
        self._ato(rota, {}, self._pagina(pedido))
        pedido.invalidate_recordset()
        self.assertFalse(pedido.troca_confirmada_em, "sem conferir o documento, nada muda")
        # sem a prova (o código não foi confirmado só no celular novo): recusa, nada muda
        resposta = self._ato(rota, {"conferiu": "1"}, self._pagina(pedido))
        self.assertEqual(resposta.status_code, 200)
        self.assertIn("não teve o código confirmado só nele", resposta.text)
        self.assertIn("Atualizar contato", resposta.text)
        pedido.invalidate_recordset()
        titular.invalidate_recordset()
        self.assertFalse(pedido.troca_confirmada_em)
        self.assertTrue(so_digitos(titular.phone).endswith("48999112233"))
        # com a prova (o código foi ao celular novo pelo WhatsApp e foi confirmado no pedido)
        pedido.sudo().write({"celular_confirmado_wa": True, "celular_nao_confirmado": False,
                             "email_codigo": False})
        resposta = self._ato(rota, {"conferiu": "1"}, self._pagina(pedido))
        self.assertEqual(resposta.status_code, 303, self._erros(resposta.text))
        self.assertIn("aviso=troca_confirmada", resposta.headers["Location"])
        pedido.invalidate_recordset()
        titular.invalidate_recordset()
        self.assertTrue(pedido.troca_confirmada_em)
        self.assertTrue(so_digitos(titular.phone).endswith("48988776655"))
        self.assertEqual(self._log("confirmou_troca", pedido), 1)

    # ── o nome mudou (OD-03) ───────────────────────────────────────────
    def test_nome_diferente_aprova_com_mesma_pessoa(self):
        self.assertTrue(self.cad.gz_titular_divergente, "o cenário tem o nome divergente")
        self.assertIn('name="mesma_pessoa"', self.url_open(self._pagina(self.cad)).text)
        self._aprovar(self.cad)
        self.cad.invalidate_recordset()
        self.assertNotEqual(self.cad.estado, "concluida", "sem a marca, a divergência barra")
        resposta = self._aprovar(self.cad, {"mesma_pessoa": "1"})
        self.assertEqual(resposta.status_code, 303, self._erros(resposta.text))
        self.cad.invalidate_recordset()
        self.assertEqual(self.cad.estado, "concluida")

    # ── desistência aberta (ENG-05) ────────────────────────────────────
    def test_desistencia_aberta_barra_o_aprovar(self):
        self.env["gz.recepcao.desistencia"].sudo().create({
            "empresa_id": self.u1.id, "tipo": "desistencia", "canal": "telefone",
            "data_pedido": fields.Datetime.now(), "pedido_id": self.inc.id,
            "titular_id": self.inc.titular_id.id, "usuario_nome": "Rosana"})
        self.assertIn("Não aprove", self.url_open(self._pagina(self.inc)).text)
        self._aprovar(self.inc)
        self.inc.invalidate_recordset()
        self.assertNotEqual(self.inc.estado, "concluida")

    # ── papel: ligar (decisão 5) ───────────────────────────────────────
    def test_aprovado_em_papel_manda_ligar(self):
        self.env.cr.execute("UPDATE gz_clinica_adesao SET assinatura_papel = TRUE WHERE id = %s",
                            (self.inc.id,))
        self.inc.invalidate_recordset()
        resposta = self._aprovar(self.inc)
        self.assertEqual(resposta.status_code, 303, self._erros(resposta.text))
        self.assertIn("aviso=aprovado_papel", resposta.headers["Location"])
        html = self.url_open(resposta.headers["Location"]).text
        self.assertIn("LIGUE", html)
        self.assertIn(self.inc.titular_id.phone, html)


@tagged("post_install", "-at_install", "gz_up_2611a", "gz_portal_recepcao")
class Test2611aServidor(CenarioRecepcao, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_recepcao()
        cls.d1 = cls.dados[cls.u1.id]

    def test_trinta_dias_nao_encerra_papel_aditivo_nem_exclusao(self):
        Adesao = self.env["gz.clinica.adesao"]
        dominio = Adesao._gz_dominio_sem_assinatura_extra()
        for campo in ("assinatura_papel", "gz_rc_aditivo", "gz_rc_exclusao"):
            self.assertIn((campo, "=", False), dominio, campo)
        pedido = self.d1["crm"]
        antigo = fields.Datetime.now() - timedelta(days=60)
        pedido.sudo().write({"enviada_em": antigo})
        corte = fields.Datetime.now() - timedelta(days=30)
        self.assertIn(pedido, Adesao._gz_sem_assinatura(self.u1, corte, 500))
        self.env.cr.execute("UPDATE gz_clinica_adesao SET assinatura_papel = TRUE WHERE id = %s",
                            (pedido.id,))
        pedido.invalidate_recordset()
        self.assertNotIn(pedido, Adesao._gz_sem_assinatura(self.u1, corte, 500))

    def test_editar_contrato_acha_a_adesao_em_papel(self):
        vinculo = self.d1["vinculo"]
        tipo = self.env.ref("gz_contratos_clinica.tipo_termo_adesao")
        contrato = self.env["gz.contrato"].with_context(tracking_disable=True).create({
            "tipo_id": tipo.id, "company_id": self.u1.id, "vinculo_id": vinculo.id})
        contrato.with_context(gz_contrato_interno=True).write({
            "estado": "assinado", "assinatura_meio": "papel",
            "papel_documento": base64.b64encode(b"%PDF-1.4\n% papel\n%%EOF\n"),
            "data_assinatura": fields.Datetime.now()})
        self.assertEqual(self.env["gz.recepcao.editar"]._gz_contrato_assinado(vinculo), contrato)

    def test_termo_que_nao_saiu_e_assinatura_no_reenviar(self):
        pedido = self.d1["conferir"]
        termo = pedido._gz_termos()[:1]
        termo.with_context(gz_contrato_interno=True).write(
            {"estado": "gerado", "envio_erro": "CPF do dependente inválido"})
        self.assertTrue(pedido._gz_termos_que_nao_sairam())
        self.assertEqual(self.env["gz.recepcao.acao"]._gz_tipo_reenvio(pedido), "assinatura")

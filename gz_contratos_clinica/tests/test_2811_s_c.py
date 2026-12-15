# -*- coding: utf-8 -*-
"""Obra 2811 (F2.1, ENG-3/ODO-1), frente C — a tarefa do termo na caixa do gestor.

O `gz_contratos` é genérico e agenda "Assinatura vencida" e "Contrato assinado: efeito pendente" no
tipo devolvido por `gz.contrato._gz_tipo_atividade` ("A fazer"); esta ponte o troca por
`TIPO_GESTOR`, e as duas tarefas caem na caixa "Para o gestor". A migração `post-20-gestor-caixa-
tipo` passa as abertas desses dois resumos (só elas; idempotente).

Vermelho no código antigo (168f507): o tipo é "A fazer" e a migração não existe.
"""
import base64
import glob
import importlib.util
import os
from datetime import timedelta

from odoo import fields
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.models.gestor_caixa import TIPO_GESTOR
from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase

from .test_fr9_papel import _jpeg
from .test_termos import _ligar_termos

CPF = "529.982.247-25"
LOGS_ESPERADOS = ("odoo.addons.gz_sign.models.gz_sign_pdf",
                  "odoo.addons.gz_contratos.models.contrato")


@tagged("post_install", "-at_install", "gz_s_c", "gz_contratos_clinica")
class TestS2811TermoGestor(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        icp = cls.env["ir.config_parameter"].sudo()
        icp.set_param("gz_sign.codigo_exigir", False)
        icp.set_param("gz_sign.link_email", "True")
        rep = cls.env["res.partner"].create(
            {"name": "Representante 2811", "email": "rep.2811@convsul.test"})
        cls.env.company.write({"gz_contratos_representante_id": rep.id,
                               "gz_contratos_representante_cargo": "Sócio"})
        cls.tipo = cls.env["gz.contrato.tipo"].create(
            {"name": "Termo 2811", "codigo": "T2811C", "ordem": "sequencial"})
        modelo = cls.env["gz.contrato.modelo"].create({"name": "Termo 2811", "tipo_id": cls.tipo.id})
        versao = cls.env["gz.contrato.modelo.versao"].create({
            "modelo_id": modelo.id, "corpo": "<p>Contratante {{ contratante.nome }}.</p>"})
        versao.action_publicar()
        cls.tipo.modelo_id = modelo
        cls.gestor_tipo = cls.env.ref(TIPO_GESTOR)

    def _contrato(self):
        contrato = self.env["gz.contrato"].create({
            "tipo_id": self.tipo.id, "parte_ids": [(0, 0, {
                "papel": "contratante", "nome": "Maria 2811", "documento": CPF,
                "email": "maria.2811@t.com"})]})
        contrato.action_criar_pedido_assinatura()
        contrato.request_id.action_enviar()
        return contrato, contrato.request_id

    def _atividade(self, contrato, resumo):
        atividade = contrato.activity_ids.filtered(lambda a: a.summary == resumo)
        self.assertEqual(len(atividade), 1)
        return atividade

    def test_gancho_da_ponte(self):
        self.assertEqual(self.env["gz.contrato"]._gz_tipo_atividade(), TIPO_GESTOR)

    def test_assinatura_vencida_na_caixa_do_gestor(self):
        contrato, pedido = self._contrato()
        pedido.validade = fields.Date.today() - timedelta(days=1)
        self.env["gz.sign.request"]._cron_gz_sign_diario()
        self.assertEqual(pedido.state, "vencido")
        self.assertEqual(self._atividade(contrato, "Assinatura vencida").activity_type_id,
                         self.gestor_tipo)

    def test_efeito_pendente_na_caixa_do_gestor(self):
        contrato, pedido = self._contrato()
        self.env.cr.execute("UPDATE gz_contrato_tipo SET efeito = 'inexistente' WHERE id = %s",
                            (self.tipo.id,))
        self.tipo.invalidate_recordset()
        contrato.invalidate_recordset()
        with mute_logger(*LOGS_ESPERADOS):
            for signatario in pedido.signatario_ids.sorted("sequence"):
                signatario._gz_registrar_assinatura(aceite=signatario.nome)
        self.assertEqual(contrato.efeito_estado, "falhou")
        self.assertEqual(
            self._atividade(contrato, "Contrato assinado: efeito pendente").activity_type_id,
            self.gestor_tipo)

    def test_migracao_passa_so_as_abertas_dos_dois_assuntos(self):
        caminhos = glob.glob(os.path.join(os.path.dirname(os.path.dirname(__file__)),
                                          "migrations", "*", "post-20-gestor-caixa-tipo.py"))
        self.assertEqual(len(caminhos), 1, "a migração existe (uma só)")
        spec = importlib.util.spec_from_file_location("gz_s2811c_migracao_termos", caminhos[0])
        migracao = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migracao)
        contrato, _pedido = self._contrato()
        todo = "mail.mail_activity_data_todo"
        vencida = contrato.activity_schedule(todo, summary="Assinatura vencida")
        efeito = contrato.activity_schedule(todo, summary="Contrato assinado: efeito pendente")
        outra = contrato.activity_schedule(todo, summary="Outra coisa do termo")
        feita = contrato.activity_schedule(todo, summary="Assinatura vencida")
        feita.action_archive()
        migracao.migrate(self.env.cr, "19.0.2.29.0")
        self.assertEqual((vencida | efeito).activity_type_id, self.gestor_tipo)
        self.assertEqual(outra.activity_type_id, self.env.ref(todo), "outro assunto não muda")
        self.assertEqual(feita.activity_type_id, self.env.ref(todo), "a feita não muda")
        migracao.migrate(self.env.cr, "19.0.2.29.0")
        self.assertEqual((vencida | efeito).activity_type_id, self.gestor_tipo)


@tagged("post_install", "-at_install", "gz_s_c", "gz_contratos_clinica")
class TestS2811PapelDoBackend(GzClinicaTestCase):
    """Obra 2811 (F1.2, ENG-B1): "Termo e ações" → "Registrar termo em papel" fecha o termo
    eletrônico aberto pela via do balcão (`_gz_assinar_em_papel`). Vermelho no 168f507: o
    assistente ia direto ao aceite do núcleo e o termo ficava "em assinatura", com o link vivo."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (papel 2811)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano papel 2811", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 10, "trocas_periodo_meses": 12,
            "dependentes_max": 5})

    def setUp(self):
        super().setUp()
        titular = self._gz_paciente("Titular Papel 2811", vat="529.982.247-25",
                                    email="t@papel2811.test")
        self.vinculo = self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-PAPEL-2811"})

    def _assistente(self):
        acao = self.vinculo.action_gz_registrar_aceite()
        return self.env[acao["res_model"]].with_context(**acao["context"]).create({
            "arquivo": base64.b64encode(_jpeg()), "arquivo_nome": "termo.jpg"})

    def test_papel_pelo_backend_fecha_o_termo_eletronico(self):
        self.env["gz.contrato"]._cron_gz_termos_enviar()
        termo = self.vinculo.gz_termo_contrato_id
        pedido = termo.request_id
        self.assertEqual((termo.estado, pedido.state), ("em_assinatura", "enviado"), "premissa")
        assistente = self._assistente()
        self.assertEqual(assistente.metodo, "presencial")
        assistente.action_confirmar()
        self.assertEqual((termo.estado, termo.assinatura_meio), ("assinado", "papel"))
        self.assertEqual(pedido.state, "cancelado", "o link e os lembretes param")
        self.assertEqual((self.vinculo.aceite_estado, self.vinculo.aceite_metodo),
                         ("aceito", "presencial"), "o efeito registra o aceite (uma vez)")
        self.assertEqual(self.vinculo.gz_termo_situacao, "assinado")

    def test_sem_termo_aberto_o_assistente_segue_o_nucleo(self):
        # guarda: sem termo (envio automático da adesão desligado), o aceite presencial de sempre
        self.vinculo.gz_contrato_ids.sudo().with_context(gz_contrato_interno=True).write(
            {"estado": "cancelado", "envio_pendente": False})
        self.vinculo.invalidate_recordset()
        self.assertFalse(self.vinculo._gz_termo_aberto_para_papel())
        self._assistente().action_confirmar()
        self.assertEqual((self.vinculo.aceite_estado, self.vinculo.aceite_metodo),
                         ("aceito", "presencial"))

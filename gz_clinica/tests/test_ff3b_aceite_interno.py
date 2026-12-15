# -*- coding: utf-8 -*-
"""FF3B (19/10/2026, entrega 1910b): a marca `gz_aceite_interno` só vale no servidor.

Pendência da FF3 (a mesma classe da F2-M1): o `write` do vínculo recusa regravar o aceite do
contrato (`aceite_estado`, `aceite_em`, `aceite_metodo`, `aceite_evidencia`, o termo anexado)
fora dos meios próprios — mas a liberação vinha do CONTEXTO (`gz_aceite_interno`), e o contexto de
uma RPC é do cliente. A recepção mandava a marca pela rota `/web/dataset/call_kw` e regravava o
aceite: de volta a "pendente" (e sem aceite a multa não é cobrada), ou "aceito" sem prova
nenhuma. Agora a marca só vale em `sudo`; os dois caminhos próprios (`gz_registrar_aceite` e
`gz_aceite_reabrir`) gravam em `sudo` depois de conferir o papel — e por eles passam a
assinatura, o código por WhatsApp, o termo presencial, a readesão e a transferência.

As gravações de "pessoa" são da RECEPÇÃO (ou do gestor) com o contexto que o cliente mandaria (o
`call_kw` faz `records.with_context(context)`, sem `sudo`). Rodar: --test-tags gz_up_ff3b
"""
import base64
import re
from types import SimpleNamespace
from unittest.mock import patch

from dateutil.relativedelta import relativedelta

from odoo import fields
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tests import new_test_user, tagged

from .comum import GzClinicaTestCase, marca_do_servidor

MEIOS_PROPRIOS = "meios próprios"
PDF = base64.b64encode(b"%PDF-1.4 termo de teste FF3B")
#: o que a RPC forjada tentava regravar num aceite registrado
REGRAVACOES = (
    {"aceite_estado": "pendente"},
    {"aceite_em": False},
    {"aceite_metodo": "whatsapp"},
    {"aceite_evidencia": "Forjado pela RPC"},
    {"aceite_documento": False, "aceite_documento_nome": False},
    {"aceite_estado": "pendente", "aceite_em": False, "aceite_metodo": False,
     "aceite_evidencia": False, "aceite_documento": False, "aceite_documento_nome": False},
)


@tagged("post_install", "-at_install", "gz_up_ff3b")
class TestAceiteInternoSoDoServidor(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Obra 2811 (F3.1): o aceite por código está congelado (o servidor recusa); os testes do
        # código congelado o descongelam até a remoção.
        cls.startClassPatcher(patch("odoo.addons.gz_clinica.models.aceite_contrato.ACEITE_POR_CODIGO_CONGELADO", False))
        cls.hoje = fields.Date.context_today(cls.env["res.partner"])
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Convênio Aceite (ff3b)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Família 12 meses (ff3b)", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "proporcional", "multa_percentual": 100.0,
            "trocas_max": 20, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0})
        cls.recepcao = new_test_user(cls.env, login="ff3b_recepcao",
                                     groups="base.group_user,gz_clinica.group_recepcao")
        cls.gestor = new_test_user(
            cls.env, login="ff3b_gestor",
            groups="base.group_user,gz_clinica.group_gestor,base.group_partner_manager")
        cls.n = 0

    def _titular(self, aceito=False):
        type(self).n += 1
        pessoa = self._gz_paciente("Titular Aceite FF3B %02d" % self.n, phone="48999990000")
        vinculo = self.Vinculo.create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-AFF3B-%02d" % self.n,
            "data_adesao": self.hoje - relativedelta(months=3)})
        if aceito:
            vinculo.gz_registrar_aceite("presencial", "termo de teste FF3B")
        return vinculo

    def _assistente(self, vinculo, usuario, **vals):
        return self.env["gz.clinica.aceite.wizard"].with_user(usuario).create(
            dict({"vinculo_id": vinculo.id}, **vals))

    # ── vermelhos: a marca forjada pela RPC não regrava o aceite ──────────
    def test_marca_forjada_nao_regrava_o_aceite_registrado(self):
        vinculo = self._titular(aceito=True)
        multa = vinculo.gz_calcular_multa()[0]
        self.assertGreater(multa, 0, "com aceite, a saída antecipada tem multa")
        for usuario in (self.recepcao, self.gestor):
            for vals in REGRAVACOES:
                with self.subTest(usuario=usuario.login, vals=vals), self.env.cr.savepoint():
                    with self.assertRaisesRegex(UserError, MEIOS_PROPRIOS):
                        vinculo.with_user(usuario).with_context(
                            gz_aceite_interno=True).write(vals)
        vinculo.invalidate_recordset()
        self.assertEqual(vinculo.aceite_estado, "aceito")
        self.assertEqual(vinculo.aceite_metodo, "presencial")
        self.assertEqual(vinculo.aceite_evidencia, "termo de teste FF3B")
        self.assertEqual(vinculo.gz_calcular_multa()[0], multa, "a multa continua cobrável")

    def test_marca_forjada_nao_forja_um_aceite(self):
        """O outro lado: "aceito" sem prova nenhuma deixaria a multa cobrável."""
        vinculo = self._titular()
        for usuario in (self.recepcao, self.gestor):
            with self.subTest(usuario=usuario.login), self.env.cr.savepoint():
                with self.assertRaisesRegex(UserError, MEIOS_PROPRIOS):
                    vinculo.with_user(usuario).with_context(gz_aceite_interno=True).write({
                        "aceite_estado": "aceito", "aceite_em": fields.Datetime.now(),
                        "aceite_metodo": "presencial", "aceite_evidencia": "Forjado"})
        vinculo.invalidate_recordset()
        self.assertEqual(vinculo.aceite_estado, "pendente")
        self.assertEqual(vinculo.gz_calcular_multa(), (0.0, 0))

    def test_marca_forjada_pela_ficha_do_paciente(self):
        """A mesma gravação pela ficha (a linha do convênio dentro do paciente)."""
        vinculo = self._titular(aceito=True)
        ficha = vinculo.paciente_id.with_user(self.recepcao).with_context(gz_aceite_interno=True)
        with self.assertRaisesRegex(UserError, MEIOS_PROPRIOS):
            ficha.write({"convenio_ids": [Command.update(vinculo.id,
                                                         {"aceite_estado": "pendente"})]})
        vinculo.invalidate_recordset()
        self.assertEqual(vinculo.aceite_estado, "aceito")

    # ── guardas: os caminhos próprios continuam ───────────────────────────
    def test_termo_presencial_pelo_assistente(self):
        vinculo = self._titular()
        self._assistente(vinculo, self.recepcao, metodo="presencial", arquivo=PDF,
                         arquivo_nome="termo_assinado.pdf").action_confirmar()
        self.assertEqual(vinculo.aceite_estado, "aceito")
        self.assertEqual(vinculo.aceite_metodo, "presencial")
        self.assertEqual(vinculo.aceite_documento_nome, "termo_assinado.pdf")
        self.assertGreater(vinculo.gz_calcular_multa()[0], 0)

    def test_codigo_por_whatsapp_pelo_assistente(self):
        vinculo = self._titular()
        enviado = {}

        def capturar(registro, telefone, texto):
            enviado["texto"] = texto
            return True

        assistente = self._assistente(vinculo, self.recepcao, metodo="whatsapp",
                                      telefone="48999990000")
        with patch.object(type(vinculo), "_gz_enviar_codigo_aceite", capturar):
            assistente.action_enviar_codigo()
        assistente.codigo = re.search(r"\b(\d{6})\b", enviado["texto"]).group(1)
        assistente.action_confirmar()
        self.assertEqual(vinculo.aceite_estado, "aceito")
        self.assertEqual(vinculo.aceite_metodo, "whatsapp")

    def test_assinatura_eletronica_concluida(self):
        """O gancho do `gz_sign` (`_gz_sign_concluido`) registra o aceite com o termo assinado."""
        vinculo = self._titular()
        pedido = SimpleNamespace(display_name="GZS-FF3B", documento_assinado=PDF,
                                 documento_assinado_nome="termo_adesao_assinado.pdf")
        vinculo.with_user(self.recepcao)._gz_sign_concluido(pedido)
        self.assertEqual(vinculo.aceite_estado, "aceito")
        self.assertEqual(vinculo.aceite_metodo, "assinatura")
        self.assertEqual(vinculo.aceite_documento_nome, "termo_adesao_assinado.pdf")

    def test_reabrir_e_readesao_limpam_o_aceite(self):
        vinculo = self._titular(aceito=True)
        vinculo.with_user(self.recepcao).gz_aceite_reabrir()
        self.assertEqual(vinculo.aceite_estado, "pendente")
        self.assertFalse(vinculo.aceite_em or vinculo.aceite_metodo or vinculo.aceite_evidencia)
        # Readesão (o titular que volta): contrato novo, aceite de novo — mas em LINHA NOVA (D6,
        # onda 1 de 24/11/2026: religar a linha cancelada pela lista é recusado; o aceite anterior
        # fica como estava, `test_o1b_readesao.py`).
        vinculo.gz_registrar_aceite("presencial", "termo de teste FF3B")
        self.env["gz.clinica.contrato.cancelar.wizard"].with_user(self.recepcao).create(
            {"vinculo_id": vinculo.id, "motivo": "Mudou de cidade"}).action_confirmar()
        self.assertFalse(vinculo.ativo)
        self.assertEqual(vinculo.aceite_estado, "aceito", "o cancelamento não mexe no aceite")
        with self.assertRaisesRegex(UserError, "Contrato novo"):
            vinculo.with_user(self.recepcao).write({"ativo": True})
        self.assertFalse(vinculo.ativo)
        self.assertEqual(vinculo.aceite_estado, "aceito")

    def test_caminho_do_servidor_continua(self):
        vinculo = self._titular(aceito=True)
        # FF3c: a marca do servidor é a sentinela (`marca_do_servidor()`); `True` em `sudo` — o
        # botão que eleva levando o contexto do cliente — já não abre a trava.
        with self.assertRaisesRegex(UserError, MEIOS_PROPRIOS):
            vinculo.with_user(self.recepcao).sudo().with_context(gz_aceite_interno=True).write(
                {"aceite_evidencia": "Forjado num botão em sudo"})
        vinculo.with_user(self.recepcao).sudo().with_context(
            gz_aceite_interno=marca_do_servidor()).write({"aceite_evidencia": "Ajuste do sistema"})
        self.assertEqual(vinculo.aceite_evidencia, "Ajuste do sistema")
        # Em `sudo` SEM a marca, a trava continua (a marca é o que libera).
        with self.assertRaisesRegex(UserError, MEIOS_PROPRIOS):
            vinculo.sudo().write({"aceite_estado": "pendente"})

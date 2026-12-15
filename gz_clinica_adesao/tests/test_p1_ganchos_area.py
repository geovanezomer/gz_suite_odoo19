# -*- coding: utf-8 -*-
"""FP1 (P1 da Gestão de Contratos, 22/10/2026): os ganchos que o `gz_portal_recepcao` vai estender.

Cada gancho é um ponto de extensão pequeno no módulo original, com o PADRÃO igual ao comportamento
de hoje (as suítes de sempre continuam verdes); o módulo novo estende depois, por herança, sem
copiar regra de negócio (FR0 §7.1, guia §3.1).

* H1 — `_gz_pode_capturar`: o papel de quem captura no balcão. Estendido (aqui, simulado por
  `patch`), o usuário de portal da área grava a foto em `sudo` depois da porta dela; por RPC, o
  `check_access` continua recusando.
* H2 — `_gz_pedido_novo`: a decisão "cadastro novo ou inclusão" pelo CPF, no modelo (antes no
  controller `_identificar`); a página continua igual.
* H3 — `_gz_validar_titular(sem_email_motivo=)`: o "Não tem e-mail" com motivo (A8), só do servidor;
  e a idade do titular pela data da UNIDADE.
* H5 — `_gz_lembrete_previsto`: quando sai o próximo lembrete, sem gravar — a mesma conta do
  `_gz_lembrar`.
* H6 — `_gz_salvar_edicao(autor=)`: a correção feita NA RECEPÇÃO (nota com a autora, sem o aceite do
  associado, mensagem própria).
* H7 — os momentos `corrigido_recepcao` e `devolvido`, semeados nas unidades.

Todos falham na `n67` (o gancho não existe: AttributeError/TypeError/ValueError, ou o papel recusa).
Guardas: o padrão de cada gancho é o de hoje.
"""
import json
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tests.common import freeze_time

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase, marca_do_servidor
from .test_adesao import CPF_TITULAR, _Base
from .test_cadastro_titular import DADOS_TITULAR
from odoo.addons.gz_clinica.tests.fabrica import cpf as _cpf
from .test_fk3_captura_balcao import _CenarioCaptura, _b64, _jpeg
from .test_jornada import _Jornada, _pessoa
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO

FUSO = "America/Sao_Paulo"
NOITE_LOCAL = "2026-10-22 01:30:00"      # 22h30 de 21/10 em São Paulo


def _area_pode_capturar(registro):
    """O que o `gz_portal_recepcao` fará por herança: a recepcionista de portal da área (aqui, só
    para o teste, qualquer portal) também captura — a porta da área já conferiu unidade e papel."""
    return registro.env.user.has_groups("base.group_portal") or \
        registro.env.user.has_groups("gz_clinica.group_recepcao,gz_clinica.group_gestor,base.group_system")


# ── H1 ──────────────────────────────────────────────────────────────────────
@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fp1")
class TestP1H1Captura(GzClinicaTestCase, _CenarioCaptura):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar_captura()
        cls.portal_a = new_test_user(cls.env, login="fp1_portal_area_a", name="Paula Portal A",
                                     groups="base.group_portal", company_id=cls.emp_a.id,
                                     company_ids=[(6, 0, cls.emp_a.ids)])

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()
        self.dado = "data:image/jpeg;base64," + _b64(_jpeg())

    def _capturar(self, usuario, pedido, campo, dado):
        return pedido.with_user(usuario).with_context(
            allowed_company_ids=pedido.company_id.ids).gz_capturar_foto(campo=campo, dado=dado)

    def _pela_area(self, pedido):
        """Como a área chama, depois da porta: em `sudo`, com a unidade da sessão."""
        return pedido.with_user(self.portal_a).sudo().with_context(
            allowed_company_ids=self.emp_a.ids).gz_capturar_foto(campo="foto_conta", dado=self.dado)

    def test_h1_area_estende_o_papel_e_grava(self):
        pedido = self._cadastro()
        Adesao = type(self.env["gz.clinica.adesao"])
        with patch.object(Adesao, "_gz_pode_capturar", _area_pode_capturar, create=True):
            self.assertTrue(self._pela_area(pedido))
        self.assertTrue(self._fotos(pedido)["foto_conta"])
        [nota] = self._historico(pedido)
        self.assertIn("Paula Portal A", nota.body)
        self.assertEqual(nota.author_id, self.portal_a.partner_id)

    def test_h1_padrao_continua_a_equipe(self):
        """Guarda: sem a extensão, o portal (mesmo em `sudo`) e a secretária não capturam; a
        recepção da unidade, sim."""
        pedido = self._cadastro()
        with self.assertRaisesRegex(AccessError, "Só a recepção ou o gestor"):
            self._pela_area(pedido)
        with self.assertRaises(AccessError):
            self._capturar(self.sec_a, pedido, "foto_conta", self.dado)
        self.assertTrue(self._capturar(self.recep_a, pedido, "foto_conta", self.dado))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fp1")
class TestP1H1CapturaRpc(HttpCase, _CenarioCaptura):
    """Com a extensão ligada, o RPC do portal continua barrado pelo `check_access`."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar_captura()
        cls.portal_a = new_test_user(cls.env, login="fp1_portal_rpc_a", groups="base.group_portal",
                                     company_id=cls.emp_a.id, company_ids=[(6, 0, cls.emp_a.ids)])

    def test_h1_call_kw_do_portal_continua_recusado(self):
        pedido = self._cadastro()
        Adesao = type(self.env["gz.clinica.adesao"])
        self.env.flush_all()
        self.authenticate("fp1_portal_rpc_a", "fp1_portal_rpc_a")
        with patch.object(Adesao, "_gz_pode_capturar", _area_pode_capturar, create=True):
            resposta = self.opener.post(
                "%s/web/dataset/call_kw/gz.clinica.adesao/gz_capturar_foto" % self.base_url(),
                json={"id": 0, "jsonrpc": "2.0", "method": "call", "params": {
                    "model": "gz.clinica.adesao", "method": "gz_capturar_foto",
                    "args": [pedido.ids, "foto_conta", "data:image/jpeg;base64," + _b64(_jpeg())],
                    "kwargs": {}}})
        erro = resposta.json().get("error") or {}
        self.assertEqual((erro.get("data") or {}).get("name"), "odoo.exceptions.AccessError", erro)
        pedido.invalidate_recordset()
        self.assertFalse(pedido.sudo().foto_conta)


# ── H2, H3 ──────────────────────────────────────────────────────────────────
@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fp1")
class TestP1H2H3(TransactionCase, _Base):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.titular, self.vinculo = self._cenario(self.env)
        self.coop = self.vinculo.convenio_id
        self.unidade = self.coop.convenio_company_id
        self.unidade.partner_id.tz = FUSO
        self.Adesao = self.env["gz.clinica.adesao"].sudo()
        self.recep = new_test_user(self.env, login="fp1_recep_h2", name="Rita Recepção",
                                   groups="base.group_user,gz_clinica.group_recepcao",
                                   company_id=self.unidade.id,
                                   company_ids=[(6, 0, self.unidade.ids)])

    def _novo(self, cpf, **kw):
        return self.Adesao._gz_pedido_novo(cpf, self.coop, self.unidade, **kw)

    # H2
    def test_h2_titular_ativo_vira_inclusao(self):
        r = self._novo(CPF_TITULAR, valores={"ip": "10.0.0.1"})
        self.assertFalse(r["erro"])
        adesao = r["adesao"]
        self.assertEqual((adesao.tipo, adesao.titular_vinculo_id, adesao.titular_id),
                         ("inclusao", self.vinculo, self.titular))
        self.assertEqual((adesao.estado, adesao.company_id, adesao.ip),
                         ("identificando", self.unidade, "10.0.0.1"))
        self.assertTrue(r["encontrado"])
        self.assertEqual(r["final"], "7766")

    def test_h2_dependente_ativo_e_recusado(self):
        cpf = _cpf("812340011")
        self.env["gz.clinica.paciente.convenio"].sudo().with_context(
            gz_termos_desligados=marca_do_servidor())._gz_incluir_dependentes(
            self.vinculo, [{"nome": "Davi Souza Lima", "data_nascimento": "2015-01-01",
                            "sexo": "M", "cpf": cpf}], ativo=True)
        antes = self.Adesao.search_count([])
        r = self._novo(cpf)
        self.assertIn("DEPENDENTE de outro titular", r["erro"])
        self.assertFalse(r["adesao"])
        self.assertEqual(self.Adesao.search_count([]), antes, "nada nasce")

    def test_h2_paciente_sem_convenio_vira_cadastro_com_o_existente(self):
        paciente = self.env["res.partner"].create({
            "name": "Rosa Paciente Antiga", "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": _cpf("812340022"),
            "phone": "+55 48 99777-1122"})
        r = self._novo(paciente.vat)
        adesao = r["adesao"]
        self.assertEqual((adesao.tipo, adesao.cadastro_existente_id, adesao.titular_id),
                         ("cadastro", paciente, paciente))
        self.assertIn("Já é paciente da clínica", adesao.alertas)
        self.assertTrue(r["encontrado"])

    def test_h2_cpf_novo_e_a_recepcao_preenchendo(self):
        r = self._novo(_cpf("812340033"))
        self.assertEqual(r["adesao"].tipo, "cadastro")
        self.assertIn("cadastro digital", r["aviso"])
        # quem preenche o contrato pela pessoa: nasce "Preenchendo", com o celular dela e a nota
        r = self._novo(_cpf("812340044"), identificada=True, celular="(48) 99123-4567",
                       autor=self.recep)
        adesao = r["adesao"]
        self.assertEqual((adesao.estado, adesao.celular), ("identificada", "48991234567"))
        nota = adesao.message_ids.filtered(lambda m: "Contrato preenchido pela recepção por Rita "
                                                     "Recepção" in (m.body or ""))
        self.assertEqual(nota.author_id, self.recep.partner_id)
        r = self._novo(_cpf("812340055"), identificada=True, celular="(48) 3434-0000")
        self.assertIn("celular com WhatsApp", r["erro"])

    # H3
    def _cadastro(self):
        return self.Adesao.create({"cpf": "39053344705", "tipo": "cadastro", "estado": "identificada",
                                   "convenio_id": self.coop.id, "company_id": self.unidade.id,
                                   "celular": "48991234567"})

    def test_h3_sem_email_com_motivo_so_pelo_servidor(self):
        pedido = self._cadastro()
        dados = dict(DADOS_TITULAR, email="")
        with self.assertRaisesRegex(UserError, "Informe o seu e-mail"):
            pedido._gz_validar_titular(dados, documentos_depois=True)
        with self.assertRaisesRegex(UserError, "por que a pessoa não tem e-mail"):
            pedido._gz_validar_titular(dados, documentos_depois=True, sem_email_motivo="não")
        pedido.with_user(self.recep)._gz_salvar_titular(
            dados, documentos_depois=True, sem_email_motivo="Idosa, não usa e-mail")
        self.assertFalse(pedido.t_email)
        self.assertEqual(pedido.t_sem_email_motivo, "Idosa, não usa e-mail")
        self.assertIn("Sem e-mail: Idosa, não usa e-mail.", pedido.alertas)
        nota = pedido.message_ids.filtered(lambda m: "Sem e-mail" in (m.body or ""))
        self.assertEqual(nota.author_id, self.recep.partner_id)
        # o envio reconfere os dados salvos com o motivo salvo
        self.assertTrue(pedido._gz_conferir_titular_salvo())
        # o motivo é do servidor: a equipe não o grava pelo RPC (dispensaria o e-mail no envio)
        with self.assertRaises(AccessError):
            pedido.with_user(self.recep).write({"t_sem_email_motivo": "forjado"})
        self.assertNotIn("t_sem_email_motivo",
                         self.env["gz.clinica.adesao"].with_context(
                             default_t_sem_email_motivo="forjado").default_get(
                             ["t_sem_email_motivo"]))
        # e-mail informado depois: o motivo some
        pedido._gz_salvar_titular(DADOS_TITULAR, documentos_depois=True)
        self.assertFalse(pedido.t_sem_email_motivo)

    def test_h3_titular_maior_de_idade_pela_data_da_unidade(self):
        pedido = self._cadastro()
        with freeze_time(NOITE_LOCAL):
            with self.assertRaisesRegex(UserError, "maior de idade"):
                pedido.with_context(tz="UTC")._gz_validar_titular(
                    dict(DADOS_TITULAR, nascimento="2008-10-22"), documentos_depois=True)
            vals = pedido.with_context(tz="UTC")._gz_validar_titular(
                dict(DADOS_TITULAR, nascimento="2008-10-21"), documentos_depois=True)
            self.assertEqual(str(vals["t_nascimento"]), "2008-10-21")


# ── H5, H6, H7 ──────────────────────────────────────────────────────────────
@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fp1")
class TestP1H5H6H7(TransactionCase, _Jornada):

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self._preparar_jornada()
        self.unidade.write({"gz_adesao_lembrete_assinatura_horas": 24,
                            "gz_adesao_lembretes_assinatura_max": 2})
        self.recep = new_test_user(self.env, login="fp1_recep_h6", name="Rita Recepção",
                                   groups="base.group_user,gz_clinica.group_recepcao",
                                   company_id=self.unidade.id,
                                   company_ids=[(6, 0, self.unidade.ids)])

    # H5
    def test_h5_previsto_bate_com_o_registro(self):
        adesao = self._enviado()
        agora = fields.Datetime.now()
        quando, motivo = adesao._gz_lembrete_previsto("assinar_lembrete", agora)
        self.assertFalse(motivo)
        self.assertGreater(quando, agora + timedelta(hours=23))
        self.assertFalse(adesao._gz_lembrar("assinar_lembrete", quando - timedelta(minutes=1)))
        self.assertFalse(adesao.assinatura_lembretes, "o previsto não grava nada")
        self.assertTrue(adesao._gz_lembrar("assinar_lembrete", quando))
        self.assertEqual(adesao.assinatura_lembretes, 1)
        # o lembrete registrado conta como contato: o próximo previsto é dele em diante
        depois, motivo = adesao._gz_lembrete_previsto("assinar_lembrete", quando)
        self.assertFalse(motivo)
        self.assertGreaterEqual(depois, quando)

    def test_h5_motivos_sem_lembrete(self):
        adesao = self._enviado()
        agora = fields.Datetime.now()
        adesao.assinatura_lembretes = 2
        self.assertEqual(adesao._gz_lembrete_previsto("assinar_lembrete", agora), (False, "maximo"))
        adesao.assinatura_lembretes = 0
        mensagem = self.unidade._gz_adesao_mensagens_garantir().filtered(
            lambda m: m.momento == "assinar_lembrete")
        mensagem.ativo = False
        self.assertEqual(adesao._gz_lembrete_previsto("assinar_lembrete", agora),
                         (False, "desligado"))
        mensagem.ativo = True
        adesao.termo_alerta = "recusado"
        self.assertEqual(adesao._gz_lembrete_previsto("assinar_lembrete", agora),
                         (False, "sem_termo"))
        self.assertEqual(adesao._gz_lembrete_previsto("documentos_faltam", agora),
                         (False, "sem_documentos"))

    # H6
    def test_h6_correcao_na_recepcao(self):
        adesao = self._enviado(pessoas=[_pessoa("Ana Souza Lima")])
        aceite = fields.Datetime.now() - timedelta(days=1)
        adesao.aceite_em = aceite
        pagina = adesao.dependente_ids[:1]._gz_para_pagina()
        pagina.pop("foto", None)
        nova = _pessoa("Bia Souza Lima")
        resultado = adesao.with_user(self.recep).sudo()._gz_salvar_edicao(
            [pagina, nova], autor=self.recep)
        self.assertTrue(resultado["mudou"], resultado)
        adesao.invalidate_recordset()
        self.assertEqual(adesao.aceite_em, aceite, "o aceite do associado não é gravado")
        corpos = [m.body or "" for m in adesao.message_ids]
        self.assertFalse([c for c in corpos if "Alterado pelo associado" in c])
        [nota] = adesao.message_ids.filtered(
            lambda m: "Corrigido na recepção por Rita Recepção" in (m.body or ""))
        self.assertEqual(nota.author_id, self.recep.partner_id)
        self.assertIn("incluiu Bia Souza Lima", nota.body)
        envio = adesao.envio_ids.filtered(lambda e: e.momento == "corrigido_recepcao")
        self.assertEqual(len(envio), 1)
        self.assertIn("incluiu Bia Souza Lima", envio.contexto["campos"])
        self.assertFalse(adesao.envio_ids.filtered(
            lambda e: e.momento == "recebido" and "alt" in (e.chave or "")))

    def test_h6_padrao_continua_o_do_associado(self):
        """Guarda: sem `autor`, o aceite é exigido e a nota é a de sempre."""
        adesao = self._enviado(pessoas=[_pessoa("Ana Souza Lima")])
        pagina = adesao.dependente_ids[:1]._gz_para_pagina()
        pagina.pop("foto", None)
        with self.assertRaisesRegex(UserError, "aceitar os termos"):
            adesao._gz_salvar_edicao([pagina, _pessoa("Bia Souza Lima")])
        adesao._gz_salvar_edicao([pagina, _pessoa("Bia Souza Lima")], aceite=True)
        self.assertTrue(adesao.message_ids.filtered(
            lambda m: "Alterado pelo associado" in (m.body or "")))

    # H7
    def test_h7_momentos_novos_nas_cinco_unidades(self):
        unidades = self.unidade | self.env["res.company"].create(
            [{"name": "Unidade P1 %s" % n} for n in range(4)])
        self.env["res.company"]._gz_adesao_mensagens_semear()
        Mensagem = self.env["gz.clinica.adesao.mensagem"].sudo()
        Envio = self.env["gz.clinica.adesao.envio"].sudo()
        for unidade in unidades:
            with self.subTest(unidade=unidade.name):
                for momento in ("corrigido_recepcao", "devolvido"):
                    self.assertEqual(Mensagem.search_count([("company_id", "=", unidade.id),
                                                            ("momento", "=", momento)]), 1)
                pedido = self.env["gz.clinica.adesao"].sudo().create({
                    "titular_id": self.titular.id, "cpf": "52998224725", "tipo": "inclusao",
                    "estado": "aguardando_assinatura", "company_id": unidade.id,
                    "celular": "48999887766"})
                envio = Envio._gz_enfileirar(unidade, "corrigido_recepcao", "p1:%s" % unidade.id,
                                             adesao=pedido, contexto={"campos": "endereço e UC"})
                self.assertEqual(envio.estado, "pendente")
                envio = Envio._gz_enfileirar(unidade, "devolvido", "p1d:%s" % unidade.id,
                                             adesao=pedido, contexto={"motivo": "a UC está errada"})
                self.assertEqual(envio.estado, "pendente")

    def test_h7_textos_padrao(self):
        adesao = self._enviado()
        texto = adesao._gz_mensagem_texto("corrigido_recepcao", {"campos": "endereço e UC"})
        self.assertIn("corrigiu o seu pedido de inclusão", texto)
        self.assertIn("(endereço e UC)", texto)
        self.assertIn("Não pediu esta correção?", texto)
        self.assertIn("/adesao/r/", texto)
        texto = adesao._gz_mensagem_texto("devolvido", {"motivo": "a UC está errada."})
        self.assertIn("pediu uma correção: a UC está errada.", texto)
        self.assertIn("/adesao/r/", texto)
        # encerrado o pedido, as duas não valem mais
        adesao.estado = "cancelada"
        envio = self.env["gz.clinica.adesao.envio"].sudo()._gz_enfileirar(
            self.unidade, "devolvido", "p1:encerrado", adesao=adesao, contexto={"motivo": "x"})
        self.assertTrue(envio._gz_por_que_nao_vale())

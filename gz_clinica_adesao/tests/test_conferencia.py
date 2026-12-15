# -*- coding: utf-8 -*-
"""Secretária com usuário mínimo e as ações da equipe: aprovar, pedir documento, recusar, encerrar,
formulário, linha do dependente por empresa, menu e download do termo (decisao_admin §3: D1/A1,
N1, N2, R6, F2, A9, D1+). Dona: AD2G (onda a2).

Com DUAS unidades (A e B) e a secretária com a empresa A: o que se prova é que ela trabalha na fila
da unidade dela e não alcança a da outra — nem pela tela, nem por RPC, nem pelos assistentes. O
WhatsApp é SEMPRE simulado; a fila é rodada à mão (`_cron_envios`).

Decisão do dono A4 (onda c1, 17/10/2026): a secretária pode ter VÁRIAS unidades. A trava "uma
empresa só" (`test_usuario_da_conferencia_tem_uma_empresa`, AD2G, e
`test_uma_empresa_pelo_grupo_e_pela_empresa`, AC1 achado 4) saiu daqui; a coerência que a substitui
e a prova com três unidades estão em `test_c1_conferencia.py` (FC2).

Auditoria independente de 16/10/2026 (onda a4, AC1): `TestConferenciaAuditoria` e
`TestConferenciaRpc` — achado 2 (a secretária gravava qualquer campo do pedido pelo `write`
genérico), achado 4 ("uma empresa só" contornável pelo grupo ou pela empresa) e achado 13 (encerrar
sem conseguir cancelar o termo só ia para o log).
"""
import ast
import base64
import hashlib
import secrets
from datetime import timedelta
from unittest.mock import patch

from dateutil.relativedelta import relativedelta
from lxml import etree

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import Form, HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase, marca_do_servidor
from ..models.adesao import so_digitos
from .termo_assinado import simular_termo_assinado
from odoo.addons.gz_contratos_clinica.tests.adulto import NASCIMENTO_ADULTO

ENVIO = "odoo.addons.whatsapp_mkt.models.wl_provider.send_text_safe"
PNG = ("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJ"
       "RU5ErkJggg==")


def _cpf(base):
    """CPF válido (com os dígitos verificadores) a partir de 9 dígitos."""
    d = [int(c) for c in base]
    for tamanho in (9, 10):
        soma = sum(d[i] * (tamanho + 1 - i) for i in range(tamanho))
        d.append((soma * 10) % 11 % 10)
    s = "".join(str(n) for n in d)
    return "%s.%s.%s-%s" % (s[:3], s[3:6], s[6:9], s[9:])


class _Cenario:
    """Duas unidades, um convênio em cada, um titular em cada; a secretária e a recepção da A."""

    @classmethod
    def _montar(cls):
        env = cls.env
        hoje = fields.Date.context_today(env["res.partner"])
        cls.pdfs = {}
        cls.emp_a = env["res.company"].create({"name": "Unidade A (conferência)",
                                               "gz_adesao_whatsapp_recepcao": "(48) 3434-1111"})
        cls.emp_b = env["res.company"].create({"name": "Unidade B (conferência)",
                                               "gz_adesao_whatsapp_recepcao": "(48) 3434-2222"})
        (cls.emp_a | cls.emp_b).partner_id.write({"tz": "America/Sao_Paulo"})
        cls.sec_a = new_test_user(
            env, login="ad2g_secretaria_a", groups="gz_clinica_adesao.group_conferencia",
            company_id=cls.emp_a.id, company_ids=[(6, 0, cls.emp_a.ids)])
        cls.recep_a = new_test_user(
            env, login="ad2g_recepcao_a", groups="base.group_user,gz_clinica.group_recepcao",
            company_id=cls.emp_a.id, company_ids=[(6, 0, cls.emp_a.ids)])
        cls.coop_a, cls.titular_a, cls.vinc_a = cls._convenio(cls.emp_a, "A", "+55 48 99901-0001",
                                                              _cpf("712340001"), hoje)
        cls.coop_b, cls.titular_b, cls.vinc_b = cls._convenio(cls.emp_b, "B", "+55 48 99902-0002",
                                                              _cpf("712340002"), hoje)
        cls._seq = 0

    @classmethod
    def _convenio(cls, empresa, letra, fone, cpf, hoje):
        env = cls.env
        cidade = env["gz.clinica.cidade"].create({"name": "Cidade Conferência %s" % letra})
        coop = env["res.partner"].create({
            "name": "Cooperativa Conferência %s" % letra, "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0, "gz_adesao_ativo": True,
            "gz_adesao_cidade_id": cidade.id, "gz_adesao_nome": "Coop Conferência %s" % letra,
            "gz_adesao_slug": "coop-conferencia-%s" % letra.lower(),
            "convenio_company_id": empresa.id})
        env["gz.clinica.plano.comercial"].create({
            "name": "Plano Conferência %s" % letra, "convenio_id": coop.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12, "dependentes_max": 5,
            "trocas_max": 5, "trocas_periodo_meses": 12, "quarentena_reinclusao_dias": 0})
        titular = env["res.partner"].create({
            "name": "Marina Conferência %s Lima" % letra, "is_paciente": True,
            "data_nascimento": NASCIMENTO_ADULTO, "vat": cpf,
            "phone": fone})
        vinculo = env["gz.clinica.paciente.convenio"].create({
            "paciente_id": titular.id, "convenio_id": coop.id,
            "numero_identificacao": "UC-AD2G-%s" % letra,
            "data_adesao": hoje - relativedelta(months=3)})
        return coop, titular, vinculo

    @classmethod
    def _pessoas(cls, nomes):
        pessoas = []
        for nome in nomes:
            cls._seq += 1
            pessoas.append({
                "nome": nome, "data_nascimento": fields.Date.today() - relativedelta(years=8),
                "sexo": "F", "cpf": _cpf("7123499%02d" % cls._seq)})
        return pessoas

    @classmethod
    def _pedido(cls, titular, vinculo, empresa, nomes=(), termo="padrao", estado="pendente"):
        """O pedido como o envio deixa: os dependentes AGUARDANDO aprovação (inativos), pela
        primitiva da inclusão; o termo (quando há) já assinado — montado ANTES do pedido, para os
        ganchos da assinatura não mexerem nele. Correção 1 da obra 0512 (Q59): o pedido NA
        CONFERÊNCIA ("pendente") vem, por padrão, com o termo assinado (a aprovação o exige em todo
        canal); nos outros estados, sem termo; `termo=None` monta sem termo."""
        if termo == "padrao":
            termo = "assinado" if estado == "pendente" else None
        env = cls.env
        pessoas = cls._pessoas(nomes)
        Vinculo = env["gz.clinica.paciente.convenio"].sudo().with_context(gz_termos_desligados=marca_do_servidor())
        vinculos = Vinculo._gz_incluir_dependentes(vinculo, pessoas, origem="autoatendimento",
                                                   ativo=False) if pessoas else Vinculo.browse()
        contratos = env["gz.contrato"]
        if termo:
            contratos = cls._termo(vinculo, empresa, vinculos, estado=termo)
        agora = fields.Datetime.now()
        pedido = env["gz.clinica.adesao"].sudo().create({
            "titular_id": titular.id, "titular_vinculo_id": vinculo.id,
            "convenio_id": vinculo.convenio_id.id, "company_id": empresa.id,
            "cpf": so_digitos(titular.vat), "celular": so_digitos(titular.phone)[-11:],
            "estado": "identificada", "identificada_em": agora})
        env["gz.clinica.adesao.dependente"].sudo().create([{
            "adesao_id": pedido.id, "nome": p["nome"], "cpf": so_digitos(p["cpf"]),
            "data_nascimento": p["data_nascimento"], "sexo": "F", "parentesco": "filho",
            "situacao": "aguardando", "partner_id": v.paciente_id.id, "vinculo_id": v.id}
            for p, v in zip(pessoas, vinculos)])
        pedido.write({"vinculo_ids": [(6, 0, vinculos.ids)], "estado": estado,
                      "enviada_em": agora, "aceite_em": agora,
                      "contrato_id": contratos[:1].id or False,
                      "termo_ids": [(6, 0, contratos.ids)]})
        return pedido

    @classmethod
    def _termo(cls, vinculo, empresa, dependentes, estado="assinado"):
        """Termo de inclusão como o `gz_sign` deixa: pedido de assinatura com o PDF final."""
        env = cls.env(context=dict(cls.env.context, gz_termos_desligados=marca_do_servidor(),
                                   tracking_disable=True))
        contrato = env["gz.contrato"].create({
            "tipo_id": env.ref("gz_contratos_clinica.tipo_termo_inclusao").id,
            "company_id": empresa.id, "vinculo_id": vinculo.id,
            "dependente_vinculo_ids": [(6, 0, dependentes.ids)]})
        final = b"%PDF-1.4\n% termo assinado " + secrets.token_hex(16).encode() + b"\n%%EOF\n"
        original = b"%PDF-1.4\n% termo para assinar " + secrets.token_hex(8).encode() + b"\n%%EOF\n"
        assinado = estado == "assinado"
        pedido = env["gz.sign.request"].create({
            "documento": base64.b64encode(original), "documento_nome": "termo.pdf",
            "company_id": empresa.id, "res_model": "gz.contrato", "res_id": contrato.id,
            "state": "assinado" if assinado else "enviado",
            "documento_assinado": base64.b64encode(final) if assinado else False,
            "documento_assinado_nome": "assinado_%s.pdf" % contrato.id if assinado else False,
            "documento_assinado_hash": hashlib.sha256(final).hexdigest() if assinado else False,
            "codigo_verificacao": secrets.token_urlsafe(9)})
        contrato.with_context(gz_contrato_interno=True).write({
            "estado": estado, "request_id": pedido.id,
            "data_assinatura": fields.Datetime.now() if assinado else False})
        cls.pdfs[contrato.id] = final if assinado else original
        return contrato

    def _simular_whatsapp(self):
        self.enviados = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source=None, **kw:
                      self.enviados.append((fone, texto, kw)) or {"status": "sent"})
        trava.start()
        self.addCleanup(trava.stop)

    def _para(self, pedido):
        """Os textos que saíram para o celular deste pedido."""
        final = so_digitos(pedido.celular)[-8:]
        return [texto for fone, texto, _kw in self.enviados if so_digitos(fone).endswith(final)]


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ad2g")
class TestConferencia(GzClinicaTestCase, _Cenario):
    """Testes da tarefa AD2G."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar()

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()

    def _rodar_fila(self):
        self.env["gz.clinica.adesao"]._cron_envios()

    # ── D1/A1: ela aprova o da unidade dela, de ponta a ponta ─────────────
    def test_secretaria_aprova_pedido_da_unidade(self):
        # O mínimo: ela não escreve vínculo, linha nem contato; não lê termo, assinatura nem CRM.
        for modelo, operacao in (("gz.clinica.paciente.convenio", "write"),
                                 ("gz.clinica.adesao.dependente", "write"),
                                 ("res.partner", "write"), ("gz.contrato", "read"),
                                 ("gz.sign.request", "read"), ("crm.lead", "read")):
            with self.subTest(modelo=modelo):
                self.assertFalse(self.env[modelo].with_user(self.sec_a).has_access(operacao))
        self.assertFalse(self.sec_a.share, "usuário interno (o grupo implica só base.group_user)")

        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Conferência Lima"])
        vinculo = pedido.vinculo_ids
        self.assertFalse(vinculo.ativo)
        pedido.with_user(self.sec_a).action_aprovar()
        self.assertEqual(pedido.estado, "concluida")
        self.assertTrue(vinculo.ativo, "o dependente entra na família")
        self.assertFalse(vinculo.aguardando_aprovacao)
        self.assertEqual(pedido.dependente_ids.situacao, "incluido")
        nota = pedido.message_ids.filtered(lambda m: "aprovado por" in str(m.body or ""))
        self.assertEqual(nota.author_id, self.sec_a.partner_id, "o chatter registra quem aprovou")
        # O aviso vai pela fila: nada sai dentro da transação de quem aprovou.
        self.assertFalse(self._para(pedido))
        envio = pedido.envio_ids.filtered(lambda e: e.momento == "aprovado")
        self.assertEqual(envio.estado, "pendente")
        self._rodar_fila()
        self.assertEqual(envio.estado, "enviado")
        [texto] = self._para(pedido)
        self.assertIn("foi aprovado", texto)
        self.assertIn("Ana", texto)
        self.assertIn("Não responda", texto)
        self.assertIn("(48) 3434-1111", texto, "recepção da própria unidade")

        # Cadastro novo: o titular pendente vira paciente e o vínculo dele é ativado.
        cpf = _cpf("712345678")
        novo = self.env["res.partner"].with_context(
            gz_adesao_cadastro_pendente=marca_do_servidor()).create({
            "name": "Carlos Conferência Dias", "is_paciente": False, "gz_cadastro_pendente": True,
            "vat": cpf, "phone": "+55 48 99903-0003", "data_nascimento": NASCIMENTO_ADULTO})
        vinculo_novo = self.env["gz.clinica.paciente.convenio"].sudo().with_context(
            gz_transferencia=marca_do_servidor()).create({
                "paciente_id": novo.id, "convenio_id": self.coop_a.id,
                "tipo_titularidade": "titular", "numero_identificacao": "UC-AD2G-NOVO",
                "ativo": False, "aguardando_aprovacao": True})
        cadastro = self.env["gz.clinica.adesao"].sudo().create({
            "tipo": "cadastro", "titular_id": novo.id, "titular_vinculo_id": vinculo_novo.id,
            "titular_criado": True, "convenio_id": self.coop_a.id, "company_id": self.emp_a.id,
            "cpf": so_digitos(cpf), "celular": "48999030003", "t_nome": "Carlos Conferência Dias",
            "t_nascimento": NASCIMENTO_ADULTO,
            "foto_conta": PNG, "foto_documento": PNG, "foto_selfie": PNG, "estado": "pendente",
            "enviada_em": fields.Datetime.now()})
        simular_termo_assinado(cadastro)   # Q59: aprova com o termo assinado
        cadastro.with_user(self.sec_a).action_aprovar()
        self.assertEqual(cadastro.estado, "concluida")
        self.assertTrue(novo.is_paciente)
        self.assertFalse(novo.gz_cadastro_pendente)
        self.assertTrue(vinculo_novo.ativo)
        self.assertTrue(cadastro.envio_ids.filtered(lambda e: e.momento == "aprovado"))

    def test_secretaria_nao_aprova_pedido_de_outra_unidade(self):
        """Guarda: a regra por empresa barra o pedido da outra unidade antes de qualquer `sudo`."""
        pedido_b = self._pedido(self.titular_b, self.vinc_b, self.emp_b, ["Beto Conferência Lima"])
        como_ela = pedido_b.with_user(self.sec_a)
        for acao in (como_ela.action_aprovar, como_ela.action_cancelar,
                     lambda: como_ela.write({"estado": "concluida"})):
            with self.assertRaises(AccessError):
                acao()
        pedido_b.invalidate_recordset()
        self.assertEqual(pedido_b.estado, "pendente")
        self.assertTrue(pedido_b.vinculo_ids.aguardando_aprovacao)
        self.assertFalse(pedido_b.vinculo_ids.ativo)

    def test_secretaria_nao_ve_pedido_de_outra_unidade(self):
        """Guarda: a fila, o pedido e as mensagens da outra unidade não aparecem para ela."""
        pedido_a = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Conferência Lima"])
        pedido_b = self._pedido(self.titular_b, self.vinc_b, self.emp_b, ["Beto Conferência Lima"])
        Pedido = self.env["gz.clinica.adesao"].with_user(self.sec_a)
        self.assertEqual(Pedido.search([("id", "in", (pedido_a | pedido_b).ids)]), pedido_a)
        with self.assertRaises(AccessError):
            pedido_b.with_user(self.sec_a).read(["cpf"])
        envio_a = pedido_a._gz_avisar("em_aprovacao", chave="em_aprovacao:ad2g")
        envio_b = pedido_b._gz_avisar("em_aprovacao", chave="em_aprovacao:ad2g")
        Envio = self.env["gz.clinica.adesao.envio"].with_user(self.sec_a)
        self.assertEqual(Envio.search([("id", "in", (envio_a | envio_b).ids)]), envio_a)

    # ── N1: os assistentes conferem o acesso antes do `sudo` ──────────────
    def test_assistente_nao_atravessa_unidade(self):
        pedido_b = self._pedido(self.titular_b, self.vinc_b, self.emp_b, ["Beto Conferência Lima"])
        for usuario in (self.recep_a, self.sec_a):
            with self.subTest(usuario=usuario.login):
                with self.assertRaises(AccessError):
                    self.env["gz.clinica.adesao.pedir.documento"].with_user(usuario).create({
                        "adesao_id": pedido_b.id, "conta": True,
                        "observacao": "A foto está cortada."}).action_enviar()
                for acao in ("recusar", "cancelar"):
                    with self.assertRaises(AccessError):
                        self.env["gz.clinica.adesao.recusar"].with_user(usuario).create({
                            "adesao_id": pedido_b.id, "acao": acao,
                            "motivo": "O documento não confere com o CPF informado."
                        }).action_recusar()
        pedido_b.invalidate_recordset()
        self.assertEqual(pedido_b.estado, "pendente")
        self.assertFalse(pedido_b.documentos_pendentes)
        self.assertFalse(pedido_b.envio_ids)
        self.assertFalse(self._para(pedido_b), "nenhuma mensagem saiu pelo pedido da outra unidade")

    # ── N2: o formulário abre para quem não lê `gz.contrato` ──────────────
    def test_secretaria_abre_o_formulario(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Conferência Lima"],
                              termo="assinado")
        termo = pedido.contrato_id
        self.assertTrue(termo)
        ocultos = {self.sec_a: ("termo_ids", "contrato_id", "lead_id", "titular_vinculo_id", "ip"),
                   # recepção sem o grupo de Contratos: só o que lê gz.contrato some
                   self.recep_a: ("termo_ids", "contrato_id")}
        for usuario, campos in ocultos.items():
            with self.subTest(usuario=usuario.login):
                # Como numa requisição nova: nada do que a montagem leu fica no cache.
                self.env.invalidate_all()
                form = Form(pedido.with_user(usuario))
                self.assertEqual(form.name, pedido.name)
                arch = pedido.with_user(usuario).get_views([(False, "form")])["views"]["form"]["arch"]
                for campo in campos:
                    self.assertNotIn('name="%s"' % campo, arch, campo)
                html = str(pedido.with_user(usuario).termos_html or "")
                self.assertIn(termo.name, html)
                self.assertIn("/gz/adesao/%d/termo/%d" % (pedido.id, termo.id), html)
                self.assertIn("Assinado", html)

    # ── R6: a linha do dependente (CPF, nascimento, foto) segue a empresa do pedido ──
    def test_linha_de_dependente_por_empresa(self):
        pedido_a = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Conferência Lima"])
        pedido_b = self._pedido(self.titular_b, self.vinc_b, self.emp_b, ["Beto Conferência Lima"])
        for usuario in (self.recep_a, self.sec_a):
            with self.subTest(usuario=usuario.login):
                Linha = self.env["gz.clinica.adesao.dependente"].with_user(usuario)
                self.assertEqual(Linha.search([("adesao_id", "in", (pedido_a | pedido_b).ids)]),
                                 pedido_a.dependente_ids)
                with self.assertRaises(AccessError):
                    pedido_b.dependente_ids.with_user(usuario).read(["cpf", "data_nascimento"])

    # ── A5: as mensagens dos assistentes vão pela fila ────────────────────
    def test_recusa_vai_pela_fila(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Conferência Lima"])
        motivo = "O documento enviado não confere com o CPF informado."
        assistente = self.env["gz.clinica.adesao.recusar"].with_user(self.sec_a).with_context(
            active_id=pedido.id, default_acao="recusar").create({"motivo": motivo})
        assistente.action_recusar()
        self.assertEqual(pedido.estado, "cancelada")
        self.assertEqual(pedido.motivo_pendencia, motivo)
        self.assertFalse(self._para(pedido), "nada sai dentro da transação de quem recusou")
        envio = pedido.envio_ids.filtered(lambda e: e.momento == "recusado")
        self.assertEqual(envio.estado, "pendente")
        self.assertEqual(envio.contexto.get("motivo"), motivo)
        nota = pedido.message_ids.filtered(lambda m: "Recusado por" in str(m.body or ""))
        self.assertEqual(nota.author_id, self.sec_a.partner_id)
        self.assertIn("fila", str(nota.body))
        self._rodar_fila()
        self.assertEqual(envio.estado, "enviado")
        [texto] = self._para(pedido)
        self.assertIn("não conseguimos aprovar", texto)
        self.assertIn("Motivo: " + motivo, texto)
        self.assertIn("Não responda", texto)

    def test_pedir_documento_vai_pela_fila(self):
        pedido = self.env["gz.clinica.adesao"].sudo().create({
            "tipo": "cadastro", "titular_id": self.titular_a.id,
            "titular_vinculo_id": self.vinc_a.id, "convenio_id": self.coop_a.id,
            "company_id": self.emp_a.id, "cpf": so_digitos(self.titular_a.vat),
            "celular": "48999010001", "t_nome": "Marina Conferência A Lima",
            "foto_documento": PNG, "foto_selfie": PNG, "estado": "pendente",
            "enviada_em": fields.Datetime.now()})
        assistente = self.env["gz.clinica.adesao.pedir.documento"].with_user(self.sec_a) \
            .with_context(active_id=pedido.id).create({"observacao": "A conta veio cortada."})
        self.assertTrue(assistente.conta and not assistente.documento and not assistente.selfie,
                        "já vem marcado o que falta")
        assistente.action_enviar()
        self.assertFalse(self._para(pedido))
        self.assertTrue(pedido.documentos_pendentes)
        envio = pedido.envio_ids.filtered(lambda e: e.momento == "documento_pedido")
        self.assertEqual(envio.estado, "pendente")
        self.assertEqual(envio.contexto.get("pedidos"), ["foto_conta"])
        self.assertNotIn("/adesao/documentos/", str(envio.contexto), "o link nasce no envio")
        self._rodar_fila()
        [texto] = self._para(pedido)
        self.assertIn("a foto da conta de luz", texto)
        self.assertIn("A conta veio cortada.", texto)
        self.assertIn("/adesao/documentos/", texto)
        self.assertIn("Não responda", texto)

    # ── F2: encerrar pela equipe avisa com o motivo ──────────────────────
    def test_cancelar_pela_equipe_avisa_com_motivo(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Conferência Lima"])
        motivo = "A família desistiu do pedido por telefone."
        # O botão "Encerrar" do formulário abre o assistente já como "Encerrar".
        arch = etree.fromstring(pedido.get_view(view_type="form")["arch"])
        self.assertFalse(arch.xpath("//header/button[@name='action_cancelar']"),
                         "o Cancelar sem aviso saiu do formulário")
        encerrar = [b for b in arch.xpath("//header/button")
                    if "'default_acao': 'cancelar'" in (b.get("context") or "")]
        self.assertEqual([b.get("string") for b in encerrar], ["Encerrar"])
        assistente = self.env["gz.clinica.adesao.recusar"].with_user(self.sec_a).with_context(
            active_id=pedido.id, default_acao="cancelar").create({"motivo": motivo})
        self.assertEqual(assistente.acao, "cancelar")
        assistente.action_recusar()
        self.assertEqual(pedido.estado, "cancelada")
        self.assertFalse(self._para(pedido))
        envio = pedido.envio_ids.filtered(lambda e: e.momento == "cancelado")
        self.assertEqual(envio.contexto.get("motivo"), motivo)
        self.assertFalse(pedido.envio_ids.filtered(lambda e: e.momento == "recusado"))
        self._rodar_fila()
        [texto] = self._para(pedido)
        self.assertIn("nº *%s* foi encerrado.\n" % pedido.name, texto)   # INTC1 (M1): neutro
        self.assertIn("Motivo: " + motivo, texto)
        self.assertIn("Não responda", texto)
        # Sem motivo não se encerra com aviso: é o que o associado vai ler.
        outro = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Bia Conferência Lima"])
        with self.assertRaisesRegex(UserError, "motivo"):
            outro.with_user(self.sec_a).with_context(gz_avisar=True).action_cancelar()

    # ── A9: o pedido encerrado arquiva quem ele criou e mais nada ─────────
    def test_cancelar_arquiva_dependentes_sem_outro_vinculo(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a,
                              ["Ana Conferência Lima", "Bia Conferência Lima", "Caio Conferência Lima"])
        ana, bia, caio = (linha.partner_id for linha in pedido.dependente_ids.sorted("id"))
        cpf_ana = ana.vat
        self.assertTrue(cpf_ana)
        # Bia já tem convênio próprio; Caio já foi atendido: os dois ficam.
        # (obra 0512, Q47: a Bia tem 8 anos — o convênio próprio dela é legado, gravado pela
        # válvula de sistema; hoje um menor não vira titular)
        self.env["gz.clinica.paciente.convenio"].sudo().with_context(
            gz_transferencia=marca_do_servidor()).create({
            "paciente_id": bia.id, "convenio_id": self.coop_b.id,
            "numero_identificacao": "UC-AD2G-BIA"})
        self.env["gz.clinica.consulta"].create({
            "paciente_id": caio.id, "profissional_id": self._gz_profissional().id,
            "data_hora": fields.Datetime.now() - timedelta(days=2), "estado": "finalizada"})
        Indicacao = self.env["gz.clinica.indicacao"].sudo()
        self.assertEqual(Indicacao.search([("indicado_id", "=", ana.id)]).estado, "registrada")
        pedido.with_user(self.sec_a).with_context(
            gz_motivo="Pedido duplicado: a família seguiu pelo outro.", gz_avisar=True
        ).action_cancelar()
        self.assertEqual(pedido.estado, "cancelada")
        self.assertFalse(ana.active, "criada pelo pedido, sem outro vínculo nem consulta: arquivada")
        self.assertEqual(ana.vat, cpf_ana, "arquivar mantém o CPF (reversível)")
        self.assertEqual(Indicacao.with_context(active_test=False).search(
            [("indicado_id", "=", ana.id)]).estado, "cancelada")
        self.assertTrue(bia.active, "tem outro vínculo")
        self.assertTrue(caio.active, "tem consulta")
        self.assertFalse(any(pedido.vinculo_ids.mapped("aguardando_aprovacao")))
        self.assertFalse(any(pedido.vinculo_ids.mapped("ativo")))
        self.assertTrue(pedido.message_ids.filtered(
            lambda m: "arquivad" in str(m.body or "") and "Ana" in str(m.body or "")))
        self.assertTrue(pedido.envio_ids.filtered(lambda e: e.momento == "cancelado"))
        ana.active = True
        self.assertEqual(ana.vat, cpf_ana, "desarquivar devolve o cadastro inteiro")

    def test_nao_aprova_com_termo_recusado(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Conferência Lima"])
        pedido.sudo().termo_alerta = "recusado"
        with self.assertRaisesRegex(UserError, "termo novo"):
            pedido.action_aprovar()
        self.assertEqual(pedido.estado, "pendente")
        self.assertTrue(pedido.vinculo_ids.aguardando_aprovacao)

    # ── D1+: menu próprio, telas ("uma empresa só" saiu na c1 — A4: test_c1_conferencia) ──
    def test_secretaria_ve_so_o_menu_do_autoatendimento(self):
        raiz = self.env.ref("gz_clinica_adesao.menu_conferencia_root")
        pedidos = self.env.ref("gz_clinica_adesao.menu_conferencia_pedidos")
        visiveis = set(self.env["ir.ui.menu"].with_user(self.sec_a)._visible_menu_ids())
        Menu = self.env["ir.ui.menu"].sudo()
        raizes = Menu.search([("parent_id", "=", False)])
        nossas = {mid for mid, xmlid in raizes.get_external_id().items()
                  if xmlid and xmlid.split(".")[0].startswith(("gz_", "whatsapp_mkt"))}
        self.assertEqual(nossas & visiveis, {raiz.id},
                         "das raízes gz_*/whatsapp_mkt, só o Autoatendimento")
        self.assertIn(pedidos.id, visiveis)
        acao = pedidos.action
        self.assertEqual(acao, self.env.ref("gz_clinica_adesao.action_conferencia"))
        self.assertEqual(acao.res_model, "gz.clinica.adesao")
        self.assertIn("search_default_f_pendente", acao.context)
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Conferência Lima"])
        aberto = self._pedido(self.titular_a, self.vinc_a, self.emp_a, estado="identificada")
        fila = self.env["gz.clinica.adesao"].with_user(self.sec_a).search(
            ast.literal_eval(acao.domain))
        self.assertIn(pedido, fila)
        self.assertNotIn(aberto, fila, "quem ainda preenche não entra na fila da conferência")
        # Clínica (agenda, pacientes), Contratos, Assinaturas, Configurações: fora.
        for xmlid in ("gz_clinica.menu_clinica_root", "gz_contratos.menu_gz_contratos_root",
                      "gz_sign.menu_gz_sign_root", "base.menu_administration"):
            menu = self.env.ref(xmlid, raise_if_not_found=False)
            if menu:
                self.assertNotIn(menu.id, visiveis, xmlid)

    def test_formulario_da_conferencia(self):
        """A14 nas telas: "Aprovar" vale para cadastro e inclusão; a barra mostra "Pendente de
        conferência"; termo recusado/vencido tem faixa e botão; a lista tem os selos e o filtro."""
        Pedido = self.env["gz.clinica.adesao"]
        form = etree.fromstring(Pedido.get_view(view_type="form")["arch"])
        [aprovar] = form.xpath("//header/button[@name='action_aprovar']")
        self.assertEqual(aprovar.get("string"), "Aprovar")
        self.assertIn("termo_alerta", aprovar.get("invisible"))
        [barra] = form.xpath("//header/field[@name='estado']")
        self.assertIn("pendente", barra.get("statusbar_visible").split(","))
        self.assertTrue(form.xpath("//header/button[@name='action_novo_termo']"))
        self.assertTrue(form.xpath("//sheet//div[@invisible='not termo_alerta']"))
        self.assertTrue(form.xpath("//field[@name='termos_html']"))
        self.assertTrue(form.xpath("//sheet") and form.xpath("//notebook"),
                        "âncoras das heranças (faixa e aba Mensagens)")
        lista = etree.fromstring(Pedido.get_view(view_type="list")["arch"])
        for campo in ("termo_alerta", "aviso_falhou"):
            self.assertTrue(lista.xpath("//field[@name='%s']" % campo), campo)
        busca = etree.fromstring(Pedido.get_view(view_type="search")["arch"])
        [filtro] = busca.xpath("//filter[@name='f_termo_alerta']")
        self.assertIn("termo_alerta", filtro.get("domain"))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ad2g")
class TestConferenciaDownload(HttpCase, _Cenario):
    """D1+: a secretária baixa o termo do pedido da unidade dela pela rota própria."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar()

    def test_secretaria_baixa_termo_do_pedido(self):
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Conferência Lima"],
                              termo="assinado")
        termo = pedido.contrato_id
        complemento = self._termo(self.vinc_a, self.emp_a, pedido.vinculo_ids,
                                  estado="em_assinatura")
        pedido.sudo().termo_ids = [(4, complemento.id)]
        pedido_b = self._pedido(self.titular_b, self.vinc_b, self.emp_b, ["Beto Conferência Lima"],
                                termo="assinado")
        termo_b = pedido_b.contrato_id
        self.authenticate(self.sec_a.login, self.sec_a.login)

        resposta = self.url_open("/gz/adesao/%d/termo/%d" % (pedido.id, termo.id))
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.content, self.pdfs[termo.id], "os bytes do PDF assinado")
        self.assertIn("attachment", resposta.headers.get("Content-Disposition", ""))
        self.assertIn("no-store", resposta.headers.get("Cache-Control", ""))
        self.assertTrue(termo.request_id.log_ids.filtered(lambda l: l.acao == "baixado"),
                        "o download entra na trilha do documento")

        # Termo ainda sem assinatura: o original, para ver na tela.
        resposta = self.url_open("/gz/adesao/%d/termo/%d" % (pedido.id, complemento.id))
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.content, self.pdfs[complemento.id])
        self.assertIn("inline", resposta.headers.get("Content-Disposition", ""))

        # Termo de outro pedido pelo pedido dela, ou o pedido da outra unidade: 404 igual.
        for url in ("/gz/adesao/%d/termo/%d" % (pedido.id, termo_b.id),
                    "/gz/adesao/%d/termo/%d" % (pedido_b.id, termo_b.id),
                    "/gz/adesao/%d/termo/%d" % (pedido_b.id + 100000, termo_b.id)):
            with self.subTest(url=url):
                self.assertEqual(self.url_open(url).status_code, 404)
        self.assertFalse(termo_b.request_id.log_ids.filtered(lambda l: l.acao == "baixado"))


# ── Auditoria independente 16/10/2026 (onda a4, AC1) ─────────────────────────────────────────
@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac1")
class TestConferenciaAuditoria(GzClinicaTestCase, _Cenario):
    """Achados 2, 4 e 13 da auditoria de 16/10/2026.

    * 2: o ACL de escrita da secretária existe para o `check_access("write")` dos botões e para o
      chatter; o `write` genérico ficava aberto — `estado` concluía sem aprovar, `company_id` jogava o
      pedido na fila de outra unidade, `celular` desviava os links do processo. Agora quem só tem a
      conferência não grava campo nenhum fora do `sudo` do fluxo, e o formulário dela é só leitura.
    * 4: a restrição "uma empresa só" era `@api.constrains` em `res.users` e não disparava quando a
      relação era gravada pelo grupo (`res.groups.user_ids`, inclusive um grupo que passa a implicar
      a conferência) ou pela empresa (`res.company.user_ids`). Na c1 (A4) a trava virou coerência
      do responsável, conferida pelos mesmos lados (`test_c1_conferencia.py`).
    * 13: encerrar sem conseguir cancelar o termo deixava o termo vivo e ninguém sabia.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._montar()

    def setUp(self):
        super().setUp()
        self._simular_whatsapp()

    # ── Achado 2: nada de `write` direto ─────────────────────────────────
    def test_secretaria_nao_grava_campo_do_pedido(self):
        """Cada campo num pedido próprio (um `company_id` gravado tiraria o pedido do alcance
        dela e esconderia a falha dos outros)."""
        for vals in ({"estado": "concluida"}, {"company_id": self.emp_b.id},
                     {"celular": "48911112222"}, {"motivo_pendencia": "Conferido."}):
            with self.subTest(vals=vals):
                pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a,
                                      ["Ana Conferência Lima"])
                antes = (pedido.estado, pedido.company_id, pedido.celular,
                         pedido.motivo_pendencia)
                como_ela = pedido.with_user(self.sec_a)
                como_ela.check_access("write")       # o que os botões conferem continua passando
                # A trava do `write` (o pedido é da unidade dela: a regra por empresa deixaria).
                with self.assertRaisesRegex(AccessError, "não altera o pedido direto"):
                    como_ela.write(vals)
                pedido.invalidate_recordset()
                self.assertEqual((pedido.estado, pedido.company_id, pedido.celular,
                                  pedido.motivo_pendencia), antes)
                self.assertTrue(pedido.vinculo_ids.aguardando_aprovacao,
                                "ninguém concluiu sem aprovar")
        # A equipe (recepção) continua gravando como antes.
        pedido.with_user(self.recep_a).write({"celular": "48911112222"})
        self.assertEqual(pedido.celular, "48911112222")

    def test_formulario_da_secretaria_e_so_leitura(self):
        """Na tela ela não encontra campo editável (nada de AccessError no uso normal); os botões e
        o chatter continuam. A recepção segue com o formulário editável."""
        for usuario, editavel in ((self.sec_a, False), (self.recep_a, True)):
            with self.subTest(usuario=usuario.login):
                visoes = self.env["gz.clinica.adesao"].with_user(usuario).get_views(
                    [(False, "form")])
                form = etree.fromstring(visoes["views"]["form"]["arch"])
                self.assertEqual(form.get("edit") not in ("0", "false", "False"), editavel)
                self.assertTrue(form.xpath("//header/button[@name='action_aprovar']"))
                self.assertTrue(form.xpath("//chatter"))

    def test_secretaria_segue_com_as_acoes(self):
        """Guarda do achado 2: aprovar, pedir documento, recusar, encerrar, gerar novo termo, "Já
        falei com a família" e nota no chatter continuam funcionando para ela (o fluxo grava em
        `sudo`, depois do `check_access`)."""
        Recusar = self.env["gz.clinica.adesao.recusar"].with_user(self.sec_a)
        aprovar = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Conferência Lima"])
        aprovar.with_user(self.sec_a).action_aprovar()
        self.assertEqual(aprovar.estado, "concluida")
        self.assertTrue(aprovar.vinculo_ids.ativo)

        nota = aprovar.with_user(self.sec_a).message_post(
            body="Conferi com a família por telefone.", message_type="comment",
            subtype_xmlid="mail.mt_note")
        self.assertEqual(nota.author_id, self.sec_a.partner_id)

        recusar = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Bia Conferência Lima"])
        Recusar.create({"adesao_id": recusar.id, "acao": "recusar",
                        "motivo": "O documento não confere com o CPF informado."}).action_recusar()
        self.assertEqual(recusar.estado, "cancelada")

        encerrar = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Caio Conferência Lima"])
        Recusar.create({"adesao_id": encerrar.id, "acao": "cancelar",
                        "motivo": "A família desistiu do pedido por telefone."}).action_recusar()
        self.assertEqual(encerrar.estado, "cancelada")

        cadastro = self.env["gz.clinica.adesao"].sudo().create({
            "tipo": "cadastro", "titular_id": self.titular_a.id,
            "titular_vinculo_id": self.vinc_a.id, "convenio_id": self.coop_a.id,
            "company_id": self.emp_a.id, "cpf": so_digitos(self.titular_a.vat),
            "celular": "48999010001", "t_nome": "Marina Conferência A Lima",
            "foto_documento": PNG, "foto_selfie": PNG, "estado": "pendente",
            "enviada_em": fields.Datetime.now()})
        self.env["gz.clinica.adesao.pedir.documento"].with_user(self.sec_a).with_context(
            active_id=cadastro.id).create({"observacao": "A conta veio cortada."}).action_enviar()
        self.assertTrue(cadastro.documentos_pendentes)

        aviso = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Duda Conferência Lima"])
        aviso.sudo().aviso_falhou = True
        aviso.with_user(self.sec_a).action_gz_aviso_resolvido()
        self.assertFalse(aviso.aviso_falhou)

        recusado = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Eva Conferência Lima"],
                                termo="recusado")
        recusado.sudo().termo_alerta = "recusado"
        cenario = self

        def refazer(registro, forcar=False):
            """O termo novo, sem o modelo nem o envio do gz_contratos."""
            novo = cenario._termo(cenario.vinc_a, cenario.emp_a, registro.vinculo_ids,
                                  estado="em_assinatura")
            registro.write({"contrato_id": novo.id, "termo_ids": [(4, novo.id)]})
            return False

        with patch.object(type(self.env["gz.clinica.adesao"]), "_gz_refazer_termos", refazer):
            recusado.with_user(self.sec_a).action_novo_termo()
        self.assertEqual((recusado.estado, recusado.termo_alerta), ("aguardando_assinatura", False))
        self.assertTrue(recusado.message_ids.filtered(
            lambda m: "Termo novo gerado" in str(m.body or "") and self.sec_a.name in str(m.body)))

    # ── Achado 4: a trava "uma empresa só" virou coerência na c1 (A4); a prova por todos os
    # lados da relação está em test_c1_conferencia.py::test_coerencia_do_responsavel_por_todos_os_lados.

    # ── Achado 13: o termo que o sistema não cancelou vira tarefa ───────
    def test_encerrar_sem_cancelar_o_termo_cria_tarefa(self):
        self.emp_a.gz_adesao_responsavel_ids = [(6, 0, self.recep_a.ids)]
        pedido = self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Conferência Lima"],
                              termo="em_assinatura")
        termo = pedido.contrato_id
        self.assertEqual(termo.estado, "em_assinatura")
        falha = UserError("O provedor de assinatura não respondeu.")
        with patch.object(type(self.env["gz.contrato"]), "action_cancelar", autospec=True,
                          side_effect=falha), \
                self.assertLogs("odoo.addons.gz_clinica_adesao.models.conferencia", "ERROR"):
            self.env["gz.clinica.adesao.recusar"].with_user(self.sec_a).create({
                "adesao_id": pedido.id, "acao": "cancelar",
                "motivo": "A família desistiu do pedido por telefone."}).action_recusar()
        self.assertEqual(pedido.estado, "cancelada", "o pedido encerra assim mesmo")
        self.assertEqual(termo.estado, "em_assinatura", "o cancelamento do termo falhou")
        tarefa = pedido.activity_ids.filtered(lambda a: termo.name in (a.summary or ""))
        self.assertEqual(len(tarefa), 1, "a tarefa de cancelar o termo à mão nasce no pedido")
        self.assertEqual(tarefa.user_id, self.recep_a, "o responsável da unidade do pedido")
        self.assertIn("provedor de assinatura", str(tarefa.note))
        nota = pedido.message_ids.filtered(lambda m: "Encerrado por" in str(m.body or ""))
        self.assertIn(termo.name, str(nota.body))
        self.assertIn("à mão", str(nota.body))
        self.assertIn(self.recep_a.name, str(nota.body))
        self.assertTrue(pedido.envio_ids.filtered(lambda e: e.momento == "cancelado"),
                        "o associado é avisado como sempre")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac1")
class TestConferenciaRpc(HttpCase, _Cenario):
    """Achado 2 pelo caminho do auditor: `write` e `web_save` por `/web/dataset/call_kw`."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls._montar()

    def test_secretaria_nao_grava_o_pedido_por_rpc(self):
        chamadas = [("write", vals, {}) for vals in (
            {"estado": "concluida"}, {"company_id": self.emp_b.id}, {"celular": "48911112222"})]
        chamadas.append(("web_save", {"celular": "48911112222"},
                         {"specification": {"celular": {}}}))
        pedidos = [self._pedido(self.titular_a, self.vinc_a, self.emp_a, ["Ana Conferência Lima"])
                   for _chamada in chamadas]
        antes = [(p.estado, p.company_id, p.celular) for p in pedidos]
        self.env.flush_all()
        self.authenticate(self.sec_a.login, self.sec_a.login)
        for pedido, (metodo, vals, kwargs) in zip(pedidos, chamadas):
            with self.subTest(metodo=metodo, vals=vals):
                with self.assertRaises(JsonRpcException) as erro:
                    self.make_jsonrpc_request(
                        "/web/dataset/call_kw/gz.clinica.adesao/%s" % metodo,
                        {"model": "gz.clinica.adesao", "method": metodo,
                         "args": [[pedido.id], vals], "kwargs": kwargs})
                # O pedido é da unidade dela: quem barra é a trava do `write`, não a regra.
                self.assertEqual(str(erro.exception), "odoo.exceptions.AccessError")
        self.env.invalidate_all()
        self.assertEqual([(p.estado, p.company_id, p.celular) for p in pedidos], antes)

# -*- coding: utf-8 -*-
"""FE2 (19/10/2026, entrega 1910a): as correções das auditorias da tag `e1` no `gz_sign`.

Os casos do auditor de segurança (`auditoria_1610a_evidencias/e1/reproduzir/aud_e1x`) copiados —
sem depender do módulo dele — e afirmando o comportamento SEGURO:

* E1-1 (ALTO): a empresa do pedido não muda depois do rascunho (nem em `sudo`); em rascunho, só
  para uma empresa de quem grava; e o selo confere que a empresa do pedido é a do documento.
* E1-4: a situação do certificado só muda pela validação; arquivo trocado zera a situação; o selo
  confere a validade no PRÓPRIO certificado.
* E1-5: regra fechada — e-CNPJ do CNPJ de 14 dígitos do cadastro; e-CPF, certificado sem CNPJ,
  CNPJ formatado ou sem ":" no nome comum, cadastro sem CNPJ: não validam e não selam.
* E1-6: o aviso de vencimento não se perde por resumo repetido (um ano depois, mesmo dd/mm).
* Decisão 5: a migração revalida os certificados já carregados e registra o CNPJ lido — formato
  ICP-Brasil (otherName) e formato "só nome comum".
* Decisão 8: sem pyHanko, além da nota, UMA atividade por dia ao administrador.
* Varredura de contextos: `gz_sign_juntando` vindo do RPC não vale.

Rodar: --test-tags gz_up_fe1
"""
import base64
import datetime
import importlib.util
import os
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import HttpCase, new_test_user, tagged
from odoo.tests.common import JsonRpcException

from .test_e1_selo_por_empresa import (
    CasoCincoEmpresas, gz_cnpj_teste, gz_pdf_teste, gz_pyhanko_no_servidor)

OID_CNPJ = "2.16.76.1.3.3"
OID_CPF = "2.16.76.1.3.1"
SEGURANCA = "odoo.addons.gz_sign.models.gz_sign_seguranca"


def _octeto(valor):
    return b"\x04" + bytes([len(valor)]) + valor


def pfx_livre(nome_comum, senha, antes_dias=1, depois_dias=365, outro=None):
    """PKCS#12 de teste com nome comum livre e, opcionalmente, um otherName `(oid, bytes)`."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import NameOID, ObjectIdentifier
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, nome_comum)])
    agora = datetime.datetime.now(datetime.timezone.utc)
    construtor = (x509.CertificateBuilder().subject_name(nome).issuer_name(nome)
                  .public_key(chave.public_key()).serial_number(x509.random_serial_number())
                  .not_valid_before(agora - timedelta(days=antes_dias))
                  .not_valid_after(agora + timedelta(days=depois_dias)))
    if outro:
        construtor = construtor.add_extension(x509.SubjectAlternativeName([x509.OtherName(
            ObjectIdentifier(outro[0]), _octeto(outro[1]))]), critical=False)
    cert = construtor.sign(chave, hashes.SHA256())
    return pkcs12.serialize_key_and_certificates(
        b"e2", chave, cert, None, serialization.BestAvailableEncryption(senha.encode()))


def _migracao_gz_sign():
    caminho = os.path.join(os.path.dirname(os.path.dirname(__file__)), "migrations",
                           "19.0.6.14.0", "post-migrate.py")
    spec = importlib.util.spec_from_file_location("gz_sign_mig_19_0_6_14_0", caminho)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@tagged("post_install", "-at_install", "gz_sign", "gz_up_fe1")
class TestE2AuditoriasSign(HttpCase, CasoCincoEmpresas):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        E = cls.empresas

        def usuario(login, grupos, empresas):
            return new_test_user(cls.env, login=login, groups=grupos, company_id=empresas[0].id,
                                 company_ids=[(6, 0, [e.id for e in empresas])])
        sign = "base.group_user,gz_sign.group_gz_sign_user"
        cls.sign_for = usuario("e2_sign_for", sign, [E["FOR"]])
        cls.sign_forica = usuario("e2_sign_forica", sign, [E["FOR"], E["ICA"]])
        cls.gestor = usuario("e2_gestor", "base.group_user,base.group_erp_manager",
                             list(E.values()))

    # ── auxiliares ──────────────────────────────────────────────────────
    def _rpc(self, model, method, args, kwargs=None):
        self.env.flush_all()
        try:
            return "ok", self.make_jsonrpc_request(
                "/web/dataset/call_kw/%s/%s" % (model, method),
                {"model": model, "method": method, "args": args, "kwargs": kwargs or {}})
        except JsonRpcException as erro:
            return "erro", str(erro)[:200]

    def _entrar(self, usuario):
        self.env.flush_all()
        self.authenticate(usuario.login, usuario.login)

    def _titulares(self, pedido):
        if not gz_pyhanko_no_servidor():
            return []
        self.env.invalidate_all()
        return [t for _c, t, _ok in self._assinaturas_no_pdf(pedido.sudo())]

    def _validar(self, empresa, pfx, senha):
        empresa.sudo().write({"gz_cert_arquivo": base64.b64encode(pfx), "gz_cert_senha": senha})
        empresa.action_gz_validar_certificado()
        return empresa.gz_cert_estado, empresa.gz_cert_mensagem or ""

    # ── E1-1 ────────────────────────────────────────────────────────────
    def test_e1_1_empresa_do_pedido_nao_muda_depois_do_envio(self):
        E = self.empresas
        pdf = base64.b64encode(gz_pdf_teste("DOCUMENTO ARBITRARIO DO USUARIO DA FOR")).decode()
        valores = {"documento": pdf, "documento_nome": "x.pdf", "assunto": "Forjado",
                   "signatario_ids": [[0, 0, {"nome": "Eu Mesmo", "email": "eu@example.com"}]]}
        self._entrar(self.sign_for)
        res = {"criar_em_ICA": self._rpc("gz.sign.request", "create",
                                         [dict(valores, company_id=E["ICA"].id)])[0]}
        estado, pid = self._rpc("gz.sign.request", "create", [dict(valores, company_id=E["FOR"].id)])
        self.assertEqual(estado, "ok", pid)
        pid = pid if isinstance(pid, int) else pid[0]
        res["rascunho_para_ICA"] = self._rpc("gz.sign.request", "write",
                                             [[pid], {"company_id": E["ICA"].id}])[0]
        res["enviar"] = self._rpc("gz.sign.request", "action_enviar", [[pid]])[0]
        res["enviado_para_ICA"] = self._rpc("gz.sign.request", "write",
                                            [[pid], {"company_id": E["ICA"].id}])[0]
        pedido = self.env["gz.sign.request"].sudo().browse(pid)
        self.env.invalidate_all()
        self.assertEqual(res, {"criar_em_ICA": "erro", "rascunho_para_ICA": "erro",
                               "enviar": "ok", "enviado_para_ICA": "erro"})
        self.assertEqual(pedido.company_id, E["FOR"])
        with self.assertRaisesRegex(Exception, "não muda depois do envio"):
            pedido.sudo().write({"company_id": E["ICA"].id})    # nem em sudo, fora do fluxo
        # assinado pelo link: o selo é o da FOR, nunca o da ICA
        token = pedido.signatario_ids._gz_gerar_token()
        self.logout()
        self.url_open("/gz/sign/%s/assinar" % token, data={
            "aceite": "Eu Mesmo", "assinatura": "", "conferido": "1", "percorrido": "1"})
        self.env.invalidate_all()
        if pedido.state != "assinado":
            pedido.signatario_ids._gz_registrar_assinatura(aceite="Eu Mesmo")
        self.assertNotIn(self.titulares["ICA"], self._titulares(pedido))
        # guarda: quem é da FOR e da ICA muda a empresa de um RASCUNHO para a ICA
        self._entrar(self.sign_forica)
        estado, pid2 = self._rpc("gz.sign.request", "create",
                                 [dict(valores, company_id=E["FOR"].id)],
                                 {"context": {"allowed_company_ids": [E["FOR"].id, E["ICA"].id]}})
        pid2 = pid2 if isinstance(pid2, int) else pid2[0]
        self.assertEqual(self._rpc("gz.sign.request", "write", [[pid2], {"company_id": E["ICA"].id}],
                                   {"context": {"allowed_company_ids": [E["FOR"].id, E["ICA"].id]}}
                                   )[0], "ok")

    def test_e1_1_selo_confere_a_empresa_do_documento(self):
        """Origem com empresa (aqui, o funcionário) diferente da do pedido: sem selo + nota."""
        E = self.empresas
        funcionario = self.env["hr.employee"].create({"name": "Funcionária E2",
                                                      "company_id": E["MFU"].id,
                                                      "work_email": "func.e2@example.com"})
        pedido = self.env["gz.sign.request"].create({
            "documento": base64.b64encode(gz_pdf_teste("Contrato da MFU")),
            "documento_nome": "c.pdf", "assunto": "Contrato E2", "company_id": E["FOR"].id,
            "res_model": "hr.employee", "res_id": funcionario.id,
            "signatario_ids": [(0, 0, {"nome": "Funcionária E2", "email": "func.e2@example.com"})]})
        pedido.action_enviar()
        pedido.signatario_ids._gz_registrar_assinatura(aceite="Funcionária E2")
        self.assertEqual(pedido.state, "assinado")
        self.assertFalse(pedido.selado, "documento da MFU não sai com o selo da FOR")
        self.assertIn("a empresa do pedido (E1 FOR) não é a do documento (E1 MFU)",
                      self._notas(pedido))
        self.assertEqual(len(self._atividades_admin(
            "Sem selo digital: pedido %s com empresa diferente da do documento" % pedido.name)), 1)

    # ── E1-4 ────────────────────────────────────────────────────────────
    def test_e1_4_gestor_nao_grava_a_situacao_do_certificado(self):
        E = self.empresas
        ica = E["ICA"]
        cnpj_ica = gz_cnpj_teste("62444555", "0001")
        vencido = pfx_livre("CONVSUL E1 ICA VENCIDO:%s" % cnpj_ica, "v", antes_dias=30,
                            depois_dias=-1, outro=(OID_CNPJ, cnpj_ica.encode()))
        self.assertEqual(self._validar(ica, vencido, "v")[0], "vencido")
        futuro = fields.Datetime.to_string(fields.Datetime.now() + timedelta(days=200))
        self._entrar(self.gestor)
        escritas = [self._rpc("res.company", "write", [[ica.id], vals])[0] for vals in (
            {"gz_cert_estado": "valido", "gz_cert_validade": futuro},
            {"gz_cert_titular": "TITULAR FORJADO"},
            {"gz_cert_cnpj": cnpj_ica})]
        self.assertEqual(escritas, ["erro"] * 3)
        self.env.invalidate_all()
        self.assertEqual(ica.gz_cert_estado, "vencido")
        self.assertFalse(self._assinar(ica).selado)
        # nem o administrador grava a situação à mão: só a validação
        with self.assertRaisesRegex(Exception, "só pela validação"):
            ica.with_user(self.env.ref("base.user_admin")).write({"gz_cert_estado": "valido"})

    def test_e1_4_arquivo_trocado_sem_validar_nao_sela(self):
        gpr = self.empresas["GPR"]
        cnpj = gz_cnpj_teste("63666777", "0001")
        vencido = pfx_livre("CONVSUL E1 GPR VENCIDO:%s" % cnpj, "senha-GPR", antes_dias=400,
                            depois_dias=-30, outro=(OID_CNPJ, cnpj.encode()))
        validade_antes = gpr.gz_cert_validade
        gpr.sudo().write({"gz_cert_arquivo": base64.b64encode(vencido)})       # sem "Validar"
        self.assertEqual(gpr.gz_cert_estado, "nenhum", "arquivo novo: até validar, sem certificado")
        self.assertFalse(gpr.gz_cert_validade)
        self.assertFalse(self._assinar(gpr).selado)
        # o banco "diz" que vale (estado antigo restaurado em sudo): o selo lê o próprio arquivo
        gpr.sudo().write({"gz_cert_estado": "valido", "gz_cert_validade": validade_antes,
                          "gz_cert_cnpj": cnpj})
        pedido = self._assinar(gpr)
        self.assertFalse(pedido.selado, "selado com certificado vencido")
        # O motivo na nota sai da leitura do arquivo pelo selo, que é do pyHanko: sem ele a nota
        # diz "pyHanko não está instalado" (F5.2, obra 2811: falha de ambiente, não do código).
        if not gz_pyhanko_no_servidor():
            self.skipTest("pyHanko não está instalado no servidor de teste: o selo não lê o "
                          "arquivo, e a nota do vencimento não pode ser conferida (o resto passou).")
        self.assertIn("o certificado guardado venceu em", self._notas(pedido))

    # ── E1-5 ────────────────────────────────────────────────────────────
    def test_e1_5_regra_fechada_do_cnpj(self):
        E = self.empresas
        mfu = E["MFU"]
        cnpj_for = gz_cnpj_teste("61222333", "0001")
        legivel = "%s.%s.%s/%s-%s" % (cnpj_for[:2], cnpj_for[2:5], cnpj_for[5:8], cnpj_for[8:12],
                                      cnpj_for[12:])
        casos = {
            "sem_cnpj_nenhum": (pfx_livre("FULANO SEM CNPJ", "a"), "sem CNPJ de empresa"),
            "cnpj_da_FOR_formatado_no_cn": (pfx_livre("CONVSUL E1 FOR:%s" % legivel, "a"),
                                            "sem CNPJ de empresa"),
            "cnpj_da_FOR_sem_dois_pontos": (pfx_livre("CONVSUL E1 FOR %s" % cnpj_for, "a"),
                                            "sem CNPJ de empresa"),
            "ecpf": (pfx_livre("SOCIO ADMINISTRADOR:52998224725", "a", outro=(
                OID_CPF, b"01011980529982247250000000000000000000000000")), "e-CPF"),
            "ecpf_so_nome_comum": (pfx_livre("SOCIO ADMINISTRADOR:52998224725", "a"), "e-CPF"),
        }
        for nome, (pfx, motivo) in casos.items():
            with self.subTest(caso=nome):
                estado, mensagem = self._validar(mfu, pfx, "a")
                self.assertEqual(estado, "invalido")
                self.assertIn(motivo, mensagem)
                self.assertFalse(self._assinar(mfu).selado)
        # o mesmo e-CPF também não serve na FOR
        self.assertEqual(self._validar(E["FOR"], casos["ecpf"][0], "a")[0], "invalido")
        # cadastro sem CNPJ ou com 13 dígitos: o e-CNPJ ICP completo da FOR não entra
        for nome, vat in (("vazio", False), ("13_digitos", cnpj_for[:13])):
            sem = self.env["res.company"].create({"name": "E2 SEM CNPJ %s" % nome, "vat": vat,
                                                  "phone": "(48) 3431-0099"})
            estado, mensagem = self._validar(sem, self.pfx["FOR"], "senha-FOR")
            self.assertEqual(estado, "invalido", nome)
            self.assertIn("não tem CNPJ de 14 dígitos", mensagem)
            self.assertFalse(self._assinar(sem).selado, nome)
        # na hora do selo também: certificado sem CNPJ com a situação "válida" no banco
        mfu.sudo().write({"gz_cert_arquivo": base64.b64encode(casos["sem_cnpj_nenhum"][0]),
                          "gz_cert_senha": "a", "gz_cert_estado": "valido",
                          "gz_cert_cnpj": "".join(c for c in mfu.vat if c.isdigit()),
                          "gz_cert_validade": False})
        if gz_pyhanko_no_servidor():
            pedido = self._assinar(mfu)
            self.assertFalse(pedido.selado)
            self.assertIn("não é um e-CNPJ da empresa", self._notas(pedido))

    def test_e1_5_so_nome_comum_do_proprio_cnpj_vale(self):
        """Formato "só nome comum" (NOME:CNPJ, sem o otherName) do PRÓPRIO CNPJ: vale e sela."""
        mfu = self.empresas["MFU"]
        cnpj = "".join(c for c in mfu.vat if c.isdigit())
        estado, _m = self._validar(mfu, pfx_livre("CONVSUL E1 MFU NOME COMUM:%s" % cnpj, "n"), "n")
        self.assertEqual(estado, "valido")
        self.assertEqual(mfu.gz_cert_cnpj, cnpj)
        self.assertIn("confere com o cadastro", mfu.gz_cert_conferencia)
        if gz_pyhanko_no_servidor():
            self.assertEqual(self._titulares(self._assinar(mfu)),
                             ["CONVSUL E1 MFU NOME COMUM:%s" % cnpj])

    # ── E1-6 ────────────────────────────────────────────────────────────
    def test_e1_6_aviso_de_vencimento_um_ano_depois(self):
        Empresa = self.env["res.company"]
        Empresa.sudo().search([]).write({"gz_cert_estado": "nenhum"})
        empresa = self.empresas["FOR"]
        validade = fields.Datetime.now() + timedelta(days=10)
        empresa.sudo().write({"gz_cert_estado": "valido", "gz_cert_validade": validade})
        self.assertEqual(Empresa._cron_gz_cert_vencimento(), 1)
        Atividade = self.env["mail.activity"].sudo().with_context(active_test=False)
        avisos = Atividade.search([("res_model_id", "=", False),
                                   ("summary", "=like", "O certificado digital de E1 FOR vence em%")])
        self.assertEqual(len(avisos), 1)
        self.assertIn(validade.strftime("/%Y"), avisos.summary, "o resumo leva o ano")
        # um ano depois: o aviso antigo concluído e guardado; certificado novo, mesmo dd/mm
        avisos.action_feedback(feedback="renovado")
        self.env.flush_all()
        self.env.cr.execute("UPDATE mail_activity SET create_date = now() - interval '365 days', "
                            "summary = replace(summary, %s, %s) WHERE id = ANY(%s)",
                            [validade.strftime("/%Y"), validade.strftime("/") +
                             str(validade.year - 1), avisos.ids])
        self.env.invalidate_all()
        empresa.sudo().write({"gz_cert_vencimento_avisado_em": False})   # validade nova
        self.assertEqual(Empresa._cron_gz_cert_vencimento(), 1)
        novos = Atividade.with_context(active_test=True).search([
            ("res_model_id", "=", False),
            ("summary", "=like", "O certificado digital de E1 FOR vence em%")])
        self.assertEqual(len(novos), 1, "um ano depois, mesmo dd/mm: o aviso novo sai")
        self.assertEqual(Empresa._cron_gz_cert_vencimento(), 0, "e uma vez só")

    # ── decisão 8 ───────────────────────────────────────────────────────
    def test_sem_pyhanko_avisa_o_administrador_uma_vez_por_dia(self):
        with patch(SEGURANCA + "._pyhanko_disponivel", return_value=False):
            primeiro = self._assinar(self.empresas["FOR"])
            self._assinar(self.empresas["ICA"])
        self.assertFalse(primeiro.selado)
        self.assertIn("a biblioteca de assinatura de PDF (pyHanko) não está instalada",
                      self._notas(primeiro))
        atividade = self._atividades_admin(
            "Selo digital desligado: o servidor não tem a biblioteca do selo")
        self.assertEqual(len(atividade), 1, "uma por dia, para todas as empresas")
        self.assertIn("nenhum documento assinado é selado", str(atividade.note))

    # ── decisão 5: a migração revalida e registra o CNPJ ────────────────
    def test_migracao_revalida_e_registra_o_cnpj(self):
        E = self.empresas
        icp, so_cn, sem, outro = E["FOR"], E["MFU"], E["IMB"], E["ICA"]
        cnpj = {s: "".join(c for c in E[s].vat if c.isdigit()) for s in E}
        arquivos = {
            icp: pfx_livre("CONVSUL FOR ICP:%s" % cnpj["FOR"], "m", outro=(
                OID_CNPJ, cnpj["FOR"].encode())),
            so_cn: pfx_livre("CONVSUL MFU SO NOME COMUM:%s" % cnpj["MFU"], "m"),
            sem: pfx_livre("CONVSUL IMB SEM CNPJ", "m"),
            outro: self.pfx["GPR"],
        }
        for empresa, pfx in arquivos.items():
            # o estado de antes da FE2: "válido", sem o CNPJ lido (o campo não existia)
            empresa.sudo().write({"gz_cert_arquivo": base64.b64encode(pfx),
                                  "gz_cert_senha": "senha-GPR" if pfx == self.pfx["GPR"] else "m",
                                  "gz_cert_estado": "valido", "gz_cert_cnpj": False,
                                  "gz_cert_validade": fields.Datetime.now() + timedelta(days=90)})
        with self.assertLogs("gz_sign_mig_19_0_6_14_0", level="WARNING") as registro:
            _migracao_gz_sign().migrate(self.env.cr, "19.0.6.13.0")
        self.env.invalidate_all()
        log = "\n".join(registro.output)
        for empresa in (icp, so_cn):
            self.assertEqual(empresa.gz_cert_estado, "valido", empresa.name)
            self.assertEqual(empresa.gz_cert_cnpj, cnpj["FOR" if empresa == icp else "MFU"])
            self.assertIn("%s (id %s) — revalidado: certificado do CNPJ" % (empresa.name, empresa.id),
                          log)
            self.assertTrue(empresa._gz_certificado_valido())
        self.assertIn("E1 FOR (id %s) — revalidado: certificado do CNPJ 61.222.333/0001-50 — "
                      "confere com o cadastro" % icp.id, log)
        self.assertEqual(sem.gz_cert_estado, "invalido")
        self.assertIn("E1 IMB (id %s) — revalidado: certificado sem CNPJ reconhecível" % sem.id, log)
        self.assertEqual(outro.gz_cert_estado, "invalido")
        self.assertEqual(outro.gz_cert_cnpj, cnpj["GPR"])
        self.assertIn("NÃO confere com o cadastro", log)
        if gz_pyhanko_no_servidor():
            self.assertTrue(self._assinar(so_cn).selado)
            self.assertFalse(self._assinar(sem).selado)

    # ── varredura de contextos ──────────────────────────────────────────
    def test_contexto_juntando_vindo_do_rpc_nao_vale(self):
        E = self.empresas
        pedido = self.env["gz.sign.request"].create({
            "documento": base64.b64encode(gz_pdf_teste("Principal antigo")),
            "documento_nome": "p.pdf", "assunto": "Junta E2", "company_id": E["FOR"].id,
            "documento_extra_ids": [(0, 0, {"nome": "extra.pdf", "arquivo": base64.b64encode(
                gz_pdf_teste("Extra"))})],
            "signatario_ids": [(0, 0, {"nome": "Alguém", "email": "alguem@example.com"})]})
        pedido._gz_juntar_documentos()
        self.assertTrue(pedido.documento_principal)
        self._entrar(self.sign_for)
        estado = self._rpc("gz.sign.request", "write", [[pedido.id], {
            "documento": base64.b64encode(gz_pdf_teste("Principal novo")).decode()}],
            {"context": {"gz_sign_juntando": True}})
        self.assertEqual(estado[0], "ok", estado)
        self.env.invalidate_all()
        self.assertFalse(pedido.documento_principal,
                         "o documento novo vale: a marca vinda do RPC não guarda o antigo")

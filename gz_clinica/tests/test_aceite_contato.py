# -*- coding: utf-8 -*-
"""Obra 0811 (N1b): o código do ACEITE do contrato (a base da multa).

Vermelhos contra o código de antes da obra:

* ENG-CONTATO-8 — o código ia ao telefone DIGITADO no assistente: quem digitasse o próprio número
  recebia o código e registrava o aceite no lugar do titular. Agora vai ao contato do cadastro;
* Q12 — o mesmo código pelos dois canais aceitos gravava o método "whatsapp"; agora "codigo";
* CD-2 — a evidência (e o evento "aceite" do vínculo) levava o celular e o e-mail inteiros, que
  depois de uma troca são o contato anterior, a quem lê o vínculo; agora só o administrador;
* BUG-08 — quem não recebe mensagens (falecimento) recebia o código.

Rodar: --test-tags /gz_clinica:TestAceiteContato
"""
import re
from unittest.mock import patch

from odoo.exceptions import AccessError, UserError
from odoo.tests import new_test_user, tagged

from .test_fw2b_codigo_dois_canais import _Base

CELULAR = "48999990077"
EMAIL = "ana.n1b@gmail.com"


@tagged("post_install", "-at_install", "gz_n1b")
class TestAceiteContato(_Base):

    def _titular(self, phone=CELULAR, email=EMAIL, sufixo=""):
        convenio = self.env["res.partner"].create({
            "name": "Coop (aceite N1b%s)" % sufixo, "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0})
        self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano aceite N1b%s" % sufixo, "convenio_id": convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "proporcional"})
        pessoa = self._gz_paciente("Ana Aceite N1b%s" % sufixo, phone=phone, email=email)
        return self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": pessoa.id, "convenio_id": convenio.id,
            "numero_identificacao": "UC-N1B-AC%s" % sufixo})

    def _ponte(self, resposta=None):
        """Troca o WhatsApp da ponte por um espião: devolve o remendo e a lista (telefone, texto)."""
        enviados = []

        def ponte(registro, telefone, texto):
            enviados.append((telefone, texto))
            return dict(resposta or {"status": "sent"})
        return patch.object(type(self.env["gz.clinica.paciente.convenio"]),
                            "_gz_enviar_codigo_aceite", ponte), enviados

    def _assistente(self, vinculo, **vals):
        return self.env["gz.clinica.aceite.wizard"].create(dict(
            {"vinculo_id": vinculo.id, "metodo": "whatsapp"}, **vals))

    def test_codigo_vai_ao_celular_do_cadastro_e_nao_ao_digitado(self):
        """ENG-CONTATO-8: a recepção digita OUTRO número no assistente; o código vai ao do
        cadastro, e o aceite só sai com ele."""
        vinculo = self._titular()
        assistente = self._assistente(vinculo, telefone="48988881111")
        self.assertEqual(assistente.telefone, CELULAR, "o campo mostra o celular do cadastro")
        remendo, enviados = self._ponte()
        with remendo:
            assistente.action_enviar_codigo()
        self.assertEqual([t for t, _x in enviados], [CELULAR])
        assistente.codigo = re.search(r"(?<!\d)(\d{6})(?!\d)", enviados[0][1]).group(1)
        assistente.action_confirmar()
        self.assertEqual(vinculo.aceite_estado, "aceito")

    def test_os_dois_canais_dao_o_metodo_codigo_e_a_prova_sem_contato(self):
        """Q12 e CD-2: os dois canais aceitos → "codigo"; quem lê o vínculo não lê o contato do
        envio (nem na evidência, nem no evento); o administrador lê inteiro."""
        vinculo = self._titular()
        remendo, enviados = self._ponte()
        with remendo:
            vinculo.gz_enviar_codigo_aceite()
        vinculo.gz_confirmar_codigo_aceite(self._codigo(enviados[0][1]))
        self.assertEqual(vinculo.aceite_metodo, "codigo")
        self.assertIn("WhatsApp e e-mail", vinculo.aceite_evidencia)
        evento = self.env["gz.clinica.vinculo.evento"].search(
            [("vinculo_id", "=", vinculo.id), ("tipo", "=", "aceite")])
        self.assertTrue(evento)
        for texto in (vinculo.aceite_evidencia, evento.motivo):
            for dado in ("99990077", "99999-0077", EMAIL, "ana.n1b"):
                self.assertNotIn(dado, texto, "o contato do envio fora da prova legível")
        self.assertIn(EMAIL, vinculo.sudo().aceite_evidencia_contato)
        self.assertIn("99999-0077", vinculo.sudo().aceite_evidencia_contato)
        gestor = new_test_user(self.env, login="gestor_aceite_n1b",
                               groups="base.group_user,gz_clinica.group_gestor,"
                                      "base.group_partner_manager")
        de_gestor = vinculo.with_user(gestor)
        self.assertTrue(de_gestor.aceite_evidencia, "o gestor lê a prova")
        with self.assertRaises(AccessError):
            de_gestor.aceite_evidencia_contato  # noqa: B018 — a leitura é o teste

    def test_so_whatsapp_da_o_metodo_whatsapp(self):
        vinculo = self._titular(email=False, sufixo=" sem e-mail")
        remendo, enviados = self._ponte()
        with remendo:
            vinculo.gz_enviar_codigo_aceite()
        vinculo.gz_confirmar_codigo_aceite(self._codigo(enviados[0][1]))
        self.assertEqual(vinculo.aceite_metodo, "whatsapp")

    def test_quem_nao_recebe_mensagens_nao_recebe_o_codigo(self):
        vinculo = self._titular()
        vinculo.paciente_id.sudo().with_context(
            gz_falecimento=self._marca()).write({"falecido": True})
        remendo, enviados = self._ponte()
        with remendo, self.assertRaisesRegex(UserError, "suspensas"):
            vinculo.gz_enviar_codigo_aceite()
        self.assertFalse(enviados)
        self.assertFalse(self._emails(EMAIL), "nem pelo e-mail")

    def test_sem_celular_no_cadastro_nao_envia(self):
        vinculo = self._titular(phone=False, sufixo=" sem celular")
        remendo, enviados = self._ponte()
        with remendo, self.assertRaisesRegex(UserError, "não tem celular no cadastro"):
            vinculo.gz_enviar_codigo_aceite()
        self.assertFalse(enviados)

    def test_migracao_tira_o_contato_da_prova_dos_aceites_antigos(self):
        """Important 1 da revisão (CD-2, dados antigos): os dois formatos de antes da obra —
        "Código enviado a <telefone digitado>" e o da FW2b, "Código confirmado — …" — saem da prova
        legível e do evento "aceite"; o administrador lê o texto inteiro."""
        gestor = new_test_user(self.env, login="gestor_migra_n1b",
                               groups="base.group_user,gz_clinica.group_gestor,"
                                      "base.group_partner_manager")
        formatos = (
            ("whatsapp", "Código enviado a 48999990077", "99990077"),
            ("email", "Código confirmado — WhatsApp ****0077: NÃO aceito (WhatsApp indisponível);"
                      " e-mail a•••@gmail.com: aceito pelo servidor de e-mail", "****0077"),
        )
        Vinculo = self.env["gz.clinica.paciente.convenio"]
        Vinculo._gz_migrar_evidencias_aceite()   # o que a base já tivesse não entra na conta
        vinculos = []
        for n, (metodo, antigo, dado) in enumerate(formatos):
            vinculo = self._titular(sufixo=" migra %s" % n)
            vinculo.gz_registrar_aceite(metodo, antigo)
            vinculos.append((vinculo, antigo, dado))
        saida = Vinculo._gz_migrar_evidencias_aceite()
        self.assertEqual((saida["antes"], saida["migrados"], saida["eventos"], saida["depois"]),
                         (2, 2, 2, 0))
        for vinculo, antigo, dado in vinculos:
            with self.subTest(antigo=antigo[:20]):
                vinculo.invalidate_recordset()
                de_gestor = vinculo.with_user(gestor)
                self.assertNotIn(dado, de_gestor.aceite_evidencia)
                self.assertIn("só o administrador vê", de_gestor.aceite_evidencia)
                evento = self.env["gz.clinica.vinculo.evento"].with_user(gestor).search(
                    [("vinculo_id", "=", vinculo.id), ("tipo", "=", "aceite")])
                self.assertTrue(evento)
                self.assertNotIn(dado, evento.motivo)
                with self.assertRaises(AccessError):
                    de_gestor.aceite_evidencia_contato  # noqa: B018 — a leitura é o teste
                self.assertEqual(vinculo.sudo().aceite_evidencia_contato, antigo)
                self.assertEqual(vinculo.aceite_estado, "aceito", "o aceite continua valendo")
        self.assertEqual(Vinculo._gz_migrar_evidencias_aceite()["antes"], 0, "idempotente")

    @staticmethod
    def _marca():
        from .comum import marca_do_servidor
        return marca_do_servidor()

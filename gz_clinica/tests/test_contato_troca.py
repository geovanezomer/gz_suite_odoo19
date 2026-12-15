# -*- coding: utf-8 -*-
"""Obra 0811, lote N1a: a troca de contato provada no núcleo (PLANO §3.1; ENG-CONTATO §2).

A trava do `res.partner.write`, a troca com código no contato novo (link + código, a pessoa digita no
próprio aparelho), o registro imutável, o aviso ao contato antigo sem dado pessoal, a revogação do
que é do núcleo (código do aceite, sessões do portal, link de redefinição de senha), a espera de 7
dias, os 90 dias, o celular compartilhado/da equipe e o "Atualizar contato" do backend.

Decisão do dono de 08/11 22:22 (O7): sem troca "por telefone" e sem a exceção do "cadastro que
nasceu errado" no núcleo (antes da assinatura, o contato é dado do pedido).
"""
import re
from datetime import time, timedelta
from unittest.mock import patch

import pytz
from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tests.common import new_test_user

from .comum import GzClinicaTestCase, contato_de_teste, marca_do_servidor

CELULAR_ANTIGO = "+55 48 99733-7781"
CELULAR_NOVO = "48999174950"
EMAIL_ANTIGO = "rogerio.lemos@gmail.com"


class _BaseContato(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.unidade = cls.env.company
        cls.convenio = cls.env["res.partner"].create({
            "name": "Coop (troca de contato N1a)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano troca N1a", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "proporcional"})
        cls.gestor = new_test_user(
            cls.env, login="gestor_troca_n1a", groups="base.group_user,gz_clinica.group_gestor",
            company_id=cls.unidade.id, company_ids=[cls.unidade.id])
        cls.recepcao = new_test_user(
            cls.env, login="recep_troca_n1a", groups="base.group_user,gz_clinica.group_recepcao",
            company_id=cls.unidade.id, company_ids=[cls.unidade.id])

    def _titular(self, nome="Rogério Lemos", phone=CELULAR_ANTIGO, email=EMAIL_ANTIGO, **extra):
        pessoa = self._gz_paciente(nome, phone=phone, email=email, **extra)
        self.env["gz.clinica.paciente.convenio"].create({
            "paciente_id": pessoa.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-N1A-%s" % pessoa.id})
        return pessoa

    def _rastros(self, parceiro, campos=("phone", "email")):
        """O histórico nativo (`mail.tracking.value`) destes campos do contato — depois de rodar o
        que o commit rodaria (o `flush_tracking` de `mail/tests/common.py`): sem isso, o rastro
        ainda não existe e o teste passaria à toa."""
        self.env.flush_all()
        self.env.cr.flush()
        return self.env["mail.tracking.value"].sudo().search([
            ("mail_message_id.model", "=", "res.partner"),
            ("mail_message_id.res_id", "=", parceiro.id),
            ("field_id.name", "in", list(campos))])


class _BaseEnvio(_BaseContato):
    """Os envios trocados: o WhatsApp e o e-mail da troca ficam numa lista (nada sai)."""

    def setUp(self):
        super().setUp()
        self.whatsapps = []
        self.emails = []
        self.resposta_wa = {"ok": True, "motivo": ""}
        Troca = type(self.env["gz.clinica.contato.troca"])

        def whatsapp(registro, telefone, texto):
            self.whatsapps.append((telefone, texto))
            return dict(self.resposta_wa)

        def email(registro, para, assunto, texto):
            self.emails.append((para, assunto, texto))
            return {"ok": True, "fila": False, "erro": ""}

        for nome, falso in (("_gz_whatsapp", whatsapp), ("_gz_email", email)):
            remendo = patch.object(Troca, nome, falso)
            remendo.start()
            self.addCleanup(remendo.stop)

    # ── auxiliares ──────────────────────────────────────────────────────────────────────────
    def _trocar(self, pessoa, celular=CELULAR_NOVO, email=None, autor=None, **extra):
        extra.setdefault("documento_conferido", True)
        return pessoa.sudo()._gz_atualizar_contato(
            celular=celular, email=email, autor=autor or self.recepcao, unidade=self.unidade,
            **extra)

    @staticmethod
    def _codigo_e_token(texto):
        return (re.search(r"\*(\d{6})\*", texto).group(1),
                re.search(r"/contato/confirmar/([A-Za-z0-9_\-]+)", texto).group(1))

    def _confirmar(self, troca, canal="celular"):
        """Digita, no 'aparelho', o código que chegou ao canal novo."""
        mensagens = self.whatsapps if canal == "celular" else [
            (para, texto) for para, _assunto, texto in self.emails]
        # o contato da troca só o administrador lê (CD-2): o "aparelho" do teste lê como servidor
        destino = troca.sudo().novo_telefone if canal == "celular" else troca.sudo().novo_email
        texto = [t for para, t in mensagens if para == destino][-1]
        codigo, token = self._codigo_e_token(texto)
        return self.env["gz.clinica.contato.troca"]._gz_confirmar_por_link(token, codigo)

    def _prova(self, celular=CELULAR_NOVO, email=None):
        return {"ref": "gz.clinica.adesao,1", "nome": "AUT/2026/00001",
                "texto": "código confirmado no pedido AUT/2026/00001", "celular": celular,
                "email": email}


@tagged("post_install", "-at_install", "gz_0811_n1a")
class TestContatoTrava(_BaseContato):

    def test_trava_backend(self):
        """Interno (e `sudo`) grava celular/e-mail de titular → recusa; o mesmo número noutro
        formato e o e-mail noutra caixa → grava; quem não é titular → grava; a marca do servidor
        (`contato_de_teste`) → grava. Falha se a trava sair ou comparar o texto cru."""
        titular = self._titular()
        with self.assertRaisesRegex(UserError, "Atualizar contato"):
            titular.write({"phone": "+55 48 99917-4950"})
        with self.assertRaisesRegex(UserError, "Atualizar contato"):
            titular.sudo().write({"email": "outro.email@gmail.com"})
        self.assertTrue(titular.gz_contato_protegido)
        with self.assertRaisesRegex(UserError, "Atualizar contato"):
            titular.sudo().write({"phone": False})
        titular.write({"phone": "(48) 99733-7781"})
        titular.write({"email": "Rogerio.Lemos@Gmail.com"})
        avulso = self._gz_paciente("Paciente avulso", phone="+55 48 99111-0000")
        self.assertFalse(avulso.gz_contato_protegido)
        avulso.write({"phone": "+55 48 99111-2222", "email": "avulso@gmail.com"})
        contato_de_teste(titular, phone="+55 48 99917-4950")
        self.assertEqual(titular.phone, "+55 48 99917-4950")

    def test_trava_pelo_usuario_e_pela_marca_forjada(self):
        """O e-mail do usuário do portal é o do parceiro (delegação): `res.users.write` também é
        barrado; a marca vinda do cliente (`True`) não vale."""
        titular = self._titular()
        usuario = self.env["res.users"].with_context(no_reset_password=True).create({
            "login": "rogerio.portal.n1a", "partner_id": titular.id,
            "group_ids": [(6, 0, [self.env.ref("base.group_portal").id])]})
        with self.assertRaisesRegex(UserError, "Atualizar contato"):
            usuario.sudo().write({"email": "golpe@gmail.com"})
        with self.assertRaisesRegex(UserError, "Atualizar contato"):
            titular.sudo().with_context(gz_contato_troca=True).write({"phone": "48999990000"})
        self.assertEqual(titular.email, EMAIL_ANTIGO)

    def test_importacao_recusada(self):
        """A importação do Odoo (`load`, a planilha) que muda o celular de titular é recusada pela
        trava, com o texto, e nada muda; a do contato avulso passa."""
        titular = self._titular()
        avulso = self._gz_paciente("Avulso importado", phone="+55 48 99111-0000")
        Partner = self.env["res.partner"]
        resultado = Partner.load([".id", "phone"], [[str(titular.id), "+55 48 99917-4950"]])
        self.assertFalse(resultado["ids"])
        self.assertTrue([m for m in resultado["messages"]
                         if "Atualizar contato" in m.get("message", "")], resultado["messages"])
        self.assertEqual(titular.phone, CELULAR_ANTIGO)
        resultado = Partner.load([".id", "phone"], [[str(avulso.id), "+55 48 99111-2222"]])
        self.assertEqual(resultado["ids"], [avulso.id], resultado["messages"])

    def _admin(self):
        return new_test_user(self.env, login="admin_juntar_n1a",
                             groups="base.group_user,base.group_system",
                             company_id=self.unidade.id, company_ids=[self.unidade.id])

    def test_juntar_contatos_nao_fura_a_trava(self):
        """"Juntar contatos" do Odoo: as chaves estrangeiras do titular (o vínculo, o usuário do
        portal) passariam por SQL a um contato NOVO de outro celular — a troca sem código, sem
        registro e sem aviso. Recusado também para o administrador; juntar NO titular (ele fica),
        com o mesmo contato, o administrador junta."""
        admin = self._admin()
        titular = self._titular(vat="390.533.447-05")
        usuario = self.env["res.users"].with_context(no_reset_password=True).create({
            "login": "rogerio.juntar.n1a", "partner_id": titular.id,
            "group_ids": [(6, 0, [self.env.ref("base.group_portal").id])]})
        vinculo = self.env["gz.clinica.paciente.convenio"].sudo().search(
            [("paciente_id", "=", titular.id)])
        novo = self._gz_paciente("Rogério Lemos (novo)", phone="+55 48 99917-4950",
                                 email=EMAIL_ANTIGO, vat="111.444.777-35")
        Juntar = self.env["base.partner.merge.automatic.wizard"]
        with self.assertRaisesRegex(UserError, "juntar com um contato de outro celular"):
            Juntar.with_user(admin)._merge([titular.id, novo.id], dst_partner=novo)
        self.assertTrue(titular.exists())
        self.assertEqual(vinculo.paciente_id, titular)
        self.assertEqual(usuario.partner_id, titular)
        self.assertEqual(titular.phone, CELULAR_ANTIGO)
        duplicado = self._gz_paciente("Rogério L.", phone="(48) 99733-7781",
                                      email="Rogerio.Lemos@gmail.com")
        Juntar.with_user(admin)._merge([titular.id, duplicado.id], dst_partner=titular)
        self.assertFalse(duplicado.exists())
        self.assertEqual((titular.phone, vinculo.paciente_id), (CELULAR_ANTIGO, titular))

    def test_juntar_contato_com_contrato_so_o_administrador(self):
        """Conselho V3, ENG-03: uma regra só — se algum dos contatos tem contrato, só o
        administrador (`base.group_system`) junta, com o titular ou na origem ou no destino; a
        recepção e o gestor recebem a mesma frase. Sem os 4 tipos de credencial: o administrador
        decide (aqui, o duplicado com usuário do portal, que antes era recusado a todos)."""
        admin = self._admin()
        titular = self._titular()
        Juntar = self.env["base.partner.merge.automatic.wizard"]
        for destino in ("titular", "duplicado"):
            duplicado = self._gz_paciente("Rogério L. (%s)" % destino, phone=CELULAR_ANTIGO,
                                          email=EMAIL_ANTIGO)
            fica = titular if destino == "titular" else duplicado
            for quem in (self.recepcao, self.gestor):
                with self.subTest(destino=destino, quem=quem.login), \
                        self.assertRaisesRegex(UserError, "Rogério Lemos tem contrato ou pedido em "
                                                          "andamento: contatos assim só o "
                                                          "administrador junta"):
                    Juntar.with_user(quem)._merge([titular.id, duplicado.id], dst_partner=fica)
            self.assertTrue(titular.exists() and duplicado.exists())
        # o duplicado com usuário do portal (credencial): o administrador junta no titular
        usuario = self.env["res.users"].with_context(no_reset_password=True).create({
            "login": "rogerio.dup.n1a", "partner_id": duplicado.id,
            "group_ids": [(6, 0, [self.env.ref("base.group_portal").id])]})
        Juntar.with_user(admin)._merge([titular.id, duplicado.id], dst_partner=titular)
        self.assertFalse(duplicado.exists())
        self.assertEqual(usuario.partner_id, titular)
        # sem contrato nenhum: a recepção junta como sempre
        um = self._gz_paciente("Avulso Um", email="avulso.juntar.n1a@gmail.com")
        dois = self._gz_paciente("Avulso Dois", email="avulso.juntar.n1a@gmail.com")
        Juntar.with_user(self.recepcao)._merge([um.id, dois.id], dst_partner=um)
        self.assertFalse(dois.exists())


@tagged("post_install", "-at_install", "gz_0811_n1a")
class TestContatoTroca(_BaseEnvio):

    def test_nada_vai_ao_historico_nativo(self):
        """A troca grava sem `mail.tracking.value` de phone/email (o antigo inteiro iria a todo
        interno — Q13); a nota diz O QUE mudou, o registro, a unidade e quem — sem número nem
        e-mail, nem o novo (ele é o anterior da troca seguinte, e a nota é imutável — CD-2)."""
        titular = self._titular()
        troca = self._trocar(titular)
        self._confirmar(troca)
        self.assertFalse(self._rastros(titular))
        nota = titular.message_ids.filtered(lambda m: "Celular atualizado" in (m.body or ""))
        self.assertEqual(len(nota), 1)
        self.assertIn(troca.name, nota.body)
        self.assertIn(self.unidade.name, nota.body)
        for proibido in ("99917", "4950", "99733", "7781", "rogerio.lemos"):
            self.assertNotIn(proibido, nota.body)

    def test_historico_nativo_com_gravacao_antes_na_mesma_transacao(self):
        """A aprovação grava o contato (o nome) e troca o contato na MESMA transação: o `mail` já
        guardou o celular e o e-mail de antes e, no fim, registraria a diferença — o `mail_notrack`
        da troca não basta. Nada de phone/email no histórico; o nome continua rastreado."""
        titular = self._titular()
        titular.write({"name": "Rogério Lemos da Silva"})
        self._trocar(titular, email="rogerio.novo@gmail.com", como="aprovacao",
                     prova=self._prova(email="rogerio.novo@gmail.com"))
        self.assertFalse(self._rastros(titular))
        self.assertTrue(self._rastros(titular, campos=("name",)), "o nome segue rastreado")

    def test_troca_completa_pelo_link(self):
        """O código vai ao celular NOVO com o link; nada muda até a pessoa digitar; confirmado: o
        cadastro troca, o registro fecha com a espera de 7 dias e o contato anterior guardado."""
        titular = self._titular()
        troca = self._trocar(titular)
        self.assertEqual(troca.estado, "aguardando")
        self.assertTrue(troca.name.startswith("ATC/%s/" % fields.Date.today().year),
                        "ATC: o TC/ é do termo de consentimento")
        self.assertEqual(titular.phone, CELULAR_ANTIGO, "nada muda antes do código")
        [(para, texto)] = self.whatsapps
        self.assertEqual(para, "+55 48 99917-4950")
        self.assertIn("Não passe este código para ninguém, nem para a recepção", texto)
        self.assertIn("/contato/confirmar/", texto)
        self.assertNotIn("Rogério", texto)
        situacao = titular._gz_contato_situacao(self.unidade)
        self.assertEqual(situacao["pendente"]["troca_id"], troca.id)
        self.assertEqual(situacao["pendente"]["canais_faltando"], ["celular"])
        resultado = self._confirmar(troca)
        self.assertEqual((resultado["ok"], resultado["erro"], resultado["pronto"]),
                         (True, "", True))
        self.assertEqual(titular.phone, "+55 48 99917-4950")
        self.assertEqual(titular.email, EMAIL_ANTIGO)
        self.assertEqual(troca.estado, "confirmada")
        self.assertEqual(troca.sudo().antigo_telefone, CELULAR_ANTIGO)
        self.assertFalse(troca.sudo().antigo_email, "o e-mail não mudou: nada a guardar")
        # a espera acaba no FIM do 7º dia, na hora da unidade ("no dia 8, volta ao normal")
        fuso = self.unidade._gz_fuso()
        confirmada = pytz.UTC.localize(troca.confirmada_em).astimezone(fuso)
        livre = pytz.UTC.localize(troca.carencia_ate).astimezone(fuso)
        self.assertEqual(livre.date(), confirmada.date() + timedelta(days=8))
        self.assertEqual(livre.time(), time.min)
        self.assertIn("código confirmado no celular novo", troca.prova)
        self.assertFalse(titular._gz_contato_situacao(self.unidade)["pendente"])

    def test_aviso_ao_antigo_sem_dado_pessoal(self):
        """O celular e o e-mail de ANTES recebem o aviso (data, unidade, telefone da unidade), sem
        nome, sem o contato novo, sem link (veto `aviso_ao_contato_antigo_com_dados`)."""
        self.unidade.phone = "(48) 3433-0000"
        titular = self._titular()
        troca = self._trocar(titular, email="rogerio.novo@gmail.com")
        self._confirmar(troca, "celular")
        self.assertEqual(troca.estado, "aguardando", "falta o e-mail")
        self._confirmar(troca, "email")
        self.assertEqual(troca.estado, "confirmada")
        self.assertEqual((titular.phone, titular.email),
                         ("+55 48 99917-4950", "rogerio.novo@gmail.com"))
        [aviso_wa] = [t for para, t in self.whatsapps if para == "+55 48 99733-7781"]
        [aviso_email] = [(a, t) for para, a, t in self.emails if para == EMAIL_ANTIGO]
        for texto in (aviso_wa, aviso_email[1]):
            self.assertIn("passou a usar outro celular e outro e-mail hoje", texto)
            self.assertIn("(48) 3433-0000", texto)
            for proibido in ("Rogério", "Lemos", "99917", "rogerio.novo", "http"):
                self.assertNotIn(proibido, texto)
        self.assertIn("usava este número", aviso_wa)
        self.assertIn("usava este e-mail", aviso_email[1])
        self.assertEqual(aviso_email[0], "Convsul: aviso de troca de contato")
        self.assertIn("Aviso ao celular anterior: aceito pelo provedor", troca.aviso_antigo)
        self.assertNotIn("99733", troca.aviso_antigo, "o gestor lê o registro")

    def test_aviso_quando_o_canal_era_vazio(self):
        """Sem e-mail antes: o celular antigo é avisado de que o cadastro passou a usar "um e-mail"
        (não "outro"); nenhum e-mail de aviso sai (não havia para onde)."""
        titular = self._titular(email=False)
        troca = self._trocar(titular, celular=None, email="rogerio.primeiro@gmail.com")
        self._confirmar(troca, "email")
        self.assertEqual(titular.email, "rogerio.primeiro@gmail.com")
        [aviso] = [t for para, t in self.whatsapps if para == "+55 48 99733-7781"]
        self.assertIn("o cadastro que usa este número passou a usar um e-mail hoje", aviso)
        self.assertFalse([1 for _para, assunto, _t in self.emails
                          if assunto == "Convsul: aviso de troca de contato"])

    def test_codigo_errado_conta_e_esgota(self):
        """A tentativa é contada ANTES de comparar e o método nunca levanta por código errado: a
        contagem fica gravada na transação de quem chama (um erro a desfaria); 5 erros → cancelada,
        nada trocado; depois, o link é neutro."""
        titular = self._titular()
        troca = self._trocar(titular)
        codigo, token = self._codigo_e_token(self.whatsapps[-1][1])
        errado = "%06d" % ((int(codigo) + 1) % 10 ** 6)
        Troca = self.env["gz.clinica.contato.troca"]
        resultado = Troca._gz_confirmar_por_link(token, errado)
        self.assertEqual((resultado["ok"], resultado["erro"], resultado["restam"]),
                         (False, "codigo", 4))
        self.assertEqual(troca.tentativas_celular, 1)
        for restam in (3, 2, 1):
            self.assertEqual(Troca._gz_confirmar_por_link(token, errado)["restam"], restam)
        self.assertEqual(Troca._gz_confirmar_por_link(token, errado)["erro"], "tentativas")
        self.assertEqual(troca.estado, "cancelada")
        self.assertEqual(Troca._gz_confirmar_por_link(token, codigo)["erro"], "link",
                         "esgotado: nem o código certo vale")
        self.assertEqual(titular.phone, CELULAR_ANTIGO)

    def test_link_nao_diz_pronto_sem_aplicar(self):
        """Se o `_gz_aplicar` não aplicou (outra troca da pessoa foi confirmada antes), a página não
        diz "Pronto!": responde neutro, e nada muda."""
        titular = self._titular()
        troca = self._trocar(titular)
        Troca = type(self.env["gz.clinica.contato.troca"])
        with patch.object(Troca, "_gz_aplicar", return_value=False):
            resultado = self._confirmar(troca)
        self.assertEqual((resultado["ok"], resultado["pronto"], resultado["erro"]),
                         (False, False, "link"))
        self.assertEqual(titular.phone, CELULAR_ANTIGO)

    def test_link_de_outro_canal_e_token_forjado(self):
        titular = self._titular()
        self._trocar(titular)
        Troca = self.env["gz.clinica.contato.troca"]
        self.assertEqual(Troca._gz_confirmar_por_link("x" * 43, "123456")["erro"], "link")
        self.assertEqual(Troca._gz_confirmar_por_link("", "123456")["erro"], "link")
        self.assertFalse(Troca._gz_link_situacao("x" * 43)["valido"])

    def test_codigo_vencido_e_reenviar(self):
        """10 minutos: o link fica neutro; "Reenviar" manda código E link novos (1 minuto entre
        envios, no máximo 3); o link anterior deixa de valer."""
        titular = self._titular()
        agora = fields.Datetime.now()
        with freeze_time(agora):
            troca = self._trocar(titular)
            codigo, token = self._codigo_e_token(self.whatsapps[-1][1])
            cedo = troca._gz_reenviar_codigo()
            self.assertFalse(cedo["ok"])
            self.assertIn("1 minuto", cedo["erro"])
        with freeze_time(agora + timedelta(minutes=11)):
            Troca = self.env["gz.clinica.contato.troca"]
            self.assertEqual(Troca._gz_confirmar_por_link(token, codigo)["erro"], "link")
            self.assertEqual(troca.tentativas_celular, 0, "vencido não conta tentativa")
            novo = troca._gz_reenviar_codigo()
            self.assertTrue(novo["ok"])
            self.assertEqual(novo["envios"], 2)
            codigo2, token2 = self._codigo_e_token(self.whatsapps[-1][1])
            self.assertNotEqual(token2, token)
            self.assertEqual(Troca._gz_confirmar_por_link(token, codigo)["erro"], "link")
        with freeze_time(agora + timedelta(minutes=13)):
            self.assertTrue(troca._gz_reenviar_codigo()["ok"])
        with freeze_time(agora + timedelta(minutes=15)):
            limite = troca._gz_reenviar_codigo()
            self.assertFalse(limite["ok"])
            self.assertIn("3 vezes", limite["erro"])
            codigo3, token3 = self._codigo_e_token(self.whatsapps[-1][1])
            self.assertTrue(Troca._gz_confirmar_por_link(token3, codigo3)["pronto"])
        self.assertEqual(titular.phone, "+55 48 99917-4950")

    def test_cancelar_e_nao_pedi(self):
        titular = self._titular()
        troca = self._trocar(titular)
        _codigo, token = self._codigo_e_token(self.whatsapps[-1][1])
        Troca = self.env["gz.clinica.contato.troca"]
        self.assertTrue(Troca._gz_recusar_por_link(token))
        self.assertEqual(troca.estado, "cancelada")
        self.assertIn("Não pedi esta troca", troca.motivo_fim)
        self.assertFalse(Troca._gz_recusar_por_link(token))
        outra = self._trocar(titular)
        self.assertTrue(outra._gz_cancelar("A recepção desistiu."))
        self.assertEqual((outra.estado, outra.motivo_fim), ("cancelada", "A recepção desistiu."))
        self.assertEqual(titular.phone, CELULAR_ANTIGO)

    def test_nova_troca_substitui_a_que_espera_e_vence_em_24h(self):
        titular = self._titular()
        primeira = self._trocar(titular)
        segunda = self._trocar(titular, celular="48999170000")
        self.assertEqual(primeira.estado, "cancelada")
        self.assertEqual(segunda.estado, "aguardando")
        with freeze_time(fields.Datetime.now() + timedelta(hours=25)):
            self.env["gz.clinica.contato.troca"]._gz_cron_expirar()
        self.assertEqual(segunda.estado, "expirada")
        self.assertEqual(titular.phone, CELULAR_ANTIGO)

    def test_recusas_do_contato_novo(self):
        titular = self._titular()
        casos = [
            ({"celular": None, "email": None}, "Preencha o celular novo ou o e-mail novo"),
            ({"celular": "  "}, "Preencha o celular novo ou o e-mail novo"),
            ({"celular": "(48) 3433-1234"}, "parece fixo"),
            ({"celular": "4899917"}, "Confira o número"),
            ({"celular": "48 99733-7781"}, "Este já é o celular do cadastro"),
            ({"celular": None, "email": "Rogerio.Lemos@gmail.com"}, "Este já é o e-mail"),
            ({"celular": None, "email": "rogerio@"}, "Confira o e-mail"),
            ({"documento_conferido": False}, "conferiu o documento original"),
        ]
        for valores, texto in casos:
            with self.subTest(valores=valores), self.assertRaisesRegex(UserError, texto):
                self._trocar(titular, **valores)
        self.assertFalse(self.whatsapps)

    def test_whatsapp_nao_levou(self):
        """O WhatsApp não aceitou o número: a troca é cancelada e sobe o motivo para a tela."""
        titular = self._titular()
        self.resposta_wa = {"ok": False, "motivo": "sem_whatsapp"}
        with self.assertRaisesRegex(UserError, "não aceitou este número"):
            self._trocar(titular)
        self.resposta_wa = {"ok": False, "motivo": "indisponivel"}
        with self.assertRaisesRegex(UserError, "fora do ar"):
            self._trocar(titular)
        self.assertEqual(titular.phone, CELULAR_ANTIGO)

    def test_aprovacao_com_prova_aplica_na_hora(self):
        titular = self._titular()
        with self.assertRaises(ValueError):
            self._trocar(titular, como="aprovacao")
        with self.assertRaises(ValueError):
            self._trocar(titular, como="aprovacao", prova=self._prova(celular="48999170000"))
        with self.assertRaises(ValueError):
            self._trocar(titular, como="telefone")
        troca = self._trocar(titular, como="aprovacao", documento_conferido=False,
                             prova=self._prova())
        self.assertEqual(troca.estado, "confirmada")
        self.assertEqual(troca.origem, "Aprovação AUT/2026/00001")
        self.assertEqual(troca.origem_ref, "gz.clinica.adesao,1")
        self.assertEqual(troca.prova, "código confirmado no pedido AUT/2026/00001")
        self.assertEqual(titular.phone, "+55 48 99917-4950")
        [aviso] = [t for p, t in self.whatsapps if p == "+55 48 99733-7781"]
        # a prova honesta (Q12): na aprovação não houve balcão nem documento
        self.assertIn("na aprovação de um pedido de adesão", aviso)
        self.assertNotIn("documento com foto", aviso)

    def test_origem_dita_vale_sobre_a_da_prova(self):
        """A origem que quem chama DIZ (`gz_contato_origem`: a "Troca de celular confirmada" da
        adesão, com a pessoa presente) vale sobre a derivada da prova ("Aprovação AUT/…"); a
        referência e o texto da prova continuam guardados. Sem a origem dita, vale a da prova."""
        dita = self._titular(nome="Pessoa Origem Dita", phone="+55 48 98888-1111",
                             email="dita.n1a@gmail.com")
        troca = dita.sudo().with_context(gz_contato_origem="Troca de celular confirmada")\
            ._gz_atualizar_contato(celular=CELULAR_NOVO, autor=self.recepcao,
                                   unidade=self.unidade, como="aprovacao", prova=self._prova())
        self.assertEqual(troca.origem, "Troca de celular confirmada")
        self.assertEqual(troca.origem_ref, "gz.clinica.adesao,1")
        self.assertEqual(troca.prova, "código confirmado no pedido AUT/2026/00001")
        derivada = self._titular(nome="Pessoa Origem Derivada", phone="+55 48 98888-2222",
                                 email="derivada.n1a@gmail.com")
        troca = self._trocar(derivada, celular="48999170000", como="aprovacao",
                             prova=self._prova(celular="48999170000"))
        self.assertEqual(troca.origem, "Aprovação AUT/2026/00001")

    def test_segunda_troca_em_90_dias(self):
        """A recepção recusa (com o texto do gestor); o gestor passa, com `liberada_por_gestor`."""
        titular = self._titular()
        self._trocar(titular, como="aprovacao", prova=self._prova())
        with self.assertRaisesRegex(UserError, r"já trocou o contato em \d\d/\d\d \(há 0 dias\)"):
            self._trocar(titular, celular="48999170000")
        troca = self._trocar(titular, celular="48999170000", autor=self.gestor)
        self.assertTrue(troca.liberada_por_gestor)
        with freeze_time(fields.Datetime.now() + timedelta(days=91)):
            self.assertFalse(titular._gz_contato_trocas_recentes())

    def test_falecido_so_gestor(self):
        titular = self._titular()
        titular._gz_confirmar_falecimento(self.gestor, data=fields.Date.today())
        with self.assertRaisesRegex(UserError, "fica com o gestor"):
            self._trocar(titular)
        troca = self._trocar(titular, autor=self.gestor)
        self.assertEqual(troca.estado, "aguardando")
        self._confirmar(troca)
        self.assertIn("Sem aviso", troca.aviso_antigo, "falecido: nada vai ao número antigo")
        self.assertFalse([t for p, t in self.whatsapps if p == "+55 48 99733-7781"])

    def test_teto_de_codigos_por_destino(self):
        """Conselho V3, ENG-02 tirou os tetos de 24 h; A6 (levantamento de 11/11/2026, dono:
        "A6 entra") volta SÓ com o teto por DESTINO — 10 códigos ao mesmo celular em 24 h — contra
        o disparo em massa a um estranho (bloqueio do WhatsApp). Folgado: a recepção que reenvia e
        recomeça com a mesma pessoa não chega nele. O teto por PESSOA continua fora.
        Vermelho contra 0020f21 (o 11º código ao mesmo destino saía)."""
        from odoo.addons.gz_clinica.models.contato_troca import CODIGOS_POR_DESTINO_DIA as TETO
        titular = self._titular()
        for numero in range(6):
            troca = self._trocar(titular, celular="4899917%04d" % numero)
        self.assertEqual(troca.estado, "aguardando", "sem teto por pessoa")
        # a mesma pessoa, várias tentativas no balcão: 2 trocas com reenvio = 4 códigos, passa
        agora = fields.Datetime.now()
        insistente = self._titular(nome="Pessoa insistente", phone="+55 48 98888-9999",
                                   email="insistente@gmail.com")
        for minuto in (0, 10):
            with freeze_time(agora + timedelta(minutes=minuto)):
                troca = self._trocar(insistente, celular="48999160000")
            with freeze_time(agora + timedelta(minutes=minuto + 2)):
                self.assertTrue(troca._gz_reenviar_codigo()["ok"])
        outros = [self._titular(nome="Pessoa %s" % n, phone="+55 48 98888-%04d" % n,
                                email="p%s@gmail.com" % n) for n in range(TETO)]
        for pessoa in outros[:TETO - 4]:
            troca = self._trocar(pessoa, celular="48999160000")
        with freeze_time(agora + timedelta(minutes=30)):
            reenvio = troca._gz_reenviar_codigo()
            self.assertFalse(reenvio["ok"])
            self.assertIn("muitos códigos hoje", reenvio["erro"])
        with self.assertRaisesRegex(UserError, "muitos códigos hoje"):
            self._trocar(outros[TETO - 3], celular="48999160000")
        with freeze_time(agora + timedelta(hours=25)):
            self.assertEqual(self._trocar(outros[TETO - 2], celular="48999160000").estado,
                             "aguardando", "passadas 24 h, volta a mandar")


@tagged("post_install", "-at_install", "gz_0811_n1a")
class TestContatoRegistro(_BaseEnvio):

    def test_antigo_so_admin(self):
        """O gestor lê o registro (o quê, quem, quando, onde, como) e não lê o contato — nem o
        anterior, nem o novo (o novo de hoje é o anterior da troca seguinte — CD-2), nem para onde
        o código foi; o administrador lê."""
        titular = self._titular()
        troca = self._trocar(titular, como="aprovacao", prova=self._prova())
        como_gestor = troca.with_user(self.gestor)
        self.assertTrue(como_gestor.trocou_celular)
        self.assertTrue(como_gestor.tem_antigo)
        for campo in ("antigo_telefone", "novo_telefone", "novo_email", "codigo_canais"):
            with self.subTest(campo=campo), self.assertRaises(AccessError):
                como_gestor.read([campo])
        with self.assertRaises(AccessError):
            troca.with_user(self.recepcao).read(["name"])
        self.assertEqual(troca.antigo_telefone, CELULAR_ANTIGO)
        self.assertEqual(troca.novo_telefone, "+55 48 99917-4950")
        self.assertIn(troca, titular.with_user(self.gestor).gz_contato_troca_ids)

    def test_contato_anterior_nao_vaza(self):
        """CD-2/Q13: duas trocas seguidas — nem o gestor nem a recepção acham o celular ou o e-mail
        da 1ª (nem o de antes dela) nas mensagens do contato ou no registro; o login do portal que
        era o e-mail anterior acompanha a troca (todo interno lê o login)."""
        titular = self._titular()
        usuario = self.env["res.users"].with_context(no_reset_password=True).create({
            "login": "Rogerio.Lemos@gmail.com", "partner_id": titular.id,
            "group_ids": [(6, 0, [self.env.ref("base.group_portal").id])]})
        agora = fields.Datetime.now()
        with freeze_time(agora):
            # a 1ª troca muda os DOIS: o celular vira +55 48 99917-4950 (o anterior da 2ª)
            self._trocar(titular, celular=CELULAR_NOVO, email="rogerio.segundo@gmail.com",
                         como="aprovacao",
                         prova=self._prova(celular=CELULAR_NOVO, email="rogerio.segundo@gmail.com"))
        self.assertEqual((titular.phone, usuario.login),
                         ("+55 48 99917-4950", "rogerio.segundo@gmail.com"))
        with freeze_time(agora + timedelta(days=91)):
            segunda = self._trocar(titular, celular="48999170000",
                                   email="rogerio.terceiro@gmail.com", como="aprovacao",
                                   prova=self._prova(celular="48999170000",
                                                     email="rogerio.terceiro@gmail.com"))
        self.assertIn("login do portal: passou ao e-mail novo", segunda.revogados)
        self.assertEqual(usuario.login, "rogerio.terceiro@gmail.com")
        self.assertEqual((titular.phone, titular.email),
                         ("+55 48 99917-0000", "rogerio.terceiro@gmail.com"))
        anteriores = ("99733", "7781", "99917-4950", "99917 4950", "48999174950",
                      "rogerio.lemos", "rogerio.segundo")
        Troca = self.env["gz.clinica.contato.troca"]
        for quem in (self.gestor, self.recepcao):
            mensagens = self.env["mail.message"].with_user(quem).search(
                [("model", "=", "res.partner"), ("res_id", "=", titular.id)])
            self.assertTrue(mensagens.filtered(lambda m: "atualizado" in (m.body or "")))
            for mensagem in mensagens:
                for anterior in anteriores:
                    self.assertNotIn(anterior, (mensagem.body or "").lower(), (quem.login,
                                                                               mensagem.body))
        registros = Troca.with_user(self.gestor).search([("partner_id", "=", titular.id)])
        self.assertEqual(len(registros), 2)
        campos = list(Troca.with_user(self.gestor).fields_get(attributes=["type"]))
        texto = str(registros.read(campos)).lower()
        for anterior in anteriores:
            self.assertNotIn(anterior, texto)
        with self.assertRaises(AccessError):
            Troca.with_user(self.recepcao).search([("partner_id", "=", titular.id)])
        self.assertFalse(self._rastros(titular))

    def test_login_que_colide_nao_derruba_a_pagina(self):
        """O e-mail novo já é o login de outro usuário — um ARQUIVADO da própria pessoa, ou um que
        outra pessoa criou enquanto o código esperava: o login fica, o registro diz, e a confirmação
        pela página termina sem erro (o banco recusaria o login repetido)."""
        portal = [(6, 0, [self.env.ref("base.group_portal").id])]
        Usuarios = self.env["res.users"].with_context(no_reset_password=True)
        titular = self._titular()
        usuario = Usuarios.create({"login": EMAIL_ANTIGO, "partner_id": titular.id,
                                   "group_ids": portal})
        # (criado ativo e arquivado depois: o usuário criado arquivado arquivaria o titular)
        Usuarios.create({"login": "rogerio.novo@gmail.com", "partner_id": titular.id,
                         "group_ids": portal}).action_archive()
        troca = self._trocar(titular, celular=None, email="rogerio.novo@gmail.com")
        resultado = self._confirmar(troca, "email")
        self.assertEqual((resultado["ok"], resultado["pronto"]), (True, True))
        self.assertEqual((troca.estado, titular.email), ("confirmada", "rogerio.novo@gmail.com"))
        self.assertEqual(usuario.login, EMAIL_ANTIGO)
        self.assertIn("login do portal: NÃO mudou", troca.revogados)
        # outra pessoa cria o login durante a espera do código
        dois = self._titular(nome="Pessoa Dois", phone="+55 48 98888-6666",
                             email="dois.antigo.n1a@gmail.com")
        usuario_dois = Usuarios.create({"login": "dois.antigo.n1a@gmail.com",
                                        "partner_id": dois.id, "group_ids": portal})
        troca_dois = self._trocar(dois, celular=None, email="dois.novo.n1a@gmail.com")
        terceira = self._gz_paciente("Pessoa Três", email="tres.n1a@gmail.com")
        Usuarios.create({"login": "dois.novo.n1a@gmail.com", "partner_id": terceira.id,
                         "group_ids": portal})
        self.assertTrue(self._confirmar(troca_dois, "email")["pronto"])
        self.assertEqual(usuario_dois.login, "dois.antigo.n1a@gmail.com")
        self.assertIn("login do portal: NÃO mudou", troca_dois.revogados)

    def test_login_segue_sem_o_aviso_padrao_do_odoo(self):
        """O login acompanha o e-mail SEM o "Security Update: Login Changed" do Odoo (fora do
        caderno de textos, com o "Reset Password" que a espera recusa e, na aprovação, o IP e o
        navegador da equipe); fora da troca, o Odoo continua avisando."""
        from odoo.addons.mail.models.res_users import ResUsers as UsuariosDoMail
        avisos = []
        original = UsuariosDoMail._notify_security_setting_update

        def espiao(registro, subject, content, mail_values=None, **kwargs):
            avisos.append(str(subject))
            return original(registro, subject, content, mail_values=mail_values, **kwargs)

        titular = self._titular()
        usuario = self.env["res.users"].with_context(no_reset_password=True).create({
            "login": EMAIL_ANTIGO, "partner_id": titular.id,
            "group_ids": [(6, 0, [self.env.ref("base.group_portal").id])]})
        with patch.object(UsuariosDoMail, "_notify_security_setting_update", espiao):
            self._trocar(titular, celular=None, email="rogerio.novo@gmail.com",
                         como="aprovacao",
                         prova=self._prova(celular=None, email="rogerio.novo@gmail.com"))
            self.assertEqual(usuario.login, "rogerio.novo@gmail.com")
            self.assertEqual(avisos, [], "na troca, o aviso padrão do Odoo não sai")
            usuario.write({"login": "rogerio.outro.login.n1a"})
            self.assertEqual(len(avisos), 1, "fora da troca, o Odoo avisa")
            # a chave é só do login da troca: sob a marca larga da troca, os outros avisos saem
            usuario.with_context(gz_contato_troca=marca_do_servidor()).write(
                {"password": "Senha-nova-N1a-2026"})
        self.assertEqual(len(avisos), 2, "a marca da troca não cala o aviso de senha")

    def test_login_segue_com_outro_usuario_da_pessoa(self):
        """A pessoa tem outro usuário, com outro login (uma conta antiga): o e-mail do contato dele
        já é o novo, mas isso não é colisão — o login que era o e-mail anterior acompanha a troca."""
        portal = [(6, 0, [self.env.ref("base.group_portal").id])]
        Usuarios = self.env["res.users"].with_context(no_reset_password=True)
        titular = self._titular()
        usuario = Usuarios.create({"login": EMAIL_ANTIGO, "partner_id": titular.id,
                                   "group_ids": portal})
        antigo = Usuarios.create({"login": "rogerio.conta.antiga.n1a", "partner_id": titular.id,
                                  "group_ids": portal})
        troca = self._trocar(titular, celular=None, email="rogerio.novo@gmail.com",
                             como="aprovacao",
                             prova=self._prova(celular=None, email="rogerio.novo@gmail.com"))
        self.assertEqual(usuario.login, "rogerio.novo@gmail.com")
        self.assertEqual(antigo.login, "rogerio.conta.antiga.n1a")
        self.assertIn("login do portal: passou ao e-mail novo", troca.revogados)

    def test_a_troca_volta_sem_a_marca(self):
        """`_gz_atualizar_contato` devolve a troca no ambiente de quem chamou, SEM a marca da troca:
        quem chama e grava pelo contato dela não fura a trava."""
        titular = self._titular()
        for troca in (self._trocar(titular, como="aprovacao", prova=self._prova()),
                      self._trocar(self._titular(nome="Outra Pessoa", phone="+55 48 98888-7777",
                                                 email="outra.marca.n1a@gmail.com"),
                                   celular="48999170000")):
            with self.subTest(estado=troca.estado):
                self.assertNotIn("gz_contato_troca", troca.env.context)
                with self.assertRaisesRegex(UserError, "Atualizar contato"):
                    troca.partner_id.write({"phone": "+55 48 99111-0000"})

    def test_evidencia_dos_codigos_so_admin(self):
        """CD-2: o resultado do envio do código do aceite (`aceite_codigo_canais`, no vínculo) e do
        código do aplicativo (`codigo_canais`, no acesso) guarda o celular e o e-mail inteiros —
        depois de uma troca, o contato anterior: a recepção e o gestor não leem; o sistema, sim."""
        titular = self._titular()
        vinculo = self.env["gz.clinica.paciente.convenio"].sudo().search(
            [("paciente_id", "=", titular.id)])
        vinculo.write({"aceite_codigo_canais":
                       "WhatsApp +55 (48) 99733-7781: aceito pelo provedor"})
        acesso = self.env["gz.clinica.paciente.acesso"].sudo().create({
            "paciente_id": titular.id, "token": "n1a-evidencia-" + "x" * 32,
            "validade": fields.Datetime.now() + timedelta(days=1),
            "codigo_canais": "e-mail rogerio.lemos@gmail.com: aceito pelo servidor de e-mail"})
        for quem in (self.gestor, self.recepcao):
            with self.subTest(quem=quem.login):
                self.assertTrue(vinculo.with_user(quem).read(["numero_identificacao"]))
                with self.assertRaises(AccessError):
                    vinculo.with_user(quem).read(["aceite_codigo_canais"])
                with self.assertRaises(AccessError):
                    acesso.with_user(quem).read(["codigo_canais"])
        self.assertIn("99733-7781", vinculo.aceite_codigo_canais)
        self.assertIn("rogerio.lemos", acesso.codigo_canais)

    def test_gestor_de_outra_unidade_nao_ve(self):
        """A regra multiempresa: o gestor de outra unidade não vê a troca (nem pela busca, nem
        pela leitura); o da unidade vê."""
        outra = self.env["res.company"].create({"name": "Unidade Outra (N1a)"})
        gestor_outra = new_test_user(
            self.env, login="gestor_outra_n1a", groups="base.group_user,gz_clinica.group_gestor",
            company_id=outra.id, company_ids=[outra.id])
        titular = self._titular()
        troca = self._trocar(titular, como="aprovacao", prova=self._prova())
        Troca = self.env["gz.clinica.contato.troca"]
        self.assertFalse(Troca.with_user(gestor_outra).search([("id", "=", troca.id)]))
        with self.assertRaises(AccessError):
            troca.with_user(gestor_outra).read(["name"])
        self.assertEqual(Troca.with_user(self.gestor).search([("id", "=", troca.id)]), troca)

    def test_registro_imutavel(self):
        """write/unlink/create recusados mesmo em `sudo` e para o administrador; a marca do
        cliente (`True`) não vale; o que caiu e o aviso gravam uma vez só (mesmo quando não caiu
        nada); o expurgo de 5 anos limpa só o contato guardado (o anterior E o novo)."""
        titular = self._titular()
        troca = self._trocar(titular, como="aprovacao", prova=self._prova())
        Troca = self.env["gz.clinica.contato.troca"]
        # o que caiu é gravado (nunca vazio). Só as linhas do PRÓPRIO núcleo: os módulos
        # instalados acrescentam as deles (a adesão: "TADES/…: o envio vai ao contato novo")
        self.assertTrue(troca.revogados)
        for linha in ("código do aceite", "sessões abertas no portal", "link de redefinição",
                      "código do app", "sessões do app"):
            self.assertNotIn(linha, troca.revogados, "nada do núcleo estava aberto")
        with self.assertRaisesRegex(UserError, "não se altera"):
            troca.sudo().with_context(gz_contato_troca=marca_do_servidor()).write(
                {"revogados": "outra coisa"})
        for registro in (troca, troca.sudo(), troca.sudo().with_context(gz_contato_troca=True)):
            with self.subTest(registro=registro.env.context), \
                    self.assertRaisesRegex(UserError, "não se altera"):
                registro.write({"novo_telefone": "+55 48 90000-0000"})
        with self.assertRaisesRegex(UserError, "não se apaga"):
            troca.sudo().unlink()
        with self.assertRaisesRegex(UserError, "nasce só"):
            Troca.sudo().create({"partner_id": titular.id, "company_id": self.unidade.id,
                                 "como": "presente", "autor_id": self.env.uid})
        from odoo.addons.gz_clinica.models.gz_marcas import MARCA
        with self.assertRaisesRegex(UserError, "não se altera"):
            troca.sudo().with_context(gz_contato_troca=MARCA).write({"novo_email": "x@x.com"})
        with self.assertRaisesRegex(UserError, "prazo de guarda"):
            troca.sudo().with_context(gz_expurgo_retencao=MARCA).write(
                {"antigo_telefone": False})
        Troca._gz_cron_expurgar()
        self.assertEqual(troca.antigo_telefone, CELULAR_ANTIGO)
        with freeze_time(fields.Datetime.now() + timedelta(days=365 * 5 + 2)):
            with self.assertRaisesRegex(UserError, "só limpa o contato guardado"):
                troca.sudo().with_context(gz_expurgo_retencao=MARCA).write({"prova": False})
            self.assertGreaterEqual(Troca._gz_cron_expurgar(), 1)
        self.assertFalse(troca.antigo_telefone)
        self.assertFalse(troca.novo_telefone, "o novo também: é o anterior da troca seguinte")
        self.assertEqual((troca.estado, troca.trocou_celular), ("confirmada", True))


@tagged("post_install", "-at_install", "gz_0811_n1a")
class TestContatoRevogacao(_BaseEnvio):

    def test_revoga_o_que_e_do_nucleo(self):
        """Depois da troca: o código do aceite pendente, as sessões do portal (a chave do token de
        sessão gira e os aparelhos são revogados) e o link de redefinição de senha caem."""
        titular = self._titular()
        vinculo = self.env["gz.clinica.paciente.convenio"].sudo().search(
            [("paciente_id", "=", titular.id)])
        vinculo.write({"aceite_codigo_hash": "abc", "aceite_codigo_validade":
                       fields.Datetime.now() + timedelta(minutes=30)})
        usuario = self.env["res.users"].with_context(no_reset_password=True).create({
            "login": "rogerio.revoga.n1a", "partner_id": titular.id,
            "group_ids": [(6, 0, [self.env.ref("base.group_portal").id])]})
        agora = fields.Datetime.now()
        aparelho = self.env["res.device.log"].sudo().create({
            "session_identifier": "n1a_sessao_antiga_" + "0" * 24, "user_id": usuario.id,
            "platform": "android", "browser": "chrome", "ip_address": "127.0.0.1",
            "first_activity": agora, "last_activity": agora, "revoked": False})
        titular.sudo().signup_prepare(signup_type="reset")
        token_antes = usuario._compute_session_token("sid-antigo")
        troca = self._trocar(titular, como="aprovacao", prova=self._prova())
        self.assertFalse(vinculo.aceite_codigo_hash)
        self.assertFalse(vinculo.aceite_codigo_validade)
        self.assertTrue(aparelho.revoked)
        self.assertNotEqual(usuario._compute_session_token("sid-antigo"), token_antes)
        self.assertFalse(titular.sudo().signup_type)
        self.assertIn("código do aceite do contrato", troca.revogados)
        self.assertIn("sessões abertas no portal", troca.revogados)
        self.assertIn("link de redefinição de senha", troca.revogados)

    def test_espera_de_7_dias(self):
        """Na espera: o cancelamento e o acesso pedidos à distância recusam (texto sem
        "carência"; a equipe lê o K1, "Até dd/mm", o último dia de espera); o "Esqueci a senha" de
        fora também (o A7, "A partir de dd/mm"). A EQUIPE no backend — "Redefinir senha", dar o
        acesso ao portal, reenviar o convite — libera (conselho V3, BUG-03: a regra é "à
        distância"). A exclusão, a troca de UC e a nova troca não esperam mais. A espera acaba no
        fim do 7º dia, na hora da unidade: o último segundo dele ainda espera."""
        titular = self._titular()
        sem_acesso = self._titular(nome="Cristiane Convite", phone="+55 48 98888-4444",
                                   email="cristiane.convite@gmail.com")
        usuario = self.env["res.users"].with_context(no_reset_password=True).create({
            "login": "rogerio.espera.n1a", "partner_id": titular.id,
            "group_ids": [(6, 0, [self.env.ref("base.group_portal").id])]})
        agora = fields.Datetime.now()
        with freeze_time(agora):
            self._trocar(titular, como="aprovacao", prova=self._prova())
            self._trocar(sem_acesso, celular="48999170000", como="aprovacao",
                         prova=self._prova(celular="48999170000"))
            ate = titular._gz_contato_carencia_ate()
            self.assertTrue(ate)
            fuso = self.unidade._gz_fuso()
            livre = pytz.UTC.localize(ate).astimezone(fuso)
            ultimo_dia = (livre - timedelta(seconds=1)).strftime("%d/%m")
            # a API para as telas (N2a, R-SEG, R-FAM): os DIAS, no fuso da unidade
            hoje = pytz.UTC.localize(agora).astimezone(fuso).date()
            self.assertEqual(titular._gz_contato_espera_dias(),
                             {"ultimo_dia": hoje + timedelta(days=7),
                              "dia_livre": hoje + timedelta(days=8)})
            for acao in ("cancelar", "acesso"):
                with self.subTest(acao=acao), self.assertRaises(UserError) as erro:
                    titular._gz_contato_conferir_carencia(acao)
                self.assertNotIn("carência", str(erro.exception).lower())
                self.assertIn("Até %s, " % ultimo_dia, str(erro.exception))
                self.assertIn("só aqui no balcão", str(erro.exception))
            for acao in ("excluir", "trocar_uc", "trocar_contato"):
                with self.subTest(sem_espera=acao), self.assertRaises(ValueError):
                    titular._gz_contato_conferir_carencia(acao)
            # "Esqueci a senha" (a página roda como o usuário público): o A7
            publico = self.env.ref("base.public_user")
            with self.assertRaises(UserError) as erro:
                usuario.with_user(publico).sudo()._action_reset_password()
            self.assertIn("Por segurança, isto agora é na recepção", str(erro.exception))
            self.assertIn("A partir de %s" % livre.strftime("%d/%m"), str(erro.exception))
            # a equipe no backend (BUG-03): "Redefinir senha", reenviar o convite e dar o acesso
            # ao portal passam — quem está no balcão é a pessoa
            interno = new_test_user(self.env, login="interno_espera_n1a",
                                    groups="base.group_user,base.group_partner_manager")
            self.assertTrue(usuario.with_user(interno).sudo()._action_reset_password())
            assistente = self.env["portal.wizard"].create(
                {"partner_ids": [(6, 0, [titular.id, sem_acesso.id])]})
            linhas = {linha.partner_id: linha for linha in assistente.user_ids}
            self.assertTrue(linhas[titular].is_portal)
            linhas[titular].action_invite_again()
            linhas[sem_acesso].action_grant_access()
            self.assertTrue(sem_acesso.with_context(active_test=False).user_ids,
                            "o acesso ao portal foi dado na espera, pela equipe")
        with freeze_time(ate - timedelta(seconds=1)):
            self.assertEqual(titular._gz_contato_carencia_ate(), ate,
                             "o último segundo do 7º dia ainda espera")
        with freeze_time(ate):
            self.assertFalse(titular._gz_contato_carencia_ate())
            self.assertFalse(titular._gz_contato_espera_dias())
            self.assertTrue(titular._gz_contato_conferir_carencia("cancelar"))
            self.assertTrue(usuario._action_reset_password())
        with self.assertRaises(ValueError):
            titular._gz_contato_conferir_carencia("outra")


@tagged("post_install", "-at_install", "gz_0811_n1a")
class TestContatoCompartilhado(_BaseEnvio):

    def test_celular_de_usuario_e_compartilhado(self):
        """Q3: celular de outro paciente → aceito com aviso (no registro); de alguém da equipe →
        recusado, também com `self` vazio (o site e o balcão antes de existir a pessoa)."""
        self.recepcao.partner_id.phone = "+55 48 99555-0000"
        self.recepcao.partner_id.email = "recep.n1a@convsul.com.br"
        titular = self._titular()
        outra = self._titular(nome="Cristiane Lemos", phone="+55 48 99917-4950",
                              email="cristiane@gmail.com")
        Partner = self.env["res.partner"]
        with self.assertRaisesRegex(UserError, "é de alguém da equipe"):
            self._trocar(titular, celular="48995550000")
        with self.assertRaisesRegex(UserError, "é de alguém da equipe"):
            Partner._gz_celular_conferir("(48) 99555-0000")
        with self.assertRaisesRegex(UserError, "usuário do sistema"):
            Partner._gz_email_conferir("recep.n1a@convsul.com.br")
        with self.assertRaisesRegex(UserError, "usuário do sistema"):
            self._trocar(titular, celular=None, email="recep.n1a@convsul.com.br")
        self.assertIn("Cristiane", Partner._gz_celular_conferir("48999174950"))
        self.assertTrue(Partner._gz_email_conferir("livre.n1a@gmail.com"))
        self.assertEqual(Partner._gz_celular_conferir("48999170001"), "")
        troca = self._trocar(titular)
        self.assertIn("também é usado por Cristiane", troca.compartilhado)
        self.assertEqual(outra._gz_celular_conferir("48999174950"), "",
                         "o próprio número não é aviso")
        with self.assertRaises(ValueError):
            (titular | outra)._gz_celular_conferir("48999174950")

    def test_email_da_equipe_por_igualdade_exata(self):
        """O e-mail de usuário do sistema é achado por igualdade (sem caixa e sem espaço nas
        pontas), nunca por `ilike`: "_" e "%" do e-mail DIGITADO não são curinga ("joao_silva@"
        casava com o "joaoxsilva@" da equipe; "%@convsul.com.br", com toda a equipe). E a
        validação de e-mail do módulo é uma só."""
        new_test_user(self.env, login="joaoxsilva.n1a@convsul.com.br",
                      groups="base.group_user")
        Partner = self.env["res.partner"]
        self.assertTrue(Partner._gz_email_conferir("joao_silva.n1a@convsul.com.br"))
        self.assertTrue(Partner._gz_email_conferir("%@convsul.com.br"))
        with self.assertRaisesRegex(UserError, "usuário do sistema"):
            Partner._gz_email_conferir(" JOAOXSILVA.n1a@Convsul.com.br ")
        from odoo.addons.gz_clinica.models import codigo_dois_canais, contato
        self.assertIs(codigo_dois_canais.email_valido, contato.email_valido)


@tagged("post_install", "-at_install", "gz_0811_n1a")
class TestContatoBackend(_BaseEnvio):

    def test_assistente_do_gestor_em_duas_etapas(self):
        titular = self._titular()
        acao = titular.with_user(self.gestor).action_gz_atualizar_contato()
        assistente = self.env["gz.clinica.contato.wizard"].with_user(self.gestor).with_context(
            acao["context"]).create({})
        self.assertIn("Celular (48) 99733-7781", assistente.contato_atual)
        assistente.write({"celular_novo": "(48) 99917-4950", "documento_conferido": True})
        assistente.action_enviar()
        self.assertEqual(assistente.etapa, "esperando")
        self.assertIn("Esperando a confirmação…", assistente.mensagem)
        self.assertEqual(assistente.troca_id.origem, "Odoo")
        self.assertEqual(assistente.troca_id.autor_id, self.gestor)
        assistente.action_ver()
        self.assertEqual(assistente.etapa, "esperando")
        self._confirmar(assistente.troca_id)
        assistente.action_ver()
        self.assertEqual(assistente.etapa, "pronto")
        self.assertIn("Pronto. O contato de Rogério foi atualizado.", assistente.mensagem)
        self.assertIn("Celular agora: (48) 99917-4950.", assistente.mensagem)

    def test_so_gestor_abre_o_assistente(self):
        titular = self._titular()
        with self.assertRaises(AccessError):
            titular.with_user(self.recepcao).action_gz_atualizar_contato()
        with self.assertRaises(AccessError):
            self.env["gz.clinica.contato.wizard"].with_user(self.recepcao).create(
                {"partner_id": titular.id})

    def test_ficha_do_contato(self):
        """phone/email só leitura para o protegido; o botão é do gestor; a aba do registro."""
        vista = self.env["res.partner"].with_user(self.gestor).get_views(
            [(False, "form")])["views"]["form"]["arch"]
        self.assertIn('name="action_gz_atualizar_contato"', vista)
        self.assertRegex(vista, r'name="phone"[^>]*readonly="gz_contato_protegido"'
                         r'|readonly="gz_contato_protegido"[^>]*name="phone"')
        self.assertIn('name="gz_contato_troca_ids"', vista)
        vista_recepcao = self.env["res.partner"].with_user(self.recepcao).get_views(
            [(False, "form")])["views"]["form"]["arch"]
        self.assertNotIn('name="action_gz_atualizar_contato"', vista_recepcao)
        self.assertNotIn('name="gz_contato_troca_ids"', vista_recepcao)


@tagged("post_install", "-at_install", "gz_0811_n1a", "gz_v4_nucleo")
class TestContatoV4(_BaseEnvio):
    """Conselho V3, lote V4-NUCLEO: BUG-02 (o gestor tira o celular), BUG-04 (o funcionário que é
    titular), BUG-06 (o texto da trava) e BUG-07 (a unidade da troca no backend)."""

    def _assistente(self, titular, usuario=None):
        usuario = usuario or self.gestor
        acao = titular.with_user(usuario).action_gz_atualizar_contato()
        return self.env["gz.clinica.contato.wizard"].with_user(usuario).with_context(
            acao["context"]).create({})

    def test_gestor_tira_o_celular_que_nao_e_mais_da_pessoa(self):
        """BUG-02: pelo "Atualizar contato" do backend, o gestor tira o celular de um titular, com
        motivo, sem código: o cadastro fica sem celular (a régua de lembretes lê `phone`), o
        registro imutável guarda quem, quando e por quê (`como="gestor"`), sem espera de 7 dias,
        sem aviso ao número tirado e sem contar nos 90 dias. A recepção não tira; sem motivo, não."""
        titular = self._titular()
        with self.assertRaises(AccessError):
            titular.sudo()._gz_tirar_celular(self.recepcao, self.unidade, "não é mais dele")
        with self.assertRaisesRegex(UserError, "Escreva o motivo"):
            titular.sudo()._gz_tirar_celular(self.gestor, self.unidade, "   ")
        assistente = self._assistente(titular)
        assistente.write({"modo": "tirar",
                          "motivo": "O número agora é de outra pessoa (ligou reclamando)."})
        assistente.action_tirar()
        self.assertEqual(assistente.etapa, "pronto")
        self.assertIn("O celular de Rogério saiu do cadastro", assistente.mensagem)
        self.assertFalse(titular.phone)
        self.assertEqual(titular.email, EMAIL_ANTIGO, "o e-mail não muda")
        troca = assistente.troca_id.sudo()
        self.assertEqual((troca.estado, troca.como, troca.autor_id),
                         ("confirmada", "gestor", self.gestor))
        self.assertFalse(troca.carencia_ate, "tirar o celular não abre a espera")
        self.assertFalse(titular._gz_contato_carencia_ate())
        self.assertIn("ligou reclamando", troca.prova)
        self.assertEqual(troca.antigo_telefone, CELULAR_ANTIGO, "o anterior, só o administrador")
        self.assertIn("Sem aviso", troca.aviso_antigo)
        self.assertFalse(self.whatsapps, "nada vai ao número tirado")
        nota = titular.message_ids.filtered(lambda m: "Celular tirado do cadastro" in m.body)
        self.assertTrue(nota)
        self.assertNotIn("99733", "".join(nota.mapped("body")))
        self.assertFalse(titular._gz_contato_trocas_recentes(), "não conta nos 90 dias")
        # dias depois, a pessoa volta com o celular novo: a recepção troca, com código, sem o
        # gestor (o dono recusou o A7 do levantamento de 11/11/2026)
        with freeze_time(fields.Datetime.now() + timedelta(days=3)):
            troca = self._trocar(titular)
            self._confirmar(troca)
        self.assertEqual(titular.phone, "+55 48 99917-4950")

    def test_gestor_registra_titular_so_com_fixo(self):
        """BUG-02: o idoso que só tem fixo — o fixo fica no lugar do celular, sem código; celular
        digitado no campo do fixo e número errado são recusados."""
        titular = self._titular()
        Pessoa = titular.sudo()
        with self.assertRaisesRegex(UserError, "Este número é celular"):
            Pessoa._gz_tirar_celular(self.gestor, self.unidade, "só tem fixo", fixo=CELULAR_NOVO)
        with self.assertRaisesRegex(UserError, "Confira o telefone fixo"):
            Pessoa._gz_tirar_celular(self.gestor, self.unidade, "só tem fixo", fixo="3433-12")
        troca = Pessoa._gz_tirar_celular(self.gestor, self.unidade, "Só tem telefone fixo.",
                                         fixo="(48) 3433-1234")
        self.assertEqual(titular.phone, "+55 48 3433-1234")
        self.assertEqual(troca.sudo().novo_telefone, "+55 48 3433-1234")
        self.assertTrue(titular.message_ids.filtered(
            lambda m: "Celular trocado por telefone fixo" in m.body))
        # o fixo continua protegido pela trava
        with self.assertRaisesRegex(UserError, "Atualizar contato"):
            titular.write({"phone": "+55 48 3433-9999"})

    def test_funcionario_titular_registra_o_proprio_contato(self):
        """BUG-04: o funcionário que é titular tem o contato do usuário e o cadastro de paciente
        separados — com o MESMO CPF, o celular e o e-mail do usuário dele são dele. O de outro
        funcionário (outro CPF) continua recusado."""
        funcionario = new_test_user(self.env, login="func.titular.n1a@convsul.com.br",
                                    groups="base.group_user,gz_clinica.group_recepcao")
        funcionario.partner_id.write({"phone": "+55 48 99555-1111", "vat": "390.533.447-05",
                                      "email": "func.titular.n1a@convsul.com.br"})
        titular = self._titular(nome="Funcionária Titular", vat="390.533.447-05")
        self.assertEqual(titular._gz_celular_conferir("48995551111"), "")
        self.assertTrue(titular._gz_email_conferir("func.titular.n1a@convsul.com.br"))
        troca = self._trocar(titular, celular="48995551111",
                             email="func.titular.n1a@convsul.com.br")
        self.assertEqual(troca.estado, "aguardando")
        outra = self._titular(nome="Outra Titular", phone="+55 48 98888-7777",
                              email="outra.titular.n1a@gmail.com", vat="111.444.777-35")
        with self.assertRaisesRegex(UserError, "é de alguém da equipe"):
            self._trocar(outra, celular="48995551111")
        with self.assertRaisesRegex(UserError, "usuário do sistema"):
            self._trocar(outra, celular=None, email="func.titular.n1a@convsul.com.br")

    def test_texto_da_trava_aponta_o_gestor_e_a_area(self):
        """BUG-06: a recepcionista do backend não tem o botão — o texto diz que é do gestor, ou
        da ficha da Gestão de Contratos."""
        titular = self._titular()
        with self.assertRaisesRegex(UserError, r"\(gestor\) — ou na ficha da Gestão de Contratos"):
            titular.write({"phone": "+55 48 99917-4950"})

    def test_backend_registra_a_unidade_do_titular(self):
        """BUG-07: o "Atualizar contato" do backend grava a unidade do vínculo de titular ativo
        (a filial que atende o convênio), não a empresa ativa no seletor de quem opera."""
        filial = self.env["res.company"].create({"name": "Filial do Titular N1a"})
        self.convenio.convenio_company_id = filial
        self.gestor.write({"company_ids": [(4, filial.id)]})
        titular = self._titular()
        self.assertEqual(self.gestor.company_id, self.unidade)
        assistente = self._assistente(titular)
        assistente.write({"celular_novo": "(48) 99917-4950", "documento_conferido": True})
        assistente.action_enviar()
        self.assertEqual(assistente.troca_id.sudo().company_id, filial)
        avulso = self._gz_paciente("Sem Vínculo N1a")
        self.assertEqual(avulso._gz_contato_unidade_do_titular(), self.env.company,
                         "sem vínculo de titular: a empresa ativa")

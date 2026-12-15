# -*- coding: utf-8 -*-
"""Obra 0811, lote N1a (PLANO §3.3): falecimento informado e confirmado, "pode receber mensagem" e
o CPF completado (Q5).

O4: o balcão suspende na hora, o gestor confirma em até 5 dias úteis; sem confirmação, as mensagens
voltam e fica registrado. Por PESSOA (Q-B2): o cônjuge com o mesmo celular continua recebendo.
"""
import base64
from datetime import date, timedelta
from unittest.mock import patch

from freezegun import freeze_time

from odoo import fields
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged
from odoo.tests.common import new_test_user
from odoo.tools import mute_logger

from .comum import GzClinicaTestCase, marca_do_servidor

FOTO = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 64)


class _BaseEventos(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.unidade = cls.env.company
        cls.gestor = new_test_user(
            cls.env, login="gestor_eventos_n1a", groups="base.group_user,gz_clinica.group_gestor",
            company_id=cls.unidade.id, company_ids=[cls.unidade.id])
        cls.recepcao = new_test_user(
            cls.env, login="recep_eventos_n1a", groups="base.group_user,gz_clinica.group_recepcao",
            company_id=cls.unidade.id, company_ids=[cls.unidade.id])

    def _tarefas(self, pessoa, resumo):
        return pessoa.activity_ids.filtered(lambda a: a.summary == resumo)


@tagged("post_install", "-at_install", "gz_0811_n1a")
class TestFalecimento(_BaseEventos):

    def test_registrar_suspende_sem_confirmar(self):
        """O balcão registra: as mensagens da PESSOA param na hora, `falecido` não muda, o gestor
        recebe "Confirmar falecimento" com prazo de 5 dias úteis; o cônjuge com o mesmo celular
        continua recebendo."""
        pessoa = self._gz_paciente("Rogério Falecido", phone="+55 48 99733-7781")
        conjuge = self._gz_paciente("Cristiane Viva", phone="+55 48 99733-7781")
        self.assertTrue(pessoa._gz_recebe_mensagens())
        hoje = date(2026, 11, 9)   # segunda-feira
        with freeze_time("2026-11-09 15:00:00"), patch(
                "odoo.addons.gz_clinica.models.codigo_dois_canais.whatsapp_direto") as wa:
            resultado = pessoa._gz_registrar_falecimento(
                hoje - timedelta(days=1), self.recepcao, self.unidade, certidao=FOTO,
                nota="<b>Filha</b> trouxe a certidão")
            with self.assertRaisesRegex(UserError, "depois de hoje"):
                conjuge._gz_registrar_falecimento(hoje + timedelta(days=1), self.recepcao,
                                                  self.unidade)
        wa.assert_not_called()
        self.assertFalse(pessoa._gz_recebe_mensagens())
        self.assertTrue(conjuge._gz_recebe_mensagens())
        self.assertFalse(pessoa.falecido)
        self.assertEqual(pessoa.gz_falecimento_informado, hoje - timedelta(days=1))
        self.assertEqual(pessoa.gz_msg_suspensa_por_id, self.recepcao)
        self.assertTrue(pessoa.gz_falecimento_certidao_id)
        self.assertEqual(resultado["prazo"], date(2026, 11, 16), "5 dias úteis depois")
        tarefas = self._tarefas(pessoa, "Confirmar falecimento")
        self.assertIn(self.gestor, tarefas.user_id)
        self.assertNotIn(self.recepcao, tarefas.user_id)
        self.assertEqual(set(tarefas.mapped("date_deadline")), {resultado["prazo"]})
        self.assertIn("&lt;b&gt;Filha&lt;/b&gt;", tarefas[0].note, "a frase vai escapada")

    def test_confirmar_so_gestor(self):
        pessoa = self._gz_paciente("Pessoa Confirmar")
        data = date(2026, 11, 2)
        pessoa._gz_registrar_falecimento(data, self.recepcao, self.unidade)
        with self.assertRaises(AccessError):
            pessoa.with_user(self.recepcao).action_gz_confirmar_falecimento()
        pessoa.with_user(self.gestor).action_gz_confirmar_falecimento()
        self.assertTrue(pessoa.falecido)
        self.assertEqual(pessoa.data_falecimento, data)
        self.assertFalse(self._tarefas(pessoa, "Confirmar falecimento"),
                         "as tarefas se fecham na confirmação")
        self.assertFalse(pessoa._gz_recebe_mensagens())

    def test_sem_confirmacao_as_mensagens_voltam(self):
        """O4: passado o prazo de 5 dias úteis sem confirmação, a rotina devolve as mensagens,
        registra no contato e dá a tarefa ao gestor."""
        pessoa = self._gz_paciente("Pessoa Sem Confirmar")
        segunda = fields.Datetime.to_datetime("2026-11-09 15:00:00")
        with freeze_time(segunda):
            pessoa._gz_registrar_falecimento(date(2026, 11, 8), self.recepcao, self.unidade)
        Partner = self.env["res.partner"]
        with freeze_time(segunda + timedelta(days=7)):   # segunda seguinte: dentro do prazo
            Partner._gz_cron_falecimento_sem_confirmacao()
        self.assertFalse(pessoa._gz_recebe_mensagens())
        with freeze_time(segunda + timedelta(days=8)):   # terça: o prazo (5 úteis) venceu
            Partner._gz_cron_falecimento_sem_confirmacao()
        self.assertTrue(pessoa._gz_recebe_mensagens())
        self.assertFalse(pessoa.falecido)
        self.assertTrue(self._tarefas(pessoa, "Falecimento não confirmado: as mensagens voltaram"))
        self.assertFalse(self._tarefas(pessoa, "Confirmar falecimento"),
                         "as \"Confirmar falecimento\" vencidas se fecham: vale a tarefa nova")
        self.assertTrue(pessoa.message_ids.filtered(lambda m: "não foi confirmado" in m.body))

    def test_com_certidao_as_mensagens_nao_voltam_sozinhas(self):
        """Conselho V3, ENG-01 (decisão Q8): com a certidão anexada, a rotina dos 5 dias úteis NÃO
        devolve as mensagens — a família não recebe lembrete nem cobrança em nome de quem faleceu
        só porque o gestor não clicou numa semana corrida. A tarefa diz que só o gestor desfaz; o
        "Não é falecimento" do gestor devolve."""
        pessoa = self._gz_paciente("Pessoa Com Certidão")
        segunda = fields.Datetime.to_datetime("2026-11-09 15:00:00")
        with freeze_time(segunda):
            pessoa._gz_registrar_falecimento(date(2026, 11, 8), self.recepcao, self.unidade,
                                             certidao=FOTO)
        [tarefa] = self._tarefas(pessoa, "Confirmar falecimento").filtered(
            lambda t: t.user_id == self.gestor)
        self.assertIn("só voltam se você usar", tarefa.note)
        self.assertNotIn("as mensagens voltam.", tarefa.note)
        with freeze_time(segunda + timedelta(days=30)):
            self.assertEqual(self.env["res.partner"]._gz_cron_falecimento_sem_confirmacao(), 0)
        self.assertFalse(pessoa._gz_recebe_mensagens(), "com a certidão, nada volta sozinho")
        self.assertTrue(pessoa.gz_msg_suspensa_em)
        self.assertFalse(self._tarefas(pessoa, "Falecimento não confirmado: as mensagens voltaram"))
        pessoa.with_user(self.gestor).action_gz_falecimento_nao_confirmado()
        self.assertTrue(pessoa._gz_recebe_mensagens(), "só o gestor desfaz")

    def test_rotina_perto_da_meia_noite_utc(self):
        """O prazo e a rotina contam pelo dia LOCAL da unidade, não pelo dia UTC: registrado às
        23h30 de domingo em São Paulo (segunda 02h30 UTC), o prazo é a sexta (5 úteis depois de
        domingo); às 23h30 da sexta ainda não volta; à 0h30 do sábado, volta."""
        self.unidade.partner_id.tz = "America/Sao_Paulo"
        pessoa = self._gz_paciente("Pessoa Meia-Noite")
        with freeze_time("2026-11-09 02:30:00"):
            resultado = pessoa._gz_registrar_falecimento(date(2026, 11, 7), self.recepcao,
                                                         self.unidade)
        self.assertEqual(resultado["prazo"], date(2026, 11, 13))
        Partner = self.env["res.partner"]
        with freeze_time("2026-11-14 02:30:00"):   # sexta 23h30 local; sábado no UTC
            Partner._gz_cron_falecimento_sem_confirmacao()
        self.assertFalse(pessoa._gz_recebe_mensagens(), "ainda é o último dia do prazo")
        with freeze_time("2026-11-14 03:30:00"):   # sábado 0h30 local
            Partner._gz_cron_falecimento_sem_confirmacao()
        self.assertTrue(pessoa._gz_recebe_mensagens())

    def test_novo_registro_sem_confirmacao_e_do_gestor(self):
        """Registrar de novo recomeçaria o prazo (e calaria a pessoa outra vez): enquanto há um
        falecimento informado sem confirmação — esperando o gestor, ou depois que as mensagens
        voltaram sozinhas —, um novo registro só pelo gestor."""
        pessoa = self._gz_paciente("Pessoa Registrada Duas Vezes")
        segunda = fields.Datetime.to_datetime("2026-11-09 15:00:00")
        with freeze_time(segunda):
            pessoa._gz_registrar_falecimento(date(2026, 11, 8), self.recepcao, self.unidade)
            with self.assertRaisesRegex(UserError, "só pelo gestor"):
                pessoa._gz_registrar_falecimento(date(2026, 11, 8), self.recepcao, self.unidade)
        with freeze_time(segunda + timedelta(days=8)):
            self.env["res.partner"]._gz_cron_falecimento_sem_confirmacao()
            self.assertTrue(pessoa._gz_recebe_mensagens())
            with self.assertRaisesRegex(UserError, "só pelo gestor"):
                pessoa._gz_registrar_falecimento(date(2026, 11, 8), self.recepcao, self.unidade)
            self.assertTrue(pessoa._gz_recebe_mensagens())
            pessoa._gz_registrar_falecimento(date(2026, 11, 8), self.gestor, self.unidade)
        self.assertFalse(pessoa._gz_recebe_mensagens())

    def test_falecido_so_pelos_botoes_do_gestor(self):
        """SEG-10: `falecido` e `data_falecimento` não se gravam por fora — nem em `sudo`, nem com a
        marca forjada, nem na criação, nem por `default_*` —; gravar o mesmo valor passa (a
        importação com a coluna em branco). O botão do gestor marca; o "Desfazer" desmarca (e as
        mensagens voltam). Na ficha, os dois campos são só leitura."""
        pessoa = self._gz_paciente("Pessoa Caixinha")
        for valores in ({"falecido": True}, {"data_falecimento": "2026-11-01"},
                        {"falecido": True, "data_falecimento": "2026-11-01"}):
            for registro in (pessoa, pessoa.sudo(), pessoa.sudo().with_context(
                    gz_falecimento=True)):
                with self.subTest(valores=valores, contexto=registro.env.context), \
                        self.assertRaisesRegex(UserError, "só é confirmado \\(ou desfeito\\)"):
                    registro.write(valores)
        Partner = self.env["res.partner"]
        with self.assertRaisesRegex(UserError, "só é confirmado"):
            Partner.create({"name": "Nasce falecida", "falecido": True})
        with self.assertRaisesRegex(UserError, "só é confirmado"):
            Partner.with_context(default_falecido=True).create({"name": "Nasce falecida 2"})
        pessoa.write({"falecido": False, "data_falecimento": False})
        self.assertFalse(pessoa.falecido)
        pessoa._gz_registrar_falecimento(date(2026, 11, 2), self.recepcao, self.unidade)
        pessoa.with_user(self.gestor).action_gz_confirmar_falecimento()
        self.assertEqual((pessoa.falecido, pessoa.data_falecimento), (True, date(2026, 11, 2)))
        self.assertFalse(pessoa.copy().falecido, "duplicar o contato não duplica o falecimento")
        with self.assertRaisesRegex(UserError, "só é confirmado"):
            pessoa.sudo().write({"falecido": False})
        with self.assertRaises(AccessError):
            pessoa.with_user(self.recepcao).action_gz_falecimento_nao_confirmado()
        pessoa.with_user(self.gestor).action_gz_falecimento_nao_confirmado()
        self.assertEqual((pessoa.falecido, pessoa.data_falecimento), (False, False))
        self.assertTrue(pessoa._gz_recebe_mensagens())
        self.assertTrue(pessoa.message_ids.filtered(lambda m: "DESFEITO" in m.body))
        campos = Partner.with_user(self.recepcao).fields_get(["falecido", "data_falecimento"],
                                                             attributes=["readonly"])
        self.assertTrue(campos["falecido"]["readonly"])
        self.assertTrue(campos["data_falecimento"]["readonly"])

    def test_gestor_nao_confirma(self):
        pessoa = self._gz_paciente("Pessoa Viva")
        pessoa._gz_registrar_falecimento(date(2026, 11, 2), self.recepcao, self.unidade)
        with self.assertRaises(AccessError):
            pessoa.with_user(self.recepcao).action_gz_falecimento_nao_confirmado()
        pessoa.with_user(self.gestor).action_gz_falecimento_nao_confirmado()
        self.assertTrue(pessoa._gz_recebe_mensagens())
        self.assertFalse(pessoa.gz_falecimento_informado)
        self.assertFalse(self._tarefas(pessoa, "Confirmar falecimento"))

    def test_suspensao_so_pelo_servidor(self):
        """A suspensão não se grava por fora (nem em `sudo`, nem com a marca forjada): um registro
        falso calaria um associado vivo (SEG-10)."""
        pessoa = self._gz_paciente("Pessoa Marca")
        for valores in ({"gz_msg_suspensa_em": fields.Datetime.now()},
                        {"gz_falecimento_informado": "2026-11-01"}):
            with self.subTest(valores=valores), self.assertRaisesRegex(UserError, "registro do "
                                                                                   "falecimento"):
                pessoa.sudo().with_context(gz_falecimento=True).write(valores)
        with self.assertRaisesRegex(UserError, "registro do falecimento"):
            self.env["res.partner"].create({"name": "Nasce suspensa",
                                            "gz_msg_suspensa_em": fields.Datetime.now()})
        pessoa._gz_registrar_falecimento(date(2026, 11, 2), self.recepcao, self.unidade)
        with self.assertRaisesRegex(UserError, "registro do falecimento"):
            pessoa.sudo().write({"gz_msg_suspensa_em": False})

    def test_juntar_nao_apaga_o_falecimento(self):
        """"Juntar contatos" não leva campo `copy=False` e apaga as origens: o cadastro com
        falecimento (confirmado ou só informado) não se junta num sem ele — o falecimento sumiria e
        o destino voltaria a receber mensagens. No cadastro do falecimento, a junção segue."""
        Juntar = self.env["base.partner.merge.automatic.wizard"]
        falecida = self._gz_paciente("Maria Falecida", email="maria.falecida.n1a@gmail.com")
        falecida._gz_registrar_falecimento(date(2026, 11, 1), self.recepcao, self.unidade)
        falecida._gz_confirmar_falecimento(self.gestor)
        informada = self._gz_paciente("Joana Informada", email="joana.informada.n1a@gmail.com")
        informada._gz_registrar_falecimento(date(2026, 11, 2), self.recepcao, self.unidade)
        for pessoa in (falecida, informada):
            duplicado = self._gz_paciente("%s (duplicado)" % pessoa.name, email=pessoa.email)
            for quem in (Juntar.with_user(self.recepcao), Juntar):
                with self.subTest(pessoa=pessoa.name, quem=quem.env.user.login), \
                        self.assertRaisesRegex(UserError, "Junte no cadastro do falecimento"):
                    quem._merge([pessoa.id, duplicado.id], dst_partner=duplicado)
            self.assertTrue(pessoa.exists())
            self.assertFalse(pessoa._gz_recebe_mensagens())
            Juntar._merge([pessoa.id, duplicado.id], dst_partner=pessoa)
            self.assertFalse(duplicado.exists())
            self.assertFalse(pessoa._gz_recebe_mensagens())
        self.assertEqual((falecida.falecido, falecida.data_falecimento), (True, date(2026, 11, 1)))
        # confirmado é mais que informado: juntar o confirmado no informado também apagaria
        outra = self._gz_paciente("Outra Informada", email="maria.falecida.n1a@gmail.com")
        outra._gz_registrar_falecimento(date(2026, 11, 2), self.recepcao, self.unidade)
        with self.assertRaisesRegex(UserError, "Junte no cadastro do falecimento"):
            Juntar._merge([falecida.id, outra.id], dst_partner=outra)

    def test_juntar_nao_perde_a_suspensao(self):
        """Suspenso agora é mais que só informado (as mensagens já voltaram — 8a): juntar o
        cadastro suspenso num que só tem o informado antigo perderia a suspensão (`copy=False`), e
        as mensagens voltariam."""
        Juntar = self.env["base.partner.merge.automatic.wizard"]
        segunda = fields.Datetime.to_datetime("2026-11-09 15:00:00")
        antigo = self._gz_paciente("Ana Informada Antes", email="ana.n1a@gmail.com")
        with freeze_time(segunda):
            antigo._gz_registrar_falecimento(date(2026, 11, 8), self.recepcao, self.unidade)
        with freeze_time(segunda + timedelta(days=8)):
            self.env["res.partner"]._gz_cron_falecimento_sem_confirmacao()
            suspensa = self._gz_paciente("Ana Suspensa", email="ana.n1a@gmail.com")
            suspensa._gz_registrar_falecimento(date(2026, 11, 16), self.recepcao, self.unidade)
        self.assertTrue(antigo._gz_recebe_mensagens())
        self.assertFalse(suspensa._gz_recebe_mensagens())
        with self.assertRaisesRegex(UserError, "Junte no cadastro do falecimento"):
            Juntar._merge([suspensa.id, antigo.id], dst_partner=antigo)
        Juntar._merge([suspensa.id, antigo.id], dst_partner=suspensa)
        self.assertFalse(suspensa._gz_recebe_mensagens())

    def test_gestor_registra_e_confirma_pelo_backend(self):
        """Sem a tela do balcão, o gestor marca o falecimento pelo backend: "Registrar
        falecimento" (a data e, se houver, a certidão) registra e confirma de uma vez, com a marca.
        A recepção não; data no futuro, não."""
        pessoa = self._gz_paciente("Pessoa Backend")
        with self.assertRaises(AccessError):
            pessoa.with_user(self.recepcao).action_gz_registrar_falecimento()
        with self.assertRaises(AccessError):
            self.env["gz.clinica.falecimento.wizard"].with_user(self.recepcao).create(
                {"partner_id": pessoa.id, "data_falecimento": date(2026, 11, 1)})
        acao = pessoa.with_user(self.gestor).action_gz_registrar_falecimento()
        Assistente = self.env["gz.clinica.falecimento.wizard"].with_user(self.gestor).with_context(
            acao["context"])
        futuro = Assistente.create({"data_falecimento": fields.Date.today() + timedelta(days=2)})
        with self.assertRaisesRegex(UserError, "depois de hoje"):
            futuro.action_registrar()
        assistente = Assistente.create({"data_falecimento": date(2026, 11, 1), "certidao": FOTO,
                                        "certidao_nome": "certidao.png"})
        assistente.action_registrar()
        self.assertEqual((pessoa.falecido, pessoa.data_falecimento), (True, date(2026, 11, 1)))
        self.assertTrue(pessoa.gz_falecimento_certidao_id)
        self.assertFalse(pessoa._gz_recebe_mensagens())
        self.assertTrue(pessoa.message_ids.filtered(
            lambda m: "registrado e confirmado" in (m.body or "")))
        vista = self.env["res.partner"].with_user(self.gestor).get_views(
            [(False, "form")])["views"]["form"]["arch"]
        self.assertIn('name="action_gz_registrar_falecimento"', vista)


@tagged("post_install", "-at_install", "gz_0811_n1a")
class TestRecebeMensagens(_BaseEventos):

    def test_comunicado_nao_vai_a_quem_nao_recebe(self):
        """O comunicado aos titulares (reajuste) pergunta `_gz_recebe_mensagens` POR PESSOA: o
        falecido (confirmado ou só informado) fica de fora, com o porquê; o vivo recebe."""
        convenio = self.env["res.partner"].create({
            "name": "Coop (comunicado N1a)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0})
        self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano comunicado N1a", "convenio_id": convenio.id,
            "vigencia_inicio": "2020-01-01", "permanencia_meses": 12,
            "multa_modelo": "proporcional"})
        Vinculo = self.env["gz.clinica.paciente.convenio"].with_context(
            gz_termos_desligados=marca_do_servidor())
        Comunicado = self.env["gz.clinica.comunicado"]
        Mail = self.env["mail.mail"]

        def titular(nome, email, **extra):
            pessoa = self._gz_paciente(nome, email=email, **extra)
            return Vinculo.create({"paciente_id": pessoa.id, "convenio_id": convenio.id,
                                   "numero_identificacao": "UC-COM-%s" % pessoa.id})

        def enviar(vinculos, assunto):
            comunicado = Comunicado._gz_criar(assunto, "Olá {nome}", vinculos)
            Comunicado._cron_gz_comunicados()
            return {linha.paciente_id.name: linha for linha in comunicado.destinatario_ids}

        vivo = titular("Titular Vivo", "vivo.n1a@gmail.com")
        falecido = titular("Titular Falecido", "falecido.n1a@gmail.com")
        falecido.paciente_id._gz_confirmar_falecimento(self.gestor, data=date(2026, 11, 1))
        linhas = enviar(vivo | falecido, "Aviso N1a")
        self.assertEqual(linhas["Titular Vivo"].estado, "enviado")
        self.assertEqual(linhas["Titular Falecido"].estado, "sem_contato")
        # o texto do núcleo, ou o neutro da ponte do WhatsApp (que recusa antes, quando instalada)
        self.assertTrue(linhas["Titular Falecido"].erro)
        self.assertTrue(any(t in linhas["Titular Falecido"].erro
                            for t in ("falecimento", "Mensagens suspensas para esta pessoa")),
                        linhas["Titular Falecido"].erro)
        self.assertFalse(Mail.search([("email_to", "=", "falecido.n1a@gmail.com"),
                                      ("subject", "=", "Aviso N1a")]))
        self.assertTrue(Mail.search([("email_to", "=", "vivo.n1a@gmail.com"),
                                     ("subject", "=", "Aviso N1a")]))
        informado = titular("Titular Informado", "informado.n1a@gmail.com")
        informado.paciente_id._gz_registrar_falecimento(date(2026, 11, 2), self.recepcao,
                                                        self.unidade)
        linhas = enviar(informado, "Aviso N1a 2")
        self.assertEqual(linhas["Titular Informado"].estado, "sem_contato")
        self.assertFalse(Mail.search([("email_to", "=", "informado.n1a@gmail.com"),
                                      ("subject", "=", "Aviso N1a 2")]))


@tagged("post_install", "-at_install", "gz_0811_n1a")
class TestCompletarCpf(_BaseEventos):

    def test_completa_o_cpf_vazio_com_foto(self):
        crianca = self._gz_paciente("Pedro Lemos")
        self.assertTrue(crianca._gz_completar_cpf("390.533.447-05", FOTO, self.recepcao,
                                                  self.unidade))
        self.assertEqual(crianca.vat, "390.533.447-05")
        anexo = self.env["ir.attachment"].search([("res_model", "=", "res.partner"),
                                                  ("res_id", "=", crianca.id)])
        self.assertEqual(len(anexo), 1)
        self.assertTrue(crianca.message_ids.filtered(lambda m: "CPF completado" in m.body))

    def test_recusas(self):
        crianca = self._gz_paciente("Ana Lemos")
        self._gz_paciente("Irmão Arquivado", vat="390.533.447-05", active=False)
        casos = [
            (("123.456.789-00", FOTO), "CPF inválido"),
            (("39053344705", FOTO), "já está em outro cadastro"),
            (("111.444.777-35", False), "foto do documento"),
        ]
        for argumentos, texto in casos:
            with self.subTest(argumentos=argumentos[0]), self.assertRaisesRegex(UserError, texto):
                crianca._gz_completar_cpf(*argumentos, self.recepcao, self.unidade)
        with self.assertRaises(UserError) as erro:
            crianca._gz_completar_cpf("39053344705", FOTO, self.recepcao, self.unidade)
        self.assertNotIn("Irmão", str(erro.exception), "não diz de quem é")
        crianca._gz_completar_cpf("111.444.777-35", FOTO, self.recepcao, self.unidade)
        with self.assertRaisesRegex(UserError, "já está preenchido"):
            crianca._gz_completar_cpf("529.982.247-25", FOTO, self.recepcao, self.unidade)

    def test_duas_completacoes_do_mesmo_cpf_ao_mesmo_tempo(self):
        """Duas completações do MESMO CPF em transações simultâneas: a conferência de cada uma não
        enxerga a outra (REPEATABLE READ). Aqui, a conferência "cega" faz o papel da transação
        concorrente: o índice único recusa no banco, com o mesmo texto, e nada muda. (Contatos
        que não são pacientes: na corrida, a conferência dos pacientes — `paciente.py` — é tão cega
        quanto esta; aqui ela enxergaria o primeiro e responderia antes do índice.)"""
        Partner = self.env["res.partner"]
        primeira = Partner.create({"name": "Gêmeo Um"})
        segunda = Partner.create({"name": "Gêmeo Dois"})
        primeira._gz_completar_cpf("529.982.247-25", FOTO, self.recepcao, self.unidade)
        self.assertTrue(primeira.gz_cpf_completado_em)
        with patch.object(type(Partner), "_gz_cpf_em_outro_cadastro", return_value=False), \
                mute_logger("odoo.sql_db"), \
                self.assertRaisesRegex(UserError, "já está em outro cadastro"):
            segunda._gz_completar_cpf("52998224725", FOTO, self.recepcao, self.unidade)
        self.assertFalse(segunda.vat)
        self.assertFalse(segunda.gz_cpf_completado_em)

    def test_anexo_so_solto_ou_deste_contato(self):
        """A foto que veio como `ir.attachment` só vale se está solta (recém-enviada) ou já é deste
        contato: religar o anexo de outro registro o tiraria de lá."""
        crianca = self._gz_paciente("Luiza Lemos")
        outro = self._gz_paciente("Prontuário de Outro")
        Anexo = self.env["ir.attachment"]
        alheio = Anexo.create({"name": "exame.png", "datas": FOTO, "res_model": "res.partner",
                               "res_id": outro.id})
        with self.assertRaisesRegex(UserError, "já pertence a outro registro"):
            crianca._gz_completar_cpf("111.444.777-35", alheio, self.recepcao, self.unidade)
        self.assertEqual((alheio.res_model, alheio.res_id), ("res.partner", outro.id))
        self.assertFalse(crianca.vat)
        solto = Anexo.create({"name": "documento.png", "datas": FOTO})
        crianca._gz_completar_cpf("111.444.777-35", solto, self.recepcao, self.unidade)
        self.assertEqual((solto.res_model, solto.res_id), ("res.partner", crianca.id))

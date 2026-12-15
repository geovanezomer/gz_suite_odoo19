# -*- coding: utf-8 -*-
"""Mensagens do autoatendimento: textos por unidade × momento, rodapé da própria unidade, fila
(gz.clinica.adesao.envio), janela local, repetição e falha → aviso (decisao_admin §3: A5, R2,
rodapé, A8, A19). Dona: AD1M (onda a1).

Cada teste falha contra a fundação a0 (tag `adesao_w0`), em que os computes, a validação, a
fila e a migração eram andaimes vazios:
* o texto da unidade e o rodapé não existiam (`_gz_mensagem_texto`, `_gz_adesao_rodape`);
* o número da recepção caía no de OUTRA unidade (`_gz_adesao_link_suporte`, empresa.py:115);
* qualquer `{variável}` era aceita ao salvar, e a obrigatória podia sumir;
* não havia fila: as mensagens eram apagadas ANTES de enviar e o status do provedor era
  ignorado (edicao.py:189-191, adesao.py:628-629), o link pessoal ficava em claro no pedido;
* a hora saía em UTC para o cron e o usuário público (adesao.py:616).

O WhatsApp é SEMPRE simulado (`patch` de `send_text_safe`, que o código importa dentro da
função). A rotina é chamada direto: `env["gz.clinica.adesao"]._cron_envios()`.
"""
import base64
import importlib.util
import pathlib
import re
from contextlib import contextmanager
from datetime import datetime
from unittest.mock import patch

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import Form, TransactionCase, new_test_user, tagged
from odoo.tests.common import freeze_time
from odoo.tools import mute_logger

from ..models.mensagens import (FINALIDADE_PROCESSO, MOMENTOS, RODAPE_CAPTACAO,
                                RODAPE_PROCESSO)
from .test_adesao import ENVIO, _Base

FUSO = "America/Sao_Paulo"
#: o `source` das mensagens que saem pela fila (as do código legado têm outro)
FONTE = "gz_clinica_adesao_fila"
ENVIAR_TERMO = ("odoo.addons.gz_contratos_clinica.models.termos.GzContratoTermo."
                "_gz_termo_enviar_agora")
MIGRACAO = pathlib.Path(__file__).parents[1] / "migrations" / "19.0.5.8.0" / "post-10-mensagens.py"
LOG_MIGRACAO = "odoo.addons.gz_clinica_adesao.migracao"
LOG_FILA = "odoo.addons.gz_clinica_adesao.models.mensagens"
FOTO = base64.b64encode(
    b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9")
RODAPE_UNIDADE = ("\n\n—\n" + RODAPE_PROCESSO + "\nDocumentos e dúvidas: recepção Convsul Unidade "
                  "Teste, WhatsApp (48) 99111-2222 (seg. a sex., 8h às 18h).")


def _migracao():
    spec = importlib.util.spec_from_file_location("gz_adesao_ad1m_post_10", MIGRACAO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ad1m")
class TestMensagens(TransactionCase, _Base):
    """Testes da tarefa AD1M."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.titular, self.vinculo = self._cenario(self.env)
        self.convenio = self.vinculo.convenio_id
        self.unidade = self.convenio.convenio_company_id
        self.unidade.partner_id.tz = FUSO
        self.unidade.write({"gz_adesao_nome_unidade": "Convsul Unidade Teste",
                            "gz_adesao_whatsapp_recepcao": "48 99111-2222",
                            "gz_adesao_recepcao_horario": "seg. a sex., 8h às 18h"})
        # A vizinha tem TUDO configurado: é o número que nunca pode vazar para a outra.
        self.outra = self.env["res.company"].create({
            "name": "Unidade Vizinha", "phone": "(48) 3535-0000",
            "gz_adesao_whatsapp_recepcao": "48 99333-4444",
            "gz_adesao_whatsapp_suporte": "48 99555-6666"})
        self.outra.partner_id.tz = FUSO
        self.resp = new_test_user(self.env, login="ad1m_resp", groups="base.group_user",
                                  company_id=self.unidade.id,
                                  company_ids=[(6, 0, [self.unidade.id])])
        self.resp.partner_id.phone = "+55 48 98888-1111"
        self.unidade.gz_adesao_responsavel_ids = [(6, 0, self.resp.ids)]
        self.Mensagem = self.env["gz.clinica.adesao.mensagem"].sudo()
        self.Envio = self.env["gz.clinica.adesao.envio"].sudo()
        self.envios = []
        self.respostas = []
        trava = patch(ENVIO, side_effect=self._falso_envio)
        trava.start()
        self.addCleanup(trava.stop)

    # ── auxiliares ──────────────────────────────────────────────────────
    def _falso_envio(self, env, fone, texto, source="generic", finalidade="geral", **_fw1):
        self.envios.append({"fone": fone, "texto": texto, "fonte": source or "",
                            "finalidade": finalidade})
        resposta = self.respostas.pop(0) if self.respostas else "sent"
        if isinstance(resposta, Exception):
            raise resposta
        return {"status": resposta, "phone": fone}

    def _da_fila(self):
        return [e for e in self.envios if e["fonte"].startswith(FONTE)]

    def _rodar(self):
        self.env["gz.clinica.adesao"]._cron_envios()

    def _pedido(self, estado="pendente", tipo="inclusao", company=None, **vals):
        dados = {"titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
                 "convenio_id": self.convenio.id, "company_id": (company or self.unidade).id,
                 "cpf": "52998224725", "tipo": tipo, "estado": estado, "celular": "48999887766"}
        dados.update(vals)
        return self.env["gz.clinica.adesao"].sudo().create(dados)

    def _enviado(self):
        """Pedido enviado pelo caminho da página: código, dependente e termo a assinar."""
        termo = patch(ENVIAR_TERMO, return_value=None)
        termo.start()
        self.addCleanup(termo.stop)
        adesao = self.env["gz.clinica.adesao"].sudo().create({
            "titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
            "convenio_id": self.convenio.id, "cpf": "52998224725",
            "company_id": self.env.company.id})
        adesao._gz_enviar_codigo()
        # O texto padrão põe o código em negrito (*123456*): procura os 6 dígitos soltos.
        codigo = re.search(r"(?<!\d)(\d{6})(?!\d)", self.envios[-1]["texto"]).group(1)
        adesao._gz_conferir_codigo(codigo)
        adesao._gz_incluir([{"nome": "Ana Souza Lima", "data_nascimento": "2016-03-03",
                             "parentesco": "filho", "sexo": "F", "cpf": "", "telefone": False,
                             "email": False, "foto": False}])
        self.assertTrue(adesao._gz_termos().filtered(lambda c: c.estado != "assinado"),
                        "o cenário precisa de um termo a assinar")
        return adesao

    def _linha_do_envio(self, envio):
        self.env.flush_all()
        self.env.cr.execute("SELECT row_to_json(e)::text FROM gz_clinica_adesao_envio e "
                            "WHERE id = %s", (envio.id,))
        return self.env.cr.fetchone()[0]

    @contextmanager
    def _recusado(self, trecho):
        """ValidationError com `trecho` na mensagem. Pelo `assertRaises` do Odoo, que desfaz a
        escrita recusada (savepoint): o `assertRaisesRegex` do unittest a deixaria no cache."""
        with self.assertRaises(ValidationError) as erro:
            yield
        self.assertIn(trecho, str(erro.exception))

    def _mensagem(self, empresa, momento):
        empresa._gz_adesao_mensagens_garantir()
        return self.Mensagem.search([("company_id", "=", empresa.id), ("momento", "=", momento)])

    # ── vermelhos ───────────────────────────────────────────────────────
    def test_texto_por_unidade_e_rodape_da_propria_unidade(self):
        propria = self._mensagem(self.outra, "aprovado")
        self.assertEqual(len(propria), 1)
        self.assertFalse(propria.personalizado)
        self.assertEqual(propria.quando, MOMENTOS["aprovado"]["quando"])
        self.assertIn("{dependentes_frase}", propria.variaveis_ajuda)
        propria.texto_whatsapp = "{nome}, aprovado na vizinha! Pedido {pedido}."
        self.assertTrue(propria.personalizado)
        self.assertIn("aprovado na vizinha", propria.previa)
        self.assertIn("(48) 99333-4444", propria.previa, "a prévia usa o rodapé REAL da unidade")

        pa = self._pedido("concluida", company=self.unidade)
        pb = self._pedido("concluida", company=self.outra)
        ta, tb = pa._gz_mensagem_texto("aprovado"), pb._gz_mensagem_texto("aprovado")
        self.assertTrue(ta.startswith("Marina, o seu pedido de inclusão nº *%s* foi aprovado." % pa.name),
                        "sem texto próprio: o padrão do código")
        self.assertTrue(ta.endswith(RODAPE_UNIDADE))
        self.assertTrue(tb.startswith("Marina, aprovado na vizinha! Pedido %s." % pb.name))
        self.assertTrue(tb.endswith("Documentos e dúvidas: recepção Unidade Vizinha, WhatsApp "
                                    "(48) 99333-4444."), "sem horário, sem parênteses")
        self.assertNotIn("99111", tb)
        self.assertNotIn("99333", ta)
        self.assertEqual(self.outra._gz_adesao_mensagem("aprovado")["texto_whatsapp"],
                         "{nome}, aprovado na vizinha! Pedido {pedido}.")

        propria.action_restaurar_padrao()
        self.assertFalse(propria.texto_whatsapp)
        self.assertFalse(propria.personalizado)
        self.assertIn("foi aprovado", pb._gz_mensagem_texto("aprovado"))

        # Momento desligado: o envio fica registrado como "desligado" e nada sai.
        self._mensagem(self.outra, "recusado").ativo = False
        pc = self._pedido("cancelada", company=self.outra)
        envio = pc._gz_avisar("recusado", contexto={"motivo": "A foto da conta saiu cortada."})
        self.assertEqual(envio.estado, "desligado")
        self._rodar()
        self.assertFalse(self._da_fila())

        # A tela de configuração abre as mensagens da unidade ATIVA, uma por momento.
        ajustes = self.env["res.config.settings"].with_company(self.outra).create({})
        acao = ajustes.action_gz_adesao_mensagens()
        self.assertEqual(acao["res_model"], "gz.clinica.adesao.mensagem")
        self.assertEqual(self.Mensagem.search(acao["domain"]).company_id, self.outra)
        self.assertEqual(len(self.Mensagem.search(acao["domain"])), len(MOMENTOS))

        # Cada unidade vê só as suas mensagens e os seus envios (regras globais por empresa).
        usuario = new_test_user(self.env, login="ad1m_recepcao_a",
                                groups="gz_clinica.group_recepcao,gz_clinica.group_configuracao",
                                company_id=self.unidade.id,
                                company_ids=[(6, 0, [self.unidade.id])])
        self._mensagem(self.unidade, "aprovado")
        vistas = self.env["gz.clinica.adesao.mensagem"].with_user(usuario).search([])
        self.assertEqual(vistas.company_id, self.unidade)
        envio_b = pb._gz_avisar("aprovado")
        pa._gz_avisar("aprovado")
        self.assertEqual(self.env["gz.clinica.adesao.envio"].with_user(usuario).search([]).company_id,
                         self.unidade)
        with self.assertRaises(AccessError):
            envio_b.with_user(usuario).read(["estado"])

    def test_rodape_nunca_usa_numero_de_outra_unidade(self):
        sem = self.env["res.company"].create({"name": "Unidade Sem Número"})
        sem.partner_id.tz = FUSO
        recepcao = sem._gz_adesao_recepcao()
        self.assertEqual(recepcao["numero"], "")
        self.assertFalse(recepcao["wa_link"])
        rodape = sem._gz_adesao_rodape()
        self.assertEqual(rodape, "\n\n—\n%s\nDocumentos e dúvidas: recepção Unidade Sem Número."
                         % RODAPE_PROCESSO)
        pedido = self._pedido("concluida", company=sem)
        texto = pedido._gz_mensagem_texto("aprovado")
        self.assertIn("fale com a recepção da Unidade Sem Número: pelo telefone da unidade.", texto)
        pedido._gz_avisar("aprovado")
        self._rodar()
        [saiu] = self._da_fila()
        for numero in ("99333", "99555", "99111", "3535", "3434"):
            self.assertNotIn(numero, texto)
            self.assertNotIn(numero, saiu["texto"])
        # A cadeia é SÓ desta unidade: recepção → suporte desta unidade → telefone dela.
        sem.gz_adesao_whatsapp_suporte = "48 98777-6655"
        self.assertEqual(sem._gz_adesao_recepcao()["numero"], "(48) 98777-6655")
        sem.gz_adesao_whatsapp_suporte = False
        sem.phone = "(48) 3030-4040"
        recepcao = sem._gz_adesao_recepcao()
        self.assertEqual(recepcao["numero"], "(48) 3030-4040")
        self.assertEqual(recepcao["digitos"], "4830304040")
        self.assertEqual(recepcao["wa_link"], "https://wa.me/554830304040")
        self.assertEqual(recepcao["nome"], "Unidade Sem Número")

    def test_variavel_desconhecida_recusada_ao_salvar(self):
        aprovado = self._mensagem(self.unidade, "aprovado")
        for ruim, nome in (("Oi {nome}, seu CPF é {cpf}.", "cpf"),
                           ("{nome.__class__}", "nome.__class__"),
                           ("Abra {link_pedido}", "link_pedido")):
            with self.subTest(texto=ruim), self._recusado(
                    "Este texto usa {%s}, que não existe neste momento" % nome):
                aprovado.texto_whatsapp = ruim
        with self.assertRaises(ValidationError) as erro:
            aprovado.texto_whatsapp = "{unidade_errada}"
        self.assertRegex(str(erro.exception),
                         r"Variáveis válidas: .*\{nome\}.*\{dependentes_frase\}")
        # Na tela não vale link (geraria um token só para mostrar a página).
        recebido = self._mensagem(self.unidade, "recebido")
        with self._recusado("usa {link_pedido}"):
            recebido.tela_texto = "Abra {link_pedido}"
        with self._recusado("não tem tela"):
            aprovado.tela_titulo = "Parabéns"
        with self._recusado("usa {cpf}"):
            self.Mensagem.create({"company_id": self.outra.id, "momento": "cancelado",
                                  "texto_whatsapp": "{motivo} {cpf}"})
        self.assertFalse(aprovado.texto_whatsapp, "o texto recusado não fica")
        aprovado.texto_whatsapp = "{nome}, aprovado: {pedido}. {dependentes_frase}"
        recebido.tela_titulo = "{Tipo_pedido}: falta assinar"
        self.assertEqual(aprovado.texto_whatsapp, "{nome}, aprovado: {pedido}. {dependentes_frase}")

    def test_obrigatoria_faltando_recusada(self):
        for momento, sem, obrigatoria in (
                ("recebido", "{nome}, recebemos o seu pedido {pedido}.", "link_pedido"),
                ("recusado", "{nome}, não aprovamos o pedido {pedido}.", "motivo"),
                ("retomada_cadastro", "{nome}, falta pouco!", "link"),
                ("documento_pedido", "{nome}, falta {faltam}.", "link_documentos")):
            mensagem = self._mensagem(self.unidade, momento)
            with self.subTest(momento=momento), self._recusado(
                    "Este texto precisa ter {%s}." % obrigatoria):
                mensagem.texto_whatsapp = sem
            self.assertFalse(mensagem.texto_whatsapp, "o texto recusado não fica")
        recebido = self._mensagem(self.unidade, "recebido")
        recebido.texto_whatsapp = "{nome}: assine em {link_pedido}"
        recebido.texto_whatsapp = False          # vazio = o padrão, que tem a obrigatória
        self.assertIn("{link_pedido}", self.unidade._gz_adesao_mensagem("recebido")["texto_whatsapp"])

    def test_avisar_duas_vezes_um_envio(self):
        pedido = self._pedido("concluida")
        primeiro = pedido._gz_avisar("aprovado")
        segundo = pedido._gz_avisar("aprovado")
        self.assertEqual(primeiro, segundo)
        self.assertEqual(len(pedido.envio_ids), 1)
        self.assertEqual(primeiro.chave, "aprovado")
        self.assertNotEqual(pedido._gz_avisar("aprovado", chave="aprovado:2"), primeiro,
                            "outro fato, outra mensagem")
        # À equipe: uma por responsável, também idempotente.
        outro_resp = new_test_user(self.env, login="ad1m_resp2", groups="base.group_user",
                                   company_id=self.unidade.id,
                                   company_ids=[(6, 0, [self.unidade.id])])
        self.unidade.gz_adesao_responsavel_ids = [(4, outro_resp.id)]
        equipe = pedido._gz_avisar("resp_conferir", destinatario="responsavel")
        self.assertEqual(equipe.user_id, self.resp | outro_resp)
        self.assertEqual(pedido._gz_avisar("resp_conferir", destinatario="responsavel"), equipe)
        # Corrida: outra transação gravou o mesmo fato entre a procura e a criação — a violação
        # do índice é engolida e vale o registro que já existe.
        corrida = self._pedido("concluida")
        ja = corrida._gz_avisar("aprovado")
        with patch.object(type(self.Envio), "_gz_achar", side_effect=[self.Envio.browse(), ja]), \
                mute_logger("odoo.sql_db"):
            self.assertEqual(corrida._gz_avisar("aprovado"), ja)
        self.assertEqual(len(corrida.envio_ids), 1)
        # Enviado uma vez, não volta a sair.
        self._rodar()
        self.assertEqual(primeiro.estado, "enviado")
        pedido._gz_avisar("aprovado")
        self._rodar()
        textos = [e["texto"] for e in self._da_fila() if pedido.name in e["texto"]
                  and "foi aprovado" in e["texto"]]
        self.assertEqual(len(textos), 2, "aprovado e aprovado:2, uma vez cada")

    def test_limitado_depois_enviado(self):
        pedido = self._pedido("concluida")
        with freeze_time("2026-10-15 13:00:00"):
            envio = pedido._gz_avisar("aprovado")
            self.respostas = ["rate_limited"]
            self._rodar()
            self.assertEqual(envio.estado, "limitado")
            self.assertEqual(envio.tentativas, 1)
            self.assertEqual(envio.proxima_em, datetime(2026, 10, 15, 13, 15))
            self._rodar()
            self.assertEqual(len(self._da_fila()), 1, "antes da hora, não tenta de novo")
        with freeze_time("2026-10-15 13:16:00"):
            self._rodar()
        self.assertEqual(envio.estado, "enviado")
        self.assertEqual(envio.tentativas, 2)
        self.assertEqual(envio.enviado_em, datetime(2026, 10, 15, 13, 16))
        self.assertEqual(envio.destino_final, "7766")
        self.assertFalse(pedido.aviso_falhou)
        linhas = pedido.message_ids.filtered(lambda m: "WhatsApp ao associado" in (m.body or ""))
        self.assertEqual(len(linhas), 1, "uma linha no chatter por mensagem entregue")
        self.assertIn("enviado", linhas.body)
        # O teto cheio 12 vezes vira "não entregue".
        outro = self._pedido("concluida")
        envio2 = outro._gz_avisar("aprovado")
        envio2.write({"estado": "limitado", "tentativas": 11})
        self.respostas = ["rate_limited"]
        self._rodar()
        self.assertEqual(envio2.estado, "falhou")
        self.assertTrue(outro.aviso_falhou)

    def test_falhou_marca_aviso_e_atividade(self):
        pedido = self._pedido("pendente")
        with freeze_time("2026-10-15 13:00:00"):
            envio = pedido._gz_avisar("em_aprovacao")
            self.respostas = ["failed"]
            self._rodar()
            self.assertEqual((envio.estado, envio.tentativas), ("pendente", 1))
            self.assertEqual(envio.proxima_em, datetime(2026, 10, 15, 13, 5))
        with freeze_time("2026-10-15 13:06:00"):
            self.respostas = ["failed"]
            self._rodar()
            self.assertEqual(envio.proxima_em, datetime(2026, 10, 15, 13, 21))
        with freeze_time("2026-10-15 13:22:00"):
            self.respostas = [RuntimeError("provedor fora do ar")]
            self._rodar()
            self.assertEqual(envio.tentativas, 3)
            self.assertIn("provedor fora do ar", envio.erro)
            self.assertEqual(envio.proxima_em, datetime(2026, 10, 15, 14, 22))
            self.assertFalse(pedido.aviso_falhou, "ainda vai tentar")
        with freeze_time("2026-10-15 14:23:00"):
            self.respostas = ["failed"]
            self._rodar()
        self.assertEqual(envio.estado, "falhou")
        self.assertEqual(envio.tentativas, 4)
        self.assertTrue(pedido.aviso_falhou)
        tipo = self.env.ref("gz_clinica_adesao.atividade_conferir")
        ligar = pedido.activity_ids.filtered(lambda a: a.user_id == self.resp
                                             and a.activity_type_id == tipo
                                             and "Ligar" in (a.summary or ""))
        self.assertEqual(len(ligar), 1)
        self.assertIn("Enviado para aprovação", ligar.summary)
        linhas = pedido.message_ids.filtered(lambda m: "WhatsApp ao associado" in (m.body or ""))
        self.assertEqual(len(linhas), 1, "uma linha só, na falha definitiva (nunca por tentativa)")
        self.assertIn("não entregue", linhas.body)
        # Pediu para sair (captação) e modo teste: finais, sem "ligar".
        bloqueado, teste = self._pedido("concluida"), self._pedido("concluida")
        e_bloq, e_teste = bloqueado._gz_avisar("aprovado"), teste._gz_avisar("aprovado")
        self.respostas = ["opted_out", "skipped_test"]
        self._rodar()
        self.assertEqual((e_bloq.estado, e_teste.estado), ("bloqueado", "teste"))
        self.assertFalse(bloqueado.aviso_falhou or teste.aviso_falhou)

    def test_janela_hora_local(self):
        cadastro = self._pedido("pendente", tipo="cadastro", t_nome="Paula Pereira Prado")
        acre = self.env["res.company"].create({"name": "Unidade Acre"})
        acre.partner_id.tz = "America/Rio_Branco"            # UTC-5
        cadastro_acre = self._pedido("pendente", tipo="cadastro", company=acre,
                                     t_nome="Paula Pereira Prado")
        self.env.user.tz = "Asia/Tokyo"                       # o fuso de quem roda não manda
        with freeze_time("2026-10-15 23:30:00"):              # 20h30 em Brasília
            lembrete = cadastro._gz_avisar("documentos_faltam")
            self.assertEqual(lembrete.proxima_em, datetime(2026, 10, 16, 11, 0),
                             "8h locais do dia seguinte, em UTC")
            equipe = cadastro._gz_avisar("resp_conferir", destinatario="responsavel")
            self.assertEqual(equipe.proxima_em, datetime(2026, 10, 16, 11, 0))
            no_acre = cadastro_acre._gz_avisar("documentos_faltam")
            self.assertEqual(no_acre.proxima_em, datetime(2026, 10, 15, 23, 30),
                             "18h30 no Acre: dentro da janela")
            resposta = cadastro._gz_avisar("em_aprovacao")
            self.assertEqual(resposta.proxima_em, datetime(2026, 10, 15, 23, 30),
                             "resposta a um ato sai na hora")
            self._rodar()
            self.assertEqual(lembrete.estado, "pendente")
            self.assertEqual((no_acre.estado, resposta.estado), ("enviado", "enviado"))
            # A janela é configurável por unidade.
            self.unidade.gz_adesao_janela_fim = 21.0
            outro = cadastro._gz_avisar("documentos_faltam", chave="documentos_faltam:2")
            self.assertEqual(outro.proxima_em, datetime(2026, 10, 15, 23, 30))
        with freeze_time("2026-10-16 11:00:00"):
            self._rodar()
        self.assertEqual((lembrete.estado, equipe.estado), ("enviado", "enviado"))

    def test_imediato_ignora_janela(self):
        cadastro = self._pedido("pendente", tipo="cadastro", t_nome="Paula Pereira Prado")
        with freeze_time("2026-10-15 23:30:00"):              # 20h30 locais: fora da janela
            envio = cadastro._gz_avisar("documentos_faltam", imediato=True)
            self.assertEqual(envio.proxima_em, datetime(2026, 10, 15, 23, 30))
            self._rodar()
            self.assertEqual(envio.estado, "enviado")
            # O mesmo fato, já na fila para amanhã, é antecipado por um aviso imediato.
            depois = cadastro._gz_avisar("documentos_faltam", chave="documentos_faltam:2")
            self.assertEqual(depois.proxima_em, datetime(2026, 10, 16, 11, 0))
            self.assertEqual(cadastro._gz_avisar("documentos_faltam", chave="documentos_faltam:2",
                                                 imediato=True), depois)
            self.assertEqual(depois.proxima_em, datetime(2026, 10, 15, 23, 30))
            # A nova tentativa de um imediato também não espera a janela.
            self.respostas = ["failed"]
            self._rodar()
            self.assertEqual(depois.proxima_em, datetime(2026, 10, 15, 23, 35))
        self.assertEqual(len(self._da_fila()), 2)

    def test_um_envio_que_estoura_nao_para_os_demais(self):
        p1, p2, p3 = (self._pedido("concluida") for _i in range(3))
        e1, e2, e3 = (p._gz_avisar("aprovado") for p in (p1, p2, p3))
        Adesao = type(self.env["gz.clinica.adesao"])
        original = Adesao._gz_mensagem_valores

        def quebra(rec, momento, contexto=None):
            if rec.id == p2.id:
                raise RuntimeError("defeito ao montar o texto")
            return original(rec, momento, contexto)

        with patch.object(Adesao, "_gz_mensagem_valores", autospec=True, side_effect=quebra), \
                mute_logger(LOG_FILA):
            self._rodar()
        self.assertEqual((e1.estado, e3.estado), ("enviado", "enviado"))
        self.assertEqual((e2.estado, e2.tentativas), ("pendente", 1))
        self.assertIn("defeito ao montar o texto", e2.erro)
        self.assertGreater(e2.proxima_em, e1.enviado_em)
        self.assertEqual(len(self._da_fila()), 2)

    def test_todo_momento_de_processo_tem_rodape(self):
        pedido = self._pedido("pendente", tipo="cadastro", t_nome="Paula Pereira Prado")
        self.assertEqual(self.unidade._gz_adesao_rodape(), RODAPE_UNIDADE)
        self.assertEqual(self.unidade._gz_adesao_rodape(FINALIDADE_PROCESSO), RODAPE_UNIDADE)
        contexto = {"codigo": "123456", "minutos": 10, "motivo": "A foto da conta saiu cortada.",
                    "observacao": "Tire de novo com a conta inteira.", "pedidos": ["foto_conta"]}
        processo = [m for m, dados in MOMENTOS.items() if dados["finalidade"] == FINALIDADE_PROCESSO]
        # 15 desde a 1710c: + "troca_celular" (C1-1, a inclusão com troca de celular a confirmar).
        # 16 desde a 2110a: + "termo_copia" (FM2, a cópia do termo assinado com o código do início).
        # 18 desde a 19.0.5.19.0: + "corrigido_recepcao" e "devolvido" (FP1, H7).
        # 20 desde a obra 0811 (N2b): + "protocolo_gestor" e "segunda_via" — à PESSOA (o contato
        # do cadastro), sem pedido: o texto é o `_gz_mensagem_texto_pessoa`.
        # 21 desde a correção 1 da obra 0512 (Q55): + "saida_pelo_proprio" (à PESSOA: o titular).
        self.assertEqual(len(processo), 21)
        pessoa = self.env["res.partner"].create({"name": "Paula Pereira Prado"})
        da_pessoa = dict(contexto, protocolo="GES/2026/00001", assunto="cobranca",
                         resposta_ate="2026-11-11", data="2026-11-09", dependente="Lia Prado")
        for momento in processo:
            with self.subTest(momento=momento):
                if MOMENTOS[momento].get("pessoa"):
                    texto = pedido._gz_mensagem_texto_pessoa(momento, pessoa, self.unidade,
                                                             da_pessoa)
                else:
                    texto = pedido._gz_mensagem_texto(momento, contexto)
                self.assertTrue(texto.endswith(RODAPE_UNIDADE))
                self.assertEqual(texto.count(RODAPE_PROCESSO), 1)
                self.assertNotIn(RODAPE_CAPTACAO, texto)
                self.assertNotRegex(texto, r"\{\w+\}", "nenhuma variável sem valor")
        # O texto próprio da unidade também leva o rodapé (ele não se edita na tela).
        self._mensagem(self.unidade, "aprovado").texto_whatsapp = "{nome}: aprovado."
        self.assertEqual(pedido._gz_mensagem_texto("aprovado"), "Paula: aprovado." + RODAPE_UNIDADE)
        # E o que SAI pela fila é esse texto, com a finalidade de processo (passa o opt-out).
        pedido.estado = "concluida"
        pedido._gz_avisar("aprovado")
        self._rodar()
        [saiu] = self._da_fila()
        self.assertEqual(saiu["texto"], "Paula: aprovado." + RODAPE_UNIDADE)
        self.assertEqual(saiu["finalidade"], FINALIDADE_PROCESSO)
        self.assertEqual(saiu["fone"], "+55 48 99988-7766", "o celular confirmado do pedido")
        # À equipe: texto interno, sem o rodapé do associado, com o link do pedido.
        interno = pedido._gz_mensagem_texto("resp_conferir")
        self.assertNotIn(RODAPE_PROCESSO, interno)
        self.assertIn("/odoo/clinica-autoatendimento/%s" % pedido.id, interno)
        # O resumo diário não tem pedido: vai ao celular do responsável, com o link da lista.
        resumo = self.Envio._gz_enfileirar(self.unidade, "resp_resumo", "resumo:2026-10-15",
                                           destinatario="responsavel", user=self.resp,
                                           contexto={"texto": "Para aprovar: 2."}, imediato=True)
        self.assertEqual(self.Envio._gz_enfileirar(
            self.unidade, "resp_resumo", "resumo:2026-10-15", destinatario="responsavel",
            user=self.resp, contexto={"texto": "Para aprovar: 2."}), resumo)
        self._rodar()
        self.assertEqual(resumo.estado, "enviado")
        [ao_responsavel] = [e for e in self._da_fila() if e["fone"] == "+55 48 98888-1111"]
        self.assertRegex(ao_responsavel["texto"], r"^Para aprovar: 2\.\n\S*/odoo/clinica-autoatendimento$")
        self.assertEqual(ao_responsavel["finalidade"], "geral")

    def test_captacao_sem_rodape_do_processo(self):
        pedido = self._pedido("identificada", tipo="cadastro", t_nome="Paula Pereira Prado")
        self.assertEqual(self.unidade._gz_adesao_rodape("geral"), "\n\n" + RODAPE_CAPTACAO)
        for momento in ("retomada_inclusao", "retomada_cadastro", "convite"):
            with self.subTest(momento=momento):
                texto = pedido._gz_mensagem_texto(momento)
                self.assertTrue(texto.endswith("\n\n" + RODAPE_CAPTACAO))
                self.assertNotIn(RODAPE_PROCESSO, texto)
                self.assertNotIn("Documentos e dúvidas", texto)
        with freeze_time("2026-10-15 13:00:00"):              # 10h locais
            pedido._gz_avisar("retomada_cadastro")
            self._rodar()
        [saiu] = self._da_fila()
        self.assertEqual(saiu["finalidade"], "geral", "captação respeita o SAIR")
        self.assertRegex(saiu["texto"], r"/adesao/r/%s/\S+" % pedido.id)
        self.assertTrue(saiu["texto"].endswith("\n\n" + RODAPE_CAPTACAO))

    def test_nenhum_token_em_claro_na_fila(self):
        adesao = self._enviado()
        envio = adesao._gz_avisar("recebido", chave="recebido:envio")
        self.assertNotIn("/adesao/", self._linha_do_envio(envio))
        self._rodar()
        [saiu] = [e for e in self._da_fila() if "/adesao/r/" in e["texto"]]
        token = re.search(r"/adesao/r/%s/([\w-]+)" % adesao.id, saiu["texto"]).group(1)
        self.assertTrue(adesao._gz_acompanhar_ok(token), "o link vale: foi gerado no envio")
        self.assertEqual(envio.estado, "enviado")
        self.assertNotIn(token, self._linha_do_envio(envio))
        self.assertNotIn(token, str(envio.contexto or ""))
        self.env.cr.execute("SELECT row_to_json(a)::text FROM gz_clinica_adesao a WHERE id = %s",
                            (adesao.id,))
        self.assertNotIn(token, self.env.cr.fetchone()[0], "no pedido, só o hash")
        # Dado do fato com link de acesso é recusado: nada com token entra na fila.
        with self.assertRaisesRegex(ValueError, "link"):
            adesao._gz_avisar("assinar", chave="assinar:x",
                              contexto={"observacao": "abra https://x.test/adesao/r/1/abc"})
        # Os códigos (e o convite do botão) nunca entram na fila: saem na hora.
        for momento in ("codigo", "codigo_edicao", "convite"):
            with self.subTest(momento=momento), self.assertRaises(ValueError):
                adesao._gz_avisar(momento)

    def test_pedido_encerrado_cancela_pendentes(self):
        adesao = self._enviado()
        recebido = adesao._gz_avisar("recebido", chave="recebido:envio")
        lembrete = adesao._gz_avisar("assinar_lembrete", chave="assinar_lembrete:1", imediato=True)
        aprovacao = adesao._gz_avisar("em_aprovacao", chave="em_aprovacao:envio")
        adesao.action_cancelar()
        encerrado = adesao._gz_avisar("cancelado",
                                      contexto={"motivo": "Pedido duplicado, seguimos pelo outro."})
        self._rodar()
        self.assertEqual((recebido | lembrete | aprovacao).mapped("estado"), ["cancelado"] * 3)
        self.assertEqual(encerrado.estado, "enviado")
        [saiu] = self._da_fila()
        self.assertIn("Motivo: Pedido duplicado, seguimos pelo outro.", saiu["texto"])
        # Pedido concluído não manda "não aprovado" nem lembrete de documentos.
        concluido = self._pedido("concluida", tipo="cadastro", t_nome="Paula Pereira Prado")
        tarde = concluido._gz_avisar("recusado", contexto={"motivo": "Documento ilegível."})
        docs = concluido._gz_avisar("documento_pedido", contexto={"pedidos": ["foto_conta"]})
        self._rodar()
        self.assertEqual((tarde.estado, docs.estado), ("cancelado", "cancelado"))

    def test_hora_local_da_unidade(self):
        pedido = self._pedido("pendente")
        self.outra.partner_id.tz = "America/Manaus"           # UTC-4
        vizinho = self._pedido("pendente", company=self.outra)
        self.env.user.tz = "Asia/Tokyo"
        meio_dia = datetime(2026, 10, 15, 12, 0)
        self.assertEqual(pedido.with_context(tz="Asia/Tokyo")._gz_hora_local(meio_dia), "15/10 09:00")
        self.assertEqual(vizinho._gz_hora_local(meio_dia), "15/10 08:00")
        self.assertEqual(pedido._gz_hora_local(meio_dia, formato="%d/%m/%Y %H:%M"), "15/10/2026 09:00")
        self.assertEqual(pedido._gz_hora_local(datetime(2026, 10, 16, 1, 30)), "15/10 22:30",
                         "perto da meia-noite UTC, o dia é o da unidade")
        self.assertEqual(pedido._gz_hora_local(False), "")

    def test_migracao_semeia_e_converte(self):
        migracao = _migracao()
        self.Mensagem.search([]).unlink()                    # o banco de antes da versão
        proprio = ("Oi, {nome}! Sua inclusão no convênio {convenio} ficou pela metade. "
                   "Continue por aqui: {link_dependentes}")
        self.outra.gz_adesao_texto_recuperacao = proprio
        self.unidade.gz_adesao_texto_convite = "Oi {nome}, CPF {cpf}: {link_dependentes}"  # inválido
        self.unidade.gz_adesao_texto_retomada_cadastro = MOMENTOS["retomada_cadastro"]["texto"]
        aberto = self._pedido("pendente")
        aviso_equipe = "Nova inclusão para conferir: Marina (Coop). Prazo: 15/10 10:00."
        aberto.write({"aviso_titular": "Marina, recebemos o seu pedido. Use este link: "
                                       "https://x.test/adesao/r/%s/SEGREDO123" % aberto.id,
                      "aviso_whatsapp": aviso_equipe})
        fechado = self._pedido("cancelada")
        fechado.aviso_titular = "Use este link: https://x.test/adesao/r/9/OUTROSEGREDO"

        with self.assertLogs(LOG_MIGRACAO, level="WARNING") as registro:
            migracao.migrate(self.env.cr, "19.0.5.7.0")
        self.assertTrue(any("convite" in linha and "{cpf}" in linha for linha in registro.output))
        self.env.invalidate_all()
        for empresa in self.env["res.company"].search([]):
            with self.subTest(empresa=empresa.name):
                mensagens = self.Mensagem.search([("company_id", "=", empresa.id)])
                self.assertEqual(sorted(mensagens.mapped("momento")), sorted(MOMENTOS))
        mensagem = self.Mensagem.search([("company_id", "=", self.outra.id),
                                         ("momento", "=", "retomada_inclusao")])
        self.assertEqual(mensagem.texto_whatsapp, proprio, "o texto próprio foi copiado")
        for momento in ("convite", "retomada_cadastro", "retomada_inclusao"):
            self.assertFalse(self.Mensagem.search([("company_id", "=", self.unidade.id),
                                                   ("momento", "=", momento)]).texto_whatsapp,
                             "padrão ou inválido: fica o padrão (%s)" % momento)
        self.assertFalse(self._mensagem(self.unidade, "conferencia_atrasada").ativo,
                         "desligado por padrão")
        self.assertFalse(aberto.aviso_titular or aberto.aviso_whatsapp or fechado.aviso_titular)
        legado = aberto.envio_ids.filtered(lambda e: e.chave == "recebido:legado")
        self.assertEqual((legado.momento, legado.destinatario, legado.estado),
                         ("recebido", "solicitante", "pendente"))
        equipe = aberto.envio_ids.filtered(lambda e: e.momento == "resp_conferir")
        self.assertEqual((equipe.user_id, equipe.destinatario), (self.resp, "responsavel"))
        self.assertEqual(equipe.contexto.get("texto"), aviso_equipe)
        self.assertFalse(fechado.envio_ids, "pedido encerrado: só zera")
        self.env.cr.execute("SELECT count(*) FROM gz_clinica_adesao_envio e "
                            "WHERE row_to_json(e)::text LIKE '%%SEGREDO%%'")
        self.assertEqual(self.env.cr.fetchone()[0], 0, "o link antigo não vai para a fila")
        self.assertFalse(self.envios, "a migração não manda mensagem")
        # Idempotente.
        total_mensagens, total_envios = self.Mensagem.search_count([]), self.Envio.search_count([])
        migracao.migrate(self.env.cr, "19.0.5.7.0")
        self.env.invalidate_all()
        self.assertEqual(self.Mensagem.search_count([]), total_mensagens)
        self.assertEqual(self.Envio.search_count([]), total_envios)
        self.assertEqual(mensagem.texto_whatsapp, proprio)


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_inta2")
class TestMensagensIntegracao(TransactionCase):
    """Integração da onda a2 (INTA2, 16/10/2026; pedidos_inta2 A.4–A.6)."""

    def test_codigo_sempre_ligado_na_configuracao(self):
        """A.4 (AD2A decisão 2): o código sai mesmo com o momento desligado — sem ele a pessoa
        não passa da tela. O "Ligado" dos dois códigos não aparece nem se muda na tela; os outros
        momentos continuam com o botão."""
        empresa = self.env.company
        empresa._gz_adesao_mensagens_garantir()
        Mensagem = self.env["gz.clinica.adesao.mensagem"]
        for momento in ("codigo", "codigo_edicao"):
            mensagem = Mensagem.search([("company_id", "=", empresa.id), ("momento", "=", momento)])
            with Form(mensagem) as tela:
                with self.assertRaisesRegex(AssertionError, "can't write on .*'ativo'"):
                    tela.ativo = False
            self.assertTrue(mensagem.ativo, momento)
        recebido = Mensagem.search([("company_id", "=", empresa.id), ("momento", "=", "recebido")])
        with Form(recebido) as tela:
            tela.ativo = False
        self.assertFalse(recebido.ativo, "os outros momentos continuam se desligando")
        lista = self.env.ref("gz_clinica_adesao.gz_clinica_adesao_mensagem_view_list").arch
        self.assertIn("invisible=\"momento in ('codigo', 'codigo_edicao')\"", lista,
                      "na lista também não aparece")

    def test_textos_remanescentes(self):
        """A.5 e A.6: o resumo padrão da atividade vale para o pré-cadastro e para a inclusão; o
        help do dia do resumo diz o que a rotina grava (também o dia sem nada a enviar)."""
        self.assertEqual(self.env.ref("gz_clinica_adesao.atividade_conferir").summary,
                         "Conferir autoatendimento")
        self.assertEqual(self.env["res.company"]._fields["gz_adesao_resumo_em"].help,
                         "Dia do último resumo diário conferido (enviado ou sem nada a enviar).")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_ac2")
class TestValidadeDoLinkDeDocumentos(TransactionCase, _Base):
    """Achado 9 da auditoria de 16/10/2026: "Envie pelo link abaixo (vale 7 dias)" não dizia a
    data e não era garantido (o link vencia no meio do 7º dia, na hora da criação). A mensagem diz
    "vale até dd/mm" — o dia LOCAL da unidade — e o link vale esse dia inteiro."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.titular, self.vinculo = self._cenario(self.env)
        self.convenio = self.vinculo.convenio_id
        self.unidade = self.convenio.convenio_company_id
        self.unidade.partner_id.tz = FUSO
        self.envios = []
        trava = patch(ENVIO, side_effect=lambda env, fone, texto, source="generic", **_kw:
                      self.envios.append(texto) or {"status": "sent", "phone": fone})
        trava.start()
        self.addCleanup(trava.stop)
        self.pedido = self.env["gz.clinica.adesao"].sudo().create({
            "titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
            "convenio_id": self.convenio.id, "company_id": self.unidade.id, "tipo": "cadastro",
            "cpf": "52998224725", "estado": "pendente", "celular": "48999887766",
            "t_nome": "Paula Pereira Prado", "foto_conta": FOTO, "foto_documento": FOTO})

    def _mandar(self, momento, chave):
        """O momento pela fila; devolve (texto, token do link de documentos)."""
        self.envios.clear()
        self.pedido._gz_avisar(momento, chave=chave,
                               contexto={"pedidos": ["foto_selfie"], "observacao": ""})
        self.env["gz.clinica.adesao"]._cron_envios()
        [texto] = [t for t in self.envios if "/adesao/documentos/" in t]
        token = re.search(r"/adesao/documentos/%s/([\w-]+)" % self.pedido.id, texto).group(1)
        return texto, token

    def test_mensagem_diz_ate_quando_o_link_vale(self):
        with freeze_time("2026-10-16 13:00:00"):                       # 10h locais de 16/10
            texto, token = self._mandar("documento_pedido", "documento_pedido:ac2")
        self.assertIn("(vale até 23/10)", texto)
        self.assertNotIn("7 dias", texto)
        with freeze_time("2026-10-24 02:30:00"):                       # 23h30 locais de 23/10
            self.assertTrue(self.pedido._gz_docs_token_ok(token), "vale o dia 23/10 inteiro")
        with freeze_time("2026-10-24 03:00:01"):                       # 0h00 locais de 24/10
            self.assertFalse(self.pedido._gz_docs_token_ok(token), "e só até ele")
        # O lembrete automático diz o mesmo.
        with freeze_time("2026-10-16 13:00:00"):
            texto, _token = self._mandar("documentos_faltam", "documentos_faltam:ac2")
        self.assertIn("(vale até 23/10)", texto)
        self.assertNotIn("7 dias", texto)

    def test_o_dia_e_o_da_unidade_nao_o_utc(self):
        with freeze_time("2026-10-17 01:30:00"):                       # 22h30 locais de 16/10
            texto, token = self._mandar("documento_pedido", "documento_pedido:ac2-noite")
        self.assertIn("(vale até 23/10)", texto, "o dia local, não o UTC (17/10)")
        with freeze_time("2026-10-24 02:59:00"):
            self.assertTrue(self.pedido._gz_docs_token_ok(token))

    def test_texto_da_unidade_usa_a_validade(self):
        self.unidade._gz_adesao_mensagens_garantir()
        mensagem = self.env["gz.clinica.adesao.mensagem"].sudo().search(
            [("company_id", "=", self.unidade.id), ("momento", "=", "documento_pedido")])
        try:
            mensagem.texto_whatsapp = ("{nome}, mande {faltam} até {validade_documentos}:\n"
                                       "{link_documentos}")
        except ValidationError as erro:
            self.fail("a variável da validade é recusada: %s" % erro)
        self.assertIn("{validade_documentos}", mensagem.variaveis_ajuda)
        self.assertNotRegex(mensagem.previa, r"\{\w+\}", "a prévia mostra uma data de exemplo")
        with freeze_time("2026-10-16 13:00:00"):
            texto, _token = self._mandar("documento_pedido", "documento_pedido:ac2-proprio")
        self.assertIn("Paula, mande a selfie até 23/10:", texto)

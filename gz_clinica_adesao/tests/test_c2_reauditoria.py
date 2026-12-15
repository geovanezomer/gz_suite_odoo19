# -*- coding: utf-8 -*-
"""Entrega 1710c (FC5, 17/10/2026): a reauditoria funcional da c1 (`auditoria_funcional_1710b.md`,
seção "Reauditoria (c1)", achados N1–N10) e a auditoria de segurança da c1
(`auditoria_adesao_1610a.md`, seção "Auditoria da c1", C1-1 a C1-4 e o INFO do webhook).

Cada teste falha contra a tag `c1` pelo motivo do achado (base: os roteiros do auditor,
`aud_func/c1/r05b.py` e `r19_22.py`, e os ataques `aud_ataques/tests/test_c1.py`):

* N1 (BLOQUEANTE) — o pré-cadastro ASSINADO não passava para o cadastro que já tem o CPF: "Não se
  troca a pessoa nem o convênio de um vínculo com histórico" (o aceite da assinatura é histórico do
  vínculo). Os testes da c1 aprovavam sem assinar; estes ASSINAM pelo gz_sign (a rota pública
  `/gz/sign/<token>/assinar` ou o registro do signatário que ela chama) e conferem o evento
  "aceite" antes de aprovar: S05b (mesmo nome, outro celular), S05a com "É a mesma pessoa —
  aprovar" e S20b (a pessoa criada no balcão).
* C1-1 (BLOQUEANTE de segurança; substitui o N3) — inclusão com troca de celular (titular sem
  celular — A6 — ou "Não tenho mais esse número"): quem só tinha o CPF via o nome do titular na tela
  e no WhatsApp, recebia o termo (nome completo e UC) e o assinava em nome dele. Agora nada do
  cadastro e nenhum termo até a equipe confirmar ("Troca de celular confirmada"); o Aprovar recusa.
* C1-4 — o celular DO CADASTRO passa por cima do pedido aberto do mesmo CPF feito com outro celular;
  a página não mostra o final do celular de um pedido com troca.
* N4 — o convite procura o pedido aberto também pelo CPF e não abre o formulário que o envio
  recusaria; o botão da ficha avisa a recepção.
* N2 — a mensagem do encerramento automático espera a janela da unidade (o da equipe sai na hora).
* N10 — o encerramento automático de quem tem outro pedido aberto do CPF não manda "refaça".
* N7 / C1-2 — "já aparece no pedido…" (não "em o"), e nada de outra unidade (nem número nem nome).
* N9 — migração: o aviso "não entregue" de pedido aberto cuja mensagem seguinte já chegou.
* C1-3 — `install_mode` vindo da RPC não desliga a coerência A4.
* INFO (ponte do Whats MKT) — a atividade "WhatsApp desconectado" só com queda de 10 minutos.

O WhatsApp é SEMPRE simulado (`patch` de `send_text_safe`)."""
import importlib.util
import json
import pathlib
import re
from datetime import datetime, timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import HttpCase, TransactionCase, new_test_user, tagged
from odoo.tests.common import freeze_time
from odoo.tools import mute_logger

from odoo.addons.gz_contratos_clinica.tests.test_termos import _ligar_termos
from odoo.addons.gz_clinica.tests.comum import marca_do_servidor, contato_de_teste
from .test_adesao import CPF_TITULAR, ENVIO, _Base
from odoo.addons.gz_clinica.tests.fabrica import cpf_do_nome as cpf_de_teste
from odoo.addons.gz_clinica.tests.fabrica import cpf_digitos as _cpf
from .test_cadastro_titular import CPF_NOVO, DADOS_TITULAR, _foto, _Pagina
from odoo.addons.gz_clinica.tests.fabrica import NASCIMENTO_ADULTO

#: navegador de verdade: o robô de pré-visualização (python-requests) recebe a página neutra
NAVEGADOR = ("Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/126.0 Mobile Safari/537.36")
#: no modo de teste o "PDF" do termo é HTML: o carimbo do gz_sign falha (e registra) — esperado
LOG_PDF = "odoo.addons.gz_sign.models.gz_sign_pdf"
LOG_FILA = "odoo.addons.gz_clinica_adesao.models.mensagens"
LOG_CONEXAO = "odoo.addons.whatsapp_mkt.models.wl_conexao"
MIGRACAO = (pathlib.Path(__file__).parents[1] / "migrations" / "19.0.5.11.0"
            / "post-10-fc5-reauditoria.py")
FUSO = "America/Sao_Paulo"
#: o celular do atacante dos roteiros da auditoria de segurança (`aud_ataques/tests/test_c1.py`)
ATACANTE = "(48) 99123-4567"
AVISO_ADMIN = "WhatsApp da clínica desconectado"


def _digitos(texto):
    return re.sub(r"\D", "", texto or "")


def _migracao():
    spec = importlib.util.spec_from_file_location("gz_adesao_fc5_post_10", MIGRACAO)
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


class _Assinatura(_Pagina):
    """A página do autoatendimento com os termos REAIS (gerados e postos em assinatura pelo
    gz_sign, como em `test_jornada`) e a assinatura de verdade."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        _ligar_termos(self.env)
        icp = self.env["ir.config_parameter"].sudo()
        for chave, valor in (("gz_sign.link_whatsapp", "True"), ("gz_sign.codigo_whatsapp", "True"),
                             ("gz_sign.codigo_email", False), ("gz_sign.lembrete_ativo", False)):
            icp.set_param(chave, valor)
        provedor = patch.object(type(self.env["gz.sign.request"]), "_gz_whatsapp_configurado",
                                lambda *a, **k: True)
        provedor.start()
        self.addCleanup(provedor.stop)
        self.opener.headers["User-Agent"] = NAVEGADOR
        self.Adesao = self.env["gz.clinica.adesao"].sudo()
        self.env.cr.execute("SELECT COALESCE(MAX(id), 0) FROM gz_clinica_adesao")
        self.ultimo_id = self.env.cr.fetchone()[0]
        self.unidade.write({"gz_adesao_nome_unidade": "Convsul FC5",
                            "gz_adesao_whatsapp_recepcao": "48 99111-2222"})
        self.secretaria = new_test_user(
            self.env, login="fc5_secretaria", groups="gz_clinica_adesao.group_conferencia",
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])

    # ── apoio ──────────────────────────────────────────────────────────
    def _novo_navegador(self):
        self.url_open("/web/session/logout")
        self.opener.headers["User-Agent"] = NAVEGADOR

    def _pedidos(self, cpf):
        self.env.invalidate_all()
        return self.Adesao.search([("cpf", "=", _digitos(cpf)), ("id", ">", self.ultimo_id)],
                                  order="id")

    def _ate_o_codigo(self, cpf, celular=None):
        r = self._rpc("/adesao/api/identificar", cpf=cpf, convenio_id=self.coop.id)
        self.assertTrue(r["ok"], r)
        c = self._rpc("/adesao/api/celular", email="titular.fw2@example.com", **({"celular": celular} if celular else {}))
        self.assertTrue(c["ok"], c)
        info = self._rpc("/adesao/api/codigo", codigo=self._codigo())
        self.assertTrue(info["ok"], info)
        return r, info

    def _enviar_cadastro(self, nome, dependentes=None):
        dados = dict(DADOS_TITULAR, nome=nome, foto_conta=_foto(), foto_documento=_foto(),
                     foto_selfie=_foto())
        self.assertTrue(self._rpc("/adesao/api/titular", dados=dados)["ok"])
        r = self._rpc("/adesao/api/enviar", dependentes=dependentes or [], aceite=True)
        self.assertTrue(r["ok"], r)
        return r

    def _paciente(self, nome, cpf, telefone=False):
        return self.env["res.partner"].create({"name": nome, "is_paciente": True,
                                               "data_nascimento": NASCIMENTO_ADULTO, "vat": cpf,
                                               "phone": telefone})

    def _corpos(self, registro):
        registro.invalidate_recordset(["message_ids"])
        return " ".join(registro.message_ids.mapped("body"))

    def _signatario(self, contrato):
        return contrato.request_id.signatario_ids.filtered(lambda s: s.funcao != "copia")[:1]

    def _em_assinatura(self, pedido):
        contrato = pedido.contrato_id
        self.assertTrue(contrato.request_id and contrato.request_id.state == "enviado",
                        "o cenário precisa do termo REAL em assinatura (%s / %s)" % (
                            contrato.estado, contrato.envio_erro))
        return contrato

    def _assinar(self, pedido, nome):
        """Assina pelo gz_sign: o registro do signatário que a rota pública chama."""
        contrato = self._em_assinatura(pedido)
        with mute_logger(LOG_PDF):
            self.assertTrue(self._signatario(contrato)._gz_registrar_assinatura(aceite=nome))
        self.env.invalidate_all()

    def _assinar_pela_pagina(self, pedido, nome, documento):
        """Da tela final ("Assinar o termo agora") à rota pública do gz_sign, com o código de
        confirmação no celular do pedido se o termo pedir — como o associado (e o auditor)."""
        self._em_assinatura(pedido)
        r = self.url_open("/adesao/assinar", allow_redirects=False)
        destino = r.headers.get("Location", "")
        self.assertIn("/gz/sign/", destino)
        token = destino.rsplit("/gz/sign/", 1)[1].split("?")[0]
        self.assertEqual(self.url_open("/gz/sign/%s" % token, timeout=60).status_code, 200)
        dados = {"aceite": nome, "percorrido": "1", "conferido": "1", "documento": documento}
        antes = len(self.enviados)
        with mute_logger(LOG_PDF):
            r = self.url_open("/gz/sign/%s/assinar" % token, data=dados, timeout=60)
            if 'name="codigo"' in r.text:
                codigos = [re.search(r"(?<!\d)(\d{6})(?!\d)", t) for _f, t in self.enviados[antes:]]
                codigos = [c.group(1) for c in codigos if c]
                self.assertTrue(codigos, "o código da assinatura chega ao celular do pedido")
                dados["codigo"] = codigos[-1]
                r = self.url_open("/gz/sign/%s/assinar" % token, data=dados, timeout=60)
        self.assertEqual(r.status_code, 200)
        self.env.invalidate_all()
        self.assertEqual(self._signatario(pedido.contrato_id).state, "assinado",
                         "a assinatura pela rota pública valeu")

    def _aceites(self, vinculo):
        vinculo.invalidate_recordset()
        return vinculo.evento_ids.filtered(lambda e: e.tipo == "aceite")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fc5")
class TestFC5Assinado(_Assinatura, HttpCase):
    """N1 (BLOQUEANTE da reauditoria c1): aprovar o pré-cadastro DEPOIS da assinatura."""

    def test_n1_s05b_mesmo_nome_outro_celular_assinado_aprova(self):
        """S05b (`r05b.py`): o CPF de Beatriz, o NOME dela e outro celular. Assinado de verdade
        (rota pública do gz_sign), o vínculo tem o aceite; o nome confere, e o Aprovar passa o
        pedido para o cadastro dela (o celular confirmado entra, porque o nome confere — a
        conferência viu documento e selfie). c1: "Não se troca a pessoa nem o convênio de um
        vínculo com histórico"."""
        beatriz = self._paciente("Beatriz Celular Beta", CPF_NOVO, "+55 48 99555-0202")
        self._ate_o_codigo(CPF_NOVO, celular="(48) 99666-0606")
        self._enviar_cadastro("Beatriz Celular Beta")
        [pedido] = self._pedidos(CPF_NOVO)
        pendente, vinculo = pedido.titular_id, pedido.titular_vinculo_id
        self.assertNotEqual(pendente, beatriz, "até a aprovação, só os dados digitados (A1)")
        self._assinar_pela_pagina(pedido, "Beatriz Celular Beta", _digitos(CPF_NOVO))
        self.assertEqual(pedido.estado, "pendente", "assinado: na conferência")
        self.assertTrue(self._aceites(vinculo), "a assinatura registra o aceite no vínculo")
        self.assertFalse(pedido.gz_titular_divergente, "o nome confere")
        self.assertEqual(beatriz.phone, "+55 48 99555-0202", "nada no cadastro antes de aprovar")
        pedido.action_aprovar()
        self.env.invalidate_all()
        self.assertEqual(pedido.estado, "concluida")
        self.assertEqual(pedido.titular_id, beatriz)
        self.assertEqual(vinculo.paciente_id, beatriz, "o vínculo do pedido passou para ela")
        self.assertTrue(vinculo.ativo)
        self.assertFalse(pendente.active, "o contato criado pelo pedido sai")
        self.assertIn("996660606", _digitos(beatriz.phone), "nome confere: o celular entra")
        self.assertTrue(self._aceites(vinculo), "o aceite segue no histórico do vínculo")
        self.assertIn("passou para ele", self._corpos(beatriz))

    def test_n1_s05a_nome_que_mudou_assinado_e_a_mesma_pessoa(self):
        """S05a com o nome que mudou (casamento): assinado, o Aprovar comum recusa e não grava nada
        no cadastro; "É a mesma pessoa — aprovar" passa para o cadastro e registra quem
        confirmou. c1: a confirmação também travava em "Não se troca a pessoa…"."""
        joana = self._paciente("Joana Prado Lima", CPF_NOVO, "+55 48 97777-0000")
        self._ate_o_codigo(CPF_NOVO, celular=ATACANTE)
        self._enviar_cadastro("Joana Martins Costa")
        [pedido] = self._pedidos(CPF_NOVO)
        vinculo = pedido.titular_vinculo_id
        self._assinar(pedido, "Joana Martins Costa")
        self.assertTrue(self._aceites(vinculo))
        with self.assertRaisesRegex(UserError, r'"Joana Martins Costa".*"Joana Prado Lima"'):
            pedido.action_aprovar()
        joana.invalidate_recordset()
        self.assertEqual(joana.phone, "+55 48 97777-0000", "sem confirmação, nada no cadastro")
        pedido.with_user(self.secretaria).action_gz_confirmar_titular()
        self.env.invalidate_all()
        self.assertEqual(pedido.estado, "concluida")
        self.assertEqual(vinculo.paciente_id, joana)
        self.assertTrue(vinculo.ativo)
        self.assertIn("991234567", _digitos(joana.phone), "confirmado: o celular entra")
        self.assertIn("Confirmado por fc5_secretaria", self._corpos(joana))

    def test_n1_s20b_balcao_assinado_aprova_com_a_familia(self):
        """S20b (`r19_22.py`): o pré-cadastro (com uma filha) ASSINADO, e a recepção cria a mesma
        pessoa no balcão. A secretária aprova: o vínculo do titular e o da filha passam para o
        cadastro do balcão, ativos. c1: "Não se troca a pessoa…" (o aceite)."""
        self._ate_o_formulario()
        lia = {"nome": "Lia Pereira Dias", "data_nascimento": "2016-05-10", "parentesco": "filho",
               "sexo": "F", "cpf": cpf_de_teste("Lia Pereira Dias"), "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}
        self._enviar_cadastro("Carlos Pereira Dias", dependentes=[lia])
        [pedido] = self._pedidos(CPF_NOVO)
        pendente, vinculo = pedido.titular_id, pedido.titular_vinculo_id
        self._assinar(pedido, "Carlos Pereira Dias")
        self.assertEqual(pedido.estado, "pendente")
        self.assertTrue(self._aceites(vinculo))
        balcao = self._paciente("Carlos Pereira Dias", CPF_NOVO, "+55 48 93333-1111")
        pedido.with_user(self.secretaria).action_aprovar()
        self.env.invalidate_all()
        self.assertEqual(pedido.estado, "concluida")
        self.assertEqual(pedido.titular_id, balcao)
        self.assertEqual((vinculo.paciente_id, vinculo.ativo), (balcao, True))
        self.assertEqual(pedido.vinculo_ids.titular_id, balcao, "a família vai junto")
        self.assertTrue(pedido.vinculo_ids.ativo)
        self.assertFalse(pendente.active)
        self.assertEqual(balcao.gz_dependente_ids.mapped("name"), ["Lia Pereira Dias"])
        # Obra 0811 (ENG-CONTATO-4): o CPF era novo quando o código saiu — ele foi ao celular E ao
        # e-mail digitados, e não prova o celular (podia ter sido lido no e-mail). O cadastro do
        # balcão fica com o celular dele; o pedido avisa: "use Atualizar contato".
        self.assertIn("933331111", _digitos(balcao.phone),
                      "sem a prova do celular, o cadastro do balcão não muda")
        self.assertIn("Atualizar contato", pedido.alertas or "")

    def test_n1_guarda_vinculo_com_historico_proprio_nao_muda_de_pessoa(self):
        """Guarda do desvio: o caminho de sistema do gz_clinica (`gz_transferencia`) só vale para o
        vínculo que nasceu no pedido, inativo, com o aceite deste termo e nada mais. Com outro
        histórico, a troca recusa dizendo o caminho. c1: recusava pela trava genérica."""
        self._ate_o_formulario()
        self._enviar_cadastro("Carlos Pereira Dias")
        [pedido] = self._pedidos(CPF_NOVO)
        self._assinar(pedido, "Carlos Pereira Dias")
        pedido.titular_vinculo_id._gz_evento("adesao", motivo="histórico de antes")
        self._paciente("Carlos Pereira Dias", CPF_NOVO, "+55 48 93333-1111")
        with self.assertRaisesRegex(UserError, "já não é só do pedido.*recepção"):
            pedido.action_aprovar()


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fc5")
class TestFC5TrocaDeCelular(_Assinatura, HttpCase):
    """C1-1 (auditoria de segurança da c1) e C1-4."""

    def _familia(self):
        """Como em produção: a titular tem e-mail e endereço; o termo de adesão da família foi
        assinado há tempo; um filho já está na família (o que o atacante não pode ver)."""
        contato_de_teste(self.titular, **{"email": "marina@vitima.example", "street": "Rua da Marina 7"})
        self.env["gz.contrato"].sudo().search([("vinculo_id", "=", self.vinculo.id)]).with_context(
            gz_contrato_interno=True).write({"envio_pendente": False, "estado": "assinado"})
        # O termo de inclusão do Davi também já foi assinado: aqui, ele nem nasce.
        self.env["gz.clinica.paciente.convenio"].sudo().with_context(
            gz_termos_desligados=marca_do_servidor())._gz_incluir_dependentes(self.vinculo, [{
                "nome": "Davi Souza Lima", "data_nascimento": fields.Date.to_date("2015-03-03"),
                "sexo": "M", "cpf": _cpf(712349981)}], origem="autoatendimento", ativo=True)
        return ("Marina", "Marina Souza Lima", "marina@vitima.example", "Rua da Marina 7",
                "Davi", "UC-AUTO")

    def _vazou(self, texto, segredos):
        return sorted(s for s in segredos if s in (texto or ""))

    def _ao_atacante(self):
        return [t for f, t in self.enviados if _digitos(f).endswith(_digitos(ATACANTE)[-8:])]

    def _inclusao_do_atacante(self, segredos):
        """O fluxo do atacante (`aud_ataques` test_c1 `_fluxo`): o CPF da titular, "não é o meu"
        com o celular DELE, o código, um "dependente" — e o envio."""
        _r, info = self._ate_o_codigo(CPF_TITULAR, celular=ATACANTE)
        self.assertFalse(self._vazou(json.dumps(info, ensure_ascii=False), segredos))
        intruso = {"nome": "Intruso Falso Lima", "data_nascimento": "2018-02-02",
                   "parentesco": "filho", "sexo": "M", "cpf": cpf_de_teste("Intruso Falso Lima"), "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}
        envio = self._rpc("/adesao/api/enviar", dependentes=[intruso], aceite=True)
        self.assertTrue(envio["ok"], envio)
        [pedido] = self._pedidos(CPF_TITULAR)
        self.assertEqual((pedido.tipo, pedido.troca_celular), ("inclusao", True))
        return pedido, envio

    def _assert_nada_vaza(self, pedido, envio, segredos):
        self.assertFalse(self._vazou(json.dumps(envio, ensure_ascii=False), segredos),
                         "a tela final não diz nada do cadastro: %s" % envio.get("tela"))
        self.assertFalse(envio.get("indicacao"), "o link de indicação diz o nome de quem indica")
        self.assertFalse(envio["assinar"], "nada para assinar")
        self.assertFalse(pedido._gz_termos(), "o termo (nome completo e UC) não nasce")
        self.assertEqual(pedido.estado, "pendente", "na conferência, para a equipe confirmar")
        # Como em produção: a rotina dos termos e a fila rodam.
        self.env["gz.contrato"].sudo()._cron_gz_termos_enviar()
        self._rodar_fila()
        textos = self._ao_atacante()
        self.assertTrue(textos, "a mensagem do envio sai")
        self.assertFalse(self._vazou(" ".join(textos), segredos), textos)
        self.assertTrue(any("confirma a troca de número" in t for t in textos), textos)
        self.assertNotIn("/gz/sign/", " ".join(textos))
        assinar = self.url_open("/adesao/assinar", allow_redirects=False)
        self.assertNotIn("/gz/sign/", assinar.headers.get("Location", ""))
        # O link pessoal da mensagem: a situação, sem nada do cadastro.
        # O token (`secrets.token_urlsafe(24)`: 32 caracteres de [A-Za-z0-9_-]) pode TERMINAR em
        # "_" ou "-": casar o caminho exato, sem `rstrip` (que comia o "_" final do token e fazia o
        # teste falhar ~1 vez em 64, na integração da 1710d).
        links = re.findall(r"/adesao/r/\d+/[A-Za-z0-9_-]{32}", " ".join(textos))
        self.assertTrue(links, "a mensagem do envio leva o link pessoal: %s" % textos)
        for link in links:
            self.url_open(link)
            opcoes = self._rpc("/adesao/api/opcoes")
            self.assertFalse(self._vazou(json.dumps(opcoes, ensure_ascii=False), segredos), opcoes)
            self.assertFalse(opcoes["pedido"]["assinar"])
        self.assertTrue(pedido.gz_troca_a_confirmar)

    def test_c1_1_a6_titular_sem_celular_sem_termo_ate_a_troca_confirmada(self):
        """O ataque do auditor (A6, titular SEM celular): até a confirmação, nenhuma tela, mensagem,
        assinatura ou termo com dado do cadastro, e o Aprovar recusa. A secretária confirma a troca
        ("Troca de celular confirmada"): o celular entra no cadastro, o termo nasce e o "assinar"
        vai ao celular novo; assinado, aprova. c1: tela e WhatsApp com "Marina", termo de inclusão
        com o nome e a UC, assinado pelo celular do atacante."""
        segredos = self._familia()
        contato_de_teste(self.titular, phone=False)
        pedido, envio = self._inclusao_do_atacante(segredos)
        self._assert_nada_vaza(pedido, envio, segredos)
        with self.assertRaisesRegex(UserError, "Troca de celular a confirmar"):
            pedido.with_user(self.secretaria).action_aprovar()
        self.assertFalse(pedido.vinculo_ids.filtered("ativo"))
        self.titular.invalidate_recordset()
        self.assertFalse(self.titular.phone, "nada no cadastro antes da confirmação")
        # A equipe falou com a titular: é dela.
        self.enviados.clear()
        pedido.with_user(self.secretaria).action_gz_confirmar_troca()
        self.env.invalidate_all()
        self.assertIn("991234567", _digitos(self.titular.phone), "o celular entra no cadastro")
        self.assertEqual(pedido.troca_confirmada_por_id, self.secretaria)
        self.assertFalse(pedido.gz_troca_a_confirmar)
        self.assertIn("Troca de celular confirmada com o titular por", self._corpos(self.titular))
        self._em_assinatura(pedido)
        self.assertEqual(pedido.estado, "aguardando_assinatura")
        assinar = pedido.envio_ids.filtered(lambda e: e.momento == "assinar")
        self.assertEqual(len(assinar), 1)
        self._rodar_fila()
        self.assertEqual((assinar.estado, assinar.destino_final), ("enviado", "4567"),
                         "o \"assinar\" vai ao celular novo, já confirmado")
        self._assinar(pedido, "Marina Souza Lima")
        self.assertEqual(pedido.estado, "pendente")
        pedido.with_user(self.secretaria).action_aprovar()
        self.env.invalidate_all()
        self.assertEqual(pedido.estado, "concluida")
        self.assertTrue(pedido.vinculo_ids.ativo)

    def test_c1_1_nao_tenho_mais_esse_numero_e_encerrar_sem_dizer_o_nome(self):
        """O ataque do auditor ("não tenho mais esse número", titular COM celular): nada vaza, o
        Aprovar recusa, o celular dela fica; a equipe encerra (não é a titular) e a mensagem ao
        celular do pedido também não diz o nome. c1: "Marina, …" e o termo para assinar."""
        segredos = self._familia()
        pedido, envio = self._inclusao_do_atacante(segredos)
        self._assert_nada_vaza(pedido, envio, segredos)
        with self.assertRaisesRegex(UserError, "Troca de celular a confirmar"):
            pedido.action_aprovar()
        self.assertEqual(self.titular.phone, "+55 48 99988-7766")
        self.enviados.clear()
        pedido._gz_encerrar("A titular não reconhece o pedido.", momento="cancelado")
        self._rodar_fila()
        textos = self._ao_atacante()
        self.assertTrue(any("encerrado" in t for t in textos), textos)
        self.assertFalse(self._vazou(" ".join(textos), segredos), textos)

    def test_c1_1_alterar_antes_da_confirmacao_nao_gera_termo(self):
        """Quem fez o pedido com a troca altera pelo link pessoal (código no celular dele): a
        alteração também não gera termo nem diz o nome. c1: o termo era refeito."""
        segredos = self._familia()
        pedido, _envio = self._inclusao_do_atacante(segredos)
        self._novo_navegador()
        self.url_open(re.sub(r"^https?://[^/]+", "", pedido._gz_link_acompanhar()),
                      allow_redirects=False)
        enviado = self._rpc("/adesao/api/pedido/codigo_enviar")
        self.assertTrue(enviado["ok"], enviado)
        info = self._rpc("/adesao/api/pedido/codigo", codigo=self._codigo())
        self.assertTrue(info["ok"], info)
        self.assertFalse(self._vazou(json.dumps(info, ensure_ascii=False), segredos), info)
        linha = pedido.dependente_ids[:1]
        r = self._rpc("/adesao/api/pedido/salvar", aceite=True, dependentes=[
            {"id": linha.id, "nome": "Intruso Falso Lima", "data_nascimento": "2018-02-02",
             "parentesco": "filho", "sexo": "M", "cpf": cpf_de_teste("Intruso Falso Lima"), "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"},
            {"nome": "Outro Falso Lima", "data_nascimento": "2019-02-02", "parentesco": "filho",
             "sexo": "M", "cpf": cpf_de_teste("Outro Falso Lima"), "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}])
        self.assertTrue(r.get("mudou"), r)
        self.env.invalidate_all()
        self.assertFalse(pedido._gz_termos(), "a alteração não gera termo antes da confirmação")
        self.assertFalse(r["assinar"])
        self.assertFalse(self._vazou(json.dumps(r, ensure_ascii=False), segredos), r)

    def test_c1_1_tela_da_troca(self):
        """O formulário: a faixa "Troca de celular — confirme com o titular antes" e o botão
        "Troca de celular confirmada" (com confirmação) no lugar do Aprovar, para a secretária e a
        recepção. c1: nada disso."""
        from lxml import etree
        recepcao = new_test_user(
            self.env, login="fc5_recepcao", groups="base.group_user,gz_clinica.group_recepcao",
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        for usuario in (self.secretaria, recepcao):
            with self.subTest(usuario=usuario.login):
                arch = etree.fromstring(self.env["gz.clinica.adesao"].with_user(usuario).get_view(
                    view_type="form")["arch"])
                [botao] = arch.xpath("//header/button[@name='action_gz_confirmar_troca']")
                self.assertEqual(botao.get("string"), "Troca de celular confirmada")
                self.assertTrue(botao.get("confirm"))
                self.assertIn("not gz_troca_a_confirmar", botao.get("invisible"))
                [aprovar] = arch.xpath("//header/button[@name='action_aprovar']")
                self.assertIn("gz_troca_a_confirmar", aprovar.get("invisible"))
                self.assertTrue(arch.xpath(
                    "//div[contains(@class, 'alert')][@invisible='not gz_troca_a_confirmar']"
                    "[.//field[@name='gz_troca_a_confirmar']]"))

    def test_c1_4_celular_do_cadastro_passa_por_cima_do_pedido_com_troca(self):
        """C1-4: o atacante (CPF dela, celular dele) deixa um pedido aberto. A dona do CPF, pela
        página, recebe o código no celular DO CADASTRO e segue — o pedido dele se encerra sem
        mensagem, com nota. c1: ela recebia o pedido dele ("em curso", com o final do celular
        dele) e ficava parada."""
        segredos = self._familia()
        atacante, _envio = self._inclusao_do_atacante(segredos)
        self._novo_navegador()
        self.enviados.clear()
        r = self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=self.coop.id)
        self.assertTrue(r["ok"], r)
        self.assertFalse(r.get("em_curso"), "ela não recebe o pedido do atacante")
        self.assertEqual(r["final"], "7766", "o código vai ao celular do cadastro")
        self.assertTrue(self._rpc("/adesao/api/celular", email="titular.fw2@example.com")["ok"])
        info = self._rpc("/adesao/api/codigo", codigo=self._codigo())
        self.assertTrue(info["ok"], info)
        self.env.invalidate_all()
        self.assertEqual(atacante.estado, "cancelada")
        self.assertIn("celular do cadastro", atacante.motivo_pendencia)
        self.assertFalse(atacante.envio_ids.filtered(lambda e: e.momento == "cancelado"),
                         "nenhuma mensagem ao celular do atacante")
        r = self._rpc("/adesao/api/enviar", aceite=True, dependentes=[
            {"nome": "Lia Souza Lima", "data_nascimento": "2016-05-10", "parentesco": "filho",
             "sexo": "F", "cpf": cpf_de_teste("Lia Souza Lima"), "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}])
        self.assertTrue(r["ok"], r)

    def test_c1_4_em_curso_com_troca_nao_mostra_o_final(self):
        """Sem celular no cadastro (ninguém prova), quem digita o CPF vê o pedido em andamento —
        sem os 4 últimos dígitos do celular de quem o fez e sem "alterar" (que mandaria código a
        ele). c1: "final" = o do atacante."""
        segredos = self._familia()
        contato_de_teste(self.titular, phone=False)
        self._inclusao_do_atacante(segredos)
        self._novo_navegador()
        r = self._rpc("/adesao/api/identificar", cpf=CPF_TITULAR, convenio_id=self.coop.id)
        self.assertTrue(r["em_curso"], r)
        self.assertEqual(r["final"], "")
        self.assertFalse(r["pedido"]["alterar"])
        self.assertNotIn("4567", json.dumps(r))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fc5")
class TestFC5Convite(_Assinatura, HttpCase):
    """N4 (reauditoria c1): o convite e o pedido aberto do MESMO CPF com outro titular."""

    def _pre_cadastro_do_cpf(self):
        """O pré-cadastro aberto com o CPF da titular (feito antes de ela virar titular aqui, como
        o S20/M6), esperando a assinatura."""
        pendente = self.env["res.partner"].with_context(
            gz_adesao_cadastro_pendente=marca_do_servidor()).create({
            "name": "Marina Souza Lima", "vat": CPF_TITULAR, "is_paciente": False,
            "gz_cadastro_pendente": True, "phone": "+55 48 98888-0000"})
        return self.Adesao.create({
            "tipo": "cadastro", "estado": "aguardando_assinatura", "cpf": _digitos(CPF_TITULAR),
            "convenio_id": self.coop.id, "company_id": self.unidade.id,
            "titular_id": pendente.id, "titular_criado": True, "t_nome": "Marina Souza Lima",
            "celular": "48988880000", "enviada_em": fields.Datetime.now()})

    def test_n4_convite_nao_abre_o_formulario_que_o_envio_recusaria(self):
        """S20 (`r12_20_22.py`): com o pré-cadastro aberto do mesmo CPF, o convite mostra a situação
        DELE (sem assinar nem alterar por ali) e não abre um segundo pedido. c1: abria o formulário
        de inclusão e o envio recusava ("Já recebemos um pedido deste CPF")."""
        aberto = self._pre_cadastro_do_cpf()
        _convite, link = self.env["gz.clinica.adesao.convite"]._gz_criar(self.vinculo,
                                                                         origem="ficha")
        self.url_open(re.sub(r"^https?://[^/]+", "", link), allow_redirects=False)
        opcoes = self._rpc("/adesao/api/opcoes", pagina="/adesao")
        self.assertNotIn("sessao", opcoes, "nenhum formulário")
        self.assertEqual(opcoes["pedido"]["numero"], aberto.name)
        self.assertFalse(opcoes["pedido"]["assinar"])
        self.assertEqual(self._pedidos(CPF_TITULAR), aberto, "nenhum pedido novo")

    def test_n4_botao_da_ficha_avisa_a_recepcao(self):
        """O botão "Enviar link de inclusão" diz à recepção que o CPF já tem pedido aberto (qual e
        em que situação) em vez de mandar um link que só mostraria esse pedido. c1: mandava."""
        aberto = self._pre_cadastro_do_cpf()
        antes = len(self.chamadas)
        with self.assertRaisesRegex(UserError, r"Já há um pedido aberto com o CPF de .*%s" %
                                    re.escape(aberto.name)):
            self.titular.action_gz_enviar_link_inclusao()
        self.assertEqual(len(self.chamadas), antes, "nada foi ao WhatsApp")

    def test_n4_c1_4_convite_passa_por_cima_do_pedido_com_troca(self):
        """O convite chega ao celular DO CADASTRO: o pedido aberto do mesmo CPF feito com outro
        celular (sem a troca confirmada) se encerra sem mensagem e o formulário abre. c1: o convite
        abria o pedido do outro para alterar (com os "dependentes" dele)."""
        self._ate_o_codigo(CPF_TITULAR, celular=ATACANTE)
        self.assertTrue(self._rpc("/adesao/api/enviar", aceite=True, dependentes=[
            {"nome": "Intruso Falso Lima", "data_nascimento": "2018-02-02", "parentesco": "filho",
             "sexo": "M", "cpf": cpf_de_teste("Intruso Falso Lima"), "nome_mae": "Rosa Pereira Dias", "nome_pai": "Não declarado"}])["ok"])
        [atacante] = self._pedidos(CPF_TITULAR)
        self._novo_navegador()
        _convite, link = self.env["gz.clinica.adesao.convite"]._gz_criar(self.vinculo,
                                                                         origem="ficha")
        self.url_open(re.sub(r"^https?://[^/]+", "", link), allow_redirects=False)
        opcoes = self._rpc("/adesao/api/opcoes", pagina="/adesao")
        self.env.invalidate_all()
        self.assertEqual(atacante.estado, "cancelada")
        self.assertFalse(atacante.envio_ids.filtered(lambda e: e.momento == "cancelado"))
        self.assertIn("sessao", opcoes, "o formulário da titular abre")
        self.assertFalse(opcoes["sessao"].get("edicao"), "um pedido NOVO, não o do outro")
        self.assertNotIn("Intruso", json.dumps(opcoes))


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fc5")
class TestFC5Duplicidade(_Assinatura, HttpCase):
    """N7 (texto) e C1-2 (outra unidade) — a "possível duplicidade" do M5."""

    def _pessoa(self, nome, nascimento):
        return {"nome": nome, "data_nascimento": fields.Date.to_date(nascimento),
                "parentesco": "filho", "sexo": "F", "cpf": False, "telefone": False,
                "email": False, "foto": False,
                # Filiação obrigatória para o dependente que entra pelo site (FF1, 19/10/2026).
                "nome_mae": "Mãe de Teste Souza", "nome_pai": "Pai de Teste Souza"}

    def _inclusao(self, titular, vinculo, celular):
        return self.Adesao.create({
            "titular_id": titular.id, "titular_vinculo_id": vinculo.id,
            "convenio_id": vinculo.convenio_id.id,
            "company_id": vinculo.convenio_id.convenio_company_id.id,
            "cpf": _digitos(titular.vat), "estado": "identificada", "celular": celular,
            "identificada_em": fields.Datetime.now()})

    def test_n7_c1_2_duplicidade_so_cita_o_que_e_da_unidade(self):
        """O mesmo bebê pela mãe (unidade A) e pelo pai (unidade B, outro convênio): o alerta do
        pai diz "em outra unidade", sem o número do pedido da A; dois pedidos da MESMA unidade
        dizem "no pedido AUT/…" (e nunca "em o"). c1: "já aparece em o pedido AUT/… (da outra
        unidade)", lido pela secretária da B."""
        hoje = fields.Date.context_today(self.env.user)
        mae = self._inclusao(self.titular, self.vinculo, "48999887766")
        mae._gz_incluir([self._pessoa("Heitor Recém Nascido", hoje)])
        pai_b, vinculo_b = self._cenario(self.env, cpf="111.444.777-35", sufixo=" B")
        pai = self._inclusao(pai_b, vinculo_b, "48999881234")
        pai._gz_incluir([self._pessoa("HEITOR RECEM  NASCIDO", hoje)])
        self.assertIn("Possível duplicidade", pai.alertas)
        self.assertIn("já aparece em outra unidade", pai.alertas)
        self.assertNotIn(mae.name, pai.alertas, "o número do pedido de outra unidade não aparece")
        self.assertNotIn(mae.name, pai.dependente_ids.motivo or "")
        # Na mesma unidade: o número do pedido, em português.
        tio, vinculo_tio = self._cenario(self.env, cpf=_cpf(529982851), sufixo=" Tio")
        vinculo_tio.convenio_id.convenio_company_id = self.unidade
        tia = self._inclusao(tio, vinculo_tio, "48999885678")
        tia._gz_incluir([self._pessoa("Heitor Recem Nascido", hoje)])
        self.assertIn("no pedido %s" % mae.name, tia.alertas)
        self.assertNotIn(" em o ", tia.alertas)
        self.assertNotIn(pai.name, tia.alertas, "o pedido do pai é de outra unidade")


@tagged("post_install", "-at_install", "gz_adesao_up", "gz_up_fc5")
class TestFC5Rotinas(TransactionCase, _Base):
    """N2, N10, N9 (migração), C1-3 e o aviso de queda do WhatsApp (ponte do Whats MKT)."""

    def setUp(self):
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.titular, self.vinculo = self._cenario(self.env)
        self.convenio = self.vinculo.convenio_id
        self.unidade = self.convenio.convenio_company_id
        self.unidade.partner_id.tz = FUSO
        self.unidade.write({"gz_adesao_nome_unidade": "Convsul FC5",
                            "gz_adesao_whatsapp_recepcao": "48 99111-2222",
                            "gz_adesao_janela_inicio": 8.0, "gz_adesao_janela_fim": 20.0})
        self.Adesao = self.env["gz.clinica.adesao"].sudo()
        self.tipo = self.env["gz.contrato.tipo"].create({"name": "Termo FC5", "codigo": "TFC5"})
        self.ICP = self.env["ir.config_parameter"].sudo()
        self.ICP.search([("key", "like", "wl.conexao_%")]).unlink()
        self.admin = self.env.ref("base.user_admin")
        self.envios = []
        self.respostas = []
        trava = patch(ENVIO, side_effect=self._falso_envio)
        trava.start()
        self.addCleanup(trava.stop)

    def _falso_envio(self, env, fone, texto, source="generic", finalidade="geral", **_fw1):
        self.envios.append({"fone": fone, "texto": texto, "fonte": source or ""})
        resposta = self.respostas.pop(0) if self.respostas else "sent"
        if isinstance(resposta, dict):
            return dict(resposta, phone=fone)
        return {"status": resposta, "phone": fone}

    def _pedido(self, estado, cpf="52998224725", termo=False, **vals):
        dados = {"titular_id": self.titular.id, "titular_vinculo_id": self.vinculo.id,
                 "convenio_id": self.convenio.id, "company_id": self.unidade.id, "cpf": cpf,
                 "tipo": "inclusao", "estado": estado, "celular": "48999887766"}
        dados.update(vals)
        pedido = self.Adesao.create(dados)
        if termo:
            contrato = self.env["gz.contrato"].sudo().create({
                "tipo_id": self.tipo.id, "company_id": self.unidade.id,
                "parte_ids": [(0, 0, {"papel": "contratante", "nome": "Marina Souza Lima"})]})
            pedido.termo_ids = [(4, contrato.id)]
        return pedido

    def _rodar(self):
        self.env["gz.clinica.adesao"]._cron_envios()

    def _ligar(self, pedido):
        pedido.invalidate_recordset(["activity_ids"])
        return pedido.activity_ids.filtered(lambda a: (a.summary or "").startswith("Ligar"))

    def _aviso_admin(self):
        return self.env["mail.activity"].sudo().search([
            ("res_model", "=", "res.partner"), ("res_id", "=", self.admin.partner_id.id),
            ("summary", "=", AVISO_ADMIN)])

    # ── N2: a janela do fato automático ──────────────────────────────────
    def test_n2_encerramento_automatico_espera_a_janela(self):
        """A rotina dos 30 dias roda às 2h locais: o pedido se encerra, mas o WhatsApp "foi
        encerrado… refaça" espera as 8h da unidade. O encerramento pela equipe, à mesma hora, sai
        na hora (como hoje). c1: as duas saíam às 2h."""
        madrugada = datetime(2026, 10, 15, 5, 0)                    # 02h em São Paulo
        velho = madrugada - timedelta(days=31)
        parado = self._pedido("aguardando_assinatura", cpf="11144477735", termo=True,
                              enviada_em=velho, primeiro_envio_em=velho)
        equipe = self._pedido("pendente", cpf="22255588846")
        with freeze_time(madrugada):
            self.assertEqual(self.Adesao._cron_encerrar_sem_assinatura(), 1)
            equipe._gz_encerrar("A família desistiu.", momento="cancelado")
            self._rodar()
        automatico = parado.envio_ids.filtered(lambda e: e.momento == "cancelado")
        da_equipe = equipe.envio_ids.filtered(lambda e: e.momento == "cancelado")
        self.assertEqual(parado.estado, "cancelada", "o pedido se encerra na hora")
        self.assertEqual(automatico.estado, "pendente", "a mensagem automática espera")
        self.assertEqual(automatico.proxima_em, datetime(2026, 10, 15, 11, 0), "às 8h locais")
        self.assertEqual(da_equipe.estado, "enviado", "a da equipe sai na hora")
        with freeze_time("2026-10-15 11:01:00"):
            self._rodar()
        self.assertEqual(automatico.estado, "enviado")
        self.assertIn("refazer o pedido", self.envios[-1]["texto"])

    # ── N10: o par antigo de pedidos do mesmo CPF ───────────────────────
    def test_n10_par_do_mesmo_cpf_encerra_sem_mandar_refaca(self):
        """R5: dois pedidos abertos do mesmo CPF (de antes da regra do pedido único). O mais
        antigo, parado há 40 dias, se encerra calado — só a nota diz por quê —, e o outro segue. E
        a mensagem automática que esperava a janela não sai se, nesse meio-tempo, o CPF abriu outro
        pedido. c1: "refaça quando quiser" a quem já seguia no outro."""
        agora = datetime(2026, 10, 15, 14, 0)                       # 11h locais
        velho = self._pedido("aguardando_assinatura", cpf="33366699957", termo=True,
                             enviada_em=agora - timedelta(days=40),
                             primeiro_envio_em=agora - timedelta(days=40))
        novo = self._pedido("aguardando_assinatura", cpf="33366699957", termo=True,
                            enviada_em=agora - timedelta(days=2))
        with freeze_time(agora):
            self.assertEqual(self.Adesao._cron_encerrar_sem_assinatura(), 1)
            self._rodar()
        self.assertEqual((velho.estado, novo.estado), ("cancelada", "aguardando_assinatura"))
        self.assertFalse(velho.envio_ids.filtered(lambda e: e.momento == "cancelado"))
        self.assertFalse(self.envios, "nenhuma mensagem")
        self.assertIn(novo.name, velho.motivo_pendencia)
        self.assertIn("não foi avisada", velho.motivo_pendencia)
        # Encerrado de madrugada (mensagem esperando a janela) e, antes das 8h, um pedido novo.
        madrugada = datetime(2026, 10, 16, 5, 0)
        sozinho = self._pedido("aguardando_assinatura", cpf="44477700068", termo=True,
                               enviada_em=madrugada - timedelta(days=31),
                               primeiro_envio_em=madrugada - timedelta(days=31))
        with freeze_time(madrugada):
            self.Adesao._cron_encerrar_sem_assinatura()
        aviso = sozinho.envio_ids.filtered(lambda e: e.momento == "cancelado")
        self._pedido("pendente", cpf="44477700068")
        with freeze_time("2026-10-16 11:05:00"):
            self._rodar()
        self.assertEqual(aviso.estado, "cancelado", "\"refaça\" a quem já refez não vale mais")

    # ── N9: migração do aviso já resolvido ──────────────────────────────
    def test_n9_migracao_apaga_o_aviso_cuja_mensagem_seguinte_chegou(self):
        """O pedido 11 do banco do auditor: aberto, com "Aviso não entregue" e "Ligar", e uma
        mensagem ao associado ENTREGUE depois da que falhou (de antes da c1, que só limpava dali
        para frente). A migração apaga o aviso e fecha as "Ligar"; quem não teve entrega depois, ou
        só teve WhatsApp à equipe, fica. c1: a migração não existia."""
        resolvido = self._pedido("aguardando_assinatura", termo=True)
        resolvido._gz_avisar("recebido")._gz_resultado({"status": "sem_destino"})
        depois = resolvido._gz_avisar("assinar", chave="assinar:antigo", imediato=True)
        depois.write({"estado": "enviado", "enviado_em": fields.Datetime.now()})  # como antes
        parado = self._pedido("aguardando_assinatura", cpf="11144477735", termo=True)
        parado._gz_avisar("recebido")._gz_resultado({"status": "sem_destino"})
        self.assertTrue(resolvido.aviso_falhou and self._ligar(resolvido))
        modulo = _migracao()
        modulo.migrate(self.env.cr, "19.0.5.10.0")
        self.env.invalidate_all()
        self.assertFalse(resolvido.aviso_falhou)
        self.assertFalse(self._ligar(resolvido), "as tarefas Ligar se fecham")
        self.assertIn("Aviso não entregue resolvido", " ".join(resolvido.message_ids.mapped("body")))
        self.assertTrue(parado.aviso_falhou, "sem entrega depois: fica")
        self.assertTrue(self._ligar(parado))
        modulo.migrate(self.env.cr, "19.0.5.10.0")              # idempotente
        self.assertTrue(parado.aviso_falhou)

    def test_c1_1_migracao_troca_sem_assinatura_volta_a_esperar_a_confirmacao(self):
        """Pedidos de inclusão com troca de celular já abertos: o termo ainda não assinado é
        cancelado e o pedido volta à conferência para a troca ser confirmada, sem mensagem; o que
        já foi assinado não muda. c1: a migração não existia."""
        a_assinar = self._pedido("aguardando_assinatura", termo=True, troca_celular=True,
                                 celular="48991234567", enviada_em=fields.Datetime.now())
        termo = a_assinar.termo_ids
        assinado = self._pedido("pendente", cpf="11144477735", termo=True, troca_celular=True,
                                celular="48991234567")
        assinado.termo_ids.write({"estado": "assinado"})
        Envio = self.env["gz.clinica.adesao.envio"].sudo()
        antes = Envio.search([])
        _migracao().migrate(self.env.cr, "19.0.5.10.0")
        self.env.invalidate_all()
        self.assertEqual(termo.estado, "cancelado", "o termo não assinado para de valer")
        self.assertEqual(a_assinar.estado, "pendente")
        self.assertTrue(a_assinar.gz_troca_a_confirmar)
        self.assertIn("Troca de celular confirmada", " ".join(a_assinar.message_ids.mapped("body")))
        self.assertEqual(assinado.termo_ids.estado, "assinado", "o assinado não muda")
        self.assertFalse(Envio.search([]) - antes, "a migração não manda mensagem")
        with self.assertRaisesRegex(UserError, "Troca de celular a confirmar"):
            assinado.action_aprovar()

    # ── C1-3: install_mode da RPC ───────────────────────────────────────
    def test_c1_3_install_mode_na_rpc_nao_desliga_a_coerencia(self):
        """O contexto da RPC é do cliente: com `install_mode` nele, o admin gravava a secretária da
        A como responsável da B (sem a B) e a configuração incoerente ficava. Agora só a carga de
        dados (superusuário) vira aviso. c1: passava."""
        unidade_b = self.env["res.company"].create({"name": "Unidade B (FC5)"})
        secretaria = new_test_user(
            self.env, login="fc5_sec_a", groups="gz_clinica_adesao.group_conferencia",
            company_id=self.unidade.id, company_ids=[(6, 0, self.unidade.ids)])
        admin = self.admin
        admin.write({"company_ids": [(4, unidade_b.id)]})
        with self.assertRaisesRegex(ValidationError, "Empresas permitidas"):
            unidade_b.with_user(admin).with_context(install_mode=True).write(
                {"gz_adesao_responsavel_ids": [(4, secretaria.id)]})

    # ── INFO: a queda passageira do WhatsApp não abre atividade ─────────
    def test_queda_passageira_nao_abre_atividade_e_a_longa_abre_uma(self):
        """A Evolution oscila (close 428 / open em 3 minutos): a fila pausa, mas nenhuma atividade
        nasce. Queda que passa de 10 minutos: UMA atividade (com o motivo da queda); voltou, ela se
        fecha. c1: uma atividade aberta e fechada a cada oscilação."""
        Conexao = self.env["wl.conexao"]
        with mute_logger(LOG_CONEXAO, LOG_FILA):
            for minuto in (0, 4, 8):
                with freeze_time(datetime(2026, 10, 15, 13, minuto)):
                    Conexao._wl_conexao_evento("close", codigo=428)
                    self.assertTrue(Conexao._wl_desconectado(), "a fila pausa na hora")
                    self._rodar()
                with freeze_time(datetime(2026, 10, 15, 13, minuto + 3)):
                    Conexao._wl_conexao_evento("open")
            self.assertFalse(self._aviso_admin(), "oscilação: nenhuma atividade")
            criadas = self.env["mail.activity"].sudo().with_context(active_test=False).search_count(
                [("summary", "=", AVISO_ADMIN)])
            self.assertEqual(criadas, 0)
            with freeze_time(datetime(2026, 10, 15, 14, 0)):
                Conexao._wl_conexao_evento("close", codigo=401)
                self._rodar()
            self.assertFalse(self._aviso_admin(), "5 minutos ainda não")
            with freeze_time(datetime(2026, 10, 15, 14, 5)):
                self._rodar()
            self.assertFalse(self._aviso_admin())
            with freeze_time(datetime(2026, 10, 15, 14, 11)):
                self._rodar()
                self._rodar()
            aviso = self._aviso_admin()
            self.assertEqual(len(aviso), 1, "a queda longa: uma atividade")
            self.assertIn("QR Code", aviso.note)
            with freeze_time(datetime(2026, 10, 15, 14, 30)):
                Conexao._wl_conexao_evento("open")
            self.assertFalse(self._aviso_admin(), "voltou: a atividade se fecha")

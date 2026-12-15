# -*- coding: utf-8 -*-
"""Obra 0811 (lote N2a) — a ponte dos termos com a troca do contato e a espera de 7 dias
(ENG-CONTATO-5/-6, §2.4 e §2.12; SEG-2; BUG-08).

* a troca do contato do titular (pelo `gz_clinica`, `_gz_atualizar_contato`) leva os termos ainda
  não assinados e as assinaturas pendentes ao contato NOVO: parte e signatário com o contato novo,
  link antigo morto, link novo ao celular novo;
* o termo de CANCELAMENTO fica sem reenvio na espera de 7 dias, não se assina pelo link (o
  `gz_sign` ouve `_gz_sign_bloqueio`) e não sai pelo envio (`envio_erro`); a inclusão, a exclusão e
  o aditivo que troca a UC seguem (conselho V3, BUG-03); no 8º dia, liberado;
* a pessoa com as mensagens suspensas (falecimento informado) não recebe termo, não assina pelo
  link e não recebe o link do `gz_sign`.

Vermelhos contra a base 0811 (`c0735d9`): a ponte não existia — a troca não tocava termo nem
assinatura, e nada esperava os 7 dias. Rodar: --test-tags /gz_contratos_clinica:TestContatoPonte
"""
import secrets
from datetime import timedelta
from unittest.mock import MagicMock, patch

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import freeze_time
from odoo.tools import mute_logger

from odoo.addons.gz_clinica.tests.comum import GzClinicaTestCase
from odoo.addons.gz_sign import log_tokens

from .test_termos import _ligar_termos

REQ = "odoo.addons.gz_sign.models.gz_sign_seguranca.GzSignRequestSeguranca"
#: a FRONTEIRA do provedor de WhatsApp (o aviso ao contato antigo da troca sai por ela)
PROVEDOR = "odoo.addons.whatsapp_mkt.models.wl_provider.get_provider"
CELULAR_ANTIGO = "+55 48 99977-0001"
CELULAR_NOVO = "48988770002"
FINAL_NOVO = "988770002"


@tagged("post_install", "-at_install", "gz_termos", "gz_obra_0811")
class TestContatoPonte(GzClinicaTestCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _ligar_termos(cls.env)
        icp = cls.env["ir.config_parameter"].sudo()
        icp.set_param("gz_whatsapp.modo_envio", "normal")
        icp.set_param("gz_sign.link_whatsapp", "True")
        icp.set_param("gz_sign.validade_dias", "0")      # o link sem prazo: o 8º dia não vence
        cls.Vinculo = cls.env["gz.clinica.paciente.convenio"]
        cls.Contrato = cls.env["gz.contrato"]
        cls.convenio = cls.env["res.partner"].create({
            "name": "Cooperativa (ponte do contato)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 36.0, "valor_dependente": 18.0})
        cls.env["gz.clinica.plano.comercial"].create({
            "name": "Plano ponte do contato", "convenio_id": cls.convenio.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 10, "permanencia_meses": 12,
            "trocas_periodo_meses": 12, "dependentes_max": 5})

    def setUp(self):
        super().setUp()
        self.whatsapp = []

        def enviar(pedido, telefone, texto, origem, motivos=None, classificado=None):
            self.whatsapp.append((telefone, texto, origem))
            return True
        # Revisão 1 (Minor 2): o aviso ao contato ANTIGO da troca sai pelo provedor de verdade
        # (`whatsapp_direto`); sem este remendo na fronteira, a falha de rede abria o disjuntor em
        # memória do `whatsapp_mkt` (`_DISJUNTOR`), que o rollback não desfaz.
        self.provedor = MagicMock()
        self.provedor.send_text.return_value = {"provider_message_id": "ponte-0811"}
        for remendo in (patch(REQ + "._gz_whatsapp_configurado", return_value=True),
                        patch(REQ + "._gz_whatsapp_enviar", side_effect=enviar, autospec=True),
                        patch(PROVEDOR, return_value=self.provedor)):
            remendo.start()
            self.addCleanup(remendo.stop)
        self.titular = self._gz_paciente(
            "Titular Ponte Contato", vat="529.982.247-25", email="ponte@contato.test",
            phone=CELULAR_ANTIGO)
        self.v_tit = self.Vinculo.create({
            "paciente_id": self.titular.id, "convenio_id": self.convenio.id,
            "numero_identificacao": "UC-PONTE"})
        self.adesao = self.Contrato.search([("vinculo_id", "=", self.v_tit.id)], limit=1)
        self._enviar()

    # ── auxiliares ──────────────────────────────────────────────────────
    def _enviar(self):
        self.Contrato._cron_gz_termos_enviar()

    def _trocar(self, celular=CELULAR_NOVO, email=None):
        """A troca confirmada pelo caminho do `gz_clinica` (a prova do pedido aplica na hora): o
        gancho `_gz_contato_trocado` roda como em produção."""
        return self.titular._gz_atualizar_contato(
            celular=celular, email=email, autor=self.env.user, unidade=self.env.company,
            como="aprovacao", prova={"ref": "teste,1", "nome": "TESTE", "texto": "teste da ponte",
                                     "celular": celular, "email": email})

    def _tipo_versao(self, evento):
        tipo = self.env.ref("gz_contratos_clinica.tipo_termo_%s" % evento)
        modelo = self.env.ref("gz_contratos_clinica.modelo_termo_%s" % evento)
        return tipo, modelo.versao_atual_id

    def _termo(self, evento, deps=None):
        tipo, versao = self._tipo_versao(evento)
        return self.v_tit.sudo()._gz_termo_criar(tipo, versao, self.v_tit,
                                                 deps or self.Vinculo.browse())

    def _dep(self, nome):
        return self.Vinculo.create({
            "paciente_id": self._gz_paciente(nome).id, "convenio_id": self.convenio.id,
            "tipo_titularidade": "dependente", "titular_id": self.titular.id,
            "numero_identificacao": "UC-PONTE"})

    def _aditivo_uc(self):
        resumo = [{"quem": "Titular", "rotulo": "UC (conta de luz)", "antes": "UC-PONTE",
                   "depois": "55443322"}]
        return self.v_tit._gz_termo_aditivo(
            {"titular": {}, "uc": {"de": "UC-PONTE", "para": "55443322"}, "rotulos": ["UC"]},
            resumo, original=self.adesao)

    # ── a troca leva o termo pendente ao contato novo ────────────────────
    def test_termo_pendente_vai_ao_contato_novo_e_o_link_antigo_morre(self):
        self.assertEqual(self.adesao.estado, "em_assinatura", self.adesao.envio_erro)
        signatario = self.adesao.request_id.signatario_ids
        self.assertIn("99977-0001", signatario.telefone)
        link_antigo = signatario._gz_gerar_token()
        self.whatsapp.clear()

        troca = self._trocar()

        self.assertEqual(troca.estado, "confirmada")
        self.assertEqual(signatario.telefone, self.titular.phone, "o signatário: o celular novo")
        self.assertIn(FINAL_NOVO[-4:], signatario.telefone.replace("-", ""))
        parte = self.adesao.parte_ids.filtered(lambda p: p.papel == "contratante")
        self.assertEqual(parte.telefone, self.titular.phone, "a parte do termo: o celular novo")
        self.assertEqual(parte.email, "ponte@contato.test", "o e-mail não mudou")
        self.assertFalse(signatario._gz_por_token(link_antigo), "o link antigo não abre mais")
        self.assertTrue(signatario.sudo().token_hash, "link novo")
        links = [(fone, texto) for fone, texto, origem in self.whatsapp
                 if origem == "gz_sign_link"]
        self.assertEqual([fone for fone, _t in links], [self.titular.phone],
                         "o link novo vai ao celular NOVO")
        self.assertIn("/gz/sign/", links[0][1])
        trilha = self.adesao.request_id.log_ids.filtered(lambda l: l.acao == "contato")
        self.assertIn(troca.name, trilha.notas)
        self.assertNotIn("99977", trilha.notas, "a trilha não leva o celular antigo")
        self.assertIn("link novo ao contato novo", troca.revogados or "")
        # Revisão 1 (Minor 2): o aviso ao contato ANTIGO (núcleo) passou pela fronteira remendada
        # do provedor — nada de rede, nada de disjuntor aberto pelo teste
        destinos = ["".join(c for c in str(chamada.args[0]) if c.isdigit())
                    for chamada in self.provedor.send_text.call_args_list]
        self.assertTrue(any(d.endswith("999770001") for d in destinos), destinos)

    def test_termo_ainda_nao_enviado_sai_para_o_contato_novo(self):
        dep = self._dep("Dependente Ponte")
        inclusao = self.Contrato.search([("dependente_vinculo_ids", "in", dep.ids)], limit=1)
        self.assertEqual(inclusao.estado, "rascunho")

        self._trocar(email="novo@contato.test")

        parte = inclusao.parte_ids.filtered(lambda p: p.papel == "contratante")
        self.assertEqual((parte.telefone, parte.email), (self.titular.phone, "novo@contato.test"))
        self.whatsapp.clear()
        self._enviar()
        self.assertEqual(inclusao.estado, "em_assinatura", inclusao.envio_erro)
        self.assertEqual(inclusao.request_id.signatario_ids.mapped("email"), ["novo@contato.test"])
        self.assertEqual([f for f, _t, o in self.whatsapp if o == "gz_sign_link"],
                         [self.titular.phone])

    # ── a espera de 7 dias nos termos de alto impacto ───────────────────
    def test_alto_impacto_espera_7_dias_e_a_inclusao_nao(self):
        """Conselho V3 (BUG-03, "espera em 5 ações"): só o CANCELAMENTO (dinheiro) espera os 7
        dias; a exclusão e a troca de UC seguem pelo link na hora, como a inclusão — também na
        trilha do `gz_sign`, que decide se o link é retido."""
        dep_fica, dep_sai = self._dep("Dependente Fica"), self._dep("Dependente Sai")
        inclusao = self.Contrato.search([("dependente_vinculo_ids", "in", dep_fica.ids)], limit=1)
        exclusao = self._termo("exclusao", dep_sai)
        aditivo = self._aditivo_uc()
        termos = {"cancelar": self._termo("cancelamento")}
        self._enviar()
        for acao, termo in dict(termos, excluir=exclusao, trocar_uc=aditivo).items():
            with self.subTest(acao=acao):
                self.assertEqual(termo._gz_acao_alto_impacto(), acao)
                self.assertEqual(termo.estado, "em_assinatura", termo.envio_erro)
        self.assertFalse(inclusao._gz_acao_alto_impacto())
        self.assertEqual(inclusao.estado, "em_assinatura", inclusao.envio_erro)

        troca = self._trocar()

        for termo in (exclusao, aditivo, inclusao):
            with self.subTest(sem_espera=termo.tipo_id.name):
                assinante = termo.request_id.signatario_ids
                self.assertTrue(assinante.sudo().token_hash, "o link novo vai ao contato novo")
                self.assertEqual(assinante._gz_link_valido(), (True, ""))
                self.assertFalse(termo._gz_sign_bloqueio_equipe(
                    termo.request_id, assinante), "a trilha não retém")

        for acao, termo in termos.items():
            with self.subTest(acao=acao):
                signatario = termo.request_id.signatario_ids
                self.assertFalse(signatario.sudo().token_hash, "link derrubado e NÃO reenviado")
                self.assertFalse(signatario.link_enviado_em, "o lembrete diário também não")
                pode, motivo = signatario._gz_link_valido()
                self.assertFalse(pode, "%s não se assina pelo link na espera" % acao)
                self.assertIn("Por segurança", motivo)
                self.assertNotIn("carência", motivo.lower())
                self.assertIn(troca.name, "\n".join(termo.message_ids.mapped("body")),
                              "a nota à equipe")
        self.assertIn("sem reenvio por segurança", troca.revogados)
        # Revisão 1 (Minor 8): a nota à equipe e o registro da troca não levam o contato antigo
        notas = "\n".join(str(corpo) for termo in termos.values()
                          for corpo in termo.message_ids.mapped("body"))
        self.assertIn("Espera de segurança depois da troca de contato", notas)
        for antigo in ("99977", "99977-0001"):
            self.assertNotIn(antigo, notas)
            self.assertNotIn(antigo, troca.revogados)
        retidos = self.env["gz.sign.log"].search([
            ("request_id", "in", [t.request_id.id for t in termos.values()]),
            ("acao", "=", "retido")])
        self.assertFalse(retidos, "na troca o link nem é tentado: o ato é o da troca, com a nota")

        with freeze_time(fields.Datetime.now() + timedelta(days=8)):
            for acao, termo in termos.items():
                with self.subTest(acao=acao, dia=8):
                    self.assertEqual(termo.request_id.signatario_ids._gz_link_valido(),
                                     (True, ""))

    def test_alto_impacto_nao_sai_na_espera(self):
        """Na espera, o cancelamento não sai pelo link; o aditivo da troca de UC sai (conselho V3:
        só o cancelamento espera)."""
        self._trocar()
        aditivo = self._aditivo_uc()
        cancelamento = self._termo("cancelamento")
        self._enviar()
        self.assertNotEqual(cancelamento.estado, "em_assinatura")
        self.assertFalse(cancelamento.request_id, "nem o pedido de assinatura nasce")
        self.assertIn("só aqui no balcão, com a pessoa presente", cancelamento.envio_erro or "")
        self.assertEqual(aditivo.estado, "em_assinatura", aditivo.envio_erro)
        with freeze_time(fields.Datetime.now() + timedelta(days=8)):
            cancelamento._gz_termo_enviar_agora()
        self.assertEqual(cancelamento.estado, "em_assinatura", "no 8º dia, sai: %s"
                         % cancelamento.envio_erro)

    def test_reenviar_termo_na_espera_recusa_com_o_motivo(self):
        """O "Reenviar termo" do convênio (o cancelamento à espera da assinatura) não diz
        "reenviado" sem mandar nada: recusa com o motivo."""
        self.v_tit.ativo = False
        cancelamento = self.v_tit.gz_termo_contrato_id
        self._enviar()
        self.assertEqual(cancelamento.tipo_id, self._tipo_versao("cancelamento")[0])
        self.assertEqual(cancelamento.estado, "em_assinatura", cancelamento.envio_erro)
        self._trocar()
        self.whatsapp.clear()
        with self.assertRaisesRegex(UserError, "só aqui no balcão"):
            self.v_tit._gz_termo_reenviar()
        self.assertFalse(self.whatsapp)
        with freeze_time(fields.Datetime.now() + timedelta(days=8)):
            self.v_tit._gz_termo_reenviar()
        self.assertEqual([f for f, _t, o in self.whatsapp if o == "gz_sign_link"],
                         [self.titular.phone], "no 8º dia, o link vai ao contato NOVO")

    # ── quem não recebe mensagens ──────────────────────────────────────
    def test_mensagens_suspensas_nada_sai_e_o_link_nao_assina(self):
        # ontem: o "hoje" do teste pode já ser amanhã em UTC (a unidade confere pelo dia dela)
        self.titular._gz_registrar_falecimento(fields.Date.today() - timedelta(days=1),
                                               self.env.user, self.env.company)
        signatario = self.adesao.request_id.signatario_ids
        pode, motivo = signatario._gz_link_valido()
        self.assertFalse(pode)
        self.assertNotIn("falec", motivo.lower(), "a página pública não diz por quê")
        self.whatsapp.clear()
        self.adesao.request_id.action_reenviar()
        self.assertFalse([f for f, _t, o in self.whatsapp if o == "gz_sign_link"],
                         "o link não vai a quem está com as mensagens suspensas")
        dep = self._dep("Dependente Depois")
        inclusao = self.Contrato.search([("dependente_vinculo_ids", "in", dep.ids)], limit=1)
        self._enviar()
        self.assertFalse(inclusao.request_id)
        self.assertIn("estão suspensas", inclusao.envio_erro or "")

    # ── revisão 1: outra empresa, pedido vencido, reenvio que falha ─────
    def test_termo_de_outra_unidade_tambem_acompanha_a_troca(self):
        """Revisão 1 (Minor 8): a troca feita numa unidade leva junto o termo de OUTRA das cinco
        empresas (as buscas da ponte são pelo contato, em `sudo`)."""
        outra = self.env["res.company"].create({
            "name": "Unidade B (ponte do contato)", "phone": "(48) 3431-0099",
            "email": "b.ponte@example.com"})
        coop_b = self.env["res.partner"].create({
            "name": "Cooperativa B (ponte do contato)", "is_company": True, "is_convenio": True,
            "valor_mensalidade": 30.0, "valor_dependente": 15.0,
            "convenio_company_id": outra.id})
        self.env["gz.clinica.plano.comercial"].create({
            "name": "Plano B (ponte do contato)", "convenio_id": coop_b.id,
            "vigencia_inicio": "2020-01-01", "trocas_max": 10, "permanencia_meses": 12,
            "trocas_periodo_meses": 12, "dependentes_max": 5})
        v_b = self.Vinculo.create({"paciente_id": self.titular.id, "convenio_id": coop_b.id,
                                   "numero_identificacao": "UC-PONTE-B"})
        termo_b = self.Contrato.search([("vinculo_id", "=", v_b.id)], limit=1)
        self._enviar()
        self.assertEqual(termo_b.company_id, outra)
        self.assertEqual(termo_b.request_id.company_id, outra)
        self.assertEqual(termo_b.estado, "em_assinatura", termo_b.envio_erro)
        self.whatsapp.clear()

        troca = self._trocar()

        self.assertNotEqual(troca.company_id, outra, "a troca foi em outra unidade")
        signatario_b = termo_b.request_id.signatario_ids
        self.assertEqual(signatario_b.telefone, self.titular.phone)
        self.assertEqual(termo_b.parte_ids.filtered(lambda p: p.papel == "contratante").telefone,
                         self.titular.phone)
        self.assertEqual([f for f, _t, o in self.whatsapp if o == "gz_sign_link"],
                         [self.titular.phone, self.titular.phone], "os dois termos, ao novo")
        self.assertIn(termo_b.display_name, troca.revogados)

    def test_pedido_vencido_troca_o_contato_sem_reenviar(self):
        """Revisão 1 (Minor 8): pedido vencido — o contato muda e o link antigo morre; o link novo
        espera o "Reenviar link" (com o prazo novo)."""
        signatario = self.adesao.request_id.signatario_ids
        antigo = signatario._gz_gerar_token()
        self.adesao.request_id.sudo().state = "vencido"      # o que a rotina diária grava
        self.whatsapp.clear()

        troca = self._trocar()

        self.assertEqual(signatario.telefone, self.titular.phone)
        self.assertFalse(signatario._gz_por_token(antigo))
        self.assertFalse(signatario.link_enviado_em)
        self.assertFalse([f for f, _t, o in self.whatsapp if o == "gz_sign_link"])
        self.assertIn("%s: link anterior cancelado (prazo vencido)" % self.adesao.display_name,
                      troca.revogados)

    def test_reenvio_que_falha_vira_nota_e_a_troca_fica(self):
        """Revisão 1 (Minor 7): o reenvio que falha (provedor, modelo de e-mail, gancho da origem)
        não desfaz a troca nem a revogação do link antigo: vira nota no termo e linha no registro
        da troca."""
        signatario = self.adesao.request_id.signatario_ids
        antigo = signatario._gz_gerar_token()

        def quebra(_pedido, _signatarios, reenvio=False, lembrete=False):
            raise UserError("provedor fora do ar (simulado)")
        # o ERROR do registro é o que este teste provoca (o envio quebrado de propósito)
        with patch.object(type(self.env["gz.sign.request"]), "_gz_entregar_links", quebra), \
                mute_logger("odoo.addons.gz_sign.models.gz_sign_signer"):
            troca = self._trocar()

        self.assertEqual(troca.estado, "confirmada", "a troca não se desfaz")
        self.assertEqual(self.titular.phone, troca.novo_telefone)
        self.assertEqual(signatario.telefone, self.titular.phone)
        self.assertFalse(signatario._gz_por_token(antigo), "o link antigo continua morto")
        self.assertIn("o link novo NÃO saiu", troca.revogados)
        self.assertIn("o link novo não saiu", " ".join(str(b) for b in
                                                       self.adesao.message_ids.mapped("body")))

    # ── rodada do núcleo: o dia certo na trilha, o link da troca fora do log ─
    def test_trilha_diz_o_ultimo_dia_da_espera(self):
        """Troca às 14:00 de 10/11 (Brasília): a espera vai de 11 a 17/11 e o dia 18 é livre. A
        trilha diz "até 17/11" — o `carencia_ate` (00:00 do dia 18) dava "até 18/11"."""
        self.env.company.partner_id.tz = "America/Sao_Paulo"
        with freeze_time("2026-11-10 17:00:00"):           # 14:00 em Brasília
            cancelamento = self._termo("cancelamento")
            self._trocar()
            motivo = cancelamento._gz_sign_bloqueio_equipe(
                self.env["gz.sign.request"], self.env["gz.sign.signer"])
        self.assertIn("até 17/11,", motivo)
        self.assertNotIn("18/11", motivo)

    def test_link_da_troca_de_contato_fora_do_log(self):
        """`/contato/confirmar/<token>` (gz_clinica) leva a credencial no caminho: a linha do log
        sai com `***` (a ponte registra o prefixo; o núcleo não depende do gz_sign)."""
        token = secrets.token_urlsafe(32)
        self.assertEqual(log_tokens.prefixos().get("/contato/confirmar/"), (1, frozenset()))
        for metodo, sufixo in (("GET", ""), ("POST", "?r=1")):
            linha = '"%s /contato/confirmar/%s%s HTTP/1.1" 200 -' % (metodo, token, sufixo)
            self.assertEqual(log_tokens.mascarar(linha),
                             '"%s /contato/confirmar/***%s HTTP/1.1" 200 -' % (metodo, sufixo))

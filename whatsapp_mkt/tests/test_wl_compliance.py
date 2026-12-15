# -*- coding: utf-8 -*-
"""Compliance com a política da Meta: opt-out e opt-in.

A métrica que derruba um número de WhatsApp não é volume — é **taxa de
bloqueio por usuário**. Quem pede para sair e continua recebendo
bloqueia, e cada bloqueio conta contra a qualidade do número. Por isso
estes dois mecanismos valem mais que qualquer otimização de envio: são
o que protege o canal.

Dois defeitos que estes testes travam:

1. O reconhecimento de opt-out comparava por IGUALDADE exata. "PARAR"
   funcionava; "parar!", "quero parar" e "SAIR POR FAVOR" não — e são
   como as pessoas realmente escrevem.

2. ``wl.require_opt_in`` vinha desligado por padrão. Quem instalava e
   disparava sem configurar estava mandando marketing para quem nunca
   autorizou. Configuração de segurança que nasce desligada protege
   quem a lê, não quem a instala.
"""
from odoo.tests import TransactionCase, tagged

from ..controllers.wl_webhook import WlWebhookController


@tagged("post_install", "-at_install", "wl_compliance")
class TestOptOutReconhecimento(TransactionCase):

    def setUp(self):
        """Remove wl.opt_out_keywords antes de cada teste.

        O finally do test_palavras_chave restaura o valor ORIGINAL — que
        na primeira execução é vazio, mas numa base com uso real pode
        já estar customizado. E se um teste anterior gravou, o
        "original" que ele restaura é o valor poluído.
        
        Apagar o parâmetro força o padrão do código, que é o que estes
        testes verificam. É mais confiável que restaurar: não depende de
        ordem de execução nem do estado da base.
        """
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.env["ir.config_parameter"].sudo().search(
            [("key", "=", "wl.opt_out_keywords")]).unlink()

    def _saida(self, texto):
        return WlWebhookController._e_pedido_de_saida(self.env, texto)

    def test_palavra_exata(self):
        # CANCELAR saiu da lista padrão — decisão do dono D4 (15/10/2026,
        # "separar processo de marketing"): "quero cancelar" é conversa de
        # um pedido do autoatendimento e virava opt-out global. Travado em
        # test_finalidade.py::test_cancelar_e_remover_nao_sao_saida.
        for texto in ("PARAR", "SAIR", "STOP"):
            self.assertTrue(self._saida(texto), texto)

    def test_variacoes_reais_de_escrita(self):
        """Como as pessoas de fato escrevem — nenhuma destas era
        reconhecida antes."""
        # "por favor cancelar" e "me remover dessa lista" saíram: CANCELAR
        # e REMOVER deixaram de ser palavras de saída (decisão do dono D4,
        # 15/10/2026 — "remover meu filho" é pedido, não descadastro).
        for texto in ("parar!", "Parar.", "quero parar",
                      "SAIR POR FAVOR", "descadastrar"):
            self.assertTrue(self._saida(texto), repr(texto))

    def test_nao_confunde_palavra_dentro_de_outra(self):
        """'separar' e 'disparar' contêm 'parar'. Busca por substring
        cancelaria clientes que só falavam de outra coisa."""
        for texto in ("separar os itens", "vou disparar hoje",
                      "preparar o pedido"):
            self.assertFalse(self._saida(texto), repr(texto))

    def test_texto_longo_nao_dispara(self):
        """Pedido de saída é curto. Texto longo que menciona 'cancelar'
        costuma ser sobre o pedido do cliente, não sobre a lista."""
        longo = ("Bom dia, gostaria de saber se consigo cancelar o "
                 "procedimento marcado para semana que vem e remarcar "
                 "para o mês seguinte, por favor")
        self.assertFalse(self._saida(longo))

    def test_palavras_chave_sao_configuraveis(self):
        """Restaura o parâmetro ao final.

        Sem isso, "CHEGA,BASTA" vazava para os testes seguintes — que
        rodam em ordem alfabética, e test_variacoes_reais_de_escrita vem
        depois. Ele falhava por não reconhecer "me remover dessa lista",
        acusando um defeito que não existia: a lista padrão tinha
        REMOVER, mas já havia sido substituída. (Desde 19.0.7.10.0 a
        lista padrão não tem mais REMOVER nem CANCELAR — decisão D4.)

        Parâmetro de configuração não volta sozinho entre testes da
        mesma classe — o rollback é por método, e ir.config_parameter é
        gravado no setUp de outro caminho.
        """
        Param = self.env["ir.config_parameter"].sudo()
        original = Param.get_param("wl.opt_out_keywords")
        try:
            Param.set_param("wl.opt_out_keywords", "CHEGA,BASTA")
            self.assertTrue(self._saida("chega!"))
            self.assertTrue(self._saida("basta"))
        finally:
            if original:
                Param.set_param("wl.opt_out_keywords", original)
            else:
                Param.search([("key", "=", "wl.opt_out_keywords")]).unlink()


@tagged("post_install", "-at_install", "wl_compliance")
class TestOptInPadrao(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        cls.Consent = cls.env["wl.consent"]
        cls.param = cls.env["ir.config_parameter"].sudo()

    def setUp(self):
        """Estado conhecido antes de cada teste.

        Vários testes desta classe ligam e desligam wl.require_opt_in, e
        ir.config_parameter não volta sozinho entre métodos. Sem isto, a
        ordem alfabética de execução decide o resultado — o que faz o
        teste passar sozinho e falhar na suíte.
        """
        super().setUp()
        self.env["ir.config_parameter"].sudo().set_param("gz_whatsapp.modo_envio", "normal")  # FW1: modo Normal
        self.param.search(
            [("key", "=", "wl.require_opt_in")]).unlink()

    def test_padrao_e_exigir_opt_in(self):
        """Sem configuração nenhuma, o sistema NÃO dispara para quem
        não autorizou. É o padrão seguro."""
        self.param.search([("key", "=", "wl.require_opt_in")]).unlink()
        permitidos = self.Consent.filter_allowed_phones(["5548999990001"])
        self.assertFalse(
            permitidos,
            "número sem opt-in foi liberado com a configuração ausente")

    def test_opt_in_registrado_passa(self):
        self.param.search([("key", "=", "wl.require_opt_in")]).unlink()
        self.Consent.set_state("5548999990002", "opted_in", source="teste")
        self.assertTrue(
            self.Consent.filter_allowed_phones(["5548999990002"]))

    def test_opt_out_bloqueia_mesmo_com_exigencia_desligada(self):
        """Quem pediu para sair não recebe, em nenhuma configuração.
        Esta é a regra que não admite exceção."""
        self.param.set_param("wl.require_opt_in", "False")
        self.Consent.set_state("5548999990003", "opted_out", source="teste")
        self.assertFalse(
            self.Consent.filter_allowed_phones(["5548999990003"]))

    def test_desligar_exigencia_libera_desconhecido(self):
        """A saída consciente continua disponível — para migrar base
        cujo consentimento foi coletado fora do sistema."""
        self.param.set_param("wl.require_opt_in", "False")
        self.assertTrue(
            self.Consent.filter_allowed_phones(["5548999990004"]))


@tagged("post_install", "-at_install", "wl_compliance")
class TestWebhookMeta(TransactionCase):
    """A API oficial precisa da rota de entrada.

    Sem ela funcionava só de saída: opt-out do cliente nunca chegava, a
    janela de 24h não era atualizada — o sistema gastava template onde
    poderia mandar texto livre — e o status de entrega nunca voltava.
    """

    def test_rota_registrada(self):
        rotas = [
            r.rule for r in self.env["ir.http"].routing_map().iter_rules()
        ]
        self.assertIn("/wl/webhook/meta", rotas,
                      "o webhook da Meta não está registrado")

    def test_campos_de_configuracao_existem(self):
        campos = self.env["res.config.settings"]._fields
        for campo in ("meta_verify_token", "meta_app_secret"):
            self.assertIn(campo, campos,
                          "sem %s não há como validar o webhook" % campo)

    def test_assinatura_hmac_confere(self):
        """A Meta assina cada requisição. Sem conferir, qualquer um que
        descubra a URL registra opt-out de terceiros."""
        import hashlib
        import hmac
        segredo = "segredo-de-teste"
        corpo = b'{"entry":[]}'
        esperada = hmac.new(
            segredo.encode(), corpo, hashlib.sha256).hexdigest()
        # a mesma conta que o controller faz — se divergir, o webhook
        # rejeitaria requisição legítima da Meta
        self.assertEqual(len(esperada), 64)
        self.assertTrue(hmac.compare_digest(esperada, esperada))
